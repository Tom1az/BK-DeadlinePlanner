"""The Deadline page: what it shows with and without work left, and redrawing after an app update."""
import os
import time

from bk_deadline_planner import ui
from bk_deadline_planner.priority import Item
from bk_deadline_planner.render import render


def draw(tmp_path, items=()):
    out = tmp_path / "dashboard.html"
    stats = render(out, items=list(items), done=[], teacher_mails=[], other_mails=[], errors=[], stale=False,
                   lms_fetched=None, unclassified_courses=[], mail_cfg={"lookback_days": 3, "domain": "x.vn"})
    return out.read_text(encoding="utf-8"), stats


def item(title, due, **kw):
    return Item(id=due, title=title, course_id=1, course_short="CO1", course_name="Môn", module="assign",
                due=due, url="https://lms/x", action="", **kw)


def test_no_work_left_shows_a_message_instead_of_an_empty_board(tmp_path):
    html, _ = draw(tmp_path)
    assert "Không còn bài nào phải nộp" in html
    assert 'id="days"' not in html and 'id="filters"' not in html


def test_rows_are_in_due_order_and_escaped(tmp_path):
    now = int(time.time())
    html, stats = draw(tmp_path, [item("Sau", now + 9000, mode="group", submitter="Lan", remind=True, bucket="urgent"),
                                  item("<b>Trước</b>", now + 3600, mode="self", bucket="urgent")])
    assert html.index("&lt;b&gt;Trước") < html.index('data-title="Sau"') and "<b>Trước" not in html
    assert "Lan nộp" in html and "Lan ơi, nhớ nộp" in html
    assert 'data-f="event"' not in html            # a filter only appears when something matches it
    assert stats["urgent"] == 2 and stats["remind"] == 1


def test_course_is_shown_by_name_not_by_its_lms_id(tmp_path):
    it = item("BTL1", int(time.time()) + 3600, mode="self", bucket="urgent")
    it.course_short, it.course_name = "79738_CO3001_004271_CQ", "Công nghệ Phần mềm (CO3001)_NGUYỄN VĂN A (CQ_HK261) [A01,L03]"
    html, _ = draw(tmp_path, [it])
    assert "Công nghệ Phần mềm" in html and 'data-code="CO3001"' in html
    assert "NGUYỄN VĂN A" not in html
    assert 'data-course="79738_CO3001_004271_CQ"' in html      # saving still needs the real id


def test_page_drawn_by_an_older_version_is_redrawn(tmp_path, monkeypatch):
    page = tmp_path / "dashboard.html"
    page.write_text("old")
    os.utime(page, (1, 1))
    monkeypatch.setattr(ui, "load_config", lambda: type("C", (), {"output_dir": tmp_path})())
    monkeypatch.setattr("bk_deadline_planner.cli.rerender_cached", lambda: page.write_text("new"))
    h = object.__new__(ui.Handler)
    h.path, h.headers, sent = "/dashboard", {"Host": "127.0.0.1:8765"}, []
    h._send = lambda code, body, ctype: sent.append(body)
    h.do_GET()
    assert sent == [b"new"]
