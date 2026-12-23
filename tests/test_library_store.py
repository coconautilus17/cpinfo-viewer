"""Entries keep their text in the shared section store (sectionstore), not in a cpinfo.info of their own."""
import sqlite3
import time
from collections import Counter
from pathlib import Path

import pytest

from cpinfo_viewer import sectionstore as S
from cpinfo_viewer.config import Settings
from cpinfo_viewer.library import Library
from cpinfo_viewer.rules import xmlio

STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"
RS = xmlio.load_dir(STARTER)


def _lib(tmp_path, **kw):
    return Library(Settings(data_dir=tmp_path / "data"), lambda: RS, **kw)


@pytest.fixture
def lib(tmp_path):
    lb = _lib(tmp_path)
    yield lb
    lb.close()


def _ready(lib, path, **kw):
    with open(path, "rb") as f:
        e = lib.add_upload(path.name, f, **kw)
    e = lib.wait(e.id, 60)
    assert e.status == "ready", e.error
    return lib.wait_search(e.id, 60)


def _uses(lib) -> Counter:
    return Counter({h: lib.store.refs(h) for h in {p.name for p in lib.store.root.glob("??/*")}})


def test_upload_keeps_text_in_the_store_only(lib, modern_info):
    e = _ready(lib, modern_info)
    d = lib.entry_dir(e.id)
    assert (d / S.TEXT_MAP).exists() and not (d / "cpinfo.info").exists()
    idx = lib.index(e.id)
    assert idx.read(0, idx.src.size) == modern_info.read_bytes()
    assert idx.search("synthetic-gw")


def test_two_entries_share_pieces_and_deleting_one_keeps_the_other(lib, modern_info):
    a, b = _ready(lib, modern_info), _ready(lib, modern_info)
    once = len(S.map_hashes(lib.entry_dir(a.id)))
    assert lib.store.totals()["uses"] == 2 * once
    assert lib.store.totals()["stored_bytes"] < lib.store.totals()["stored_bytes_unshared"]
    lib.delete(a.id)
    assert lib.index(b.id).read(0, modern_info.stat().st_size) == modern_info.read_bytes()
    assert lib.store.totals()["uses"] == once
    lib.delete(b.id)
    assert lib.store.totals()["pieces"] == 0 and not list(lib.store.root.glob("??/*"))


def test_two_uploads_indexing_at_once_count_every_use(tmp_path, modern_info):
    lb = _lib(tmp_path, max_workers=4)
    try:
        ids = []
        for _ in range(4):
            with open(modern_info, "rb") as f:
                ids.append(lb.add_upload(modern_info.name, f).id)
        for i in ids:
            assert lb.wait(i, 60).status == "ready"
        want = Counter(h for i in ids for h in S.map_hashes(lb.entry_dir(i)))
        assert _uses(lb) == want
    finally:
        lb.close()


def test_reindex_does_not_double_the_counts(lib, modern_info):
    e = _ready(lib, modern_info)
    before = _uses(lib)
    lib.reindex(e.id)
    lib.wait(e.id, 60)
    assert _uses(lib) == before


def test_startup_repairs_counts_and_drops_unused_pieces(tmp_path, modern_info):
    lb = _lib(tmp_path)
    e = _ready(lb, modern_info)
    stray = lb.store.put(b"nobody uses this\n" * 100)
    lb.store._con.execute("update refs set n = n + 5")    # counts gone wrong (a crash between two steps)
    lb.store._con.commit()
    want = Counter(S.map_hashes(lb.entry_dir(e.id)))
    lb.close()
    lb = _lib(tmp_path)
    try:
        assert _uses(lb) == want and not lb.store.path(stray).exists()
    finally:
        lb.close()


def test_an_entry_whose_piece_is_missing_is_indexed_again(tmp_path, modern_info):
    lb = _lib(tmp_path)
    e = _ready(lb, modern_info)
    lb.store.path(S.map_hashes(lb.entry_dir(e.id))[0]).unlink()
    lb.close()
    lb = _lib(tmp_path)
    try:
        assert lb.wait(e.id, 60).status == "ready"
        assert lb.index(e.id).read(0, modern_info.stat().st_size) == modern_info.read_bytes()
    finally:
        lb.close()


def _to_legacy(lib, eid):
    """Turn an entry into the 0.4.7 layout: cpinfo.info, shards holding the chunk text, no text map."""
    d = lib.entry_dir(eid)
    idx = lib.index(eid)
    (d / "cpinfo.info").write_bytes(idx.read(0, idx.src.size))
    for shard in d.glob("index.search.*.db"):
        con = sqlite3.connect(shard)
        rows = con.execute("select id, section_id, first_line, start, end from chunk_text").fetchall()
        offs = con.execute("select section_id, offsets from line_offsets").fetchall()
        con.close()
        shard.unlink()
        con = sqlite3.connect(shard)
        con.executescript("create table line_offsets(section_id integer primary key, offsets blob);"
                          "create table chunk_text(id integer primary key, section_id integer, first_line integer,"
                          " text text); create virtual table fts_word using fts5(text, content='chunk_text',"
                          " content_rowid='id', tokenize='unicode61');")
        con.executemany("insert into line_offsets values (?,?)", offs)
        con.executemany("insert into chunk_text values (?,?,?,?)",
                        [(i, s, f, idx.read(a, z).decode("utf-8", "replace").replace("\r\n", "\n"))
                         for i, s, f, a, z in rows])
        con.execute("insert into fts_word(fts_word) values ('rebuild')")
        con.execute("create index chunk_section on chunk_text(section_id)")
        con.commit()
        con.close()
    lib.store.release(S.map_hashes(d))
    (d / S.TEXT_MAP).unlink()


def test_an_entry_from_047_opens_searches_and_is_moved_to_the_store(tmp_path, modern_info):
    lb = _lib(tmp_path)
    e = _ready(lb, modern_info)
    want = [(h.section_id, h.line, h.snippet) for h in lb.index(e.id).search("eth", "contains")]
    _to_legacy(lb, e.id)
    lb.close()
    old = _lib(tmp_path, start_jobs=False)              # before the move: it opens and searches as it is
    try:
        assert [(h.section_id, h.line, h.snippet) for h in old.index(e.id).search("eth", "contains")] == want
    finally:
        old.close()
    lb = _lib(tmp_path)                                 # with jobs: moved in the background, stays ready
    try:
        d = lb.entry_dir(e.id)
        end = time.time() + 60
        while (d / "cpinfo.info").exists() and time.time() < end:
            assert lb.get(e.id).status == "ready"
            time.sleep(0.05)
        assert (d / S.TEXT_MAP).exists() and not (d / "cpinfo.info").exists()
        assert [(h.section_id, h.line, h.snippet) for h in lb.index(e.id).search("eth", "contains")] == want
        for shard in d.glob("index.search.*.db"):
            con = sqlite3.connect(shard)
            assert "text" not in {r[1] for r in con.execute("pragma table_info(chunk_text)")}
            con.close()
    finally:
        lb.close()
