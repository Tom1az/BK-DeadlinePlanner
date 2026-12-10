"""Small JSON state store: run history, last LMS snapshot, teacher cache, seen events."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .config import PRIVATE_DIR

STATE_PATH = PRIVATE_DIR / "state.json"


class State:
    def __init__(self, path: Path = STATE_PATH):
        self.path = path
        self.data: dict = {}
        if path.exists():
            try:
                self.data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self.data = {}
        self.data.setdefault("runs", [])            # [{ts, ok_lms, ok_mail}]
        self.data.setdefault("teachers", {})        # course_id -> {fetched_at, teachers:[...]}
        self.data.setdefault("lms_snapshot", None)  # {fetched_at, courses, events}

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    # ---- runs ----
    def record_run(self, ok_lms: bool, ok_mail: bool) -> None:
        self.data["runs"].append({"ts": int(time.time()), "ok_lms": ok_lms, "ok_mail": ok_mail})
        self.data["runs"] = self.data["runs"][-60:]

    def ran_today_before(self) -> bool:
        today = time.strftime("%Y-%m-%d")
        return any(time.strftime("%Y-%m-%d", time.localtime(r["ts"])) == today for r in self.data["runs"])
