"""HCMUT LMS (Moodle) client: SSO (CAS) login via Playwright, then Moodle AJAX web services.

We call the same internal endpoints the Moodle Dashboard uses (/lib/ajax/service.php),
so the data matches the Timeline block exactly and doesn't depend on page layout.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

from .config import PRIVATE_DIR

log = logging.getLogger(__name__)

SESSION_PATH = PRIVATE_DIR / "lms_session.json"
DEBUG_DIR = PRIVATE_DIR / "debug"


class LMSError(RuntimeError):
    pass


class LMSClient:
    def __init__(self, base_url: str, username: str, password: str, headless: bool = True):
        self.base = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.headless = headless
        self._pw = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self.sesskey: str | None = None

    # ------------------------------------------------------------------ lifecycle
    def __enter__(self) -> "LMSClient":
        self._pw = sync_playwright().start()
        self.browser = self._pw.chromium.launch(headless=self.headless)
        kwargs = {"locale": "vi-VN", "timezone_id": "Asia/Ho_Chi_Minh"}
        if SESSION_PATH.exists():
            kwargs["storage_state"] = str(SESSION_PATH)
        self.context = self.browser.new_context(**kwargs)
        self.context.set_default_timeout(30_000)
        self.page = self.context.new_page()
        return self

    def __exit__(self, *exc) -> None:
        try:
            if self.context:
                self.context.close()
            if self.browser:
                self.browser.close()
        finally:
            if self._pw:
                self._pw.stop()

    # ------------------------------------------------------------------ auth
    def _save_session(self) -> None:
        self.context.storage_state(path=str(SESSION_PATH))
        SESSION_PATH.chmod(0o600)

    def _debug_dump(self, name: str) -> Path:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        shot = DEBUG_DIR / f"{stamp}-{name}.png"
        try:
            self.page.screenshot(path=str(shot), full_page=True)
            (DEBUG_DIR / f"{stamp}-{name}.html").write_text(self.page.content(), encoding="utf-8")
        except Exception:  # noqa: BLE001 - best effort
            pass
        return shot

    def _logged_in(self) -> bool:
        url = self.page.url
        if "sso.hcmut.edu.vn" in url or "/login/" in url:
            return False
        try:
            self.sesskey = self.page.evaluate("() => (window.M && M.cfg && M.cfg.sesskey) || null")
        except Exception:  # noqa: BLE001
            self.sesskey = None
        return bool(self.sesskey)

    def ensure_login(self) -> None:
        self.page.goto(f"{self.base}/my/", wait_until="domcontentloaded")
        if self._logged_in():
            log.info("LMS: reused saved session")
            return
        self.login()

    def login(self) -> None:
        if not self.username or not self.password:
            raise LMSError("Thiếu HCMUT_USERNAME / HCMUT_PASSWORD trong file .env")
        log.info("LMS: logging in via SSO")
        self.page.goto(f"{self.base}/login/index.php?authCAS=CAS", wait_until="domcontentloaded")
        self._pass_sso(self.base)
        self.page.goto(f"{self.base}/my/", wait_until="domcontentloaded")
        if not self._logged_in():
            shot = self._debug_dump("lms-not-logged-in")
            raise LMSError(f"Đã qua SSO nhưng LMS chưa nhận phiên đăng nhập. Ảnh chụp: {shot}")
        self._save_session()
        log.info("LMS: login OK")

    def portal_cookies(self, url: str) -> list[dict]:
        """Open another HCMUT site through the same SSO and return its cookies."""
        if not self.username or not self.password:
            raise LMSError("Thiếu tài khoản HCMUT, hãy nhập ở mục Tài khoản")
        self.page.goto(url, wait_until="domcontentloaded")
        self._pass_sso(url)
        self._save_session()
        return self.context.cookies(url)

    def _pass_sso(self, target: str) -> None:
        """Fill the SSO form if it is showing, and wait to land on `target`."""
        if "sso.hcmut.edu.vn" in self.page.url:
            self.page.fill("#username", self.username)
            self.page.fill("#password", self.password)
            self.page.click("input[name=submit], button[type=submit]")
            try:
                self.page.wait_for_url(re.compile(re.escape(target) + r".*"), timeout=30_000)
            except Exception as e:  # still on SSO -> wrong password / captcha / outage
                msg = ""
                try:
                    msg = self.page.locator("#msg, .errors, .alert-danger").first.inner_text(timeout=2000)
                except Exception:  # noqa: BLE001
                    pass
                shot = self._debug_dump("sso-failed")
                raise LMSError(f"Đăng nhập SSO thất bại: {msg.strip() or e}. Ảnh chụp: {shot}") from e

    # ------------------------------------------------------------------ ajax
    def ajax(self, method: str, args: dict, _retry: bool = True):
        if not self.sesskey:
            self.ensure_login()
        url = f"{self.base}/lib/ajax/service.php?sesskey={self.sesskey}&info={method}"
        body = json.dumps([{"index": 0, "methodname": method, "args": args}])
        resp = self.context.request.post(url, data=body, headers={"Content-Type": "application/json"})
        if not resp.ok:
            raise LMSError(f"{method}: HTTP {resp.status}")
        try:
            payload = resp.json()
        except Exception as e:  # noqa: BLE001 - HTML login page etc.
            if _retry:
                self.login()
                return self.ajax(method, args, _retry=False)
            raise LMSError(f"{method}: phản hồi không phải JSON") from e
        # Session-level error comes back as a dict instead of a list
        if isinstance(payload, dict) and payload.get("error"):
            code = payload.get("errorcode", "")
            if _retry and code in {"servicerequireslogin", "invalidsesskey", "requireloginerror"}:
                self.login()
                return self.ajax(method, args, _retry=False)
            raise LMSError(f"{method}: {payload.get('error')} ({code})")
        item = payload[0]
        if item.get("error"):
            exc = item.get("exception") or {}
            raise LMSError(f"{method}: {exc.get('message', 'lỗi không rõ')} ({exc.get('errorcode', '')})")
        return item["data"]

    # ------------------------------------------------------------------ data
    def current_courses(self) -> list[dict]:
        data = self.ajax(
            "core_course_get_enrolled_courses_by_timeline_classification",
            {"offset": 0, "limit": 0, "classification": "inprogress", "sort": "fullname",
             "customfieldname": "", "customfieldvalue": ""},
        )
        return [
            {"id": c["id"], "fullname": c.get("fullname", ""), "shortname": c.get("shortname", ""),
             "url": c.get("viewurl", f"{self.base}/course/view.php?id={c['id']}"),
             "startdate": c.get("startdate", 0), "enddate": c.get("enddate", 0)}
            for c in data.get("courses", [])
        ]

    def action_events(self, time_from: int, time_to: int) -> list[dict]:
        events: list[dict] = []
        after = 0
        for _ in range(20):  # hard cap on pagination
            args = {"limitnum": 50, "timesortfrom": time_from, "timesortto": time_to,
                    "limittononsuspendedevents": True}
            if after:
                args["aftereventid"] = after
            data = self.ajax("core_calendar_get_action_events_by_timesort", args)
            batch = data.get("events", [])
            events.extend(batch)
            if len(batch) < 50:
                break
            after = data.get("lastid") or batch[-1]["id"]
        return [self._slim_event(e) for e in events]

    def calendar_events(self, time_from: int, time_to: int) -> list[dict]:
        """Every event in the Calendar block (same data as the month view on the Dashboard)."""
        from datetime import datetime
        d = datetime.fromtimestamp(time_from).replace(day=1)
        end = datetime.fromtimestamp(time_to)
        seen: dict[int, dict] = {}
        while (d.year, d.month) <= (end.year, end.month):
            data = self.ajax("core_calendar_get_calendar_monthly_view",
                             {"year": d.year, "month": d.month, "courseid": 1, "categoryid": 0,
                              "includenavigation": False, "mini": False, "day": 1})
            for week in data.get("weeks", []):
                for day in week.get("days", []):
                    for e in day.get("events", []):
                        seen.setdefault(e["id"], self._slim_event(e))
            d = d.replace(year=d.year + (d.month == 12), month=d.month % 12 + 1)
        return [e for e in seen.values() if e["due"] and time_from <= e["due"] <= time_to]

    def deadlines(self, time_from: int, time_to: int) -> tuple[list[dict], bool]:
        """Calendar events, each tagged with
             kind:   'deadline' (activity due/close) | 'event' (announcements, opens, user/course events)
             status: 'pending' (still in Timeline = action needed) | 'done' (left Timeline = submitted) | ''
        Falls back to Timeline only if the calendar service isn't available. Returns (events, used_calendar)."""
        timeline = self.action_events(time_from, time_to)
        pending = {e["id"] for e in timeline}
        try:
            cal = self.calendar_events(time_from, time_to)
        except LMSError:
            log.exception("calendar view unavailable, using Timeline only")
            for e in timeline:
                e.update(kind="deadline", status="pending")
            return timeline, False
        by_id = {e["id"]: e for e in cal}
        for e in timeline:                      # actionable events the calendar didn't return
            by_id.setdefault(e["id"], e)
        for e in by_id.values():
            is_deadline = bool(e["module"]) and e["eventtype"] not in ("open", "expectcompletionon")
            e["kind"] = "deadline" if is_deadline else "event"
            e["status"] = ("pending" if e["id"] in pending else "done") if is_deadline else ""
        return sorted(by_id.values(), key=lambda e: e["due"]), True

    @staticmethod
    def _slim_event(e: dict) -> dict:
        course = e.get("course") or {}
        action = e.get("action") or {}
        return {
            "id": e["id"],
            "title": e.get("activityname") or e.get("name", ""),
            "event_name": e.get("name", ""),
            "module": e.get("modulename", ""),
            "eventtype": e.get("eventtype", ""),
            "scope": e.get("normalisedeventtype", ""),     # course | site | user | group | category
            "instance": e.get("instance"),
            "due": e.get("timesort") or e.get("timestart"),
            "url": action.get("url") or e.get("url", ""),
            "action": action.get("name", ""),
            "actionable": action.get("actionable", True),
            "course_id": course.get("id"),
            "course_short": course.get("shortname", ""),
            "course_name": course.get("fullname", ""),
        }

    def course_contents(self, course_id: int) -> tuple[dict[str, str], list[dict]]:
        """(section id -> title, activities) of a course, from the same call the course page itself makes."""
        data = self.ajax("core_courseformat_get_state", {"courseid": course_id})
        data = json.loads(data) if isinstance(data, str) else data
        return {str(s["id"]): (s.get("title") or "").strip() for s in data.get("section", [])}, data.get("cm", [])

    def folder_files(self, url: str) -> list[dict]:
        """Files inside a Moodle folder activity."""
        self.page.goto(url, wait_until="domcontentloaded")
        links = self.page.evaluate(
            """() => Array.from(document.querySelectorAll('a[href*="/pluginfile.php/"][href*="/mod_folder/"]'))
                 .map(a => ({name: a.innerText.trim(), url: a.href}))""")
        return list({f["url"]: f for f in links if f["name"]}.values())

    def course_teachers(self, course_id: int, role_words: list[str]) -> list[dict]:
        """Scrape the participants page for teacher names (+ emails when visible)."""
        self.page.goto(f"{self.base}/user/index.php?id={course_id}&perpage=5000",
                       wait_until="domcontentloaded")
        rows = self.page.evaluate(
            """() => Array.from(document.querySelectorAll('table#participants tbody tr'))
                 .filter(tr => !tr.classList.contains('emptyrow'))
                 .map(tr => {
                   const a = tr.querySelector('a[href*="/user/view.php"]');
                   const cells = Array.from(tr.querySelectorAll('th, td')).map(c => c.innerText.trim());
                   return {name: a ? a.innerText.trim() : '', href: a ? a.href : '', cells};
                 })"""
        )
        role_re = re.compile("|".join(re.escape(w) for w in role_words), re.I)
        email_re = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
        teachers = []
        for r in rows:
            if not r["name"]:
                continue
            other = " | ".join(c for c in r["cells"] if r["name"] not in c)
            if not role_re.search(other):
                continue
            m = email_re.search(other)
            teachers.append({"name": r["name"], "email": m.group(0).lower() if m else "", "profile": r["href"]})
        for t in teachers:
            if not t["email"] and t["profile"]:
                t["email"] = self._profile_email(t["profile"])
        return teachers

    def _profile_email(self, url: str) -> str:
        try:
            self.page.goto(url, wait_until="domcontentloaded")
            href = self.page.locator('a[href^="mailto:"]').first.get_attribute("href", timeout=3000)
            return (href or "").removeprefix("mailto:").split("?")[0].lower()
        except Exception:  # noqa: BLE001 - email hidden by privacy settings
            return ""
