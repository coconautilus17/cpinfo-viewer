"""Performance tab: rows from the machine's own command output (cpinfo or cpdata_collector names), and the check
results of the health check and cpm_doctor, failures first. All data made up."""
import json
import time

from fastapi.testclient import TestClient

from cpinfo_viewer import perf
from cpinfo_viewer.app import create_app
from cpinfo_viewer.config import Settings

BAR = "-" * 66

STATS_S = """Accelerated conns/Total conns    : 10/200 (5%)
Accelerated pkts/Total pkts      : 4000/10000 (40%)
F2Fed pkts/Total pkts            : 6000/10000 (60%)
"""
ACCEL_STAT = """+------------------------------------------------------------------+
|Id|Name     |Status     |Interfaces               |Features       |
+------------------------------------------------------------------+
|0 |KPPAK    |enabled    |eth0,eth1                |Acceleration,  |
|  |         |           |                         |Cryptography   |
+------------------------------------------------------------------+

Accept Templates : enabled
Drop Templates   : disabled
NAT Templates    : enabled
"""
UTILIZE = """VS ID | Inst ID | Utilize(%)   | Queue Elements
-----------------------------------------------
    0 |       0 |           85 |              3
    0 |       1 |           20 |              0
"""
MULTIK_STAT = """ID  | Active  | CPU    | Connections | Peak
-----------------------------------------------
0   | Yes     | 1      |          40 |      70
1   | Yes     | 0      |          20 |      60
"""
PSTAT = """
Virtual System Capacity Summary:
  Physical memory used:  17% (866 MB out of 4815 MB) - below watermark
  Kernel   memory used:   6% (303 MB out of 4815 MB) - below watermark
  Virtual  memory used:  11% (535 MB out of 4815 MB) - below watermark
  Concurrent Connections: 90% (22410 out of 24900) - above watermark
  Aggressive Aging is enabled, active

Kernel memory (kmem) statistics:
  Allocations: 458378 alloc, 2 failed alloc
               396572 free, 0 failed free

Connections:
\t41 total, 38 TCP, 0 UDP, 3 ICMP,
\t0 other, 0 anticipated, 7 recovered, 22410 concurrent,
\t23000 peak concurrent
"""
PSTAT_OK = PSTAT.replace("90% (22410 out of 24900) - above watermark", "6 (Unlimited)").replace(
    "enabled, active", "enabled, not active").replace("2 failed alloc", "0 failed alloc")
CPLIC = """Host             Expiration  Features
192.0.2.10       12Dec2026   CPSB-FW CPSB-VPN CK-ABCDEF012345
192.0.2.10       5Jan2027    CPSB-IPS CK-ABCDEF012346
192.0.2.10       5Jan2027    CPSB-URLF CK-ABCDEF012348
192.0.2.10       never       CPSG-C-4-U CK-ABCDEF012347
"""
TRIAL = """Host             Expiration  Features



 Check Point product trial period will expire in 15 days.
"""
HCP_TEXT = ("Test name                                         Status\n" + "=" * 60 + "\n"
            "Disk Space........................................[\x1b[33mWorking\x1b[0m] \rDisk Space.........[\x1b[31mERROR\x1b[0m]\n"
            "Memory Usage......................................[\x1b[33mWorking\x1b[0m] Memory Usage.......[\x1b[32mPASSED\x1b[0m]\n"
            "DNS Sanity........................................[\x1b[33mWorking\x1b[0m] DNS Sanity.........[\x1b[34mINFO\x1b[0m]\n"
            "Disk Space........................................[\x1b[31mERROR\x1b[0m] 0.62583\n")      # the runtime list repeats it


def find_from(sections: dict[str, str]):
    """A finder over made-up sections: {name: text}, ids in order."""
    ids = {n: i + 1 for i, n in enumerate(sections)}
    return perf.Finder([(ids[n], n, t.splitlines()) for n, t in sections.items()])


def by_label(rows):
    return {r["label"]: r for r in rows}


