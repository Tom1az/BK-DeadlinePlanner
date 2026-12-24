"""mybk: reading the registration page's HTML, signing in again, and registering only what was approved, once."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest

from bk_deadline_planner import mybk, timetable as tt

TZ = mybk._TZ


def mask(*periods):
    return "\n".join(str(i) if i in periods else "-" for i in range(1, 17))


def group(name, seats, *slots):
    rows = "".join(f"<tr class=''><td>{d} </td><td>\n{t}\n</td><td>{r} </td><td>{cs} </td><td>{x}</td><td>\n{w}\n</td></tr>"
                   for d, t, r, cs, x, w in slots)
    return (f"<tr><td>{name} </td><td>{seats} </td><td>V </td><td>{name}</td><td> </td><td></td><td></td><td>80</td>"
            f"<td><button onclick=\"dangKyNhomLopMonHoc(this, 1, 2);\"> Chọn </button></td></tr>"
            "<tr><td></td><td colspan='7'><!-- dungBuoi \"DB--\": x --><table class='table'><tr><th><em>Thứ</em></th><th>Tiết</th>"
            f"<th>Phòng</th><th>CS</th><th>BT/TN</th><th>Tuần học</th></tr>{rows}</table></td><td></td></tr>"
            "<tr><td colspan='9'><hr/></td></tr>")


GROUPS = ("<table id='tkbLT1'><thead><tr>" + "<th>x</th>" * 9 + "</tr></thead>"
          + group("L01_L02", "33/40", ("Thứ 5", mask(4, 5, 6), "C4-402", "1", "", "123--678---2-45678901---------"),
                  ("Thứ 4", mask(2, 3, 4, 5, 6), "BK.B1-103", "2", "x", "------7----2--5-7-9-1---------"))
          + group("A01", "80/80", ("Chưa biết", "--", "------", "1", "", "123---------------------------")) + "</table></table>")
COURSES = ("<table><tr class='active'><th>STT</th></tr><tr id='monHoc15557' onclick='x'><td>1</td><td></td><td>CO3017 </td>"
           "<td>Kiến trúc phần mềm</td><td>3.0</td><td></td><td></td></tr><tr class='detail'><td colspan='7'><div></div></td></tr></table>")


def period(pid, code, start, end):
    return (f"<tr onclick=\"ketQuaDangKyView({pid}, getDanhSachDotDK);\"><td>1</td><td>{code}</td><td>Đợt</td>"
            f"<td>{start}</td><td>{end}</td></tr>")


def slip(*rows):
    """The registration slip: (code, name, credits, group, day, periods)."""
    return "".join(f'<div class="panel panel-default"><div class="panel-heading"><h4 class="panel-title"><div>{i}</div><div><a> {c} - {n} </a></div>'
                   f"<div>{cr}.0</div></h4></div><table>{group(g, '80/80', (d, mask(*t), 'B1', '1', '', '123'))}</table></div>"
                   for i, (c, n, cr, g, d, t) in enumerate(rows, 1)) + (f"Tổng số môn đăng ký: {len(rows)}" if rows else "")


HOME = ("<table>" + period(713, "HK262_D3", "24/12/2026 10:00", "29/12/2026 15:00")
        + period(695, "HK261_AVNV5", "27/11/2026 10:00", "25/12/2027 08:00")
        + period(710, "HK262_D2", "08/12/2026 14:00", "16/12/2026 07:00") + "</table>")


def test_groups_slots_and_weeks():
    a, b = mybk.parse_groups(GROUPS)
    assert (a["name"], a["taken"], a["seats"], a["unscheduled"]) == ("L01_L02", 33, 40, False)
    assert a["slots"] == [
        {"day": 4, "start": 420, "end": 710, "room": "BK.B1-103 (CS2)", "weeks": [7, 12, 15, 17, 19, 21]},
        {"day": 5, "start": 540, "end": 710, "room": "C4-402 (CS1)", "weeks": [1, 2, 3, 6, 7, 8, 12, *range(14, 22)]}]
    assert b["slots"] == [] and b["unscheduled"]


def test_courses():
    assert mybk.parse_courses(COURSES) == [{"id": "15557", "code": "CO3017", "name": "Kiến trúc phần mềm", "credits": 3}]


@pytest.mark.parametrize("now,code,is_open", [((2026, 12, 25), "HK262_D3", True), ((2026, 12, 10), "HK262_D2", True),
                                              ((2027, 1, 5), "HK262_D3", False)])
def test_period(now, code, is_open):
    p = mybk.choose_period(mybk.parse_periods(HOME), dt.datetime(*now, tzinfo=TZ))
    assert (p["code"], p["open"]) == (code, is_open)


@pytest.fixture
def portal(monkeypatch, tmp_path):
    monkeypatch.setattr(tt, "PATH", tmp_path / "timetable.json")
    p = mybk.Portal()
    p.sent, p.logins, p.dead = [], 0, False
    answers = {"dangKyMonHocForm": HOME, "getDanhSachDotDK": "getLichDangKyByDotDKId(this, 11, 22, false, ' ');",
               "searchMonHocDangKy": COURSES, "getThongTinNhomLopMonHoc": GROUPS, "getKetQuaDangKy": slip()}
    p.answers = answers

    def send(action, data=None):
        p.sent.append((action, data))
        if p.dead:
            raise mybk._Stale("hết hạn")
        return answers.get(action, "")

    def login(cfg):
        p.logins, p.dead, p.cookie, p.period = p.logins + 1, False, "x=1", None
    monkeypatch.setattr(p, "_send", send)
    monkeypatch.setattr(p, "_login", login)
    monkeypatch.setattr(mybk, "PORTAL", p)
    return p


def test_search_then_groups_signs_in_once(portal):
    cfg = SimpleNamespace()
    r = mybk.lookup(cfg, {"q": " CO3017 "})
    assert r["courses"][0]["code"] == "CO3017"
    assert ("getLichDangKy", {"dotDKId": "22", "dotDKHocVienId": "11"}) in portal.sent
    assert [g["name"] for g in mybk.lookup(cfg, {"id": "15557"})["course"]["groups"]] == ["L01_L02", "A01"]
    n = len(portal.sent)
    mybk.lookup(cfg, {"id": "15557"})
    assert len(portal.sent) == n and portal.logins == 1       # groups are cached for a few minutes


def test_dead_session_signs_in_again(portal):
    mybk.lookup(None, {"q": "CO3017"})
    portal.dead = True
    assert mybk.lookup(None, {"q": "CO3017"})["courses"] and portal.logins == 2


def test_short_query_and_unknown_course_do_not_reach_mybk(portal):
    for q in ({"q": " "}, {"q": "CO"}, {"id": "999"}):
        with pytest.raises(mybk.PortalError):
            mybk.lookup(None, q)
    assert portal.sent == []


def test_add_to_draft_picks_and_reports_clash(portal):
    tt.put_group({"code": "SP1039", "name": "Lịch sử Đảng", "credits": 2},
                 {"name": "L01", "slots": [{"day": 5, "start": 600, "end": 770, "room": "", "weeks": []}], "unscheduled": False})
    mybk.lookup(None, {"q": "CO3017"})
    assert [g["clash"] for g in mybk.lookup(None, {"id": "15557"})["course"]["groups"]] == [["Lịch sử Đảng"], []]
    mybk.add_to_draft(None, "15557", "L01_L02")
    mybk.add_to_draft(None, "15557", "L01_L02")            # again: replaced, not doubled
    o = tt.overview()
    c = next(c for c in o["courses"] if c["code"] == "CO3017")
    assert c["pick"] == "L01_L02" and len(c["groups"][0]["slots"]) == 2 and len(o["clashes"]) == 1
    mybk.add_to_draft(None, "15557", "A01")
    o = tt.overview()
    assert o["clashes"] == [] and o["credits"] == 5


@pytest.mark.parametrize("action", ["dangKy", "xoaKetQuaDangKy", "hieuChinhKetQuaDangKy", "xacNhanKetQuaDangKy",
                                    "backKetQuaDangKy", "logout"])
def test_registration_requests_are_refused(action, monkeypatch):
    def no(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr(mybk.urllib.request, "urlopen", no)
    with pytest.raises(mybk.PortalError):
        mybk.Portal()._send(action, {})


# ------------------------------------------------------------------ registering
SP = ("SP1039", "Lịch sử Đảng &hệ", 2, "L09", "Thứ 2", (4, 5))
MINE = ("CO3017", "Kiến trúc phần mềm", 3, "L01_L02", "Thứ 5", (4, 5, 6))


@pytest.fixture
def ready(portal, monkeypatch):
    """CO3017 L01_L02 is picked, SP1039 is registered. `orders` records what would really be registered."""
    portal.orders = []
    monkeypatch.setattr(mybk.dt, "datetime", type("D", (dt.datetime,), {
        "now": classmethod(lambda cls, tz=None: dt.datetime(2026, 12, 25, tzinfo=tz))}))

    def register(nlmh):
        portal.orders.append(nlmh)
        portal.answers["getKetQuaDangKy"] = slip(SP, MINE)
        return True, "Đăng ký thành công"
    monkeypatch.setattr(portal, "_register", register)
    portal.answers["getKetQuaDangKy"] = slip(SP)
    mybk.lookup(None, {"q": "CO3017"})
    mybk.add_to_draft(None, "15557", "L01_L02")
    return portal


def test_slip_is_read_and_must_match_its_own_total():
    [c] = mybk.parse_registered(slip(SP))
    assert (c["code"], c["name"], c["credits"], c["group"]) == ("SP1039", "Lịch sử Đảng &hệ", 2, "L09")
    assert c["slots"][0]["start"] == 540
    assert mybk.parse_registered("<div>trống</div>") == []
    with pytest.raises(mybk.PortalError):
        mybk.parse_registered(slip(SP) + "Tổng số môn đăng ký: 3")


def test_slip_keeps_an_internship_with_a_negative_class_size():
    html = slip(SP, ("CO3335", "Thực tập", 2, "L01", "Chưa biết", (3, 4)))
    at = html.rindex("80/80")
    a, b = mybk.parse_registered(html[:at] + "56/-5" + html[at + 5:])
    assert (a["code"], b["code"], b["group"], b["slots"], b["unscheduled"]) == ("SP1039", "CO3335", "L01", [], True)


def test_review_sends_nothing_and_submit_sends_once(ready):
    r = mybk.review_draft(None)
    assert [(i["code"], i["ready"]) for i in r["items"]] == [("CO3017", True)] and ready.orders == []
    [it] = ready.submit(None, r["token"])
    assert it["state"] == "ok" and ready.orders == ["1"]
    with pytest.raises(mybk.PortalError):
        ready.submit(None, r["token"])
    assert ready.orders == ["1"]
    o = tt.overview()
    assert {c["code"] for c in o["registered"]} == {"SP1039", "CO3017"} and o["credits"] == 5
    again = mybk.review_draft(None)
    assert again["token"] == "" and again["items"][0]["note"] == "Đã đăng ký rồi"


def test_nothing_is_sent_without_a_valid_review(ready):
    for token in ("", "sai"):
        with pytest.raises(mybk.PortalError):
            ready.submit(None, token)
    r = mybk.review_draft(None)
    at, items = ready.reviews[r["token"]]
    ready.reviews[r["token"]] = (at - mybk.REVIEW_TTL - 1, items)
    with pytest.raises(mybk.PortalError):
        ready.submit(None, r["token"])
    assert ready.orders == []


def test_clash_with_a_registered_class_blocks_approval(ready):
    ready.answers["getKetQuaDangKy"] = slip(("SP1039", "Lịch sử Đảng", 2, "L09", "Thứ 4", (2, 3)))
    ready.answers["getKetQuaDangKy"] = ready.answers["getKetQuaDangKy"].replace(">\n123\n<", ">\n------7-----\n<")
    r = mybk.review_draft(None)
    assert r["clashes"] and r["token"] == ""


def test_other_group_already_registered_is_left_alone(ready):
    ready.answers["getKetQuaDangKy"] = slip((*MINE[:3], "L05", *MINE[4:]))
    r = mybk.review_draft(None)
    assert r["token"] == "" and "nhóm L05" in r["items"][0]["note"]


def test_full_class_and_closed_round(ready):
    ready.answers["getThongTinNhomLopMonHoc"] = GROUPS.replace("33/40", "40/40").replace("dangKyNhomLopMonHoc", "x")
    r = mybk.review_draft(None)
    assert r["token"] == "" and r["items"][0]["note"] == "Lớp đã đầy"
    ready.period = {**ready.period, "open": False}
    with pytest.raises(mybk.PortalError, match="đã đóng"):
        mybk.review_draft(None)


def test_schedule_changed_after_approval_is_not_sent(ready):
    r = mybk.review_draft(None)
    ready.answers["getThongTinNhomLopMonHoc"] = GROUPS.replace("Thứ 5", "Thứ 6")
    assert ready.submit(None, r["token"])[0]["state"] == "failed" and ready.orders == []


def test_refusal_and_lost_answer_are_never_repeated(ready, monkeypatch):
    r = mybk.review_draft(None)
    monkeypatch.setattr(ready, "_register", lambda n: (False, "Quá số tín chỉ"))
    assert ready.submit(None, r["token"])[0] == {"code": "CO3017", "name": "Kiến trúc phần mềm", "group": "L01_L02",
                                                 "state": "failed", "note": "Quá số tín chỉ"}

    def lost(n):
        ready.orders.append(n)
        raise mybk.PortalError("Không kết nối được mybk")
    monkeypatch.setattr(ready, "_register", lost)
    r = mybk.review_draft(None)
    assert ready.submit(None, r["token"])[0]["state"] == "unknown" and ready.orders == ["1"]


def test_register_reads_the_answer(monkeypatch):
    p = mybk.Portal()
    for text, want in [('{"code":"SUCCESS","msg":"<b>Xong</b>"}', (True, "Xong")), ('{"code":"ERROR","msg":"Quá sĩ số"}', (False, "Quá sĩ số"))]:
        monkeypatch.setattr(p, "_request", lambda a, d, text=text: text)
        assert p._register("1") == want
    monkeypatch.setattr(p, "_request", lambda a, d: "<html>")
    with pytest.raises(mybk.PortalError):
        p._register("1")
