"""Logs history: converters from log sections to one CPView-shaped DB (extras/history.cpview.db). Made-up data."""
import os
import sqlite3
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
from make_synthetic import build_lines, emb  # noqa: E402

from cpinfo_viewer import cpview, history
from cpinfo_viewer.app import create_app
from cpinfo_viewer.config import Settings
from cpinfo_viewer.index import IndexDB, build_structure

TZ = ZoneInfo("Asia/Jerusalem")          # UTC+2 in winter
REF = date(2026, 1, 20)


def ts(y, mo, d, h, mi, s=0, tz=TZ):
    return int(datetime(y, mo, d, h, mi, s, tzinfo=tz).timestamp())


def run(fn, lines, path="x", ref=REF):
    out = history.Out()
    fn(lines, history.Ctx(TZ, ref, path), out)
    return out


# ---------------------------------------------------------------- sar
SAR_A = """Linux 4.18.0-test (gw-test-1) \t2026-01-18 \t_x86_64_\t(2 CPU)

00:00:01        CPU     %usr    %nice     %sys  %iowait    %steal      %irq     %soft    %guest    %idle
00:10:01        all     10.00     0.00     5.00     1.00     0.00      0.00     0.00      0.00    84.00
00:10:01          0     12.00     0.00     6.00     1.00     0.00      0.00     0.00      0.00    81.00
23:50:01        all     20.00     0.00     5.00     1.00     0.00      0.00     0.00      0.00    74.00
Average:        all     15.00     0.00     5.00     1.00     0.00      0.00     0.00      0.00    79.00

00:00:01    kbmemfree kbmemused  %memused kbbuffers  kbcached  kbcommit   %commit
00:10:01      1000000   7000000     87.50     10000   2000000   9000000     60.00
23:50:01      1100000   6900000     86.25     10000   2000000   9000000     60.00
""".splitlines()


def test_sar_minus_a_restarts_the_clock_per_section_without_drifting_days():
    out = run(history.sar, SAR_A, "/var/log/sa/sar18")
    cpu = out.tables["sar_cpu"]["rows"]
    mem = out.tables["sar_mem"]["rows"]
    assert [r["Timestamp"] for r in cpu if r["cpu"] == "all"] == [ts(2026, 1, 18, 0, 10, 1), ts(2026, 1, 18, 23, 50, 1)]
    assert [r["Timestamp"] for r in mem] == [ts(2026, 1, 18, 0, 10, 1), ts(2026, 1, 18, 23, 50, 1)]
    assert cpu[0]["busy_pct"] == 16.0 and cpu[0]["usr_pct"] == 10.0 and mem[0]["memused_pct"] == 87.5
    assert out.tables["sar_cpu"]["ident"] == "cpu"


def test_sar_plain_cpinfo_section_with_banner_and_old_column_names():
    lines = ["------------------------", "sar", "------------------------", "", "Issuing 'sar' :  ", "",
             "Linux 4.18.0-test (gw-test-1) \t01/18/26 \t_x86_64_\t(2 CPU)", "",
             "12:00:01 AM     CPU     %user     %nice   %system   %iowait    %steal     %idle",
             "12:10:01 AM     all      3.00      0.00      2.00      0.00      0.00     95.00",
             "01:10:01 PM     all      4.00      0.00      2.00      0.00      0.00     94.00"]
    rows = run(history.sar, lines, "sar").tables["sar_cpu"]["rows"]
    assert [r["Timestamp"] for r in rows] == [ts(2026, 1, 18, 0, 10, 1), ts(2026, 1, 18, 13, 10, 1)]
    assert rows[0]["usr_pct"] == 3.0 and rows[0]["sys_pct"] == 2.0 and rows[0]["busy_pct"] == 5.0


def test_sar_all_days_file_holds_one_day_per_linux_line_and_skips_restarts():
    lines = []
    for day in ("01/17/26", "01/18/26"):
        lines += [f"Linux 4.18.0-test (mgmt-test-1) \t{day} \t_x86_64_\t(4 CPU)", "",
                  "00:00:01     runq-sz  plist-sz   ldavg-1   ldavg-5  ldavg-15   blocked",
                  "00:10:01           1       300      0.50      0.40      0.30         0",
                  "", "08:00:00       LINUX RESTART      (4 CPU)", "",
                  "08:10:01     runq-sz  plist-sz   ldavg-1   ldavg-5  ldavg-15   blocked",
                  "08:20:01           2       310      0.60      0.40      0.30         0", ""]
    rows = run(history.sar, lines, "/opt/x/log/sar_all_days_cpm_doctor_integrity_check_x.txt").tables["sar_load"]["rows"]
    assert [r["Timestamp"] for r in rows] == [ts(2026, 1, 17, 0, 10, 1), ts(2026, 1, 17, 8, 20, 1),
                                               ts(2026, 1, 18, 0, 10, 1), ts(2026, 1, 18, 8, 20, 1)]


