"""CloudGuard data center objects: the data centers (cmsDump.C) and imported objects (cloudShadowObjectsDump.C) with
everything that identifies them, and their appearances and errors in cloud_proxy.elg. Made-up names in real formats."""
import json

from cpinfo_viewer import cgobjects, perf

BANNER = "------------------------------------------------------------------\n{}\n------------------------------------------------------------------\n"


def prop(display, name, value, typ="text"):
    return f"""			: (
				:AdminInfo ( :ClassName (cms_property_field) )
				:type ({typ})
				:display_name ("{display}")
				:name ({name})
				:value ({value})
				:group_name ("General")
			)
"""


def cms(name, uid, typ, *props):
    return f"""	: ({name}
		:AdminInfo (
			:chkpf_uid ("{{{uid}}}")
			:ClassName (cms)
			:LastModified ( :last_modified_utc (1798134406) )
			:name ({name})
		)
		:automatic_scanner (true)
		:cms_type ({typ})
		:property_fields (
{''.join(props)}		)
	)
"""


def shadow(name, uid, dc_uid, dc, cloud_name, cloud_id, ips, dyn=(), typ="vm", inner="Generic Data Object"):
    names = "".join(f"			: ({k})\n" for k, _ in dyn)
    vals = "".join(f'			: ("{v}")\n' for _, v in dyn)
    return f"""	: ("{name}"
		:AdminInfo (
			:chkpf_uid ("{{{uid}}}")
			:ClassName (cloud_shadow_object)
			:LastModified ( :last_modified_utc (1798134490) )
			:name ("{name}")
		)
		:exist_in_d_b (true)
		:cloud_name ({cloud_name})
		:ipaddr ("{ips}")
		:inner_object_type ("{inner}")
		:cms_uid (ReferenceObject
			:Uid ("{{{dc_uid}}}")
			:Name ({dc})
			:Table (NO_CPMI_TABLE)
		)
		:cloud_id ({cloud_id})
		:state (0)
		:cloud_type ({typ})
		:dynamic_properties_names (
{names}		)
		:dynamic_properties (
{vals}		)
	)
"""


