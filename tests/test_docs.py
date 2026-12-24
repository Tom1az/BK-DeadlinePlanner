"""Document index: course matching, the three sources, failures, and what may be opened."""
from __future__ import annotations

import json

import pytest

from bk_deadline_planner import config, docs, notify
from bk_deadline_planner.lms import LMSClient
from bk_deadline_planner.state import State

RAW = [
    {"id": 1, "shortname": "79738_CO3093_002415_CQ", "fullname": "Mạng máy tính (CO3093)_GV (CQ_HK261) [L01]"},
    {"id": 2, "shortname": "VIDEO_CO3093_VI", "fullname": "Mạng máy tính (CO3093)_Video"},
    {"id": 3, "shortname": "79738_CO3094_1_CQ", "fullname": "Mạng máy tính (TN) (CO3094)_GV"},
    {"id": 4, "shortname": "79738_CO3001_1_CQ", "fullname": "Công nghệ Phần mềm (CO3001)_GV"},
    {"id": 5, "shortname": "AA", "fullname": "Thông tin Học vụ"},
]
COURSES = docs.course_list(RAW)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(docs, "INDEX_PATH", tmp_path / "docs.json")
    cfg = config.Config(raw=config._merge(config.DEFAULTS, {}), path=tmp_path / "config.yaml")
    (tmp_path / "Documents").mkdir()
    cfg.raw["docs"] = {"local_folders": [], "semester_root": str(tmp_path / "Documents"), "auto_folders": True}
    st = State(tmp_path / "state.json")
    st.data["lms_snapshot"] = {"courses": RAW, "events": []}
    return cfg, st, tmp_path


def test_class_and_video_course_are_merged():
    assert [c["code"] for c in COURSES] == ["CO3093", "CO3094", "CO3001", "AA"]
    assert COURSES[1]["name"] == "Mạng máy tính (TN)"


@pytest.mark.parametrize("text, code", [
    ("DaiHoc / co3093_lab4.pdf", "CO3093"), ("Ôn: Mạng máy tính", "CO3093"), ("mang may tinh / a.pdf", "CO3093"),
    ("Mạng máy tính (TN) / lab1.pdf", "CO3094"), ("CNPM summary.docx", "CO3001"), ("HK1 / MMT / de.pdf", "CO3093"),
    ("CO9999.pdf", ""), ("Dự án: RAG", ""), ("a / b.pdf", ""),
])
def test_match_course(text, code):
    assert docs.match_course(text, COURSES) == code


class FakeLMS:
    def __init__(self):
        self.fail, self.folder_reads = set(), 0
        self.mods = {1: [{"id": "10", "name": "Slide 3", "module": "resource", "sectionid": "s", "url": "https://l/10"},
                         {"id": "11", "name": "Quiz", "module": "quiz", "sectionid": "s", "url": "https://l/11"},
                         {"id": "12", "name": "Ẩn", "module": "resource", "uservisible": False, "url": "https://l/12"},
                         {"id": "13", "name": "Tham khảo", "module": "folder", "sectionid": "s", "url": "https://l/13"}]}

    def course_contents(self, cid):
        if cid in self.fail:
            raise RuntimeError("closed")
        return {"s": "Chương 3"}, self.mods.get(cid, [])

    def folder_files(self, url):
        self.folder_reads += 1
        return [{"name": "a.pdf", "url": "https://l/a.pdf"}]


def test_lms_scan_keeps_documents_and_marks_new_ones(env):
    lms = FakeLMS()
    first = docs.scan_lms(lms, RAW[:2])
    assert [(i["title"], i["course"], i["where"]) for i in first["items"]] == [
        ("Slide 3", "CO3093", "Chương 3"), ("Tham khảo", "CO3093", "Chương 3"), ("a.pdf", "CO3093", "Chương 3 / Tham khảo")]
    assert all(i["first_seen"] == 0 for i in first["items"])
    lms.mods[1].append({"id": "20", "name": "Slide 4", "module": "resource", "sectionid": "s", "url": "https://l/20"})
    second = docs.scan_lms(lms, RAW[:2])
    assert {i["title"] for i in second["items"] if i["first_seen"]} == {"Slide 4"}
    assert lms.folder_reads == 1


