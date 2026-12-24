"""BK-DeadlinePlanner command line.

  ./bk run            fetch LMS + mail, let the mail agent act on teacher mail, render dashboard, notify
  ./bk setup          classify current courses: tự nộp / nhóm (+ người nộp) / bỏ qua, per-assignment overrides
  ./bk courses        list current-semester courses and their open deadlines
  ./bk auth-gmail N   one-time Google authorization for mail account named N
  ./bk docs           refresh the document index (LMS, folders on this machine)
  ./bk folders        create the missing course folders in Documents/HK2xx
  ./bk login          open a visible browser to log in to LMS manually (if SSO adds captcha/OTP)
  ./bk demo           render a dashboard from fake data (no network)
  ./bk test-notify    show a test toast
  ./bk ui             open the local control panel (http://127.0.0.1:8765)
"""
from __future__ import annotations

import argparse
import logging
import sys
import time

from .config import PROJECT_DIR, Config, load_config
from .state import State

log = logging.getLogger("bk_deadline_planner")


def setup_logging(verbose: bool) -> None:
    (PROJECT_DIR / "logs").mkdir(exist_ok=True)
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    handlers = [logging.FileHandler(PROJECT_DIR / "logs" / "bk-deadline-planner.log", encoding="utf-8"),
                logging.StreamHandler(sys.stderr)]
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, format=fmt, handlers=handlers)
    for noisy in ("googleapiclient", "urllib3", "google_auth_oauthlib", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _client(cfg: Config, headless: bool | None = None):
    from .lms import LMSClient
    return LMSClient(cfg.lms["base_url"], cfg.username, cfg.password,
                     headless=cfg.lms["headless"] if headless is None else headless)


def _teacher_list(client, courses: list[dict], cfg: Config, state: State) -> list[dict]:
    """Teachers of tracked courses, cached for N days. Merged across courses by name."""
    ttl = cfg.lms["teacher_cache_days"] * 86400
    now = int(time.time())
    merged: dict[str, dict] = {}
    for c in courses:
        key = str(c["id"])
        cached = state.data["teachers"].get(key)
        if not cached or now - cached["fetched_at"] > ttl:
            try:
                ts = client.course_teachers(c["id"], cfg.lms["teacher_roles"])
                cached = {"fetched_at": now, "teachers": ts}
                state.data["teachers"][key] = cached
                log.info("teachers %s: %s", c["shortname"], [t["name"] for t in ts])
            except Exception:  # noqa: BLE001
                log.exception("could not read participants of %s", c["shortname"])
                if not cached:
                    continue
        for t in cached["teachers"]:
            m = merged.setdefault(t["name"], {"name": t["name"], "email": t.get("email", ""), "courses": []})
            m["email"] = m["email"] or t.get("email", "")
            if c["shortname"] not in m["courses"]:
                m["courses"].append(c["shortname"])
    return list(merged.values())


# ------------------------------------------------------------------ run
def _wait_for_network(base_url: str, timeout: int = 60) -> bool:
    """Block until the LMS host resolves and accepts TCP (or timeout). Returns whether it came up."""
    import socket
    from urllib.parse import urlparse
    u = urlparse(base_url)
    host, port = u.hostname or "lms.hcmut.edu.vn", u.port or (443 if u.scheme == "https" else 80)
    deadline = time.time() + timeout
    while True:
        try:
            socket.create_connection((host, port), timeout=5).close()
            return True
        except OSError:
            if time.time() >= deadline:
                log.warning("network still down after %ds (%s)", timeout, host)
                return False
            time.sleep(3)


def sync_calendar(cfg: Config, state: State, items) -> str | None:
    """Push open deadlines to Google Calendar. Returns an error message or None."""
    from . import gcal
    try:
        c = gcal.sync(items, cfg.gcal, state.data)
        state.data["gcal_last"] = {"ts": int(time.time()), "ok": True, **c}
        return None
    except Exception as e:  # noqa: BLE001 - calendar problems must never break the run
        log.warning("calendar sync failed: %s", e)
        state.data["gcal_last"] = {"ts": int(time.time()), "ok": False, "error": str(e)}
        return str(e)


def render_dashboard(cfg: Config, courses: list[dict], events: list[dict], *, now: int, errors: list[str],
                     stale: bool, lms_fetched: int | None, teacher_mails: list[dict], other_mails: list[dict],
                     agent_state: dict | None = None):
    from .mail_agent import annotate, apply_actions
    from .priority import build_items, done_items
    from .render import render

    # Changes the mail agent made (applied, not pending/rejected/reverted) on top of the LMS data.
    events = apply_actions(events, agent_state)
    teacher_mails = annotate(teacher_mails, agent_state)
    # Only current-semester courses; personal/site events (no course) are kept.
    current_ids = {c["id"] for c in courses}
    events = [e for e in events if e["course_id"] in current_ids
              or (not e["course_id"] or e.get("scope") in ("user", "site"))]
    done = done_items(events, cfg.courses, now)
    items = build_items(events, cfg.courses, cfg.priority["remind_group_hours"], now)
    unclassified = [c["shortname"] for c in courses if c["shortname"] not in cfg.courses]
    out = cfg.output_dir / "dashboard.html"
    stats = render(out, items=items, done=done, teacher_mails=teacher_mails, other_mails=other_mails,
                   errors=errors, stale=stale, lms_fetched=lms_fetched,
                   unclassified_courses=unclassified, mail_cfg=cfg.mail)
    return out, stats, items


def rerender_cached() -> None:
    """Re-render dashboard.html from the last LMS snapshot + last mail results (no network)."""
    cfg, state = load_config(), State()
    snap = state.data.get("lms_snapshot")
    if not snap:
        raise RuntimeError("Chưa có dữ liệu LMS, hãy bấm Cập nhật ngay trước")
    last = state.data.get("last_render") or {}
    render_dashboard(cfg, snap["courses"], snap["events"], now=int(time.time()),
                     errors=last.get("errors", []), stale=last.get("stale", False),
                     lms_fetched=last.get("lms_fetched", snap["fetched_at"]),
                     teacher_mails=last.get("teacher_mails", []), other_mails=last.get("other_mails", []),
                     agent_state=state.data.get("mail_agent"))


def cmd_run(args) -> int:
    from .mail import collect_mail
    from .notify import file_url, open_target, toast

    cfg, state = load_config(), State()
    now = int(time.time())
    first_today = not state.ran_today_before()
    errors: list[str] = []
    courses, events, teachers = [], [], []
    stale, lms_ok, lms_fetched = False, False, None
    want_teachers = bool(cfg.mail.get("accounts"))

    # Right after sleep/boot the network (DNS) often isn't up yet and the first attempt dies with
    # chrome-error://chromewebdata. Wait for it, then retry a couple of times before giving up.
    last_err: Exception | None = None
    for attempt in range(1, 4):
        _wait_for_network(cfg.lms["base_url"], timeout=60 if attempt == 1 else 20)
        try:
            with _client(cfg) as client:
                client.ensure_login()
                courses = client.current_courses()
                events, used_cal = client.deadlines(now - cfg.lms["lookback_days"] * 86400,
                                                    now + cfg.lms["lookahead_days"] * 86400)
                if not used_cal:
                    errors.append("Không đọc được Lịch (Calendar) của LMS, chỉ hiện deadline từ Timeline.")
                tracked = [c for c in courses if (cfg.courses.get(c["shortname"]) or {}).get("mode") != "ignore"]
                if want_teachers:
                    teachers = _teacher_list(client, tracked, cfg, state)
                from . import docs
                if docs.is_stale("lms"):    # never raises: a failure is kept in the index
                    docs.refresh(cfg, state, "lms", client)
            lms_ok, lms_fetched, last_err = True, now, None
            state.data["lms_snapshot"] = {"fetched_at": now, "courses": courses, "events": events, "teachers": teachers}
            log.info("LMS: %d current courses, %d open events", len(courses), len(events))
            break
        except Exception as e:  # noqa: BLE001
            last_err = e
            if "HCMUT_USERNAME" in str(e):      # missing credentials: retrying can't help
                break
            log.warning("LMS attempt %d/3 failed: %s", attempt, str(e).splitlines()[0][:200])
            errors.clear()
            if attempt < 3:
                time.sleep(5 * attempt)
    if last_err is not None:
        log.error("LMS failed", exc_info=last_err)
        errors.append(f"LMS: {last_err}")
        snap = state.data.get("lms_snapshot")
        if snap:
            courses, events, teachers = snap["courses"], snap["events"], snap.get("teachers", [])
            stale, lms_fetched = True, snap["fetched_at"]

    if lms_ok:
        from . import docs, semesters
        try:
            created = semesters.ensure(cfg, courses)
            if created or docs.is_stale("local"):
                docs.refresh(cfg, state, "local")
        except Exception:  # noqa: BLE001 - folders must never break the run
            log.exception("semester folders failed")

    teacher_mails, other_mails = [], []
    if cfg.mail.get("accounts"):
        own = {f"{cfg.username}@{cfg.mail['domain']}".lower()} if cfg.username else set()
        teacher_mails, other_mails, mail_errs = collect_mail(cfg.mail, teachers, own)
        errors += [f"Mail: {e}" for e in mail_errs]
        if not cfg.mail.get("show_other_domain_mail", True):
            other_mails = []

    # The mail agent needs the LMS deadlines to match mail to (a stale snapshot is fine: overrides check
    # that the LMS due time is still the one the agent saw).
    if cfg.agent.get("enabled") and teacher_mails and (courses or events):
        from .mail_agent import process_mails
        try:
            agent_errs = process_mails(teacher_mails, events, courses, state.data.setdefault("mail_agent", {}),
                                       cfg.agent, now=now)
        except Exception as e:  # noqa: BLE001 - the agent must never break the run
            log.exception("mail agent failed")
            agent_errs = [str(e)]
        errors += [f"Trợ lý mail: {e}" for e in agent_errs]

    # Kept so the dashboard can be re-rendered (e.g. after changing a submitter) without refetching.
    # Mail bodies are only needed by the agent: don't keep them in state.json.
    slim = [{k: v for k, v in m.items() if k != "body"} for m in teacher_mails]
    state.data["last_render"] = {"errors": errors, "stale": stale, "lms_fetched": lms_fetched,
                                 "teacher_mails": slim, "other_mails": [{k: v for k, v in m.items() if k != "body"}
                                                                        for m in other_mails]}
    out, stats, items = render_dashboard(cfg, courses, events, now=now, errors=errors, stale=stale,
                                         lms_fetched=lms_fetched, teacher_mails=teacher_mails,
                                         other_mails=other_mails, agent_state=state.data.get("mail_agent"))
    if cfg.gcal.get("enabled") and lms_ok:     # never mirror a stale snapshot: it could delete live events
        cal_err = sync_calendar(cfg, state, items)
        if cal_err:
            errors.append(f"Google Calendar: {cal_err}")
    state.record_run(lms_ok, not any(e.startswith("Mail") for e in errors))
    state.save()
    log.info("dashboard written: %s %s", out, stats)

    if cfg.output.get("toast", True) and not args.no_notify:
        title = (f"🔴 {stats['urgent']} deadline trong 24h" if stats["urgent"]
                 else f"🟠 {stats['soon']} deadline trong 3 ngày" if stats["soon"] else "✅ Không có deadline gấp")
        mine = [i for i in items if i.mode not in ("group", "event")][:2]
        lines = [f"{i.course_short} · {i.title}" for i in mine]
        extras = []
        if stats["teacher_mail"]:
            extras.append(f"✉️ {stats['teacher_mail']} mail giảng viên")
        if stats["remind"]:
            extras.append(f"🔔 {stats['remind']} bài cần nhắc nhóm")
        if errors:
            extras.append("⚠️ Có lỗi, xem dashboard")
        if extras:
            lines = lines[:1] + [" · ".join(extras)]
        toast(title, lines, launch=file_url(out))

    policy = "always" if args.open else "never" if args.no_open else cfg.output.get("open_browser", "first_of_day")
    if policy == "always" or (policy == "first_of_day" and first_today):
        open_target(out)
    return 0 if lms_ok else 2


# ------------------------------------------------------------------ setup
def _ask(prompt: str, default: str = "") -> str:
    ans = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    return ans or default


def cmd_setup(args) -> int:
    cfg = load_config()
    now = int(time.time())
    with _client(cfg) as client:
        client.ensure_login()
        courses = client.current_courses()
        events, _ = client.deadlines(now - 30 * 86400, now + 120 * 86400)
        events = [e for e in events if e["kind"] == "deadline"]
    print(f"\nTìm thấy {len(courses)} môn đang học (inprogress trên LMS).\n")
    for c in courses:
        short = c["shortname"]
        cur = cfg.courses.get(short) or {}
        evs = [e for e in events if e["course_id"] == c["id"]]
        print("─" * 70)
        print(f"{short} · {c['fullname']}")
        if cur:
            print(f"  Hiện tại: {cur.get('mode')}" + (f", {cur.get('submitter')} nộp" if cur.get("submitter") else ""))
        for i, e in enumerate(evs, 1):
            print(f"   {i}. {e['title']}  (hạn {time.strftime('%d/%m %H:%M', time.localtime(e['due']))})")
        default = {"self": "1", "group": "2", "ignore": "3"}.get(cur.get("mode", ""), "")
        choice = _ask("  Chế độ: 1 = tôi tự nộp, 2 = nhóm (người khác nộp), 3 = bỏ qua môn này", default)
        mode = {"1": "self", "2": "group", "3": "ignore"}.get(choice)
        if not mode:
            print("  → giữ nguyên"); continue
        entry: dict = {"name": c["fullname"], "mode": mode}
        if mode == "group":
            entry["submitter"] = _ask("  Tên thành viên nộp bài", cur.get("submitter", ""))
        overrides = dict(cur.get("overrides") or {})
        if mode != "ignore" and evs:
            picks = _ask("  Bài nào KHÁC chế độ trên? Nhập số, cách nhau dấu phẩy (Enter = không có)")
            for p in [x.strip() for x in picks.split(",") if x.strip().isdigit()]:
                idx = int(p) - 1
                if 0 <= idx < len(evs):
                    t = evs[idx]["title"]
                    if mode == "self":
                        who = _ask(f"    '{t}' là bài nhóm, ai nộp?")
                        overrides[t] = {"mode": "group", "submitter": who}
                    else:
                        overrides[t] = {"mode": "self"}
        if overrides:
            entry["overrides"] = overrides
        cfg.courses[short] = entry
    cfg.save()
    print(f"\nĐã lưu vào {cfg.path}. Bạn có thể sửa tay file này bất cứ lúc nào.")
    return 0


def cmd_courses(args) -> int:
    cfg = load_config()
    now = int(time.time())
    with _client(cfg) as client:
        client.ensure_login()
        courses = client.current_courses()
        events, used_cal = client.deadlines(now - 7 * 86400, now + 60 * 86400)
    if not used_cal:
        print("(!) Không đọc được Calendar, chỉ có dữ liệu Timeline")
    for c in courses:
        mode = (cfg.courses.get(c["shortname"]) or {}).get("mode", "chưa phân loại")
        print(f"\n{c['shortname']} · {c['fullname']}  [{mode}]")
        for e in [e for e in events if e["course_id"] == c["id"]]:
            st = {"pending": "chưa nộp", "done": "ĐÃ NỘP", "": "sự kiện"}[e["status"]]
            print(f"   - [{st}] {e['title']} ({e['module'] or e['scope']}) {time.strftime('%d/%m %H:%M', time.localtime(e['due']))}")
    other = {e["course_short"] for e in events} - {c["shortname"] for c in courses}
    if other:
        print(f"\n(Bỏ qua deadline của môn không thuộc học kỳ hiện tại: {', '.join(sorted(other))})")
    return 0


def cmd_auth_gmail(args) -> int:
    from .mail import authorize_gmail
    from .notify import open_target
    cfg = load_config()
    accs = {a["name"]: a for a in cfg.mail.get("accounts") or []}
    if args.name not in accs:
        print(f"Không có tài khoản '{args.name}' trong config.yaml. Có: {list(accs)}")
        return 1
    addr = authorize_gmail(accs[args.name], open_url=open_target)
    print(f"✅ Đã cấp quyền đọc mail cho {addr}")
    return 0


def cmd_auth_calendar(args) -> int:
    from . import gcal
    from .notify import open_target
    cfg = load_config()
    name = gcal.authorize(cfg.gcal.get("email", ""), open_url=open_target)
    cfg.gcal["enabled"] = True
    cfg.save(gcal=True)
    print(f"✅ Đã cấp quyền Google Calendar ({name}). Từ giờ mỗi lần cập nhật sẽ tự đồng bộ deadline.")
    return 0


def cmd_sync_calendar(args) -> int:
    """Sync from the last LMS snapshot (no LMS login)."""
    from .priority import build_items
    cfg, state = load_config(), State()
    snap = state.data.get("lms_snapshot")
    if not snap:
        print("Chưa có dữ liệu LMS, hãy chạy ./bk run trước.")
        return 1
    current_ids = {c["id"] for c in snap["courses"]}
    events = [e for e in snap["events"] if e["course_id"] in current_ids
              or (not e["course_id"] or e.get("scope") in ("user", "site"))]
    from .mail_agent import apply_actions
    events = apply_actions(events, state.data.get("mail_agent"))
    items = build_items(events, cfg.courses, cfg.priority["remind_group_hours"], int(time.time()))
    err = sync_calendar(cfg, state, items)
    state.save()
    if err:
        print(f"❌ {err}")
        return 1
    print("✅ Đã đồng bộ:", {k: v for k, v in state.data["gcal_last"].items() if k not in ("ts", "ok")})
    return 0


def cmd_docs(args) -> int:
    from . import docs
    cfg, state = load_config(), State()
    names = {"lms": "LMS", "local": "Thư mục trên máy"}
    failed = False
    for source in [args.source] if args.source else docs.SOURCES:
        r = docs.refresh(cfg, state, source)
        err = r.get("error")
        failed |= bool(err)
        print(f"{'⚠️' if err else '✅'} {names[source]}: {len(r.get('items', []))} tài liệu" + (f". {err['msg']}" if err else ""))
    return 1 if failed else 0


def cmd_folders(args) -> int:
    from . import docs, semesters
    cfg, state = load_config(), State()
    raw = (state.data.get("lms_snapshot") or {}).get("courses", [])
    found = semesters.semester_courses(raw)
    if not found:
        print("Chưa có môn nào có mã học kỳ. Chạy ./bk run trước.")
        return 1
    for hk in found:
        made = semesters.create(cfg, raw, hk)
        print(f"{hk}: " + (f"đã tạo {', '.join(made)}" if made else "mọi môn đã có thư mục"))
    docs.refresh(cfg, state, "local")
    return 0


def cmd_login(args) -> int:
    from .lms import SESSION_PATH
    cfg = load_config()
    with _client(cfg, headless=False) as client:
        client.page.goto(f"{client.base}/login/index.php?authCAS=CAS")
        print("Đăng nhập trong cửa sổ trình duyệt vừa mở (tối đa 5 phút)...")
        for _ in range(300):
            if client.base in client.page.url and client._logged_in():
                client._save_session()
                print(f"✅ Đã lưu phiên đăng nhập vào {SESSION_PATH}")
                return 0
            time.sleep(1)
    print("Hết thời gian chờ.")
    return 1


def cmd_demo(args) -> int:
    from .notify import open_target
    from .priority import build_items, done_items
    from .render import render
    cfg = load_config()
    now = int(time.time())
    H = 3600
    ev = lambda i, t, cs, cn, m, h, kind="deadline", status="pending": {
        "id": i, "title": t, "course_id": 1, "course_short": cs, "course_name": cn, "module": m,
        "due": now + int(h * H), "url": "#", "action": "", "kind": kind, "status": status}
    events = [
        ev(1, "Lab 4 - Socket programming", "CO3093", "Mạng máy tính", "assign", 5),
        ev(2, "Quiz chương 5", "CO2013", "Hệ cơ sở dữ liệu", "quiz", 20),
        ev(3, "BTL1 - Thiết kế giao thức", "CO3093", "Mạng máy tính", "assign", 50),
        ev(4, "Báo cáo tiến độ đồ án", "CO3101", "Đồ án tổng hợp", "assign", 30),
        ev(5, "Homework 3", "MT2013", "Xác suất thống kê", "assign", -6),
        ev(6, "Assignment 2", "CO2013", "Hệ cơ sở dữ liệu", "assign", 110),
        ev(7, "Quiz 6", "MT2013", "Xác suất thống kê", "quiz", 160),
        ev(8, "Final report", "CO3101", "Đồ án tổng hợp", "assign", 300),
        ev(9, "Bài tập lớn 2", "SP1007", "Pháp luật VN", "assign", 70),
        ev(10, "Thông báo cập nhật đề cương", "CO2013", "Hệ cơ sở dữ liệu", "", 330, kind="event", status=""),
        ev(11, "Lab 3", "CO3093", "Mạng máy tính", "assign", 26, status="done"),
        ev(12, "Báo cáo giữa kỳ", "CO3101", "Đồ án tổng hợp", "assign", 40, status="done"),
    ]
    courses_cfg = {
        "CO3093": {"mode": "self", "overrides": {"BTL1": {"mode": "group", "submitter": "Minh"}}},
        "CO2013": {"mode": "self"},
        "CO3101": {"mode": "group", "submitter": "Lan"},
        "MT2013": {"mode": "self"},
    }
    items = build_items(events, courses_cfg, 48, now)
    tm = [{"teacher": "Nguyễn Văn An", "teacher_courses": ["CO3093"], "account": "Mail trường",
           "subject": "Thông báo đổi phòng thi giữa kỳ", "snippet": "Các em lưu ý phòng thi đổi sang H6-304...",
           "ts": now - 2 * H, "unread": True, "url": "#"},
          {"teacher": "Trần Thị Bình", "teacher_courses": ["CO2013"], "account": "Gmail cá nhân",
           "subject": "Re: Hỏi về Assignment 2", "snippet": "Em có thể nộp thêm file README...",
           "ts": now - 26 * H, "unread": False, "url": "#"}]
    om = [{"from_name": "Phòng Đào tạo", "from_email": "pdt@hcmut.edu.vn", "account": "Mail trường",
           "subject": "Lịch đăng ký môn học HK2", "ts": now - 30 * H, "unread": True, "url": "#"}]
    done = done_items(events, courses_cfg, now)
    out = cfg.output_dir / "demo.html"
    render(out, items=items, done=done, teacher_mails=tm, other_mails=om, errors=[], stale=False,
           lms_fetched=now, unclassified_courses=["SP1007"], mail_cfg=cfg.mail)
    print(out)
    if not args.no_open:
        open_target(out)
    return 0


def cmd_test_notify(args) -> int:
    from .notify import toast
    toast("BK-DeadlinePlanner", ["Thông báo thử nghiệm ✅", "Nếu bạn thấy cái này là toast hoạt động."])
    return 0


def cmd_ui(args) -> int:
    from .ui import serve
    serve(args.port, open_browser=not args.no_open, background=args.background)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="bk", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--open", action="store_true", help="luôn mở dashboard")
    g.add_argument("--no-open", action="store_true", help="không mở dashboard")
    r.add_argument("--no-notify", action="store_true")
    sub.add_parser("setup")
    sub.add_parser("courses")
    a = sub.add_parser("auth-gmail"); a.add_argument("name")
    sub.add_parser("auth-calendar")
    sub.add_parser("sync-calendar")
    sub.add_parser("login")
    sub.add_parser("folders")
    dc = sub.add_parser("docs"); dc.add_argument("--source", choices=["lms", "local"])
    d = sub.add_parser("demo"); d.add_argument("--no-open", action="store_true")
    sub.add_parser("test-notify")
    u = sub.add_parser("ui"); u.add_argument("--port", type=int, default=8765); u.add_argument("--no-open", action="store_true")
    u.add_argument("--background", action="store_true",
                   help="chạy ẩn (dùng cho shortcut Desktop): tự tắt khi không còn tab nào mở 10 phút")
    args = p.parse_args(argv)
    setup_logging(args.verbose)
    handler = {"run": cmd_run, "setup": cmd_setup, "courses": cmd_courses, "auth-gmail": cmd_auth_gmail,
               "auth-calendar": cmd_auth_calendar, "sync-calendar": cmd_sync_calendar,
               "docs": cmd_docs, "folders": cmd_folders,
               "login": cmd_login, "demo": cmd_demo, "test-notify": cmd_test_notify, "ui": cmd_ui}[args.cmd]
    try:
        return handler(args)
    except KeyboardInterrupt:
        return 130
