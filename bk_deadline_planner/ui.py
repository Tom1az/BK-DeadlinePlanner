"""Local control panel: ./bk ui  ->  http://127.0.0.1:8765

Stdlib-only HTTP server bound to 127.0.0.1. Long actions (run, LMS check, Gmail auth,
task install) are spawned as `bk` subprocesses so the UI never blocks and every action
behaves exactly like the CLI.
"""
from __future__ import annotations

import datetime as dt
import errno
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .config import PROJECT_DIR, load_config
from .lms import SESSION_PATH
from .mail import CLIENT_SECRET, _token_path
from .state import State

UI_HTML = Path(__file__).parent / "templates" / "ui.html"
DASH_TEMPLATE = UI_HTML.with_name("dashboard.html.j2")
FAVICON = PROJECT_DIR / "assets" / "favicon.png"
ENV_PATH = PROJECT_DIR / ".env"
LOG_PATH = PROJECT_DIR / "logs" / "bk-deadline-planner.log"


# ------------------------------------------------------------------ background jobs
class Job:
    def __init__(self, label: str, argv: list[str]):
        self.label, self.argv = label, argv
        self.lines: list[str] = []
        self.started = time.time()
        self.returncode: int | None = None
        env = {k: v for k, v in os.environ.items() if not k.startswith("HCMUT_")}  # re-read fresh .env
        env["PYTHONUNBUFFERED"] = "1"
        self.proc = subprocess.Popen(argv, cwd=PROJECT_DIR, env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, bufsize=1)
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        for line in self.proc.stdout:
            self.lines.append(line.rstrip())
            del self.lines[:-300]
        self.returncode = self.proc.wait()

    def to_dict(self) -> dict:
        return {"label": self.label, "running": self.returncode is None, "returncode": self.returncode,
                "started": int(self.started), "output": "\n".join(self.lines[-120:])}


JOB: Job | None = None
JOB_LOCK = threading.Lock()

# Background mode (Desktop shortcut, no console window): the server stops by itself once no
# browser tab has talked to it for IDLE_EXIT seconds. Open tabs ping /api/ping every minute.
IDLE_EXIT = 10 * 60
LAST_SEEN = time.time()


def start_job(label: str, *args: str) -> tuple[bool, str]:
    global JOB
    with JOB_LOCK:
        if JOB and JOB.returncode is None:
            return False, f"Đang chạy: {JOB.label}"
        JOB = Job(label, [sys.executable, "-m", "bk_deadline_planner", *args])
        return True, label


def start_shell_job(label: str, argv: list[str]) -> tuple[bool, str]:
    global JOB
    with JOB_LOCK:
        if JOB and JOB.returncode is None:
            return False, f"Đang chạy: {JOB.label}"
        JOB = Job(label, argv)
        return True, label


# ------------------------------------------------------------------ helpers
def read_env() -> dict:
    out = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return out


def write_env(updates: dict) -> None:
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    done = set()
    for i, line in enumerate(lines):
        k = line.split("=", 1)[0].strip()
        if k in updates and not line.lstrip().startswith("#"):
            lines[i] = f"{k}={updates[k]}"
            done.add(k)
    lines += [f"{k}={v}" for k, v in updates.items() if k not in done]
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(ENV_PATH, 0o600)


def task_status() -> dict:
    script = ("$t = Get-ScheduledTask -TaskName 'BK Study Hub' -ErrorAction SilentlyContinue; "
              "if ($t) { $i = $t | Get-ScheduledTaskInfo; "
              "@{installed=$true; state=\"$($t.State)\"; next=$i.NextRunTime.ToString('HH:mm dd/MM/yyyy'); "
              "command=\"$($t.Actions.Arguments)\"; last=$i.LastRunTime.ToString('HH:mm dd/MM/yyyy'); result=$i.LastTaskResult; "
              "times=@($t.Triggers | ForEach-Object { ([datetime]$_.StartBoundary).ToString('HH:mm') })} "
              "| ConvertTo-Json -Compress } else { '{\"installed\":false}' }")
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                           cwd="/mnt/c", capture_output=True, text=True, timeout=20)
        t = json.loads(r.stdout.strip() or '{"installed":false}')
        # Registered from a folder that has since been moved or renamed: every run fails without a word.
        t["moved"] = bool(t.get("installed")) and f"{PROJECT_DIR / 'run.sh'}'" not in t.pop("command", "")
        return t
    except Exception as e:  # noqa: BLE001
        return {"installed": False, "error": str(e)}