def test_collector_names_fill_the_rows():
    rows = by_label(perf.rows(find_from({
        "/commands/fwaccel_stats_s": STATS_S, "/commands/fwaccel_stat": ACCEL_STAT,
        "/commands/fw_ctl_multik_utilize": UTILIZE, "/commands/fw_ctl_multik_dynamic_dispatching_get_mode": "Current mode is Off\n",
        "/commands/fw_ctl_multik_print_heavy_conn": "[fw_0]; Conn: 192.0.2.1:5555 -> 198.51.100.2:443 IPP 6; Instance load: 70%\n",
        "/commands/fw_ctl_pstat_m": PSTAT, "/commands/cplic_print": CPLIC}), {"Date": "2026-12-23 22:36:39"}))
    assert (rows["Acceleration"]["status"], rows["Acceleration"]["value"]) == ("warn", "F2F 60% · accelerated 40% of 10,000 packets")
    assert rows["Acceleration"]["source"] == 1 and rows["Acceleration"]["group"] == "Acceleration"
    assert rows["SecureXL"]["status"] == "ok" and "enabled" in rows["SecureXL"]["value"] and "Drop templates disabled" in rows["SecureXL"]["value"]
    assert (rows["CoreXL load"]["status"], rows["CoreXL load"]["value"]) == ("warn", "2 instances · busiest 85% (instance 0) · 3 queued")
    assert rows["Dynamic dispatching"]["status"] == "info" and rows["Dynamic dispatching"]["value"] == "Off"
    assert (rows["Heavy connections"]["status"], rows["Heavy connections"]["value"]) == ("warn", "1")
    assert rows["FW memory"]["status"] == "bad" and "2 failed allocations" in rows["FW memory"]["value"]
    assert (rows["Connections"]["status"], rows["Connections"]["value"]) == ("bad", "22,410 of 24,900 (90%) · peak 23,000")
    assert rows["Aggressive Aging"]["status"] == "warn" and rows["Aggressive Aging"]["value"] == "Active"
    lic = rows["Licenses"]
    assert lic["status"] == "bad" and lic["value"] == "4 licenses · 1 expired (12Dec2026) · 2 within 30 days (5Jan2027)"


def test_little_traffic_is_not_judged():
    few = STATS_S.replace("4000/10000 (40%)", "0/196 (0%)").replace("6000/10000 (60%)", "196/196 (100%)")
    r = by_label(perf.rows(find_from({"/commands/fwaccel_stats_s": few}), {}))["Acceleration"]
    assert (r["status"], r["value"]) == ("info", "F2F 100% · accelerated 0% of 196 packets")


def test_cpinfo_names_fill_the_same_rows_and_missing_sources_leave_rows_out():
    rows = by_label(perf.rows(find_from({
        "FW-1 Accelerator status": ACCEL_STAT, "fw ctl multik stat": MULTIK_STAT,
        "FireWall-1 Statistics (fw ctl pstat)": PSTAT_OK, "CP License": TRIAL}), {"Date": "Mon Dec  7 10:50:44 IST 2026"}))
    assert "Acceleration" not in rows and "Dynamic dispatching" not in rows      # no fwaccel stats -s, no mode in a cpinfo
    assert rows["CoreXL load"]["status"] == "ok" and rows["CoreXL load"]["value"] == "2 instances active · 60 connections (peak 130)"
    assert rows["FW memory"]["status"] == "ok" and rows["FW memory"]["value"] == "physical 17% · kernel 6% · virtual 11%, below watermark"
    assert rows["Connections"]["status"] == "ok" and rows["Connections"]["value"] == "22,410 (no limit) · peak 23,000"
    assert rows["Aggressive Aging"]["status"] == "ok"
    assert rows["Licenses"]["status"] == "warn" and rows["Licenses"]["value"] == "Trial: 15 days left"


def test_identity_awareness_only_when_it_runs():
    off = "Product Name:           -\nStatus:                 -\nAuthenticated Users:    -\n"
    on = "Product Name:           Identity Server\nStatus:                 OK\nAuthenticated Users:    120\n"
    bad = on.replace("Status:                 OK", "Status:                 Error, AD Query: Disconnected")
    name = "/commands/cpstat_identityServer_f_default"
    assert "Identity Awareness" not in by_label(perf.rows(find_from({name: off}), {}))
    assert by_label(perf.rows(find_from({name: on}), {}))["Identity Awareness"] | {"source": 0} == {
        "group": "Identity", "label": "Identity Awareness", "value": "OK · 120 users", "status": "ok", "source": 0}
    assert by_label(perf.rows(find_from({name: bad}), {}))["Identity Awareness"]["status"] == "warn"


CPMDOC = {"tests": [
    {"name": "Java Xmx Check", "description": "Checks heap (sk123456)", "type": "Performance", "result": "WARNING",
     "incidents": "{[NGM_CPM_MAX_HEAP-is 3072m, recommended 8192m]=[3072m]}", "categories": ["Performance"]},
    {"name": "Core Dumps Check", "description": "Core files", "type": "System", "result": "ERROR",
     "incidents": [{"file": "cpsemd.1.core.gz", "date": "2026-12-09"}], "categories": ["System"]},
    {"name": "Disk/Memory Statistics", "description": "free and df", "type": "System", "result": "INFO",
     "incidents": "{[MEMORY-statistics from the free command line]=[Memory Report:\n   total used\nMem: 11G 4.6G]}", "categories": []},
    {"name": "Database Statistics", "description": "DB size", "type": "Database", "result": "INFO",
     "incidents": "{[Total DB size-in GB]=[1.8]}", "categories": ["Database"]},
    {"name": "Orphan Objects", "description": "Objects with no parent", "type": "Database", "result": "OK",
     "incidents": "", "categories": ["Database"]},
    {"name": "Failed Tasks Logs Check- Collecting Files", "description": "Failed tasks", "type": "System", "result": "INFO",
     "incidents": "{[FAILED_TASKS-Number of failed tasks logs]=[34]}", "categories": []},
    {"name": "Purge Check", "description": "Not run here", "type": "Database", "result": "SKIPPED", "incidents": "", "categories": []},
]}


