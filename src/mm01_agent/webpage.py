"""Builds the single-file web page (UI + engine + matrix data inlined).

The same page runs in two modes:

* served by ``mm01-web`` (``server=True``): the browser talks to the Python agent;
* standalone (``server=False``): the in-browser PoC engine runs everything, so the
  file can be hosted anywhere or opened directly, with no install.
"""

from __future__ import annotations

import json
from importlib import resources

from .material_types import export_for_browser
from .sap_client import demo_products
from .scenarios import SCENARIOS


def _read(name: str) -> str:
    return resources.files("mm01_agent").joinpath("static", name).read_text(encoding="utf-8")


def page_data() -> dict:
    return {**export_for_browser(), "products": [p.to_dict() for p in demo_products()],
            "scenarios": SCENARIOS}


def render_page(*, server: bool) -> str:
    html = _read("index.html")
    data = json.dumps(page_data(), ensure_ascii=False).replace("</", "<\\/")
    engine = _read("engine.js").replace("</script", "<\\/script")
    for marker, value in (("/*__MM01_DATA__*/null", data),
                          ("/*__MM01_SERVER__*/false", "true" if server else "false"),
                          ("/*__MM01_ENGINE__*/", engine)):
        if marker not in html:
            raise RuntimeError(f"marker {marker} missing from index.html")
        html = html.replace(marker, value, 1)
    return html