U = {k: f"{i:08X}-0000-4000-8000-{i:012X}" for i, k in enumerate(["feed", "bad", "aws", "azure", "gcp", "vc", "web", "i1", "vm1", "g1"], 1)}
CMS = BANNER.format("/opt/CPsuite-R82/fw1/conf/cmsDump.C") + "(\n" + "".join([
    cms("dc-feed", U["feed"], "GenericDataCenter", prop("URL", "GDC_URL", "http://192.0.2.9:80/feed.json"), prop("Interval", "GDC_UPDATE_INTERVAL", "60")),
    cms("dc-feed-bad", U["bad"], "GenericDataCenter", prop("URL", "GDC_URL", "http://192.0.2.9:80/bad.json")),
    cms("dc-aws", U["aws"], "AWS", prop("Region", "AWS_REGION", "eu-west-1"), prop("Secret Key", "AWS_SECRET_KEY", "s3cr3t-value", "password")),
    cms("dc-azure", U["azure"], "Azure", prop("Subscription", "AZURE_SUBSCRIPTION", "0b5ec0de-1111-4222-8333-444455556666")),
    cms("dc-gcp", U["gcp"], "GCP", prop("Project ID", "GCP_PROJECT", "demo-project-01")),
    cms("dc-vcenter", U["vc"], "vCenter", prop("Hostname", "VC_HOST", "192.0.2.50"), prop("Password", "VC_PASSWORD", "hunter2", "password")),
]) + ")\n"
WEB_ID = "e1b2c3d4-0001-4000-8000-000000000001"
SHADOW = BANNER.format("/opt/CPsuite-R82/fw1/conf/cloudShadowObjectsDump.C") + "(\n" + "".join([
    shadow("DC web-tier", U["web"], U["feed"], "dc-feed", "web-tier", f"CP_CFO__dc-feed__{WEB_ID}", "192.0.2.10, 192.0.2.32-192.0.2.63",
           [("ID", WEB_ID), ("Description", "Web tier"), ("Content", "192.0.2.10, 192.0.2.32-192.0.2.63")]),
    shadow("web-1", U["i1"], U["aws"], "dc-aws", "web-1", "i-0123456789abcdef0", "198.51.100.7",
           [("VPC", "vpc-0abc1234def567890"), ("Subnet", "subnet-0fedcba9876543210"), ("Security group", "sg-0a1b2c3d4e5f60718"),
            ("ARN", "arn:aws:ec2:eu-west-1:123456789012:instance/i-0123456789abcdef0")], inner="Instance"),
    shadow("vm-web1", U["vm1"], U["azure"], "dc-azure", "vm-web1",
           "/subscriptions/0b5ec0de-1111-4222-8333-444455556666/resourceGroups/rg-web/providers/Microsoft.Compute/virtualMachines/vm-web1",
           "203.0.113.4", inner="Virtual Machine"),
    shadow("gce-web", U["g1"], U["gcp"], "dc-gcp", "gce-web", "projects/demo-project-01/zones/europe-west1-b/instances/gce-web",
           "203.0.113.9", inner="Instance"),
]) + ")\n"
PROXY = BANNER.format("/opt/CPsuite-R82/fw1/log/cloud_proxy.elg") + f"""24/12/26 19:46:05,000  INFO datacenter.service.CMSProxyImpl [qtp-1-1]: WebService CMSProxyImpl:OpenCMSConnectionAsync called with connectionPropertiesPairs size: 4, cmsObjectName: dc-vcenter,cmsTypeName: vCenter,domainId: x
24/12/26 19:47:11,100  INFO monitoring.smartlog.LogsWsImpl [scanner-GenericDataCenter-22]: Log {{"severity":"0","product":"CloudGuard IaaS","calc_desc":"Mapping of Generic Data Center 'dc-feed-bad' (URL: http://192.0.2.9:80/bad.json) finished."}} was send to domain SMC User
24/12/26 19:47:43,856  INFO datacenter.service.CMSProxyImpl [qtp-1-41]: WebService CMSProxyImpl:getDCObjectById called with scannerProxyId: 1191128767,objectId: {WEB_ID}
24/12/26 19:47:43,857 ERROR datacenter.service.CMSProxyImpl [qtp-1-41]: Failed to get object by id: {WEB_ID} from DCRepository
com.checkpoint.datacenter.util.exception.CMSOperationException: Failed to get object by id: {WEB_ID} from DCRepository
	at com.checkpoint.datacenter.service.CMSProxyImpl.getDCObjectById(CMSProxyImpl.java:321) [cms.jar:?]
24/12/26 19:48:11,120 ERROR scanner.ctf.CTFScanner [scanner-GenericDataCenter-22]: failed to read json file: Missing value at 1 [character 2 line 1]
24/12/26 19:48:11,127  INFO monitoring.smartlog.LogsWsImpl [scanner-GenericDataCenter-22]: Log {{"severity":"3","product":"CloudGuard IaaS","data_center_name":"'dc-feed-bad' (URL: http://192.0.2.9:80/bad.json)","calc_desc":"Mapping of Generic Data Center failed, File content is invalid JSON input.. Next mapping is in 64 seconds."}} was send to domain SMC User
24/12/26 19:48:12,000  INFO datacenter.service.CMSProxyImpl [qtp-1-42]: WebService CMSProxyImpl:getDCObjectById called with scannerProxyId: 1191128767,objectId: CP_CFO__dc-feed__{WEB_ID}
24/12/26 19:49:15,132  INFO monitoring.smartlog.LogsWsImpl [scanner-GenericDataCenter-22]: Log {{"severity":"3","product":"CloudGuard IaaS","data_center_name":"'dc-feed-bad' (URL: http://192.0.2.9:80/bad.json)","calc_desc":"Mapping of Generic Data Center failed, File content is invalid JSON input.. Next mapping is in 74 seconds."}} was send to domain SMC User
24/12/26 19:49:20,000  WARN aws.scanner.AwsScanner [scanner-AWS-5]: Throttled while describing i-0123456789abcdef0 in vpc-0abc1234def567890
"""


def finder(*texts):
    items = []
    for i, t in enumerate(texts, 1):
        lines = t.splitlines()
        items.append((i, lines[1], lines))
    return perf.Finder(items)


def objs(*texts):
    r = cgobjects.objects(finder(*texts))
    return r, {o["name"]: o for o in r["objects"]}


