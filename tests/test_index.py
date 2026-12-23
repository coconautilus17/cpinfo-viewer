import time

import pytest

from cpinfo_viewer.index import IndexDB, build_index


@pytest.fixture(scope="module")
def idx(modern_info, tmp_path_factory):
    db = tmp_path_factory.mktemp("idx") / "index.db"
    build_index(modern_info, db)
    return IndexDB(db, modern_info)


def _sid(idx, name, n=0):
    return [s.id for s in idx.sections() if s.name == name][n]


def test_sections_roundtrip(idx):
    names = [s.name for s in idx.sections()]
    assert "System Information" in names and "/var/log/messages" in names
    assert idx.meta()["cpinfo_version"] == "12.0 Build 912000123"


def test_lines_dv_numbering(idx):
    sid = _sid(idx, "FireWall-1 Version Information")
    assert idx.lines(sid, 4, 1) == ["This is Check Point's software version R82 - Build 777"]
    assert idx.lines(sid, 1, 2) == ["=" * 46, "FireWall-1 Version Information"]


def test_lines_past_end_is_empty(idx):
    sid = _sid(idx, "FireWall-1 Version Information")
    assert idx.lines(sid, 999, 5) == []


def test_text_whole_section(idx):
    sid = _sid(idx, "hostname")
    assert "synthetic-gw" in idx.text(sid)


def test_tree_nests_levels(idx):
    tree = idx.tree()
    top = {n["name"]: n for n in tree}
    sysinfo = top["System Information"]
    assert "date" in [c["name"] for c in sysinfo["children"]]
    eth = [c for c in sysinfo["children"] if c["name"] == "ethtool"][0]
    assert [c["name"] for c in eth["children"]] == ["ethtool eth0", "ethtool eth1"]


def test_tree_groups_files_by_path(idx):
    files = [n for n in idx.tree() if n["kind"] == "folder" and n["name"] == "Files"][0]
    node = files
    for part in ["opt", "CPsuite-R82", "fw1", "conf"]:
        node = [c for c in node["children"] if c["name"] == part][0]
    leaf = [c for c in node["children"] if c["name"] == "gui-clients"][0]
    assert leaf["kind"] == "file" and leaf["id"] == _sid(idx, "/opt/CPsuite-R82/fw1/conf/gui-clients")
    assert "Java parameters" in [n["name"] for n in idx.tree()]


def test_search_word_whole_word(idx):
    hits = idx.search("policy")
    texts = [h.snippet.replace("\x02", "").replace("\x03", "") for h in hits]
    assert any("install policy done" in t for t in texts)
    assert not any("policyserver" in t for t in texts)


def test_search_contains_substring(idx):
    hits = idx.search("licyser", mode="contains")
    assert len(hits) == 1 and "\x02licyser\x03" in hits[0].snippet
    sid = _sid(idx, "install log")
    assert hits[0].section_id == sid and idx.lines(sid, hits[0].line, 1) == ["policyserver started"]


def test_search_contains_short_term(idx):
    assert any(h.section_id == _sid(idx, "uptime") for h in idx.search("up", mode="contains"))


def test_search_case_insensitive(idx):
    assert idx.search("SYNTHETIC-GW") and idx.search("Synthetic-Gw", mode="contains")


def test_search_phrase(idx):
    hits = idx.search("load average")
    assert [idx.sections()[h.section_id].name for h in hits] == ["uptime"]


def test_search_scoped_to_sections(idx):
    sid = _sid(idx, "hostname")
    hits = idx.search("synthetic-gw", section_ids=[sid])
    assert hits and all(h.section_id == sid for h in hits)


def test_search_empty_query(idx):
    assert idx.search("   ") == []


def test_uue_body_not_indexed(idx):
    # uuencoded payloads are binary noise; only the section name is searchable
    assert idx.search("begin 0666", mode="contains") == []


