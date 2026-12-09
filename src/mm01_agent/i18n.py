"""Turkish / English texts that the code itself shows (not the model)."""

from __future__ import annotations

import re

from .material_types import FIELDS, MATERIAL_TYPES

_TR_CHARS = re.compile(r"[çğıöşüÇĞİÖŞÜ]")
_TR_WORDS = {
    "ve", "bir", "bu", "için", "icin", "malzeme", "oluştur", "olustur", "istiyorum",
    "yeni", "evet", "hayır", "hayir", "mal", "grubu", "açıklama", "aciklama", "lütfen",
    "merhaba", "tür", "tur", "türü", "turu", "kaydı", "kaydi", "aç", "ac",
}


_EN_WORDS = {
    "the", "and", "a", "an", "i", "want", "to", "create", "new", "please", "is", "it",
    "yes", "no", "material", "group", "type", "with", "for", "of", "use", "would", "like",
}


def detect_language(text: str) -> str | None:
    """Return 'TR', 'EN', or None when the text gives no clue (e.g. "EA, 1010")."""
    if _TR_CHARS.search(text):
        return "TR"
    words = set(re.findall(r"\w+", text.lower()))
    tr, en = len(words & _TR_WORDS), len(words & _EN_WORDS)
    if tr > en:
        return "TR"
    if en > tr:
        return "EN"
    return None


TEXTS = {
    "summary_title": {"TR": "MALZEME OLUŞTURMA ÖZETİ", "EN": "MATERIAL CREATION SUMMARY"},
    "type": {"TR": "Tür", "EN": "Type"},
    "duplicates_note": {
        "TR": "Not: Benzer malzemeler bulunmakla birlikte, isteğiniz üzerine yeni kayıt oluşturulacaktır.",
        "EN": "Note: Similar materials exist, but a new record will be created as requested.",
    },
    "duplicates_skipped": {
        "TR": "Not: Mükerrer kontrol isteğiniz üzerine atlandı.",
        "EN": "Note: The duplicate check was skipped at your request.",
    },
    "confirm_question": {
        "TR": "Bu bilgilerle SAP'ta malzeme oluşturulsun mu? (evet/hayır)",
        "EN": "Create this material in SAP? (yes/no)",
    },
    "material_number_line": {
        "TR": "Oluşturulan malzeme numarası: {number}",
        "EN": "Created material number: {number}",
    },
}

YES = {"e", "evet", "y", "yes", "ok", "tamam", "onay", "onaylıyorum", "onayliyorum"}


def t(key: str, language: str, **kwargs: str) -> str:
    return TEXTS[key]["TR" if language == "TR" else "EN"].format(**kwargs)


def render_summary(values: dict[str, str], language: str, *, duplicates_found: int,
                   duplicate_check_skipped: bool) -> str:
    """Build the confirmation summary from validated values (never from model text)."""
    tr = language == "TR"
    mtype = MATERIAL_TYPES[values["material_type"]]
    lines = ["=" * 50, t("summary_title", language), "=" * 50,
             f"{t('type', language)}: {mtype.code} — {mtype.name_tr if tr else mtype.name_en}"]
    for key in (*mtype.mandatory, *mtype.optional):
        if key in values and key != "material_type":
            fdef = FIELDS[key]
            lines.append(f"  {fdef.label_tr if tr else fdef.label_en}: {values[key]}")
    if duplicate_check_skipped:
        lines.append(t("duplicates_skipped", language))
    elif duplicates_found:
        lines.append(t("duplicates_note", language))
    lines.append("=" * 50)
    return "\n".join(lines)
