import io
import time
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
    with lib.open_extra(e.id, "x_migrate_export_out.tgz") as (f, size):
        assert f.read() == b"not a real export" and size == 17
    with pytest.raises(KeyError):
        lib.open_extra(e.id, "../../library.db").__enter__()


def _cpv_sqlite(path):
    import sqlite3
    con = sqlite3.connect(path)
    con.executescript("create table VALID(Timestamp integer primary key); insert into VALID values (1);"
                      "create table cpview_ref_table(seq integer primary key, val text)")
    con.close()
    return path.read_bytes()


def _bundle_of(path, members):
    import tarfile
    with tarfile.open(path, "w:gz") as tf:
        for name, data in members:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return path


def test_extras_are_not_kept_twice(lib, modern_info, tmp_path):
    """The upload holds every extra: none is kept beside it, except a packed CPView database until its charts are
    opened; then the unpacked one stays and the packed one goes. All of them can still be downloaded."""
    import gzip
    db = _cpv_sqlite(tmp_path / "x.db")
    gz = gzip.compress(db)
    t = _bundle_of(tmp_path / "gw.info.tar.gz", [("gw.info", modern_info.read_bytes()), ("log/cpm.elg.1", b"x" * 5000),
                                                 ("gw.CPViewDB.dat.gz", gz)])
    e = lib.wait_search(_upload(lib, t).id, 30)
    d = lib.entry_dir(e.id)
    assert e.extras == ["cpm.elg.1", "gw.CPViewDB.dat.gz"] and e.cpview == ["gw.CPViewDB.dat.gz"]
    assert [p.name for p in (d / "extras").iterdir()] == ["gw.CPViewDB.dat.gz"]
    out = lib.cpview_db(e.id, "gw.CPViewDB.dat.gz")
    assert out.read_bytes() == db and not any((d / "extras").iterdir())
    assert lib.cpview_db(e.id, "gw.CPViewDB.dat.gz") == out
    for name, data in (("cpm.elg.1", b"x" * 5000), ("gw.CPViewDB.dat.gz", gz)):
        with lib.open_extra(e.id, name) as (f, size):
            assert f.read() == data and size == len(data)
    assert lib.get(e.id).disk_bytes == lib._disk(d)
    out.unlink()                                      # lost both copies: unpacked from the upload again
    assert lib.cpview_db(e.id, "gw.CPViewDB.dat.gz").read_bytes() == db
    lib.reindex(e.id)
    lib.wait_search(e.id, 30)
    assert lib.cpview_db(e.id, "gw.CPViewDB.dat.gz").read_bytes() == db


@pytest.mark.parametrize("packed", [False, True])
def test_cpview_upload_is_not_copied(lib, tmp_path, packed):
    import gzip
    db = _cpv_sqlite(tmp_path / "x.db")
    p = tmp_path / ("gw.CPViewDB.dat" + (".gz" if packed else ""))
    p.write_bytes(gzip.compress(db) if packed else db)
    e = lib.wait(_upload(lib, p).id, 30)
    d = lib.entry_dir(e.id)
    assert e.kind == "cpview" and not (d / "extras").exists()
    out = lib.cpview_db(e.id, p.name)
    assert out.read_bytes() == db and (out == lib.original_path(e.id)) == (not packed)
    with lib.open_extra(e.id, p.name) as (f, _):
        assert f.read() == p.read_bytes()


def test_log_collection_leaves_no_copies(lib, tmp_path):
    t = _bundle_of(tmp_path / "logs.tgz", [("var/log/messages", b"Jan  1 10:00:00 2026 gw kernel: up\n" * 50)])
    e = lib.wait_search(_upload(lib, t).id, 30)
    d = lib.entry_dir(e.id)
    assert e.kind == "collection" and e.status == "ready"
    assert not [p for p in d.rglob("messages")]


