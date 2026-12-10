"""Render the dashboard HTML."""
from __future__ import annotations

import base64
import json
import time
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .priority import Item

TEMPLATES = Path(__file__).parent / "templates"
FAVICON = Path(__file__).resolve().parent.parent / "assets" / "favicon.png"
COLUMNS = [
    ("urgent", "Hôm nay / quá hạn", "🔴", "critical"),
    ("soon", "Trong 3 ngày", "🟠", "serious"),
    ("week", "Trong tuần", "🟡", "warning"),
    ("later", "Hơn 7 ngày", "🟢", "good"),
]
WEEKDAYS = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]


def _fmt_due(ts: int) -> str:
    d = datetime.fromtimestamp(ts)
    return f"{WEEKDAYS[d.weekday()]} {d:%d/%m %H:%M}"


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
        dicts.append(d)
    buckets = {k: [d for d in dicts if d["bucket"] == k] for k, *_ in COLUMNS}
    for d in done:
        d["due_label"] = _fmt_due(d["due"])
    for m in teacher_mails + other_mails:
        m["when"] = _fmt_when(m["ts"], now)
    reminders = sorted((d for d in dicts if d["remind"]), key=lambda d: d["due"])
    stats = {
        "urgent": len(buckets["urgent"]),
        "soon": len(buckets["soon"]),
        "mine": sum(1 for d in dicts if d["mode"] not in ("group", "event")),
        "remind": len(reminders),
        "teacher_mail": len(teacher_mails),
    }
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]))
    html = env.get_template("dashboard.html.j2").render(
        favicon="data:image/png;base64," + base64.b64encode(FAVICON.read_bytes()).decode() if FAVICON.exists() else "",
        today_label=f"{WEEKDAYS[datetime.now().weekday()]}, {datetime.now():%d/%m/%Y}",
        generated_label=datetime.fromtimestamp(now).strftime("%H:%M %d/%m"),
        lms_fetched_label=datetime.fromtimestamp(lms_fetched).strftime("%H:%M %d/%m") if lms_fetched else "",
        stale=stale, errors=errors, stats=stats, columns=COLUMNS, buckets=buckets,
        teacher_mails=teacher_mails, other_mails=other_mails, reminders=reminders, done=done,
        unclassified_courses=unclassified_courses, now=now,
        submitters=sorted({d["submitter"] for d in dicts + done if d.get("submitter") not in ("", "?", None)}),
        mail_days=mail_cfg["lookback_days"], mail_domain=mail_cfg["domain"],
        items_json=json.dumps(
            [{k: d[k] for k in ("title", "course_short", "due", "bucket", "mode", "overdue")} for d in dicts],
            ensure_ascii=False).replace("</", "<\\/"),
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return stats
