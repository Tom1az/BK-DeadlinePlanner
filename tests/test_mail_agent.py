"""Mail agent: reads a teacher mail, acts on it through tools, with guardrails.

Written before the implementation (TDD). The Claude API is replaced by a scripted fake client,
so these tests check the agent's harness: tool execution, guardrails, state, and failure modes.
"""
from __future__ import annotations

import json

import anthropic
import httpx2
import pytest

from bk_deadline_planner import mail_agent as ma
from tests.conftest import NOW, resp, text, tool_use, ts


def run(fake_client, script, mails, events, courses, agent_cfg, state=None):
    state = {} if state is None else state
    client = fake_client(script)
    errors = ma.process_mails(mails, events, courses, state, agent_cfg, client=client, now=NOW)
    return state, client, errors


def summary_call(id_="s1", summary="Thầy dời hạn Assignment 2 sang 20/12.", category="deadline_change"):
    return tool_use(id_, "record_summary", summary=summary, category=category, needs_reply=False)


def tool_results(call: dict) -> list[dict]:
    """tool_result blocks the agent sent in its last user message."""
    last = call["messages"][-1]
    assert last["role"] == "user"
    return [b for b in last["content"] if b.get("type") == "tool_result"]


# ---------------------------------------------------------------- pure helpers
class TestParseDue:
    def test_naive_time_is_vietnam_time(self):
        assert ma.parse_due("2026-12-20T23:59", NOW) == ts(2026, 12, 20, 23, 59)

    def test_explicit_offset_is_respected(self):
        assert ma.parse_due("2026-12-20T16:59:00+00:00", NOW) == ts(2026, 12, 20, 23, 59)

    @pytest.mark.parametrize("bad", ["", "20/12/2026", "next friday", "2026-13-01T00:00"])
    def test_garbage_is_rejected(self, bad):
        with pytest.raises(ValueError):
            ma.parse_due(bad, NOW)

    @pytest.mark.parametrize("far", ["2025-01-01T00:00", "2028-06-01T00:00"])
    def test_out_of_range_is_rejected(self, far):
        with pytest.raises(ValueError):
            ma.parse_due(far, NOW)


class TestEvidence:
    BODY = "Chào các em,\nThầy dời hạn nộp   Assignment 2 sang 23:59 ngày 20/12/2026."

    def test_verbatim_quote_passes_ignoring_case_and_whitespace(self):
        assert ma.evidence_ok("thầy dời hạn nộp Assignment 2\nsang 23:59", self.BODY)

    def test_invented_quote_fails(self):
        assert not ma.evidence_ok("Thầy dời hạn Assignment 3", self.BODY)

    def test_too_short_quote_fails(self):
        assert not ma.evidence_ok("Thầy", self.BODY)


class TestPolicy:
    def test_moving_a_deadline_later_always_needs_approval(self):
        a = {"type": "update_deadline", "old_due": 100, "due": 200, "confidence": 0.99}
        assert ma.policy(a, 0.85) == "pending"

    def test_moving_a_deadline_earlier_with_high_confidence_is_applied(self):
        a = {"type": "update_deadline", "old_due": 200, "due": 100, "confidence": 0.9}
        assert ma.policy(a, 0.85) == "applied"

    @pytest.mark.parametrize("kind", ["update_deadline", "add_deadline", "add_event"])
    def test_low_confidence_needs_approval(self, kind):
        a = {"type": kind, "old_due": 200, "due": 100, "confidence": 0.5}
        assert ma.policy(a, 0.85) == "pending"

    @pytest.mark.parametrize("kind", ["add_deadline", "add_event"])
    def test_new_items_with_high_confidence_are_applied(self, kind):
        assert ma.policy({"type": kind, "due": 100, "confidence": 0.9}, 0.85) == "applied"