def test_tidy_older_entries(tmp_path, modern_info):
    """An entry indexed by an earlier version kept every extra (and a collection's, listed nowhere): the next start
    removes the unlisted ones and those the upload holds, byte for byte; a listed one that differs stays."""
    import gzip
    rs = xmlio.load_dir(STARTER)
    s = Settings(data_dir=tmp_path / "data")
    lb = Library(s, lambda: rs)
    db = _cpv_sqlite(tmp_path / "x.db")
    t = _bundle_of(tmp_path / "gw.info.tar.gz", [("gw.info", modern_info.read_bytes()), ("log/cpm.elg.1", b"x" * 5000),
                                                 ("other.elg", b"y" * 5000), ("gw.CPViewDB.dat.gz", gzip.compress(db))])
    e = lb.wait_search(_upload(lb, t).id, 30)
    d = lb.entry_dir(e.id)
    lb.cpview_db(e.id, "gw.CPViewDB.dat.gz")
    lb.close()
    (d / "extras.json").unlink()                                   # as the earlier version left it
    (d / "extras").mkdir(exist_ok=True)
    (d / "extras" / "cpm.elg.1").write_bytes(b"x" * 5000)
    (d / "extras" / "other.elg").write_bytes(b"changed!!!" * 500)  # not what the upload holds
    (d / "extras" / "gw.CPViewDB.dat.gz").write_bytes(gzip.compress(db))
    (d / "extras" / "left.log").write_bytes(b"z" * 100)            # listed nowhere
    lb = Library(s, lambda: rs)
    try:
        lb.wait_tidy(30)
        assert sorted(p.name for p in (d / "extras").iterdir()) == ["other.elg"]
        assert lb.cpview_db(e.id, "gw.CPViewDB.dat.gz").read_bytes() == db
        for name, data in (("cpm.elg.1", b"x" * 5000), ("other.elg", b"changed!!!" * 500)):
            with lb.open_extra(e.id, name) as (f, _):
                assert f.read() == data
        assert lb.get(e.id).disk_bytes == lb._disk(d)
    finally:
        lb.close()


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
    e = lib.wait(lib.add_upload("x.info", io.BytesIO(b"%PDF-1.4\n\x00\x01" * 50)).id, 30)   # binary: no logs either
    assert e.status == "failed" and "cpinfo" in e.error.lower()


def test_log_collection_without_cpinfo_is_a_collection_entry(lib, tmp_path):
    from tests.fixtures import archives as A
    p = A.da_logs(tmp_path)
    with open(p, "rb") as f:
        e = lib.wait(lib.add_upload(p.name, f).id, 30)
    assert e.status == "ready", e.error
    assert e.kind == "collection" and e.facts["Type"] == "CPUSE Deployment Agent logs (Gateway)"
    assert e.facts["Hostname"] == "gw-test-1" and e.facts["Jumbo take"] == "99"
    names = [s.name for s in lib.index(e.id).sections()]
    assert "/opt/CPInstLog/DeploymentAgent.log" in names           # source 0's host is the entry's: real paths
    assert [(a["kind"], a["n"]) for a in e.attachments] == [("da_logs", 0)]
    with pytest.raises(ValueError):
        lib.detach(e.id, 0)
    # more logs added to it; a second host goes under /hosts/<host>/
    q = A.api_data(tmp_path, host="mgmt-test-1")
    lib.attach(e.id, q.name, q)
    e = lib.wait(e.id, 30)
    assert [(a["kind"], a["n"]) for a in e.attachments] == [("da_logs", 0), ("api_data", 1)]
    assert "/hosts/mgmt-test-1/opt/CPsuite-R82/fw1/log/fwm.elg" in [s.name for s in lib.index(e.id).sections()]
    assert e.facts["Sources"] == "2: da_logs, api_data"
    lib.detach(e.id, 1)
    e = lib.wait(e.id, 30)
    assert [a["n"] for a in e.attachments] == [0]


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


# ---------- optional full index ----------
def test_full_index_build_and_remove(lib, modern_info):
    from cpinfo_viewer.index import full_db_path
    e = lib.wait_search(lib.wait(_upload(lib, modern_info).id, 30).id, 30)
    assert e.full_status == "" and not lib.index(e.id).full_ready()
    plain = lib.index(e.id).search("licyser", mode="contains")
    assert lib.build_full_index(e.id).full_status == "building"
    e2 = lib.wait_full(e.id, 30)
    assert e2.full_status == "ready" and e2.full_progress == 1.0
    assert e2.full_bytes > 0 and e2.disk_bytes >= e.disk_bytes + e2.full_bytes
    assert lib.build_full_index(e.id).full_status == "ready"          # asking again changes nothing
    idx = lib.index(e.id)
    assert idx.full_ready() and idx.search("licyser", mode="contains") == plain
    e3 = lib.remove_full_index(e.id)
    assert e3.full_status == "" and e3.full_bytes == 0 and e3.disk_bytes == e.disk_bytes
    assert not full_db_path(lib.entry_dir(e.id) / "index.db").exists()
    assert not lib.index(e.id).full_ready() and lib.index(e.id).search("licyser", mode="contains") == plain


def test_full_index_asked_while_search_builds(lib, modern_info):
    e = lib.wait(_upload(lib, modern_info).id, 30)
    lib.build_full_index(e.id)                      # search index may still be building: it follows it
    assert lib.wait_full(lib.wait_search(e.id, 30).id, 30).full_status == "ready"