def _gcal_authorized() -> bool:
    from .gcal import authorized
    return authorized()


def _gcal_last(last: dict | None) -> dict | None:
    if not last or last.get("ok"):
        return last
    from . import gcal
    text = str(last.get("error", ""))
    return {**last, "error": gcal.explain(RuntimeError(text))["msg"] if "HttpError" in text else text.split("\n")[0][:300]}


def status() -> dict:
    cfg, st = load_config(), State()
    env = read_env()
    snap = st.data.get("lms_snapshot") or {}
    last = st.data["runs"][-1] if st.data["runs"] else None
    accounts = []
    for a in cfg.mail.get("accounts") or []:
        accounts.append({"name": a["name"], "email": a.get("email", ""), "type": a.get("type", "gmail_api"),
                         "authorized": a.get("type") == "imap" or _token_path(a).exists()})
    courses = []
    events = snap.get("events", [])
    for c in snap.get("courses", []):
        ccfg = cfg.courses.get(c["shortname"]) or {}
        titles = list(dict.fromkeys(e["title"] for e in events
                                    if e["course_id"] == c["id"] and e.get("kind", "deadline") == "deadline"))
        titles += [t for t in (ccfg.get("overrides") or {}) if t not in titles]
        courses.append({**c, "mode": ccfg.get("mode", ""), "submitter": ccfg.get("submitter", ""),
                        "overrides": ccfg.get("overrides") or {}, "assignments": titles})
    dash = cfg.output_dir / "dashboard.html"
    return {
        "hcmut": {"username": env.get("HCMUT_USERNAME", ""), "has_password": bool(env.get("HCMUT_PASSWORD")),
                  "session": SESSION_PATH.exists()},
        "last_run": last,
        "lms_fetched": snap.get("fetched_at"),
        "courses": courses,
        "mail": {"client_secret": CLIENT_SECRET.exists(), "client_secret_path": str(CLIENT_SECRET),
                 "accounts": accounts},
        "gcal": {"enabled": bool(cfg.gcal.get("enabled")), "authorized": _gcal_authorized(),
                 "last": _gcal_last(st.data.get("gcal_last"))},
        "dashboard": dash.exists(),
        "dashboard_mtime": int(dash.stat().st_mtime) if dash.exists() else None,
        "output": cfg.output,
    }


def save_courses(payload: list[dict]) -> None:
    cfg = load_config()
    for c in payload:
        short, mode = c["shortname"], c.get("mode", "")
        if not mode:
            cfg.courses.pop(short, None)
            continue
        entry = {"name": c.get("fullname", ""), "mode": mode}
        if mode == "group":
            entry["submitter"] = (c.get("submitter") or "").strip()
        ov = {t: v for t, v in (c.get("overrides") or {}).items() if v.get("mode") in ("self", "group", "ignore")}
        for v in ov.values():
            if v["mode"] != "group":
                v.pop("submitter", None)
        if ov:
            entry["overrides"] = ov
        cfg.courses[short] = entry
    cfg.save()


def save_assignment(body: dict) -> str:
    """Per-deadline submitter, set from a dashboard card. Stored as an override keyed by the exact title."""
    cfg = load_config()
    short, title, mode = body["course"], body["title"], body.get("mode")
    course = cfg.courses.get(short)
    if not course or course.get("mode") not in ("self", "group"):
        raise ValueError(f"Môn {short} chưa được phân loại, hãy chọn Tự nộp / Nhóm trong tab Môn học trước")
    overrides = course.get("overrides") or {}
    if mode == "default":
        overrides.pop(title, None)
        msg = "Đã trả bài về theo cài đặt của môn"
    elif mode == "self":
        overrides[title] = {"mode": "self"}
        msg = "Đã đổi: tự nộp"
    elif mode == "ignore":
        overrides[title] = {"mode": "ignore"}
        msg = "Đã bỏ qua bài này (bật lại trong tab Môn học)"
    elif mode == "group":
        who = (body.get("submitter") or "").strip()
        if not who:
            raise ValueError("Hãy nhập tên người nộp")
        overrides[title] = {"mode": "group", "submitter": who}
        msg = f"Đã đổi: {who} nộp"
    else:
        raise ValueError(f"mode không hợp lệ: {mode}")
    if overrides:
        course["overrides"] = overrides
    else:
        course.pop("overrides", None)
    cfg.save()
    from .cli import rerender_cached
    rerender_cached()
    return msg


