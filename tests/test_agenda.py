"""Agenda: event types, merging calendar + LMS deadlines, offline fallback, held study time."""
from __future__ import annotations

import datetime as dt

import pytest

from bk_deadline_planner import agenda, config, gcal, timetable, ui
from bk_deadline_planner.state import State
from tests.conftest import NOW, ts


@pytest.mark.parametrize("title, kind", [
    ("[CK] CO3001 - Công nghệ Phần mềm", "exam"),
    ("[GK] MT1003", "exam"),
    ("Thi cuối kỳ Mạng máy tính", "exam"),
    ("Ôn: Mạng máy tính", "study"),
    ("Ôn: CO3093", "study"),
    ("CO3093 - Mạng máy tính", "class"),
    ("[LT] CO3093 Mạng máy tính", "class"),
    ("Nhắc: đăng ký SA0004 nhóm L08 trên myBK", "personal"),
    ("Thiết kế poster", "personal"),
    ("Dự án: RAG", "personal"),
])
def test_classify(title, kind):
    assert agenda.classify(title) == kind


def test_config_keywords_win():
    assert agenda.classify("Dự án: RAG", {"study": ["dự án"]}) == "study"


def raw(id_, title, start, end, **kw):
    iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()
    return {"id": id_, "summary": title, "start": {"dateTime": iso(start)}, "end": {"dateTime": iso(end)}, **kw}


@pytest.fixture
def setup(tmp_path, monkeypatch, courses, events):
    monkeypatch.setattr(agenda, "CACHE_PATH", tmp_path / "cache.json")
    monkeypatch.setattr(timetable, "PATH", tmp_path / "timetable.json")
    st = State(tmp_path / "state.json")
    st.data["lms_snapshot"] = {"fetched_at": NOW, "courses": courses, "events": events}
    cfg = config.Config(raw=config._merge(config.DEFAULTS, {"courses": {"CO2003": {"mode": "self"}}}))
    return cfg, st


def test_merges_and_skips_own_synced_deadlines(setup, monkeypatch):
    cfg, st = setup
    a, b = ts(2026, 12, 11, 7), ts(2026, 12, 11, 9)
    monkeypatch.setattr(gcal, "list_events", lambda *x: [
        raw("1", "[CK] CO2003", a, b, location="B6-208"),
        raw("bkdp101", "[CO2003] Assignment 2", a, b, extendedProperties={"private": {"bkdp": "1"}}),
        {"id": "3", "summary": "Nghỉ", "start": {"date": "2026-12-12"}, "end": {"date": "2026-12-13"}}])
    r = agenda.agenda(cfg, st, dt.date(2026, 12, 11), 7, now=NOW)
    assert [(e["id"], e["kind"], e["all_day"]) for e in r["events"]] == [("1", "exam", False), ("3", "personal", True)]
    assert r["events"][1]["start"] == ts(2026, 12, 12)
    assert [d["title"] for d in r["deadlines"]] == ["Assignment 2", "Bài tập lớn"]
    assert r["calendar"]["error"] is None


def test_calendar_failure_shows_cached_events_and_reason(setup, monkeypatch):
    cfg, st = setup
    a = ts(2026, 12, 11, 7)
    monkeypatch.setattr(gcal, "list_events", lambda *x: [raw("1", "Họp", a, a + 3600)])
    agenda.agenda(cfg, st, dt.date(2026, 12, 11), 1, now=NOW)

    def boom(*x):
        raise RuntimeError("accessNotConfigured: has not been used in project 123 before")
    monkeypatch.setattr(gcal, "list_events", boom)
    r = agenda.agenda(cfg, st, dt.date(2026, 12, 11), 1, now=NOW)
    assert [e["title"] for e in r["events"]] == ["Họp"]
    assert r["calendar"]["error"]["url"].endswith("?project=123")
    assert r["deadlines"]


class FakeCalendar:
    def __init__(self, ev):
        self.ev, self.deleted = ev, []

    def events(self):
        return self

    def get(self, **k):
        return type("R", (), {"execute": lambda s: self.ev})()

    def delete(self, eventId, **k):
        return type("R", (), {"execute": lambda s: self.deleted.append(eventId)})()


@pytest.mark.parametrize("private, ok", [({"bkhold": "1"}, True), ({}, False)])
def test_only_own_holds_can_be_deleted(monkeypatch, private, ok):
    cal = FakeCalendar({"extendedProperties": {"private": private}})
    monkeypatch.setattr(gcal, "_creds", lambda: None)
    monkeypatch.setattr(gcal, "_service", lambda c: cal)
    if ok:
        ui.save_hold({"delete": "x"})
        assert cal.deleted == ["x"]
    else:
        with pytest.raises(gcal.CalendarError):
            ui.save_hold({"delete": "x"})
        assert cal.deleted == []


def test_hold_rejects_bad_range():
    with pytest.raises(ValueError):
        agenda.hold("Lab", NOW, NOW)


# ------------------------------------------------------------------ registered classes
def slip():
    slot = {"day": 2, "start": 540, "end": 650, "room": "B2-306", "weeks": [1, 2, 4]}
    timetable.save_registered([{"code": "SP1039", "name": "Lịch sử Đảng Cộng sản VN", "credits": 2, "group": "L09",
                                "slots": [slot], "unscheduled": False}], "HK262")


def test_registered_classes_follow_week_numbers(setup, monkeypatch):
    cfg, st = setup
    monkeypatch.setattr(gcal, "list_events", lambda *x: [])
    slip()
    see = lambda day: agenda.agenda(cfg, st, day, 7, now=NOW)["events"]
    assert see(dt.date(2027, 1, 11)) == []                       # week 1 not set yet
    with pytest.raises(ValueError):
        timetable.set_week1("2027-01-12")                        # a Tuesday
    timetable.set_week1("2027-01-11")
    e, = see(dt.date(2027, 1, 11))
    assert (e["kind"], e["start"], e["end"], e["course"]) == ("class", ts(2027, 1, 11, 9), ts(2027, 1, 11, 10, 50), "SP1039")
    assert len(see(dt.date(2027, 1, 18))) == 1 and see(dt.date(2027, 1, 25)) == [] and len(see(dt.date(2027, 2, 1))) == 1
    timetable.save_registered(timetable.load_registered()["courses"], "HK271")      # next semester: ask again
    assert see(dt.date(2027, 1, 11)) == []


def test_only_the_users_copy_of_a_class_is_hidden(setup, monkeypatch):
    cfg, st = setup
    slip()
    timetable.set_week1("2027-01-11")
    a = ts(2027, 1, 11, 9)
    monkeypatch.setattr(gcal, "list_events", lambda *x: [
        raw("copy", "LSĐ", a, a + 7200), raw("other", "Khám răng", a, a + 3600), raw("later", "LSĐ", a + 18000, a + 21600)])
    ids = [e["id"] for e in agenda.agenda(cfg, st, dt.date(2027, 1, 11), 1, now=NOW)["events"]]
    assert "copy" not in ids and {"other", "later"} < set(ids) and len(ids) == 3


def test_schedule_left_behind_by_a_renamed_folder_is_reported(monkeypatch):
    import json
    import subprocess
    from types import SimpleNamespace

    def says(path):
        out = json.dumps({"installed": True, "result": 1, "command": f"wsl.exe -- bash -lc '{path}'"})
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=out))
        return ui.task_status()["moved"]
    assert says("/home/x/bk-morning/run.sh") is True
    assert says(ui.PROJECT_DIR / "run.sh") is False
