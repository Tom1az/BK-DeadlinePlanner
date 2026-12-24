"""A folder per course in Documents/HK<semester>, created from the courses LMS lists for that semester.

Only creates folders; never renames, moves or deletes. A course that already has a folder, even under a
shorter name ("Đồ án tổng hợp CNPM"), is recognised instead of getting a second one. A semester folder the
user made and filled is left alone: its missing courses are only created on request.
"""
from __future__ import annotations

import logging
import re
import subprocess
from pathlib import Path

from .config import Config
from .docs import COURSE_CODE, course_info, fold, load_index, local_path, update_index

log = logging.getLogger(__name__)

_HK = re.compile(r"HK(\d{3})(?!\d)")
_DIR = re.compile(r"HK\d{3}")
_ALIAS = {"ai": "tri tue nhan tao"}


# ------------------------------------------------------------------ where
def documents_dir(cfg: Config) -> Path:
    """config docs.semester_root, else the Windows Documents folder (follows OneDrive if it was moved there)."""
    if cfg.docs.get("semester_root"):
        return local_path(cfg.docs["semester_root"])
    cached = load_index().get("documents")
    if cached and Path(cached).is_dir():
        return Path(cached)
    from .notify import is_wsl
    path = Path.home() / "Documents"
    if is_wsl():
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; [Environment]::GetFolderPath('MyDocuments')"],
                           cwd="/mnt/c", capture_output=True, encoding="utf-8", timeout=30)
        path = local_path(r.stdout.strip().lstrip("\ufeff"))
    if not path.is_dir():
        raise ValueError("Không tìm thấy thư mục Documents, hãy đặt docs.semester_root trong config.yaml")
    update_index("documents", str(path))
    return path


def semester_dirs(cfg: Config) -> list[Path]:
    """Every HK2xx folder in Documents. They are searched by the Tài liệu screen without being added by hand."""
    return sorted(p for p in documents_dir(cfg).iterdir() if _DIR.fullmatch(p.name) and p.is_dir())


# ------------------------------------------------------------------ which course is this folder
def semester_courses(raw: list[dict]) -> dict[str, list[dict]]:
    """'HK261' -> [{code, name}]. Video courses, class-advisor groups and notices have no semester or course code."""
    out: dict[str, dict[str, str]] = {}
    for c in raw:
        m = _HK.search(c.get("fullname", ""))
        code, name = course_info(c)
        if m and COURSE_CODE.fullmatch(code):
            out.setdefault(f"HK{m[1]}", {}).setdefault(code, name)
    return {hk: [{"code": k, "name": v} for k, v in cs.items()] for hk, cs in sorted(out.items(), reverse=True)}


def _words(s: str) -> list[str]:
    return re.findall(r"\w+", fold(s).replace("_", " "))


def similarity(folder: str, course: dict) -> float:
    """0 = not this course, 1 = same name. Every word of the folder must come from the course name,
    as a word, as initials (CNPM) or as a known short form (AI)."""
    if course["code"].lower() in _words(folder):
        return 2.0
    words, mine = _words(course["name"]), _words(folder)
    if not mine:
        return 0.0
    if mine == words:
        return 1.0
    initials, covered = "".join(w[0] for w in words), set()
    for w in mine:
        at = initials.find(w) if len(w) >= 3 else -1
        alias = _ALIAS.get(w, "").split()
        if w in words:
            covered.add(words.index(w))
        elif at >= 0:
            covered.update(range(at, at + len(w)))
        elif alias and set(alias) <= set(words):
            covered.update(words.index(a) for a in alias)
        else:
            return 0.0
    share = len(covered) / len(words)
    return min(share, .99) if share >= .4 else 0.0


def match_folders(names: list[str], courses: list[dict]) -> dict[str, str]:
    """code -> existing folder name, best pairs first, one folder per course."""
    pairs = sorted(((similarity(n, c), c["code"], n) for n in names for c in courses), reverse=True)
    out: dict[str, str] = {}
    for score, code, name in pairs:
        if score and code not in out and name not in out.values():
            out[code] = name
    return out


