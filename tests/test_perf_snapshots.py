"""Performance snapshots: one moment's values from cpview -p, vmstat, top and cpm_doctor.elg. Made-up output in the
commands' formats."""
import json

from cpinfo_viewer import perf

SKY = json.dumps({"next-cursor": None, "data": [
    {"stat-id": "UM_STAT.UM_CPU.num_of_cores", "records": [{"timestamp": {"posix": 1}, "value": 2}]},
    {"stat-id": "UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE",
     "table-columns": [{"column-stat-id": "UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE.name_of_cpu"},
                       {"column-stat-id": "UM_STAT.UM_CPU.UM_CPU_ORDERED_TABLE.cpu_usage"}],
     "records": [{"timestamp": {"posix": 1}, "value": [[0, 1], [23, 22]]}]},
    {"stat-id": "UM_STAT.UM_MEMORY.real_total", "records": [{"timestamp": {"posix": 1}, "value": 5940518912}]},
    {"stat-id": "UM_STAT.UM_MEMORY.empty", "records": []},
]})

VMSTAT = """
Issuing 'vmstat 1 10' :

procs -----------memory---------- ---swap-- -----io---- -system-- ------cpu-----
 r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st
 0  0      0 2950604   1972 1449520    0    0   882   183  875 1329  6  4 89  0  0
 1  0      0 2950536   1972 1449640    0    0     0     0  962 1112  2  3 96  0  0
"""

TOP = """top - 19:51:38 up 13 min,  0 users,  load average: 0.16, 0.10, 0.10
Threads: 247 total,   1 running, 189 sleeping,   0 stopped,   0 zombie
KiB Mem :  5801288 total,  2950976 free,  1399208 used,  1451104 buff/cache

  PID USER      PR  NI    VIRT    RES    SHR S %CPU %MEM     TIME+ P COMMAND
    1 admin     20   0    2404   1400   1304 S 50.0  0.0   0:00.17 0 first-round

top - 19:51:41 up 13 min,  0 users,  load average: 0.20, 0.10, 0.10
Threads: 247 total,   1 running, 189 sleeping,   0 stopped,   0 zombie
KiB Mem :  5801288 total,  2950976 free,  1399208 used,  1451104 buff/cache

  PID USER      PR  NI    VIRT    RES    SHR S %CPU %MEM     TIME+ P COMMAND
 4242 admin     20   0  900000 300000   1304 S  7.5  5.1   1:00.17 1 fwk0_dev_0
 4243 admin     20   0  900000 300000   1304 R 12.0  5.1   1:00.17 0 fw_full
    2 admin     20   0       0      0      0 S  0.0  0.0   0:00.00 0 kthreadd
"""

CPMDOC = """2026-12-24 19:56:48.786 - INFO  - [SingleTestCallable][pool-3-thread-1]: Finished running: Core Dumps Check - Collecting Files
 Took: 250
2026-12-24 19:56:48.787 - INFO  - [SingleTestCallable][pool-3-thread-3]: Finished running: Group Size Checks
 Took: 1250
2026-12-24 19:56:49.000 - INFO  - [Other][x]: unrelated
"""


def snaps(**sections):
    names = {"sky": "/opt/CPshrd-R82/bin/cpview -p", "vm": "vmstat 1 10", "top": "top -b -n 5 -H",
             "doc": "/var/log/opt/CPsuite-R82/fw1/tmp/cpm_doctor/log/cpm_doctor.elg"}
    f = perf.Finder((i, names[k], v.splitlines()) for i, (k, v) in enumerate(sections.items(), 1))
    return {s["title"]: s for s in perf.snapshots(f)}


def test_skyline_values_grouped_with_tables():
    s = snaps(sky=SKY)
    cpu = s["CPView: UM_CPU"]
    assert cpu["kind"] == "table" and cpu["columns"] == ["Stat", "Value"] and cpu["rows"] == [["num_of_cores", 2]]
    t = s["CPView: UM_CPU UM_CPU_ORDERED_TABLE"]
    assert t["columns"] == ["name_of_cpu", "cpu_usage"] and t["rows"] == [[0, 23], [1, 22]]
    assert s["CPView: UM_MEMORY"]["rows"] == [["real_total", 5940518912]]          # a stat with no record is left out
    assert all(x["group"] == "CPView now" and x["source"] == 1 for x in s.values())


