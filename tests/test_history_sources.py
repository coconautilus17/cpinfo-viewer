"""More Logs history sources: syslog messages, policy installs, failovers, postgres, Spark dmesg, fwm blocked
handlers. All lines made up, in the formats these logs use."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from cpinfo_viewer import history

TZ = ZoneInfo("Asia/Jerusalem")
REF = date(2026, 12, 23)


def ts(y, mo, d, h, mi, s=0, tz=TZ):
    return int(datetime(y, mo, d, h, mi, s, tzinfo=tz).timestamp())


def run(fn, text, path="x", boot=None):
    out = history.Out()
    fn(text.splitlines(), history.Ctx(TZ, REF, path, boot), out)
    return out


def rows(out, table):
    return out.tables.get(table, {}).get("rows", [])


# ---------------------------------------------------------------- /var/log/messages
MESSAGES = """Dec 16 23:32:08 2026 gw-test-1 xpand[10870]: Configuration changed from localhost by user admin
Dec 16 23:32:09 2026 gw-test-1 kernel:e1000: eth1 NIC Link is Down
Dec 16 23:32:10 2026 gw-test-1 kernel: [fw4_1];CLUS-110305-1: State change: ACTIVE -> ACTIVE(!) | Reason: Interface eth1 is down (Cluster Control Protocol packets are not received)
Dec 16 23:32:31 2026 gw-test-1 kernel: [fw4_1];CLUS-120105-1: Cluster policy installation finished - no change was done
Dec 16 23:35:00 2026 gw-test-1 spike_detective: spike info: type: cpu, cpu core: 3, top consumer: fw_worker_3, start time: 16/12/26 23:32:31, spike duration (sec): 158, initial cpu usage: 81, average cpu usage: 72, perf taken: 0
Dec 16 23:36:00 2026 gw-test-1 sshd[4242]: message repeated 5 times: [ Failed password for invalid user test from 192.0.2.50 port 5555 ssh2]
Dec 16 23:37:00 2026 gw-test-1 kernel: ata1: SATA link down (SStatus 0 SControl 300)
Dec 16 23:38:00 2026 gw-test-1 cpd[3333]: segfault at 0 ip 00007f sp 00007f error 4 in libc.so.6
Dec 16 23:39:00 2026 gw-test-1 kernel: INFO: task redis-server:14025 blocked for more than 122 seconds.
Nov 30 10:00:00 gw-test-1 ntpd[77]: Peer 192.0.2.9 is unreachable
"""


def test_messages_events_spikes_and_repeats():
    out = run(history.messages, MESSAGES, "/var/log/messages")
    ev = [(r["Timestamp"], r["kind"], r["n"]) for r in rows(out, "events")]
    assert (ts(2026, 12, 16, 23, 32, 9), "link down", 1) in ev
    assert (ts(2026, 12, 16, 23, 32, 10), "cluster state", 1) in ev
    assert (ts(2026, 12, 16, 23, 32, 31), "cluster policy", 1) in ev
    assert (ts(2026, 12, 16, 23, 36), "auth failure", 5) in ev           # "message repeated 5 times" counts 5
    assert (ts(2026, 12, 16, 23, 38), "segfault", 1) in ev and (ts(2026, 12, 16, 23, 39), "hung task", 1) in ev
    assert (ts(2026, 11, 30, 10, 0), "ntp", 1) in ev                     # no year in the line: the entry's
    st = next(r for r in rows(out, "events") if r["kind"] == "cluster state")
    assert st["detail"] == "ACTIVE -> ACTIVE(!) · Interface eth1 is down (Cluster Control Protocol packets are not received)"
    assert {r["source"] for r in rows(out, "events")} == {"messages"}
    assert not any("Configuration changed" in r["detail"] or "SATA" in r["detail"] for r in rows(out, "events"))
    sp = rows(out, "spike_events")
    assert [(r["Timestamp"], r["process"], r["duration_sec"], r["avg_cpu"], r["peak_cpu"], r["core_or_thread"]) for r in sp] == [
        (ts(2026, 12, 16, 23, 32, 31), "fw_worker_3", 158.0, 72.0, 81.0, "3")]


def test_spark_messages_layout():
    line = "2026 Nov 21 10:44:48 spark-test-1 kern.warning kernel: [fw4_0];CLUS-210300-1: State change: STANDBY -> DOWN | Reason: Interface LAN2 is down\n"
    ev = rows(run(history.messages, line, "/var/log/messages"), "events")
    assert [(r["Timestamp"], r["kind"]) for r in ev] == [(ts(2026, 11, 21, 10, 44, 48), "cluster state")]


def test_a_spike_in_both_messages_and_the_csv_is_counted_once():
    out = history.Out()
    ctx = history.Ctx(TZ, REF, "x")
    history.messages(MESSAGES.splitlines(), ctx, out)
    csv = ("spike_start_time,spike_type,cpu_core_or_thread_id,thread_name,spike_duration_sec,initial_cpu_usage,"
           f"average_cpu_usage,perf_taken,perf_top_funcs\n{ts(2026, 12, 16, 23, 32, 31)},cpu,3,fw_worker_3,158,81,72,0,\n")
    history.spikes(csv.splitlines(), ctx, out)
    assert len(rows(out, "spike_events")) == 1


# ---------------------------------------------------------------- policy installs
INSTALL_MGMT = """23/12/26 10:00:00,100  INFO com.checkpoint.PolicyInstallationSvcImpl.installPolicy:1 [x]: Starting policy installation for domain 'SMC User' (id: 1) by administrator 'admin', session id: 9
Security Gateway policy installed successfully on gw-test-1...
Security Gateway policy installation failed for Security Gateway gw-test-2
Installation failed. Reason: TCP connectivity failure ( port = 18191 )
**##PERF_MSG_IDENTIFY##** {"duration_data":[{"duration":6.82,"name":"duration_of_fw_loader#gw-test-1"},{"duration":3.5,"name":"policy_compilation#x"}]}
23/12/26 10:00:40,000  INFO com.checkpoint.PolicyInstallationSvcImpl.doInitializedInstallPolicy:2 [x]: Completed policy installation
23/12/26 11:00:00,000  INFO com.checkpoint.PolicyInstallationSvcImpl.installPolicy:1 [x]: Starting policy installation for domain 'SMC User' (id: 1) by administrator 'alice', session id: 10
"""


def test_management_policy_installs_with_phases_and_an_unfinished_one():
    out = run(history.install_mgmt, INSTALL_MGMT, "/opt/CPsuite-R82/fw1/log/install_policy.elg")
    pi = rows(out, "policy_installs")
    assert len(pi) == 2
    a = pi[0]
    assert (a["Timestamp"], a["domain"], a["admin"], a["duration_s"], a["ok"], a["failed"]) == (
        ts(2026, 12, 23, 10, 0), "SMC User", "admin", 40.0, 1, 1)
    assert a["targets"] == "gw-test-1, !gw-test-2" and a["reason"] == "TCP connectivity failure ( port = 18191 )"
    assert (a["fw_loader_s"], a["policy_compilation_s"]) == (6.82, 3.5)
    b = pi[1]
    assert b["admin"] == "alice" and b["duration_s"] is None and b["reason"] == "no end logged"
    ev = [(r["Timestamp"], r["source"], r["kind"]) for r in rows(out, "events")]
    assert ev == [(ts(2026, 12, 23, 10, 0), "policy", "install failed"), (ts(2026, 12, 23, 11, 0), "policy", "install, no end logged")]


def test_gateway_policy_fetch_history():
    text = ("Installation time: Tue Oct 27 03:08:50 2026\nInstallation result: Success\nPolicy directory: /opt/x\n"
            "Full command: fw fetchlocal -d /opt/x\n\nInstallation time: Wed Oct 28 04:00:00 2026\nInstallation result: Failure\n")
    ev = rows(run(history.install_gw, text, "/opt/CPsuite-R82/fw1/log/install_policy_history_fw.elg"), "events")
    assert [(r["Timestamp"], r["source"], r["kind"]) for r in ev] == [
        (ts(2026, 10, 27, 3, 8, 50), "policy fetch", "Success"), (ts(2026, 10, 28, 4, 0), "policy fetch", "Failure")]
    assert ev[0]["detail"] == "fw: fw fetchlocal -d /opt/x"


# ---------------------------------------------------------------- failovers
def test_failover_history_and_maestro_states():
    fo = (" No. Time:                     Transition:           CPU:  Reason:\n"
          "  1  Wed Dec  3 12:34:56 2026  Member 1 -> Member 2    0    ADMIN_DOWN PNOTE\n")
    ev = rows(run(history.failovers, fo, "Cluster failover history (cphaprob -h show_failover)"), "events")
    assert [(r["Timestamp"], r["source"], r["kind"], r["detail"]) for r in ev] == [
        (ts(2026, 12, 3, 12, 34, 56), "failover", "failover", "Member 1 -> Member 2 · ADMIN_DOWN PNOTE")]
    sp = "Tue Nov 18 12:34:56 2026: VS_0 : Member 1_01 changed from LOST --> INIT. Reason: FULLSYNC PNOTE - Boot.\n"
    ev = rows(run(history.failovers, sp, "/var/log/sp_failover_data"), "events")
    assert [(r["kind"], r["detail"]) for r in ev] == [("state change", "VS_0 Member 1_01: LOST -> INIT · FULLSYNC PNOTE - Boot")]


# ---------------------------------------------------------------- postgres
PG = """2026-12-14 10:44:26.237 IST 47178 32740203 13/28714 LOG:  duration: 18571.648 ms  execute S_1: select restore_table($1)
2026-12-14 10:45:00.000 IST 47178 0  LOG:  checkpoint complete: wrote 10 buffers (0.1%); total=2.500 s; sync files=3
2026-12-14 10:46:00.000 IST 47178 0  LOG:  checkpoints are occurring too frequently (3 seconds apart)
2026-12-14 10:47:00.000 IST 43000 0 3/4 ERROR:  duplicate key value violates unique constraint "x_pkey" id 17
2026-12-14 10:47:30.000 IST 43000 0 3/4 ERROR:  duplicate key value violates unique constraint "x_pkey" id 18
ERROR:  duplicate key value violates unique constraint "x_pkey" id 18
2026-12-14 10:48:00.000 UTC 42954 0  LOG:  database system is ready to accept connections
2026-07-01 12:00:00.000 IDT 1 0  LOG:  deadlock detected
2026-12-14 10:49:00.000 CET 1 0  FATAL:  database "monitoring" does not exist
"""


def test_postgres_slow_statements_checkpoints_events_and_its_own_zone():
    out = run(history.postgres, PG, "/opt/CPsuite-R82/fw1/log/postgres.elg")
    assert [(r["Timestamp"], r["ms"]) for r in rows(out, "pg_slow")] == [(ts(2026, 12, 14, 10, 44, 26), 18571.648)]
    assert rows(out, "pg_slow")[0]["statement"].startswith("execute S_1: select restore_table")
    assert [(r["Timestamp"], r["total_s"]) for r in rows(out, "pg_checkpoint")] == [(ts(2026, 12, 14, 10, 45), 2.5)]
    ev = {(r["kind"], r["Timestamp"], r["n"]) for r in rows(out, "events")}
    assert ("checkpoints too frequent", ts(2026, 12, 14, 10, 46), 1) in ev
    hour = ts(2026, 12, 14, 10, 0)
    assert ("error", hour, 2) in ev                                     # one template, two lines, one row per hour
    err = next(r for r in rows(out, "events") if r["kind"] == "error")
    assert err["detail"] == 'duplicate key value violates unique constraint "…" id N'
    assert ("restart", ts(2026, 12, 14, 10, 48, tz=ZoneInfo("UTC")), 1) in ev       # UTC: postgres' own zone
    assert ("deadlock", ts(2026, 7, 1, 12, 0), 1) in ev                  # IDT: the machine zone's summer name
    assert ("fatal", ts(2026, 12, 14, 10, 0), 1) in ev                   # CET is not this machine's: machine zone
    assert {r["source"] for r in rows(out, "events")} == {"postgres"}


# ---------------------------------------------------------------- Spark dmesg, fwm
def test_spark_dmesg_times_from_boot():
    boot = ts(2026, 12, 1, 0, 0)
    text = ("[ 3600.123456] [fw4_0];CLUS-210300-1: State change: STANDBY -> DOWN | Reason: Interface LAN2 is down\n"
            "[ 3700.000000] usb 1-1: new device\n")
    ev = rows(run(history.dmesg, text, "Dmesg output", boot), "events")
    assert [(r["Timestamp"], r["source"], r["kind"]) for r in ev] == [(boot + 3600, "dmesg", "cluster state")]
    assert ev[0]["detail"].startswith("about: STANDBY -> DOWN")
    assert rows(run(history.dmesg, text, "Dmesg output", None), "events") == []      # no boot time: nothing


def test_boot_time_from_uptime():
    when = datetime(2026, 12, 23, 22, 0)
    assert history.boot_time(when, "up 102 days, 21:41", TZ) == ts(2026, 9, 12, 1, 19)     # elapsed time, across DST
    assert history.boot_time(when, "22:00:00 up 24 min,  1 user", TZ) == ts(2026, 12, 23, 21, 36)
    assert history.boot_time(when, "", TZ) is None


def test_fwm_blocked_handlers():
    text = "[FWM 32387]@mgmt-test-1[3 Dec 11:03:38] Warning:cp_timed_blocker_handler: A handler [0x7f00] blocked for 5 seconds.\n"
    ev = rows(run(history.fwm_blocked, text, "/opt/CPsuite-R82/fw1/log/fwm.elg"), "events")
    assert [(r["Timestamp"], r["source"], r["kind"], r["detail"]) for r in ev] == [
        (ts(2026, 12, 3, 11, 3, 38), "fwm", "blocked handler", "5 s")]


def test_routes_pick_the_new_converters():
    want = {"/var/log/messages": history.messages, "/var/log/messages.3": history.messages,
            "/opt/CPsuite-R82/fw1/log/install_policy.elg": history.install_mgmt,
            "/opt/CPsuite-R82/fw1/log/install_policy_history_fw.elg": history.install_gw,
            "Cluster failover history (cphaprob -h show_failover)": history.failovers,
            "/var/log/sp_failover_data": history.failovers, "/opt/CPsuite-R82/fw1/log/postgres.elg": history.postgres,
            "Dmesg output": history.dmesg, "/opt/CPsuite-R82/fw1/log/fwm.elg": history.fwm_blocked}
    for path, fn in want.items():
        assert next((f for rx, f in history.CONVERTERS if rx.search(path)), None) is fn, path
    assert next((f for rx, f in history.CONVERTERS if rx.search("/var/log/dmesg")), None) is None    # Gaia dmesg: skipped


def test_install_targets_drop_the_blade_tail_and_an_exception_is_the_reason():
    text = """03/12/26 20:47:08,230  INFO x.PolicyInstallationSvcImpl.installPolicy:1 [q]: Starting policy installation for domain 'SMC User' (id: 1) by administrator 'WEB_API', session id: 2
  Security Gateway policy installed successfully on gw-test-1...&CURRENTVERCMP
  Threat Prevention Policy installed successfully on gw-test-1...&ANTIMALWARE_CURRENTVERCMP
