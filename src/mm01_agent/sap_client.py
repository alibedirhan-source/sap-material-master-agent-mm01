"""SAP S/4HANA Product Master (API_PRODUCT_SRV, OData v2) client.

Only two capabilities are exposed: *search* (read) and *create*. Update and
delete are deliberately not implemented, matching the PRD scope.

Two implementations share the :class:`ProductClient` protocol:

* :class:`ODataProductClient` talks HTTP to a real S/4HANA system.
  UNDER DEVELOPMENT: not yet tested against a live system; only used with
  ``--live-sap``.
* :class:`InMemoryProductClient` is a fake for demos and tests (PoC default).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

SERVICE_PATH = "/sap/opu/odata/sap/API_PRODUCT_SRV"


@dataclass(frozen=True)
class ProductSummary:
    product: str
    description: str
    product_type: str
    product_group: str
    ean: str = ""
    manufacturer_part_number: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "material_number": self.product,
            "description": self.description,
            "material_type": self.product_type,
            "material_group": self.product_group,
            "ean": self.ean,
            "manufacturer_part_number": self.manufacturer_part_number,
        }


class SapError(Exception):
    """Raised when SAP returns an error. ``code`` is the SAP message code."""

    def __init__(self, message: str, code: str = "", status: int | None = None):
        super().__init__(message)
        self.code = code or (str(status) if status else "unknown")
        self.status = status


class ProductClient(Protocol):
    def find_by_ean(self, ean: str) -> list[ProductSummary]: ...

    def find_by_manufacturer_part_number(self, mpn: str) -> list[ProductSummary]: ...

    def find_by_type_and_group(self, product_type: str, product_group: str,
                               top: int = 100) -> list[ProductSummary]: ...

    def find_by_description(self, text: str, top: int = 100) -> list[ProductSummary]: ...

    def create_product(self, payload: dict[str, Any]) -> str:
        """Create a product with a deep-insert payload; return the material number."""
        ...


# --------------------------------------------------------------------------- #
# Payload mapping
# --------------------------------------------------------------------------- #


def build_create_payload(values: dict[str, str]) -> dict[str, Any]:
    """Map validated agent fields to an API_PRODUCT_SRV deep-insert body.

    Field names follow the published API_PRODUCT_SRV metadata. Systems differ
    in which plant-level entities accept deep insert; check ``$metadata`` of
    the target system before go-live.
    """
    v = values
    payload: dict[str, Any] = {
        "ProductType": v["material_type"],
        "ProductGroup": v["material_group"],
        "BaseUnit": v["base_unit"],
        "IndustrySector": v["industry_sector"],
        "to_Description": {"results": [
            {"Language": v["description_language"], "ProductDescription": v["description"]},
        ]},
    }
    if "material_number" in v:
        payload["Product"] = v["material_number"]
    if "ean" in v:
        payload["ProductStandardID"] = v["ean"]
    if "manufacturer_part_number" in v:
        payload["ProductManufacturerNumber"] = v["manufacturer_part_number"]
    if "gross_weight" in v or "net_weight" in v:
        payload["WeightUnit"] = "KG"
        if "gross_weight" in v:
            payload["GrossWeight"] = v["gross_weight"].replace(",", ".")
        if "net_weight" in v:
            payload["NetWeight"] = v["net_weight"].replace(",", ".")
    if "volume" in v:
        payload["MaterialVolume"] = v["volume"].replace(",", ".")
        payload["VolumeUnit"] = "L"
    if "storage_conditions" in v:
        payload["to_ProductStorage"] = {"StorageConditions": v["storage_conditions"]}

    plant = v["plant"]
    plant_entry: dict[str, Any] = {"Plant": plant}
    for key, prop in (("mrp_type", "MRPType"), ("procurement_type", "ProcurementType"),
                      ("purchasing_group", "PurchasingGroup")):
        if key in v:
            plant_entry[prop] = v[key]
    supply: dict[str, Any] = {}
    for key, prop in (("planned_delivery_days", "PlannedDeliveryDurationInDays"),
                      ("in_house_production_days", "InHouseProductionTime"),
                      ("lot_size", "LotSizingProcedure")):
        if key in v:
            supply[prop] = v[key]
    if supply:
        plant_entry["to_ProductSupplyPlanning"] = {"Plant": plant, **supply}
    payload["to_Plant"] = {"results": [plant_entry]}

    if "valuation_class" in v:
        payload["to_Valuation"] = {"results": [
            {"ValuationArea": plant, "ValuationType": "", "ValuationClass": v["valuation_class"]},
        ]}

    if "sales_organization" in v:
        sales: dict[str, Any] = {
            "ProductSalesOrg": v["sales_organization"],
            "ProductDistributionChnl": v["distribution_channel"],
        }
        for key, prop in (("sales_unit", "SalesMeasureUnit"),
                          ("min_order_quantity", "MinimumOrderQuantity"),
                          ("delivery_plant", "SupplyingPlant")):
            if key in v:
                sales[prop] = v[key].replace(",", ".") if key == "min_order_quantity" else v[key]
        payload["to_SalesDelivery"] = {"results": [sales]}
    return payload


# --------------------------------------------------------------------------- #
# Real OData client
# --------------------------------------------------------------------------- #


def _odata_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _parse_error(response: httpx.Response) -> SapError:
    code, message = "", response.text[:500]
    try:
        err = response.json().get("error", {})
        code = err.get("code", "")
        message = err.get("message", {}).get("value", message)
    except ValueError:
        pass
    return SapError(message, code=code, status=response.status_code)


class ODataProductClient:
    """HTTP client for API_PRODUCT_SRV with CSRF handling."""

    def __init__(self, base_url: str, *, username: str | None = None,
                 password: str | None = None, sap_client: str | None = None,
                 description_language: str = "EN", timeout: float = 30.0,
                 transport: httpx.BaseTransport | None = None):
        params = {"sap-client": sap_client} if sap_client else {}
        auth = httpx.BasicAuth(username, password) if username else None
        self._http = httpx.Client(
            base_url=base_url.rstrip("/") + SERVICE_PATH,
            auth=auth, params=params, timeout=timeout, transport=transport,
            headers={"Accept": "application/json"},
        )
        self._language = description_language

    def close(self) -> None:
        self._http.close()

    # -- reads ------------------------------------------------------------ #

    def _get(self, path: str, params: dict[str, str]) -> list[dict[str, Any]]:
        params = {"$format": "json", **params}
        try:
            response = self._http.get(path, params=params)
        except httpx.HTTPError as exc:
            raise SapError(f"Connection to SAP failed: {exc}", code="connection_error") from exc
        if response.status_code >= 400:
            raise _parse_error(response)
        return response.json().get("d", {}).get("results", [])

    def _products(self, filter_expr: str, top: int) -> list[ProductSummary]:
        rows = self._get("/A_Product", {
            "$filter": filter_expr,
            "$top": str(top),
            "$select": "Product,ProductType,ProductGroup,ProductStandardID,"
                       "ProductManufacturerNumber,to_Description/Language,"
                       "to_Description/ProductDescription",
            "$expand": "to_Description",
        })
        return [self._summary(r) for r in rows]

    def _summary(self, row: dict[str, Any]) -> ProductSummary:
        texts = row.get("to_Description", {}).get("results", [])
        desc = next((t["ProductDescription"] for t in texts if t.get("Language") == self._language),
                    texts[0]["ProductDescription"] if texts else "")
        return ProductSummary(
            product=row.get("Product", ""), description=desc,
            product_type=row.get("ProductType", ""), product_group=row.get("ProductGroup", ""),
            ean=row.get("ProductStandardID", "") or "",
            manufacturer_part_number=row.get("ProductManufacturerNumber", "") or "",
        )

    def find_by_ean(self, ean: str) -> list[ProductSummary]:
        return self._products(f"ProductStandardID eq {_odata_literal(ean)}", 20)

    def find_by_manufacturer_part_number(self, mpn: str) -> list[ProductSummary]:
        return self._products(f"ProductManufacturerNumber eq {_odata_literal(mpn)}", 20)

    def find_by_type_and_group(self, product_type: str, product_group: str,
                               top: int = 100) -> list[ProductSummary]:
        expr = (f"ProductType eq {_odata_literal(product_type)} and "
                f"ProductGroup eq {_odata_literal(product_group)}")
        return self._products(expr, top)

    def find_by_description(self, text: str, top: int = 100) -> list[ProductSummary]:
        rows = self._get("/A_ProductDescription", {
            "$filter": f"substringof({_odata_literal(text)},ProductDescription)",
            "$top": str(top),
        })
        seen: dict[str, ProductSummary] = {}
        for row in rows:
            number = row.get("Product", "")
            if number and number not in seen:
                seen[number] = ProductSummary(number, row.get("ProductDescription", ""), "", "")
        return list(seen.values())

    # -- create ----------------------------------------------------------- #

    def _csrf_token(self) -> str:
        try:
            response = self._http.get("/", headers={"X-CSRF-Token": "Fetch"})
        except httpx.HTTPError as exc:
            raise SapError(f"Connection to SAP failed: {exc}", code="connection_error") from exc
        token = response.headers.get("x-csrf-token")
        if response.status_code >= 400 or not token:
            raise SapError("Could not fetch CSRF token from SAP.", code="csrf_fetch_failed",
                           status=response.status_code)
        return token

    def create_product(self, payload: dict[str, Any]) -> str:
        token = self._csrf_token()
        try:
            response = self._http.post(
                "/A_Product", json=payload,
                headers={"X-CSRF-Token": token, "Content-Type": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise SapError(f"Connection to SAP failed: {exc}", code="connection_error") from exc
        if response.status_code >= 400:
            raise _parse_error(response)
        return response.json().get("d", {}).get("Product", "")


# --------------------------------------------------------------------------- #
# In-memory fake
# --------------------------------------------------------------------------- #


@dataclass
class InMemoryProductClient:
    """Behaves like a tiny SAP system. Used by ``--mock`` and the tests."""

    products: list[ProductSummary] = field(default_factory=list)
    created_payloads: list[dict[str, Any]] = field(default_factory=list)
    fail_with: SapError | None = None
    _numbers: itertools.count = field(default_factory=lambda: itertools.count(40000001))

    def _check(self) -> None:
        if self.fail_with:
            raise self.fail_with

    def find_by_ean(self, ean: str) -> list[ProductSummary]:
        self._check()
        return [p for p in self.products if p.ean == ean]

    def find_by_manufacturer_part_number(self, mpn: str) -> list[ProductSummary]:
        self._check()
        return [p for p in self.products if p.manufacturer_part_number == mpn]

    def find_by_type_and_group(self, product_type: str, product_group: str,
                               top: int = 100) -> list[ProductSummary]:
        self._check()
        return [p for p in self.products
                if p.product_type == product_type and p.product_group == product_group][:top]

    def find_by_description(self, text: str, top: int = 100) -> list[ProductSummary]:
        self._check()
        return [p for p in self.products if text.lower() in p.description.lower()][:top]

    def create_product(self, payload: dict[str, Any]) -> str:
        self._check()
        number = payload.get("Product") or str(next(self._numbers))
        if any(p.product == number for p in self.products):
            raise SapError(f"Material {number} already exists", code="M3/351", status=400)
        self.created_payloads.append(payload)
        self.products.append(ProductSummary(
            product=number,
            description=payload["to_Description"]["results"][0]["ProductDescription"],
            product_type=payload["ProductType"], product_group=payload["ProductGroup"],
            ean=payload.get("ProductStandardID", ""),
            manufacturer_part_number=payload.get("ProductManufacturerNumber", ""),
        ))
        return number


def demo_products() -> list[ProductSummary]:
    """Sample master data for the ``--mock`` mode."""
    return [
        ProductSummary("10000001", "Çelik Vida M8x20", "ROH", "001", ean="8690000000012"),
        ProductSummary("10000002", "Celik Vida M8x30", "ROH", "001"),
        ProductSummary("20000001", "Pompa Gövdesi", "HALB", "PMP01"),
        ProductSummary("30000001", "Santrifüj Pompa 5kW", "FERT", "PMP01",
                       manufacturer_part_number="CP-5000"),
        ProductSummary("50000001", "Karton Koli 40x30x20", "VERP", "PACK"),
        ProductSummary("30000002", "Çelik Levha 2mm Galvanizli", "FERT", "001"),
        ProductSummary("10000003", "Celik Levha 2 mm", "ROH", "001"),
    ]