def save_mail_action(body: dict) -> str:
    """Approve / reject / revert an action the mail agent proposed, then re-render the dashboard."""
    from .mail_agent import decide
    st = State()
    msg = decide(st.data.setdefault("mail_agent", {}), str(body.get("id", "")), str(body.get("decision", "")))
    st.save()
    from . import cli
    cli.rerender_cached()
    return msg


def get_agenda(query: str) -> dict:
    from .agenda import TZ, agenda
    q = {k: v[0] for k, v in parse_qs(query).items()}
    start = dt.date.fromisoformat(q["start"]) if q.get("start") else dt.datetime.now(TZ).date()
    return {"ok": True, **agenda(load_config(), State(), start, int(q.get("days", 1)))}


def save_hold(body: dict) -> str:
    """Block study time on Google Calendar, or remove a block made here."""
    from . import agenda, gcal
    try:
        if body.get("delete"):
            gcal.delete_hold(str(body["delete"]))
            return "Đã bỏ giữ giờ"
        return agenda.hold(str(body.get("title", "")), int(body["start"]), int(body["end"]))
    except (ValueError, gcal.CalendarError):
        raise
    except Exception as e:  # noqa: BLE001 - Google API errors are unreadable as they are
        raise RuntimeError(gcal.explain(e)["msg"]) from e


def semester_action(body: dict) -> str:
    """Create course folders, open one, or switch automatic creation on/off."""
    from . import docs, semesters
    cfg, st = load_config(), State()
    raw = (st.data.get("lms_snapshot") or {}).get("courses", [])
    action, hk = body.get("action"), str(body.get("hk", ""))
    if action == "auto":
        cfg.docs["auto_folders"] = bool(body.get("enabled"))
        cfg.save(docs=True)
        return "Đã bật tự tạo thư mục" if cfg.docs["auto_folders"] else "Đã tắt tự tạo thư mục"
    if action == "open":
        return semesters.open_folder(cfg, raw, hk, str(body.get("code", "")))
    if action == "create":
        made = semesters.create(cfg, raw, hk, [str(body["code"])] if body.get("code") else None)
        docs.refresh(cfg, st, "local")
        return f"Đã tạo {len(made)} thư mục trong {hk}" if made else "Môn đã có thư mục"
    raise ValueError("Thao tác không hợp lệ")


def save_accounts(payload: list[dict]) -> None:
    cfg = load_config()
    old = {a["name"]: a for a in cfg.mail.get("accounts") or []}
    accs = []
    for a in payload:
        name = (a.get("name") or "").strip()
        if not name:
            continue
        base = old.get(name, {"type": "gmail_api"})
        accs.append({**base, "name": name, "email": (a.get("email") or "").strip()})
    cfg.mail["accounts"] = accs
    cfg.save(mail_accounts=True)


