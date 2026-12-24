"""One timeline for the Hôm nay / Lịch screens: Google Calendar events + open LMS deadlines.

Google Calendar stays the source of truth for classes, exams and personal events; deadlines come from
the last LMS snapshot (no LMS login here). If Google can't be reached, the last events that were read
are shown together with the error, so the screens never go blank.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import time
from zoneinfo import ZoneInfo

from . import gcal, timetable
from .config import PRIVATE_DIR, Config
from .docs import course_list, fold, match_course
from .priority import Item, build_items
from .state import State

log = logging.getLogger(__name__)

TZ = ZoneInfo(gcal.TZ)
CACHE_PATH = PRIVATE_DIR / "agenda_cache.json"
MAX_DAYS = 60

_STUDY = re.compile(r"^\s*(ôn|ôn tập|tự học|làm)\b", re.I)
_EXAM = re.compile(r"^\s*(\[\s*(ck|gk)\s*\]|(lịch )?thi\b|kiểm tra (giữa|cuối) kỳ)", re.I)
_CLASS = re.compile(r"^\s*(\[[^\]]*\]\s*)?(lịch học|học|lớp)?\s*:?\s*[A-Z]{2}\d{4}\b", re.I)


def classify(title: str, rules: dict | None = None) -> str:
    """exam | class | study | personal, from the event title. `rules` (config agenda.keywords) wins."""
    low = title.lower()
    for kind in ("exam", "class", "study", "personal"):
        if any(str(w).lower() in low for w in (rules or {}).get(kind) or [] if str(w).strip()):
            return kind
    if _STUDY.search(title):       # before exam/class: "Ôn: CO3093" is study time
        return "study"
    if _EXAM.search(title):
        return "exam"
    if _CLASS.search(title):
        return "class"
    return "personal"


def _ts(point: dict) -> tuple[int, bool]:
    if point.get("dateTime"):
        return int(dt.datetime.fromisoformat(point["dateTime"].replace("Z", "+00:00")).timestamp()), False
    day = dt.date.fromisoformat(point["date"])
    return int(dt.datetime.combine(day, dt.time(), TZ).timestamp()), True


def to_event(raw: dict, rules: dict | None = None) -> dict | None:
    """Google event -> screen event. None for deadlines this app synced itself (shown from LMS instead)."""
    private = (raw.get("extendedProperties") or {}).get("private") or {}
    if raw.get("status") == "cancelled" or private.get("bkdp") or not raw.get("start") or not raw.get("end"):
        return None
    title = (raw.get("summary") or "(Không có tên)").strip()
    start, all_day = _ts(raw["start"])
    end, _ = _ts(raw["end"])
    held = private.get("bkhold") == "1"
    return {"id": raw["id"], "kind": "study" if held else classify(title, rules), "title": title,
            "start": start, "end": end, "all_day": all_day, "location": (raw.get("location") or "").strip(),
            "url": raw.get("htmlLink", ""), "busy": raw.get("transparency") != "transparent", "held": held}


def class_events(start: dt.date, end: dt.date) -> list[dict]:
    """Registered mybk classes as screen events. Nothing is written to Google Calendar."""
    out = []
    for s in timetable.sessions(start, end):
        t = int(dt.datetime.combine(s["date"], dt.time(), TZ).timestamp())
        out.append({"id": f"mybk-{s['code']}-{t + s['start'] * 60}", "kind": "class", "title": s["name"],
                    "start": t + s["start"] * 60, "end": t + s["end"] * 60, "all_day": False,
                    "location": ", ".join(x for x in (s["room"], s["group"]) if x), "url": "", "busy": True,
                    "held": False, "course": s["code"]})
    return out


def _is_copy(e: dict, classes: list[dict]) -> bool:
    """The user's own calendar entry for a class that is already shown: same start, and the course name or its
    initials (LSĐ) as the title. Anything else stays."""
    title = re.sub(r"[\W_]+", " ", fold(e["title"])).strip()
    for c in classes:
        if e["all_day"] or e["start"] != c["start"]:
            continue
        words = re.findall(r"\w+", fold(c["title"]))
        if title == " ".join(words) or c["course"].lower() in title.split() \
                or len(title) >= 3 and "".join(w[0] for w in words).startswith(title):
            return True
    return False


# ------------------------------------------------------------------ cache
def _load_cache() -> dict:
    try:
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(events: list[dict], start: int, end: int) -> None:
    """Replace the cached events of this range, keep other ranges (drop anything older than 60 days)."""
    old = [e for e in _load_cache().get("events", [])
           if (e["end"] <= start or e["start"] >= end) and e["end"] > time.time() - 60 * 86400]
    # Unique name: the server is multi-threaded and two screens can load at once.
    tmp = CACHE_PATH.with_suffix(f".{os.getpid()}.{time.monotonic_ns()}.tmp")
    tmp.write_text(json.dumps({"fetched_at": int(time.time()), "events": old + events}, ensure_ascii=False),
                   encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(CACHE_PATH)


# ------------------------------------------------------------------ agenda
def current_items(cfg: Config, state: State, now: int) -> list[Item]:
    """Open deadlines from the last LMS snapshot, with the mail agent's applied changes."""
    from .mail_agent import apply_actions
    snap = state.data.get("lms_snapshot") or {}
    ids = {c["id"] for c in snap.get("courses", [])}
    events = [e for e in apply_actions(snap.get("events", []), state.data.get("mail_agent"))
              if e["course_id"] in ids or not e["course_id"] or e.get("scope") in ("user", "site")]
    return build_items(events, cfg.courses, cfg.priority["remind_group_hours"], now)


