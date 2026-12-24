"""Turn raw LMS events into prioritized dashboard items."""
from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass, field

BUCKETS = [
    ("urgent", "Hôm nay / quá hạn", 24),
    ("soon", "Trong 3 ngày", 72),
    ("week", "Trong tuần", 168),
    ("later", "Hơn 7 ngày", math.inf),
]
QUIZ_MODULES = {"quiz", "exam", "lesson"}


@dataclass
class Item:
    id: int
    title: str
    course_id: int | None
    course_short: str
    course_name: str
    module: str
    due: int
    url: str
    action: str
    mode: str = "unclassified"     # self | group | unclassified
    submitter: str = ""
    hours_left: float = 0.0
    overdue: bool = False
    bucket: str = "later"
    score: float = 0.0
    remind: bool = False
    overridden: bool = False       # this exact deadline has its own setting (set from the dashboard)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def resolve_mode(course_cfg: dict | None, title: str) -> tuple[str, str]:
    """Course-level mode, optionally overridden per assignment.
    An override keyed by the exact title wins; otherwise the first key that is a substring of the title."""
    if not course_cfg:
        return "unclassified", ""
    mode = course_cfg.get("mode", "unclassified")
    submitter = course_cfg.get("submitter", "") or ""
    overrides = course_cfg.get("overrides") or {}
    ov = overrides.get(title)
    if ov is None:
        ov = next((v for k, v in overrides.items() if k and k.lower() in title.lower()), None)
    if ov:
        mode = ov.get("mode", mode)
        submitter = ov.get("submitter", submitter if mode == "group" else "") or ""
    if mode == "group" and not submitter:
        submitter = "?"
    return mode, submitter


def score_item(it: Item, remind_hours: float) -> None:
    h = it.hours_left
    it.overdue = h < 0
    it.bucket = next(key for key, _, limit in BUCKETS if h < limit)
    # Urgency decays with time left: ~100 now, ~37 at 2 days, ~5 at 6 days.
    urgency = 120.0 if it.overdue else 100.0 * math.exp(-max(h, 0) / 48.0)
    weight = 1.0
    if it.module in QUIZ_MODULES:
        weight *= 1.15                 # quizzes can't usually be submitted late
        it.tags.append("quiz")
    if it.mode == "group":
        weight *= 0.5                  # someone else submits — still worth a nudge
        it.remind = h < remind_hours
    if it.mode == "event":
        weight *= 0.4                  # announcement / opening time: informative, not a task
    it.score = round(urgency * weight, 1)


def build_items(events: list[dict], courses_cfg: dict, remind_hours: float, now: int | None = None) -> list[Item]:
    """Open deadlines + upcoming calendar events. Submitted deadlines (status 'done') are excluded."""
    now = now or int(time.time())
    items = []
    for e in events:
        kind = e.get("kind", "deadline")
        if e.get("status") == "done" or (kind == "event" and e["due"] < now):
            continue
        ccfg = courses_cfg.get(e["course_short"])
        mode, submitter = resolve_mode(ccfg, e["title"])
        if mode == "ignore":
            continue
        if kind == "event":
            mode, submitter = "event", ""
        it = Item(
            id=e["id"], title=e["title"], course_id=e["course_id"],
            course_short=e["course_short"] or "Cá nhân",
            course_name=(ccfg or {}).get("name") or e["course_name"],
            module=e["module"], due=int(e["due"]), url=e["url"], action=e.get("action", ""),
            mode=mode, submitter=submitter, hours_left=(int(e["due"]) - now) / 3600,
            overridden=e["title"] in ((ccfg or {}).get("overrides") or {}),
            tags=["mail"] if e.get("source") == "mail" else [],
        )
        score_item(it, remind_hours)
        items.append(it)
    # Own work first, then group work, then plain events; inside each by score, then due time.
    rank = {"self": 0, "unclassified": 0, "group": 1, "event": 2}
    items.sort(key=lambda i: (rank.get(i.mode, 0), -i.score, i.due))
    return items


def done_items(events: list[dict], courses_cfg: dict, now: int, keep_days: int = 2) -> list[dict]:
    """Deadlines that are on the calendar but no longer in Timeline = already submitted
    (by you, or by a teammate for group assignments). Only recent / upcoming ones are shown."""
    out = []
    for e in events:
        if e.get("status") != "done" or e["due"] < now - keep_days * 86400:
            continue
        mode, submitter = resolve_mode(courses_cfg.get(e["course_short"]), e["title"])
        if mode == "ignore":
            continue
        out.append({"title": e["title"], "course_short": e["course_short"], "due": e["due"],
                    "url": e["url"], "mode": mode, "submitter": submitter})
    return sorted(out, key=lambda d: d["due"])
