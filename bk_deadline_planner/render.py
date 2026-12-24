"""Render the dashboard HTML."""
from __future__ import annotations

import base64
import time
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .docs import course_info
from .priority import Item

TEMPLATES = Path(__file__).parent / "templates"
FAVICON = Path(__file__).resolve().parent.parent / "assets" / "favicon.png"
MODES = [("self", "Tôi nộp"), ("group", "Nhóm nộp"), ("unclassified", "Chưa phân loại"), ("event", "Sự kiện")]
WEEKDAYS = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]


def _fmt_due(ts: int) -> str:
    d = datetime.fromtimestamp(ts)
    return f"{WEEKDAYS[d.weekday()]} {d:%d/%m %H:%M}"


def _course(d: dict) -> tuple[str, str]:
    """(CO3001, Công nghệ Phần mềm) from the long LMS names."""
    if not d.get("course_short"):
        return "", ""
    return course_info({"shortname": d["course_short"], "fullname": d.get("course_name") or d["course_short"]})


def _fmt_when(ts: int, now: int) -> str:
    d = datetime.fromtimestamp(ts)
    delta = now - ts
    if delta < 3600:
        return f"{max(delta // 60, 1)} phút trước"
    if delta < 86400 and d.date() == datetime.fromtimestamp(now).date():
        return f"hôm nay {d:%H:%M}"
    return f"{d:%d/%m %H:%M}"


def render(out_path: Path, *, items: list[Item], done: list[dict], teacher_mails: list[dict],
           other_mails: list[dict], errors: list[str], stale: bool, lms_fetched: int | None,
           unclassified_courses: list[str], mail_cfg: dict) -> dict:
    now = int(time.time())
    dicts = []
    for it in items:
        d = it.to_dict()
        d["due_label"] = _fmt_due(it.due)
        d["code"], d["course_label"] = _course(d)
        dicts.append(d)
    dicts.sort(key=lambda d: d["due"])
    used = {d["mode"] for d in dicts}
    for d in done:
        d["due_label"] = _fmt_due(d["due"])
        d["code"], d["course_label"] = _course(d)
    for m in teacher_mails + other_mails:
        m["when"] = _fmt_when(m["ts"], now)
    reminders = sorted((d for d in dicts if d["remind"]), key=lambda d: d["due"])
    stats = {
        "urgent": sum(1 for d in dicts if d["bucket"] == "urgent"),
        "soon": sum(1 for d in dicts if d["bucket"] == "soon"),
        "mine": sum(1 for d in dicts if d["mode"] not in ("group", "event")),
        "remind": len(reminders),
        "teacher_mail": len(teacher_mails),
    }
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]))
    html = env.get_template("dashboard.html.j2").render(
        favicon="data:image/png;base64," + base64.b64encode(FAVICON.read_bytes()).decode() if FAVICON.exists() else "",
        lms_fetched_label=datetime.fromtimestamp(lms_fetched).strftime("%H:%M %d/%m") if lms_fetched else "",
        stale=stale, errors=errors, items=dicts, count=len(dicts),
        modes=[m for m in MODES if m[0] in used or m[0] in ("self", "group")], has_other=bool(used & {"unclassified", "event"}),
        teacher_mails=teacher_mails, other_mails=other_mails, reminders=reminders, done=done,
        unclassified_courses=unclassified_courses,
        submitters=sorted({d["submitter"] for d in dicts + done if d.get("submitter") not in ("", "?", None)}),
        mail_days=mail_cfg["lookback_days"], mail_domain=mail_cfg["domain"],
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return stats
