"""The hidden dev page: off unless CPV_DEV_PAGE is set; counts, never addresses or ids."""
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cpinfo_viewer import devstats
from cpinfo_viewer.app import create_app
from cpinfo_viewer.config import Settings


def _client(tmp_path, dev: bool):
    return TestClient(create_app(Settings(data_dir=tmp_path / "data", defaults_dir=None, dev_page=dev)))


def _upload(c, path: Path, name: str | None = None):
    r = c.post("/api/entries", params={"filename": name or path.name}, content=path.read_bytes())
    assert r.status_code == 201, r.text
    eid = r.json()["id"]
    for _ in range(600):
        e = c.get(f"/api/entries/{eid}").json()
        if e["status"] == "failed" or (e["status"] == "ready" and e["search_status"] in ("ready", "failed", "n/a")):
            return e
        time.sleep(0.05)
    raise AssertionError("indexing timed out")


def test_off_by_default_404_no_link_nothing_recorded(tmp_path, modern_gz):
    with _client(tmp_path, False) as c:
        assert c.get("/api/dev/stats").status_code == 404
        assert c.post("/api/dev/beat", json={"tab": "a" * 16}).status_code == 404
        assert not c.get("/api/health").json().get("dev")
        _upload(c, modern_gz)
    assert not (tmp_path / "data" / devstats.FILE).exists()


def test_open_tabs_are_counted_by_heartbeat(tmp_path, monkeypatch):
    with _client(tmp_path, True) as c:
        assert c.get("/api/health").json()["dev"] is True
        for tab in ("tab-one-1234567", "tab-two-1234567", "tab-one-1234567"):
            assert c.post("/api/dev/beat", json={"tab": tab}).status_code == 204
        s = c.get("/api/dev/stats").json()
        assert s["browsers"]["open"] == 2
        now = time.time()
        monkeypatch.setattr(devstats.time, "time", lambda: now + devstats.TAB_WINDOW_S + 1)
        assert c.get("/api/dev/stats").json()["browsers"]["open"] == 0
        assert "tab-one" not in json.dumps(c.get("/api/dev/stats").json())


def test_added_today_counts_archives_and_single_files_and_kinds(tmp_path, modern_gz):
    log = tmp_path / "messages.log"
    log.write_text("Dec 23 10:00:00 gw kernel: hello\n" * 20)
    with _client(tmp_path, True) as c:
        _upload(c, modern_gz)
        _upload(c, log)
        s = c.get("/api/dev/stats").json()
    today = s["uploads"]["today"]
    assert today["archives"] == 1 and today["files"] == 1
    assert today["kinds"].get("cpinfo") == 1 and today["kinds"].get("Log collection (generic)") == 1
    assert today["generic"] == 1 and today["bytes"] == modern_gz.stat().st_size + log.stat().st_size


def test_failures_keep_their_reason(tmp_path):
    bad = tmp_path / "x.tar"
    bad.write_bytes(b"\0" * 4096)
    with _client(tmp_path, True) as c:
        _upload(c, bad)
        s = c.get("/api/dev/stats").json()
    assert s["uploads"]["today"]["failures"] >= 1
    assert any(f["reason"] for f in s["uploads"]["recent_failures"])


def test_requests_searches_and_views_are_timed(tmp_path, modern_gz):
    with _client(tmp_path, True) as c:
        e = _upload(c, modern_gz)
        c.get(f"/api/entries/{e['id']}/tree")
        for mode in ("word", "contains", "regex"):
            assert c.get(f"/api/entries/{e['id']}/search", params={"q": "synthetic", "mode": mode}).status_code == 200
        assert c.get("/api/entries/nope").status_code == 404
        s = c.get("/api/dev/stats").json()
    assert {"word", "contains", "regex"} <= set(s["search"]["modes"])
    assert s["search"]["modes"]["word"]["n"] == 1 and s["search"]["modes"]["word"]["p50_ms"] is not None
    assert any(r["route"] == "/api/entries/{eid}" and r["4xx"] >= 1 for r in s["requests"]["routes"])
    assert not any(r["route"].startswith("/api/dev/") for r in s["requests"]["routes"])
    assert s["use"].get("Viewer (cpinfo opened)") == 1
    assert sum(m["n"] for m in s["requests"]["per_minute"]) >= 5


def test_space_breakdown_and_resources(tmp_path, modern_gz):
    with _client(tmp_path, True) as c:
        _upload(c, modern_gz)
        s = c.get("/api/dev/stats").json()
    parts = {p["part"]: p["bytes"] for p in s["space"]["parts"]}
    assert parts["Uploads"] == modern_gz.stat().st_size and parts["Section store"] > 0 and parts["Word index"] > 0
    assert s["space"]["disk"]["free"] > 0 and len(s["space"]["largest"]) == 1
    assert s["resources"]["uptime_s"] >= 0 and s["resources"]["version"]
    assert "hit_rate" in s["resources"]["cache"]


def test_today_survives_a_restart(tmp_path, modern_gz):
    with _client(tmp_path, True) as c:
        _upload(c, modern_gz)
    with _client(tmp_path, True) as c:
        s = c.get("/api/dev/stats").json()
    assert s["uploads"]["today"]["archives"] == 1
    assert s["uploads"]["days"][-1]["archives"] == 1