def test_section_lines_paging_large(big_info, tmp_path):
    db = tmp_path / "big.db"
    t0 = time.time()
    build_index(big_info, db)
    build_s = time.time() - t0
    idx = IndexDB(db, big_info)
    sid = [s.id for s in idx.sections() if s.name == "/var/log/messages"][0]
    t = time.time()
    lines = idx.lines(sid, 250_000, 50)
    dt = time.time() - t
    assert len(lines) == 50 and "message number" in lines[0]
    assert dt < 0.2, dt
    print(f"\nbig fixture: info {big_info.stat().st_size} B, index {db.stat().st_size} B, build {build_s:.1f}s")


@pytest.fixture(scope="module")
def full(modern_info, tmp_path_factory):
    db = tmp_path_factory.mktemp("full") / "index.db"
    build_index(modern_info, db, full=True)
    return IndexDB(db, modern_info)


SAME_QUERIES = [("contains", "licyser"), ("contains", "policy"), ("contains", "ab"), ("contains", "no such text here"),
                ("word", "policy"), ("regex", r"Build \d+"), ("regex", r"(?i)securexl"), ("regex", r"^\s*fw\w+"),
                ("regex", r"eth[0-9]+:\s"), ("regex", r"(foo|policy)"), ("regex", r"lic(yser)?"), ("regex", r"\d{3,}")]


@pytest.mark.parametrize("mode,q", SAME_QUERIES)
def test_full_index_gives_the_same_hits(idx, full, mode, q):
    assert full.full_ready() and not idx.full_ready()
    for scope in (None, [s.id for s in idx.sections()][:5]):
        a = [(h.section_id, h.line, h.snippet) for h in idx.search(q, mode=mode, section_ids=scope, limit=10_000)]
        b = [(h.section_id, h.line, h.snippet) for h in full.search(q, mode=mode, section_ids=scope, limit=10_000)]
        assert a == b


def test_full_index_reads_only_matching_chunks(full):
    total = 0
    for _a, _b, pool in full._shard_pools:
        with pool.use() as con:
            total += con.execute("select count(*) from chunk_text").fetchone()[0]
    picked = sum(len(full._candidates(n, ["licyser"])) for n in range(len(full._shard_pools)))
    assert 0 < picked < total
    assert full._candidates(0, ["ab"]) is None   # under 3 characters: nothing to look up


def test_remove_full_index(modern_info, tmp_path):
    from cpinfo_viewer.index import full_db_path, full_index_bytes, remove_full
    db = tmp_path / "index.db"
    build_index(modern_info, db, full=True)
    assert full_db_path(db).exists() and full_index_bytes(db) > 0
    before = [h.line for h in IndexDB(db, modern_info).search("licyser", mode="contains")]
    remove_full(db)
    assert full_index_bytes(db) == 0 and not list(tmp_path.glob("index.full.*"))
    idx = IndexDB(db, modern_info)
    assert not idx.full_ready()
    assert [h.line for h in idx.search("licyser", mode="contains")] == before


@pytest.mark.parametrize("pattern,expected", [
    (r"Take:\s*(\d+)", ["Take:"]),
    (r"^OS build\s+(\S+)", ["OS build"]),
    (r"Security Management Server\s+(\S+)", ["Security Management Server"]),
    (r"(?i)fwaccel stat", ["fwaccel stat"]),
    (r"(?:eth|bond)\d+", []),                 # alternatives: nothing certain
    (r"abc(def)?ghi", ["abc", "ghi"]),          # optional group skipped, both sides kept
    (r"(?:xyz)+", ["xyz"]),                     # repeated at least once
    (r"(?:xyz)*", []),
    (r"ab", []),                                # too short to look up
    (r"(?=foo)bar", ["bar"]),                   # lookahead skipped
    (r"a.c", []),
])
def test_required_literals(pattern, expected):
    import re
    from cpinfo_viewer.index import _required_literals
    assert _required_literals(re.compile(pattern)) == expected