def test_sar_a_block_that_crosses_midnight_moves_to_the_next_day():
    lines = ["Linux 4.18.0-test (gw) \t2026-01-18 \t_x86_64_\t(2 CPU)", "",
             "23:50:01     proc/s   cswch/s", "23:50:01       1.00    100.00", "00:00:01       2.00    200.00"]
    rows = run(history.sar, lines).tables["sar_proc"]["rows"]
    assert [r["Timestamp"] for r in rows] == [ts(2026, 1, 18, 23, 50, 1), ts(2026, 1, 19, 0, 0, 1)]


# ---------------------------------------------------------------- Java heap
HEAP = "<<== Memory Report: Total Memory - 1230 MB; Used - 1107 MB, Free - 123 MB, Heap - 1107 MB, Non Heap - 321 MB, Percent Used - 90 %==>>"


def test_java_heap_from_cpm_and_smartview_date_forms():
    cpm = run(history.java_heap, ["junk", f"19/01/26 10:00:00,123  INFO cpm.commands.Server [main]: {HEAP}"],
              "/opt/CPsuite-R82/fw1/log/cpm.elg.1")
    sv = run(history.java_heap, [f"2026-01-19 10:01:00,000 DEBUG Perf [x]: {HEAP}"], "/opt/x/log/smartview.log@src2")
    a, b = cpm.tables["java_heap"]["rows"][0], sv.tables["java_heap"]["rows"][0]
    assert a["Timestamp"] == ts(2026, 1, 19, 10, 0) and a["process"] == "cpm" and a["used_pct"] == 90 and a["total_mb"] == 1230
    assert b["Timestamp"] == ts(2026, 1, 19, 10, 1) and b["process"] == "smartview"


# ---------------------------------------------------------------- api.csv
def test_api_csv_with_banner_two_address_client_and_per_minute_counts():
    lines = ["-" * 66, "/opt/CPsuite-R82/fw1/log/api.csv", "-" * 66,
             '2026-01-19,10:00:05 +0200,"admin","192.0.2.10 127.0.0.1","192.0.2.1",show-hosts,PASSED,130',
             '2026-01-19,10:00:40 +0200,"admin","192.0.2.10","192.0.2.1",show-hosts,FAILED,900',
             '2026-01-19,10:01:00 +0200,"svc","192.0.2.11","192.0.2.1",login,PASSED,20']
    out = run(history.api_csv, lines, "/opt/CPsuite-R82/fw1/log/api.csv")
    calls = out.tables["api_calls"]["rows"]
    assert len(calls) == 3 and calls[0]["client_ip"] == "192.0.2.10" and calls[1]["failed"] == 1
    assert calls[0]["Timestamp"] == ts(2026, 1, 19, 10, 0, 5)
    per = {(r["Timestamp"], r["command"]): r for r in out.tables["api_calls_per_min"]["rows"]}
    assert per[(ts(2026, 1, 19, 10, 0), "show-hosts")] | {} == {"Timestamp": ts(2026, 1, 19, 10, 0), "command": "show-hosts",
                                                             "calls": 2, "failed": 1, "max_ms": 900.0}


