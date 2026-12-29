"""Quality control against real cpinfos (opt-in: CPINFO_SAMPLES_DIR). Every check compares the app
against a deliberately naive implementation over the raw bytes. No sample data lives in this file."""
import random
import re
import sqlite3

import pytest

from conftest import samples_dir
from cpinfo_viewer import cpview, policy, sqlite_view, uue
from cpinfo_viewer.index import IndexDB, build_index

SAMPLES = samples_dir()
pytestmark = pytest.mark.skipif(not SAMPLES, reason="needs CPINFO_SAMPLES_DIR")


def _infos():
    if not SAMPLES:
        return []
    return sorted([*SAMPLES.glob("r*/**/*.info"), *SAMPLES.glob("*.cpinfo")])


@pytest.fixture(scope="module", params=_infos(), ids=lambda p: p.name)
def real(request, tmp_path_factory):
    info = request.param
    db = tmp_path_factory.mktemp("qc") / "index.db"
    build_index(info, db)
    idx = IndexDB(db, info)
    assert idx.search_ready()
    return info, idx, info.read_bytes()


def _naive_lines(data: bytes, s) -> list[str]:
    chunk = data[s.start:s.end]
    lines = chunk.split(b"\n")
    if chunk.endswith(b"\n"):
        lines.pop()
    return [l.decode("utf-8", "replace").replace("\r\n", "\n").rstrip("\r") for l in lines]


def test_every_section_lines_match_raw_bytes(real):
    _info, idx, data = real
    rng = random.Random(7)
    for s in idx.sections():
        naive = _naive_lines(data, s)
        assert len(naive) == s.line_count, s.name
        probes = {1, s.line_count, max(1, s.line_count - 2)} | {rng.randint(1, max(1, s.line_count)) for _ in range(3)}
        for p in probes:
            assert idx.lines(s.id, p, 3) == naive[p - 1:p + 2], (s.name, p)


def test_text_matches_raw_bytes(real):
    _info, idx, data = real
    for s in idx.sections()[:400]:
        assert idx.text(s.id) == data[s.start:s.end].decode("utf-8", "replace").replace("\r\n", "\n")


def _naive_search(idx, data, q, mode):
    if mode == "word":
        rx = re.compile(r"(?<![\w])" + r"\s+".join(map(re.escape, q.split())) + r"(?![\w])", re.I)
    else:
        rx = re.compile(re.escape(q), re.I)
    out = set()
    for s in idx.sections():
        lines = _naive_lines(data, s)
        if s.uue:
            lines = lines[:3]   # payloads are not indexed by design
        for i, l in enumerate(lines, 1):
            if rx.search(l):
                out.add((s.id, i))
    return out


def test_search_matches_brute_force(real):
    _info, idx, data = real
    rng = random.Random(11)
    words = re.findall(rb"[A-Za-z_][A-Za-z0-9_.-]{3,20}", data[:20_000_000])
    sample = {w.decode() for w in rng.sample(words, min(8, len(words)))}
    queries = [("cpm", "word"), ("load average", "word"), ("eth0", "word"), ("error", "contains"), ("/var/log", "contains")]
    queries += [(w, "word") for w in sample]
    for q, mode in queries:
        got = {(h.section_id, h.line) for h in idx.search(q, mode=mode, limit=10**8)}
        assert got == _naive_search(idx, data, q, mode), (q, mode)


def test_all_uue_sections_decode(real, tmp_path):
    _info, idx, data = real
    for s in [s for s in idx.sections() if s.uue]:
        name, blob = uue.decode(data[s.start:s.end].split(b"\n"))
        assert name and len(blob) > 0, s.name
        if blob[:16] == b"SQLite format 3\x00":
            p = tmp_path / "x.sqlite"
            p.write_bytes(blob)
            sqlite_view.structure(p)


def test_every_c_file_parses_and_every_object_opens(real):
    _info, idx, _data = real
    c_files = [s for s in idx.sections() if s.kind == "file" and re.search(r"\.(C|fws|W)$", s.name)]
    for s in c_files:
        policy.parse_c(idx.text(s.id))   # must not raise
    objs = next((s for s in c_files if s.name.endswith("/objects_5_0.C")), None)
    if objs is None:
        pytest.skip("no objects_5_0.C")
    m = policy.Model(policy.parse_c(idx.text(objs.id)), None)
    raw = idx.text(objs.id)
    for table, count in m.table_counts().items():
        rows = m.objects(table)
        assert len(rows) <= count
        for r in rows:
            assert m.object(table, r["name"])["name"] == r["name"]
    # every object name the parser reports appears in the raw file
    for r in m.objects("network_objects") if "network_objects" in m.table_counts() else []:
        assert f": ({r['name']}" in raw


def test_cpview_series_match_raw_sql(tmp_path):
    dbs = list(SAMPLES.glob("**/*CPViewDB.dat*")) if SAMPLES else []
    if not dbs:
        pytest.skip("no CPView DB sample")
    db = cpview.prepare(dbs[0].name, dbs[0], tmp_path, None)
    sch = cpview.schema(db)
    con = sqlite3.connect(db)
    rng = random.Random(3)
    checked = 0
    for t in rng.sample(sch["tables"], min(40, len(sch["tables"]))):
        num = [c for c in t["columns"] if not c["enum"] and c["type"] in ("INTEGER", "REAL")]
        if not num:
            continue
        c = rng.choice(num)
        r = cpview.series(db, t["name"], c["name"], points=10**9)
        raw = [list(x) for x in con.execute(f'select Timestamp, "{c["name"]}" from "{t["name"]}" '
                                            f'where Timestamp is not null and "{c["name"]}" is not null order by Timestamp')]
        got = sorted(p for s in r["series"] for p in s["points"])
        assert got == sorted(raw), (t["name"], c["name"])
        checked += 1
    assert checked >= 10
