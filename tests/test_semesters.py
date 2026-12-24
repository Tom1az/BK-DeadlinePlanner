"""Course folders per semester: recognising existing ones, creating, and never fighting the user."""
from __future__ import annotations

import pytest

from bk_deadline_planner import config, docs, notify, semesters
from bk_deadline_planner.state import State


def course(i, name, code, hk="261"):
    return {"id": i, "shortname": f"1_{code}_{i}_CQ", "fullname": f"{name} ({code})_GV (CQ_HK{hk}) [L01]"}


RAW = [
    course(1, "Chủ nghĩa Xã hội Khoa học", "SP1035"), course(2, "Công nghệ Phần mềm", "CO3001"),
    course(3, "Đồ án Tổng hợp - hướng Công nghệ Phần mềm", "CO3103"), course(4, "Khai phá Dữ liệu", "CO3029"),
    course(5, "Kỹ năng Chuyên nghiệp cho Kỹ sư", "CO2001"), course(6, "Mạng máy tính", "CO3093"),
    course(7, "Mạng máy tính (TN)", "CO3094"), course(8, "Pháp luật Việt Nam Đại cương", "SP1007"),
    course(9, "Thực tập Đồ án môn học Đa ngành - Hướng Trí tuệ Nhân tạo", "CO3107"),
    {"id": 10, "shortname": "VIDEO_CO3001_VI", "fullname": "Công nghệ Phần mềm (CO3001)_Video"},
    {"id": 11, "shortname": "LCN", "fullname": "Lớp Chủ nhiệm (LCN)_GV (CQ_HK261)"},
    {"id": 12, "shortname": "AA", "fullname": "Thông tin Học vụ"},
]
MINE = ["Chủ nghĩa xã hội khoa học", "Công nghệ phần mềm", "Đồ án đa ngành AI", "Đồ án tổng hợp CNPM",
        "Khai phá dữ liệu", "Mạng máy tính", "Pháp luật Việt Nam đại cương"]
NEXT = [course(20, "Kiến trúc: Phần mềm / A?", "CO3017", "262"), course(21, "Lịch sử Đảng", "SP1039", "262")]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(docs, "INDEX_PATH", tmp_path / "docs.json")
    root = tmp_path / "Documents"
    root.mkdir()
    cfg = config.Config(raw=config._merge(config.DEFAULTS, {"docs": {"semester_root": str(root)}}),
                        path=tmp_path / "config.yaml")
    return cfg, root


def names(p):
    return sorted(x.name for x in p.iterdir()) if p.exists() else []


def test_only_real_courses_of_a_semester():
    got = semesters.semester_courses(RAW + NEXT)
    assert list(got) == ["HK262", "HK261"] and len(got["HK261"]) == 9


def test_recognises_folders_named_by_hand():
    got = semesters.match_folders(MINE, semesters.semester_courses(RAW)["HK261"])
    assert got == {"SP1035": MINE[0], "CO3001": MINE[1], "CO3107": MINE[2], "CO3103": MINE[3],
                   "CO3029": MINE[4], "CO3093": MINE[5], "SP1007": MINE[6]}


def test_unrelated_folder_matches_nothing():
    assert semesters.match_folders(["Đồ án", "Ảnh", "Đề thi"], semesters.semester_courses(RAW)["HK261"]) == {}


def test_new_semester_is_created_once(env):
    cfg, root = env
    assert semesters.ensure(cfg, NEXT) == {"HK262": ["Kiến trúc Phần mềm A", "Lịch sử Đảng"]}
    assert semesters.ensure(cfg, NEXT) == {}
    # deleted or renamed by the user: not made again; a course added later is
    (root / "HK262" / "Lịch sử Đảng").rmdir()
    (root / "HK262" / "Kiến trúc Phần mềm A").rename(root / "HK262" / "KTPM")
    assert semesters.ensure(cfg, NEXT + [course(22, "Hệ điều hành", "CO2017", "262")]) == {"HK262": ["Hệ điều hành"]}
    assert names(root / "HK262") == ["Hệ điều hành", "KTPM"]


def test_users_own_semester_folder_is_left_alone_until_asked(env):
    cfg, root = env
    for n in MINE:
        (root / "HK261" / n).mkdir(parents=True)
    assert semesters.ensure(cfg, RAW) == {}
    assert names(root / "HK261") == sorted(MINE)
    assert semesters.create(cfg, RAW, "HK261", ["CO3094"]) == ["Mạng máy tính (TN)"]
    assert semesters.ensure(cfg, RAW) == {}
    assert semesters.create(cfg, RAW, "HK261") == ["Kỹ năng Chuyên nghiệp cho Kỹ sư"]


def test_auto_can_be_switched_off(env):
    cfg, root = env
    cfg.docs["auto_folders"] = False
    assert semesters.ensure(cfg, NEXT) == {} and names(root) == []


def test_files_in_semester_folder_are_indexed_under_their_course(env, tmp_path, monkeypatch):
    cfg, root = env
    d = root / "HK261" / "Đồ án đa ngành AI" / "Tuần 1"
    d.mkdir(parents=True)
    (d / "bao cao.pdf").write_text("x")
    st = State(tmp_path / "state.json")
    st.data["lms_snapshot"] = {"courses": RAW, "events": []}
    r = docs.refresh(cfg, st, "local")
    assert [(i["title"], i["course"]) for i in r["items"]] == [("bao cao.pdf", "CO3107")]
    opened = []
    monkeypatch.setattr(notify, "open_target", opened.append)
    docs.open_local(r["items"][0]["id"], cfg)
    semesters.open_folder(cfg, RAW, "HK261", "CO3107")
    assert [p.name for p in opened] == ["bao cao.pdf", "Đồ án đa ngành AI"]
    with pytest.raises(ValueError):
        semesters.open_folder(cfg, RAW, "../..")