# ---------------------------------------------------------------- agent loop
class TestAgentLoop:
    def test_full_run_lists_updates_and_summarizes(self, fake_client, mail, events, courses, agent_cfg):
        script = [
            resp(tool_use("t1", "list_deadlines", course="CO2003")),
            resp(tool_use("t2", "update_deadline", event_id=101, new_due="2026-12-20T23:59",
                          evidence="Thầy dời hạn nộp Assignment 2 sang 23:59 ngày 20/12/2026",
                          confidence=0.95, reason="GV dời hạn"),
                 summary_call("t3")),
            resp(text("Xong."), stop="end_turn"),
        ]
        state, client, errors = run(fake_client, script, [mail], events, courses, agent_cfg)

        assert errors == []
        rec = state["processed"]["m1"]
        assert rec["summary"] == "Thầy dời hạn Assignment 2 sang 20/12."
        assert rec["category"] == "deadline_change"
        [action] = [state["actions"][i] for i in rec["actions"]]
        assert action["type"] == "update_deadline"
        assert action["event_id"] == 101
        assert action["old_due"] == ts(2026, 12, 13, 23, 59)
        assert action["due"] == ts(2026, 12, 20, 23, 59)
        assert action["status"] == "pending"          # later deadline → waits for the user
        assert action["mail_id"] == "m1"

        # list_deadlines was filtered to the course and returned the LMS id
        listed = json.loads(tool_results(client.messages.calls[1])[0]["content"])
        assert [d["event_id"] for d in listed] == [101]

        # both parallel tool results came back in ONE user message, ids matching
        results = tool_results(client.messages.calls[2])
        assert [r["tool_use_id"] for r in results] == ["t2", "t3"]
        assert not any(r.get("is_error") for r in results)

    def test_request_uses_configured_model_tools_and_mail_body(self, fake_client, mail, events, courses, agent_cfg):
        script = [resp(summary_call()), resp(stop="end_turn")]
        _, client, _ = run(fake_client, script, [mail], events, courses, agent_cfg)
        kw = client.messages.calls[0]
        assert kw["model"] == "claude-opus-5-5"
        assert kw["output_config"]["effort"] == "medium"
        assert {t["name"] for t in kw["tools"]} == {
            "list_deadlines", "update_deadline", "add_deadline", "add_event", "record_summary"}
        assert all(t.get("strict") for t in kw["tools"])
        first_user = json.dumps(kw["messages"][0]["content"], ensure_ascii=False)
        assert "Thầy dời hạn nộp Assignment 2" in first_user
        assert "2026-12-11" in first_user                   # today's date so "thứ 6 tuần sau" resolves

    def test_invented_evidence_is_rejected_and_nothing_is_recorded(self, fake_client, mail, events, courses, agent_cfg):
        script = [
            resp(tool_use("t1", "add_deadline", course="CO2003", title="Lab 9", due="2026-12-16T23:59",
                          evidence="Các em nộp Lab 9 trước 16/12", confidence=0.99, reason="")),
            resp(summary_call()),
            resp(stop="end_turn"),
        ]
        state, client, _ = run(fake_client, script, [mail], events, courses, agent_cfg)
        [r] = tool_results(client.messages.calls[1])
        assert r["is_error"] is True
        assert "evidence" in r["content"].lower()
        assert state["processed"]["m1"]["actions"] == []
        assert state.get("actions", {}) == {}

    def test_new_deadline_with_high_confidence_is_applied(self, fake_client, mail, events, courses, agent_cfg):
        script = [
            resp(tool_use("t1", "add_deadline", course="CO2003", title="Quiz 3", due="2026-12-15T23:59",
                          evidence="bài Quiz 3 hạn 23:59 ngày 15/12/2026, nộp qua mail", confidence=0.9, reason="")),
            resp(summary_call()),
            resp(stop="end_turn"),
        ]
        state, _, _ = run(fake_client, script, [mail], events, courses, agent_cfg)
        [action] = state["actions"].values()
        assert action["status"] == "applied"
        assert action["course_id"] == 5
        assert action["due"] == ts(2026, 12, 15, 23, 59)

    def test_unknown_event_id_is_a_tool_error(self, fake_client, mail, events, courses, agent_cfg):
        script = [
            resp(tool_use("t1", "update_deadline", event_id=999, new_due="2026-12-20T23:59",
                          evidence="Thầy dời hạn nộp Assignment 2", confidence=0.9, reason="")),
            resp(summary_call()),
            resp(stop="end_turn"),
        ]
        state, client, _ = run(fake_client, script, [mail], events, courses, agent_cfg)
        [r] = tool_results(client.messages.calls[1])
        assert r["is_error"] is True
        assert state.get("actions", {}) == {}

    @pytest.mark.parametrize("name,inp", [
        ("delete_everything", {}),
        ("add_deadline", {"course": "CO2003"}),                       # missing fields
        ("update_deadline", {"event_id": "abc", "new_due": "x", "evidence": "y", "confidence": 1, "reason": ""}),
    ])
    def test_bad_tool_calls_return_errors_and_loop_continues(self, fake_client, mail, events, courses, agent_cfg,
                                                              name, inp):
        script = [resp(tool_use("t1", name, **inp)), resp(summary_call()), resp(stop="end_turn")]
        state, client, errors = run(fake_client, script, [mail], events, courses, agent_cfg)
        [r] = tool_results(client.messages.calls[1])
        assert r["is_error"] is True
        assert state["processed"]["m1"]["summary"]
        assert errors == []

    def test_no_summary_falls_back_to_snippet(self, fake_client, mail, events, courses, agent_cfg):
        state, _, _ = run(fake_client, [resp(text("ok"), stop="end_turn")], [mail], events, courses, agent_cfg)
        rec = state["processed"]["m1"]
        assert rec["summary"] == mail["snippet"]
        assert rec["category"] == "other"


