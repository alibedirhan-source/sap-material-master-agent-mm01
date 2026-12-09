"""The six business test scenarios, run through the Python agent + offline flow."""

import pytest

from mm01_agent.agent import MaterialAgent
from mm01_agent.config import build_sap_client
from mm01_agent.offline import OfflineGuidedBackend
from mm01_agent.scenarios import SCENARIOS


def play(scenario):
    shown = []

    def confirm(summary, language):
        shown.append(summary)
        return True

    agent = MaterialAgent(OfflineGuidedBackend(), build_sap_client(), confirm)
    replies = [agent.send(m) for m in [scenario["text"], *scenario["follow_up"]]]
    return agent, replies, shown


@pytest.mark.parametrize("sid", [1, 2, 4, 6])
def test_creation_scenarios(sid):
    agent, replies, shown = play(SCENARIOS[sid - 1])
    assert agent.created_material == "40000001", replies
    assert len(shown) == 1
    assert {m: agent.tracker.status(m) for m in ("M1", "M2", "M3", "M4", "M5")} == dict.fromkeys(
        ("M1", "M2", "M3", "M4", "M5"), "achieved")


def test_scenario_1_turkish_and_no_duplicates():
    _, replies, shown = play(SCENARIOS[0])
    assert "benzer kayıt bulunamadı" in replies[0]
    assert "Üretim yeri" in replies[0]
    assert "Çelik Kask 400gr" in shown[0]


def test_scenario_2_english():
    _, replies, shown = play(SCENARIOS[1])
    assert "No similar materials" in replies[0]
    assert "Gross weight (kg): 1000" in shown[0]


def test_scenario_3_lists_similar_materials():
    agent, replies, _ = play(SCENARIOS[2])
    assert "benzer kayıtlar bulundu" in replies[0]
    assert "30000002" in replies[0] and "10000003" in replies[0]
    assert "Vida" not in replies[0]
    assert "'yeni'" in replies[0]


def test_scenario_4_ignores_account_assignment():
    agent, replies, shown = play(SCENARIOS[3])
    assert "Hesap atama kategorisi" in replies[0] and "kaydedilmedi" in replies[0]
    assert "Endüstri sektörü" in replies[0]


def test_scenario_5_reports_every_error():
    agent, replies, _ = play(SCENARIOS[4])
    text = replies[0]
    assert "3 hata var" in text
    assert "1. Malzeme türü: 'XXXX'" in text
    assert "2. Mal grubu: zorunlu alan boş" in text
    assert "3. Malzeme kısa metni" in text and "at most 40" in text
    assert agent.created_material is None


def test_scenario_6_stays_english():
    agent, replies, _ = play(SCENARIOS[5])
    assert agent.language == "EN"
    assert "Industry sector" in replies[0]
