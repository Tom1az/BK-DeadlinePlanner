"""Opening the app again replaces a server that still runs older code, and leaves a current or busy one alone."""
from __future__ import annotations

import threading
from http.server import ThreadingHTTPServer

import pytest

from bk_deadline_planner import mybk, ui


@pytest.fixture
def running():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ui.Handler)

    def run():
        srv.serve_forever()
        srv.server_close()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    yield srv.server_address[1], t
    srv.shutdown()


def replace(port):
    return ui._replace_old(f"http://127.0.0.1:{port}/", port)


def test_same_code_keeps_running(running):
    port, t = running
    assert replace(port) is None and t.is_alive()


def test_old_code_is_replaced(running, monkeypatch):
    port, t = running
    real, asked = ui.json.loads, []

    def loads(b, *a, **k):          # the running server reports another version
        d = real(b, *a, **k)
        if isinstance(d, dict) and "version" in d:
            asked.append(1)
            d["version"] = -1
        return d
    monkeypatch.setattr(ui.json, "loads", loads)
    new = replace(port)
    assert asked and new is not None and new.server_address[1] == port
    new.server_close()
    t.join(3)
    assert not t.is_alive()


def test_busy_server_is_not_stopped(running, monkeypatch):
    port, t = running
    monkeypatch.setattr(ui, "_code_version", lambda: 0)
    with mybk.PORTAL.lock:
        import json
        import urllib.error
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/quit", data=json.dumps({}).encode(), headers={"X-BK": "1"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=3)
    assert e.value.code == 409 and t.is_alive()
