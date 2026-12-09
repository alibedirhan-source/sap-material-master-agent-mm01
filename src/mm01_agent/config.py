"""Settings from environment variables (see ``.env.example``).

PoC defaults: the offline guided backend and the in-memory SAP. Nothing
leaves the machine unless a real connection is switched on explicitly.

UNDER DEVELOPMENT: the real connections (Anthropic API, SAP Generative AI Hub,
S/4HANA API_PRODUCT_SRV) are implemented and unit-tested against fakes, but
have not been tested against live systems yet.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping

from .llm import AnthropicBackend, LLMBackend, SapAiHubBackend
from .offline import OfflineGuidedBackend
from .sap_client import InMemoryProductClient, ODataProductClient, ProductClient, demo_products

logger = logging.getLogger("mm01_agent")

UNDER_DEVELOPMENT = (
    "UNDER DEVELOPMENT / GELİŞTİRME AŞAMASINDA: {what} has not been tested against a live "
    "system yet. Use it only for trials."
)


class ConfigError(Exception):
    pass


def _require(env: Mapping[str, str], *names: str) -> dict[str, str]:
    missing = [n for n in names if not env.get(n)]
    if missing:
        raise ConfigError("Missing environment variables: " + ", ".join(missing))
    return {n: env[n] for n in names}


def build_llm(env: Mapping[str, str] | None = None) -> LLMBackend:
    env = os.environ if env is None else env
    provider = env.get("LLM_PROVIDER", "offline").lower()
    if provider == "offline":
        return OfflineGuidedBackend()
    if provider == "anthropic":
        logger.warning(UNDER_DEVELOPMENT.format(what="The Anthropic API connection"))
        return AnthropicBackend(
            model=env.get("ANTHROPIC_MODEL", "claude-opus-5-5"),
            effort=env.get("ANTHROPIC_EFFORT", "medium"),
            refusal_fallback=env.get("ANTHROPIC_REFUSAL_FALLBACK", "true").lower() != "false",
        )
    if provider in ("sap_ai_hub", "sap-ai-hub", "aicore"):
        v = _require(env, "AICORE_BASE_URL", "AICORE_AUTH_URL", "AICORE_CLIENT_ID",
                     "AICORE_CLIENT_SECRET", "AICORE_DEPLOYMENT_ID")
        logger.warning(UNDER_DEVELOPMENT.format(what="The SAP Generative AI Hub connection"))
        return SapAiHubBackend(
            base_url=v["AICORE_BASE_URL"], auth_url=v["AICORE_AUTH_URL"],
            client_id=v["AICORE_CLIENT_ID"], client_secret=v["AICORE_CLIENT_SECRET"],
            deployment_id=v["AICORE_DEPLOYMENT_ID"],
            resource_group=env.get("AICORE_RESOURCE_GROUP", "default"),
        )
    raise ConfigError(f"Unknown LLM_PROVIDER '{provider}'. Use 'offline', 'anthropic' "
                      "or 'sap_ai_hub'.")


def build_sap_client(env: Mapping[str, str] | None = None, *, live: bool = False) -> ProductClient:
    """In-memory SAP by default; ``live=True`` uses the real OData client (under development)."""
    env = os.environ if env is None else env
    if not live:
        return InMemoryProductClient(products=demo_products())
    v = _require(env, "SAP_BASE_URL")
    logger.warning(UNDER_DEVELOPMENT.format(what="The S/4HANA API_PRODUCT_SRV connection"))
    return ODataProductClient(
        v["SAP_BASE_URL"],
        username=env.get("SAP_USERNAME"),
        password=env.get("SAP_PASSWORD"),
        sap_client=env.get("SAP_CLIENT"),
        description_language=env.get("SAP_SEARCH_LANGUAGE", "TR"),
    )
