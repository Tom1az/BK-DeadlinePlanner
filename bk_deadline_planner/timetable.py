"""Draft timetable for course registration: class groups from mybk (see mybk.py), one pick per course.

The draft stays in a private file on this machine. Picking a group here registers nothing: mybk.py does that
after the user approves. Classes already registered on mybk are kept next to it and count for clashes.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import time
from pathlib import Path

from .config import PRIVATE_DIR
from .docs import fold

PATH = PRIVATE_DIR / "timetable.json"
_LOCK = threading.Lock()
MAX_PERIOD = 17


# ------------------------------------------------------------------ reading one cell
def parse_day(s: str) -> int:
    """2..7 = Monday..Saturday, 8 = Sunday."""
    t = re.sub(r"^(thu|t)\s*", "", fold(str(s)).strip())
    if t in ("cn", "chu nhat", "8"):
        return 8
    names = {"hai": 2, "ba": 3, "tu": 4, "nam": 5, "sau": 6, "bay": 7}
    if t in names or re.fullmatch(r"[2-7]", t):
        return names.get(t) or int(t)
    raise ValueError(f"không hiểu thứ “{s}”, hãy ghi 2 đến 7 hoặc CN")


def parse_time(s: str) -> tuple[int, int]:
    """Periods '2-4' as minutes from midnight: tiết 1 = 6:00, 50 minutes each, one per hour."""
    m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", s)
    if not m or not 1 <= int(m[1]) <= int(m[2]) <= MAX_PERIOD:
        raise ValueError(f"tiết “{s}” không hợp lệ")
    return (int(m[1]) + 5) * 60, (int(m[2]) + 5) * 60 + 50


# ------------------------------------------------------------------ store
def load() -> list[dict]:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))["courses"]
    except FileNotFoundError:
        return []
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise ValueError(f"không đọc được {PATH}, app giữ nguyên tệp này") from e


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def _save(courses: list[dict]) -> None:
    _write(PATH, {"courses": courses})


def save_registered(courses: list[dict], hk: str = "") -> None:
    """The registration slip as last read from mybk. `hk` = its semester (HK262)."""
    with _LOCK:
        _write(PATH.with_name("registered.json"), {"at": int(time.time()), "hk": hk, "courses": courses})


def load_registered() -> dict:
    try:
        data = json.loads(PATH.with_name("registered.json").read_text(encoding="utf-8"))
        return {"at": data["at"], "hk": data.get("hk", ""), "courses": data["courses"]}
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        return {"at": 0, "hk": "", "courses": []}      # only a copy: it is read from mybk again


def week1(hk: str) -> str:
    """Monday of week 1 of this semester, as the user set it (YYYY-MM-DD). '' = not set for this semester."""
    try:
        data = json.loads(PATH.with_name("term.json").read_text(encoding="utf-8"))
        return data["week1"] if hk and data["hk"] == hk else ""
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        return ""


def set_week1(day: str) -> str:
    """mybk only gives week numbers, so the user says when week 1 starts."""
    hk = load_registered()["hk"]
    if not hk:
        raise ValueError("hãy đọc lại phiếu đăng ký trước")
    d = dt.date.fromisoformat(day)
    if d.weekday() != 0:
        raise ValueError(f"{d:%d/%m/%Y} không phải Thứ Hai")
    with _LOCK:
        _write(PATH.with_name("term.json"), {"hk": hk, "week1": d.isoformat()})
    return f"Đã đưa lịch học {hk} vào màn Lịch"


def sessions(start: dt.date, end: dt.date) -> list[dict]:
    """Registered classes as dated sessions in [start, end). Empty until week 1 is set."""
    slip = load_registered()
    first = week1(slip["hk"])
    if not first:
        return []
    monday, out = dt.date.fromisoformat(first), []
    for c in slip["courses"]:
        for s in c["slots"]:
            for w in s["weeks"]:
                day = monday + dt.timedelta(days=(w - 1) * 7 + s["day"] - 2)
                if start <= day < end:
                    out.append({"code": c["code"], "name": c["name"], "group": c["group"], "date": day,
                                "start": s["start"], "end": s["end"], "room": s["room"]})
    return out


def _occupied(courses: list[dict]) -> dict[str, dict]:
    """code -> class that takes up time: registered ones, then picks of courses not registered yet."""
    out = {c["code"]: {"name": c["name"], "group": c["group"], "slots": c["slots"], "credits": c["credits"]}
           for c in load_registered()["courses"]}
    for c in courses:
        for g in c["groups"]:
            if g["name"] == c["pick"] and c["code"] not in out:
                out[c["code"]] = {"name": c["name"], "group": g["name"], "slots": g["slots"], "credits": c["credits"]}
    return out


def picks() -> list[dict]:
    return [{"code": c["code"], "name": c["name"], "credits": c["credits"], "group": g["name"], "slots": g["slots"],
             "unscheduled": bool(g.get("unscheduled"))}
            for c in load() for g in c["groups"] if g["name"] == c["pick"]]


def _find(items: list[dict], key: str, value: str) -> dict:
    for i in items:
        if i[key] == value:
            return i
    raise ValueError(f"không có {value} trong bản nháp")


def put_group(course: dict, group: dict) -> str:
    """Take a group as mybk lists it, replacing an older copy, and pick it."""
    with _LOCK:
        courses = load()
        c = next((c for c in courses if c["code"] == course["code"]), None)
        if not c:
            c = {"code": course["code"], "groups": []}
            courses.append(c)
        c.update(name=course["name"], credits=course["credits"], pick=group["name"])
        c["groups"] = sorted([g for g in c["groups"] if g["name"] != group["name"]]
                             + [{"name": group["name"], "slots": group["slots"], "unscheduled": group["unscheduled"]}],
                             key=lambda g: g["name"])
        _save(courses)
    return f"Đã đưa {course['code']} {group['name']} vào bản nháp"


def change(body: dict) -> str:
    action, code, group = body.get("action"), str(body.get("code", "")), str(body.get("group", ""))
    with _LOCK:
        courses = load()
        if action == "pick":               # group "" = leave this course out
            c = _find(courses, "code", code)
            if group:
                _find(c["groups"], "name", group)
            c["pick"] = group
            msg = f"Đã chọn {code} {group}" if group else f"Đã bỏ chọn {code}"
        elif action == "remove":
            c = _find(courses, "code", code)
            if group:
                c["groups"].remove(_find(c["groups"], "name", group))
                c["pick"] = "" if c["pick"] == group else c["pick"]
            if not group or not c["groups"]:
                courses.remove(c)
            msg = f"Đã xoá {code} {group}".rstrip()
        else:
            raise ValueError("thao tác không hợp lệ")
        _save(courses)
    return msg


# ------------------------------------------------------------------ clashes
def overlap(a: dict, b: dict) -> tuple[int, int] | None:
    """Shared minutes of two sessions; None when on other days, other hours or never in the same week."""
    if a["day"] != b["day"] or (a["weeks"] and b["weeks"] and not set(a["weeks"]) & set(b["weeks"])):
        return None
    start, end = max(a["start"], b["start"]), min(a["end"], b["end"])
    return (start, end) if start < end else None


def _first_overlap(g: dict, h: dict) -> dict | None:
    for a in g["slots"]:
        for b in h["slots"]:
            hit = overlap(a, b)
            if hit:
                return {"day": a["day"], "start": hit[0], "end": hit[1]}
    return None


def clashes_with(code: str, slots: list[dict]) -> list[str]:
    """Names of registered or picked courses, other than `code`, that these sessions would clash with."""
    return [o["name"] for k, o in _occupied(load()).items() if k != code and _first_overlap({"slots": slots}, o)]


def overview() -> dict:
    """The draft plus what clashes: between registered and picked groups, and what each other group would clash with if picked."""
    courses, slip = load(), load_registered()
    picked = _occupied(courses)
    names = {k: o["name"] for k, o in picked.items()}
    have = {c["code"]: c["group"] for c in slip["courses"]}
    for c in courses:
        c["registered"] = have.get(c["code"], "")
        for g in c["groups"]:
            g["clash"] = [names[k] for k, h in picked.items() if k != c["code"] and _first_overlap(g, h)]
    codes, clashes = list(picked), []
    for i, a in enumerate(codes):
        for b in codes[i + 1:]:
            hit = _first_overlap(picked[a], picked[b])
            if hit:
                clashes.append({"a": names[a], "a_group": picked[a]["group"], "b": names[b], "b_group": picked[b]["group"], **hit})
    return {"courses": courses, "clashes": clashes, "credits": sum(o["credits"] for o in picked.values()),
            "registered": slip["courses"], "registered_at": slip["at"],
            "hk": slip["hk"], "week1": week1(slip["hk"])}
