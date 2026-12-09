"""Duplicate material detection (GER-02).

Priority, from the original duplicate-check skill:

1. exact EAN/GTIN match
2. exact manufacturer part number match
3. similar description (fuzzy, top 5)
4. same material type + material group (only listed when the description is
   also somewhat similar, otherwise every material in the group would show up)
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from .sap_client import ProductClient, ProductSummary

DESCRIPTION_THRESHOLD = 0.6
GROUP_THRESHOLD = 0.4
MAX_DESCRIPTION_HITS = 5

_TR_FOLD = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")


def fold(text: str) -> str:
    """Lower-case and strip accents so 'Çelik' and 'celik' compare equal."""
    text = text.translate(_TR_FOLD)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text).strip().lower()


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, fold(a), fold(b)).ratio()


def search_terms(description: str) -> list[str]:
    """Pick the longest words of a description as server-side search terms.

    SAP's ``substringof`` is case-sensitive on most systems, so we send each
    term as typed, capitalised and upper-case.
    """
    words = sorted({w for w in re.split(r"[\s\-]+", description) if len(w) >= 3},
                   key=len, reverse=True)[:2]
    terms: list[str] = []
    for w in words:
        for variant in (w, w.capitalize(), w.upper(), w.lower()):
            if variant not in terms:
                terms.append(variant)
    return terms


@dataclass(frozen=True)
class Candidate:
    product: ProductSummary
    reason: str
    score: float

    def to_dict(self) -> dict[str, object]:
        return {**self.product.to_dict(), "match_reason": self.reason,
                "similarity": round(self.score, 2)}


def find_duplicates(client: ProductClient, *, description: str, material_type: str,
                    material_group: str, ean: str | None = None,
                    manufacturer_part_number: str | None = None) -> list[Candidate]:
    found: dict[str, Candidate] = {}

    def add(product: ProductSummary, reason: str, score: float) -> None:
        if product.product not in found:
            found[product.product] = Candidate(product, reason, score)

    if ean:
        for p in client.find_by_ean(ean):
            add(p, "ean_exact", 1.0)
    if manufacturer_part_number:
        for p in client.find_by_manufacturer_part_number(manufacturer_part_number):
            add(p, "manufacturer_part_number_exact", 1.0)

    by_description: dict[str, ProductSummary] = {}
    for term in search_terms(description):
        for p in client.find_by_description(term):
            by_description.setdefault(p.product, p)
    scored = sorted(((similarity(description, p.description), p) for p in by_description.values()),
                    key=lambda x: x[0], reverse=True)
    for score, p in [s for s in scored if s[0] >= DESCRIPTION_THRESHOLD][:MAX_DESCRIPTION_HITS]:
        add(p, "description_similar", score)

    for p in client.find_by_type_and_group(material_type, material_group):
        score = similarity(description, p.description)
        if score >= GROUP_THRESHOLD:
            add(p, "same_type_and_group", score)

    order = {"ean_exact": 0, "manufacturer_part_number_exact": 1,
             "description_similar": 2, "same_type_and_group": 3}
    return sorted(found.values(), key=lambda c: (order[c.reason], -c.score))
