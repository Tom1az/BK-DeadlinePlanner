"""Google Calendar: one-way sync of open deadlines, plus reading events for the Hôm nay / Lịch screens.

Every open deadline becomes a short event that ENDS at the due time (so it shows up as a block right
before the deadline). Events get a deterministic id (`bkdp<lms id>`), so syncing again updates in place
instead of duplicating. Deadlines that are submitted / ignored / gone are removed from the calendar.
Only events created by this tool are ever touched.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re

from .config import PRIVATE_DIR
from .mail import CLIENT_SECRET, MailError

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]   # events only, no access to other calendar settings
TOKEN_PATH = PRIVATE_DIR / "gcal_token.json"
TZ = "Asia/Ho_Chi_Minh"


class CalendarError(RuntimeError):
    pass


def authorized() -> bool:
    return TOKEN_PATH.exists()


def authorize(login_hint: str = "", open_url=None) -> str:
    """Interactive one-time OAuth for Calendar. Returns the calendar id's display name."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not CLIENT_SECRET.exists():
        raise MailError(f"Chưa có OAuth client. Đặt file JSON tải từ Google Cloud vào: {CLIENT_SECRET}")
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)

    class _Opener:
        @staticmethod
        def open(url, new=1, autoraise=True):
            if open_url:
                open_url(url)
            return True

    import webbrowser
    orig_get = webbrowser.get
    webbrowser.get = lambda *a, **k: _Opener()  # type: ignore[assignment]
    try:
        creds = flow.run_local_server(
            port=0, open_browser=True, prompt="consent",
            authorization_prompt_message="Nếu trình duyệt không tự mở, hãy mở link sau:\n{url}\n",
            success_message="Xong! Bạn có thể đóng tab này và quay lại BK-DeadlinePlanner.",
            **({"login_hint": login_hint} if login_hint else {}),
        )
    finally:
        webbrowser.get = orig_get
    TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    os.chmod(TOKEN_PATH, 0o600)
    return _service(creds).calendars().get(calendarId="primary").execute().get("summary", "primary")


def _creds():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not TOKEN_PATH.exists():
        raise CalendarError("Chưa cấp quyền Google Calendar. Vào tab Tài khoản → Google Calendar → Cấp quyền "
                            "(hoặc chạy: ./bk auth-calendar)")
    creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if not creds.valid:
        try:
            creds.refresh(Request())
        except Exception as e:  # noqa: BLE001
            raise CalendarError(f"Token Google Calendar hết hạn, hãy cấp quyền lại ({e})") from e
        TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    return creds


def _service(creds):
    from googleapiclient.discovery import build
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def explain(e: Exception) -> dict:
    """Error -> {msg, url}: a sentence the user can act on, and where to fix it (if anywhere)."""
    text = str(e)
    if "accessNotConfigured" in text or "has not been used in project" in text:
        m = re.search(r"project[= ](\d+)", text)
        return {"msg": "Google Calendar API chưa bật trong Google Cloud project của bạn. Bật xong đợi vài phút rồi tải lại.",
                "url": "https://console.cloud.google.com/apis/library/calendar-json.googleapis.com"
                       + (f"?project={m.group(1)}" if m else "")}
    if isinstance(e, CalendarError):
        return {"msg": text, "url": ""}
    if "notFound" in text or "HttpError 404" in text:
        return {"msg": "Không tìm thấy một lịch trong agenda.calendars của config.yaml.", "url": ""}
    return {"msg": "Không đọc được Google Calendar. Kiểm tra mạng rồi tải lại.", "url": ""}


def list_events(start: int, end: int, calendars: list[str]) -> list[dict]:
    """Raw events (recurring ones expanded) overlapping [start, end) from every calendar id given."""
    iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()   # noqa: E731
    svc = _service(_creds())
    out: list[dict] = []
    for cal in calendars:
        token = None
        while True:
            r = svc.events().list(calendarId=cal, timeMin=iso(start), timeMax=iso(end), singleEvents=True,
                                  orderBy="startTime", maxResults=250, pageToken=token).execute()
            out += r.get("items", [])
            token = r.get("nextPageToken")
            if not token:
                break
    return out


