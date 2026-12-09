import json
from types import SimpleNamespace

import httpx
import pytest

from mm01_agent.config import ConfigError, build_llm
from mm01_agent.llm import AnthropicBackend, LLMError, SapAiHubBackend


def test_sap_ai_hub_backend_sends_anthropic_body_and_caches_token():
    calls = []

    def handler(request: httpx.Request):
        calls.append(request)
        if request.url.path.endswith("/oauth/token"):
            return httpx.Response(200, json={"access_token": "abc", "expires_in": 3600})
        return httpx.Response(200, json={"stop_reason": "end_turn",
                                         "content": [{"type": "text", "text": "Merhaba"}]})

    backend = SapAiHubBackend(base_url="https://api.ai.example.com", auth_url="https://auth.example.com",
                              client_id="id", client_secret="secret", deployment_id="d123",
                              resource_group="rg1", transport=httpx.MockTransport(handler))
    for _ in range(2):
        out = backend.complete(system="sys", messages=[{"role": "user", "content": "hi"}], tools=[])
    assert out.content[0]["text"] == "Merhaba"
    token_calls = [c for c in calls if c.url.path.endswith("/oauth/token")]
    invoke_calls = [c for c in calls if c.url.path.endswith("/invoke")]
    assert len(token_calls) == 1 and len(invoke_calls) == 2
    req = invoke_calls[0]
    assert req.url.path == "/v2/inference/deployments/d123/invoke"
    assert req.headers["authorization"] == "Bearer abc"
    assert req.headers["ai-resource-group"] == "rg1"
    body = json.loads(req.content)
    assert body["anthropic_version"] == "bedrock-2023-05-31"
    assert body["system"] == "sys"


def test_sap_ai_hub_error():
    def handler(request):
        if request.url.path.endswith("/oauth/token"):
            return httpx.Response(200, json={"access_token": "abc"})
        return httpx.Response(500, text="boom")

    backend = SapAiHubBackend(base_url="https://a", auth_url="https://b", client_id="x",
                              client_secret="y", deployment_id="d",
                              transport=httpx.MockTransport(handler))
    with pytest.raises(LLMError):
        backend.complete(system="", messages=[], tools=[])


class _Block:
    def __init__(self, data):
        self.data = data

    def model_dump(self, **_):
        return self.data


def test_anthropic_backend_request_shape():
    captured = {}

    def create(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(stop_reason="end_turn",
                               content=[_Block({"type": "text", "text": "ok"})])

    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    backend = AnthropicBackend(client=fake, effort="low")
    out = backend.complete(system="s", messages=[], tools=[{"name": "t"}])
    assert out.content == [{"type": "text", "text": "ok"}]
    assert captured["model"] == "claude-opus-5-5"
    assert captured["output_config"] == {"effort": "low"}
    assert captured["fallbacks"] == "default"
    assert captured["betas"] == ["server-side-fallback-2026-07-01"]


def test_build_llm_selects_provider():
    with pytest.raises(ConfigError, match="AICORE_BASE_URL"):
        build_llm({"LLM_PROVIDER": "sap_ai_hub"})
    backend = build_llm({"LLM_PROVIDER": "sap_ai_hub", "AICORE_BASE_URL": "https://a",
                         "AICORE_AUTH_URL": "https://b", "AICORE_CLIENT_ID": "c",
                         "AICORE_CLIENT_SECRET": "d", "AICORE_DEPLOYMENT_ID": "e"})
    assert isinstance(backend, SapAiHubBackend)
    with pytest.raises(ConfigError):
        build_llm({"LLM_PROVIDER": "other"})
