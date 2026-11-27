import sqlite3
import sys
from pathlib import Path

import pytest

from cpinfo_viewer import sqlite_view
from cpinfo_viewer.config import Settings
from cpinfo_viewer.library import Library
from cpinfo_viewer.rules import xmlio

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
import make_synthetic  # noqa: E402

STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"


@pytest.fixture
def lib(tmp_path):
    rs = xmlio.load_dir(STARTER)
    lb = Library(Settings(data_dir=tmp_path / "data"), lambda: rs)
    yield lb
    lb.close()


def _entry(lib, info):
    e = lib.wait(lib.add_file(info).id, 30)
    assert e.status == "ready", e.error
    return e


def _uue_sid(lib, e, suffix=".sqlite.UUE"):
    return [s.id for s in lib.index(e.id).sections() if s.name.endswith(suffix)][0]


def test_extract_and_structure(lib, modern_info):
    e = _entry(lib, modern_info)
    db = sqlite_view.extract_embedded(lib, e.id, _uue_sid(lib, e))
    st = sqlite_view.structure(db)
    t = [x for x in st["tables"] if x["name"] == "t"][0]
    assert t["columns"] == ["id", "name"]
    assert sqlite_view.extract_embedded(lib, e.id, _uue_sid(lib, e)) == db  # cached


def test_query_rows(lib, modern_info):
    e = _entry(lib, modern_info)
    db = sqlite_view.extract_embedded(lib, e.id, _uue_sid(lib, e))
    r = sqlite_view.query(db, "select id, name from t order by id")
    assert r["columns"] == ["id", "name"] and r["rows"] == [[1, "row0"], [2, "row1"], [3, "row2"]]
    assert r["truncated"] is False


def test_query_truncates_at_limit(lib, tmp_path, monkeypatch):
    monkeypatch.setattr(make_synthetic, "_sqlite_bytes", lambda rows=3, _f=make_synthetic._sqlite_bytes: _f(1500))
    info = make_synthetic.make_synthetic(tmp_path / "many", name="many.info")
    e = _entry(lib, info)
    db = sqlite_view.extract_embedded(lib, e.id, _uue_sid(lib, e))
    r = sqlite_view.query(db, "select * from t", limit=1000)
    assert len(r["rows"]) == 1000 and r["truncated"] is True


def test_write_statement_rejected(lib, modern_info):
    e = _entry(lib, modern_info)
    db = sqlite_view.extract_embedded(lib, e.id, _uue_sid(lib, e))
    before = db.read_bytes()
    with pytest.raises(sqlite3.Error):
        sqlite_view.query(db, "delete from t")
    assert db.read_bytes() == before


def test_timeout(lib, modern_info):
    e = _entry(lib, modern_info)
    db = sqlite_view.extract_embedded(lib, e.id, _uue_sid(lib, e))
    with pytest.raises(TimeoutError):
        sqlite_view.query(db, "with recursive c(x) as (select 1 union all select x+1 from c) select count(*) from c",
                          timeout_s=0.2)


def test_non_uue_section_rejected(lib, modern_info):
    e = _entry(lib, modern_info)
    sid = [s.id for s in lib.index(e.id).sections() if s.name == "uptime"][0]
    with pytest.raises(ValueError):
        sqlite_view.extract_embedded(lib, e.id, sid)


def test_structure_of_non_sqlite_payload(lib, modern_info, tmp_path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"\x00" * 100)
    with pytest.raises(ValueError, match="(?i)not a sqlite"):
        sqlite_view.structure(p)


def test_blob_cells_are_json_safe(tmp_path):
    import json
    p = tmp_path / "b.sqlite"
    con = sqlite3.connect(p)
    con.execute("create table b(x blob)")
    con.execute("insert into b values (?)", (b"\x00\x01\xffabc",))
    con.commit()
    con.close()
    r = sqlite_view.query(p, "select x from b")
    json.dumps(r)
    assert r["rows"][0][0] == "<blob 6 bytes: 0001ff616263>"


def test_query_cannot_attach_other_files_or_run_pragmas(tmp_path):
    import sqlite3
    db, other = tmp_path / "a.sqlite", tmp_path / "other.db"
    for p in (db, other):
        c = sqlite3.connect(p)
        c.execute("create table t(x)")
        c.execute("insert into t values (1)")
        c.commit()
        c.close()
    for sql in (f"attach database '{other}' as o", f"attach database '{tmp_path / 'new.db'}' as n",
                "pragma writable_schema=1", "pragma table_info(t)"):
        with pytest.raises(Exception, match="not authorized|read-only"):
            sqlite_view.query(db, sql)
    assert not (tmp_path / "new.db").exists()
    # plain reads still work, including CTEs and functions
    r = sqlite_view.query(db, "with recursive n(i) as (select 1 union all select i + 1 from n where i < 3) "
                              "select count(*), max(x), upper('ok') from n, t")
    assert r["rows"] == [[3, 1, "OK"]]
