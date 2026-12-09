"""LLM backends.

UNDER DEVELOPMENT: both backends below are unit-tested against fakes but not
yet against the live services. The PoC default is the offline guided backend
in :mod:`mm01_agent.offline`.

The agent loop only needs one call: "given system prompt, messages and tools,
return the next assistant turn". Both backends speak the Anthropic Messages
format, so the conversation history is a plain list of dicts and the loop does
not care which backend produced it.

* :class:`AnthropicBackend` calls the Anthropic API with the official SDK.
* :class:`SapAiHubBackend` calls a Claude deployment in SAP AI Core
  (Generative AI Hub) through its ``/invoke`` endpoint, which accepts the
  Anthropic-on-Bedrock request body.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


@dataclass
class LLMResponse:
    stop_reason: str
    content: list[dict[str, Any]]


class LLMError(Exception):
    pass


class LLMBackend(Protocol):
    def complete(self, *, system: str, messages: list[dict[str, Any]],
                 tools: list[dict[str, Any]]) -> LLMResponse: ...


class AnthropicBackend:
    FALLBACK_BETA = "server-side-fallback-2026-07-01"

    def __init__(self, model: str = "claude-opus-5-5", *, effort: str = "medium",
                 max_tokens: int = 16000, refusal_fallback: bool = True, client: Any = None):
        import anthropic

        self._anthropic = anthropic
        self.client = client or anthropic.Anthropic()
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.refusal_fallback = refusal_fallback

    def complete(self, *, system: str, messages: list[dict[str, Any]],
                 tools: list[dict[str, Any]]) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": messages,
            "tools": tools,
            "output_config": {"effort": self.effort},
            # Caches tools + system prompt + history between turns.
            "cache_control": {"type": "ephemeral"},
        }
        if self.refusal_fallback:
            # If the model declines, the API retries on a fallback model in the same call.
            kwargs["betas"] = [self.FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        try:
            response = self.client.beta.messages.create(**kwargs)
        except self._anthropic.APIConnectionError as exc:
            raise LLMError(f"Cannot reach the Anthropic API: {exc}") from exc
        except self._anthropic.RateLimitError as exc:
            raise LLMError("Anthropic API rate limit reached; try again shortly.") from exc
        except self._anthropic.APIStatusError as exc:
            raise LLMError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        content = [block.model_dump(mode="json", exclude_none=True) for block in response.content]
        return LLMResponse(stop_reason=response.stop_reason or "end_turn", content=content)


class SapAiHubBackend:
    """Claude through SAP AI Core / Generative AI Hub.

    Needs a running deployment of an Anthropic model in AI Core and the
    service-key values (client id/secret, auth URL, API base URL).
    """

    ANTHROPIC_VERSION = "bedrock-2023-05-31"

    def __init__(self, *, base_url: str, auth_url: str, client_id: str, client_secret: str,
                 deployment_id: str, resource_group: str = "default", max_tokens: int = 16000,
                 timeout: float = 120.0, transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(timeout=timeout, transport=transport)
        self.invoke_url = (f"{base_url.rstrip('/')}/v2/inference/deployments/"
                           f"{deployment_id}/invoke")
        self.token_url = auth_url.rstrip("/") + "/oauth/token"
        self.client_id = client_id
        self.client_secret = client_secret
        self.resource_group = resource_group
        self.max_tokens = max_tokens
        self._token: str | None = None
        self._token_expiry = 0.0

    def _access_token(self) -> str:
        if self._token and time.monotonic() < self._token_expiry - 60:
            return self._token
        try:
            response = self._http.post(
                self.token_url, data={"grant_type": "client_credentials"},
                auth=(self.client_id, self.client_secret))
        except httpx.HTTPError as exc:
            raise LLMError(f"Cannot reach SAP AI Core auth server: {exc}") from exc
        if response.status_code >= 400:
            raise LLMError(f"SAP AI Core authentication failed ({response.status_code}).")
        body = response.json()
        self._token = body["access_token"]
        self._token_expiry = time.monotonic() + float(body.get("expires_in", 3600))
        return self._token

    def complete(self, *, system: str, messages: list[dict[str, Any]],
                 tools: list[dict[str, Any]]) -> LLMResponse:
        body = {
            "anthropic_version": self.ANTHROPIC_VERSION,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": messages,
            "tools": tools,
        }
        headers = {"Authorization": f"Bearer {self._access_token()}",
                   "AI-Resource-Group": self.resource_group}
        try:
            response = self._http.post(self.invoke_url, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise LLMError(f"Cannot reach SAP AI Core: {exc}") from exc
        if response.status_code >= 400:
            raise LLMError(f"SAP AI Core error {response.status_code}: {response.text[:300]}")
        data = response.json()
        return LLMResponse(stop_reason=data.get("stop_reason") or "end_turn",
                           content=data.get("content", []))
