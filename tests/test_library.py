import io
import json
from pathlib import Path

import pytest

from cpinfo_viewer.config import Settings
from cpinfo_viewer.formats import FormatError
from cpinfo_viewer.library import Library
from cpinfo_viewer.rules import xmlio

STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"


@pytest.fixture
def lib(tmp_path):
    rs = xmlio.load_dir(STARTER)
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: rs)
    yield lb
    lb.close()


def _upload(lib, path, **kw):
    with open(path, "rb") as f:
        return lib.add_upload(path.name, f, **kw)


def test_upload_indexes_to_ready(lib, modern_gz):
    e = _upload(lib, modern_gz, nickname="Lab GW", case_number="6-0001234567")
    assert e.status == "indexing"
    e = lib.wait(e.id, 30)
    assert e.status == "ready" and e.progress == 1.0
    assert e.facts["Version"] == "R82" and e.facts["Hostname"] == "synthetic-gw"
    assert e.size_bytes == modern_gz.stat().st_size and e.disk_bytes > e.size_bytes
    d = lib.entry_dir(e.id)
    assert (d / "original.info.gz").read_bytes() == modern_gz.read_bytes()
    assert lib.wait_search(e.id, 30).search_status == "ready"
    assert lib.index(e.id).search("synthetic-gw")


def test_tar_extras_listed(lib, modern_tar_gz):
    e = lib.wait(_upload(lib, modern_tar_gz).id, 30)
    assert e.status == "ready" and e.extras == ["x_migrate_export_out.tgz"]
    assert lib.extra_path(e.id, "x_migrate_export_out.tgz").read_bytes() == b"not a real export"
    with pytest.raises(KeyError):
        lib.extra_path(e.id, "../../library.db")


def test_meta_json_written_and_updated(lib, modern_info):
    e = lib.wait(_upload(lib, modern_info, nickname="a").id, 30)
    lib.update(e.id, case_number="6-0009999999")
    meta = json.loads((lib.entry_dir(e.id) / "meta.json").read_text())
    assert meta["nickname"] == "a" and meta["case_number"] == "6-0009999999" and meta["facts"]["Version"] == "R82"


def test_metadata_update_and_search(lib, modern_info):
    e1 = lib.wait(_upload(lib, modern_info, nickname="Mgmt slow").id, 30)
    e2 = lib.wait(_upload(lib, modern_info, nickname="Other").id, 30)
    lib.update(e1.id, case_number="6-0001234567", note="customer says API hangs")
    assert [e.id for e in lib.list("6-00012")] == [e1.id]
    assert [e.id for e in lib.list("api hangs")] == [e1.id]
    assert {e.id for e in lib.list("synthetic-gw")} == {e1.id, e2.id}  # facts are searchable
    assert [e.id for e in lib.list()] == [e2.id, e1.id]  # newest first
    assert lib.get(e1.id).nickname == "Mgmt slow"


def test_delete_removes_files(lib, modern_info):
    e = lib.wait(_upload(lib, modern_info).id, 30)
    d = lib.entry_dir(e.id)
    lib.delete(e.id)
    assert not d.exists()
    with pytest.raises(KeyError):
        lib.get(e.id)


def test_corrupt_upload_marks_failed(lib, modern_gz, modern_info):
    data = modern_gz.read_bytes()
    bad = lib.add_upload("bad.info.gz", io.BytesIO(data[: len(data) // 2]))
    bad = lib.wait(bad.id, 30)
    assert bad.status == "failed" and "truncated" in bad.error.lower()
    assert lib.original_path(bad.id).exists()
    good = lib.wait(_upload(lib, modern_info).id, 30)
    assert good.status == "ready"


def test_not_cpinfo_marks_failed(lib):
    e = lib.wait(lib.add_upload("x.info", io.BytesIO(b"%PDF-1.4\n" * 50)).id, 30)
    assert e.status == "failed" and "cpinfo" in e.error.lower()


def test_upload_too_large_rejected(tmp_path, modern_info):
    rs = xmlio.load_dir(STARTER)
    lb = Library(Settings(data_dir=tmp_path / "d", max_upload_bytes=100), lambda: rs)
    with pytest.raises(FormatError, match="(?i)too large"):
        _upload(lb, modern_info)
    assert lb.list() == [] and not any((tmp_path / "d" / "cpinfos").iterdir())
    lb.close()


def test_interrupted_indexing_requeued(tmp_path, modern_info):
    rs = xmlio.load_dir(STARTER)
    s = Settings(data_dir=tmp_path / "d")
    lb = Library(s, lambda: rs, start_jobs=False)  # simulate a crash: upload stored, never indexed
    e = _upload(lb, modern_info)
    lb.close()
    lb2 = Library(s, lambda: rs)
    assert lb2.wait(e.id, 30).status == "ready"
    lb2.close()


def test_reindex(lib, modern_info):
    e = lib.wait(_upload(lib, modern_info).id, 30)
    lib.reindex(e.id)
    assert lib.wait(e.id, 30).status == "ready"


def test_search_phase_status(lib, modern_info):
    e = lib.wait(_upload(lib, modern_info).id, 30)
    assert e.status == "ready"
    e = lib.wait_search(e.id, 30)
    assert e.search_status == "ready" and e.search_progress == 1.0
    assert lib.index(e.id).search("synthetic-gw")


def test_search_rebuilt_after_restart(tmp_path, modern_info):
    from cpinfo_viewer.index import search_db_path
    rs = xmlio.load_dir(STARTER)
    s = Settings(data_dir=tmp_path / "d")
    lb = Library(s, lambda: rs)
    e = lb.wait_search(lb.wait(_upload(lb, modern_info).id, 30).id, 30)
    lb.close()
    search_db_path(lb.entry_dir(e.id) / "index.db").unlink()   # simulate a crash mid phase 2
    con = __import__("sqlite3").connect(tmp_path / "d" / "library.db")
    con.execute("update entries set search_status='building', search_progress=0.3 where id=?", (e.id,))
    con.commit(); con.close()
    lb2 = Library(s, lambda: rs)
    assert lb2.wait_search(e.id, 30).search_status == "ready"
    assert lb2.index(e.id).search("synthetic-gw")
    lb2.close()
