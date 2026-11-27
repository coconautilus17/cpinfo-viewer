import os

import pytest

from cpinfo_viewer import storage


def test_writable_data_folder_reports_no_problems(tmp_path):
    assert storage.check(tmp_path / "data") == []
    assert (tmp_path / "data" / "tmp").is_dir()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_unwritable_subfolder_is_named_with_a_fix(tmp_path):
    d = tmp_path / "data"
    storage.check(d)
    (d / "cpinfos").chmod(0o555)
    try:
        problems = storage.check(d)
        assert len(problems) == 1
        msg = problems[0]
        assert str(d / "cpinfos") in msg and "chown" in msg and str(os.getuid()) in msg
    finally:
        (d / "cpinfos").chmod(0o755)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_upload_into_unwritable_folder_explains_itself(tmp_path):
    from fastapi.testclient import TestClient

    from cpinfo_viewer.app import create_app
    from cpinfo_viewer.config import Settings
    d = tmp_path / "data"
    with TestClient(create_app(Settings(data_dir=d, defaults_dir=None))) as c:
        assert c.get("/api/health").json()["storage"] == []
        (d / "tmp").chmod(0o555)
        try:
            assert c.get("/api/health").json()["storage"]           # the banner's source
            r = c.post("/api/entries", params={"filename": "x.info"}, content=b"hello")
            assert r.status_code == 403
            err = r.json()["error"]
            assert "cannot write" in err and str(d / "tmp") in err and "chown" in err
        finally:
            (d / "tmp").chmod(0o755)