def test_full_index_rebuilt_after_reindex(lib, modern_info):
    e = lib.wait_search(lib.wait(_upload(lib, modern_info).id, 30).id, 30)
    lib.build_full_index(e.id)
    lib.wait_full(e.id, 30)
    lib.reindex(e.id)
    e = lib.wait_full(lib.wait_search(lib.wait(e.id, 30).id, 30).id, 30)
    assert e.full_status == "ready" and lib.index(e.id).full_ready()


def test_full_index_refused_when_not_possible(lib, modern_info):
    from cpinfo_viewer.library import NotReady
    e = lib.wait_search(lib.wait(_upload(lib, modern_info).id, 30).id, 30)
    with lib._lock:
        cur = lib.get(e.id); cur.full_status = "building"; lib._save(cur)
    with pytest.raises(NotReady):
        lib.remove_full_index(e.id)                 # not while it is being built


def test_full_index_resumed_after_restart(tmp_path, modern_info):
    rs = xmlio.load_dir(STARTER)
    s = Settings(data_dir=tmp_path / "d")
    lb = Library(s, lambda: rs)
    e = lb.wait_search(lb.wait(_upload(lb, modern_info).id, 30).id, 30)
    lb.close()
    con = __import__("sqlite3").connect(tmp_path / "d" / "library.db")
    con.execute("update entries set full_status='building', full_progress=0.4 where id=?", (e.id,))
    con.commit(); con.close()
    lb2 = Library(s, lambda: rs)
    assert lb2.wait_full(e.id, 30).full_status == "ready" and lb2.index(e.id).full_ready()
    lb2.close()


# ---------- retention ----------
def _age(lib, entry_id, days):
    """Pretend an entry was added `days` ago."""
    from datetime import datetime, timedelta, timezone
    when = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="microseconds")
    with lib._lock:      # the search jobs of the same entries write through this connection too
        lib._con.execute("update entries set uploaded_at=? where id=?", (when, entry_id))
        lib._con.commit()


def test_retention_default_is_15_days():
    assert Settings(data_dir=Path("x")).retention_days == 15


def test_retention_deletes_old_entries_but_not_kept_or_recent(tmp_path, modern_info):
    rs = xmlio.load_dir(STARTER)
    lib = Library(Settings(data_dir=tmp_path / "data", retention_days=15), lambda: rs)
    try:
        old, kept, recent = (lib.wait(_upload(lib, modern_info, nickname=n).id, 30) for n in ("old", "kept", "recent"))
        lib.update(kept.id, keep=True)
        _age(lib, old.id, 16)
        _age(lib, kept.id, 40)
        _age(lib, recent.id, 14)
        assert lib.purge_expired() == [old.id]
        assert not lib.entry_dir(old.id).exists()
        assert {e.nickname for e in lib.list()} == {"kept", "recent"}
        assert lib.get(kept.id).keep is True and lib.get(kept.id).expires_at is None
        exp = lib.get(recent.id).expires_at
        assert exp and exp > lib.get(recent.id).uploaded_at          # 15 days after it was added
    finally:
        lib.close()


def test_retention_zero_keeps_everything(tmp_path, modern_info):
    rs = xmlio.load_dir(STARTER)
    lib = Library(Settings(data_dir=tmp_path / "data", retention_days=0), lambda: rs)
    try:
        e = lib.wait(_upload(lib, modern_info).id, 30)
        _age(lib, e.id, 400)
        assert lib.purge_expired() == [] and lib.get(e.id).expires_at is None
    finally:
        lib.close()


def test_retention_never_deletes_while_indexing(tmp_path, modern_info):
    rs = xmlio.load_dir(STARTER)
    lib = Library(Settings(data_dir=tmp_path / "data", retention_days=1), lambda: rs)
    try:
        e = lib.wait(_upload(lib, modern_info).id, 30)
        _age(lib, e.id, 5)
        with lib._lock:
            lib._con.execute("update entries set status='indexing' where id=?", (e.id,))
            lib._con.commit()
        assert lib.purge_expired() == []
    finally:
        lib.close()


def test_retention_from_env(monkeypatch):
    monkeypatch.setenv("CPV_RETENTION_DAYS", "30")
    assert Settings.from_env().retention_days == 30