# ---------------------------------------------------------------- failure modes
class TestFailures:
    def test_runaway_loop_stops_at_max_turns_and_discards_actions(self, fake_client, mail, events, courses, agent_cfg):
        add = tool_use("t", "add_deadline", course="CO2003", title="Quiz 3", due="2026-12-15T23:59",
                       evidence="bài Quiz 3 hạn 23:59 ngày 15/12/2026", confidence=0.95, reason="")
        script = [resp(add)] * agent_cfg["max_turns"]
        state, client, errors = run(fake_client, script, [mail], events, courses, agent_cfg)
        assert len(client.messages.calls) == agent_cfg["max_turns"]
        assert state["processed"]["m1"]["error"]
        assert state.get("actions", {}) == {}           # half-finished run commits nothing
        assert errors

    def test_refusal_records_error_without_actions(self, fake_client, mail, events, courses, agent_cfg):
        state, _, errors = run(fake_client, [resp(stop="refusal")], [mail], events, courses, agent_cfg)
        rec = state["processed"]["m1"]
        assert "refus" in rec["error"].lower()
        assert rec["summary"] == mail["snippet"]
        assert state.get("actions", {}) == {}

    def test_network_error_leaves_mail_unprocessed_for_retry(self, fake_client, mail, events, courses, agent_cfg):
        err = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
        state, _, errors = run(fake_client, [err], [mail], events, courses, agent_cfg)
        assert "m1" not in state.get("processed", {})
        assert errors and "m1" not in errors[0]            # message is for humans, not ids

    def test_already_processed_mail_is_not_sent_again(self, fake_client, mail, events, courses, agent_cfg):
        state = {"processed": {"m1": {"ts": NOW, "summary": "cũ", "category": "other", "actions": []}}}
        _, client, _ = run(fake_client, [], [mail], events, courses, agent_cfg, state=state)
        assert client.messages.calls == []
        assert state["processed"]["m1"]["summary"] == "cũ"

    def test_mail_without_id_is_skipped(self, fake_client, mail, events, courses, agent_cfg):
        mail.pop("id")
        _, client, errors = run(fake_client, [], [mail], events, courses, agent_cfg)
        assert client.messages.calls == [] and errors == []


