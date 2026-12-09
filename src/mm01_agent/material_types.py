"""Material-type matrix and field validation.

This module is the single source of truth for which fields the agent asks for,
per SAP material type, and how each value is validated. The Markdown reference
``docs/material-type-matrix.md`` is generated from it with
``python scripts/gen_matrix_doc.py`` and a test fails if the two drift apart.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

# --------------------------------------------------------------------------- #
# Field definitions
# --------------------------------------------------------------------------- #

Validator = Callable[[str], str | None]
"""Takes a normalised string value, returns an error message (EN) or None."""


# Every validator carries a ``rule`` attribute: plain data describing it, so the
# browser-only PoC page (static/index.html) applies exactly the same checks.


def _with_rule(fn: Validator, **rule: Any) -> Validator:
    fn.rule = rule  # type: ignore[attr-defined]
    return fn


def _regex(pattern: str, message: str) -> Validator:
    compiled = re.compile(pattern)

    def check(value: str) -> str | None:
        return None if compiled.fullmatch(value) else message

    return _with_rule(check, kind="regex", pattern=pattern, message=message)


def _one_of(values: set[str], message: str) -> Validator:
    full = f"{message} Allowed: {', '.join(sorted(values))}."

    def check(value: str) -> str | None:
        return None if value in values else full

    return _with_rule(check, kind="enum", values=sorted(values), message=full)


def _positive_decimal(value: str) -> str | None:  # rule: decimal
    try:
        number = Decimal(value.replace(",", "."))
    except InvalidOperation:
        return "Must be a number (decimal allowed)."
    if number < 0:
        return "Must not be negative."
    return None


def _non_negative_int(value: str) -> str | None:
    return None if value.isdigit() else "Must be a whole number of days."


def _ean(value: str) -> str | None:
    if not value.isdigit() or len(value) not in (8, 12, 13, 14):
        return "EAN/GTIN must be 8, 12, 13 or 14 digits."
    digits = [int(d) for d in value]
    check = digits.pop()
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits)))
    if (10 - total % 10) % 10 != check:
        return "EAN/GTIN check digit is wrong."
    return None


_with_rule(_positive_decimal, kind="decimal")
_with_rule(_non_negative_int, kind="int")
_with_rule(_ean, kind="ean")

# Description: SAP short text is 40 chars. Letters (incl. Turkish), digits,
# space and hyphen only, as defined in the original material-type-fields skill.
_DESCRIPTION_RE = re.compile(r"[0-9A-Za-zÇĞİÖŞÜçğıöşü \-]{1,40}")


def _description(value: str) -> str | None:
    if not value:
        return "Description must not be empty."
    if len(value) > 40:
        return f"Description is {len(value)} characters; SAP allows at most 40."
    if not _DESCRIPTION_RE.fullmatch(value):
        return "Description may only contain letters, digits, spaces and hyphens."
    return None


_with_rule(_description, kind="description", pattern=_DESCRIPTION_RE.pattern)


UNITS_OF_MEASURE = {
    "EA", "PC", "KG", "G", "TO", "L", "ML", "M", "CM", "MM", "M2", "M3",
    "HR", "MIN", "DAY", "AU", "PAL", "CRT", "BOT", "ST", "SET", "PAK", "ROL",
}
MRP_TYPES = {"PD", "VB", "VM", "V1", "V2", "ND", "X0", "M0", "M1", "M2", "M3", "M4", "R1"}
INDUSTRY_SECTORS = {"M", "A", "C", "P", "1", "B", "F"}

UPPER = "upper"  # normalisation: strip + upper-case
TEXT = "text"  # normalisation: strip only


@dataclass(frozen=True)
class FieldDef:
    key: str
    label_tr: str
    label_en: str
    validator: Validator
    sap_target: str
    """``Entity.Property`` in API_PRODUCT_SRV the value is written to."""
    hint: str = ""
    normalise: str = UPPER
    requires: tuple[str, ...] = ()
    """Other fields that must be present whenever this one is filled."""


FIELDS: dict[str, FieldDef] = {
    f.key: f
    for f in [
        FieldDef("description", "Malzeme kısa metni", "Material description",
                 _description, "A_ProductDescription.ProductDescription",
                 "1-40 chars, letters/digits/space/hyphen", normalise=TEXT),
        FieldDef("description_language", "Açıklama dili", "Description language",
                 _one_of({"TR", "EN"}, "Language must be TR or EN."),
                 "A_ProductDescription.Language", "TR or EN"),
        FieldDef("material_type", "Malzeme türü", "Material type",
                 _one_of({"FERT", "ROH", "HALB", "HAWA", "DIEN", "VERP"}, "Unsupported material type."),
                 "A_Product.ProductType", "FERT, ROH, HALB, HAWA, DIEN, VERP"),
        FieldDef("material_group", "Mal grubu", "Material group",
                 _regex(r"[A-Z0-9_\-]{1,9}", "Material group must be 1-9 letters/digits."),
                 "A_Product.ProductGroup", "1-9 chars, e.g. 001, YBFA01"),
        FieldDef("base_unit", "Temel ölçü birimi", "Base unit of measure",
                 _one_of(UNITS_OF_MEASURE, "Unknown SAP unit of measure."),
                 "A_Product.BaseUnit", "e.g. EA, PC, KG, L, HR, AU, PAL"),
        FieldDef("industry_sector", "Endüstri sektörü", "Industry sector",
                 _one_of(INDUSTRY_SECTORS, "Unknown industry sector."),
                 "A_Product.IndustrySector", "M mechanical, A plant eng., C chemical, P pharma, 1 retail"),
        FieldDef("plant", "Üretim yeri", "Plant",
                 _regex(r"[A-Z0-9]{4}", "Plant must be exactly 4 letters/digits."),
                 "A_ProductPlant.Plant (also valuation area)", "4 chars, e.g. 1010"),
        FieldDef("mrp_type", "MRP tipi", "MRP type",
                 _one_of(MRP_TYPES, "Unknown MRP type."),
                 "A_ProductPlant.MRPType", "PD MRP, VB reorder point, ND no planning"),
        FieldDef("procurement_type", "Temin tipi", "Procurement type",
                 _one_of({"E", "F", "X"}, "Procurement type must be E, F or X."),
                 "A_ProductPlant.ProcurementType", "E in-house, F external, X both"),
        FieldDef("purchasing_group", "Satın alma grubu", "Purchasing group",
                 _regex(r"[A-Z0-9]{3}", "Purchasing group must be exactly 3 letters/digits."),
                 "A_ProductPlant.PurchasingGroup", "3 chars, e.g. 001"),
        FieldDef("valuation_class", "Değerleme sınıfı", "Valuation class",
                 _regex(r"\d{4}", "Valuation class must be 4 digits."),
                 "A_ProductValuation.ValuationClass",
                 "4 digits, e.g. 7920 FERT, 3000 ROH, 7900 HALB, 3100 HAWA"),
        FieldDef("sales_organization", "Satış organizasyonu", "Sales organization",
                 _regex(r"[A-Z0-9]{4}", "Sales organization must be exactly 4 letters/digits."),
                 "A_ProductSalesDelivery.ProductSalesOrg", "4 chars, e.g. 1010",
                 requires=("distribution_channel",)),
        FieldDef("distribution_channel", "Dağıtım kanalı", "Distribution channel",
                 _regex(r"[A-Z0-9]{2}", "Distribution channel must be exactly 2 letters/digits."),
                 "A_ProductSalesDelivery.ProductDistributionChnl", "2 chars, e.g. 10",
                 requires=("sales_organization",)),
        # ---- optional fields -------------------------------------------- #
        FieldDef("gross_weight", "Brüt ağırlık (kg)", "Gross weight (kg)", _positive_decimal,
                 "A_Product.GrossWeight (+ WeightUnit=KG)", "number, kg"),
        FieldDef("net_weight", "Net ağırlık (kg)", "Net weight (kg)", _positive_decimal,
                 "A_Product.NetWeight (+ WeightUnit=KG)", "number, kg"),
        FieldDef("volume", "Hacim (L)", "Volume (L)", _positive_decimal,
                 "A_Product.MaterialVolume (+ VolumeUnit=L)", "number, litres"),
        FieldDef("ean", "EAN / barkod", "EAN / barcode", _ean,
                 "A_Product.ProductStandardID", "8/12/13/14 digits with valid check digit"),
        FieldDef("manufacturer_part_number", "Üretici parça no", "Manufacturer part number",
                 _regex(r".{1,40}", "At most 40 characters."),
                 "A_Product.ProductManufacturerNumber", "up to 40 chars", normalise=TEXT),
        FieldDef("storage_conditions", "Depolama koşulu", "Storage conditions",
                 _regex(r"[A-Z0-9]{1,2}", "Storage condition is a 1-2 char code."),
                 "A_ProductStorage.StorageConditions", "1-2 char code"),
        FieldDef("planned_delivery_days", "Planlı teslim süresi (gün)", "Planned delivery time (days)",
                 _non_negative_int, "A_ProductSupplyPlanning.PlannedDeliveryDurationInDays",
                 "whole days", requires=("plant",)),
        FieldDef("in_house_production_days", "Üretim süresi (gün)", "In-house production time (days)",
                 _non_negative_int, "A_ProductSupplyPlanning.InHouseProductionTime",
                 "whole days", requires=("plant",)),
        FieldDef("lot_size", "Parti büyüklüğü yöntemi", "Lot sizing procedure",
                 _regex(r"[A-Z0-9]{2}", "Lot sizing procedure is a 2 char code, e.g. EX."),
                 "A_ProductSupplyPlanning.LotSizingProcedure", "e.g. EX lot-for-lot, FX fixed",
                 requires=("plant",)),
        FieldDef("sales_unit", "Satış ölçü birimi", "Sales unit of measure",
                 _one_of(UNITS_OF_MEASURE, "Unknown SAP unit of measure."),
                 "A_ProductSalesDelivery.SalesMeasureUnit", "e.g. EA, PC",
                 requires=("sales_organization", "distribution_channel")),
        FieldDef("min_order_quantity", "Minimum sipariş miktarı", "Minimum order quantity",
                 _positive_decimal, "A_ProductSalesDelivery.MinimumOrderQuantity", "number",
                 requires=("sales_organization", "distribution_channel")),
        FieldDef("delivery_plant", "Teslimat üretim yeri", "Delivering plant",
                 _regex(r"[A-Z0-9]{4}", "Delivering plant must be exactly 4 letters/digits."),
                 "A_ProductSalesDelivery.SupplyingPlant", "4 chars",
                 requires=("sales_organization", "distribution_channel")),
        FieldDef("material_number", "Malzeme numarası (harici)", "Material number (external)",
                 _regex(r"[A-Z0-9_\-]{1,40}", "Material number: up to 40 letters/digits."),
                 "A_Product.Product", "leave empty for internal number assignment"),
    ]
}

# Labels a user may type in "label: value" lines (compared case- and accent-insensitively).
FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "material_type": ("malzeme türü", "malzeme turu", "material type", "tür", "type"),
    "material_group": ("mal grubu", "malzeme grubu", "material group", "product group"),
    "description": ("açıklama", "aciklama", "kısa metin", "malzeme kısa metni", "description",
                    "material description", "short text"),
    "description_language": ("açıklama dili", "dil", "description language", "language"),
    "base_unit": ("temel ölçü birimi", "temel olcu birimi", "ölçü birimi", "base unit",
                  "base unit of measure", "unit"),
    "industry_sector": ("endüstri sektörü", "endustri sektoru", "sektör", "industry sector",
                        "industry"),
    "plant": ("üretim yeri", "uretim yeri", "tesis", "plant"),
    "mrp_type": ("mrp tipi", "mrp type"),
    "procurement_type": ("temin tipi", "tedarik tipi", "procurement type"),
    "purchasing_group": ("satın alma grubu", "satinalma grubu", "satin alma grubu",
                         "purchasing group"),
    "valuation_class": ("değerleme sınıfı", "degerleme sinifi", "valuation class"),
    "sales_organization": ("satış organizasyonu", "satis organizasyonu", "sales organization",
                           "sales org"),
    "distribution_channel": ("dağıtım kanalı", "dagitim kanali", "distribution channel"),
    "gross_weight": ("brüt ağırlık", "brut agirlik", "gross weight"),
    "net_weight": ("net ağırlık", "net agirlik", "net weight"),
    "volume": ("hacim", "volume"),
    "ean": ("ean", "barkod", "ean/barkod", "barcode", "gtin"),
    "manufacturer_part_number": ("üretici parça no", "uretici parca no", "manufacturer part number"),
    "storage_conditions": ("depolama koşulu", "depolama kosulu", "storage conditions"),
    "planned_delivery_days": ("planlı teslim süresi", "planli teslim suresi", "planned delivery time"),
    "in_house_production_days": ("üretim süresi", "uretim suresi", "in-house production time"),
    "lot_size": ("parti büyüklüğü", "parti buyuklugu", "lot size", "lot sizing procedure"),
    "sales_unit": ("satış ölçü birimi", "satis olcu birimi", "sales unit"),
    "min_order_quantity": ("minimum sipariş miktarı", "minimum siparis miktari",
                           "minimum order quantity", "moq"),
    "delivery_plant": ("teslimat üretim yeri", "delivering plant", "delivery plant"),
    "material_number": ("malzeme numarası", "malzeme numarasi", "malzeme no", "material number"),
}
# Labels from older specs that are recognised but deliberately not stored.
IGNORED_ALIASES: dict[str, str] = {
    "hesap atama kategorisi": "account_assignment_category",
    "account assignment category": "account_assignment_category",
}

# Fields every type needs before duplicate check (GER-01 / M1).
BASIC_FIELDS = ("material_type", "material_group", "description")


@dataclass(frozen=True)
class MaterialType:
    code: str
    name_tr: str
    name_en: str
    mandatory: tuple[str, ...]
    optional: tuple[str, ...]
    typical_valuation_class: str
    notes: str = ""


_COMMON_MANDATORY = (*BASIC_FIELDS, "base_unit", "description_language", "industry_sector", "plant")
_COMMON_OPTIONAL = ("material_number", "ean", "manufacturer_part_number")

MATERIAL_TYPES: dict[str, MaterialType] = {
    t.code: t
    for t in [
        MaterialType(
            "FERT", "Mamul", "Finished product",
            (*_COMMON_MANDATORY, "mrp_type", "procurement_type", "valuation_class"),
            (*_COMMON_OPTIONAL, "gross_weight", "net_weight", "volume", "storage_conditions",
             "in_house_production_days", "lot_size",
             "sales_organization", "distribution_channel", "sales_unit", "min_order_quantity"),
            "7920",
        ),
        MaterialType(
            "ROH", "Hammadde", "Raw material",
            (*_COMMON_MANDATORY, "mrp_type", "purchasing_group", "valuation_class"),
            (*_COMMON_OPTIONAL, "gross_weight", "net_weight", "storage_conditions",
             "planned_delivery_days", "lot_size"),
            "3000",
        ),
        MaterialType(
            "HALB", "Yarı mamul", "Semi-finished product",
            (*_COMMON_MANDATORY, "mrp_type", "procurement_type", "valuation_class"),
            (*_COMMON_OPTIONAL, "gross_weight", "net_weight", "in_house_production_days", "lot_size"),
            "7900",
        ),
        MaterialType(
            "HAWA", "Ticari mal", "Trading goods",
            (*_COMMON_MANDATORY, "sales_organization", "distribution_channel", "valuation_class"),
            (*_COMMON_OPTIONAL, "gross_weight", "net_weight", "volume", "sales_unit",
             "min_order_quantity", "delivery_plant", "purchasing_group"),
            "3100",
        ),
        MaterialType(
            "DIEN", "Hizmet", "Service",
            (*_COMMON_MANDATORY, "valuation_class"),
            ("material_number", "purchasing_group"),
            "5000",
            notes="Account assignment category (K/P) from the old skill belongs to the purchase "
                  "order, not the material master, so it is not asked here.",
        ),
        MaterialType(
            "VERP", "Ambalaj malzemesi", "Packaging material",
            (*_COMMON_MANDATORY, "valuation_class"),
            (*_COMMON_OPTIONAL, "gross_weight", "net_weight", "volume", "purchasing_group"),
            "3200",
            notes="Packaging material type and stacking factor from the old skill are not exposed "
                  "by API_PRODUCT_SRV for create and are left out.",
        ),
    ]
}


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #


@dataclass
class ValidationResult:
    material_type: str | None
    values: dict[str, str] = field(default_factory=dict)
    """Normalised values of all fields that passed validation."""
    errors: dict[str, str] = field(default_factory=dict)
    missing_basic: list[str] = field(default_factory=list)
    missing_mandatory: list[str] = field(default_factory=list)
    unknown_fields: list[str] = field(default_factory=list)

    @property
    def basic_complete(self) -> bool:
        basic_errors = [k for k in self.errors if k in BASIC_FIELDS]
        return not self.missing_basic and not basic_errors

    @property
    def is_complete(self) -> bool:
        return not self.errors and not self.missing_mandatory and not self.unknown_fields

    def to_dict(self) -> dict[str, Any]:
        return {
            "material_type": self.material_type,
            "valid_values": self.values,
            "errors": self.errors,
            "missing_basic_fields": self.missing_basic,
            "missing_mandatory_fields": self.missing_mandatory,
            "fields_not_allowed_for_type": self.unknown_fields,
            "basic_info_complete": self.basic_complete,
            "ready_to_create": self.is_complete,
        }


def normalise(key: str, raw: Any) -> str:
    text = "" if raw is None else str(raw).strip()
    fdef = FIELDS.get(key)
    if fdef and fdef.normalise == UPPER:
        text = text.upper()
    return text


def validate(draft: Mapping[str, Any]) -> ValidationResult:
    """Validate a (possibly partial) material draft.

    Empty values are treated as "not provided". Fields that do not belong to
    the chosen material type are reported instead of silently dropped.
    """
    values = {k: normalise(k, v) for k, v in draft.items() if normalise(k, v) != ""}
    mtype_code = values.get("material_type")
    result = ValidationResult(material_type=mtype_code)

    for key, value in values.items():
        fdef = FIELDS.get(key)
        if fdef is None:
            result.unknown_fields.append(key)
            continue
        error = fdef.validator(value)
        if error:
            result.errors[key] = error
        else:
            result.values[key] = value

    result.missing_basic = [k for k in BASIC_FIELDS if k not in values]

    mtype = MATERIAL_TYPES.get(mtype_code or "")
    if mtype is None:
        # Without a valid type we only know about the basic fields.
        return result

    allowed = set(mtype.mandatory) | set(mtype.optional)
    for key in list(result.values):
        if key not in allowed:
            result.unknown_fields.append(key)
            del result.values[key]
    result.missing_mandatory = [k for k in mtype.mandatory if k not in values]

    for key in list(result.values):
        for dep in FIELDS[key].requires:
            if dep not in values:
                result.errors[key] = f"Needs '{dep}' as well."
                del result.values[key]
                break
    return result


def export_for_browser() -> dict[str, Any]:
    """The matrix and validation rules as plain data for the browser-only page."""
    return {
        "basic_fields": list(BASIC_FIELDS),
        "aliases": {k: list(v) for k, v in FIELD_ALIASES.items()},
        "ignored_aliases": IGNORED_ALIASES,
        "fields": {
            k: {"label_tr": f.label_tr, "label_en": f.label_en, "hint": f.hint,
                "normalise": f.normalise, "requires": list(f.requires),
                "rule": f.validator.rule}  # type: ignore[attr-defined]
            for k, f in FIELDS.items()
        },
        "types": {
            c: {"name_tr": t.name_tr, "name_en": t.name_en, "mandatory": list(t.mandatory),
                "optional": list(t.optional), "typical_valuation_class": t.typical_valuation_class}
            for c, t in MATERIAL_TYPES.items()
        },
    }


def field_guide(material_type: str, language: str = "EN") -> dict[str, Any]:
    """Describe the mandatory and optional fields of a type for the model."""
    mtype = MATERIAL_TYPES.get(material_type.strip().upper())
    if mtype is None:
        return {"error": f"Unsupported material type '{material_type}'.",
                "supported_types": sorted(MATERIAL_TYPES)}
    tr = language.upper() == "TR"

    def describe(key: str) -> dict[str, str]:
        f = FIELDS[key]
        return {"key": key, "label": f.label_tr if tr else f.label_en, "hint": f.hint}

    return {
        "material_type": mtype.code,
        "name": mtype.name_tr if tr else mtype.name_en,
        "mandatory": [describe(k) for k in mtype.mandatory],
        "optional": [describe(k) for k in mtype.optional],
        "typical_valuation_class": mtype.typical_valuation_class,
        "notes": mtype.notes,
    }
