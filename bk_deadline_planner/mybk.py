"""mybk course registration: look up classes, and register the ones the user approved.

Look-ups go through _send, which only accepts the names in READ. The single request that changes anything is
_register, and only Portal.submit calls it: once per class, for a review the user has just approved on the
screen, never repeated by itself. Changing groups and cancelling are not implemented. It never logs out,
because mybk may drop the registrations of that session on logout.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from .config import Config

log = logging.getLogger(__name__)

BASE = "https://mybk.hcmut.edu.vn/dkmh/"
READ = {"dangKyMonHocForm", "ketQuaDangKyView", "getDanhSachDotDK", "getLichDangKy", "getDanhSachMonHocDangKy",
        "searchMonHocDangKy", "getThongTinNhomLopMonHoc", "getKetQuaDangKy"}
GROUPS_TTL = 300        # seats change while registration is open
PERIOD_TTL = 1800
MAX_COURSES = 40
REVIEW_TTL = 600        # an approval is for what was on the screen a moment ago
_PERIOD = re.compile(r"HK(\d{3})_D(\d+)")     # the regular rounds; not English tests, MOOC or summer extras
_TZ = dt.timezone(dt.timedelta(hours=7))


class PortalError(RuntimeError):
    pass


class _Stale(PortalError):
    """The answer is not what the page normally sends: most likely the session ended."""


# ------------------------------------------------------------------ parsing
class _Rows(HTMLParser):
    """Every table row as (attributes, cell texts). Rows of a nested table come before the row around them."""

    def __init__(self, html: str):
        super().__init__(convert_charrefs=True)
        self.rows: list[tuple[dict, list[str]]] = []
        self._open: list[tuple[dict, list[str]]] = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._open.append((dict(attrs), []))
        elif tag in ("td", "th") and self._open:
            self._open[-1][1].append("")
        elif self._open and "dangKyNhomLopMonHoc" in (dict(attrs).get("onclick") or ""):
            self._open[-1][0]["register"] = dict(attrs)["onclick"]      # the row's "Chọn" button

    def handle_data(self, data):
        if self._open and self._open[-1][1]:
            self._open[-1][1][-1] += data

    def handle_endtag(self, tag):
        if tag == "tr" and self._open:
            attrs, cells = self._open.pop()
            self.rows.append((attrs, [" ".join(c.split()) for c in cells]))


def _when(s: str) -> dt.datetime | None:
    try:
        return dt.datetime.strptime(s, "%d/%m/%Y %H:%M").replace(tzinfo=_TZ)
    except ValueError:
        return None


def parse_periods(html: str) -> list[dict]:
    out = []
    for attrs, c in _Rows(html).rows:
        m = re.search(r"ketQuaDangKyView\((\d+)", attrs.get("onclick") or "")
        if m and len(c) >= 5:
            out.append({"id": m[1], "code": c[1], "title": c[2], "start": _when(c[3]), "end": _when(c[4])})
    return out


def choose_period(periods: list[dict], now: dt.datetime) -> dict:
    """The regular round that is open now, else the latest one that has started."""
    ok = [(tuple(map(int, _PERIOD.fullmatch(p["code"]).groups())), p) for p in periods
          if _PERIOD.fullmatch(p["code"]) and p["start"] and p["end"] and p["start"] <= now]
    if not ok:
        raise PortalError("mybk chưa có đợt đăng ký môn nào để tra lớp")
    current = [x for x in ok if now <= x[1]["end"]]
    return {**max(current or ok, key=lambda x: x[0])[1], "open": bool(current)}


def parse_courses(html: str) -> list[dict]:
    out = []
    for attrs, c in _Rows(html).rows:
        m = re.fullmatch(r"monHoc(\d+)", attrs.get("id") or "")
        if m and len(c) >= 5:
            credits = re.match(r"\d+", c[4])
            out.append({"id": m[1], "code": c[2], "name": c[3], "credits": int(credits[0]) if credits else 0})
    return out


def parse_slot(c: list[str]) -> dict | None:
    """[Thứ, Tiết, Phòng, CS, BT/TN, Tuần]. None when the university has not set the day or the periods."""
    from .timetable import parse_day, parse_time
    periods = re.findall(r"\d+", c[1])
    if not periods:
        return None
    try:
        day, (start, end) = parse_day(c[0]), parse_time(f"{periods[0]}-{periods[-1]}")
    except ValueError:
        return None
    room = "" if not c[2].strip("- ") else c[2] + (f" (CS{c[3]})" if c[3] else "")
    # "123--6789-1234": the character at position n stands for week n+1 and shows its last digit
    weeks = [i + 1 for i, ch in enumerate(c[5]) if ch.isdigit()]
    return {"day": day, "start": start, "end": end, "room": room, "weeks": weeks}


def parse_groups(html: str) -> list[dict]:
    out: list[dict] = []
    for attrs, c in _Rows(html).rows:
        # internships print a negative class size, such as 56/-5
        seats = re.fullmatch(r"(\d+)\s*/\s*(-?\d+)", c[1]) if len(c) == 9 else None
        if seats:
            m = re.search(r"dangKyNhomLopMonHoc\(this,\s*(\d+)", attrs.get("register", ""))
            out.append({"name": c[0], "nlmh": m[1] if m else "", "taken": int(seats[1]), "seats": int(seats[2]), "lang": c[2],
                        "slots": [], "unscheduled": False})
        elif len(c) == 6 and out and c[0] != "Thứ":
            slot = parse_slot(c)
            if not slot:
                out[-1]["unscheduled"] = True
            elif slot not in out[-1]["slots"]:
                out[-1]["slots"].append(slot)
    for g in out:
        g["slots"].sort(key=lambda s: (s["day"], s["start"]))
    return out


def parse_registered(html: str) -> list[dict]:
    """Courses on the registration slip. Raises when the count differs from the total mybk prints."""
    import html as h
    out = []
    for part in re.split(r'<div class="panel panel-default">', html)[1:]:
        head = " ".join(h.unescape(re.sub(r"<[^>]+>", " ", part.split("</h4>")[0].split('panel-title">')[-1])).split())
        m = re.fullmatch(r"(?:\d+ )?([A-Z0-9_]+) - (.+?) (\d+)(?:\.\d+)?", head)
        groups = parse_groups(part)
        if m and groups:
            g = groups[0]
            out.append({"code": m[1], "name": m[2], "credits": int(m[3]), "group": g["name"],
                        "slots": g["slots"], "unscheduled": g["unscheduled"]})
    totals = re.findall(r"Tổng số môn đăng ký:\s*(\d+)", html)
    if sum(map(int, totals)) != len(out):
        raise PortalError("Không đọc đúng phiếu đăng ký trên mybk, hãy xem trực tiếp trên mybk")
    return out


# ------------------------------------------------------------------ session
def _message(text: str) -> str:
    try:
        return " ".join(re.sub(r"<[^>]+>", " ", str(json.loads(text).get("msg") or "")).split())
    except (json.JSONDecodeError, AttributeError):
        return ""


class Portal:
    def __init__(self) -> None:
        self.lock = threading.Lock()          # mybk keeps the chosen round in the session: one look-up at a time
        self.cookie = ""
        self.period: dict | None = None
        self.period_at = 0.0
        self.courses: dict[str, dict] = {}
        self.groups: dict[str, tuple[float, list[dict]]] = {}
        self.reviews: dict[str, tuple[float, list[dict]]] = {}

    def _login(self, cfg: Config) -> None:
        from .lms import LMSClient
        with LMSClient(cfg.lms["base_url"], cfg.username, cfg.password, headless=True) as c:
            jar = c.portal_cookies(BASE)
        self.cookie = "; ".join(f"{k['name']}={k['value']}" for k in jar)
        self.period = None

    def _send(self, action: str, data: dict | None = None) -> str:
        if action not in READ:
            raise PortalError(f"{action} không phải lệnh tra cứu")
        text = self._request(action, data)
        if text.lstrip().startswith("{"):
            raise _Stale(_message(text) or "mybk không trả kết quả")
        return text

    def _register(self, nlmh: str) -> tuple[bool, str]:
        """Register one class for real. mybk records it at once."""
        text = self._request("dangKy", {"NLMHId": nlmh})
        try:
            code = str(json.loads(text).get("code", ""))
        except (json.JSONDecodeError, AttributeError) as e:
            raise PortalError("mybk trả lời không rõ") from e
        return bool(code) and code.upper() != "ERROR", _message(text)

    def _request(self, action: str, data: dict | None) -> str:
        req = urllib.request.Request(f"{BASE}{action}.action", headers={
            "Cookie": self.cookie, "X-Requested-With": "XMLHttpRequest", "User-Agent": "Mozilla/5.0",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
            data=None if data is None else urllib.parse.urlencode(data).encode())
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                url, text = r.geturl(), r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise _Stale(f"mybk trả lỗi {e.code}") from e
        except OSError as e:
            raise PortalError("Không kết nối được mybk, hãy kiểm tra mạng rồi thử lại") from e
        if not url.startswith(BASE) or "cas/login" in text:
            raise _Stale("Phiên mybk đã hết hạn")
        return text

    def _open_period(self) -> None:
        if self.period and time.time() - self.period_at < PERIOD_TTL:
            return
        periods = parse_periods(self._send("dangKyMonHocForm"))
        if not periods:
            raise _Stale("Không đọc được danh sách đợt đăng ký trên mybk")
        p = choose_period(periods, dt.datetime.now(_TZ))
        self._send("ketQuaDangKyView", {"hocKyId": p["id"]})
        rounds = self._send("getDanhSachDotDK", {"hocKyId": p["id"]})
        m = re.search(r"getLichDangKyByDotDKId\(this,\s*(\d+),\s*(\d+),\s*(true|false),\s*'([^']*)'", rounds)
        if not m:
            raise _Stale("Không mở được đợt đăng ký trên mybk")
        if m[3] == "true":
            raise PortalError(f"mybk không cho bạn đăng ký đợt {p['code']}: {m[4].strip() or 'không rõ lý do'}")
        self._send("getLichDangKy", {"dotDKId": m[2], "dotDKHocVienId": m[1]})
        self._send("getDanhSachMonHocDangKy", {"dotDKId": m[2]})
        self.period, self.period_at = p, time.time()
        self.courses, self.groups = {}, {}

    def _run(self, cfg: Config, fn):
        """Run a look-up; on a dead session sign in once and try again."""
        with self.lock:
            if self.cookie:
                try:
                    self._open_period()
                    return fn()
                except _Stale as e:
                    log.info("mybk: signing in again (%s)", e)
            self._login(cfg)
            self._open_period()
            return fn()

    def _groups(self, cid: str, fresh: bool = False) -> list[dict]:
        at, groups = self.groups.get(cid, (0.0, []))
        if fresh or time.time() - at > GROUPS_TTL:
            groups = parse_groups(self._send("getThongTinNhomLopMonHoc", {"monHocId": cid}))
            self.groups[cid] = (time.time(), groups)
        return groups

    def search(self, cfg: Config, q: str) -> dict:
        q = " ".join(q.split())
        if len(q) < 3:                       # an empty search makes mybk list every class
            raise PortalError("Gõ ít nhất 3 ký tự của mã hoặc tên môn")

        def look() -> dict:
            found = parse_courses(self._send("searchMonHocDangKy", {"msmh": q}))
            shown = found[:MAX_COURSES]
            self.courses.update({c["id"]: c for c in shown})
            p = self.period
            return {"period": {"code": p["code"], "open": p["open"], "end": p["end"].strftime("%H:%M %d/%m")},
                    "courses": [dict(c) for c in shown], "more": len(found) - len(shown)}
        return self._run(cfg, look)

    def course(self, cfg: Config, cid: str) -> dict:
        """One course from an earlier search, with its groups."""
        if cid not in self.courses:
            raise PortalError("Hãy tìm lại môn này")
        c = dict(self.courses[cid])
        return {**c, "groups": [dict(g) for g in self._run(cfg, lambda: self._groups(cid))]}

    # -------------------------------------------------------------- registering
    def _registered(self) -> list[dict]:
        from . import timetable
        found = parse_registered(self._send("getKetQuaDangKy", {}))
        timetable.save_registered(found, self.period["code"].split("_")[0] if self.period else "")
        return found

    def registered(self, cfg: Config) -> list[dict]:
        return self._run(cfg, self._registered)

    def review(self, cfg: Config, picks: list[dict]) -> dict:
        """Check every picked class against mybk as it is now. Registers nothing; returns what submit() would send."""
        from . import timetable

        def look() -> dict:
            if not self.period["open"]:
                raise PortalError(f"Đợt {self.period['code']} đã đóng, chưa đăng ký được")
            have = {c["code"]: c for c in self._registered()}
            items = []
            for p in picks:
                it = {**p, "slots": p["slots"], "ready": False, "note": ""}
                items.append(it)
                if p["code"] in have:
                    g = have[p["code"]]["group"]
                    it["note"] = ("Đã đăng ký rồi" if g == p["group"]
                                  else f"Đã đăng ký nhóm {g}. Muốn đổi nhóm hãy đổi trên mybk")
                    continue
                c = next((c for c in parse_courses(self._send("searchMonHocDangKy", {"msmh": p["code"]}))
                          if c["code"] == p["code"]), None)
                g = next((g for g in self._groups(c["id"], fresh=True) if g["name"] == p["group"]), None) if c else None
                if not g:
                    it["note"] = "Không có lớp này trong đợt đang mở"
                    continue
                self.courses[c["id"]] = c
                timetable.put_group(c, g)            # the draft follows mybk if the schedule was changed
                it.update(name=c["name"], credits=c["credits"], slots=g["slots"], unscheduled=g["unscheduled"],
                          taken=g["taken"], seats=g["seats"], cid=c["id"], nlmh=g["nlmh"], ready=bool(g["nlmh"]))
                if not g["nlmh"]:
                    it["note"] = "Lớp đã đầy" if g["taken"] >= g["seats"] else "mybk không cho chọn lớp này"
            return {"items": items, "period": {"code": self.period["code"], "end": self.period["end"].strftime("%H:%M %d/%m")}}
        out = self._run(cfg, look)
        clashes = timetable.overview()["clashes"]
        token = ""
        if not clashes and any(i["ready"] for i in out["items"]):
            token = secrets.token_urlsafe(16)
            self.reviews = {token: (time.time(), [dict(i) for i in out["items"] if i["ready"]])}
        return {**out, "clashes": clashes, "token": token}

    def submit(self, cfg: Config, token: str) -> list[dict]:
        """Register exactly the classes of an approved review, one request each. The slip is read again at the end:
        a class counts as registered only when mybk lists it."""
        at, items = self.reviews.pop(token, (0.0, []))       # one use: a double click cannot send twice
        if not items or time.time() - at > REVIEW_TTL:
            raise PortalError("Bản duyệt đã hết hạn hoặc đã gửi rồi, hãy duyệt lại")
        have = {c["code"] for c in self.registered(cfg)}      # also makes sure the session is alive before sending
        with self.lock:
            stop = ""
            for it in items:
                it.update(state="skipped", note=stop)
                if stop:
                    continue
                if it["code"] in have:
                    it["note"] = "Môn này đã có trên phiếu đăng ký"
                    continue
                sent = False
                try:
                    now = next((g for g in self._groups(it["cid"], fresh=True) if g["name"] == it["group"]), None)
                    if not now or now["nlmh"] != it["nlmh"] or now["slots"] != it["slots"]:
                        it.update(state="failed", note="Lớp vừa đầy hoặc vừa đổi lịch, app chưa gửi môn này")
                        continue
                    sent = True
                    ok, msg = self._register(it["nlmh"])
                    it.update(state="sent" if ok else "failed", note=msg)
                except PortalError as e:             # never sent again by itself: mybk may have recorded it
                    it.update(state="sent" if sent else "failed", note=str(e))
                    stop = "Chưa gửi vì mybk bị lỗi ở môn trước"
                log.info("mybk register %s %s: %s %s", it["code"], it["group"], it["state"], it["note"])
            try:
                slip = {c["code"]: c["group"] for c in self._registered()}
            except PortalError as e:
                log.warning("mybk: could not read the slip after registering: %s", e)
                slip = None
        for it in items:
            if slip is not None and slip.get(it["code"]) == it["group"]:
                it["state"] = "ok"
            elif it["state"] == "sent":
                it.update(state="unknown", note=(it["note"] + ". " if it["note"] else "") + "Chưa thấy trên phiếu, hãy kiểm tra trên mybk")
        return [{k: i[k] for k in ("code", "name", "group", "state", "note")} for i in items]


PORTAL = Portal()


def review_draft(cfg: Config) -> dict:
    from . import timetable
    picks = timetable.picks()
    if not picks:
        raise PortalError("Chưa chọn lớp nào")
    return PORTAL.review(cfg, picks)


def lookup(cfg: Config, query: dict[str, str]) -> dict:
    """For the screen: ?q= searches, ?id= lists the groups and says what each would clash with in the draft."""
    from . import timetable
    if not query.get("id"):
        return PORTAL.search(cfg, query.get("q", ""))
    c = PORTAL.course(cfg, query["id"])
    for g in c["groups"]:
        g["clash"] = timetable.clashes_with(c["code"], g["slots"])
    return {"course": c}


def add_to_draft(cfg: Config, cid: str, group: str) -> str:
    from . import timetable
    c = PORTAL.course(cfg, cid)
    g = next((g for g in c["groups"] if g["name"] == group), None)
    if not g:
        raise PortalError(f"mybk không còn nhóm {group}")
    return timetable.put_group(c, g)
