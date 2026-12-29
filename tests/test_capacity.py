import subprocess
import sys

import pytest

from cpinfo_viewer import capacity, procs

MB = 1_000_000


@pytest.mark.parametrize("kind, typ, cpv, want", [
    ("cpinfo", "Cluster member · ClusterXL HA (active)", True, "gateway-cpview"),
    ("cpinfo", "VSX gateway", False, "gateway"),
    ("cpinfo", "Management + SmartEvent", True, "management"),
    ("cpinfo", "Secondary management", False, "management"),
    ("cpinfo", "MDS", True, "mds"),
    ("cpinfo", "MLM", True, "management"),
    ("collection", "Gateway (cpdata_collector)", True, "logs"),
    ("cpview", "CPView history", True, "cpview"),
])
def test_kind_of(kind, typ, cpv, want):
    assert capacity.kind_of(kind, {"Type": typ}, cpv) == want


def test_spark_is_known_by_its_platform():
    assert capacity.kind_of("cpinfo", {"Type": "Gateway", "Platform": "Appliance · Quantum Spark 1600"}, True) == "spark"


def row(rows, key):
    return next(r for r in rows if r["key"] == key)


def test_ratios_are_measured_once_a_kind_has_three_uploads():
    es = [{"kind": "mds", "upload": 100 * MB, "folder": f * MB} for f in (300, 400, 900)]
    es += [{"kind": "spark", "upload": 100 * MB, "folder": 100 * MB}] * 2
    es += [{"kind": "mds", "upload": 1000, "folder": 100 * MB}]          # a tiny upload says nothing
    rows = capacity.ratios(es, 50 * MB, {"mds": [5, 7, 6], "spark": [9]})
    mds, spark = row(rows, "mds"), row(rows, "spark")
    assert mds["ready"] == 4.1 and mds["peak"] == 7.1 and mds["n"] == 3 and mds["ready_measured"] and mds["peak_measured"]
    assert spark["ready"] == capacity.KINDS["spark"][1] and not spark["ready_measured"] and spark["n"] == 2


def test_an_upload_never_needs_less_while_indexing_than_once_ready():
    es = [{"kind": "logs", "upload": 10 * MB, "folder": 600 * MB}] * 3
    r = row(capacity.ratios(es, 0, {}), "logs")
    assert r["ready"] == 60 and r["peak"] == 60


def test_an_empty_library_still_answers():
    assert len(capacity.ratios([], 0, {})) == len(capacity.KINDS) + 1


@pytest.mark.skipif(sys.platform != "linux", reason="/proc")
def test_tree_counts_the_processes_this_one_started():
    before = procs.tree()
    p = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        now = procs.tree()
        assert p.pid in now and p.pid not in before and all(m > 0 for _, m in now.values())
    finally:
        p.communicate(b"\n")


def test_watch_remembers_a_file_that_is_gone_at_the_end(tmp_path):
    import time
    with procs.watch(tmp_path, every_s=0.01) as peak:
        (tmp_path / "cpinfo.info").write_bytes(b"x" * 5000)
        time.sleep(0.2)
        (tmp_path / "cpinfo.info").unlink()
        (tmp_path / "a").write_bytes(b"x" * 100)
    assert peak.disk == 5000 and peak.unpacked == 5000
