"""Read recent mail from the school domain (Gmail API or IMAP) and flag teacher senders."""
from __future__ import annotations

import base64
import email.utils
import html
import imaplib
import logging
import os
import re
import unicodedata
from email.header import decode_header, make_header
from pathlib import Path

from .config import PRIVATE_DIR

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
CLIENT_SECRET = PRIVATE_DIR / "google_client_secret.json"
TOKEN_DIR = PRIVATE_DIR / "gmail_tokens"


class MailError(RuntimeError):
    pass


def _token_path(account: dict) -> Path:
    key = account.get("token_file") or re.sub(r"\W+", "_", account["name"]).strip("_").lower()
    return TOKEN_DIR / f"{key}.json"


# ---------------------------------------------------------------- body text
def html_to_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _walk(part: dict):
    yield part
    for p in part.get("parts") or []:
        yield from _walk(p)


def _b64(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def gmail_body_text(payload: dict) -> str:
    """Text of a Gmail API `payload` (format=full): the text/plain part, else the HTML part as text."""
    parts = [p for p in _walk(payload) if not p.get("filename") and (p.get("body") or {}).get("data")]
    for mime in ("text/plain", "text/html"):
        p = next((p for p in parts if p.get("mimeType") == mime), None)
        if p:
            raw = _b64(p["body"]["data"])
            return (raw if mime == "text/plain" else html_to_text(raw)).strip()
    return ""


def email_body_text(msg) -> str:
    """Same for an email.message.Message (IMAP)."""
    found = {}
    for part in msg.walk():
        ctype = part.get_content_type()
        if ctype in ("text/plain", "text/html") and not part.get_filename() and ctype not in found:
            payload = part.get_payload(decode=True) or b""
            found[ctype] = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    if "text/plain" in found:
        return found["text/plain"].strip()
    return html_to_text(found.get("text/html", "")).strip()


# ---------------------------------------------------------------- Gmail API
def authorize_gmail(account: dict, open_url=None) -> str:
    """Interactive one-time OAuth. Returns the authorized email address."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    if not CLIENT_SECRET.exists():
        raise MailError(f"Chưa có OAuth client. Đặt file JSON tải từ Google Cloud vào: {CLIENT_SECRET}")
    TOKEN_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(TOKEN_DIR, 0o700)
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)

    class _Opener:  # webbrowser-like shim so the URL opens in the Windows browser
        @staticmethod
        def open(url, new=1, autoraise=True):
            if open_url:
                open_url(url)
            return True

    extra = {"login_hint": account["email"]} if account.get("email") else {}
    import webbrowser
    orig_get = webbrowser.get
    webbrowser.get = lambda *a, **k: _Opener()  # type: ignore[assignment]
    try:
        creds = flow.run_local_server(
            port=0, open_browser=True, prompt="consent",
            authorization_prompt_message="Nếu trình duyệt không tự mở, hãy mở link sau "
                                         f"và đăng nhập đúng tài khoản [{account['name']}]:\n{{url}}\n",
            success_message="Xong! Bạn có thể đóng tab này và quay lại terminal.",
            **extra,
        )
    finally:
        webbrowser.get = orig_get
    path = _token_path(account)
    path.write_text(creds.to_json(), encoding="utf-8")
    os.chmod(path, 0o600)
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    return service.users().getProfile(userId="me").execute()["emailAddress"]


def _gmail_fetch(account: dict, query: str, max_results: int = 40) -> list[dict]:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    path = _token_path(account)
    if not path.exists():
        raise MailError(f"[{account['name']}] chưa cấp quyền. Chạy: ./bk auth-gmail \"{account['name']}\"")
    creds = Credentials.from_authorized_user_file(str(path), SCOPES)
    if not creds.valid:
        try:
            creds.refresh(Request())
        except Exception as e:  # noqa: BLE001 - revoked / expired refresh token
            raise MailError(f"[{account['name']}] token hết hạn, chạy lại: ./bk auth-gmail \"{account['name']}\" ({e})") from e
        path.write_text(creds.to_json(), encoding="utf-8")
    svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
    me = svc.users().getProfile(userId="me").execute()["emailAddress"]
    resp = svc.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
    out = []
    for m in resp.get("messages", []):
        msg = svc.users().messages().get(userId="me", id=m["id"], format="full").execute()
        h = {x["name"].lower(): x["value"] for x in msg.get("payload", {}).get("headers", [])}
        name, addr = email.utils.parseaddr(h.get("from", ""))
        out.append({
            "id": msg["id"], "body": gmail_body_text(msg.get("payload", {})),
            "account": account["name"], "account_email": me,
            "from_name": name, "from_email": addr.lower(),
            "subject": h.get("subject", "(không tiêu đề)"),
            "snippet": msg.get("snippet", ""),
            "ts": int(msg.get("internalDate", "0")) // 1000,
            "unread": "UNREAD" in msg.get("labelIds", []),
            "url": f"https://mail.google.com/mail/?authuser={me}#all/{msg['threadId']}",
        })
    return out


# ---------------------------------------------------------------- IMAP fallback
def _imap_fetch(account: dict, domain: str, days: int) -> list[dict]:
    user = os.environ.get(account.get("user_env", ""), account.get("user", ""))
    pwd = os.environ.get(account.get("password_env", ""), "")
    if not user or not pwd:
        raise MailError(f"[{account['name']}] thiếu user/app password cho IMAP trong .env")
    host = account.get("host", "imap.gmail.com")
    out = []
    with imaplib.IMAP4_SSL(host) as M:
        M.login(user, pwd)
        M.select("INBOX", readonly=True)
        if "gmail" in host:
            typ, data = M.search(None, "X-GM-RAW", f'"from:{domain} newer_than:{days}d"')
        else:
            import datetime as dt
            since = (dt.date.today() - dt.timedelta(days=days)).strftime("%d-%b-%Y")
            typ, data = M.search(None, f'(FROM "{domain}" SINCE {since})')
        ids = data[0].split()[-40:]
        for i in reversed(ids):
            typ, d = M.fetch(i, "(FLAGS BODY.PEEK[])")
            meta, raw = d[0][0].decode(errors="ignore"), d[0][1]
            msg = email.message_from_bytes(raw)
            name, addr = email.utils.parseaddr(str(make_header(decode_header(msg.get("From", "")))))
            date = email.utils.parsedate_to_datetime(msg.get("Date")) if msg.get("Date") else None
            out.append({
                "id": (msg.get("Message-ID") or "").strip() or f"imap:{user}:{i.decode()}",
                "body": email_body_text(msg),
                "account": account["name"], "account_email": user,
                "from_name": name, "from_email": addr.lower(),
                "subject": str(make_header(decode_header(msg.get("Subject", "(không tiêu đề)")))),
                "snippet": " ".join(email_body_text(msg).split())[:200], "ts": int(date.timestamp()) if date else 0,
                "unread": "\\Seen" not in meta,
                "url": f"https://mail.google.com/mail/?authuser={user}#inbox" if "gmail" in host else "",
            })
    return out


# ---------------------------------------------------------------- teacher matching
def norm_name(s: str) -> frozenset[str]:
    s = unicodedata.normalize("NFD", s.replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    s = re.sub(r"\b(ts|ths|pgs|gs|thay|co|dr|msc|phd)\b\.?", " ", s)  # titles
    return frozenset(re.findall(r"[a-z]+", s))


class TeacherMatcher:
    def __init__(self, teachers: list[dict], extra: list[str]):
        self.by_email: dict[str, dict] = {}
        self.by_name: dict[frozenset, dict] = {}
        for t in teachers:
            if t.get("email"):
                self.by_email[t["email"].lower()] = t
            key = norm_name(t["name"])
            if len(key) >= 2:
                self.by_name[key] = t
        for e in extra or []:
            if "@" in e:
                self.by_email.setdefault(e.lower(), {"name": e, "courses": []})
            else:
                self.by_name.setdefault(norm_name(e), {"name": e, "courses": []})

    def match(self, from_name: str, from_email: str) -> dict | None:
        if from_email in self.by_email:
            return self.by_email[from_email]
        key = norm_name(from_name)
        return self.by_name.get(key) if len(key) >= 2 else None


def collect_mail(cfg_mail: dict, teachers: list[dict], self_emails: set[str]) -> tuple[list[dict], list[dict], list[str]]:
    """Returns (teacher_mails, other_domain_mails, errors)."""
    domain = cfg_mail["domain"]
    days = int(cfg_mail["lookback_days"])
    ignore = {e.lower() for e in cfg_mail.get("ignore_senders") or []}
    matcher = TeacherMatcher(teachers, cfg_mail.get("extra_teachers") or [])
    msgs, errors = [], []
    for acc in cfg_mail.get("accounts") or []:
        try:
            if acc.get("type", "gmail_api") == "imap":
                got = _imap_fetch(acc, domain, days)
            else:
                got = _gmail_fetch(acc, f"from:{domain} newer_than:{days}d -in:chats")
            log.info("mail %s: %d messages", acc["name"], len(got))
            msgs.extend(got)
        except MailError as e:
            log.warning("%s", e)
            errors.append(str(e))
            continue
        except Exception as e:  # noqa: BLE001 - one account failing shouldn't kill the run
            log.exception("mail %s failed", acc.get("name"))
            errors.append(str(e) if isinstance(e, MailError) else f"[{acc.get('name')}] {e}")
    own = {m["account_email"].lower() for m in msgs} | self_emails
    teacher_mails, other = [], []
    seen = set()
    for m in sorted(msgs, key=lambda x: -x["ts"]):
        dedup = (m["from_email"], m["subject"], m["ts"] // 60)
        if dedup in seen or m["from_email"] in own or m["from_email"] in ignore:
            continue
        seen.add(dedup)
        if not m["from_email"].endswith(domain):
            continue
        t = matcher.match(m["from_name"], m["from_email"])
        if t:
            m["teacher"] = t["name"]
            m["teacher_courses"] = t.get("courses", [])
            teacher_mails.append(m)
        else:
            other.append(m)
    return teacher_mails, other, errors