# ------------------------------------------------------------------ http
class Handler(BaseHTTPRequestHandler):
    server_version = "BKStudyHub"

    def log_message(self, *a):  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _host_ok(self) -> bool:  # blocks DNS-rebinding
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def do_GET(self) -> None:
        global LAST_SEEN
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        LAST_SEEN = time.time()
        path = self.path.split("?")[0]
        if path == "/api/ping":
            return self._json({"ok": True, "version": VERSION})
        if path == "/":
            return self._send(200, UI_HTML.read_bytes(), "text/html; charset=utf-8")
        if path in ("/favicon.png", "/favicon.ico") and FAVICON.exists():
            return self._send(200, FAVICON.read_bytes(), "image/png")
        if path == "/dashboard":
            f = load_config().output_dir / "dashboard.html"
            if f.exists():
                if f.stat().st_mtime < DASH_TEMPLATE.stat().st_mtime:  # drawn by an older app version
                    try:
                        from .cli import rerender_cached
                        rerender_cached()
                    except Exception as e:  # noqa: BLE001 - the old page is still readable
                        print(f"Không vẽ lại được màn Deadline: {e}")
                return self._send(200, f.read_bytes(), "text/html; charset=utf-8")
            return self._send(200, "<p style='font-family:sans-serif;color:#777;padding:24px'>"
                                   "Chưa có dữ liệu. Vào <b>Hôm nay</b>, bấm <b>Cập nhật ngay</b>.</p>".encode(), "text/html; charset=utf-8")
        if path == "/api/status":
            return self._json(status())
        if path == "/api/agenda":
            try:
                return self._json(get_agenda(urlparse(self.path).query))
            except ValueError:
                return self._json({"ok": False, "msg": "Ngày không hợp lệ"}, 400)
        if path == "/api/docs":
            from .docs import overview
            return self._json({"ok": True, **overview(load_config(), State())})
        if path == "/api/registered":
            from . import mybk
            try:
                return self._json({"ok": True, "count": len(mybk.PORTAL.registered(load_config()))})
            except Exception as e:  # noqa: BLE001
                return self._json({"ok": False, "msg": str(e).splitlines()[0][:300]}, 500)
        if path == "/api/classes":
            from . import mybk
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                return self._json({"ok": True, **mybk.lookup(load_config(), q)})
            except Exception as e:  # noqa: BLE001 - sign-in, network or page changes: say it on the screen
                return self._json({"ok": False, "msg": str(e).splitlines()[0][:300]}, 500)
        if path == "/api/timetable":
            from . import timetable
            try:
                return self._json({"ok": True, **timetable.overview()})
            except ValueError as e:
                return self._json({"ok": False, "msg": f"Lỗi: {e}"}, 500)
        if path == "/api/job":
            return self._json(JOB.to_dict() if JOB else None)
        if path == "/api/task":
            return self._json(task_status())
        if path == "/api/log":
            lines = LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()[-80:] if LOG_PATH.exists() else []
            return self._json({"log": "\n".join(lines)})
        self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        # Custom header + JSON body => browsers must preflight cross-site requests, which we never approve.
        if not self._host_ok() or self.headers.get("X-BK") != "1":
            return self._send(403, b"forbidden", "text/plain")
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        path = self.path
        try:
            if path == "/api/quit":        # from a newer copy of the app that wants this port
                if _busy():
                    return self._json({"ok": False, "msg": "App đang bận"}, 409)
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return self._json({"ok": True})
            if path == "/api/run":
                ok, msg = start_job("Cập nhật dashboard", "run", "--no-open")
            elif path == "/api/check-lms":
                ok, msg = start_job("Kiểm tra đăng nhập LMS", "courses")
            elif path == "/api/login-manual":
                ok, msg = start_job("Đăng nhập LMS thủ công", "login")
            elif path == "/api/test-notify":
                ok, msg = start_job("Thử thông báo", "test-notify")
            elif path == "/api/gmail-auth":
                ok, msg = start_job(f"Cấp quyền Gmail: {body['name']}", "auth-gmail", body["name"])
            elif path == "/api/calendar-auth":
                ok, msg = start_job("Cấp quyền Google Calendar", "auth-calendar")
            elif path == "/api/calendar-sync":
                ok, msg = start_job("Đồng bộ Google Calendar", "sync-calendar")
            elif path == "/api/calendar-toggle":
                cfg = load_config()
                cfg.gcal["enabled"] = bool(body.get("enabled"))
                cfg.save(gcal=True)
                ok, msg = True, "Đã bật tự đồng bộ Calendar" if cfg.gcal["enabled"] else "Đã tắt tự đồng bộ Calendar"
            elif path == "/api/task-install":
                ok, msg = start_shell_job("Đăng ký lịch chạy", [str(PROJECT_DIR / "scripts" / "install_task.sh")])
            elif path == "/api/task-uninstall":
                ok, msg = start_shell_job("Gỡ lịch chạy", [str(PROJECT_DIR / "scripts" / "install_task.sh"), "--uninstall"])
            elif path == "/api/credentials":
                upd = {"HCMUT_USERNAME": body.get("username", "").strip()}
                if body.get("password"):
                    upd["HCMUT_PASSWORD"] = body["password"]
                write_env(upd)
                if body.get("password") and SESSION_PATH.exists():
                    SESSION_PATH.unlink()  # force a fresh login with the new password
                ok, msg = True, "Đã lưu tài khoản"
            elif path == "/api/courses":
                save_courses(body["courses"])
                ok, msg = True, "Đã lưu phân loại môn"
            elif path == "/api/assignment":
                ok, msg = True, save_assignment(body)
            elif path == "/api/mail-action":
                ok, msg = True, save_mail_action(body)
            elif path == "/api/hold":
                ok, msg = True, save_hold(body)
            elif path == "/api/docs-scan":
                args = ["--source", body["source"]] if body.get("source") in ("lms", "local") else []
                ok, msg = start_job("Quét tài liệu", "docs", *args)
            elif path == "/api/docs-folders":
                from .docs import save_folders
                ok, msg = True, save_folders(load_config(), body.get("folders"))
            elif path == "/api/docs-open":
                from .docs import open_local
                ok, msg = True, open_local(str(body.get("id", "")), load_config())
            elif path == "/api/semester":
                ok, msg = True, semester_action(body)
            elif path == "/api/register-review":
                from . import mybk
                return self._json({"ok": True, **mybk.review_draft(load_config())})
            elif path == "/api/register-submit":       # registers for real; the token comes from the review on screen
                from . import mybk
                return self._json({"ok": True, "items": mybk.PORTAL.submit(load_config(), str(body.get("token", "")))})
            elif path == "/api/timetable":
                from . import timetable
                if body.get("action") == "add_class":
                    from . import mybk
                    ok, msg = True, mybk.add_to_draft(load_config(), str(body.get("id", "")), str(body.get("group", "")))
                elif body.get("action") == "week1":
                    ok, msg = True, timetable.set_week1(str(body.get("date", "")))
                else:
                    ok, msg = True, timetable.change(body)
            elif path == "/api/accounts":
                save_accounts(body["accounts"])
                ok, msg = True, "Đã lưu danh sách hộp thư"
            else:
                return self._send(404, b"not found", "text/plain")
        except Exception as e:  # noqa: BLE001
            return self._json({"ok": False, "msg": f"Lỗi: {e}"}, 500)
        self._json({"ok": ok, "msg": msg})