def test_index_job_appends_domain_files(lib, modern_gz, tmp_path):
    # the MDS collection script's tar: nested cpinfo plus domains.tgz with each domain's files
    dom = io.BytesIO()
    import tarfile
    with tarfile.open(fileobj=dom, mode="w:gz") as tf:
        data = b"DOMAIN_CPD_MARKER started\n"
        ti = tarfile.TarInfo("opt/CPmds-R82/customers/D1/CPshrd-R82/log/cpd.elg")
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    t = tmp_path / "lab-mds_mds_20261207_2229.tar"
    with tarfile.open(t, "w") as tf:
        for name, data in (("x/lab-mds.info.gz", modern_gz.read_bytes()), ("x/domains.tgz", dom.getvalue())):
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    e = lib.wait(_upload(lib, t).id, 30)
    assert e.status == "ready", e.error
    names = [s.name for s in lib.index(e.id).sections()]
    assert "/opt/CPmds-R82/customers/D1/CPshrd-R82/log/cpd.elg" in names
    assert lib.wait_search(e.id, 30).search_status == "ready"
    assert lib.index(e.id).search("DOMAIN_CPD_MARKER")
    lib.reindex(e.id)                       # the domain files survive a re-index (rebuilt from attached/)
    assert lib.wait(e.id, 30).status == "ready"
    assert "/opt/CPmds-R82/customers/D1/CPshrd-R82/log/cpd.elg" in [s.name for s in lib.index(e.id).sections()]


def test_attach_while_indexing_409(tmp_path, modern_gz):
    from cpinfo_viewer.library import NotReady
    rs = xmlio.load_dir(STARTER)
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: rs, start_jobs=False)   # stays "indexing"
    try:
        e = _upload(lb, modern_gz)
        arc = tmp_path / "AllSmartEvent.out.tgz"
        arc.write_bytes(b"irrelevant")
        with pytest.raises(NotReady):
            lb.attach(e.id, arc.name, arc)
    finally:
        lb.close()


def test_second_attachment_numbered(lib, modern_gz, tmp_path):
    import tarfile
    e = lib.wait(_upload(lib, modern_gz).id, 30)
    for i in (1, 2):
        arc = tmp_path / f"sme{i}.tgz"
        with tarfile.open(arc, "w:gz") as tf:
            data = f"RFL {i}\n".encode()
            ti = tarfile.TarInfo("opt/CPrt-R82/log/RFL.log")
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        lib.attach(e.id, arc.name, arc)
        e = lib.wait(e.id, 30)
    names = [s.name for s in lib.index(e.id).sections()]
    assert "/SmartEventCollectLogs/opt/CPrt-R82/log/RFL.log" in names
    assert "/SmartEventCollectLogs/2/opt/CPrt-R82/log/RFL.log" in names
    assert [a["n"] for a in e.attachments] == [1, 2]


def test_attach_several_then_one_reindex(lib, modern_gz, tmp_path):
    from tests.fixtures import archives as A
    e = lib.wait(_upload(lib, modern_gz).id, 30)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    p1, p2 = A.da_logs(a), A.vsec_controller(b)
    lib.attach(e.id, p1.name, p1, reindex=False)          # stored only: the entry stays ready, unchanged
    assert lib.get(e.id).status == "ready" and lib.get(e.id).attachments == []
    lib.attach(e.id, p2.name, p2)                           # the last one re-indexes, with both
    e = lib.wait(e.id, 30)
    assert [(x["kind"], x["n"]) for x in e.attachments] == [("da_logs", 1), ("vsec_controller", 2)]


def _up(lib, p, case="", nick=""):
    with open(p, "rb") as f:
        return lib.add_upload(p.name, f, case_number=case, nickname=nick)


def test_logs_with_a_case_number_join_that_case_entry(lib, modern_gz, tmp_path):
    from tests.fixtures import archives as A
    cp = _up(lib, modern_gz, case="6-0001")
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    j1 = _up(lib, A.da_logs(a), case=" 6-0001 ")            # same case (spaces ignored), cpinfo still indexing
    j2 = _up(lib, A.vsec_controller(b), case="6-0001")
    assert j1.id == cp.id and j2.id == cp.id                 # no new entries: they joined the cpinfo
    e = lib.wait(cp.id, 30)
    for _ in range(60):                                      # it re-indexes once more for the joined logs
        e = lib.wait(cp.id, 30)
        if len(e.attachments) == 2:
            break
        time.sleep(0.1)
    assert e.kind == "cpinfo" and [(x["kind"], x["n"]) for x in e.attachments] == [("da_logs", 1), ("vsec_controller", 2)]
    assert len(lib.list()) == 1