def test_data_centers_and_imported_objects_from_the_dumps():
    r, o = objs(CMS, SHADOW)
    assert o["dc-feed"]["kind"] == "datacenter" and o["dc-feed"]["type"] == "GenericDataCenter" and o["dc-feed"]["children"] == 1
    assert o["dc-feed"]["uid"] == U["feed"] and ["URL", "http://192.0.2.9:80/feed.json"] in o["dc-feed"]["props"]
    web = o["DC web-tier"]
    assert web["kind"] == "imported" and web["datacenter"] == "dc-feed" and web["type"] == "Generic Data Object"
    assert web["ips"] == ["192.0.2.10", "192.0.2.32-192.0.2.63"] and web["cloud_id"] == f"CP_CFO__dc-feed__{WEB_ID}"
    assert ["Description", "Web tier"] in web["props"]
    assert r["counts"] == {"datacenter": 6, "imported": 4}


def test_secrets_are_never_returned():
    r, _ = objs(CMS, SHADOW)
    text = json.dumps(r)
    assert "s3cr3t-value" not in text and "hunter2" not in text
    assert "Secret Key" not in text and "Password" not in text


def test_cloud_provider_ids_are_named():
    _, o = objs(CMS, SHADOW)
    ids = lambda n: {(i["label"], i["value"]) for i in o[n]["ids"]}
    assert ("Feed object ID", WEB_ID) in ids("DC web-tier") and ("Object UID", U["web"]) in ids("DC web-tier")
    aws = ids("web-1")
    assert {("AWS instance", "i-0123456789abcdef0"), ("AWS VPC", "vpc-0abc1234def567890"), ("AWS subnet", "subnet-0fedcba9876543210"),
            ("AWS security group", "sg-0a1b2c3d4e5f60718"), ("AWS account", "123456789012"), ("AWS region", "eu-west-1")} <= aws
    az = ids("vm-web1")
    assert {("Azure subscription", "0b5ec0de-1111-4222-8333-444455556666"), ("Azure resource group", "rg-web"),
            ("Azure resource", "Microsoft.Compute/virtualMachines/vm-web1")} <= az
    assert {("GCP project", "demo-project-01"), ("GCP zone", "europe-west1-b"), ("GCP resource", "instances/gce-web")} <= ids("gce-web")
    assert ("AWS region", "eu-west-1") in ids("dc-aws")


def test_appearances_errors_and_since_when():
    _, o = objs(CMS, SHADOW, PROXY)
    web = o["DC web-tier"]
    assert web["appearances"] == 3 and web["errors"] == 1 and web["warnings"] == 0
    assert web["first_seen"] == "2026-12-24 19:47:43" and web["last_seen"] == "2026-12-24 19:48:12"
    (t,) = web["error_types"]
    assert t["text"] == "Failed to get object by id: <id> from DCRepository" and t["count"] == 1 and t["first"] == "2026-12-24 19:47:43"
    bad = o["dc-feed-bad"]
    types = {x["text"]: x for x in bad["error_types"]}
    assert types["File content is invalid JSON input"]["count"] == 2 and types["File content is invalid JSON input"]["last"] == "2026-12-24 19:49:15"
    assert "failed to read json file: Missing value at N [character N line N]" in types    # its scanner thread's own error
    assert bad["errors"] == 3 and bad["last_problem"] == "2026-12-24 19:49:15"
    aws = o["web-1"]
    assert aws["appearances"] == 1 and aws["warnings"] == 1 and aws["errors"] == 0
    assert o["dc-gcp"]["appearances"] == 0 and o["dc-gcp"]["first_seen"] is None


def test_an_objects_log_lines_point_at_their_section_line_with_the_trace_attached():
    f = finder(CMS, SHADOW, PROXY)
    r = cgobjects.objects(f)
    key = next(x["key"] for x in r["objects"] if x["name"] == "DC web-tier")
    log = cgobjects.log(f, key)
    assert log["name"] == "DC web-tier" and [x["level"] for x in log["lines"]] == ["INFO", "ERROR", "INFO"]
    err = log["lines"][1]
    assert err["sid"] == 3 and err["line"] == 7 and err["how"] == "named" and err["problem"] == "error"
    assert err["detail"][0].startswith("com.checkpoint.datacenter.util.exception.CMSOperationException") and len(err["detail"]) == 2
    assert err["type"] == "Failed to get object by id: <id> from DCRepository" and err["time"] == "2026-12-24 19:47:43"
    bad = next(x["key"] for x in r["objects"] if x["name"] == "dc-feed-bad")
    hows = {(x["text"][:20], x["how"]) for x in cgobjects.log(f, bad)["lines"]}
    assert ("failed to read json ", "thread") in hows
    assert cgobjects.log(f, "nope") is None


