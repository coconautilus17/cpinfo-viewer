import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
from policy_files import OBJECTS_C, RULEBASES_FWS  # noqa: E402

from cpinfo_viewer import policy  # noqa: E402


def test_parse_c_structure():
    root = policy.parse_c(OBJECTS_C)
    tables = [k for k, _ in root.attrs]
    assert tables[:3] == ["anyobj", "network_objects", "services"]
    net = root.get("network_objects")
    names = [v.name for k, v in net.attrs if k == ""]
    assert names[:3] == ["web-srv", "web-srv-old", "db-srv"] and len(names) == 9


def test_quoted_values_and_parens_inside_quotes():
    root = policy.parse_c(OBJECTS_C)
    ssh = [v for k, v in root.get("services").attrs if v.name == "ssh"][0]
    assert ssh.get("comments").name == "Secure Shell ( remote login )"


def test_objects_summary():
    m = policy.Model(policy.parse_c(OBJECTS_C), None)
    assert m.table_counts() == {"network_objects": 9, "services": 2}
    rows = m.objects("network_objects")
    web = [r for r in rows if r["name"] == "web-srv"][0]
    assert web == {"name": "web-srv", "class": "host_plain", "type": "host", "address": "10.1.1.10",
                   "comments": "public web server", "table": "network_objects"}
    net = [r for r in rows if r["name"] == "net-dmz"][0]
    assert net["address"] == "10.1.1.0/24"
    rng = [r for r in rows if r["name"] == "range-a"][0]
    assert rng["address"] == "10.2.0.1 - 10.2.0.50"
    assert [r["name"] for r in m.objects("network_objects", q="10.1.1.10")] == ["web-srv", "web-srv-old"]
    assert [r["name"] for r in m.objects("services", q="secure")] == ["ssh"]


def test_object_detail_members_and_used_by():
    m = policy.Model(policy.parse_c(OBJECTS_C), policy.parse_c(RULEBASES_FWS))
    grp = m.object("network_objects", "servers")
    assert [x["name"] for x in grp["members"]] == ["web-srv", "db-srv"]
    web = m.object("network_objects", "web-srv")
    assert {"kind": "group", "name": "servers", "table": "network_objects"} in web["used_by"]
    assert any(u["kind"] == "rule" and u["name"] == "##Standard #1 Web" for u in m.object("network_objects", "servers")["used_by"])
    assert web["attrs"]["ipaddr"] == "10.1.1.10" and web["attrs"]["AdminInfo"]["ClassName"] == "host_plain"


def test_duplicate_ips():
    m = policy.Model(policy.parse_c(OBJECTS_C), None)
    d = m.duplicates()
    keys = {g["address"]: sorted(o["name"] for o in g["objects"]) for g in d}
    assert keys == {"10.1.1.10": ["web-srv", "web-srv-old"], "10.1.1.0/24": ["net-dmz", "net-dmz-copy"]}


def test_rulebase_rows():
    m = policy.Model(policy.parse_c(OBJECTS_C), policy.parse_c(RULEBASES_FWS))
    assert m.rulebases() == [{"name": "##Standard", "rules": 2}]
    rules = m.rulebase("##Standard")
    assert rules[0] == {"no": 1, "name": "Web", "src": ["Any"], "dst": ["servers"], "services": ["https"],
                        "action": "accept", "track": "Log", "disabled": False, "comments": "allow web"}
    assert rules[1]["disabled"] is True and rules[1]["action"] == "drop"


def test_parse_tolerates_garbage():
    root = policy.parse_c("(\n :a (1)\n :b (\n : (x\n")   # truncated file
    assert root.get("a").name == "1"