def _code_version() -> int:
    return max(p.stat().st_mtime_ns for p in Path(__file__).parent.glob("*.py"))


VERSION = _code_version()      # of the code this process is running


def _busy() -> bool:
    from . import mybk
    return (JOB is not None and JOB.returncode is None) or mybk.PORTAL.lock.locked()


def _replace_old(url: str, port: int) -> ThreadingHTTPServer | None:
    """A server left running from before a code change has a new screen but old functions. Ask it to stop and
    take its port. None when it runs the same code, is busy, or does not stop."""
    try:
        with urllib.request.urlopen(url + "api/ping", timeout=3) as r:
            if json.loads(r.read()).get("version") == VERSION:
                return None
        req = urllib.request.Request(url + "api/quit", data=b"{}", headers={"X-BK": "1", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3):
            pass
    except (OSError, ValueError):
        return None
    for _ in range(50):
        try:
            return ThreadingHTTPServer(("127.0.0.1", port), Handler)
        except OSError:
            time.sleep(0.1)
    return None


def _idle_watchdog(srv: ThreadingHTTPServer) -> None:
    while True:
        time.sleep(30)
        if not _busy() and time.time() - LAST_SEEN > IDLE_EXIT:
            srv.shutdown()
            return


def serve(port: int = 8765, open_browser: bool = True, background: bool = False) -> None:
    from .notify import open_app, open_target, toast
    url = f"http://127.0.0.1:{port}/"
    opener = open_app if load_config().output.get("ui_window", "app") == "app" else open_target
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        srv = _replace_old(url, port)
    if srv is None:
        # Already running (e.g. the Desktop shortcut was clicked twice): just open it.
        try:
            with urllib.request.urlopen(url + "api/ping", timeout=3):
                pass
        except Exception:  # noqa: BLE001
            msg = f"Cổng {port} đang bị chương trình khác dùng. Thử: ./bk ui --port {port + 1}"
            print(msg)
            if background:
                toast("BK Study Hub không mở được", [msg])
            elif open_browser:
                input("Nhấn Enter để đóng…")
            raise SystemExit(1) from None
        print(f"Bảng điều khiển đã chạy sẵn ở {url}, mở trình duyệt vào đó.")
        if open_browser:
            opener(url)
        return
    print(f"BK Study Hub UI: {url}  (Ctrl+C để tắt)")
    if open_browser:
        threading.Timer(0.5, opener, args=(url,)).start()
    if background:
        threading.Thread(target=_idle_watchdog, args=(srv,), daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