def pending_mail_actions(state: State) -> list[dict]:
    from .mail_agent import action_label
    acts = (state.data.get("mail_agent") or {}).get("actions", {})
    return [{"id": a["id"], "label": action_label(a), "evidence": a.get("evidence", ""), "url": a.get("mail_url", "")}
            for a in acts.values() if a.get("status") == "pending"]


def agenda(cfg: Config, state: State, start: dt.date, days: int, now: int | None = None) -> dict:
    now = now or int(time.time())
    days = max(1, min(int(days), MAX_DAYS))
    t0 = int(dt.datetime.combine(start, dt.time(), TZ).timestamp())
    t1 = int(dt.datetime.combine(start + dt.timedelta(days=days), dt.time(), TZ).timestamp())
    opts = cfg.raw.get("agenda") or {}

    error, fetched = None, now
    try:
        raw = gcal.list_events(t0, t1, opts.get("calendars") or ["primary"])
        events = [e for e in (to_event(r, opts.get("keywords")) for r in raw) if e]
        _save_cache(events, t0, t1)
    except Exception as e:  # noqa: BLE001 - the screens still show deadlines and cached events
        log.warning("agenda: calendar read failed: %s", e)
        error = gcal.explain(e)
        cache = _load_cache()
        fetched = cache.get("fetched_at")
        events = [e for e in cache.get("events", []) if e["end"] > t0 and e["start"] < t1]

    courses = course_list((state.data.get("lms_snapshot") or {}).get("courses", []))
    classes = class_events(start, start + dt.timedelta(days=days))
    events = [{**e, "course": match_course(e["title"], courses)} for e in events if not _is_copy(e, classes)] + classes
    deadlines = [{"id": i.id, "title": i.title, "course": i.course_short, "course_name": i.course_name, "due": i.due,
                  "url": i.url, "mode": i.mode, "submitter": i.submitter, "remind": i.remind}
                 for i in current_items(cfg, state, now) if i.mode != "event"]
    return {"now": now, "start": t0, "end": t1, "events": sorted(events, key=lambda e: (e["start"], e["end"])),
            "deadlines": sorted(deadlines, key=lambda d: d["due"]), "mail_actions": pending_mail_actions(state),
            "calendar": {"error": error, "fetched_at": fetched}}


# ------------------------------------------------------------------ held study time
def hold(title: str, start: int, end: int) -> str:
    title = title.strip()
    if not title:
        raise ValueError("Thiếu tên việc cần làm")
    if not 0 < end - start <= 8 * 3600:
        raise ValueError("Khoảng thời gian không hợp lệ")
    gcal.insert_hold(f"Làm: {title}", start, end)
    return f"Đã giữ giờ làm {title}"