# ---------------------------------------------------------------- applying to the dashboard
def _action(id_, type_, status, **kw):
    base = {"id": id_, "type": type_, "status": status, "mail_id": "m1", "confidence": 0.9,
            "evidence": "…", "reason": "", "mail_url": "https://mail/x", "created": NOW}
    return {**base, **kw}


class TestApplyActions:
    def test_applied_update_changes_due_and_marks_source(self, events):
        st = {"actions": {"a1": _action("a1", "update_deadline", "applied", event_id=101,
                                        old_due=events[0]["due"], due=ts(2026, 12, 20, 23, 59))}}
        out = ma.apply_actions(events, st)
        e = next(x for x in out if x["id"] == 101)
        assert e["due"] == ts(2026, 12, 20, 23, 59)
        assert e["source"] == "mail"
        assert events[0]["due"] == ts(2026, 12, 13, 23, 59)     # input not mutated

    @pytest.mark.parametrize("status", ["pending", "rejected", "reverted"])
    def test_non_applied_actions_change_nothing(self, events, status):
        st = {"actions": {"a1": _action("a1", "update_deadline", status, event_id=101,
                                        old_due=events[0]["due"], due=ts(2026, 12, 20, 23, 59))}}
        assert ma.apply_actions(events, st) == events

    def test_lms_wins_when_teacher_already_updated_lms(self, events):
        # The agent saw due 13/12; LMS now says 22/12 → LMS is the source of truth.
        events[0]["due"] = ts(2026, 12, 22, 23, 59)
        st = {"actions": {"a1": _action("a1", "update_deadline", "applied", event_id=101,
                                        old_due=ts(2026, 12, 13, 23, 59), due=ts(2026, 12, 20, 23, 59))}}
        out = ma.apply_actions(events, st)
        assert next(x for x in out if x["id"] == 101)["due"] == ts(2026, 12, 22, 23, 59)

    def test_added_deadline_and_event_become_lms_like_events(self, events):
        st = {"actions": {
            "a1": _action("a1", "add_deadline", "applied", course="CO2003", course_id=5,
                          title="Quiz 3", due=ts(2026, 12, 15, 23, 59)),
            "a2": _action("a2", "add_event", "applied", course="MT1003", course_id=None,
                          title="Học bù", due=ts(2026, 12, 14, 7, 0), location="H6-304"),
        }}
        out = ma.apply_actions(events, st)
        added = [e for e in out if e.get("source") == "mail"]
        assert {e["kind"] for e in added} == {"deadline", "event"}
        dl = next(e for e in added if e["kind"] == "deadline")
        assert dl["status"] == "pending" and dl["course_id"] == 5 and dl["module"] == "mail"
        assert dl["url"] == "https://mail/x"
        ev = next(e for e in added if e["kind"] == "event")
        assert ev["scope"] == "user"                     # unknown course still shown
        # ids are stable across runs (Google Calendar event ids derive from them)
        assert [e["id"] for e in ma.apply_actions(events, st) if e.get("source")] == [e["id"] for e in added]

    def test_mail_tag_reaches_dashboard_items(self, events):
        from bk_deadline_planner.priority import build_items
        st = {"actions": {"a1": _action("a1", "update_deadline", "applied", event_id=101,
                                        old_due=events[0]["due"], due=ts(2026, 12, 20, 23, 59))}}
        items = build_items(ma.apply_actions(events, st), {}, 48, NOW)
        it = next(i for i in items if i.id == 101)
        assert "mail" in it.tags


