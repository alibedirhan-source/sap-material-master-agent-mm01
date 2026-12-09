import json

import httpx
import pytest

from mm01_agent.material_types import validate
from mm01_agent.sap_client import ODataProductClient, SapError, build_create_payload
from tests.conftest import FERT_DRAFT


def make_client(handler):
    return ODataProductClient("https://s4.example.com", username="u", password="p",
                              sap_client="100", transport=httpx.MockTransport(handler))


def test_payload_mapping():
    values = validate({**FERT_DRAFT, "gross_weight": "2,5", "ean": "8690000000012",
                       "sales_organization": "1010", "distribution_channel": "10",
                       "sales_unit": "EA"}).values
    p = build_create_payload(values)
    assert p["ProductType"] == "FERT"
    assert p["to_Description"]["results"][0] == {"Language": "TR",
                                                 "ProductDescription": "Dalgıç Pompa 3kW"}
    assert p["to_Plant"]["results"][0] == {"Plant": "1010", "MRPType": "PD", "ProcurementType": "E"}
    assert p["to_Valuation"]["results"][0]["ValuationClass"] == "7920"
    assert p["GrossWeight"] == "2.5" and p["WeightUnit"] == "KG"
    assert p["to_SalesDelivery"]["results"][0]["SalesMeasureUnit"] == "EA"
    assert "Product" not in p  # internal numbering


def test_search_builds_odata_filter():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = request.url
        return httpx.Response(200, json={"d": {"results": [{
            "Product": "123", "ProductType": "ROH", "ProductGroup": "001",
            "ProductStandardID": "", "to_Description": {"results": [
                {"Language": "EN", "ProductDescription": "Screw"}]}}]}})

    found = make_client(handler).find_by_type_and_group("ROH", "0'1")
    assert found[0].description == "Screw"
    params = dict(seen["url"].params)
    assert params["$filter"] == "ProductType eq 'ROH' and ProductGroup eq '0''1'"
    assert params["sap-client"] == "100"


def test_create_fetches_csrf_then_posts():
    calls = []

    def handler(request: httpx.Request):
        calls.append((request.method, request.url.path, request.headers.get("x-csrf-token")))
        if request.method == "GET":
            return httpx.Response(200, headers={"x-csrf-token": "tok123"}, json={})
        body = json.loads(request.content)
        return httpx.Response(201, json={"d": {"Product": "40000099", **body}})

    number = make_client(handler).create_product({"ProductType": "FERT"})
    assert number == "40000099"
    assert calls[0] == ("GET", "/sap/opu/odata/sap/API_PRODUCT_SRV/", "Fetch")
    assert calls[1] == ("POST", "/sap/opu/odata/sap/API_PRODUCT_SRV/A_Product", "tok123")


def test_create_error_is_parsed():
    def handler(request: httpx.Request):
        if request.method == "GET":
            return httpx.Response(200, headers={"x-csrf-token": "t"})
        return httpx.Response(400, json={"error": {"code": "M3/305",
                                                   "message": {"value": "Plant 9999 does not exist"}}})

    with pytest.raises(SapError) as err:
        make_client(handler).create_product({})
    assert err.value.code == "M3/305"
    assert "Plant 9999" in str(err.value)


def test_connection_error_becomes_sap_error():
    def handler(request):
        raise httpx.ConnectError("boom")

    with pytest.raises(SapError) as err:
        make_client(handler).find_by_ean("123")
    assert err.value.code == "connection_error"
