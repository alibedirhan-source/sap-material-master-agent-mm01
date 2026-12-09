from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from mm01_agent.llm import LLMResponse
from mm01_agent.sap_client import InMemoryProductClient, demo_products

FERT_DRAFT = {
    "material_type": "FERT",
    "material_group": "PMP01",
    "description": "Dalgıç Pompa 3kW",
    "description_language": "TR",
    "base_unit": "EA",
    "industry_sector": "M",
    "plant": "1010",
    "mrp_type": "PD",
    "procurement_type": "E",
    "valuation_class": "7920",
}


class ScriptedLLM:
    """Fake LLM. Each step is a function of the conversation that returns a response.

    Lets tests describe "the model calls tool X, then says Y" without an API key.
    """

    def __init__(self, steps: list[Callable[[list[dict[str, Any]]], LLMResponse]]):
        self.steps = list(steps)
        self.calls: list[list[dict[str, Any]]] = []

    def complete(self, *, system, messages, tools):
        self.calls.append([dict(m) for m in messages])
        if not self.steps:
            raise AssertionError("ScriptedLLM ran out of steps")
        return self.steps.pop(0)(messages)


_counter = iter(range(1, 10_000))


def tool_call(name: str, **args: Any) -> Callable[..., LLMResponse]:
    def step(_messages):
        return LLMResponse("tool_use", [
            {"type": "tool_use", "id": f"tu_{next(_counter)}", "name": name, "input": args}])
    return step


def say(text: str) -> Callable[..., LLMResponse]:
    return lambda _messages: LLMResponse("end_turn", [{"type": "text", "text": text}])


def last_tool_result(messages: list[dict[str, Any]]) -> dict[str, Any]:
    import json
    block = messages[-1]["content"][-1]
    assert block["type"] == "tool_result"
    return {"is_error": block["is_error"], **json.loads(block["content"])}


@pytest.fixture
def sap() -> InMemoryProductClient:
    return InMemoryProductClient(products=demo_products())
