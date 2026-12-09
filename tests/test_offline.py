"""End-to-end PoC flow: offline guided backend + in-memory SAP, no network."""

from mm01_agent.agent import MaterialAgent
from mm01_agent.config import build_llm, build_sap_client
from mm01_agent.offline import OfflineGuidedBackend
from mm01_agent.sap_client import InMemoryProductClient


def run(answers, confirms=(True,), sap=None):
    confirms = list(confirms)
    shown = []

    def confirm(summary, language):
        shown.append(summary)
        return confirms.pop(0)

    agent = MaterialAgent(OfflineGuidedBackend(), sap or build_sap_client(), confirm)
    replies = [agent.send(a) for a in answers]
    agent.finish()
    return agent, replies, shown


def test_defaults_are_offline_and_mock():
    assert isinstance(build_llm({}), OfflineGuidedBackend)
    assert isinstance(build_sap_client({}), InMemoryProductClient)


def test_full_creation_in_turkish():
    agent, replies, shown = run([
        "Merhaba, yeni malzeme oluşturmak istiyorum",
        "HAWA", "TICARI", "Hidrolik Hortum 1 Metre",
        "M",  # base unit
        "M", "1010", "1010", "10", "3100",  # sector, plant, sales org, channel, valuation
        "hayır",  # no optional fields
    ])
    assert "Malzeme türü" in replies[0]
    assert "benzer kayıt bulunamadı" in replies[3]
    assert "MALZEME OLUŞTURMA ÖZETİ" in shown[0]
    assert "Malzeme numarası: 40000001" in replies[-1]
    assert {m: agent.tracker.status(m) for m in ("M1", "M2", "M3", "M4", "M5")} == dict.fromkeys(
        ("M1", "M2", "M3", "M4", "M5"), "achieved")


def test_invalid_value_is_asked_again():
    _, replies, _ = run(["Yeni malzeme oluşturmak istiyorum", "XXXX"], confirms=[])
    assert "geçersiz" in replies[1]
    assert "Malzeme türü" in replies[1]


def test_duplicate_found_and_existing_used():
    agent, replies, shown = run(["Yeni malzeme oluşturmak istiyorum", "ROH", "001",
                                 "Celik Vida M8x20", "1"], confirms=[])
    assert "10000001" in replies[3]
    assert "10000001 numaralı mevcut malzemeyi seçtiniz" in replies[4]
    assert shown == []
    assert agent.tracker.status("M4") == "missed"


def test_english_with_optional_fields_and_decline_then_fix():
    agent, replies, shown = run([
        "I want to create a new material please",
        "ROH", "HYD", "Hydraulic Oil",
        "L", "C", "1010", "VB", "001", "3000",
        "yes",
        "-", "-", "-", "0.9", "0.85", "-", "7", "-",  # optional fields
        "plant", "1020",  # after declining, fix the plant
    ], confirms=[False, True])
    assert "Would you like to add optional fields" in replies[9]
    assert "Nothing was saved" in replies[18]
    assert "Material number: 40000001" in replies[-1]
    assert "1020" in shown[1]
    sap_payload = agent.sap.created_payloads[0]
    assert sap_payload["NetWeight"] == "0.85"
    assert sap_payload["to_Plant"]["results"][0]["Plant"] == "1020"