def test_structure_only_then_search(modern_info, tmp_path):
    from cpinfo_viewer.index import SearchNotReady, build_search, build_structure, search_db_path
    db = tmp_path / "s.db"
    build_structure(modern_info, db)
    idx = IndexDB(db, modern_info)
    assert not idx.search_ready()
    sid = [s.id for s in idx.sections() if s.name == "FireWall-1 Version Information"][0]
    assert idx.lines(sid, 4, 1) == ["This is Check Point's software version R82 - Build 777"]  # scan fallback
    with pytest.raises(SearchNotReady):
        idx.search("policy")
    build_search(modern_info, db)
    assert search_db_path(db).exists() and not search_db_path(db).with_suffix(".building").exists()
    assert idx.search_ready() and idx.search("install policy done")


def test_offset_reads_match_scan_reads(big_info, tmp_path):
    from cpinfo_viewer.index import build_search, build_structure
    db = tmp_path / "o.db"
    build_structure(big_info, db)
    scan = IndexDB(db, big_info)
    sid = [s.id for s in scan.sections() if s.name == "/var/log/messages"][0]
    total = scan.section(sid).line_count
    probes = [1, 2, 255, 256, 257, 258, 511, 512, 513, 100_000, total - 3, total]
    expected = {p: scan.lines(sid, p, 3) for p in probes}
    build_search(big_info, db)
    fast = IndexDB(db, big_info)
    assert fast.search_ready()
    for p in probes:
        assert fast.lines(sid, p, 3) == expected[p], p


def test_parallel_shards_match_single_shard(big_info, tmp_path):
    from cpinfo_viewer.index import build_search, build_structure
    one, many = tmp_path / "one.db", tmp_path / "many.db"
    for db, w in ((one, 1), (many, 3)):
        build_structure(big_info, db)
        build_search(big_info, db, workers=w)
    a, b = IndexDB(one, big_info), IndexDB(many, big_info)
    assert a.search_ready() and b.search_ready()
    assert len(b._shard_pools) == 3 and len(a._shard_pools) == 1
    for q, mode in (("synthetic-gw", "word"), ("message number 2999", "word"), ("licyser", "contains"), ("up", "contains")):
        assert a.search(q, mode, limit=5000) == b.search(q, mode, limit=5000), q
    sid = [s.id for s in a.sections() if s.name == "/var/log/messages"][0]
    assert a.lines(sid, 250_001, 20) == b.lines(sid, 250_001, 20)
    scope = [s.id for s in a.sections() if s.name in ("hostname", "/var/log/messages")]
    assert a.search("synthetic-gw", section_ids=scope, limit=5000) == b.search("synthetic-gw", section_ids=scope, limit=5000)


def test_concurrent_reads_from_many_threads(modern_info, tmp_path):
    # the server answers requests on a thread pool: one IndexDB is read from many threads at once (#6)
    from concurrent.futures import ThreadPoolExecutor
    db = tmp_path / "index.db"
    build_index(modern_info, db)
    ix = IndexDB(db, modern_info)
    sids = [s.id for s in ix.sections()]
    want = {sid: ix.lines(sid, 1, 50) for sid in sids}
    hits = ix.search("synthetic-gw", mode="contains")

    def work(k):
        for sid in sids[k % 3::3]:
            assert ix.lines(sid, 1, 50) == want[sid]
        assert ix.search("synthetic-gw", mode="contains") == hits
        return True

    with ThreadPoolExecutor(16) as pool:
        assert all(pool.map(work, range(400)))
    ix.close()


def test_pool_bounds_connections_and_waits(modern_info, tmp_path):
    # many threads, few connections: never more than POOL_SIZE per file, nobody shares one, all answers right
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from cpinfo_viewer import index as index_mod
    db = tmp_path / "index.db"
    build_index(modern_info, db)
    ix = IndexDB(db, modern_info)
    ix.search_ready()
    pool = ix._shard_pools[0][2]
    in_use, peak, lock = set(), [0], threading.Lock()
    real_use = pool.use

    from contextlib import contextmanager

    @contextmanager
    def watched():
        with real_use() as con:
            with lock:
                assert id(con) not in in_use, "a connection was handed to two threads at once"
                in_use.add(id(con))
                peak[0] = max(peak[0], len(in_use))
            try:
                yield con
            finally:
                with lock:
                    in_use.discard(id(con))
    pool.use = watched
    sid = [s.id for s in ix.sections() if s.line_count > 3][0]
    want = ix.lines(sid, 1, 50)
    with ThreadPoolExecutor(32) as ex:
        assert all(ex.map(lambda _: ix.lines(sid, 1, 50) == want, range(2000)))
    assert 1 <= peak[0] <= index_mod.POOL_SIZE and pool._open <= index_mod.POOL_SIZE
    ix.close()
    assert ix.lines(sid, 1, 50) == want            # a late reader after close still works (own connection)
    assert pool._open == 0 and not pool._idle


