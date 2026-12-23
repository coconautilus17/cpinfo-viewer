"""Added logs are their own part: adding or removing one rebuilds only the logs part, never the main upload."""
import io
import tarfile
from pathlib import Path

import pytest

from cpinfo_viewer import library as library_mod
from cpinfo_viewer.config import Settings
from cpinfo_viewer.library import Library
from cpinfo_viewer.rules import xmlio
from tests.fixtures import archives as A

STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"
RS = xmlio.load_dir(STARTER)


@pytest.fixture
def lib(tmp_path):
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: RS)
    yield lb
    lb.close()


def _ready(lib, path, **kw):
    with open(path, "rb") as f:
        e = lib.add_upload(path.name, f, **kw)
    e = lib.wait(e.id, 60)
    assert e.status == "ready", e.error
    return lib.wait_search(e.id, 60)


def _tgz(path: Path, files: dict[str, bytes]) -> Path:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in files.items():
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return path


def _attach(lib, eid, path, **kw):
    lib.attach(eid, path.name, path, **kw)
    e = lib.wait(eid, 60)
    assert e.status == "ready", e.error
    return lib.wait_search(eid, 60)


def _snapshot(lib, eid):
    idx = lib.index(eid)
    secs = [(s.name, s.kind, s.level, s.parent_id, s.line_count, idx.raw(s.id)) for s in idx.sections()]
    hits = {m: [(h.section_id, h.line, h.snippet) for h in idx.search(q, m)]
            for m, q in (("word", "MARKER"), ("contains", "marker line"), ("regex", r"MARKER \d+"))}
    e = lib.get(eid)
    return secs, hits, e.attachments, e.facts


@pytest.fixture
def no_main_rebuild(monkeypatch):
    """Fail if the main upload is unpacked or parsed whole again."""
    calls = []
    real = library_mod.materialize
    monkeypatch.setattr(library_mod, "materialize", lambda *a, **k: calls.append(a) or real(*a, **k))
    return calls


def test_adding_a_log_does_not_rebuild_the_main_part(lib, modern_gz, tmp_path, no_main_rebuild):
    e = _ready(lib, modern_gz)
    d = lib.entry_dir(e.id)
    main_shards = {p.name: p.stat().st_mtime_ns for p in d.glob("index.search.*.db")}
    no_main_rebuild.clear()
    p = _tgz(tmp_path / "logs1.tgz", {"var/log/messages": b"MARKER 1 marker line\n" * 30})
    e = _attach(lib, e.id, p, host="gw1")
    assert no_main_rebuild == []
    assert {n: t for n, t in ((p.name, p.stat().st_mtime_ns) for p in d.glob("index.search.*.db"))
            if n in main_shards} == main_shards                         # the main shards were not touched
    assert lib.index(e.id).search("MARKER", "word")
    assert [a["n"] for a in e.attachments] == [1]


def test_adding_and_removing_logs_matches_a_full_reindex(lib, modern_gz, tmp_path, no_main_rebuild):
    e = _ready(lib, modern_gz)
    no_main_rebuild.clear()
    short = b"".join(b"MARKER %d marker line\n" % i for i in range(5, 15))
    long = b"".join(b"MARKER %d marker line\n" % i for i in range(0, 40))       # holds the short copy whole
    _attach(lib, e.id, _tgz(tmp_path / "a.tgz", {"var/log/messages": short, "a.txt": b"MARKER 100\n"}), host="gw1")
    _attach(lib, e.id, A.da_logs(tmp_path), )
    _attach(lib, e.id, _tgz(tmp_path / "c.tgz", {"var/log/messages": long}), host="gw1")
    lib.detach(e.id, 2)
    lib.wait(e.id, 60)
    lib.wait_search(e.id, 60)
    assert no_main_rebuild == []                             # three adds and a removal, the main part untouched
    got = _snapshot(lib, e.id)
    lib.reindex(e.id)
    lib.wait(e.id, 60)
    lib.wait_search(e.id, 60)
    assert no_main_rebuild                                   # the reference really was a full index
    want = _snapshot(lib, e.id)
    assert got[0] == want[0]
    assert got[1] == want[1]
    assert got[2] == want[2] and got[3] == want[3]
    assert [a["n"] for a in want[2]] == [1, 3] and want[2][0]["dupes"] == 1   # the short copy was dropped


def test_unpacked_log_files_are_dropped_and_come_back(lib, modern_gz, tmp_path):
    e = _ready(lib, modern_gz)
    e = _attach(lib, e.id, _tgz(tmp_path / "a.tgz", {"var/log/messages": b"MARKER 1 marker line\n"}), host="gw1")
    d = lib.entry_dir(e.id)
    assert not list(d.glob("attached/src-*/files"))
    before = _snapshot(lib, e.id)
    lib.reindex(e.id)
    lib.wait(e.id, 60)
    lib.wait_search(e.id, 60)
    assert _snapshot(lib, e.id)[:2] == before[:2] and not list(d.glob("attached/src-*/files"))


def test_a_log_collection_entry_takes_more_logs_the_same_way(lib, tmp_path, no_main_rebuild):
    first = _tgz(tmp_path / "first.tgz", {"var/log/messages": b"MARKER 1 marker line\n" * 5})
    e = _ready(lib, first)
    assert e.kind == "collection"
    no_main_rebuild.clear()
    e = _attach(lib, e.id, _tgz(tmp_path / "second.tgz", {"var/log/other": b"MARKER 2 marker line\n"}))
    assert no_main_rebuild == []
    got = _snapshot(lib, e.id)
    lib.reindex(e.id)
    lib.wait(e.id, 60)
    lib.wait_search(e.id, 60)
    assert _snapshot(lib, e.id)[:3] == got[:3]


def test_startup_drops_unpacked_copies_and_a_full_index_brings_them_back(tmp_path, modern_gz):
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: RS)
    try:
        e = _ready(lb, modern_gz)
        e = _attach(lb, e.id, _tgz(tmp_path / "a.tgz", {"var/log/messages": b"MARKER 1 marker line\n"}), host="gw1")
        before = _snapshot(lb, e.id)
        d = lb.entry_dir(e.id)
        from cpinfo_viewer import logsources
        logsources.ensure_files(d, lb.settings)              # as an entry from before dropping left them
        assert list(d.glob("attached/src-*/files"))
    finally:
        lb.close()
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: RS)
    try:
        assert not list(d.glob("attached/src-*/files"))
        lb.reindex(e.id)
        lb.wait(e.id, 60)
        lb.wait_search(e.id, 60)
        assert _snapshot(lb, e.id)[:3] == before[:3]
    finally:
        lb.close()
