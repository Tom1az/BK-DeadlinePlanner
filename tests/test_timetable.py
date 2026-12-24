"""Draft timetable: one pick per course, and finding clashes."""
from __future__ import annotations

import pytest

from bk_deadline_planner import timetable as tt


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(tt, "PATH", tmp_path / "timetable.json")
    return tmp_path / "timetable.json"


def put(code, name, credits, group, day, periods):
    """Take a group into the draft, as clicking it in the mybk list does. It becomes the pick."""
    start, end = tt.parse_time(periods)
    return tt.put_group({"code": code, "name": name, "credits": credits},
                        {"name": group, "slots": [{"day": day, "start": start, "end": end, "room": "", "weeks": []}],
                         "unscheduled": False})


def pick(code, group):
    tt.change({"action": "pick", "code": code, "group": group})


@pytest.mark.parametrize("s,want", [("2", 2), ("Thứ 7", 7), ("CN", 8), ("Chủ nhật", 8)])
def test_day(s, want):
    assert tt.parse_day(s) == want


def test_time():
    assert tt.parse_time("2-4") == (420, 590) and tt.parse_time("7-7") == (720, 770)
    for bad in ("", "4-2", "0-2", "2-30", "abc"):
        with pytest.raises(ValueError):
            tt.parse_time(bad)


def test_touching_or_other_week_is_not_a_clash():
    a = {"day": 2, "start": 420, "end": 590, "weeks": [5, 7]}
    assert tt.overlap(a, {**a, "start": 590, "end": 650}) is None
    assert tt.overlap(a, {**a, "weeks": [6, 8]}) is None
    assert tt.overlap(a, {**a, "day": 3}) is None
    assert tt.overlap(a, {**a, "start": 540, "end": 700, "weeks": []}) == (540, 590)


def test_clash_is_reported_and_goes_away_with_another_group():
    put("CO3017", "Kiến trúc Phần mềm", 3, "L02", 4, "2-4")
    put("CO3017", "Kiến trúc Phần mềm", 3, "L01", 2, "2-4")
    assert tt.overview()["clashes"] == []
    put("SP1039", "Lịch sử Đảng", 2, "L01", 2, "4-5")
    o = tt.overview()
    assert o["credits"] == 5
    assert o["clashes"] == [{"a": "Kiến trúc Phần mềm", "a_group": "L01", "b": "Lịch sử Đảng", "b_group": "L01",
                             "day": 2, "start": 540, "end": 590}]
    assert [g["clash"] for g in o["courses"][0]["groups"]] == [["Lịch sử Đảng"], []]
    pick("CO3017", "L02")
    assert tt.overview()["clashes"] == []
    pick("CO3017", "")
    assert tt.overview()["credits"] == 2


def test_remove_group_and_course():
    put("CO3017", "A", 3, "L02", 3, "2-4")
    put("CO3017", "A", 3, "L01", 2, "2-4")
    tt.change({"action": "remove", "code": "CO3017", "group": "L01"})
    assert tt.overview()["courses"][0]["pick"] == "" and tt.overview()["credits"] == 0
    tt.change({"action": "remove", "code": "CO3017", "group": "L02"})
    assert tt.overview()["courses"] == []


def test_unknown_pick_and_broken_file_are_refused(store):
    with pytest.raises(ValueError):
        pick("CO3017", "L01")
    store.write_text("{hỏng", encoding="utf-8")
    with pytest.raises(ValueError):
        put("CO3017", "A", 3, "L01", 2, "2-4")
    assert store.read_text(encoding="utf-8") == "{hỏng"