def test_library_keeps_only_recent_cpinfos_open(tmp_path, modern_info, monkeypatch):
    from cpinfo_viewer import library as library_mod
    from cpinfo_viewer.config import Settings
    from cpinfo_viewer.library import Library
    from cpinfo_viewer.rules.model import Ruleset
    monkeypatch.setattr(library_mod, "MAX_OPEN_INDEXES", 2)
    lib = Library(Settings(data_dir=tmp_path / "d", defaults_dir=None), lambda: Ruleset())
    import shutil
    ids = []
    for i in range(3):
        src = tmp_path / f"c{i}.info"
        shutil.copy(modern_info, src)
        ids.append(lib.adopt(src.name, src).id)
    for i in ids:
        assert lib.wait(i).status == "ready"
    first = lib.index(ids[0])
    lib.index(ids[1]); lib.index(ids[2])
    assert list(lib._indexes) == ids[1:]          # the least recently used one was closed
    assert first.sections() and lib.index(ids[0]) is not first   # reopening works
    lib.close()


@pytest.mark.parametrize("block", [None, 4096])          # 4096: chunks cross read blocks often
def test_chunk_positions_read_back_the_indexed_lines(big_info, tmp_path, monkeypatch, block):
    import sqlite3
    from cpinfo_viewer import index as index_mod
    from cpinfo_viewer.index import IndexDB, _decode, build_index, CHUNK_LINES
    if block:
        monkeypatch.setattr(index_mod, "BLOCK", block)
    db = tmp_path / "i.db"
    build_index(big_info, db)
    i = IndexDB(db, big_info)
    checked = 0
    for shard in sorted(tmp_path.glob("i.search.*.db")):
        con = sqlite3.connect(shard)
        for sid, first, a, z in con.execute("select section_id, first_line, start, end from chunk_text"):
            s = i.section(sid)
            want = i.lines(sid, first, 3 - first + 1 if s.uue else CHUNK_LINES)
            assert _decode(i.read(a, z)) == "\n".join(want), (sid, first)
            checked += 1
        con.close()
    assert checked > 50
    i.close()


def test_text_through_the_store_reads_like_the_file(big_info, tmp_path):
    from cpinfo_viewer import sectionstore as S
    from cpinfo_viewer.index import IndexDB, build_index, build_structure
    file_db, store_db = tmp_path / "f.db", tmp_path / "s.db"
    build_index(big_info, file_db)
    secs = build_structure(big_info, store_db)
    st = S.Store(tmp_path / "store", S.BlockCache(16 << 20))
    pieces = S.store_file(st, big_info, [x for s in secs for x in (s.start, s.end)])
    text = S.PiecedText(st, big_info.stat().st_size, pieces)
    from cpinfo_viewer.index import build_search
    build_search(text, store_db)
    a, b = IndexDB(file_db, big_info), IndexDB(store_db, text)
    for s in a.sections()[::7]:
        assert b.raw(s.id) == a.raw(s.id)
        assert b.lines(s.id, 1, 300) == a.lines(s.id, 1, 300)
        assert b.lines(s.id, 700, 50) == a.lines(s.id, 700, 50)
    for mode, q in (("word", "interface"), ("contains", "eth"), ("regex", r"\d+\.\d+\.\d+")):
        assert [(h.section_id, h.line, h.snippet) for h in b.search(q, mode)] == \
               [(h.section_id, h.line, h.snippet) for h in a.search(q, mode)]
    a.close(); b.close()
