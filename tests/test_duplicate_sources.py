"""The same archive attached again in another wrapper (.tar.gz, then .tar): refused when every file is already there;
a host-less source's files that another source already holds are kept once. Made-up content."""
import io
import tarfile
from pathlib import Path

import pytest

from cpinfo_viewer.config import Settings
from cpinfo_viewer.library import DuplicateSource, Library
from cpinfo_viewer.rules import xmlio

STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"
REPORT = {"hcp/index.html": b"<html><body>report</body></html>\n" * 40,
          "hcp/results/sample.js": b'var dynamicContentDict = {"uid": "x"};\n' * 200,
          "hcp/css/app.css": b"body { color: #123; }\n" * 300}


def _tar(path: Path, mode: str, files: dict[str, bytes]) -> Path:
    with tarfile.open(path, mode) as tf:
        for name, data in files.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return path


@pytest.fixture
def lib(tmp_path):
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: xmlio.load_dir(STARTER))
    yield lb
    lb.close()


def _entry(lib, modern_info):
    with open(modern_info, "rb") as f:
        e = lib.wait(lib.add_upload(modern_info.name, f).id, 60)
    assert e.status == "ready", e.error
    return e


def test_the_same_archive_in_another_wrapper_is_refused(lib, tmp_path, modern_info):
    e = _entry(lib, modern_info)
    lib.attach(e.id, "hcp_report_x.tar.gz", _tar(tmp_path / "hcp_report_x.tar.gz", "w:gz", REPORT))
    e = lib.wait(e.id, 60)
    with pytest.raises(DuplicateSource, match="already attached as source 1"):
        lib.attach(e.id, "hcp_report_x.tar", _tar(tmp_path / "hcp_report_x.tar", "w", REPORT))
    e = lib.wait(e.id, 60)
    assert [a["n"] for a in e.attachments] == [1]                  # nothing stored for the refused one


def test_a_hostless_source_overlapping_another_counts_its_copies_as_dupes(lib, tmp_path, modern_info):
    e = _entry(lib, modern_info)
    lib.attach(e.id, "a.tar.gz", _tar(tmp_path / "a.tar.gz", "w:gz", REPORT))
    e = lib.wait(e.id, 60)
    more = dict(REPORT, **{"hcp/results/extra.txt": b"only in the second one\n" * 50})
    lib.attach(e.id, "b.tar", _tar(tmp_path / "b.tar", "w", more))
    e = lib.wait(e.id, 60)
    names = [s.name for s in lib.index(e.id).sections()]
    assert sum(n.endswith("results/sample.js") for n in names) == 1, names
    assert any(n.endswith("results/extra.txt") for n in names)


def test_the_api_answers_409(tmp_path, modern_info):
    from fastapi.testclient import TestClient
    from cpinfo_viewer.app import create_app
    app = create_app(Settings(data_dir=tmp_path / "data"))
    with TestClient(app) as c:
        e = c.post("/api/entries", params={"filename": modern_info.name}, content=modern_info.read_bytes()).json()
        c.app.state.library.wait(e["id"], 60)
        body = _tar(tmp_path / "r.tar.gz", "w:gz", REPORT).read_bytes()
        assert c.post(f"/api/entries/{e['id']}/attachments", params={"filename": "r.tar.gz"}, content=body).status_code == 201
        c.app.state.library.wait(e["id"], 60)
        body2 = _tar(tmp_path / "r.tar", "w", REPORT).read_bytes()
        r = c.post(f"/api/entries/{e['id']}/attachments", params={"filename": "r.tar"}, content=body2)
        assert r.status_code == 409 and "already attached as source 1" in r.json()["error"]