def test_case_bundling_never_merges_cpinfos_and_needs_a_case(lib, modern_gz, tmp_path):
    from tests.fixtures import archives as A
    a = _up(lib, modern_gz, case="6-0002")
    b = _up(lib, modern_gz, case="6-0002")                    # a second cpinfo of the case stays its own entry
    c = _up(lib, A.da_logs(tmp_path))                         # no case number: its own Logs only entry
    assert len({a.id, b.id, c.id}) == 3


def test_logs_batch_with_a_new_case_makes_one_entry(lib, tmp_path):
    from tests.fixtures import archives as A
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    first = _up(lib, A.da_logs(a), case="6-0003")
    second = _up(lib, A.api_data(b), case="6-0003")
    assert second.id == first.id
    for _ in range(100):
        e = lib.wait(first.id, 30)
        if len(e.attachments) == 2:
            break
        time.sleep(0.1)
    assert e.kind == "collection" and [(x["kind"], x["n"]) for x in e.attachments] == [("da_logs", 0), ("api_data", 1)]


def test_case_bundling_prefers_the_entry_of_the_same_host(lib, tmp_path):
    from tests.fixtures import archives as A
    dirs = [tmp_path / str(i) for i in range(3)]
    for d in dirs:
        d.mkdir()
    gw = lib.wait(_up(lib, A.da_logs(dirs[0], host="gw-x"), case="6-0004").id, 30)
    mg = lib.wait(_up(lib, A.sho_debug(dirs[1], host="mgmt-x"), case="6-0005").id, 30)
    lib.update(mg.id, case_number="6-0004")                   # two entries in the case now
    j = _up(lib, A.api_data(dirs[2], host="mgmt-x"), case="6-0004")
    assert j.id == mg.id


def test_index_reports_named_stages_in_order(lib, modern_gz, monkeypatch):
    # the bar says what it is doing: stages in order, overall progress never goes back, ready at 100%
    seen = []
    real = lib._set_progress

    def spy(entry_id, p, stage=None):
        seen.append((stage, p))
        real(entry_id, p, stage)

    monkeypatch.setattr(lib, "_set_progress", spy)
    e = lib.wait(_upload(lib, modern_gz).id, 30)
    stages = [s for s, _ in seen if s]
    order = ["Unpacking", "Adding logs", "Reading sections", "Reading facts", "Reading history"]   # "Adding logs" only when there are any
    assert stages[0] == "Unpacking" and {"Reading sections", "Reading facts", "Reading history"} <= set(stages)
    assert stages == sorted(stages, key=order.index)
    ps = [p for _, p in seen]
    assert ps == sorted(ps) and ps[-1] <= 1.0
    assert e.status == "ready" and e.stage == ""


def test_unpacking_reports_progress_by_bytes(tmp_path, modern_gz):
    from cpinfo_viewer.formats import materialize
    big = tmp_path / "big.info.gz"
    import gzip
    import os
    big.write_bytes(gzip.compress(gzip.decompress(modern_gz.read_bytes()) + os.urandom(2_000_000).hex().encode(), 1))
    seen = []
    materialize(big, tmp_path / "e", Settings(data_dir=tmp_path), progress=seen.append)
    assert len(seen) >= 2 and seen == sorted(seen) and 0 < seen[0] < 1 and seen[-1] == 1.0


def test_older_entries_are_cut_again_at_startup(tmp_path, big_info):
    """An entry whose text map has whole sections gets the shared pieces without a new index: same text, same hits."""
    from cpinfo_viewer import sectionstore as S
    rs = xmlio.load_dir(STARTER)
    s = Settings(data_dir=tmp_path / "data")
    lb = Library(s, lambda: rs)
    e = lb.wait_search(_upload(lb, big_info).id, 60)
    d = lb.entry_dir(e.id)
    m = S.read_map(d)
    text = S.open_text(d, lb.store).read(0, m["size"])
    hits = lb.index(e.id).search("synthetic-gw")
    whole = [[0, m["size"], lb.store.put(text)]]
    (d / S.TEXT_MAP).write_text(json.dumps({"v": 1, "size": m["size"], "pieces": whole}))
    lb.close()
    lb = Library(s, lambda: rs)
    try:
        before = lb.index(e.id)
        assert lb.wait_tidy(30)
        m2 = S.read_map(d)
        assert m2["v"] == S.MAP_VERSION and len(m2["pieces"]) > 10
        assert before.src.read(0, m["size"]) == text              # a reader from before still has its pieces
        assert lb.index(e.id).src.read(0, m["size"]) == text and lb.index(e.id).search("synthetic-gw") == hits
        lb.release_held()
        assert not lb.store.path(whole[0][2]).exists()
    finally:
        lb.close()