class TestDecide:
    def _state(self, status):
        return {"actions": {"a1": _action("a1", "add_deadline", status, course="CO2003", course_id=5,
                                          title="Quiz 3", due=NOW + 86400)}}

    @pytest.mark.parametrize("before,decision,after", [
        ("pending", "approve", "applied"),
        ("pending", "reject", "rejected"),
        ("applied", "revert", "reverted"),
    ])
    def test_transitions(self, before, decision, after):
        st = self._state(before)
        ma.decide(st, "a1", decision)
        assert st["actions"]["a1"]["status"] == after
        assert st["actions"]["a1"]["decided"]

    @pytest.mark.parametrize("before,decision", [("applied", "approve"), ("rejected", "revert"), ("pending", "nuke")])
    def test_invalid_transitions_raise(self, before, decision):
        with pytest.raises(ValueError):
            ma.decide(self._state(before), "a1", decision)

    def test_unknown_action_raises(self):
        with pytest.raises(ValueError):
            ma.decide({"actions": {}}, "zzz", "approve")


class TestAnnotate:
    def test_mail_gets_summary_and_its_actions(self, mail):
        st = {"processed": {"m1": {"ts": NOW, "summary": "Tóm tắt", "category": "deadline_change",
                                   "needs_reply": True, "actions": ["a1"], "error": ""}},
              "actions": {"a1": _action("a1", "add_deadline", "pending", course="CO2003", course_id=5,
                                        title="Quiz 3", due=NOW + 86400)}}
        [m] = ma.annotate([mail], st)
        assert m["agent"]["summary"] == "Tóm tắt"
        assert m["agent"]["needs_reply"] is True
        assert m["agent"]["actions"][0]["id"] == "a1"
        assert m["agent"]["actions"][0]["label"]           # human-readable line for the dashboard

    def test_unprocessed_mail_has_no_agent_field(self, mail):
        [m] = ma.annotate([mail], {})
        assert "agent" not in m


# ---------------------------------------------------------------- mail body + dashboard
class TestGmailBody:
    @staticmethod
    def b64(s: str) -> str:
        import base64
        return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")

    def test_prefers_plain_text_part(self):
        from bk_deadline_planner.mail import gmail_body_text
        payload = {"mimeType": "multipart/alternative", "parts": [
            {"mimeType": "text/html", "body": {"data": self.b64("<p>HTML</p>")}},
            {"mimeType": "text/plain", "body": {"data": self.b64("Dời hạn sang 20/12")}},
        ]}
        assert gmail_body_text(payload) == "Dời hạn sang 20/12"

    def test_falls_back_to_stripped_html(self):
        from bk_deadline_planner.mail import gmail_body_text
        payload = {"mimeType": "multipart/mixed", "parts": [
            {"mimeType": "multipart/alternative", "parts": [
                {"mimeType": "text/html", "body": {"data": self.b64("<div>Dời&nbsp;hạn<br>sang <b>20/12</b></div>")}},
            ]},
            {"mimeType": "application/pdf", "filename": "x.pdf", "body": {"attachmentId": "A"}},
        ]}
        out = gmail_body_text(payload)
        assert "Dời hạn" in out and "20/12" in out and "<" not in out


def test_dashboard_shows_agent_summary_and_approval_buttons(tmp_path, mail):
    from bk_deadline_planner.render import render
    mail["agent"] = {"summary": "Thầy dời hạn Assignment 2 sang 20/12.", "category": "deadline_change",
                     "needs_reply": False, "error": "",
                     "actions": [{"id": "a1", "status": "pending", "label": "Dời hạn Assignment 2 → 20/12 23:59",
                                  "evidence": "Thầy dời hạn nộp Assignment 2"}]}
    out = tmp_path / "d.html"
    render(out, items=[], done=[], teacher_mails=[mail], other_mails=[], errors=[], stale=False,
           lms_fetched=NOW, unclassified_courses=[], mail_cfg={"lookback_days": 3, "domain": "hcmut.edu.vn"})
    html = out.read_text(encoding="utf-8")
    assert "Thầy dời hạn Assignment 2 sang 20/12." in html
    assert 'data-action="a1"' in html
    assert 'data-decision="approve"' in html and 'data-decision="reject"' in html
