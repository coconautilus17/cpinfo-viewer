"""Health Check Point reports: the data file is kept (renamed results/sample.js), the static web files dropped, text
sections generated; the same for the copy nested in a collector. Made-up report in the real JSON shape."""
import json
from pathlib import Path

import pytest

from cpinfo_viewer import hcp
from cpinfo_viewer import logsources as L
from cpinfo_viewer.config import Settings
from tests.fixtures import archives as A


def S_(tmp_path):
    return Settings(data_dir=tmp_path / "data")


def s(v):
    return {"type": "string", "value": v}


def report(host="gw-test-1", members=1) -> dict:
    tab = {"type": "table", "value": {"title": s("ARP Cache Usage"), "collapsible": False,
                                      "header": [s("Parameter Name"), s("Actual Size"), s("Status")],
                                      "body": [[s("gc_thresh3"), s("3"), s("PASSED")]]}}
    mem = lambda h: {
        "metadata": {"hostname": h, "version": {"os": "R82", "os-build": "777", "jhf": 99}, "hardware": "Open Server",
                     "cluster-settings": {"enabled": False}},
        "wts": {"items": [{"start": "Jan  1 10:00:00 2026", "content": "SecureXL state", "className": "warning",
                           "title": "SecureXL device disabled.", "group": h, "tags": []}]},
        "charts": {"products": {}},
        "cpview": {"timestamp": 1767261600, "metrics": [{"metric-id": "system.cpu.count", "metric-unit": "{cpu}",
                                                        "description": "CPU cores", "data": [{"value": 2}]}]},
        "tests-results": [
            {"id": "t-ok", "status": {"completed": True, "test": "success"}, "execution-time": "0.1",
             "summary": [s("Test Passed")]},
            {"id": "t-arp", "status": {"completed": True, "test": "info"}, "summary": [s("ARP table"), tab]},
            {"id": "t-bad", "status": {"completed": True, "test": "error"}, "execution-time": "0.02",
             "summary": [s("SecureXL is disabled")],
             "findings": [{"finding": [s("No license for SecureXL")],
                           "suggested-solutions": [[s("Add a license, see sk000001")]],
                           "cpdiag-indicator": "SecureXL license missing"}]}],
        "hardening-results": [{"id": "h-pw", "status": {"completed": True, "test": "warning"},
                               "findings": [{"finding": [s("Current: 2 Recommended: >= 4")], "suggested-solutions": []}]}],
        "software-version": {"os_build": {"title": "OS Build", "header": ["Module", "Local Version", "Result"],
                                          "body": [["OS Build", "R82 Build: 777", "OK"]]}},
        "score": 90}
    return {"uid": "U-1", "hcp_version": {"autoupdater_take": "97", "rpm_build": "hcp-test"},
            "metadata": {"report-timestamp": 1767261600, "management-name": host, "platform": "Open Server",
                         "hostname": host, "cluster-settings": {"enabled": False}, "vsx-settings": {"enabled": False}},
            "topology": {"interfaces": [{"name": "eth0", "kind": "physical", "vlan_id": None,
                                         "ipv4": [{"addr": "192.0.2.1", "mask_len": 24}], "state": "up",
                                         "smc": {"access": "external", "anti_spoofing": True}}]},
            "applicable-tests": {"t-ok": {"name": "IPv4 forwarding", "section": "General", "product": "Gaia OS"},
                                 "t-arp": {"name": "ARP cache", "section": "Network", "product": "Gaia OS"},
                                 "t-bad": {"name": "SecureXL license", "section": "Performance", "product": "Firewall"},
                                 "h-pw": {"name": "Password policy", "section": "Hardening", "product": "Gaia OS"}},
            "members": [mem(host if i == 0 else f"{host}-m{i}") for i in range(members)]}


def js(d: dict) -> bytes:
    return b"var dynamicContentDict = " + json.dumps(d).encode()


STATIC = {"css/app.css": b"body{}\n" * 50, "js/app.js": b"var x=1;\n" * 50, "fonts/f.txt": b"font\n" * 50,
          "results/machines.js": b"var machines_uid = {};\n", "index.html": b"<html><script src=results/sample.js>"}


def _names(meta_dir: Path) -> list[str]:
    root = meta_dir / "files"
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def test_web_app_layout_keeps_data_and_index_and_writes_text(tmp_path):
    files = {"results/sample.js": js(report())} | STATIC
    p = A.write(tmp_path / "hcp_report_gw-test-1_01_01_26_10_00.tar.gz", A.tar_bytes(files))
    meta = L.store(tmp_path / "e", 1, p.name, p, S_(tmp_path))
    assert meta["kind"] == "hcp_report" and meta["host"] == "gw-test-1"
    names = _names(tmp_path / "e" / "attached" / "src-1")
    d = "HCP report (2026-01-01 10:00 UTC)"
    assert names == sorted(["index.html", "results/sample.js"] + [f"{d}/{n}" for n in hcp.SECTIONS])
    f = meta["facts"]
    assert f["Type"] == "Health Check Point report" and f["Version"] == "R82" and f["Jumbo take"] == "99"
    assert f["Date"] == "2026-01-01 10:00:00" and f["Score"] == "90"


