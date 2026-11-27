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


def test_contains_with_trigram_index(modern_info, tmp_path):
    db = tmp_path / "tri.db"
    build_index(modern_info, db, trigram=True)
    idx = IndexDB(db, modern_info)
    assert idx.meta()["trigram"] == "1"
    hits = idx.search("licyser", mode="contains")
    assert len(hits) == 1 and "\x02licyser\x03" in hits[0].snippet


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
    assert len(b._shards) == 3 and len(a._shards) == 1
    for q, mode in (("synthetic-gw", "word"), ("message number 2999", "word"), ("licyser", "contains"), ("up", "contains")):
        assert a.search(q, mode, limit=5000) == b.search(q, mode, limit=5000), q
    sid = [s.id for s in a.sections() if s.name == "/var/log/messages"][0]
    assert a.lines(sid, 250_001, 20) == b.lines(sid, 250_001, 20)
    scope = [s.id for s in a.sections() if s.name in ("hostname", "/var/log/messages")]
    assert a.search("synthetic-gw", section_ids=scope, limit=5000) == b.search("synthetic-gw", section_ids=scope, limit=5000)
