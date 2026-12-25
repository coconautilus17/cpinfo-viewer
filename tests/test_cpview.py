import os
import sys
from pathlib import Path

import pytest

from cpinfo_viewer import cpview
from cpinfo_viewer.rules import xmlio
from cpinfo_viewer.rules.model import CpvCategory, CpvSeries, Ruleset

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
from make_cpview import T0, make_cpview  # noqa: E402

DV = Path(os.environ.get("CPV_DEFAULTS_DIR") or "/nonexistent")   # DiagnosticsView XMLs (private), opt-in
STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return make_cpview(tmp_path_factory.mktemp("cpv") / "cpview.db")


def test_schema_lists_timestamped_tables_with_enums(db):
    sch = cpview.schema(db)
    names = [t["name"] for t in sch["tables"]]
    assert "UM_STAT_UM_MEMORY" in names and "fw_policy" in names
    assert "empty_table" not in names and "no_ts" not in names and "cpview_ref_table" not in names
    disk = [t for t in sch["tables"] if t["name"] == "UM_STAT_UM_DISK_UM_DISK_TABLE"][0]
    cols = {c["name"]: c for c in disk["columns"]}
    assert cols["disk_path"]["enum"] is True and cols["disk_used"]["enum"] is False
    assert "Timestamp" not in cols
    assert sch["range"] == [T0, T0 + 119 * 60] and sch["samples"] == 120


def test_series_numeric_with_identifier(db):
    r = cpview.series(db, "UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE", "cpu_usage", identifier="name_of_cpu")
    assert [s["id"] for s in r["series"]] == ["0", "1"]
    pts = r["series"][0]["points"]
    assert len(pts) == 120 and pts[0][0] == T0 and isinstance(pts[0][1], (int, float))
    assert max(p[1] for p in pts) >= 75   # the spike at samples 40-44 is kept


def test_series_enum_identifier_resolved(db):
    r = cpview.series(db, "UM_STAT_UM_DISK_UM_DISK_TABLE", "disk_used", identifier="disk_path")
    assert [s["id"] for s in r["series"]] == ["/", "/var/log"]


def test_series_enum_values_resolved(db):
    r = cpview.series(db, "UM_STAT_UM_SYSTEM", "cluster_status")
    vals = [p[1] for p in r["series"][0]["points"]]
    assert vals[0] == "Active" and vals[-1] == "Standby" and r["kind"] == "text"


def test_series_text_column_and_custom_x(db):
    r = cpview.series(db, "fw_policy", "last_policy_name", x="last_install_time")
    pts = r["series"][0]["points"]
    assert pts and all(p[1] == "Standard" for p in pts) and {p[0] for p in pts} == {T0 + 30 * 60}


def test_time_window(db):
    r = cpview.series(db, "UM_STAT_UM_MEMORY", "real_used", start=T0 + 600, end=T0 + 1200)
    ts = [p[0] for p in r["series"][0]["points"]]
    assert ts[0] == T0 + 600 and ts[-1] == T0 + 1200


def test_downsampling_keeps_extremes(tmp_path):
    big = make_cpview(tmp_path / "big.db", samples=20_000)
    r = cpview.series(big, "UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE", "cpu_usage", identifier="name_of_cpu", points=500)
    pts = r["series"][0]["points"]
    assert len(pts) <= 1000 and r["downsampled"] is True
    full = cpview.series(big, "UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE", "cpu_usage", identifier="name_of_cpu", points=10**9)
    assert max(p[1] for p in pts) == max(p[1] for p in full["series"][0]["points"])
    assert min(p[1] for p in pts) == min(p[1] for p in full["series"][0]["points"])


def test_many_series_share_one_point_budget(tmp_path):
    # 64 cores at full width would send 64 x 2 x points; the chart cannot show that many lines' detail anyway
    big = make_cpview(tmp_path / "cores.db", samples=3000, cpus=64)
    r = cpview.series(big, "UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE", "cpu_usage", identifier="name_of_cpu", points=800)
    assert len(r["series"]) == 64 and r["downsampled"] is True
    assert sum(len(s["points"]) for s in r["series"]) <= 64 * 2 * cpview.MIN_PER_SERIES
    assert max(p[1] for p in r["series"][0]["points"]) >= 75   # cpu 0's spike survives the coarser buckets


def test_series_results_are_reused(db):
    a = cpview.series(db, "UM_STAT_UM_MEMORY", "real_used", start=T0, end=T0 + 600)
    b = cpview.series(db, "UM_STAT_UM_MEMORY", "real_used", start=T0, end=T0 + 600)
    assert a is b


def test_bad_table_or_column_rejected(db):
    with pytest.raises(KeyError):
        cpview.series(db, "nope", "x")
    with pytest.raises(KeyError):
        cpview.series(db, "UM_STAT_UM_MEMORY", "nope")
    with pytest.raises(KeyError):
        cpview.series(db, "UM_STAT_UM_MEMORY", 'real_used"; drop table x; --')