def test_lms_course_that_fails_keeps_its_old_documents(env):
    lms = FakeLMS()
    docs.scan_lms(lms, RAW[:2])
    lms.fail = {1}
    r = docs.scan_lms(lms, RAW[:2])
    assert len(r["items"]) == 3 and "CO3093" in r["error"]["msg"]


def test_failed_source_keeps_items_and_reports(env, monkeypatch):
    cfg, st, _ = env
    docs.scan_lms(FakeLMS(), RAW[:2])

    class Down:
        def current_courses(self):
            raise RuntimeError("LMS sập")
    r = docs.refresh(cfg, st, "lms", Down())
    assert len(r["items"]) == 3 and r["error"]["msg"] == "LMS sập"


def test_local_scan_and_open(env, monkeypatch):
    cfg, st, tmp = env
    root = tmp / "DaiHoc"
    (root / "MMT").mkdir(parents=True)
    (root / ".git").mkdir()
    for n in ("MMT/lab4.pdf", "MMT/run.py", "MMT/~$x.docx", ".git/a.txt", "note.txt"):
        (root / n).write_text("x")
    cfg.docs["local_folders"] = [str(root)]
    r = docs.refresh(cfg, st, "local")
    assert {i["title"]: i["course"] for i in r["items"]} == {"lab4.pdf": "CO3093", "note.txt": ""}
    opened = []
    monkeypatch.setattr(notify, "open_target", opened.append)
    docs.open_local(f"local:{root / 'MMT/lab4.pdf'}", cfg)
    assert opened == [(root / "MMT/lab4.pdf").resolve()]
    assert "path" not in docs.overview(cfg, st)["items"][0]
    with pytest.raises(ValueError):
        docs.open_local("local:/etc/passwd", cfg)
    cfg.docs["local_folders"] = []          # folder no longer chosen
    with pytest.raises(ValueError):
        docs.open_local(f"local:{root / 'MMT/lab4.pdf'}", cfg)
    assert len(opened) == 1


def test_symlink_out_of_folder_is_not_opened(env, monkeypatch):
    cfg, st, tmp = env
    root = tmp / "DaiHoc"
    root.mkdir()
    (tmp / "secret.txt").write_text("x")
    (root / "s.txt").symlink_to(tmp / "secret.txt")
    cfg.docs["local_folders"] = [str(root)]
    docs.refresh(cfg, st, "local")
    monkeypatch.setattr(notify, "open_target", lambda p: pytest.fail("opened"))
    with pytest.raises(ValueError):
        docs.open_local(f"local:{root / 's.txt'}", cfg)


@pytest.mark.parametrize("bad", ["C:\\", "/", "DaiHoc", "/khong/co/that"])
def test_local_folder_must_be_specific_and_exist(bad):
    with pytest.raises(ValueError):
        docs.local_path(bad)


def test_save_folders_validates_then_persists(env):
    cfg, _, tmp = env
    (tmp / "Books").mkdir()
    good = str(tmp / "Books")
    docs.save_folders(cfg, [good, good, " "])
    assert good in cfg.path.read_text() and cfg.docs["local_folders"] == [good]
    with pytest.raises(ValueError):
        docs.save_folders(cfg, [good, "/khong/co/that"])
    assert cfg.docs["local_folders"] == [good]


def test_course_contents_parses_json_string(monkeypatch):
    c = LMSClient("https://l", "", "")
    monkeypatch.setattr(c, "ajax", lambda *a: json.dumps({"section": [{"id": 7, "title": " A "}], "cm": [{"id": "1"}]}))
    assert c.course_contents(1) == ({"7": "A"}, [{"id": "1"}])