def test_overlapping_copies_of_the_log_count_once():
    _, o = objs(CMS, SHADOW, PROXY, PROXY.replace("/opt/CPsuite-R82/fw1/log/cloud_proxy.elg", "cgcontroller/cloud_proxy.elg"))
    assert o["DC web-tier"]["appearances"] == 3


def test_nothing_without_dumps_or_log():
    assert cgobjects.objects(finder(BANNER.format("/var/log/messages") + "x\n")) is None


def test_an_error_line_restating_a_failed_mapping_is_not_a_second_error():
    extra = PROXY + ("24/12/26 19:49:15,140 ERROR scanner.DcScanner [scanner-GenericDataCenter-22]: Mapping of Generic Data Center failed, "
                     "File content is invalid JSON input.. Next mapping is in 74 seconds.\n"
                     "24/12/26 19:49:16,000 ERROR scanner.util.DcScannerUtils [scanner-GenericDataCenter-22]: Exception while connecting to "
                     "'dc-feed-bad' (URL: http://192.0.2.9:80/bad.json). Return invalid CTF feed content problem.\n")
    _, o = objs(CMS, SHADOW, extra)
    bad = o["dc-feed-bad"]
    assert bad["errors"] == 4 and bad["appearances"] == 6
    assert {t["text"] for t in bad["error_types"]} == {
        "File content is invalid JSON input", "failed to read json file: Missing value at N [character N line N]",
        "Exception while connecting to 'dc-feed-bad' (URL: <url>). Return invalid CTF feed content problem."}


SCAN = BANNER.format("/opt/CPsuite-R82/fw1/log/cloud_proxy.elg.1") + f"""24/12/26 19:40:00,000  INFO aws.scanner.AwsScanner [scanner-AWS-5]: Instance i-0123456789abcdef0 interfaces [eni-0aaaabbbbccccdddd] security groups [sg-0a1b2c3d4e5f60718, sg-0ffffeeeeddddcccc]
24/12/26 19:40:01,000  INFO monitoring.smartlog.LogsWsImpl [scanner-AWS-5]: Log {{"severity":"0","product":"CloudGuard IaaS","calc_desc":"Mapping of Data Center [dc-aws] finished."}} was send to domain SMC User
24/12/26 19:40:02,000  INFO aws.scanner.AwsScanner [scanner-AWS-5]: Describing vpc-0123abcd4567ef890 subnet-0aaaa1111bbbb2222
24/12/26 19:40:03,000  INFO aws.scanner.AwsScanner [scanner-AWS-5]: Instance i-0123456789abcdef0 interfaces [eni-0aaaabbbbccccdddd]
24/12/26 19:40:04,000  INFO x.Y [qtp-1-2]: comparing i-0123456789abcdef0 with CP_CFO__dc-feed__{WEB_ID} eni-0cccc1111dddd2222
"""


def test_identifiers_seen_in_the_log_go_to_the_one_object_a_line_names():
    _, o = objs(CMS, SHADOW, SCAN, PROXY)
    seen = {(i["label"], i["value"]): i for i in o["web-1"]["log_ids"]}
    eni = seen[("AWS network interface", "eni-0aaaabbbbccccdddd")]
    assert eni["count"] == 2 and eni["how"] == "named" and eni["first"] == "2026-12-24 19:40:00" and eni["last"] == "2026-12-24 19:40:03"
    assert ("AWS security group", "sg-0ffffeeeeddddcccc") in seen
    assert ("AWS security group", "sg-0a1b2c3d4e5f60718") not in seen          # the objects database already has it
    assert ("AWS network interface", "eni-0cccc1111dddd2222") not in seen      # that line names two objects
    assert not any(i["value"] == "eni-0cccc1111dddd2222" for i in o["DC web-tier"]["log_ids"])
    scanning = {(i["label"], i["value"]): i["how"] for i in o["dc-aws"]["log_ids"]}
    assert scanning == {("AWS VPC", "vpc-0123abcd4567ef890"): "thread", ("AWS subnet", "subnet-0aaaa1111bbbb2222"): "thread"}
    assert o["dc-aws"]["appearances"] == 5 and o["dc-aws"]["warnings"] == 1     # the line before its thread was named counts