# ---------------------------------------------------------------- events
def test_cpwd_and_fwd_events_take_the_year_from_the_entry_date():
    cpwd = ["[cpWatchDog 1 2]@gw-test-1[18 Jan 10:00:00] [ERROR] FWD (pid=123) did not send keep-alive message",
            "[cpWatchDog 1 2]@gw-test-1[18 Jan 10:05:00] [ERROR] Process FWD terminated abnormally : Unhandled signal 6",
            "[cpWatchDog 1 2]@gw-test-1[18 Jan 10:05:05] [SUCCESS] FWD path /opt/x/fwd, command /opt/x/fwd start",
            "[cpWatchDog 1 2]@gw-test-1[30 Dec 09:00:00] [ERROR] Process CPD terminated abnormally"]
    rows = run(history.events, cpwd, "/opt/CPshrd-R82/log/cpwd.elg").tables["events"]["rows"]
    assert [(r["source"], r["kind"]) for r in rows] == [("cpwd FWD", "keep-alive missed"), ("cpwd FWD", "terminated"),
                                                        ("cpwd FWD", "started"), ("cpwd CPD", "terminated")]
    assert rows[0]["Timestamp"] == ts(2026, 1, 18, 10, 0) and rows[3]["Timestamp"] == ts(2025, 12, 30, 9, 0)
    fwd = ["[FWD 1 2]@gw-test-1[18 Jan 11:00:00] srv_disconnected: change 192.0.2.5 status to Status Disconnected description: Log-Server Disconnected"]
    r = run(history.events, fwd, "/opt/CPsuite-R82/fw1/log/fwd.elg").tables["events"]["rows"][0]
    assert r["source"] == "fwd log server 192.0.2.5" and r["kind"] == "Log-Server Disconnected"


def test_failed_tasks_and_core_files_become_events():
    out = history.Out()
    history.path_events("/var/log/CPcpm/failed_tasks/Policy_Installation/install_2026_01_18_101500.tgz", history.Ctx(TZ, REF, ""), out)
    usermode = ["total 12", "-rw-r--r-- 1 admin root 2048 Jan 17 09:30 cpsemd.21704.core.gz",
                "-rw-r--r-- 1 admin root 2048 Mar  3  2025 fwd.1.core.gz", "-rw-r--r-- 1 admin root 10 Jan 17 09:30 notes.txt"]
    history.events(usermode, history.Ctx(TZ, REF, "/var/log/dump/usermode"), out)
    rows = out.tables["events"]["rows"]
    assert (rows[0]["source"], rows[0]["kind"], rows[0]["Timestamp"]) == ("failed task", "Policy_Installation", ts(2026, 1, 18, 10, 15))
    assert [(r["source"], r["kind"]) for r in rows[1:]] == [("core dump", "cpsemd"), ("core dump", "fwd")]
    assert rows[1]["Timestamp"] == ts(2026, 1, 17, 9, 30) and rows[2]["Timestamp"] == ts(2025, 3, 3, 0, 0)


# ---------------------------------------------------------------- machine time zone
@pytest.mark.parametrize("texts,want", [
    ({"Show Configuration": "set hostname x\nset timezone America / Argentina / Buenos_Aires\n"},
     ("America/Argentina/Buenos_Aires", "Show Configuration")),
    ({"/etc/sysconfig/clock": 'ZONE="/usr/share/zoneinfo/Europe/Helsinki"\nUTC=true\n'}, ("Europe/Helsinki", "/etc/sysconfig/clock")),
    ({"config/active": "hostname x\ntimezone Asia/Tokyo\n"}, ("Asia/Tokyo", "config/active")),
    ({}, ("Etc/GMT-3", "date offset")),
])
def test_machine_zone_sources_in_order(texts, want):
    assert history.machine_zone(lambda name: texts.get(name), "Wed Dec 16 11:52:55 GMT+0300 2026") == want


def test_machine_zone_defaults_to_utc():
    assert history.machine_zone(lambda name: None, "Thu Jan  1 10:00:00 IST 2026") == ("UTC", "")


# ---------------------------------------------------------------- the DB, end to end
def _info(tmp_path: Path) -> Path:
    L = build_lines()
    L += emb("/opt/CPsuite-R82/fw1/log/cpm.elg") + [
        f"19/01/26 10:0{i}:00,000  INFO cpm.commands.Server [main]: {HEAP.replace('90 %', f'{80 + i} %')}" for i in range(3)] + [""]
    L += emb("/opt/CPsuite-R82/fw1/log/api.csv") + [
        '2026-01-19,10:00:05 +0200,"admin","192.0.2.10","192.0.2.1",show-hosts,PASSED,130', ""]
    L += emb("/etc/sysconfig/clock") + ['ZONE="/usr/share/zoneinfo/Asia/Jerusalem"', ""]
    p = tmp_path / "h.info"
    p.write_text("\n".join(L) + "\n")
    return p


