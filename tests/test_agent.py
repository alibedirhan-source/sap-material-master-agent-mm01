from mm01_agent.agent import MaterialAgent
from mm01_agent.llm import LLMError
from mm01_agent.sap_client import SapError
from tests.conftest import FERT_DRAFT, ScriptedLLM, last_tool_result, say, tool_call

BASICS = {"description": FERT_DRAFT["description"], "material_type": "FERT",
          "material_group": "PMP01"}


def check(fn):
    """A step that asserts on the conversation, then lets the next step run."""
    def step(messages):
        fn(messages)
        return None
    return step


def make_agent(llm, sap, answers=(True,)):
    answers = list(answers)
    shown = []

    def confirm(summary, language):
        shown.append((summary, language))
        return answers.pop(0)

    agent = MaterialAgent(llm, sap, confirm)
    agent.shown = shown
    return agent


def chain(*steps):
    """Merge assertion steps into the following response step."""
    out, pending = [], []
    for s in steps:
        if getattr(s, "_is_check", False):
            pending.append(s)
            continue
        def merged(messages, s=s, checks=tuple(pending)):
            for c in checks:
                c(messages)
            return s(messages)
        out.append(merged)
        pending = []
    return out


def expect(fn):
    def c(messages):
        fn(last_tool_result(messages))
    c._is_check = True
    return c


def test_happy_path_creates_material_and_logs_all_milestones(sap):
    results = {}
    llm = ScriptedLLM(chain(
        tool_call("validate_material", draft=BASICS),
        tool_call("search_duplicates", **BASICS),
        expect(lambda r: results.update(search=r)),
        tool_call("record_duplicate_decision", decision="proceed"),
        say("Benzer kayıt yok. Hangi birim?"),
        tool_call("create_material", draft=FERT_DRAFT),
        expect(lambda r: results.update(create=r)),
        say("Malzeme oluşturuldu."),
    ))
    agent = make_agent(llm, sap)
    agent.send("Yeni bir mamul oluşturmak istiyorum: Dalgıç Pompa 3kW, mal grubu PMP01")
    reply = agent.send("EA, M, 1010, PD, E, 7920")
    agent.finish()

    # "Santrifüj Pompa 5kW" is in the same type and group and looks alike
    assert results["search"]["duplicates_found"] == 1
    assert results["search"]["candidates"][0]["match_reason"] == "description_similar"
    number = results["create"]["material_number"]
    assert results["create"]["status"] == "created"
    assert number in reply  # code appends the number when the model forgets it
    assert "MALZEME OLUŞTURMA ÖZETİ" in agent.shown[0][0] and agent.shown[0][1] == "TR"
    assert "Benzer malzemeler bulunmakla birlikte" in agent.shown[0][0]
    assert sap.created_payloads[0]["ProductType"] == "FERT"
    final = {m: agent.tracker.status(m) for m in ("M1", "M2", "M3", "M4", "M5")}
    assert final == dict.fromkeys(final, "achieved")


def test_create_refused_without_duplicate_check(sap):
    results = {}
    llm = ScriptedLLM(chain(
        tool_call("create_material", draft=FERT_DRAFT),
        expect(lambda r: results.update(create=r)),
        say("Önce kontrol yapmam gerekiyor."),
    ))
    agent = make_agent(llm, sap, answers=[])
    agent.send("Hemen oluştur")
    assert results["create"]["is_error"]
    assert "search_duplicates" in results["create"]["error"]
    assert sap.created_payloads == [] and agent.shown == []


def test_create_refused_for_different_material_than_checked(sap):
    results = {}
    other = {**BASICS, "description": "Başka Ürün"}
    llm = ScriptedLLM(chain(
        tool_call("search_duplicates", **other),
        tool_call("record_duplicate_decision", decision="proceed"),
        tool_call("create_material", draft=FERT_DRAFT),
        expect(lambda r: results.update(create=r)),
        say("..."),
    ))
    agent = make_agent(llm, sap, answers=[])
    agent.send("Oluştur")
    assert results["create"]["is_error"]
    assert sap.created_payloads == []


def test_user_declines_confirmation(sap):
    results = {}
    llm = ScriptedLLM(chain(
        tool_call("search_duplicates", **BASICS),
        tool_call("record_duplicate_decision", decision="proceed"),
        tool_call("create_material", draft=FERT_DRAFT),
        expect(lambda r: results.update(create=r)),
        say("Neyi değiştirelim?"),
    ))
    agent = make_agent(llm, sap, answers=[False])
    agent.send("Oluşturalım")
    agent.finish()
    assert results["create"] == {"is_error": False, "status": "declined_by_user",
                                 "note": "Nothing was written to SAP. Ask the user what to change."}
    assert sap.created_payloads == []
    assert agent.tracker.status("M4") == "missed"
    assert agent.tracker.status("M5") == "missed"


