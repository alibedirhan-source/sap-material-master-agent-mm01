"""Offline guided backend for the PoC: no LLM API needed.

It plugs into the same :class:`~mm01_agent.llm.LLMBackend` slot as the real
models and drives the same tools, so the confirmation gate, duplicate check,
validation and milestone logging all run exactly as they would with Claude.
Instead of understanding free text it asks one field at a time.
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import material_types as mt
from .duplicates import fold
from .i18n import detect_language
from .llm import LLMResponse

_YES = {"e", "evet", "y", "yes", "ok", "tamam"}
_NO = {"h", "hayır", "hayir", "n", "no"}
_NEW = {"yeni", "new", "devam", "proceed"}
_CANCEL = {"iptal", "cancel", "vazgeç", "vazgec"}
_SKIP = {"-", "geç", "gec", "skip", ""}

T = {
    "welcome": {
        "TR": "Merhaba! Yeni malzeme kaydı için birkaç soru soracağım.",
        "EN": "Hello! I'll ask a few questions to create the new material.",
    },
    "ask": {"TR": "{label} nedir? ({hint})", "EN": "What is the {label}? ({hint})"},
    "ask_typical": {
        "TR": "{label} nedir? ({hint}) Bu tür için tipik değer: {typical}",
        "EN": "What is the {label}? ({hint}) Typical for this type: {typical}",
    },
    "invalid": {"TR": "Bu değer geçersiz: {error}", "EN": "That value is not valid: {error}"},
    "no_dups": {
        "TR": "Mevcut malzemeler arasında benzer kayıt bulunamadı. Yeni malzeme oluşturma adımına geçiyoruz.",
        "EN": "No similar materials found. Let's continue with the new material.",
    },
    "dups": {
        "TR": "Mevcut malzemeler arasında aşağıdaki benzer kayıtlar bulundu:",
        "EN": "The following similar materials were found in the system:",
    },
    "dup_line": {
        "TR": "{i}. Malzeme No: {material_number} | Açıklama: {description} | Tür: {material_type} "
              "| Mal Grubu: {material_group} | Neden: {match_reason}",
        "EN": "{i}. Material No: {material_number} | Description: {description} | Type: {material_type} "
              "| Group: {material_group} | Reason: {match_reason}",
    },
    "dup_question": {
        "TR": "Birini kullanmak için numarasını yazın, yeni kayıt için 'yeni', vazgeçmek için 'iptal' yazın.",
        "EN": "Type a number to use that material, 'new' to create a new one, or 'cancel'.",
    },
    "dup_error": {
        "TR": "Mükerrer kontrol sırasında bir hata oluştu: {error}\n"
              "Kontrolü atlayarak devam edelim mi? (evet/hayır)",
        "EN": "The duplicate check failed: {error}\nSkip the check and continue? (yes/no)",
    },
    "use_existing": {
        "TR": "{number} numaralı mevcut malzemeyi seçtiniz. İşleminizi bu malzeme ile sürdürebilirsiniz.",
        "EN": "You selected existing material {number}. You can continue with this material.",
    },
    "cancelled": {"TR": "Tamam, işlem iptal edildi.", "EN": "OK, the process was cancelled."},
    "ask_optional": {
        "TR": "Ek bilgiler (ağırlık, EAN, satış verileri vb.) girmek ister misiniz? (evet/hayır)",
        "EN": "Would you like to add optional fields (weight, EAN, sales data, etc.)? (yes/no)",
    },
    "optional_field": {
        "TR": "{label} ({hint}). Boş geçmek için '-' yazın.",
        "EN": "{label} ({hint}). Type '-' to skip.",
    },
    "created": {
        "TR": "Malzeme SAP'ta oluşturuldu. Malzeme numarası: {number}",
        "EN": "The material was created in SAP. Material number: {number}",
    },
    "declined": {
        "TR": "Hiçbir şey kaydedilmedi. Değiştirmek istediğiniz alanın anahtarını yazın ({keys}).",
        "EN": "Nothing was saved. Type the key of the field to change ({keys}).",
    },
    "unknown_key": {"TR": "Bu alan anahtarını tanımıyorum.", "EN": "I don't know that field key."},
    "create_error": {
        "TR": "Malzeme oluşturulamadı: {error}\n"
              "Tekrar denemek için 'tekrar', bir alanı düzeltmek için alan anahtarını yazın.",
        "EN": "The material could not be created: {error}\nType 'retry', or the key of a field to fix.",
    },
    "block_errors": {"TR": "Girdiğiniz bilgilerde {n} hata var:",
                     "EN": "There are {n} problems in what you entered:"},
    "empty_value": {"TR": "zorunlu alan boş", "EN": "required field is empty"},
    "ignored": {
        "TR": "Not: '{label}' malzeme ana verisinde değil, satın alma siparişinde tutulur. "
              "Bu alan kaydedilmedi.",
        "EN": "Note: '{label}' belongs to the purchase order, not the material master, "
              "so it was not stored.",
    },
    "not_for_type": {"TR": "Not: '{label}' alanı {type} türü için kullanılmıyor ve çıkarıldı.",
                     "EN": "Note: '{label}' is not used for type {type} and was removed."},
    "done": {
        "TR": "Bu oturum tamamlandı. Yeni bir malzeme için programı yeniden başlatın.",
        "EN": "This session is complete. Restart the program for another material.",
    },
}


_ALIASES = {fold(a): k for k, aliases in mt.FIELD_ALIASES.items() for a in aliases}
_ALIASES.update({fold(k.replace("_", " ")): k for k in mt.FIELDS})
_IGNORED = {fold(a) for a in mt.IGNORED_ALIASES}
_LINE = re.compile(r"^\s*([^:\n]{2,40}?)\s*:\s*(.*)$")
_EMPTY = re.compile(r"^\((boş|bos|empty)\)$", re.IGNORECASE)


def parse_block(text: str) -> tuple[list[tuple[str, str]], list[str]] | None:
    """Read "Label: value" lines (e.g. a pasted test scenario). None if there are none."""
    pairs: list[tuple[str, str]] = []
    ignored: list[str] = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        label = fold(m.group(1))
        value = m.group(2).split("←")[0].strip()
        if _EMPTY.match(value):
            value = ""
        if label in _ALIASES:
            pairs.append((_ALIASES[label], value))
        elif label in _IGNORED:
            ignored.append(m.group(1).strip())
    return (pairs, ignored) if pairs or ignored else None


class OfflineGuidedBackend:
    """Deterministic, rule-based stand-in for the LLM (one instance per session)."""

    def __init__(self) -> None:
        self.language: str | None = None
        self.draft: dict[str, str] = {}
        self.stage = "start"
        self.queue: list[str] = []
        self.current: str | None = None
        self.candidates: list[dict[str, Any]] = []
        self.guide: dict[str, Any] = {}
        self._prefix = ""

    # -- helpers --------------------------------------------------------- #

    def _t(self, key: str, **kw: Any) -> str:
        return T[key][self.language or "TR"].format(**kw)

    def _say(self, text: str) -> LLMResponse:
        return LLMResponse("end_turn", [{"type": "text", "text": text}])

    def _tool(self, name: str, **args: Any) -> LLMResponse:
        self.stage = f"await:{name}"
        tool_id = f"offline_{name}_{len(self.draft)}_{id(args)}"
        return LLMResponse("tool_use", [{"type": "tool_use", "id": tool_id, "name": name,
                                         "input": args}])

    def _field_info(self, key: str) -> tuple[str, str]:
        f = mt.FIELDS[key]
        return (f.label_tr if self.language == "TR" else f.label_en), f.hint

    def _ask(self, key: str, *, optional: bool = False) -> LLMResponse:
        self.current = key
        label, hint = self._field_info(key)
        if optional:
            return self._say(self._t("optional_field", label=label, hint=hint))
        typical = self.guide.get("typical_valuation_class") if key == "valuation_class" else None
        if typical:
            return self._say(self._t("ask_typical", label=label, hint=hint, typical=typical))
        return self._say(self._t("ask", label=label, hint=hint))

    def _apply_block(self, pairs: list[tuple[str, str]], ignored: list[str]) -> str:
        notes = [self._t("ignored", label=label) for label in ignored]
        errors = []
        for key, raw in pairs:
            label, _ = self._field_info(key)
            value = mt.normalise(key, raw)
            if not value:
                errors.append(f"{label}: {self._t('empty_value')}")
                self.draft.pop(key, None)
                continue
            error = mt.FIELDS[key].validator(value)
            if error:
                errors.append(f"{label}: '{raw}' — {error}")
                self.draft.pop(key, None)
            else:
                self.draft[key] = value
        mtype = mt.MATERIAL_TYPES.get(self.draft.get("material_type", ""))
        if mtype:
            allowed = set(mtype.mandatory) | set(mtype.optional)
            for key in [k for k in self.draft if k not in allowed]:
                notes.append(self._t("not_for_type", label=self._field_info(key)[0], type=mtype.code))
                del self.draft[key]
        parts = []
        if errors:
            parts.append("\n".join([self._t("block_errors", n=len(errors)),
                                    *(f"{i}. {e}" for i, e in enumerate(errors, 1))]))
        if notes:
            parts.append("\n".join(notes))
        return "\n\n".join(parts)

    def _next_question(self, prefix: str = "") -> LLMResponse:
        while self.queue and self.queue[0] in self.draft:
            self.queue.pop(0)
        if self.queue:
            response = self._ask(self.queue[0], optional=self.stage == "optional")
            if prefix:
                response.content[0]["text"] = prefix + "\n\n" + response.content[0]["text"]
            return response
        return self._after_queue(prefix)

    def _after_queue(self, prefix: str) -> LLMResponse:
        if self.stage == "basic":
            self._prefix = prefix
            return self._tool("search_duplicates", description=self.draft["description"],
                              material_type=self.draft["material_type"],
                              material_group=self.draft["material_group"])
        if self.stage == "mandatory":
            self.stage = "ask_optional"
            text = self._t("ask_optional")
            return self._say(f"{prefix}\n\n{text}".strip())
        return self._tool("create_material", draft=dict(self.draft))

    @staticmethod
    def _last_user(messages: list[dict[str, Any]]) -> tuple[str, dict[str, Any] | None]:
        content = messages[-1]["content"]
        if isinstance(content, str):
            return content.strip(), None
        texts = [b["text"] for b in content if b.get("type") == "text"]
        results = [b for b in content if b.get("type") == "tool_result"]
        if results and not texts:
            data = json.loads(results[-1]["content"])
            data["_is_error"] = results[-1].get("is_error", False)
            return "", data
        return " ".join(texts).strip(), None

    def _accept(self, key: str, raw: str) -> str | None:
        """Validate a single answer; store it and return None, or return an error."""
        value = mt.normalise(key, raw)
        error = mt.FIELDS[key].validator(value)
        if error:
            return error
        self.draft[key] = value
        return None

    # -- main ------------------------------------------------------------ #

    def complete(self, *, system: str, messages: list[dict[str, Any]],
                 tools: list[dict[str, Any]]) -> LLMResponse:
        text, result = self._last_user(messages)
        if self.language is None:
            self.language = detect_language(text) or "TR"
        if result is not None:
            return self._on_tool_result(result)
        return self._on_user(text)

    def _on_user(self, text: str) -> LLMResponse:
        answer = text.lower()
        block = parse_block(text) if self.stage in ("start", "basic", "mandatory", "optional",
                                                    "fix") else None
        if self.stage == "start":
            self.stage = "basic"
            self.queue = list(mt.BASIC_FIELDS)
            intro = self._apply_block(*block) if block else ""
            return self._next_question("\n\n".join(p for p in (self._t("welcome"), intro) if p))
        if block:
            intro = self._apply_block(*block)
            if self.stage == "fix":
                self.stage = "mandatory"
            if self.stage == "optional":
                self.queue = [k for k in self.queue if k not in self.draft]
            return self._next_question(intro)

        if self.stage in ("basic", "mandatory", "fix") and self.current:
            error = self._accept(self.current, text)
            if error:
                return self._say(self._t("invalid", error=error) + "\n\n" + self._ask(self.current)
                                 .content[0]["text"])
            if self.stage == "fix":
                return self._tool("create_material", draft=dict(self.draft))
            return self._next_question()

        if self.stage == "optional" and self.current:
            if answer not in _SKIP:
                error = self._accept(self.current, text)
                if error:
                    return self._say(self._t("invalid", error=error))
            if self.current in self.queue:
                self.queue.remove(self.current)
            self.queue = [k for k in self.queue
                          if all(d in self.draft for d in mt.FIELDS[k].requires
                                 if d not in self.queue)]
            return self._next_question()

        if self.stage == "ask_optional":
            if answer in _YES:
                self.stage = "optional"
                self.queue = [o["key"] for o in self.guide["optional"]]
                return self._next_question()
            return self._tool("create_material", draft=dict(self.draft))

        if self.stage == "duplicates":
            if answer in _NEW:
                return self._tool("record_duplicate_decision", decision="proceed")
            if answer in _CANCEL:
                return self._tool("record_duplicate_decision", decision="cancel")
            if answer.isdigit() and 1 <= int(answer) <= len(self.candidates):
                number = self.candidates[int(answer) - 1]["material_number"]
                return self._tool("record_duplicate_decision", decision="use_existing",
                                  material_number=number)
            return self._say(self._t("dup_question"))

        if self.stage == "dup_error":
            if answer in _YES:
                return self._tool("record_duplicate_decision", decision="skip_check")
            if answer in _NO:
                return self._tool("search_duplicates", description=self.draft["description"],
                                  material_type=self.draft["material_type"],
                                  material_group=self.draft["material_group"])
            return self._say(self._t("dup_error", error="-"))

        if self.stage == "choose_fix":
            if answer in ("tekrar", "retry"):
                return self._tool("create_material", draft=dict(self.draft))
            key = answer.strip()
            if key in mt.FIELDS and key != "material_type":
                self.stage = "fix"
                self.draft.pop(key, None)
                return self._ask(key)
            return self._say(self._t("unknown_key"))

        return self._say(self._t("done"))

    def _on_tool_result(self, result: dict[str, Any]) -> LLMResponse:
        stage = self.stage
        if stage == "await:search_duplicates":
            prefix, self._prefix = self._prefix, ""
            if result["_is_error"]:
                self.stage = "dup_error"
                return self._say(self._t("dup_error", error=result.get("error", "")))
            if result["duplicates_found"] == 0:
                self._prefix = prefix
                return self._tool("record_duplicate_decision", decision="proceed")
            self.stage = "duplicates"
            self.candidates = result["candidates"]
            lines = [prefix, ""] if prefix else []
            lines += [self._t("dups"), ""]
            lines += [self._t("dup_line", i=i, **c) for i, c in enumerate(self.candidates, 1)]
            return self._say("\n".join([*lines, "", self._t("dup_question")]))

        if stage == "await:record_duplicate_decision":
            decision = result.get("recorded")
            if decision == "use_existing":
                self.stage = "done"
                return self._say(self._t("use_existing", number=result["material_number"]))
            if decision == "cancel":
                self.stage = "done"
                return self._say(self._t("cancelled"))
            no_dups = self._t("no_dups") if not self.candidates and decision == "proceed" else ""
            self._prefix = "\n\n".join(p for p in (self._prefix, no_dups) if p)
            return self._tool("get_material_type_fields", material_type=self.draft["material_type"],
                              language=self.language)

        if stage == "await:get_material_type_fields":
            self.guide = result
            self.stage = "mandatory"
            self.queue = [f["key"] for f in result["mandatory"]]
            if "description_language" not in self.draft:
                self.draft["description_language"] = self.language or "TR"
            prefix, self._prefix = self._prefix, ""
            return self._next_question(prefix)

        if stage == "await:create_material":
            if result["_is_error"]:
                self.stage = "choose_fix"
                return self._say(self._t("create_error", error=result.get("error", "")))
            if result.get("status") == "created":
                self.stage = "done"
                return self._say(self._t("created", number=result["material_number"]))
            self.stage = "choose_fix"
            return self._say(self._t("declined", keys=", ".join(sorted(self.draft))))

        return self._say(self._t("done"))