def test_presets_starter_and_availability(db):
    rs = xmlio.load_dir(STARTER)
    assert rs.cpview and rs.cpview[0].series
    av = cpview.presets(db, rs.cpview)
    mem = [c for c in av if c["name"] == "Memory"][0]
    used = [s for s in mem["series"] if s["name"] == "Used"][0]
    assert used["available"] is True and used["table"] == "UM_STAT_UM_MEMORY"


def test_presets_first_available_alternative_wins(db):
    cats = [CpvCategory("C", [CpvSeries("Conns", "missing_table", "Timestamp", "conns"),
                              CpvSeries("Conns", "UM_STAT_UM_MEMORY", "Timestamp", "real_used")])]
    av = cpview.presets(db, cats)
    assert [s["table"] for s in av[0]["series"]] == ["UM_STAT_UM_MEMORY"]


def test_cpview_xml_roundtrip(tmp_path):
    rs = Ruleset(cpview=[CpvCategory("Mine", [CpvSeries("Used", "UM_STAT_UM_MEMORY", "Timestamp", "real_used",
                                                        None, "Line", (10, 20, 30))])])
    for name, text in xmlio.dump_dir(rs, user=True).items():
        (tmp_path / name).write_text(text)
    back = xmlio.load_dir(tmp_path)
    assert back.cpview == rs.cpview


@pytest.mark.skipif(not DV.is_dir(), reason="no DV config")
def test_dv_presets_load():
    rs = xmlio.load_dir(DV)
    names = [c.name for c in rs.cpview]
    assert names == ["Performance", "Memory", "Connection", "Interface", "Policy", "Cluster"]
    conn = [c for c in rs.cpview if c.name == "Connection"][0]
    assert len([s for s in conn.series if s.name == "Overall"]) == 3   # version alternatives kept


def test_downsampled_peak_keeps_its_own_time(tmp_path):
    # cpu 0 spikes at samples 40-44 of 20,000; buckets are wide, but the peak point must sit where the max happened
    big = make_cpview(tmp_path / "peak.db", samples=20_000)
    full = cpview.series(big, "UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE", "cpu_usage", identifier="name_of_cpu", points=10**9)
    top = max(full["series"][0]["points"], key=lambda p: p[1])
    r = cpview.series(big, "UM_STAT_UM_CPU_UM_CPU_ORDERED_TABLE", "cpu_usage", identifier="name_of_cpu", points=300)
    assert r["downsampled"] is True
    peak = max(r["series"][0]["points"], key=lambda p: p[1])
    real = {t for t, v in full["series"][0]["points"] if v == top[1]}
    assert peak[1] == top[1] and peak[0] in real
    ts = [p[0] for p in r["series"][0]["points"]]
    assert ts == sorted(ts)                     # min and max points of a bucket come out in time order


def test_text_series_every_point_when_asked(db):
    # repeated events: changes only by default (a status line), every point for marker charts
    changes = cpview.series(db, "UM_STAT_UM_SYSTEM", "cluster_status")
    every = cpview.series(db, "UM_STAT_UM_SYSTEM", "cluster_status", changes_only=False)
    assert len(changes["series"][0]["points"]) == 2
    assert len(every["series"][0]["points"]) == 120


# ---------------------------------------------------------------- console view: every column of a table at one moment
def test_moment_rows_at_the_sample_with_enums_resolved(db):
    m = cpview.moment(db, ["UM_STAT_UM_DISK_UM_DISK_TABLE", "UM_STAT_UM_SYSTEM"], T0 + 10 * 60)
    assert m["at"] == T0 + 10 * 60 and m["prev"] == T0 + 9 * 60 and m["next"] == T0 + 11 * 60
    disk, system = m["tables"]
    assert disk["columns"] == ["disk_path", "disk_total", "disk_used"] and disk["at"] == T0 + 600
    assert [r[0] for r in disk["rows"]] == ["/", "/var/log"]
    assert system["rows"][0][0] == "Active" and system["rows"][0][1] == "0 days, 00:10:00"


def test_moment_between_samples_takes_the_one_before_and_clamps_at_the_ends(db):
    m = cpview.moment(db, ["UM_STAT_UM_MEMORY"], T0 + 10 * 60 + 59)
    assert m["at"] == T0 + 600 and m["tables"][0]["at"] == T0 + 600
    first = cpview.moment(db, ["UM_STAT_UM_MEMORY"], T0 - 3600)
    assert first["at"] == T0 and first["prev"] is None
    last = cpview.moment(db, ["UM_STAT_UM_MEMORY"], T0 + 10**6)
    assert last["at"] == T0 + 119 * 60 and last["next"] is None


def test_moment_a_table_without_that_sample_says_when_its_rows_are_from(tmp_path):
    import sqlite3
    p = make_cpview(tmp_path / "gap.db")
    con = sqlite3.connect(p)
    con.execute("delete from UM_STAT_UM_MEMORY where Timestamp = ?", (T0 + 300,))
    con.commit(); con.close()
    m = cpview.moment(p, ["UM_STAT_UM_MEMORY", "UM_STAT_UM_SYSTEM"], T0 + 300)
    assert m["at"] == T0 + 300 and [x["at"] for x in m["tables"]] == [T0 + 240, T0 + 300]
    with pytest.raises(KeyError):
        cpview.moment(p, ["no_such_table"], T0)