def test_vmstat_table():
    v = snaps(vm=VMSTAT)["vmstat (1 s samples)"]
    assert v["columns"][:4] == ["r", "b", "swpd", "free"] and v["rows"][1][0] == 1 and len(v["rows"]) == 2


def test_top_last_round_busiest_threads():
    t = snaps(top=TOP)["top: busiest threads"]
    assert [r[-1] for r in t["rows"]] == ["fw_full", "fwk0_dev_0"]                 # last round, by %CPU, idle left out
    assert t["note"].startswith("top - 19:51:41")


def test_cpm_doctor_slowest_tests():
    b = snaps(doc=CPMDOC)["cpm_doctor: slowest tests (ms)"]
    assert b["kind"] == "bars" and b["rows"] == [["Group Size Checks", 1250], ["Core Dumps Check - Collecting Files", 250]]


def test_nothing_without_sources():
    assert snaps() == {}


SHORT = """*** Short Diagnostics Report - 24/12/2026 19:56:24 ***


System Info:
	Version             : R82
	Setup               : Smart Center + Smart Event


System Status:
	Used Disk %         : 39%
	Disk usage (/var/log):: 


Inconsistencies Detector:
	NOTE: There are dummy object/s


Current Logging Rates:
	Logging Rate/sec    : 120
	Indexing Rate/sec   : 2


Top Consuming Processes:
	| PID  |  USER   |
"""

ENV = """
uptime
 19:55:12 up 17 min,  0 users,  load average: 1.84, 2.53, 2.66

free -m
              total        used        free      shared  buff/cache   available
Mem:          11712        4252        3741         227        3719        6562
Swap:          8191           0        8191

vmstat 2 5
procs -----------memory---------- ---swap-- -----io---- -system-- ------cpu-----
 r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st
 0  0      0 3830804   1972 3806360    0    0   449   135  859 1302  9  3 61 27  0
 0  0      0 3831112   1972 3806188    0    0     0    43 2373 4093  0  0 98  2  0

iostat 2 5
"""


def sme(**sections):
    names = {"short": "/tmp/sme-diag/sme-diag-results.tar.gz.d/results/short_diag_report.txt",
             "env": "/opt/CPrt-R82/log/env_test_output.txt"}
    return perf.Finder((i, names[k], v.splitlines()) for i, (k, v) in enumerate(sections.items(), 1))


def test_sme_short_diag_values_and_rate_rows():
    f = sme(short=SHORT)
    s = {x["title"]: x for x in perf.snapshots(f)}["SmartEvent short diagnostics"]
    assert ["System Info", "Setup", "Smart Center + Smart Event"] in s["rows"]
    assert ["Current Logging Rates", "Logging Rate/sec", "120"] in s["rows"]
    assert ["Inconsistencies Detector", "NOTE", "There are dummy object/s"] in s["rows"]
    assert not any(r[1].startswith("Disk usage") or r[1].startswith("|") for r in s["rows"])
    rows = {r["label"]: r for r in perf.rows(f, {})}
    assert rows["Logging rate"]["value"] == "120 logs/s, indexing 2/s" and rows["Logging rate"]["group"] == "SmartEvent"


def test_sme_env_test_free_and_vmstat():
    s = {x["title"]: x for x in perf.snapshots(sme(env=ENV))}
    assert s["SmartEvent env test: vmstat (2 s samples)"]["rows"][1][12] == 0 and len(s["SmartEvent env test: vmstat (2 s samples)"]["rows"]) == 2
    free = s["SmartEvent env test: free -m"]
    assert free["columns"] == ["", "total", "used", "free", "shared", "buff/cache", "available"] and free["rows"][0][:2] == ["Mem:", 11712]
    assert free["note"].startswith("19:55:12 up 17 min")
