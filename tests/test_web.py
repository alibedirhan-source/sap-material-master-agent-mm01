"""Web UI: the local server API, the in-browser engine and the standalone page."""

import json
import shutil
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

from mm01_agent.web import serve
from mm01_agent.webpage import page_data, render_page

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def server():
    srv = serve(port=0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def test_page_is_served_in_server_mode(server):
    with urllib.request.urlopen(server + "/", timeout=10) as r:
        html = r.read().decode()
    assert "const SERVER = true;" in html
    assert "/*__MM01" not in html


def test_full_flow_through_http(server):
    s = post(server, "/api/session", {})["session_id"]
    answers = ["Yeni malzeme oluşturmak istiyorum", "HAWA", "TICARI", "Hidrolik Hortum 1 Metre",
               "M", "M", "1010", "1010", "10", "3100", "hayır"]
    for a in answers:
        event = post(server, "/api/message", {"session_id": s, "text": a})
    assert event["type"] == "confirm"
    assert "MALZEME OLUŞTURMA ÖZETİ" in event["summary"]
    assert event["draft"]["material_type"] == "HAWA"
    done = post(server, "/api/confirm", {"session_id": s, "approved": True})
    assert done["type"] == "reply"
    assert done["created_material"] == "40000001"
    assert all(m["status"] == "achieved" for m in done["milestones"])
    assert any(m["material_number"] == "40000001" for m in done["materials"])


def test_unknown_session_is_404(server):
    with pytest.raises(urllib.error.HTTPError) as err:
        post(server, "/api/message", {"session_id": "nope", "text": "hi"})
    assert err.value.code == 404


def test_standalone_page_is_up_to_date():
    result = subprocess.run([sys.executable, "scripts/build_web.py", "--check"], cwd=ROOT,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    html = render_page(server=False)
    assert "const SERVER = false;" in html and "class LocalEngine" in html


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_browser_engine_matches_python_behaviour(tmp_path):
    data_file = tmp_path / "data.json"
    data_file.write_text(json.dumps(page_data(), ensure_ascii=False), encoding="utf-8")
    out = subprocess.run(["node", str(ROOT / "tests/js/engine_scenarios.js"),
                          str(ROOT / "src/mm01_agent/static/engine.js"), str(data_file)],
                         capture_output=True, text=True, check=True)
    r = json.loads(out.stdout)

    h = r["helpers"]
    assert h["sim_same"] == 1 and h["sim_diff"] < 0.4
    assert (h["lang_tr"], h["lang_en"], h["lang_none"]) == ("TR", "EN", None)
    assert h["ean_ok"] is None and "check digit" in h["ean_bad"]

    happy = r["happy"]
    assert happy["created"] == "40000001"
    assert "benzer kayıt bulunamadı" in happy["out"][3]
    assert any(isinstance(o, dict) and "MALZEME OLUŞTURMA ÖZETİ" in o["summary"] for o in happy["out"])
    assert set(happy["milestones"].values()) == {"achieved"}

    assert "geçersiz" in r["invalid"]["out"][1]

    dup = r["duplicate"]
    assert "10000001" in dup["out"][3]
    assert "10000001 numaralı mevcut malzemeyi seçtiniz" in dup["out"][4]
    assert dup["milestones"]["M2"] == "achieved" and dup["milestones"]["M4"] == "missed"

    fix = r["decline_fix"]
    assert any(isinstance(o, str) and "Nothing was saved" in o for o in fix["out"])
    assert fix["draft"]["plant"] == "1020" and fix["created"] == "40000001"

    sc = r["scenarios"]
    for i in (0, 1, 3, 5):
        assert sc[i]["created"] == "40000001", sc[i]["out"]
        assert set(sc[i]["milestones"].values()) == {"achieved"}
    assert "30000002" in sc[2]["out"][0] and "Vida" not in sc[2]["out"][0]
    assert "kaydedilmedi" in sc[3]["out"][0]
    first = sc[4]["out"][0]
    assert "3 hata var" in first and "2. Mal grubu: zorunlu alan boş" in first
    assert "Industry sector" in sc[5]["out"][0]
