"""Hang watchdog: unit tests for its parts, and a real hang in a real server that must restart by itself."""
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from cpinfo_viewer import watchdog
from make_synthetic import build_lines


# ---------------------------------------------------------------- parts

def test_inflight_middleware_tracks_requests():
    import asyncio

    seen = {}

    async def app(scope, receive, send):
        seen["during"] = mw.snapshot()

    mw = watchdog.InflightMiddleware(app)
    asyncio.run(mw({"type": "http", "method": "GET", "path": "/api/x", "query_string": b"q=a%20b"}, None, None))
    assert [(r["method"], r["target"]) for r in seen["during"]] == [("GET", "/api/x?q=a%20b")]
    assert mw.snapshot() == [] and mw.changes == 2


def test_incidents_keep_recent_newest_first(tmp_path):
    watchdog.wd_dir(tmp_path).mkdir()
    now = time.time()
    for i, age in enumerate((10, 8 * 86400, 5)):
        watchdog._save_incident(tmp_path, {"id": str(i), "epoch": now - age})
    assert [i["id"] for i in watchdog.incidents(tmp_path)] == ["2", "0"]
    assert watchdog.incidents(tmp_path / "nothing-here") == []


def test_log_rotates(tmp_path, monkeypatch):
    monkeypatch.setattr(watchdog, "LOG_MAX_BYTES", 100)
    for _ in range(5):
        watchdog._log(tmp_path, "x" * 60)
    assert (tmp_path / "watchdog.log.1").exists() and (tmp_path / "watchdog.log").stat().st_size < 200


def test_health_lists_incidents(tmp_path):
    from fastapi.testclient import TestClient

    from cpinfo_viewer.app import create_app
    from cpinfo_viewer.config import Settings

    dd = tmp_path / "data"
    watchdog.wd_dir(dd).mkdir(parents=True)
    watchdog._save_incident(dd, {"id": "abc", "epoch": time.time(), "kind": "hang"})
    with TestClient(create_app(Settings(data_dir=dd, defaults_dir=None))) as c:
        assert [i["id"] for i in c.get("/api/health").json()["incidents"]] == ["abc"]


# ---------------------------------------------------------------- a real hang

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(base, path, timeout=5):
    with urllib.request.urlopen(base + path, timeout=timeout) as r:
        return json.loads(r.read())


def _children(pid: int) -> list[int]:
    try:
        return [int(p) for p in Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]
    except OSError:
        return []


@pytest.fixture
def server(tmp_path):
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "CPV_WATCHDOG_SECONDS": "3", "CPV_INBOX_INTERVAL": "0", "CPV_DEFAULTS_DIR": str(tmp_path / "none"),
           "CPV_GLOBAL_DIR": str(tmp_path / "global"), "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
    proc = subprocess.Popen([sys.executable, "-m", "cpinfo_viewer.cli", "serve", "--port", str(port),
                             "--data-dir", str(tmp_path / "data")], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for _ in range(200):
        try:
            _get(base, "/api/health", 1)
            break
        except OSError:
            time.sleep(0.1)
    else:
        proc.kill()
        raise AssertionError(proc.stderr.read().decode())
    yield proc, base, tmp_path / "data"
    if proc.poll() is None:
        proc.kill()
        proc.wait()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_hung_server_is_restarted_and_reported(server, tmp_path):
    proc, base, dd = server
    # a cpinfo with a line that makes `(a+)+$` backtrack for minutes inside one C call that holds the GIL (issue #7)
    lines = build_lines()
    at = lines.index("/var/log/messages") if "/var/log/messages" in lines else len(lines) - 1
    lines.insert(at + 2, "a" * 34 + "!")
    info = tmp_path / "hang.info"
    info.write_text("\n".join(lines) + "\n")
    req = urllib.request.Request(base + "/api/entries?filename=hang.info", data=info.read_bytes(), method="POST")
    eid = json.loads(urllib.request.urlopen(req, timeout=10).read())["id"]
    for _ in range(300):
        if _get(base, f"/api/entries/{eid}")["status"] == "ready":
            break
        time.sleep(0.1)

    def find(nodes):
        for n in nodes:
            if n.get("path", n["name"]).endswith("/var/log/messages") and n["id"] is not None:
                return n["id"]
            r = find(n["children"])
            if r is not None:
                return r
    sid = find(_get(base, f"/api/entries/{eid}/tree"))
    first_child = _children(proc.pid)
    rule = urllib.parse.quote(json.dumps({"section": "x", "regex": "(a+)+$"}))
    hang_path = f"/api/entries/{eid}/sections/{sid}/table?preview_rule={rule}"

    def hang():
        try:
            _get(base, hang_path, 60)
        except Exception:
            pass
    threading.Thread(target=hang, daemon=True).start()

    t0 = time.monotonic()
    incs = []
    while time.monotonic() - t0 < 40:
        try:
            incs = _get(base, "/api/health", 1)["incidents"]
            if incs and incs[0].get("back_at"):
                break
        except OSError:
            pass
        time.sleep(0.3)
    assert incs and incs[0]["back_at"], "the server was not restarted"
    inc = incs[0]
    assert inc["kind"] == "hang" and inc["seconds"] == 3 and inc["down_s"] >= 3
    assert any("/table?preview_rule=" in r["target"] for r in inc["requests"])
    log = (dd / "watchdog.log").read_text()
    assert "stopped responding for 3 s" in log and "_rows_for" in log and "answering again" in log
    assert _children(proc.pid) != first_child            # a new server process
    assert _get(base, f"/api/entries/{eid}")["status"] == "ready"   # and it works

    proc.send_signal(signal.SIGTERM)                     # stopping the supervisor stops the server too
    assert proc.wait(15) == 0


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_server_exits_when_supervisor_is_killed(server):
    proc, base, _ = server
    kids = _children(proc.pid)
    assert kids
    proc.kill()
    proc.wait()
    deadline = time.time() + 10
    while time.time() < deadline and any(Path(f"/proc/{k}").exists() and "Z" not in
                                         Path(f"/proc/{k}/stat").read_text().split()[2] for k in kids):
        time.sleep(0.2)
    assert not any(Path(f"/proc/{k}").exists() and "Z" not in Path(f"/proc/{k}/stat").read_text().split()[2]
                   for k in kids)