def test_incomplete_draft_is_not_created(sap):
    results = {}
    draft = {k: v for k, v in FERT_DRAFT.items() if k != "valuation_class"}
    llm = ScriptedLLM(chain(
        tool_call("search_duplicates", **BASICS),
        tool_call("record_duplicate_decision", decision="proceed"),
        tool_call("create_material", draft=draft),
        expect(lambda r: results.update(create=r)),
        say("Değerleme sınıfı eksik."),
    ))
    agent = make_agent(llm, sap, answers=[])
    agent.send("Oluştur")
    assert results["create"]["is_error"]
    assert "valuation_class" in results["create"]["error"]
    assert agent.tracker.status("M3") == "missed"


def test_duplicates_found_and_user_uses_existing(sap):
    results = {}
    basics = {"description": "Celik Vida M8x20", "material_type": "ROH", "material_group": "001"}
    llm = ScriptedLLM(chain(
        tool_call("search_duplicates", **basics),
        expect(lambda r: results.update(search=r)),
        say("Benzer kayıtlar bulundu: 1. 10000001 ..."),
        tool_call("record_duplicate_decision", decision="use_existing", material_number="10000001"),
        say("10000001 numaralı mevcut malzemeyi seçtiniz."),
    ))
    agent = make_agent(llm, sap, answers=[])
    agent.send("Çelik vida M8x20 hammadde, mal grubu 001")
    agent.send("1 numaralıyı kullanalım")
    agent.finish()
    assert results["search"]["duplicates_found"] >= 1
    assert results["search"]["candidates"][0]["material_number"] == "10000001"
    m2 = [e for e in agent.tracker.events if e.milestone == "M2"][-1]
    assert m2.status == "achieved" and m2.detail["user_decision"] == "use_existing"
    m4 = [e for e in agent.tracker.events if e.milestone == "M4"][-1]
    assert m4.status == "missed" and m4.detail["reason"] == "user_chose_existing_material"


def test_search_error_then_user_skips(sap):
    results = {}
    sap.fail_with = SapError("timeout", code="connection_error")

    def recover(messages):
        sap.fail_with = None
        return tool_call("record_duplicate_decision", decision="skip_check")(messages)

    llm = ScriptedLLM(chain(
        tool_call("search_duplicates", **BASICS),
        expect(lambda r: results.update(search=r)),
        say("Mükerrer kontrol sırasında hata oluştu. Atlayalım mı?"),
        recover,
        tool_call("create_material", draft=FERT_DRAFT),
        expect(lambda r: results.update(create=r)),
        say("Tamam."),
    ))
    agent = make_agent(llm, sap)
    agent.send("Dalgıç pompa oluştur")
    agent.send("Evet atla")
    assert results["search"]["is_error"]
    assert results["create"]["status"] == "created"
    assert "atlandı" in agent.shown[0][0]
    reasons = [e.detail.get("reason") for e in agent.tracker.events if e.milestone == "M2"]
    assert reasons == ["api_error", "user_request"]


def test_sap_create_error_logs_m4_missed_and_allows_retry(sap):
    results = []

    def break_sap(messages):
        sap.fail_with = SapError("Plant 1010 not found", code="M3/305", status=400)
        return tool_call("create_material", draft=FERT_DRAFT)(messages)

    def fix_sap(messages):
        sap.fail_with = None
        return tool_call("create_material", draft=FERT_DRAFT)(messages)

    llm = ScriptedLLM(chain(
        tool_call("search_duplicates", **BASICS),
        tool_call("record_duplicate_decision", decision="proceed"),
        break_sap,
        expect(results.append),
        fix_sap,
        expect(results.append),
        say("Oluşturuldu."),
    ))
    agent = make_agent(llm, sap, answers=[True, True])
    agent.send("Oluştur")
    assert results[0]["is_error"] and "M3/305" in results[0]["error"]
    assert results[1]["status"] == "created"
    assert [e.status for e in agent.tracker.events if e.milestone == "M4"] == ["missed", "achieved"]


def test_llm_failure_is_reported_and_history_kept_valid(sap):
    class Broken:
        def complete(self, **_):
            raise LLMError("timeout")

    agent = make_agent(Broken(), sap, answers=[])
    reply = agent.send("Merhaba, malzeme açmak istiyorum")
    assert "Dil modeline ulaşılamadı" in reply
    assert agent.messages == []


def test_english_session(sap):
    llm = ScriptedLLM(chain(
        tool_call("get_material_type_fields", material_type="ROH"),
        expect(lambda r: r["name"] == "Raw material" or (_ for _ in ()).throw(AssertionError(r))),
        say("Please give the base unit."),
    ))
    agent = make_agent(llm, sap, answers=[])
    agent.send("I want to create a new raw material please")
    assert agent.language == "EN"


def test_language_detection():
    from mm01_agent.i18n import detect_language
    assert detect_language("Yeni malzeme oluşturmak istiyorum") == "TR"
    assert detect_language("I want to create a new material") == "EN"
    assert detect_language("EA, M, 1010, PD") is None