def test_cpm_doctor_rows_show_only_on_a_management_entry():
    secs = {"cpm_doctor_json_report_2026_12_23.json": f"{BAR}\n/sources/1/cpm_doctor_json_report_2026_12_23.json\n{BAR}\n" + json.dumps(CPMDOC, indent=1)}
    mgmt = by_label(perf.rows(find_from(secs), {"Type": "Management"}))
    assert (mgmt["CPM heap"]["status"], mgmt["CPM heap"]["group"]) == ("warn", "Management server")
    assert "NGM_CPM_MAX_HEAP is 3072m, recommended 8192m" in mgmt["CPM heap"]["value"]
    assert mgmt["Core dumps"]["status"] == "bad" and "cpsemd.1.core.gz" in mgmt["Core dumps"]["value"]
    assert mgmt["Database"]["status"] == "info" and "Total DB size in GB: 1.8" in mgmt["Database"]["value"]
    assert mgmt["Memory and disk"]["value"] == "MEMORY statistics from the free command line: Memory Report …"
    assert mgmt["Failed tasks"]["value"] == "Number of failed tasks logs: 34"
    gw = by_label(perf.rows(find_from(secs), {"Type": "Gateway"}))
    assert "CPM heap" not in gw


def test_checks_list_failures_first_from_every_source():
    sample = {"applicable-tests": {"a1": {"name": "Snapshot Free Space Check", "description": "Space for a snapshot", "section": "General"},
                                   "a2": {"name": "Admin Password Expired", "description": "Admin password", "section": "General"}},
              "members": [{"tests-results": [
                  {"id": "a2", "status": {"test": "success"}, "summary": [{"value": "Test Passed", "type": "string"}]},
                  {"id": "a1", "status": {"test": "info"}, "summary": [{"value": "Required = 35 GB, Available = 19 GB.", "type": "string"}],
                   "findings": [{"suggested-solutions": [[{"value": "Free up space in /var/log (sk112233).", "type": "string"}]]}]}]}]}
    f = find_from({
        "/var/log/hcp/last/hcp_report_x.tar.gz.d/results/sample.js": "var dynamicContentDict = " + json.dumps(sample) + ";",
        "/usr/bin/hcp -r all": HCP_TEXT,           # the report wins: the text summary is the same run, without findings
        "/sources/2/cpm_doctor_json_report.json": json.dumps(CPMDOC)})
    checks = perf.checks(f, {"Type": "Management"})
    assert [(c["tool"], c["test"], c["result"]) for c in checks[:2]] == [
        ("cpm_doctor", "Core Dumps Check", "error"), ("cpm_doctor", "Java Xmx Check", "warning")]
    rank = {"error": 0, "warning": 1, "info": 2, "ok": 3, "skipped": 4}
    keys = [(rank[c["result"]], c["tool"] != "cpm_doctor") for c in checks]
    assert keys == sorted(keys)                       # by result, cpm_doctor before the health check
    assert not any(c["test"] == "Disk Space" for c in checks)
    snap = next(c for c in checks if c["test"] == "Snapshot Free Space Check")
    assert snap["result"] == "info" and snap["summary"] == "Required = 35 GB, Available = 19 GB." and snap["fix"] == "Free up space in /var/log (sk112233)." and snap["sk"] == ["sk112233"]
    java = next(c for c in checks if c["test"] == "Java Xmx Check")
    assert java["details"] == [["NGM_CPM_MAX_HEAP is 3072m, recommended 8192m", "3072m"]] and java["sk"] == ["sk123456"]
    assert {c["result"] for c in checks} == {"error", "warning", "info", "ok", "skipped"}
    assert checks[-1]["result"] == "skipped"


def test_hcp_text_summary_when_there_is_no_report():
    checks = perf.checks(find_from({"/usr/bin/hcp -r all": HCP_TEXT}), {"Type": "Gateway"})
    assert [(c["test"], c["result"]) for c in checks] == [("Disk Space", "error"), ("DNS Sanity", "info"), ("Memory Usage", "ok")]


def test_perf_summary_endpoint(tmp_path):
    info = ("==============================================\nGeneral Info\n==============================================\n"
            "Hostname: gw-test-1\nDate: Mon Dec  7 10:50:44 IST 2026\nType: Security Gateway\n\n"
            "------------------------\nFireWall-1 Statistics (fw ctl pstat)\n------------------------\n" + PSTAT_OK + "\n")
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", defaults_dir=None))) as c:
        eid = c.post("/api/entries", params={"filename": "gw.info"}, content=info.encode()).json()["id"]
        for _ in range(400):
            e = c.get(f"/api/entries/{eid}").json()
            if e["status"] in ("ready", "failed"):
                break
            time.sleep(0.05)
        out = c.get(f"/api/entries/{eid}/perf-summary").json()
        labels = {r["label"]: r for r in out["rows"]}
        assert labels["FW memory"]["status"] == "ok" and isinstance(labels["FW memory"]["source"], int)
        assert out["checks"] == []
