"""Load config.yaml + .env, and resolve project / private data paths."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_DIR / "config.yaml"
# Secrets & state live outside the project folder so they never end up in git.
PRIVATE_DIR = Path(os.environ.get("BK_PLANNER_HOME", Path.home() / ".config" / "bk-deadline-planner"))
_LEGACY_PRIVATE_DIR = Path.home() / ".config" / "bk-morning"   # name used before the rename

# One-time migration from the old folder name (keeps LMS session, Gmail tokens, state).
if "BK_PLANNER_HOME" not in os.environ and not PRIVATE_DIR.exists() and _LEGACY_PRIVATE_DIR.is_dir():
    _LEGACY_PRIVATE_DIR.rename(PRIVATE_DIR)

DEFAULTS: dict = {
    "lms": {
        "base_url": "https://lms.hcmut.edu.vn",
        "lookback_days": 7,      # still show overdue items up to N days old
        "lookahead_days": 60,
        "teacher_roles": ["giáo viên", "giảng viên", "teacher", "trợ giảng", "trợ lý"],
        "teacher_cache_days": 7,
        "headless": True,
    },
    "mail": {
        "domain": "hcmut.edu.vn",
        "lookback_days": 3,
        "show_other_domain_mail": True,   # non-teacher mail from the domain (phòng ban, ...)
        "extra_teachers": [],             # emails or full names
        "ignore_senders": [],             # emails to skip
        "accounts": [],
    },
    "output": {
        "dir": "output",
        "open_browser": "first_of_day",   # always | first_of_day | never
        "toast": True,
        "ui_window": "app",               # app = own window (Chrome/Edge app mode) | browser = normal tab
    },
    "priority": {
        "remind_group_hours": 48,         # show "nhắc nhóm" when group item due within N hours
    },
    "courses": {},
}


def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class Config:
    raw: dict
    username: str = ""
    password: str = ""
    path: Path = CONFIG_PATH
    errors: list[str] = field(default_factory=list)

    @property
    def lms(self) -> dict:
        return self.raw["lms"]

    @property
    def mail(self) -> dict:
        return self.raw["mail"]

    @property
    def output(self) -> dict:
        return self.raw["output"]

    @property
    def priority(self) -> dict:
        return self.raw["priority"]

    @property
    def courses(self) -> dict:
        if self.raw.get("courses") is None:
            self.raw["courses"] = {}
        return self.raw["courses"]

    @property
    def output_dir(self) -> Path:
        p = Path(self.output["dir"])
        return p if p.is_absolute() else PROJECT_DIR / p

    def save(self, mail_accounts: bool = False) -> None:
        """Persist the user-editable parts (keeps defaults out of the file)."""
        existing = {}
        if self.path.exists():
            existing = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        existing["courses"] = self.courses
        if mail_accounts:
            existing.setdefault("mail", {})["accounts"] = self.mail.get("accounts") or []
        self.path.write_text(
            yaml.safe_dump(existing, allow_unicode=True, sort_keys=False, width=120),
            encoding="utf-8",
        )


def load_config() -> Config:
    load_dotenv(PROJECT_DIR / ".env")
    PRIVATE_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(PRIVATE_DIR, 0o700)

    user_cfg = {}
    if CONFIG_PATH.exists():
        user_cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    cfg = Config(raw=_merge(DEFAULTS, user_cfg))
    cfg.username = os.environ.get("HCMUT_USERNAME", "").strip()
    cfg.password = os.environ.get("HCMUT_PASSWORD", "")
    return cfg
