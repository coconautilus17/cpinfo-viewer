"""SmartEvent / management log history: solr, journal.csv, smartview-service, RFL errors, cpsead/cpsemd stalls,
log_indexer and Log Exporter rates, RAD flows, transaction-lock warnings. Made-up lines in the real formats."""
from tests.test_history_sources import REF, TZ, history, rows, run, ts

SOLR = """2026-12-24T01:44:40,706 INFO  [qtp1-1] org.apache.solr.core.SolrCore.execute:2 - [audit_2026]  webapp=/solr path=/select params={q=*} hits=198 status=0 QTime=52
2026-12-24T01:44:41,100 INFO  [qtp1-2] org.apache.solr.core.SolrCore.execute:2 - [audit_2026]  webapp=/solr path=/select params={q=*} hits=1 status=0 QTime=10
2026-12-24T01:44:59,000 INFO  [qtp1-3] org.apache.solr.core.SolrCore.execute:2 - [firewallandvpn_2026]  webapp=/solr path=/select params={} hits=0 status=500 QTime=900
2026-12-24T01:45:02,000 INFO  [qtp1-4] org.apache.solr.core.SolrCore.execute:2 - [audit_2026]  webapp=/solr path=/admin/ping params={} status=0 QTime=1
2026-12-24T01:46:00,000 INFO  [main] org.apache.solr.servlet.SolrDispatchFilter.init:1 - Logging initialized
  a continuation line without a timestamp
2026-12-24T01:46:01,000 INFO  [main] org.apache.solr.core.CoreContainer.load:1 - Loading core: audit_2026
2026-12-24T01:46:05,000 ERROR [qtp1-9] org.apache.solr.handler.RequestHandlerBase.log:148 - SolrException: IOException talking to server at: https://192.0.2.60:8211
"""


def test_solr_requests_per_minute_and_events():
    out = run(history.solr, SOLR)
    r = {(x["series"], x["Timestamp"]): x for x in rows(out, "solr_requests")}
    a = r[("audit /select", ts(2026, 12, 24, 1, 44))]
    assert a["count"] == 2 and a["qtime_max"] == 52 and a["errors"] == 0
    assert r[("firewallandvpn /select", ts(2026, 12, 24, 1, 44))]["errors"] == 1
    assert ("audit /admin/ping", ts(2026, 12, 24, 1, 45)) in r
    kinds = {e["kind"] for e in rows(out, "events")}
    assert {"solr start", "core load", "solr error"} <= kinds


JOURNAL = '''Time,Type,Request Id,Client,Queried Data,Solr Results Number,Total Time (ms),Response Time (ms)
"2026-11-29 16:55:14,933","Response","r1","NewSmartLog","<q>
 multi line</q>","7","7953","133"
"2026-11-29 16:55:15,000","Request","r2","NewSmartLog","x","","",""
'''


def test_journal_csv_responses():
    out = run(history.journal, JOURNAL)
    (r,) = rows(out, "rfl_queries")
    assert r["client"] == "NewSmartLog" and r["total_ms"] == 7953 and r["response_ms"] == 133 and r["results"] == 7
    assert r["Timestamp"] == ts(2026, 11, 29, 16, 55, 14)


SMARTVIEW = """2026-12-23 12:43:39,605  INFO   [Amon WS Worker] (SQLConnector.java:7) - --- SQL Query duration: 1 ms. ---
2026-12-23 12:43:50,605  INFO   [Amon WS Worker] (SQLConnector.java:7) - --- SQL Query duration: 30 ms. ---
2026-12-23 12:44:00,605  INFO   [Amon WS Worker] (SQLConnector.java:7) - other line
"""


def test_smartview_sql_per_minute():
    (r,) = rows(run(history.smartview_sql, SMARTVIEW), "smartview_sql")
    assert r["Timestamp"] == ts(2026, 12, 23, 12, 43) and r["count"] == 2 and r["ms_max"] == 30


RFL = """2026-12-18 17:53:31,158 ERROR [pool-1-thread-5] com.checkpoint.rfl.ServerConnectivityTask.printPingErrorMessage:2 - ping failed for server. ObjID: [55dd'], IP Address: [192.0.2.60], Port: [8211], Local IP:
2026-12-18 17:53:40,000 ERROR [pool-1-thread-6] com.checkpoint.rfl.ServerConnectivityTask.printPingErrorMessage:2 - ping failed for server. ObjID: [55dd'], IP Address: [192.0.2.60], Port: [8211], Local IP:
2026-12-18 17:54:00,000 ERROR [pool-1-thread-7] com.checkpoint.rfl.X.y:2 - Failed to validate server certificate
2026-12-18 17:55:00,000 ERROR [pool-1-thread-8] com.checkpoint.rfl.X.y:2 - Error while handling request to [ls-test-1]
"""


def test_rfl_errors_counted_per_minute():
    ev = rows(run(history.rfl_errors, RFL), "events")
    ping = [e for e in ev if e["kind"] == "solr shard unreachable"]
    assert len(ping) == 1 and ping[0]["n"] == 2 and ping[0]["detail"] == "192.0.2.60"
    assert {e["kind"] for e in ev} == {"solr shard unreachable", "sic cert invalid", "log server request failed"}