def test_build_writes_a_db_the_cpview_code_reads(tmp_path):
    info = _info(tmp_path)
    build_structure(info, tmp_path / "index.db")
    idx = IndexDB(tmp_path / "index.db", info)
    try:
        names = history.build(idx, tmp_path / "extras", {"Date": "Thu Jan  1 10:00:00 IST 2026"})
    finally:
        idx.close()
    assert names == [history.DB_NAME] and cpview.is_cpview_name(names[0])
    db = tmp_path / "extras" / names[0]
    sch = cpview.schema(db)
    tables = {t["name"]: t for t in sch["tables"]}
    assert {"java_heap", "api_calls", "api_calls_per_min"} <= set(tables)
    assert sch["range"][0] == ts(2026, 1, 19, 10, 0) and sch["range"][1] == ts(2026, 1, 19, 10, 2)
    cols = {c["name"]: c["type"] for c in tables["java_heap"]["columns"]}
    assert cols["used_pct"] == "REAL" and cols["process"] == "TEXT"
    s = cpview.series(db, "java_heap", "used_pct", identifier="process")
    assert [v for _, v in s["series"][0]["points"]] == [80, 81, 82]
    con = sqlite3.connect(db)
    assert con.execute("select count(*) from cpview_ref_table").fetchone() == (0,)
    con.close()


def test_build_returns_none_and_writes_nothing_without_history(tmp_path, modern_info):
    build_structure(modern_info, tmp_path / "index.db")
    idx = IndexDB(tmp_path / "index.db", modern_info)
    try:
        assert history.build(idx, tmp_path / "extras", {}) == []
    finally:
        idx.close()
    assert not (tmp_path / "extras" / history.DB_NAME).exists()


def _wait(c, eid):
    for _ in range(600):
        e = c.get(f"/api/entries/{eid}").json()
        if e["status"] in ("ready", "failed") and e["search_status"] in ("ready", "failed", "n/a"):
            return e
        time.sleep(0.05)
    raise AssertionError("indexing timed out")


def test_upload_gets_a_logs_history_source_and_added_logs_extend_it(tmp_path):
    info = _info(tmp_path)
    with TestClient(create_app(Settings(data_dir=tmp_path / "data", defaults_dir=None))) as c:
        r = c.post("/api/entries", params={"filename": "h.info"}, content=info.read_bytes())
        e = _wait(c, r.json()["id"])
        assert e["status"] == "ready", e.get("error")
        assert history.DB_NAME in e["cpview"] and e["facts"]["Timezone"] == "Asia/Jerusalem"
        ov = c.get(f"/api/entries/{e['id']}/cpview", params={"source": history.DB_NAME}).json()
        assert ov["zone"]["zone"] == "Asia/Jerusalem" and ov["zone"]["from"]
        before = c.get(f"/api/entries/{e['id']}/cpview/schema", params={"source": history.DB_NAME}).json()
        assert "sar_load" not in {t["name"] for t in before["tables"]}
        sar = ("Linux 4.18.0-test (mgmt-test-1) \t01/18/26 \t_x86_64_\t(4 CPU)\n\n"
               "00:00:01     runq-sz  plist-sz   ldavg-1   ldavg-5  ldavg-15   blocked\n"
               "00:10:01           1       300      0.50      0.40      0.30         0\n")
        r = c.post(f"/api/entries/{e['id']}/attachments", params={"filename": "sar_all_days_cpm_doctor_integrity_check_x.txt"},
                   content=sar.encode())
        assert r.status_code in (200, 201, 202), r.text
        for _ in range(200):
            e = c.get(f"/api/entries/{e['id']}").json()
            sch = c.get(f"/api/entries/{e['id']}/cpview/schema", params={"source": history.DB_NAME}).json()
            if e["status"] == "ready" and "sar_load" in {t["name"] for t in sch.get("tables", [])}:
                break
            time.sleep(0.05)
        else:
            raise AssertionError("added sar never reached the history DB")
        assert "java_heap" in {t["name"] for t in sch["tables"]}
        presets = c.get(f"/api/entries/{e['id']}/cpview", params={"source": history.DB_NAME}).json()
        names = {s["name"] for cat in presets.get("presets", []) for s in cat["series"]}
        assert "Java heap used % per process" in names and "CPU busy % per core" not in names


def test_prepare_refreshes_its_copy_when_the_database_is_rewritten(tmp_path):
    src = tmp_path / "history.cpview.db"
    for n, table in enumerate(("first", "second")):
        out = history.Out()
        out.add(table, {"Timestamp": 1000 + n, "v": 1.0})
        out.write(src)
        os.utime(src, (time.time() + 100 + n, time.time() + 100 + n))
        db = cpview.prepare(src.name, src, tmp_path / "cache", None)
        assert [t["name"] for t in cpview.schema(db)["tables"]] == [table]
