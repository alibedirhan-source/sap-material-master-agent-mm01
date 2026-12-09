"""Conversation loop and tools.

The model drives the conversation, but the rules that matter are enforced in
code, not in the prompt:

* ``create_material`` re-validates the draft, refuses to run before a
  duplicate check (or an explicit skip) for the same material, and asks the
  human for confirmation itself through the ``confirm`` callback.
* Milestones are logged from what actually happened.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from opentelemetry import trace

from . import material_types as mt
from .duplicates import find_duplicates, fold
from .i18n import detect_language, render_summary, t
from .llm import LLMBackend, LLMError
from .milestones import MilestoneTracker
from .prompts import SYSTEM_PROMPT
from .sap_client import ProductClient, SapError, build_create_payload

logger = logging.getLogger("mm01_agent")
tracer = trace.get_tracer("mm01_agent")

ConfirmFn = Callable[[str, str], bool]
"""``confirm(summary, language) -> bool``: show the summary, return the user's answer."""

MAX_STEPS_PER_TURN = 20

_DRAFT_SCHEMA = {
    "type": "object",
    "description": "Material fields collected so far, keyed by field key.",
    "additionalProperties": {"type": "string"},
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_material_type_fields",
        "description": "Return the mandatory and optional fields for a material type, with "
                       "labels in the user's language, hints and the typical valuation class.",
        "input_schema": {
            "type": "object",
            "properties": {
                "material_type": {"type": "string", "description": "FERT, ROH, HALB, HAWA, DIEN or VERP"},
                "language": {"type": "string", "enum": ["TR", "EN"]},
            },
            "required": ["material_type"],
        },
    },
    {
        "name": "validate_material",
        "description": "Validate a full or partial material draft. Returns valid values, errors "
                       "per field, missing mandatory fields and whether it is ready to create.",
        "input_schema": {
            "type": "object",
            "properties": {"draft": _DRAFT_SCHEMA},
            "required": ["draft"],
        },
    },
    {
        "name": "search_duplicates",
        "description": "Search SAP for existing materials similar to the new one, by EAN, "
                       "manufacturer part number, description similarity and type+group. Read only.",
        "input_schema": {
            "type": "object",
            "properties": {
                "description": {"type": "string"},
                "material_type": {"type": "string"},
                "material_group": {"type": "string"},
                "ean": {"type": "string"},
                "manufacturer_part_number": {"type": "string"},
            },
            "required": ["description", "material_type", "material_group"],
        },
    },
    {
        "name": "record_duplicate_decision",
        "description": "Record what the user decided after the duplicate check: proceed with a new "
                       "material, use_existing (give material_number), cancel, or skip_check (only "
                       "when the user explicitly agreed to skip a failed check).",
        "input_schema": {
            "type": "object",
            "properties": {
                "decision": {"type": "string",
                             "enum": ["proceed", "use_existing", "cancel", "skip_check"]},
                "material_number": {"type": "string"},
            },
            "required": ["decision"],
        },
    },
    {
        "name": "create_material",
        "description": "Create the material in SAP. Shows the user a summary and asks for "
                       "confirmation before writing anything. Needs a complete draft and a "
                       "recorded duplicate decision.",
        "input_schema": {
            "type": "object",
            "properties": {"draft": _DRAFT_SCHEMA},
            "required": ["draft"],
        },
    },
]


class ToolError(Exception):
    """Returned to the model as an ``is_error`` tool result."""


@dataclass
class _DuplicateState:
    key: tuple[str, str, str]
    found: int
    decision: str | None = None


def _dup_key(description: str, material_type: str, material_group: str) -> tuple[str, str, str]:
    return (fold(description), material_type.strip().upper(), material_group.strip().upper())


