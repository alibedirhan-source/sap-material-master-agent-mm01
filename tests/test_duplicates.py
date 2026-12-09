from mm01_agent.duplicates import find_duplicates, fold, search_terms


def test_fold_handles_turkish():
    assert fold("ÇELİK  Vida") == fold("celik vida")


def test_search_terms_case_variants():
    terms = search_terms("Çelik Vida M8x20")
    assert "Çelik" in terms
    assert len(terms) <= 8


def test_ean_match_has_top_priority(sap):
    found = find_duplicates(sap, description="Somun", material_type="ROH",
                            material_group="999", ean="8690000000012")
    assert found[0].product.product == "10000001"
    assert found[0].reason == "ean_exact"


def test_similar_description_found(sap):
    found = find_duplicates(sap, description="Celik Vida M8x25", material_type="ROH",
                            material_group="001")
    numbers = {c.product.product for c in found}
    assert {"10000001", "10000002"} <= numbers


def test_manufacturer_part_number(sap):
    found = find_duplicates(sap, description="Pompa", material_type="FERT",
                            material_group="ZZZ", manufacturer_part_number="CP-5000")
    assert found[0].reason == "manufacturer_part_number_exact"


def test_no_duplicates(sap):
    assert find_duplicates(sap, description="Hidrolik Hortum", material_type="ROH",
                           material_group="HYD") == []