03/12/26 20:47:24,068  INFO x.PolicyInstallationSvcImpl.doInitializedInstallPolicy:707 [u]: Completed policy installation
02/12/26 17:09:27,371  INFO x.PolicyInstallationSvcImpl.installPolicy:1 [q]: Starting policy installation for domain 'SMC User' (id: 1) by administrator 'WEB_API', session id: 3
02/12/26 17:09:27,387 ERROR x.PolicyInstallationSvcImpl.separateRequestToTasks:3293 [u]: Throwing exception com.checkpoint.x.InvalidArgumentException: Request does not contain targets
\tat com.checkpoint.x.PolicyInstallationSvcImpl.separateRequestToTasks(PolicyInstallationSvcImpl.java:3059)
02/12/26 17:09:27,405  INFO x.PolicyInstallationSvcImpl$1AsyncRunner.call:10 [u]: Completed asynchronous policy installation task
"""
    out = run(history.install_mgmt, text)
    ok, bad = rows(out, "policy_installs")
    assert ok["targets"] == "gw-test-1, gw-test-1" and ok["ok"] == 2
    assert bad["reason"] == "InvalidArgumentException: Request does not contain targets"
    assert [(r["kind"], r["Timestamp"]) for r in rows(out, "events")] == [("install failed", ts(2026, 12, 2, 17, 9, 27))]


def test_a_log_in_the_cpinfo_and_in_an_added_archive_counts_once(tmp_path):
    from cpinfo_viewer import sectionstore  # noqa: F401  (the fake index below stands in for it)

    class S:
        def __init__(self, name, n): self.name, self.start, self.end, self.n = name, 0, n, n

    a = "Dec 16 23:32:09 2026 gw-test-1 kernel:e1000: eth1 NIC Link is Down\n" * 2
    b = a + "Dec 16 23:40:00 2026 gw-test-1 kernel:e1000: eth2 NIC Link is Down\n"
    texts = {"/var/log/messages": a, "/var/log/messages@src2": b}
    secs = [S(k, len(v)) for k, v in texts.items()]

    class Idx:
        def sections(self): return secs

    orig = history._lines
    history._lines = lambda idx, s: iter(texts[s.name].splitlines())
    try:
        names = history.build(Idx(), tmp_path, {"Timezone": "Asia/Jerusalem", "Date": "2026-12-23 10:00:00"})
    finally:
        history._lines = orig
    import sqlite3
    con = sqlite3.connect(tmp_path / names[0])
    got = con.execute("select detail, count(*) from events group by detail order by detail").fetchall()
    assert got == [("eth1", 2), ("eth2", 1)]        # the repeated line inside a file stays; the copy does not double it
