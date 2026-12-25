"""CloudGuard Controller report: cpstat vsec (the state now) and cloud_proxy.elg (each data center's history).
Made-up names and addresses in the real formats."""
from cpinfo_viewer import cloudguard, perf

CPSTAT = """vSEC Controller Status:                           on
Number of disconnected Data Centers:              2
Number of Data Centers:                           3
Number of imported Data Center objects:           2
Number of gateways enforcing Data Center objects: 1


Data Centers
-----------------------------------------------------------------------------
|Controller   |Type               |Status                                     |Imported Objects|Controller updates|
-----------------------------------------------------------------------------
|dc-vcenter   |VMWare vCenter     |Connectivity problem                       |               0|                 0|
|dc-feed-bad  |Generic Data Center|Feed content problem, since Thu 2026-12-24 20:00:08|        0|                 0|
|dc-feed      |Generic Data Center|Connected                                  |               2|                 2|
-----------------------------------------------------------------------------

Gateways Enforcing Data Center Objects
-------------------------------
|Name|IP|Version|Update status|
-------------------------------
|gw-test-1|192.0.2.1|R82|Succeeded|
-------------------------------
"""

PROXY = """Thu Dec 24 19:45:00 IST 2026 adding currentXmx=1g to vsec.conf from vsec_controller_start
24/12/26 19:46:00,622  INFO monitoring.smartlog.LogsWsImpl [main]: Log {"severity":"0","product":"CloudGuard IaaS","calc_desc":"CloudGuard Controller process is starting up."} was send to domain SMC User
24/12/26 19:46:05,000  INFO datacenter.service.CMSProxyImpl [qtp-1-1]: WebService CMSProxyImpl:OpenCMSConnectionAsync called with connectionPropertiesPairs size: 4, cmsObjectName: dc-vcenter,cmsTypeName: vCenter,domainId: x
24/12/26 19:47:10,963  INFO monitoring.smartlog.LogsWsImpl [scanner-GenericDataCenter-11]: Log {"severity":"0","product":"CloudGuard IaaS","calc_desc":"Mapping of Generic Data Center 'dc-feed' (URL: http://192.0.2.9:80/feed.json) finished."} was send to domain SMC User
24/12/26 19:47:11,100  INFO monitoring.smartlog.LogsWsImpl [scanner-GenericDataCenter-22]: Log {"severity":"0","product":"CloudGuard IaaS","calc_desc":"Mapping of Generic Data Center 'dc-feed-bad' (URL: http://192.0.2.9:80/bad.json) finished."} was send to domain SMC User
24/12/26 19:48:11,120 ERROR scanner.ctf.CTFScanner [scanner-GenericDataCenter-22]: failed to read json file: Missing value at 1 [character 2 line 1]
24/12/26 19:48:11,127  INFO monitoring.smartlog.LogsWsImpl [scanner-GenericDataCenter-22]: Log {"severity":"3","product":"CloudGuard IaaS","data_center_name":"'dc-feed-bad' (URL: http://192.0.2.9:80/bad.json)","calc_desc":"Mapping of Generic Data Center failed, File content is invalid JSON input.. Next mapping is in 64 seconds."} was send to domain SMC User
24/12/26 19:49:15,132  INFO monitoring.smartlog.LogsWsImpl [scanner-GenericDataCenter-22]: Log {"severity":"3","product":"CloudGuard IaaS","data_center_name":"'dc-feed-bad' (URL: http://192.0.2.9:80/bad.json)","calc_desc":"Mapping of Generic Data Center failed, File content is invalid JSON input.. Next mapping is in 74 seconds."} was send to domain SMC User
24/12/26 19:49:20,000 ERROR util.certificate.CertificatesHelper [scanner-vCenter-33]: Error while getting certificate from 192.0.2.50, attempt 1/5
24/12/26 19:49:21,000 ERROR util.certificate.CertificatesHelper [scanner-vCenter-33]: Error while getting certificate from 192.0.2.50, attempt 2/5
24/12/26 19:49:30,000  INFO monitoring.smartlog.LogsWsImpl [scanner-vCenter-33]: Log {"severity":"3","product":"CloudGuard IaaS","data_center_name":"[dc-vcenter]","calc_desc":"Mapping of Data Center [dc-vcenter] failed."} was send to domain SMC User
	at java.lang.Thread.run(Thread.java:822)
"""


def report(**sections):
    names = {"cpstat": "cpstat vsec", "proxy": "/opt/CPsuite-R82/fw1/log/cloud_proxy.elg",
             "old": "/opt/CPsuite-R82/fw1/log/cloud_proxy.elg.1", "dup": "/opt/CPsuite-R82/fw1/log/cloud_proxy.elg"}
    return cloudguard.report(perf.Finder((i, names[k], v.splitlines()) for i, (k, v) in enumerate(sections.items(), 1)))


