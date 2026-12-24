"""The agent wired into the app: config defaults, dashboard rendering, and the UI approve endpoint."""
from __future__ import annotations

import pytest

from bk_deadline_planner import cli, config
from bk_deadline_planner.state import State
from tests.conftest import NOW, ts


@pytest.fixture
def cfg(tmp_path):
    return config.Config(raw=config._merge(config.DEFAULTS, {"output": {"dir": str(tmp_path)}}),
                         path=tmp_path / "config.yaml")


def test_agent_is_off_by_default_and_uses_opus():
    a = config.DEFAULTS["agent"]
    assert a["enabled"] is False
    assert a["model"] == "claude-opus-5-5"
    assert 0 < a["auto_apply_confidence"] <= 1


def _state(events):
    return {
        "processed": {"m1": {"ts": NOW, "summary": "Thầy dời hạn Assignment 2.", "category": "deadline_change",
                             "needs_reply": False, "actions": ["a1"], "error": ""}},
        "actions": {"a1": {"id": "a1", "type": "update_deadline", "status": "applied", "mail_id": "m1",
                           "event_id": 101, "title": "Assignment 2", "course": "CO2003", "course_id": 5,
                           "old_due": events[0]["due"], "due": ts(2026, 12, 20, 23, 59), "confidence": 0.9,
                           "evidence": "Thầy dời hạn", "reason": "", "mail_url": "", "created": NOW}},
    }


def test_render_dashboard_applies_actions_and_shows_summary(cfg, courses, events, mail):
    out, stats, items = cli.render_dashboard(
        cfg, courses, events, now=NOW, errors=[], stale=False, lms_fetched=NOW,
        teacher_mails=[mail], other_mails=[], agent_state=_state(events))
    it = next(i for i in items if i.id == 101)
    assert it.due == ts(2026, 12, 20, 23, 59) and "mail" in it.tags
    html = out.read_text(encoding="utf-8")
    assert "Thầy dời hạn Assignment 2." in html
    assert "từ mail</span>" in html


def test_ui_mail_action_updates_state_and_rerenders(monkeypatch, tmp_path, events):
    from bk_deadline_planner import ui
    st = State(tmp_path / "state.json")
    agent = _state(events)
    agent["actions"]["a1"]["status"] = "pending"
    st.data["mail_agent"] = agent
    st.save()
    monkeypatch.setattr(ui, "State", lambda: State(tmp_path / "state.json"))
    rerendered = []
    monkeypatch.setattr(cli, "rerender_cached", lambda: rerendered.append(1))

    msg = ui.save_mail_action({"id": "a1", "decision": "approve"})

    assert "Assignment 2" in msg
    assert State(tmp_path / "state.json").data["mail_agent"]["actions"]["a1"]["status"] == "applied"
    assert rerendered == [1]


def test_ui_mail_action_rejects_bad_decision(monkeypatch, tmp_path):
    from bk_deadline_planner import ui
    monkeypatch.setattr(ui, "State", lambda: State(tmp_path / "state.json"))
    with pytest.raises(ValueError):
        ui.save_mail_action({"id": "nope", "decision": "approve"})
