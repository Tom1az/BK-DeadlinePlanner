"""Shared fixtures: a fixed clock, a teacher mail, LMS events, and a scripted fake Claude client."""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

VN = dt.timezone(dt.timedelta(hours=7))


def ts(y, mo, d, h=0, mi=0) -> int:
    return int(dt.datetime(y, mo, d, h, mi, tzinfo=VN).timestamp())


NOW = ts(2026, 12, 11, 8, 0)


# ---------------------------------------------------------------- fake Messages API
def text(t: str):
    return SimpleNamespace(type="text", text=t)


def tool_use(id_: str, name: str, **inp):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=inp)


def resp(*blocks, stop="tool_use"):
    return SimpleNamespace(stop_reason=stop, content=list(blocks))


class FakeMessages:
    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []

    def create(self, **kw):
        # Snapshot the message list: the agent keeps appending to the same list object.
        self.calls.append({**kw, "messages": [dict(m) for m in kw["messages"]]})
        if not self.script:
            raise AssertionError("fake client ran out of scripted responses")
        r = self.script.pop(0)
        if isinstance(r, Exception):
            raise r
        return r(kw) if callable(r) else r


class FakeClient:
    def __init__(self, script):
        self.messages = FakeMessages(script)
        self.beta = SimpleNamespace(messages=self.messages)


@pytest.fixture
def fake_client():
    return FakeClient


# ---------------------------------------------------------------- data
@pytest.fixture
def mail():
    return {
        "id": "m1",
        "account": "BK",
        "from_name": "Nguyễn Văn A",
        "from_email": "nva@hcmut.edu.vn",
        "teacher": "Nguyễn Văn A",
        "teacher_courses": ["CO2003"],
        "subject": "Dời hạn Assignment 2",
        "body": "Chào các em,\nThầy dời hạn nộp Assignment 2 sang 23:59 ngày 20/12/2026.\n"
                "Ngoài ra lớp có bài Quiz 3 hạn 23:59 ngày 15/12/2026, nộp qua mail.\nThân.",
        "snippet": "Chào các em, Thầy dời hạn nộp Assignment 2...",
        "ts": NOW - 3600,
        "unread": True,
        "url": "https://mail.google.com/mail/#all/t1",
    }


@pytest.fixture
def courses():
    return [{"id": 5, "shortname": "CO2003", "fullname": "Cấu trúc dữ liệu"},
            {"id": 6, "shortname": "MT1003", "fullname": "Giải tích 1"}]


@pytest.fixture
def events():
    return [
        {"id": 101, "title": "Assignment 2", "course_id": 5, "course_short": "CO2003",
         "course_name": "Cấu trúc dữ liệu", "module": "assign", "due": ts(2026, 12, 13, 23, 59),
         "url": "https://lms/101", "action": "", "kind": "deadline", "status": "pending", "scope": "course"},
        {"id": 102, "title": "Bài tập lớn", "course_id": 6, "course_short": "MT1003",
         "course_name": "Giải tích 1", "module": "assign", "due": ts(2026, 12, 18, 23, 59),
         "url": "https://lms/102", "action": "", "kind": "deadline", "status": "pending", "scope": "course"},
    ]


@pytest.fixture
def agent_cfg():
    return {"enabled": True, "model": "claude-opus-5-5", "effort": "medium",
            "auto_apply_confidence": 0.85, "max_turns": 6}
