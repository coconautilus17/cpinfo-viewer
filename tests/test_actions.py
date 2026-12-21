"""Action log: library actions are written to <data>/actions.log, failures with their reason; debug mode adds the
file name, the exception's place and a traceback (in the log and in API error answers)."""
import time

import pytest
from fastapi.testclient import TestClient

from cpinfo_viewer.app import create_app
from cpinfo_viewer.config import Settings

NAME = "secret-host_cpinfo.info"


@pytest.fixture
def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path / "data", defaults_dir=None))
    with TestClient(app) as c:
        yield c


def _settle(client, eid):
    for _ in range(400):
        e = client.get(f"/api/entries/{eid}").json()
        if e["status"] != "indexing":
            return e
        time.sleep(0.05)
    raise AssertionError("indexing timed out")


def _log(client):
    r = client.get("/api/actions")
    assert r.status_code == 200
    return "\n".join(r.json()["lines"])


def _bad_upload(client):
    r = client.post("/api/entries", params={"filename": NAME}, content=b"%PDF-1.4\n\x00\x01" * 100)
    assert r.status_code == 201, r.text
    return _settle(client, r.json()["id"])


def test_failed_index_is_logged_with_its_reason_and_no_file_name(client):
    e = _bad_upload(client)
    assert e["status"] == "failed"
    text = _log(client)
    assert f"upload    {e['id']}" in text
    assert f"index     {e['id']} FAILED" in text
    assert e["error"] in text
    assert NAME not in text and "Traceback" not in text


def test_successful_actions_are_logged(client):
    e = _bad_upload(client)
    client.post(f"/api/entries/{e['id']}/reindex")
    _settle(client, e["id"])
    assert client.delete(f"/api/entries/{e['id']}").status_code == 204
    text = _log(client)
    assert f"reindex   {e['id']}" in text
    assert f"delete    {e['id']}" in text


def test_refused_attach_is_logged(client):
    e = _bad_upload(client)
    r = client.post(f"/api/entries/{e['id']}/attachments", params={"filename": "x.tar"}, content=b"abc")
    assert r.status_code == 409
    assert "debug" not in r.json()
    assert f"attach    {e['id']} FAILED" in _log(client)


def test_debug_mode_makes_failures_verbose(client):
    assert client.get("/api/actions").json()["debug"] is False
    assert client.put("/api/actions/debug", json={"on": True}).json()["debug"] is True
    e = _bad_upload(client)
    assert " at " in e["error"] and ".py:" in e["error"]
    text = _log(client)
    assert NAME in text and "Traceback" in text
    assert "WARNING Traceback" not in text   # the traceback belongs to its FAILED line, not a line of its own
    r = client.post(f"/api/entries/{e['id']}/attachments", params={"filename": "x.tar"}, content=b"abc")
    assert "Traceback" in r.json()["debug"]
    client.put("/api/actions/debug", json={"on": False})
    assert client.get("/api/actions").json()["debug"] is False


def test_debug_mode_survives_a_restart(tmp_path):
    s = Settings(data_dir=tmp_path / "data", defaults_dir=None)
    with TestClient(create_app(s)) as c:
        c.put("/api/actions/debug", json={"on": True})
    with TestClient(create_app(s)) as c:
        assert c.get("/api/actions").json()["debug"] is True
