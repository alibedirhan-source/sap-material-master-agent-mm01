"""Settings from environment variables (see ``.env.example``)."""

from __future__ import annotations

import os
from collections.abc import Mapping

from .llm import AnthropicBackend, LLMBackend, SapAiHubBackend
from .sap_client import InMemoryProductClient, ODataProductClient, ProductClient, demo_products


class ConfigError(Exception):
    pass


def _require(env: Mapping[str, str], *names: str) -> dict[str, str]:
    missing = [n for n in names if not env.get(n)]
    if missing:
        raise ConfigError("Missing environment variables: " + ", ".join(missing))
    return {n: env[n] for n in names}


def build_llm(env: Mapping[str, str] | None = None) -> LLMBackend:
    env = os.environ if env is None else env
    provider = env.get("LLM_PROVIDER", "anthropic").lower()
    if provider == "anthropic":
        return AnthropicBackend(
            model=env.get("ANTHROPIC_MODEL", "claude-opus-5-5"),
            effort=env.get("ANTHROPIC_EFFORT", "medium"),
            refusal_fallback=env.get("ANTHROPIC_REFUSAL_FALLBACK", "true").lower() != "false",
        )
    if provider in ("sap_ai_hub", "sap-ai-hub", "aicore"):
        v = _require(env, "AICORE_BASE_URL", "AICORE_AUTH_URL", "AICORE_CLIENT_ID",
                     "AICORE_CLIENT_SECRET", "AICORE_DEPLOYMENT_ID")
        return SapAiHubBackend(
            base_url=v["AICORE_BASE_URL"], auth_url=v["AICORE_AUTH_URL"],
            client_id=v["AICORE_CLIENT_ID"], client_secret=v["AICORE_CLIENT_SECRET"],
            deployment_id=v["AICORE_DEPLOYMENT_ID"],
            resource_group=env.get("AICORE_RESOURCE_GROUP", "default"),
        )
    raise ConfigError(f"Unknown LLM_PROVIDER '{provider}'. Use 'anthropic' or 'sap_ai_hub'.")


def build_sap_client(env: Mapping[str, str] | None = None, *, mock: bool = False) -> ProductClient:
    env = os.environ if env is None else env
    if mock:
        return InMemoryProductClient(products=demo_products())
    v = _require(env, "SAP_BASE_URL")
    return ODataProductClient(
        v["SAP_BASE_URL"],
        username=env.get("SAP_USERNAME"),
        password=env.get("SAP_PASSWORD"),
        sap_client=env.get("SAP_CLIENT"),
        description_language=env.get("SAP_SEARCH_LANGUAGE", "TR"),
    )
