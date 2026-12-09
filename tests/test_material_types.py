import pytest

from mm01_agent import material_types as mt
from tests.conftest import FERT_DRAFT


def test_complete_fert_draft_is_ready():
    result = mt.validate(FERT_DRAFT)
    assert result.is_complete, result.to_dict()
    assert result.basic_complete


def test_values_are_normalised():
    result = mt.validate({**FERT_DRAFT, "base_unit": " ea ", "material_type": "fert"})
    assert result.values["base_unit"] == "EA"
    assert result.values["material_type"] == "FERT"
    # descriptions keep their case
    assert result.values["description"] == "Dalgıç Pompa 3kW"


def test_missing_basic_fields_reported():
    result = mt.validate({"material_type": "ROH"})
    assert result.missing_basic == ["material_group", "description"]
    assert not result.basic_complete


@pytest.mark.parametrize("key,value", [
    ("description", "x" * 41),
    ("description", "Vida #8!"),
    ("valuation_class", "79A0"),
    ("procurement_type", "Z"),
    ("base_unit", "XYZ"),
    ("plant", "10"),
    ("ean", "8690000000019"),  # wrong check digit
    ("gross_weight", "heavy"),
])
def test_invalid_values_rejected(key, value):
    result = mt.validate({**FERT_DRAFT, key: value})
    assert key in result.errors
    assert not result.is_complete


def test_fields_outside_type_are_flagged():
    result = mt.validate({**FERT_DRAFT, "purchasing_group": "001"})
    assert "purchasing_group" in result.unknown_fields
    assert not result.is_complete


def test_dependent_fields_need_their_parent():
    result = mt.validate({**FERT_DRAFT, "sales_unit": "EA"})
    assert "sales_unit" in result.errors


@pytest.mark.parametrize("code", list(mt.MATERIAL_TYPES))
def test_every_type_has_consistent_definition(code):
    t = mt.MATERIAL_TYPES[code]
    assert set(mt.BASIC_FIELDS) <= set(t.mandatory)
    assert not set(t.mandatory) & set(t.optional)
    for key in (*t.mandatory, *t.optional):
        assert key in mt.FIELDS


def test_field_guide_language():
    tr = mt.field_guide("roh", "TR")
    en = mt.field_guide("ROH", "EN")
    assert tr["name"] == "Hammadde" and en["name"] == "Raw material"
    assert any(f["key"] == "purchasing_group" for f in tr["mandatory"])
    assert "error" in mt.field_guide("ZZZZ")