def test_r82_layout_two_copies_of_the_data_become_one(tmp_path):
    data = js(report())
    p = A.write(tmp_path / "hcp_report_gw-test-1_01_01_26_10_00.tar.gz",
                A.tar_bytes({"gw-test-1.js": data, "U-1.js": data, "gw-test-1_hardening.json": b'{"tests": []}'}))
    L.store(tmp_path / "e", 1, p.name, p, S_(tmp_path))
    names = _names(tmp_path / "e" / "attached" / "src-1")
    assert "results/sample.js" in names and not any(n.endswith("U-1.js") or n == "gw-test-1.js" for n in names)
    assert "gw-test-1_hardening.json" in names


def test_text_sections(tmp_path):
    out = hcp.render(report())
    tests = out["Tests"]
    assert tests.index("[ERROR] Performance / SecureXL license") < tests.index("[INFO] Network / ARP cache") \
        < tests.index("[SUCCESS] General / IPv4 forwarding")
    assert "Finding: No license for SecureXL" in tests and "Solution: Add a license, see sk000001" in tests
    assert "Indicator: SecureXL license missing" in tests
    assert "Parameter Name  Actual Size  Status" in tests and "gc_thresh3      3            PASSED" in tests
    assert "[WARNING] Hardening / Password policy" in out["Hardening"]
    summ = out["Summary"]
    assert "Hostname     gw-test-1" in summ and "Score        90" in summ and "Tests        1 error, 1 info, 1 success" in summ
    assert "R82 Build: 777" in out["Software version"]
    assert "2026-01-01 10:00:00  warning  SecureXL state: SecureXL device disabled." in out["Timeline"]
    assert "eth0" in out["Interfaces"] and "192.0.2.1/24" in out["Interfaces"]
    assert "system.cpu.count" in out["CPView metrics"] and "{cpu}" in out["CPView metrics"]


def test_several_members_get_a_folder_each():
    out = hcp.render(report(members=2))
    assert "gw-test-1/Summary" in out and "gw-test-1-m1/Tests" in out


def test_nested_copy_in_a_collector_is_prepared_too(tmp_path):
    inner = A.tar_bytes({"results/sample.js": js(report())} | STATIC)
    p = A.write(tmp_path / "CK_TEST_Jan_01_2026_10_00_00_abc.tgz", A.tar_bytes({
        "cpsdc_metadata.json": json.dumps({"host_name": "gw-test-1"}).encode(),
        "var/log/hcp/last/hcp_report_gw-test-1_01_01_26_10_00.tar.gz": inner}))
    meta = L.store(tmp_path / "e", 1, p.name, p, S_(tmp_path))
    assert meta["kind"] == "cpsdc"
    names = _names(tmp_path / "e" / "attached" / "src-1")
    d = "var/log/hcp/last/hcp_report_gw-test-1_01_01_26_10_00.tar.gz.d"
    assert f"{d}/results/sample.js" in names and f"{d}/HCP report (2026-01-01 10:00 UTC)/Tests" in names
    assert not any("/css/" in n or "/js/" in n for n in names)


def test_perf_reads_tests_and_hardening_failures_first(tmp_path):
    from cpinfo_viewer import perf
    d = report()
    lines = js(d).decode().split("\n")

    class F:
        def find(self, key):
            return (7, lines) if key == "hcp_report" else None
    rows = perf.checks(F(), {})
    assert [r["test"] for r in rows][:2] == ["SecureXL license", "Password policy"]
    assert {r["group"] for r in rows} >= {"Performance", "Hardening"}


def test_date_comes_from_the_name_in_local_time(tmp_path):
    d = report()
    d["metadata"]["report-timestamp"] = 1767261600 - 7200          # the machine runs two hours ahead of UTC
    p = A.write(tmp_path / "hcp_report_gw-test-1_01_01_26_10_00.tar.gz", A.tar_bytes({"results/sample.js": js(d)}))
    assert L.store(tmp_path / "e", 1, p.name, p, S_(tmp_path))["facts"]["Date"] == "2026-01-01 10:00:00"
    q = A.write(tmp_path / "renamed.tgz", A.tar_bytes({"results/sample.js": js(d)}))
    assert L.store(tmp_path / "f", 1, q.name, q, S_(tmp_path))["facts"]["Date"] == "2026-01-01 08:00:00"


def test_unpacked_again_after_indexing_is_prepared_again(tmp_path):
    from tests.test_mgmt_debug import go_archive
    S = S_(tmp_path)
    p = A.write(tmp_path / "hcp_report_gw-test-1_01_01_26_10_00.tar.gz",
                A.tar_bytes({"gw-test-1.js": js(report()), "U-1.js": js(report())}))
    L.store(tmp_path / "e", 1, p.name, p, S)
    L.store(tmp_path / "e", 2, "login_debug_2026-12-24T20-32.tgz", go_archive(tmp_path), S)
    before = [_names(tmp_path / "e" / "attached" / f"src-{n}") for n in (1, 2)]
    L.drop_files(tmp_path / "e")
    L.ensure_files(tmp_path / "e", S)
    assert [_names(tmp_path / "e" / "attached" / f"src-{n}") for n in (1, 2)] == before