def insert_hold(summary: str, start: int, end: int) -> str:
    """Block study time. Marked `bkhold` so only events made here can be removed again."""
    iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()   # noqa: E731
    body = {"summary": summary, "description": "(Giữ giờ từ BK Study Hub)",
            "start": {"dateTime": iso(start), "timeZone": TZ}, "end": {"dateTime": iso(end), "timeZone": TZ},
            "extendedProperties": {"private": {"bkhold": "1"}}}
    return _service(_creds()).events().insert(calendarId="primary", body=body).execute()["id"]


def delete_hold(event_id: str) -> None:
    svc = _service(_creds())
    ev = svc.events().get(calendarId="primary", eventId=event_id).execute()
    if ((ev.get("extendedProperties") or {}).get("private") or {}).get("bkhold") != "1":
        raise CalendarError("Sự kiện này không do app tạo nên app không xoá")
    svc.events().delete(calendarId="primary", eventId=event_id).execute()


def _event_body(it: dict, cfg: dict) -> dict:
    due = dt.datetime.fromtimestamp(it["due"], dt.timezone.utc)
    start = due - dt.timedelta(minutes=int(cfg.get("duration_minutes", 30)))
    who = {"self": "Tự nộp", "unclassified": "Chưa phân loại"}.get(it["mode"], f"{it['submitter']} nộp")
    desc = [f"Môn: {it['course_short']} · {it['course_name']}", f"Ai nộp: {who}"]
    if it.get("url"):
        desc.append(it["url"])
    desc.append("\n(Tạo tự động bởi BK-DeadlinePlanner)")
    return {
        "summary": f"[{it['course_short']}] {it['title']}",
        "description": "\n".join(desc),
        "start": {"dateTime": start.isoformat(), "timeZone": TZ},
        "end": {"dateTime": due.isoformat(), "timeZone": TZ},
        "source": {"title": "LMS HCMUT", "url": it["url"]} if it.get("url", "").startswith("http") else None,
        "reminders": {"useDefault": False,
                      "overrides": [{"method": "popup", "minutes": int(m)} for m in cfg.get("reminders_minutes", [1440, 120])]},
        "extendedProperties": {"private": {"bkdp": "1"}},
    }


def sync(items: list, cfg: dict, state: dict) -> dict:
    """items: priority.Item list. state: State.data (stores which events we created). Returns counts."""
    from googleapiclient.errors import HttpError

    cal = cfg.get("calendar_id", "primary")
    include = set(cfg.get("include_modes", ["self", "unclassified", "group"]))
    wanted: dict[str, dict] = {}
    for it in items:
        d = it.to_dict() if hasattr(it, "to_dict") else it
        if d["mode"] in include and d["due"] > 0:
            wanted[f"bkdp{d['id']}"] = d

    synced: dict[str, str] = state.setdefault("gcal_synced", {})   # event id -> content hash
    svc = _service(_creds())
    counts = {"created": 0, "updated": 0, "deleted": 0, "unchanged": 0}

    for eid, d in wanted.items():
        body = _event_body(d, cfg)
        body = {k: v for k, v in body.items() if v is not None}
        digest = hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()
        if synced.get(eid) == digest:
            counts["unchanged"] += 1
            continue
        try:
            svc.events().insert(calendarId=cal, body={**body, "id": eid}).execute()
            counts["created"] += 1
        except HttpError as e:
            if e.resp.status != 409:   # 409 = id exists (or was deleted earlier): patch and re-confirm it
                raise
            svc.events().patch(calendarId=cal, eventId=eid, body={**body, "status": "confirmed"}).execute()
            counts["updated"] += 1
        synced[eid] = digest

    for eid in [e for e in synced if e not in wanted]:
        try:
            svc.events().delete(calendarId=cal, eventId=eid).execute()
            counts["deleted"] += 1
        except HttpError as e:
            if e.resp.status not in (404, 410):
                raise
        del synced[eid]

    log.info("calendar sync: %s", counts)
    return counts