class MaterialAgent:
    """One conversation = one material creation session."""

    def __init__(self, llm: LLMBackend, sap: ProductClient, confirm: ConfirmFn, *,
                 language: str | None = None, tracker: MilestoneTracker | None = None):
        self.llm = llm
        self.sap = sap
        self.confirm = confirm
        self.language = language
        self.tracker = tracker or MilestoneTracker()
        self.messages: list[dict[str, Any]] = []
        self.created_material: str | None = None
        self.outcome: str | None = None  # "created" | "use_existing" | "cancel"
        self._dup: _DuplicateState | None = None
        self._dup_check_failed = False
        self._finished = False

    # ------------------------------------------------------------------ #
    # Conversation
    # ------------------------------------------------------------------ #

    def send(self, user_text: str) -> str:
        """Send one user message, run tools as needed, return the reply text."""
        # Short answers like "EA, 1010" say nothing about the language.
        self.language = detect_language(user_text) or self.language
        start = len(self.messages)
        if self.messages and self.messages[-1]["role"] == "user":
            # A previous turn ended on tool results (e.g. the LLM call failed
            # afterwards). Keep the history valid by adding to that message.
            self.messages[-1]["content"].append({"type": "text", "text": user_text})
        else:
            self.messages.append({"role": "user", "content": user_text})

        with tracer.start_as_current_span("agent.turn", attributes={
                "session_id": self.tracker.session_id}):
            for _ in range(MAX_STEPS_PER_TURN):
                try:
                    response = self.llm.complete(system=SYSTEM_PROMPT, messages=self.messages,
                                                 tools=TOOLS)
                except LLMError as exc:
                    logger.error("LLM call failed: %s", exc)
                    if len(self.messages) == start + 1:
                        # Nothing happened this turn; let the user simply retry.
                        del self.messages[start:]
                    return self._llm_failure_text(str(exc))

                self.messages.append({"role": "assistant", "content": response.content})

                if response.stop_reason == "pause_turn":
                    continue
                if response.stop_reason == "tool_use":
                    results = [self._run_tool(block) for block in response.content
                               if block.get("type") == "tool_use"]
                    self.messages.append({"role": "user", "content": results})
                    continue
                if response.stop_reason == "refusal":
                    return self._text(response.content) or (
                        "Bu isteği işleyemiyorum." if self.language == "TR"
                        else "I can't help with that request.")
                if response.stop_reason == "max_tokens":
                    logger.warning("Model reply hit max_tokens")
                return self._deliver(self._text(response.content))

        return ("İşlem çok fazla adım sürdü, lütfen isteğinizi tekrar yazın."
                if self.language == "TR" else
                "This took too many steps; please rephrase your request.")

    def finish(self) -> None:
        """End the session and log missed milestones honestly."""
        if self._finished:
            return
        self._finished = True
        reason = {"use_existing": "user_chose_existing_material",
                  "cancel": "user_cancelled"}.get(self.outcome or "", "session_ended")
        self.tracker.finish(reason=reason)

    @staticmethod
    def _text(content: list[dict[str, Any]]) -> str:
        return "\n".join(b.get("text", "") for b in content if b.get("type") == "text").strip()

    def _llm_failure_text(self, detail: str) -> str:
        if self.language == "TR":
            return f"Dil modeline ulaşılamadı ({detail}). Lütfen tekrar deneyin."
        return f"The language model could not be reached ({detail}). Please try again."

    def _deliver(self, text: str) -> str:
        """Make sure a created material number reaches the user, then log M5."""
        if self.created_material and self.tracker.status("M5") != "achieved":
            if self.created_material not in text:
                line = t("material_number_line", self.language or "EN", number=self.created_material)
                text = f"{text}\n\n{line}".strip()
            self.tracker.achieved("M5", material_number=self.created_material,
                                  duration_seconds=self.tracker.elapsed_seconds())
        return text

    # ------------------------------------------------------------------ #
    # Tools
    # ------------------------------------------------------------------ #

    def _run_tool(self, block: dict[str, Any]) -> dict[str, Any]:
        name, args = block.get("name", ""), block.get("input") or {}
        handler = getattr(self, f"_tool_{name}", None)
        with tracer.start_as_current_span(f"tool.{name}"):
            try:
                if handler is None:
                    raise ToolError(f"Unknown tool '{name}'.")
                result = handler(**args)
                is_error = False
            except ToolError as exc:
                result, is_error = {"error": str(exc)}, True
            except TypeError as exc:
                result, is_error = {"error": f"Bad arguments: {exc}"}, True
        return {"type": "tool_result", "tool_use_id": block["id"],
                "content": json.dumps(result, ensure_ascii=False), "is_error": is_error}

    def _tool_get_material_type_fields(self, material_type: str,
                                       language: str | None = None) -> dict[str, Any]:
        return mt.field_guide(material_type, language or self.language or "EN")

    def _track_validation(self, result: mt.ValidationResult) -> None:
        """Log M1/M3 on status changes only, so repeated checks don't flood the log."""
        if result.basic_complete:
            if self.tracker.status("M1") != "achieved":
                self.tracker.achieved("M1", type=result.material_type,
                                      group=result.values.get("material_group"))
        elif self.tracker.status("M1") is None:
            missing = result.missing_basic + [k for k in result.errors if k in mt.BASIC_FIELDS]
            self.tracker.missed("M1", missing_fields=missing)

        if result.basic_complete:
            if result.is_complete:
                if self.tracker.status("M3") != "achieved":
                    self.tracker.achieved("M3", type=result.material_type)
            elif self.tracker.status("M3") is None:
                self.tracker.missed("M3", missing=result.missing_mandatory + list(result.errors))

    def _tool_validate_material(self, draft: dict[str, Any]) -> dict[str, Any]:
        result = mt.validate(draft)
        self._track_validation(result)
        return result.to_dict()

    def _tool_search_duplicates(self, description: str, material_type: str, material_group: str,
                                ean: str | None = None,
                                manufacturer_part_number: str | None = None) -> dict[str, Any]:
        try:
            candidates = find_duplicates(
                self.sap, description=description.strip(),
                material_type=material_type.strip().upper(),
                material_group=material_group.strip().upper(),
                ean=(ean or "").strip() or None,
                manufacturer_part_number=(manufacturer_part_number or "").strip() or None)
        except SapError as exc:
            self._dup_check_failed = True
            self.tracker.missed("M2", reason="api_error", sap_error=exc.code)
            raise ToolError(f"Duplicate search failed in SAP: {exc} (code {exc.code}). "
                            "Ask the user whether to skip the check.") from exc
        self._dup_check_failed = False
        self._dup = _DuplicateState(_dup_key(description, material_type, material_group),
                                    found=len(candidates))
        return {"duplicates_found": len(candidates),
                "candidates": [c.to_dict() for c in candidates]}

    def _tool_record_duplicate_decision(self, decision: str,
                                        material_number: str | None = None) -> dict[str, Any]:
        if decision == "skip_check":
            self._dup = _DuplicateState(("*", "*", "*"), found=0, decision="skip_check")
            self.tracker.missed("M2", reason="user_request")
            return {"recorded": "skip_check"}
        if self._dup is None or self._dup.decision == "skip_check":
            raise ToolError("Run search_duplicates first.")
        if decision == "use_existing" and not material_number:
            raise ToolError("Give the material_number the user chose.")
        if decision not in ("proceed", "use_existing", "cancel"):
            raise ToolError(f"Unknown decision '{decision}'.")
        self._dup.decision = decision
        self.tracker.achieved("M2", duplicates_found=self._dup.found, user_decision=decision)
        if decision in ("use_existing", "cancel"):
            self.outcome = decision
        result: dict[str, Any] = {"recorded": decision}
        if material_number:
            result["material_number"] = material_number
        return result

    def _tool_create_material(self, draft: dict[str, Any]) -> dict[str, Any]:
        if self.created_material:
            raise ToolError(f"Material {self.created_material} was already created in this "
                            "session. Start a new session for another material.")
        validation = mt.validate(draft)
        self._track_validation(validation)
        if not validation.is_complete:
            raise ToolError("Draft is not complete: " +
                            json.dumps(validation.to_dict(), ensure_ascii=False))
        values = validation.values

        dup = self._dup
        skipped = dup is not None and dup.decision == "skip_check"
        key = _dup_key(values["description"], values["material_type"], values["material_group"])
        if not skipped:
            if dup is None or dup.key != key:
                raise ToolError("Run search_duplicates for this description, type and group first.")
            if dup.decision != "proceed":
                raise ToolError("The user has not chosen to proceed after the duplicate check "
                                f"(current decision: {dup.decision}).")

        language = values.get("description_language") if self.language is None else self.language
        summary = render_summary(values, language or "EN",
                                 duplicates_found=dup.found if dup else 0,
                                 duplicate_check_skipped=skipped)
        if not self.confirm(summary, language or "EN"):
            return {"status": "declined_by_user",
                    "note": "Nothing was written to SAP. Ask the user what to change."}

        payload = build_create_payload(values)
        try:
            number = self.sap.create_product(payload)
        except SapError as exc:
            self.tracker.missed("M4", sap_error=exc.code)
            raise ToolError(f"SAP rejected the material: {exc} (code {exc.code}).") from exc
        self.created_material = number
        self.outcome = "created"
        self.tracker.achieved("M4", material_number=number, type=values["material_type"])
        return {"status": "created", "material_number": number}