def test_cpstat_state_counts_and_gateways():
    r = report(cpstat=CPSTAT)
    assert r["controller"]["status"] == "on" and r["controller"]["counts"]["Number of Data Centers"] == "3"
    dc = {d["name"]: d for d in r["datacenters"]}
    assert dc["dc-feed-bad"]["status"] == "Feed content problem" and dc["dc-feed-bad"]["since"] == "Thu 2026-12-24 20:00:08"
    assert dc["dc-feed"]["imported"] == 2 and dc["dc-feed"]["health"] == "ok" and dc["dc-vcenter"]["health"] == "bad"
    assert r["gateways"] == [{"name": "gw-test-1", "ip": "192.0.2.1", "version": "R82", "update_status": "Succeeded"}]


def test_proxy_history_per_data_center():
    r = report(cpstat=CPSTAT, proxy=PROXY)
    dc = {d["name"]: d for d in r["datacenters"]}
    bad = dc["dc-feed-bad"]
    assert bad["url"] == "http://192.0.2.9:80/bad.json" and bad["failures"] == 2
    assert bad["last_success"] == "2026-12-24 19:47:11" and bad["failing_since"] == "2026-12-24 19:48:11"
    assert bad["last_failure"] == "2026-12-24 19:49:15"
    assert bad["reasons"] == [["File content is invalid JSON input", 2]]
    assert bad["errors"] == [["failed to read json file: Missing value at N [character N line N]", 1]]
    vc = dc["dc-vcenter"]
    assert vc["type"] == "VMWare vCenter" and vc["failures"] == 1 and vc["last_success"] is None
    assert vc["errors"] == [["Error while getting certificate from <ip>, attempt N/N", 2]]
    assert dc["dc-feed"]["failures"] == 0 and dc["dc-feed"]["last_success"] == "2026-12-24 19:47:10"
    assert r["controller"]["starts"] == ["2026-12-24 19:46:00"]
    assert [e[1] for e in bad["timeline"]] == ["ok", "fail", "fail"]


def test_log_only_rotations_in_order_and_copies_once():
    old = PROXY.replace("24/12/26", "23/12/26")
    r = report(old=old, proxy=PROXY, dup=PROXY)        # no cpstat: the data centers come from the log alone
    dc = {d["name"]: d for d in r["datacenters"]}
    assert dc["dc-feed-bad"]["failures"] == 4 and dc["dc-feed-bad"]["first_failure"] == "2026-12-23 19:48:11"
    assert dc["dc-feed-bad"]["status"] == "Failing" and dc["dc-feed"]["status"] == "Mapping finished"
    assert dc["dc-vcenter"]["type"] == "vCenter"


def test_nothing_without_sources():
    assert report() is None


TESTCONN = """24/12/26 19:40:00,000 ERROR scanner.util.DcScannerUtils [qtp-1-9]: Exception while connecting to [http://192.0.2.9:80/feed.json]. Return connectivity problem.
24/12/26 19:40:00,100 ERROR datacenter.x.Y [qtp-1-9]: failed to get stream from server
24/12/26 19:52:00,000 ERROR scanner.util.DcScannerUtils [scanner-GenericDataCenter-11]: Exception while connecting to 'dc-feed' (URL: http://192.0.2.9:80/feed.json). Return invalid CTF feed content problem.
24/12/26 19:52:00,001 ERROR scanner.ctf.CTFScanner [scanner-GenericDataCenter-11]: failed to read json file: Missing value at 3 [character 4 line 1]
24/12/26 19:52:00,002  INFO monitoring.smartlog.LogsWsImpl [scanner-GenericDataCenter-11]: Log {"severity":"3","product":"CloudGuard IaaS","data_center_name":"'dc-feed' (URL: http://192.0.2.9:80/feed.json)","calc_desc":"Mapping of Generic Data Center failed, File content is invalid JSON input.. Next mapping is in 64 seconds."} was send to domain SMC User
"""


def test_recovered_test_connections_and_restated_errors():
    r = report(cpstat=CPSTAT, proxy=PROXY + TESTCONN)
    dc = {d["name"]: d for d in r["datacenters"]}
    assert not any(n.startswith("http") for n in dc)                  # a Test Connection run is not a data center
    feed = dc["dc-feed"]                                               # failed once, cpstat says Connected now
    assert feed["failures"] == 1 and feed["failing_since"] is None and feed["recovered_after"] == "2026-12-24 19:52:00"
    assert feed["errors"] == [["failed to read json file: Missing value at N [character N line N]", 1]]


def test_a_longer_copy_at_another_path_counts_once():
    later = PROXY + TESTCONN                     # the controller archive's copy, taken later, holds the cpinfo's lines
    f = perf.Finder([(1, "/opt/CPsuite-R82/fw1/log/cloud_proxy.elg", PROXY.splitlines()),
                     (2, "cloud_proxy.elg", later.splitlines())])
    dc = {d["name"]: d for d in cloudguard.report(f)["datacenters"]}
    assert dc["dc-feed-bad"]["failures"] == 2 and dc["dc-feed"]["failures"] == 1
