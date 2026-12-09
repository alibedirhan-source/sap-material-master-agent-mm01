import logging

from mm01_agent.milestones import MilestoneTracker


def test_finish_logs_missed_for_unreached(caplog):
    tracker = MilestoneTracker()
    with caplog.at_level(logging.INFO, logger="mm01_agent.milestones"):
        tracker.achieved("M1", type="ROH", group="001")
        tracker.finish(reason="user_cancelled")
    statuses = {e.milestone: e.status for e in tracker.events}
    assert statuses == {"M1": "achieved", "M2": "missed", "M3": "missed",
                        "M4": "missed", "M5": "missed"}
    assert "M1.achieved: material basic info collected — type=ROH, group=001" in caplog.text
    assert "M4.missed" in caplog.text and "reason=user_cancelled" in caplog.text
    record = next(r for r in caplog.records if "M2.missed" in r.getMessage())
    assert record.milestone["status"] == "missed"
    assert record.milestone["session_id"] == tracker.session_id


def test_status_tracks_latest():
    tracker = MilestoneTracker()
    tracker.missed("M3", missing=["plant"])
    tracker.achieved("M3", type="FERT")
    assert tracker.status("M3") == "achieved"
    tracker.finish()
    assert [e.status for e in tracker.events if e.milestone == "M3"] == ["missed", "achieved"]
