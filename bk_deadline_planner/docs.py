"""Study documents in one index: LMS, the Documents/HK2xx semester folders, other folders on this machine.

Only names, locations and links are indexed; no file is downloaded or uploaded. Each source is refreshed
on its own, and a source that fails keeps its previous items together with the error.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
import unicodedata
from pathlib import Path

from .config import PRIVATE_DIR, Config
from .state import State

log = logging.getLogger(__name__)

INDEX_PATH = PRIVATE_DIR / "docs.json"
SOURCES = ("lms", "local")
LMS_MODULES = {"resource": "Tệp", "folder": "Thư mục", "url": "Liên kết", "page": "Trang", "book": "Sách"}
# Documents only. Nothing here runs code when opened with its default Windows app.
LOCAL_EXT = {".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".csv", ".txt", ".md", ".rtf", ".odt", ".odp",
             ".ods", ".epub", ".djvu", ".png", ".jpg", ".jpeg", ".ipynb", ".tex", ".drawio", ".zip", ".rar", ".7z"}
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "site-packages", "AppData", "$RECYCLE.BIN", "System Volume Information"}
MAX_LOCAL = 5000
FOLDER_TTL = 7 * 86400          # re-open an LMS folder page at most once a week
COURSE_CODE = re.compile(r"[A-Z]{2}\d{4}")
_CODE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2}\d{4})(?!\d)")


class DocsError(RuntimeError):
    pass


# ------------------------------------------------------------------ courses
def fold(s: str) -> str:
    """Lower case without Vietnamese accents."""
    s = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
    return "".join(c for c in s if not unicodedata.combining(c))


def course_info(c: dict) -> tuple[str, str]:
    """(code, name) of an LMS course: 'Mạng máy tính (TN) (CO3094)_...' -> ('CO3094', 'Mạng máy tính (TN)').
    The class and its video course share a code, so their documents end up together."""
    full = c.get("fullname", "")
    m = _CODE.search(full) or _CODE.search(c.get("shortname", "").replace("_", " "))
    if not m:
        return c.get("shortname", ""), full
    return m[1], full.split(f"({m[1]})")[0].strip(" _-") or m[1]


def course_list(courses: list[dict]) -> list[dict]:
    out: dict[str, str] = {}
    for c in courses:
        code, name = course_info(c)
        out.setdefault(code, name)
    return [{"code": k, "name": v} for k, v in out.items()]


def match_course(text: str, courses: list[dict]) -> str:
    """Code of the course a title or path is about: by code, then full name, then initials (CNPM). '' = unknown."""
    codes = {c["code"] for c in courses}
    for m in _CODE.finditer(text.upper().replace("_", " ")):
        if m[1] in codes:
            return m[1]
    coded = [c for c in courses if COURSE_CODE.fullmatch(c["code"])]
    low = re.sub(r"[\W_]+", " ", fold(text))
    for c in sorted(coded, key=lambda c: -len(c["name"])):
        name = re.sub(r"[\W_]+", " ", fold(c["name"])).strip()
        if len(name) >= 6 and f" {name} " in f" {low} ":
            return c["code"]
    words = set(low.split())
    for c in sorted(coded, key=lambda c: len(c["name"])):
        initials = "".join(w[0] for w in re.findall(r"\w+", fold(re.sub(r"\(.*?\)", "", c["name"]))))
        if len(initials) >= 3 and initials in words:
            return c["code"]
    return ""


# ------------------------------------------------------------------ index file
def load_index() -> dict:
    try:
        return json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _store(source: str, items: list[dict] | None, error: dict | None = None, **extra) -> dict:
    """Save one source. items=None keeps the old ones (failed refresh)."""
    index = load_index()             # read again: another process may have refreshed another source meanwhile
    old = index.get(source) or {}
    now = int(time.time())
    if items is None:
        new = {**old, "error": error}
    else:
        seen = {i["id"]: i.get("first_seen", 0) for i in old.get("items", [])}
        first = not old.get("fetched_at")
        for i in items:              # 0 = was there on the first scan, so its real age is unknown
            i["first_seen"] = seen.get(i["id"], 0 if first else now)
        new = {"fetched_at": now, "items": items, "error": error, **extra}
    update_index(source, new)
    return new


def update_index(key: str, value) -> None:
    index = load_index()
    index[key] = value
    tmp = INDEX_PATH.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(INDEX_PATH)


# ------------------------------------------------------------------ LMS
def scan_lms(client, courses: list[dict]) -> dict:
    """Files, links, pages and folder contents of every current course. `client` is logged in."""
    old = load_index().get("lms") or {}
    folders: dict[str, dict] = dict(old.get("folders") or {})
    items, failed, now = [], [], int(time.time())
    for c in courses:
        code, _ = course_info(c)
        try:
            sections, mods = client.course_contents(c["id"])
        except Exception as e:  # noqa: BLE001 - one closed course must not hide the others
            log.warning("documents of %s: %s", c["shortname"], e)
            failed.append(c)
            continue
        for m in mods:
            kind = m.get("module")
            if kind not in LMS_MODULES or not m.get("uservisible", True) or not m.get("url"):
                continue
            where = sections.get(str(m.get("sectionid")), "")
            base = {"course": code, "course_id": c["id"], "source": "lms"}
            items.append({**base, "id": f"lms:{m['id']}", "title": m["name"].strip(), "kind": LMS_MODULES[kind],
                          "where": where, "url": m["url"]})
            if kind != "folder":
                continue
            cached = folders.get(str(m["id"]))
            if not cached or now - cached["ts"] > FOLDER_TTL:
                try:
                    cached = {"ts": now, "files": client.folder_files(m["url"])}
                    folders[str(m["id"])] = cached
                except Exception as e:  # noqa: BLE001
                    log.warning("LMS folder %s: %s", m["id"], e)
            for f in (cached or {}).get("files", []):
                items.append({**base, "id": f"lms:{m['id']}:{f['name']}", "title": f["name"], "kind": "Tệp",
                              "where": f"{where} / {m['name']}".strip(" /"), "url": f["url"]})
    if failed and len(failed) == len(courses):
        raise DocsError("LMS không trả về nội dung của môn nào")
    bad = {c["id"] for c in failed}
    items += [i for i in old.get("items", []) if i.get("course_id") in bad]
    err = {"msg": "Chưa đọc được: " + ", ".join(course_info(c)[0] for c in failed), "url": ""} if failed else None
    return _store("lms", items, err, folders=folders)


# ------------------------------------------------------------------ this machine
def local_path(raw: str) -> Path:
    r"""Folder typed by the user. Accepts C:\Users\me\Docs, "C:/...", \\wsl.localhost\Ubuntu\home\me or a WSL path."""
    s = raw.strip().strip('"').strip()
    m = re.match(r"^([A-Za-z]):[\\/]*(.*)$", s)
    if m:
        s = f"/mnt/{m[1].lower()}/" + m[2].replace("\\", "/")
    else:
        s = re.sub(r"^\\\\wsl(\.localhost|\$)\\[^\\]+", "", s, flags=re.I).replace("\\", "/")
    p = Path(os.path.expanduser(s))
    if not p.is_absolute():
        raise ValueError(f"Hãy nhập đường dẫn đầy đủ, ví dụ C:\\Users\\ban\\Documents\\DaiHoc (đang là: {raw})")
    p = p.resolve()
    if len(p.parts) < 3 or re.fullmatch(r"/mnt/[a-z]", str(p)):
        raise ValueError(f"Hãy chọn một thư mục cụ thể thay vì cả ổ đĩa: {raw}")
    if not p.is_dir():
        raise ValueError(f"Không tìm thấy thư mục: {raw}")
    return p


def local_roots(cfg: Config) -> tuple[list[Path], list[str]]:
    """Folders to search: Documents/HK2xx, then the ones added by hand. Also returns what is wrong with any."""
    from .semesters import semester_dirs
    roots, problems = [], []
    try:
        roots += semester_dirs(cfg)
    except Exception as e:  # noqa: BLE001 - folders added by hand still work
        problems.append(str(e))
    for raw in cfg.docs.get("local_folders") or []:
        try:
            roots.append(local_path(raw))
        except ValueError as e:
            problems.append(str(e))
    return list(dict.fromkeys(roots)), problems


def scan_local(cfg: Config, raw_courses: list[dict]) -> dict:
    from .semesters import folder_codes
    courses, items, seen = course_list(raw_courses), [], set()
    roots, problems = local_roots(cfg)
    for root in roots:
        codes = folder_codes(root, raw_courses)      # "Đồ án đa ngành AI" -> CO3107
        for folder, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS)
            rel = Path(folder).relative_to(root)
            where = root.name if str(rel) == "." else f"{root.name} / " + " / ".join(rel.parts)
            for name in sorted(files):
                p = Path(folder) / name
                if name.startswith((".", "~$")) or p.suffix.lower() not in LOCAL_EXT or str(p) in seen:
                    continue
                if len(items) >= MAX_LOCAL:
                    break
                try:
                    mtime = int(p.stat().st_mtime)
                except OSError:
                    continue
                seen.add(str(p))
                items.append({"id": f"local:{p}", "title": name, "kind": p.suffix[1:].upper(), "where": where,
                              "url": "", "path": str(p), "modified": mtime, "source": "local",
                              "course": codes.get(rel.parts[0] if rel.parts else "") or match_course(f"{where} / {name}", courses)})
            if len(items) >= MAX_LOCAL:
                problems.append(f"Chỉ lấy {MAX_LOCAL} tệp đầu tiên, hãy chọn thư mục hẹp hơn")
                break
        if len(items) >= MAX_LOCAL:
            break
    return _store("local", items, {"msg": ". ".join(problems), "url": ""} if problems else None)


def open_local(doc_id: str, cfg: Config) -> str:
    """Open an indexed file with its default app. Only files still inside a chosen folder are opened."""
    from .notify import open_target
    item = next((i for i in (load_index().get("local") or {}).get("items", []) if i["id"] == doc_id), None)
    if not item:
        raise ValueError("Không tìm thấy tệp này, hãy quét lại")
    p = Path(item["path"]).resolve()
    roots, _ = local_roots(cfg)
    if p.suffix.lower() not in LOCAL_EXT or not any(p.is_relative_to(r) for r in roots):
        raise ValueError("Tệp này không nằm trong thư mục đã chọn")
    if not p.is_file():
        raise ValueError("Tệp đã bị xoá hoặc đổi tên, hãy quét lại")
    open_target(p)
    return f"Đang mở {item['title']}"


# ------------------------------------------------------------------ all sources
def refresh(cfg: Config, state: State, source: str, client=None) -> dict:
    """Refresh one source. Errors are stored (old items stay) and returned in ['error']."""
    raw = (state.data.get("lms_snapshot") or {}).get("courses", [])
    try:
        if source == "lms":
            if client is None:
                from .cli import _client
                with _client(cfg) as c:
                    c.ensure_login()
                    return scan_lms(c, c.current_courses())
            return scan_lms(client, client.current_courses())
        return scan_local(cfg, raw)
    except Exception as e:  # noqa: BLE001
        log.warning("documents (%s) failed: %s", source, e)
        return _store(source, None, {"msg": (str(e) or type(e).__name__).splitlines()[0][:200], "url": ""})


def is_stale(source: str, hours: float = 12) -> bool:
    return time.time() - ((load_index().get(source) or {}).get("fetched_at") or 0) > hours * 3600


def overview(cfg: Config, state: State) -> dict:
    """Everything the Tài liệu screen needs."""
    from . import semesters
    index = load_index()
    raw = (state.data.get("lms_snapshot") or {}).get("courses", [])
    items, sources = [], {}
    for s in SOURCES:
        d = index.get(s) or {}
        sources[s] = {"fetched_at": d.get("fetched_at"), "error": d.get("error"), "count": len(d.get("items", []))}
        items += [{k: v for k, v in i.items() if k not in ("path", "course_id")} for i in d.get("items", [])]
    return {"now": int(time.time()), "items": items, "courses": course_list(raw), "sources": sources,
            "semesters": semesters.overview(cfg, raw), "local_folders": cfg.docs.get("local_folders") or []}


def save_folders(cfg: Config, folders: list) -> str:
    """Set the extra folders to search, validated before anything is saved."""
    values = list(dict.fromkeys(str(v).strip() for v in folders or [] if str(v).strip()))
    old = cfg.docs.get("local_folders") or []
    for v in values:
        if v not in old:             # a folder on an unplugged drive must not block other changes
            local_path(v)
    cfg.docs["local_folders"] = values
    cfg.save(docs=True)
    return "Đã lưu thư mục"