def test_an_objects_log_filters_on_the_server_and_keeps_the_newest(monkeypatch):
    from cpinfo_viewer import cgdigest
    f = finder(CMS, SHADOW, PROXY)
    key = next(x["key"] for x in cgobjects.objects(f)["objects"] if x["name"] == "DC web-tier")
    assert [x["level"] for x in cgobjects.log(f, key, problem="error")["lines"]] == ["ERROR"]
    assert [x["level"] for x in cgobjects.log(f, key, q="GETDCOBJECTBYID")["lines"]] == ["INFO", "ERROR", "INFO"]   # its trace too
    assert [x["level"] for x in cgobjects.log(f, key, q="from dcrepository")["lines"]] == ["ERROR"]
    assert len(cgobjects.log(f, key, limit=1)["lines"]) == 1 and cgobjects.log(f, key, limit=1)["lines"][0]["time"] == "2026-12-24 19:48:12"
    monkeypatch.setattr(cgdigest, "KEEP", 1)
    log = cgobjects.log(finder(CMS, SHADOW, PROXY), key)
    assert log["total"] == 3 and [x["level"] for x in log["lines"]] == ["ERROR", "INFO"]    # every problem, the newest other line


def test_a_digest_on_disk_answers_as_the_one_in_memory(tmp_path):
    from cpinfo_viewer import cgdigest, cloudguard
    f = finder(CMS, SHADOW, SCAN, PROXY)
    cgdigest.build(cgdigest.FinderSrc(f), tmp_path / "cloudguard.db")
    dg = cgdigest.Digest(tmp_path / "cloudguard.db")
    assert cgobjects.objects(f, dg) == cgobjects.objects(f)
    key = next(x["key"] for x in cgobjects.objects(f)["objects"] if x["name"] == "dc-aws")
    assert cgobjects.log(f, key, dg=dg) == cgobjects.log(f, key)
    assert cloudguard.report(f, dg) == cloudguard.report(f)


def test_build_time_in_words_and_estimates_from_past_builds(tmp_path):
    from cpinfo_viewer import cgdigest
    assert cgdigest.about(20) == "under a minute" and cgdigest.about(100) == "about 2 minutes"
    assert cgdigest.about(4300) == "about 1 hour 12 minutes" and cgdigest.about(3600) == "about 1 hour"
    log = tmp_path / cgdigest.BUILD_LOG
    assert cgdigest.estimate(log, 35_000_000 * 60) == 60                       # no builds yet: the measured default
    log.write_text("".join(json.dumps({"bytes": 10**9, "seconds": s}) + "\n" for s in (10, 20, 1000)) + "not json\n"
                   + json.dumps({"bytes": 10, "seconds": 5}) + "\n")           # tiny builds say nothing about speed
    assert cgdigest.estimate(log, 2 * 10**9) == 40                              # the median of 100, 50 and 1 MB/s


def test_each_build_is_logged_without_names(tmp_path):
    from cpinfo_viewer import cgdigest
    log = tmp_path / cgdigest.BUILD_LOG
    cgdigest.build(cgdigest.FinderSrc(finder(CMS, SHADOW, SCAN, PROXY)), tmp_path / "cloudguard.db",
                   record={"log": log, "trigger": "open", "estimate_s": 12})
    (rec,) = [json.loads(x) for x in log.read_text().splitlines()]
    assert rec["trigger"] == "open" and rec["estimate_s"] == 12 and rec["files"] == 2 and rec["rotations"] == 2
    assert rec["bytes"] > 0 and rec["lines"] == 14 and rec["objects"] == 10 and rec["seconds"] >= 0 and rec["cpus"] >= 1
    text = log.read_text()
    assert "dc-feed" not in text and "web-1" not in text and "cloud_proxy" not in text