def test_cpsead_cpsemd_stalls_per_minute():
    text = ("[CPSEAD 21291]@sme-test-1[16 Dec 10:18:48] Warning:cp_timed_blocker_handler: A handler [0x1] blocked for 60 seconds.\n"
            "[CPSEAD 21291]@sme-test-1[16 Dec 10:18:50] Warning:cp_timed_blocker_handler: A handler [0x2] blocked for 20 seconds.\n")
    (e,) = rows(run(history.se_blocked, text, path="/opt/CPrt-R82/log/cpsead.elg"), "events")
    assert e["source"] == "cpsead" and e["n"] == 2 and e["detail"] == "max 60 s"
    assert any(rx.search("/opt/CPrt-R82/log/cpsemd.elg.3") and fn is history.se_blocked for rx, fn in history.CONVERTERS)


INDEXER = """[3995073344][17 Dec 11:16:44] Files read rate [log] : Current=10 Avg=4 MinAvg=0 Total=1269 buffers (0/0/14/0)
[3995073344][17 Dec 11:16:49] Files read rate [log] : Current=20 Avg=6 MinAvg=0 Total=1270 buffers (0/0/14/0)
[3923753792][17 Dec 11:16:49] Files read rate [adtlog] : Current=0 Avg=0 MinAvg=0 Total=1528 buffers (0/0/14/0)
[4000][10 Dec  6:46:44] refreshCpViewData::update Exporter: siem-1, Index: 0, Rate: 67 logs/sec, Size: 58936 bytes/sec
"""


def test_exporter_rate_as_r82_writes_it():
    line = ("[4148321088][24 Dec 21:17:33] refreshCpViewData::Writing rate and size to shared memory - Exporter: siem-2, "
            "Index: 0, Rate: 7 logs/sec, Size: 4331 bytes/sec, Logs in this interval: 461, Total exported: 461")
    (x,) = rows(run(history.indexer_rates, line, path="/opt/CPrt-R82/log_exporter/targets/siem-2/log/log_indexer.elg"), "exporter_rate")
    assert x["exporter"] == "siem-2" and x["logs_s"] == 7 and x["bytes_s"] == 4331 and x["logs_interval"] == 461


def test_indexer_and_exporter_rates_with_the_domain():
    out = run(history.indexer_rates, INDEXER, path="/opt/CPmds-R82/customers/CMA-1/CPrt-R82/log_indexer/log/log_indexer.elg")
    r = {x["log"]: x for x in rows(out, "indexer_rate")}
    assert r["CMA-1 log"]["current"] == 20 and r["CMA-1 log"]["avg"] == 6     # the minute's last value
    (x,) = rows(out, "exporter_rate")
    assert x["exporter"] == "CMA-1 siem-1" and x["logs_s"] == 67 and x["bytes_s"] == 58936
    assert x["Timestamp"] == ts(2026, 12, 10, 6, 46)


RAD = """timestamp,flow_status,error_msg,service,flow_duration,curl_total_time,curl_nretries,active_flows
1767261600:123456,Success,,urlf,0.5,0.4,0,3
1767261601:0,Error,Couldn't resolve host name,urlf,2.0,1.9,2,4
"""


def test_rad_flows():
    r = rows(run(history.rad_flows, RAD), "rad_flows")
    assert [x["error"] for x in r] == [0, 1] and r[1]["retries"] == 2 and r[0]["service"] == "urlf"


TXLOCK = """===============================================================================================================
18/12/2026 18:41:16,663 IST Lock was acquired while transaction was active. method:ObjectCrudSvcImpl.delete web-method:null Stacktrace:
java.lang.Throwable
	at com.checkpoint.x.y(Y.java:45)
===============================================================================================================
18/12/2026 18:43:21,864 IST Lock was acquired while transaction was active. method:ObjectCrudSvcImpl.delete web-method:null Stacktrace:
========================================================================================
23/12/2026 22:58:35,870 IST Transaction ended with no actual database access. Trace:
java.lang.Throwable
"""


def test_tx_lock_warnings_per_hour_by_method():
    ev = rows(run(history.tx_locks, TXLOCK), "events")
    d = {(e["kind"], e["detail"]): e["n"] for e in ev}
    assert d[("lock in transaction", "ObjectCrudSvcImpl.delete")] == 2
    assert d[("transaction without database access", "")] == 1
    assert {e["Timestamp"] for e in ev if e["detail"]} == {ts(2026, 12, 18, 18, 0)}


def test_paths():
    want = {"/opt/CPrt-R82/log/solr.log.2": history.solr, "/opt/CPrt-R82/log/journal.csv": history.journal,
            "/opt/CPrt-R82/log/smartview-service.log.1": history.smartview_sql,
            "/opt/CPrt-R82/log/RFL.log": history.rfl_errors,
            "/opt/CPrt-R82/log_exporter/targets/siem-1/log/log_indexer.elg": history.indexer_rates,
            "/var/log/rad_events/rad_flows.csv": history.rad_flows,
            "/opt/CPsuite-R82/fw1/log/incorrect-tx-locks.elg": history.tx_locks,
            "/opt/CPsuite-R82/fw1/log/inactive-tx.elg": history.tx_locks}
    for path, fn in want.items():
        assert fn in [f for rx, f in history.CONVERTERS if rx.search(path)], path
