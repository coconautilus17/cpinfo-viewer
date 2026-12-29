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


def _stats(c):
    r = c.get("/api/dev/stats")
    assert r.status_code == 200, r.text
    return r.json()


def test_open_tabs_are_counted_by_heartbeat(tmp_path, monkeypatch):
    with _client(tmp_path, True) as c:
        assert c.get("/api/health").json()["dev"] is True
        for tab in ("tab-one-1234567", "tab-two-1234567", "tab-one-1234567"):
            assert c.post("/api/dev/beat", json={"tab": tab}).status_code == 204
        assert _stats(c)["browsers"] == 2
        now = time.time()
        monkeypatch.setattr(devstats.time, "time", lambda: now + devstats.TAB_WINDOW_S + 1)
        s = _stats(c)
        assert s["browsers"] == 0 and "tab-one" not in json.dumps(s)


def test_received_and_added_count_apart(tmp_path, modern_gz):
    log, bad = tmp_path / "messages.log", tmp_path / "x.tar"
    log.write_text("Dec 23 10:00:00 gw kernel: hello\n" * 20)
    bad.write_bytes(b"\0" * 4096)
    with _client(tmp_path, True) as c:
        for p in (modern_gz, log, bad):
            _upload(c, p)
        s = _stats(c)
        day = s["days"][-1]
    assert (day["archives"], day["files"], day["received"]) == (2, 1, 3)
    assert (day["added"], day["failed"], day["generic"]) == (2, 1, 1)
    assert day["bytes"] == sum(p.stat().st_size for p in (modern_gz, log, bad))
    assert [p["what"] for p in s["problems"]] == ["index"] and s["problems"][0]["reason"]


def test_a_failed_reindex_is_a_problem_but_not_a_failed_upload(tmp_path, modern_gz):
    with _client(tmp_path, True) as c:
        e = _upload(c, modern_gz)
        devstats.current.on_action("index", e["id"], {}, "broken")
        s = _stats(c)
    assert s["days"][-1]["failed"] == 0 and s["problems"][0]["what"] == "re-index"


def test_searches_are_timed_and_server_errors_kept(tmp_path, modern_gz):
    with _client(tmp_path, True) as c:
        e = _upload(c, modern_gz)
        for mode in ("word", "contains", "regex"):
            assert c.get(f"/api/entries/{e['id']}/search", params={"q": "synthetic", "mode": mode}).status_code == 200
        assert c.get("/api/entries/nope").status_code == 404
        s = _stats(c)
        assert s["search"]["n"] == 3 and s["search"]["p50_ms"] is not None and s["search"]["cut"] == 0
        assert s["problems"] == []
        devstats.current.server_error("/api/entries/{eid}", "GET", 500)
        assert _stats(c)["problems"][0]["what"] == "GET /api/entries/{eid}"


def test_space_by_part_and_what_uploads_cost(tmp_path, modern_gz, monkeypatch):
    monkeypatch.setattr(devstats.capacity, "SMALLEST", 1)
    with _client(tmp_path, True) as c:
        for _ in range(3):
            _upload(c, modern_gz)
        for _ in range(100):              # the size line follows the entry's last status change
            if sum(map(len, devstats.current._peaks.values())) == 3:
                break
            time.sleep(0.05)
        s = _stats(c)
    sp = s["space"]
    parts = {p["part"]: p["bytes"] for p in sp["parts"]}
    assert parts["Uploads"] == 3 * modern_gz.stat().st_size and parts["Section store"] > 0 and parts["Word index"] > 0
    assert sum(parts.values()) == sp["total"] and len(sp["largest"]) == 3 and s["disk"]["free"] > 0
    k = next(x for x in sp["capacity"]["kinds"] if x["n"] == 3)
    assert k["ready_measured"] and k["peak_measured"] and k["peak"] >= k["ready"] > 1
    assert sp["capacity"]["entries"] == 3 and sp["capacity"]["entry_bytes"] > 0 and sp["capacity"]["jobs"] == 2


def test_history_and_problems_survive_a_restart(tmp_path, modern_gz):
    bad = tmp_path / "x.tar"
    bad.write_bytes(b"\0" * 4096)
    with _client(tmp_path, True) as c:
        _upload(c, modern_gz)
        _upload(c, bad)
        size = _stats(c)["space"]["total"]
    with _client(tmp_path, True) as c:
        days = devstats.current._days
        assert list(devstats.current._problems)[0]["what"] == "index"
        assert list(days.values())[-1]["disk_bytes"] == size
        assert _stats(c)["days"][-1]["archives"] == 2


def test_days_from_before_added_was_counted(tmp_path):
    (tmp_path / "data").mkdir()
    from datetime import date
    (tmp_path / "data" / devstats.FILE).write_text(json.dumps(
        {"days": {date.today().isoformat(): {"archives": 4, "files": 2, "failures": 1, "bytes": 5}}}))
    with _client(tmp_path, True) as c:
        assert _stats(c)["days"][-1]["added"] == 5