def _subdirs(root: Path) -> list[str]:
    return sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []


# ------------------------------------------------------------------ create
def folder_name(name: str) -> str:
    """Course name as a valid Windows folder name."""
    s = re.sub(r"\s+", " ", re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name)).strip(" .")
    return s[:80].strip(" .") or "Môn học"


def create(cfg: Config, raw: list[dict], hk: str, codes: list[str] | None = None) -> list[str]:
    """Create the missing folders of a semester (all, or only `codes`). Returns the names created."""
    courses = semester_courses(raw).get(hk)
    if not courses:
        raise ValueError(f"LMS không có môn nào của {hk}")
    root = documents_dir(cfg) / hk
    taken = {n.lower() for n in _subdirs(root)}
    have, made = match_folders(_subdirs(root), courses), {}
    for c in courses:
        if c["code"] in have or (codes is not None and c["code"] not in codes):
            continue
        name = folder_name(c["name"])
        if name.lower() in taken:
            name = f"{name} ({c['code']})"
        (root / name).mkdir(parents=True, exist_ok=True)
        taken.add(name.lower())
        made[c["code"]] = name
    if made:
        log.info("created folders in %s: %s", root, list(made.values()))
        log_ = load_index().get("semesters") or {}
        entry = log_.setdefault(hk, {"made": {}})
        entry["made"].update(made)
        update_index("semesters", log_)
    return list(made.values())


def ensure(cfg: Config, raw: list[dict]) -> dict[str, list[str]]:
    """After an LMS update: set up semesters that are new. A folder the user deleted or renamed is not made again."""
    if not cfg.docs.get("auto_folders", True):
        return {}
    out = {}
    for hk, courses in semester_courses(raw).items():
        root = documents_dir(cfg) / hk
        entry = (load_index().get("semesters") or {}).get(hk) or {}
        if not entry.get("auto"):
            if root.is_dir() and any(root.iterdir()):
                continue                 # the user's own folder
            log_ = load_index().get("semesters") or {}
            entry = log_.setdefault(hk, {"made": {}})
            entry["auto"] = True
            update_index("semesters", log_)
        new = [c["code"] for c in courses if c["code"] not in entry["made"]]
        made = create(cfg, raw, hk, new) if new else []
        if made:
            out[hk] = made
    return out


# ------------------------------------------------------------------ for the screen and the file scan
def overview(cfg: Config, raw: list[dict]) -> dict:
    try:
        base = documents_dir(cfg)
        out = []
        for hk, courses in semester_courses(raw).items():
            have = match_folders(_subdirs(base / hk), courses)
            out.append({"hk": hk, "exists": (base / hk).is_dir(),
                        "courses": [{**c, "folder": have.get(c["code"], "")} for c in courses]})
        return {"root": base.name, "list": out, "auto": bool(cfg.docs.get("auto_folders", True)), "error": ""}
    except Exception as e:  # noqa: BLE001 - the document list must still load
        log.warning("semester folders: %s", e)
        return {"root": "", "list": [], "auto": bool(cfg.docs.get("auto_folders", True)), "error": str(e)}


def folder_codes(root: Path, raw: list[dict]) -> dict[str, str]:
    """Folder name -> course code inside one semester folder."""
    courses = semester_courses(raw).get(root.name) or []
    return {name: code for code, name in match_folders(_subdirs(root), courses).items()}


def open_folder(cfg: Config, raw: list[dict], hk: str, code: str = "") -> str:
    from .notify import open_target
    if hk not in semester_courses(raw):
        raise ValueError("Học kỳ không hợp lệ")
    path = documents_dir(cfg) / hk
    if code:
        name = match_folders(_subdirs(path), semester_courses(raw)[hk]).get(code)
        if not name:
            raise ValueError("Môn này chưa có thư mục")
        path = path / name
    if not path.is_dir():
        raise ValueError(f"Chưa có thư mục {hk}")
    open_target(path)
    return f"Đang mở {path.name}"
