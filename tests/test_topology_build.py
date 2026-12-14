"""build(): from a cpinfo's sections to the map JSON (fixtures from the 2026-12-07 lab cpinfos)."""
from pathlib import Path

from cpinfo_viewer.topology import build
from cpinfo_viewer.topology.sources import Sources

FX = Path(__file__).parent / "fixtures" / "topology"
PATHS = {"registry": "/opt/CPshrd-R82/registry/HKLM_registry.data", "masters": "/opt/CPsuite-R82/fw1/conf/masters",
         "cphaprob": "High Availability State (cphaprob state)", "icarecords": "FWDIR directory listing",
         "cmas": "/opt/CPmds-R82/conf/mdsdb/webservices_cmas_ports.conf", "mdssic": "/opt/CPmds-R82/tmp/mds_sic_name.dat",
         "dbobjects": "/opt/CPsuite-R82/fw1/database/objects.C"}


def src(stem, objects_path, parts=("registry", "masters", "cphaprob", "icarecords", "cmas", "mdssic", "dbobjects"),
        edit=None):
    texts = {}
    for p in parts:
        f = FX / f"{stem}__{p}.txt"
        if f.exists():
            texts[PATHS[p]] = f.read_text()
    obj = (FX / f"{stem}__objects.txt").read_text()
    texts[objects_path] = edit(obj) if edit else obj
    return Sources(list(texts), texts.__getitem__)


def ids(d):
    return {n["id"] for n in d["nodes"]}


def test_management_map():
    d = build(src("sandbox-lab-gaia_topo_20261207_1050", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"), "sandbox-lab-gaia")
    assert d["available"] is True and d["kind"] == "management" and d["this"] == "sandbox-lab-gaia"
    assert {"lab-cluster", "lab-gw", "lab-gw2", "lab-logserver", "Tufin_SecureTrack"} <= ids(d)
    assert d["findings_count"]["error"] == 0      # lab-gw's code 48 alone is only a warning (no dated evidence here)
    gw = next(n for n in d["nodes"] if n["id"] == "lab-gw")
    assert [(f["level"], f["check"]) for f in gw["findings"]] == [("warn", 1)]
    assert "/opt/CPsuite-R82/fw1/conf/objects_5_0.C" in d["sources"]
    assert {"from": "lab-cluster", "to": "lab-logserver", "kind": "logs",
            "source": "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"} in d["edges"]
    me = next(n for n in d["nodes"] if n["id"] == "sandbox-lab-gaia")
    assert me["this"] is True and me["sic"]["registry"] == "cn=cp_mgmt,o=sandbox-lab-gaia..9woj3u"


def test_gateway_map_cluster():
    d = build(src("lab-gw_topo_20261207_1050", "/opt/CPsuite-R82/fw1/database/objects.C"), "lab-gw")
    assert d["kind"] == "gateway" and d["this"] == "lab-gw"
    nodes = {n["id"]: n for n in d["nodes"]}
    assert nodes["lab-gw"]["state"] == "STANDBY" and nodes["lab-gw2"]["state"] == "ACTIVE"
    assert sorted(nodes["lab-cluster"]["members"]) == ["lab-gw", "lab-gw2"]
    edges = [(e["from"], e["to"], e["kind"]) for e in d["edges"]]
    # the masters file repeats the cluster's settings: one line each, from the cluster
    assert edges.count(("lab-cluster", "sandbox-lab-gaia", "backup_logs")) == 1
    assert [e for e in edges if e[2] == "logs"] == [("lab-cluster", "lab-logserver", "logs")]


def test_gateway_map_single():
    s = src("lab-gw_topo_20261207_1050", "/opt/CPsuite-R82/fw1/database/objects.C", parts=("registry", "masters"))
    s.names.append(PATHS["cphaprob"])
    s._memo[PATHS["cphaprob"]] = "HA module not started.\n\nThis gateway not configured as cluster\n"
    d = build(s, "lab-gw")
    assert d["kind"] == "gateway"
    assert not [f for n in d["nodes"] for f in n["findings"] if f["check"] == 7 and n["id"] != "lab-cluster"]


def test_this_from_hostname_when_no_registry():
    d = build(src("lab-gw_topo_20261207_1050", "/opt/CPsuite-R82/fw1/database/objects.C", parts=("masters",)), "lab-gw")
    assert d["this"] == "lab-gw"


def test_mds_map():
    d = build(src("lab-mds_topo_20261207", "/opt/CPmds-R82/conf/objects_5_0.C"), "lab-mds")
    assert d["kind"] == "mds"
    nodes = {n["id"]: n for n in d["nodes"]}
    mds = next(n for n in d["nodes"] if n["roles"][0] == "mds")
    assert mds["name"] == "lab-mds" and mds["this"] is True
    assert d["title"] == "Multi-Domain Server lab-mds" and mds["roles"] == ["mds"]   # registry Primary [4]1
    for dom, ip in (("Domain_A_Server", "192.168.140.11"), ("Domain_B_Server", "192.168.140.12")):
        assert nodes[dom]["roles"][0] == "domain_server" and nodes[dom]["ip"] == ip
        assert {"from": dom, "to": mds["id"], "kind": "hosted_on"} in [{k: e[k] for k in ("from", "to", "kind")} for e in d["edges"]]
    # known only from its certificate in the session cache: MLM or secondary MDS, not claimed to be either
    assert nodes["lab-mlm"]["roles"][0] == "mds_server" and "secondary" in nodes["lab-mlm"]["label"]
    assert nodes["lab-sme"]["roles"][0] == "smartevent"
    assert nodes["lab-sme"]["tier"] == "management"          # Global-domain server: same row as the domains
    assert d["notes"]


def test_domain_map():
    d = build(src("lab-mds_DomainA_Server_topo_20261207",
                  "/opt/CPmds-R82/customers/Domain_A_Server/CPsuite-R82/fw1/conf/objects_5_0.C",
                  parts=("icarecords", "mdssic")), "lab-mds")
    assert d["kind"] == "domain" and d["this"] == "Domain_A_Server"
    assert d["title"] == "Domain Domain_A_Server"
    nodes = {n["id"]: n for n in d["nodes"]}
    assert not [f for f in nodes["lab-sme"]["findings"] if f["check"] == 4]
    assert [f["check"] for f in nodes["Domain_A_LogServer"]["findings"]] == [1]


def test_build_truncated_objects():
    text = (FX / "sandbox-lab-gaia_topo_20261207_1050__objects.txt").read_text()
    d = build(src("sandbox-lab-gaia_topo_20261207_1050", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C",
                  edit=lambda t: t[: int(len(t) * 0.6)]), "sandbox-lab-gaia")
    assert d["available"] is True and d["nodes"]
    assert len(text) > 0


def test_build_nothing():
    assert build(Sources(["uname -a"], lambda n: ""), None) is None


def test_no_ica_records_means_no_ica_check():
    s = src("sandbox-lab-gaia_topo_20261207_1050", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C")
    s._memo[PATHS["icarecords"]] = "123 4 -rw------- 1 root 10 Dec  7 10:00 some_other_file\n"
    d = build(s, "sandbox-lab-gaia")
    assert d["findings_count"]["error"] == 0           # no "no certificate" alarms (lab-gw's code 48 is a warning)


def test_ica_check_only_on_the_primary_management():
    s = src("sandbox-lab-gaia_sicbroken_20261207", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C")
    # same objects and CA listing, but taken on another machine (registry of lab-logserver)
    s._memo[PATHS["registry"]] = s.text(PATHS["registry"]).replace("cn=cp_mgmt,o=sandbox-lab-gaia..9woj3u",
                                                                   "CN=lab-logserver,O=sandbox-lab-gaia..9woj3u")
    d = build(s, "lab-logserver")
    assert d["this"] == "lab-logserver"
    assert not [f for n in d["nodes"] for f in n["findings"] if f["check"] == 5]


def test_log_server_map_shows_who_logs_to_it():
    d = build(src("lab-logserver_topo_20261207", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"), "lab-logserver")
    nodes = {n["id"]: n for n in d["nodes"]}
    assert d["kind"] == "log_server" and d["this"] == "lab-logserver" and d["title"] == "Log server lab-logserver"
    assert "/opt/CPsuite-R82/fw1/database/objects.C" in d["sources"]
    # the cluster sends its logs here (main); its members inside; the management that manages this log server
    assert set(nodes) == {"lab-logserver", "sandbox-lab-gaia", "lab-cluster", "lab-gw", "lab-gw2"}
    assert _edges(d) == {("lab-cluster", "lab-logserver", "logs"), ("lab-cluster", "lab-logserver", "alerts"),
                         ("lab-logserver", "sandbox-lab-gaia", "managed_by")}
    assert "main" in nodes["lab-cluster"]["label"]


def test_log_server_map_backup():
    swap = lambda t: t.replace("send_logs_to (", "XX (").replace("backup_log_servers (", "send_logs_to (").replace("XX (", "backup_log_servers (")  # noqa: E731
    s = src("lab-logserver_topo_20261207", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C")
    s._memo[PATHS["dbobjects"]] = swap(s.text(PATHS["dbobjects"]))
    d = build(s, "lab-logserver")
    assert ("lab-cluster", "lab-logserver", "backup_logs") in _edges(d)
    assert "backup" in next(n for n in d["nodes"] if n["id"] == "lab-cluster")["label"]


def test_log_server_nobody_logs_here():
    # 2026-12-03: lab-gw still sent its logs to the management
    d = build(src("lab-logserver_20261203_2059", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"), "lab-logserver")
    assert d["kind"] == "log_server" and {n["id"] for n in d["nodes"]} == {"lab-logserver", "sandbox-lab-gaia"}
    assert any("No gateway" in t for t in d["notes"])


def test_titles_follow_this_machine_role():
    d = build(src("sandbox-lab-gaia_topo_20261207_1050", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"), "sandbox-lab-gaia")
    assert d["title"] == "Management sandbox-lab-gaia"
    d = build(src("lab-gw_topo_20261207_1050", "/opt/CPsuite-R82/fw1/database/objects.C"), "lab-gw")
    assert d["title"] == "Cluster member lab-gw"


def test_nothing_to_draw_is_unavailable():
    # a SmartEvent server's objects_5_0.C holds only CP_RESERVED_MS: no map, no button
    assert build(src("lab-sme_20261203_2108", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"), "lab-sme") is None


def _edges(d):
    return {(e["from"], e["to"], e["kind"]) for e in d["edges"]}


def test_mlm_map():
    d = build(src("lab-mlm_20261203_2113", "/opt/CPmds-R82/conf/objects_5_0.C"), "lab-mlm")
    nodes = {n["id"]: n for n in d["nodes"]}
    assert d["kind"] == "mds" and d["title"] == "MLM lab-mlm" and d["this"] == "lab-mlm"
    assert nodes["lab-mlm"]["roles"] == ["mlm"]                       # registry Primary [4]0, LoginServer [4]0
    assert nodes["lab-mds"]["roles"] == ["mds"] and nodes["lab-mds"]["ip"] == "192.168.140.10"   # registry ICAdn/ICAip
    for ls, dom in (("Domain_A_LogServer", "Domain_A_Server"), ("Domain_B_LogServer", "Domain_B_Server")):
        assert nodes[ls]["roles"] == ["domain_log_server"]
        assert nodes[dom]["roles"] == ["domain_server"]
        assert {(ls, "lab-mlm", "hosted_on"), (ls, dom, "managed_by")} <= _edges(d)
    assert ("lab-mlm", "lab-mds", "managed_by") in _edges(d)
    assert ("lab-sme", "lab-mds", "managed_by") in _edges(d) and ("lab-sme", "lab-mlm", "managed_by") not in _edges(d)
    assert "session cache" in d["notes"][0] and "internal CA" not in d["notes"][0]
    assert d["findings_count"]["error"] == 0


def test_secondary_mds_from_registry():
    s = src("lab-mds_topo_20261207", "/opt/CPmds-R82/conf/objects_5_0.C")
    reg = PATHS["registry"]
    s._memo[reg] = s.text(reg).replace(':LoginServer ("[4]1")\n\t\t\t\t\t:Primary ("[4]1")',
                                       ':LoginServer ("[4]1")\n\t\t\t\t\t:Primary ("[4]0")')
    assert ':Primary ("[4]0")' in s.text(reg)
    d = build(s, "lab-mds")
    me = next(n for n in d["nodes"] if n["this"])
    assert me["roles"] == ["secondary_mds"] and d["title"] == "Secondary MDS lab-mds"


def test_session_cache_wording():
    d = build(src("sandbox-lab-gaia_sicbroken_20261207", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"), "sandbox-lab-gaia")
    gw = next(n for n in d["nodes"] if n["id"] == "lab-gw")
    f = [x for x in gw["findings"] if x["check"] == 5]
    assert len(f) == 1 and f[0]["level"] == "warn" and "session" in f[0]["text"]
    ok = build(src("sandbox-lab-gaia_topo_20261207_1050", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"), "sandbox-lab-gaia")
    assert next(n for n in ok["nodes"] if n["id"] == "lab-gw")["sic"]["session_cert"] == "CN=lab-gw,O=sandbox-lab-gaia..9woj3u"


DOMAIN_OBJ = "/opt/CPmds-R82/customers/Domain_A_Server/CPsuite-R82/fw1/conf/objects_5_0.C"
DOMAIN_REG = "/opt/CPmds-R82/customers/Domain_A_Server/CPshrd-R82/registry/HKLM_registry.data"
REG = '("CheckPoint Repository Set"\n\t: (\n\t\t\t: (SIC\n\t\t\t\t:MySICname ("{n}")\n\t\t\t\t:ICAdn ("o=Domain_A_Server..3zh5kr")\n\t\t\t)\n\t)\n)\n'


def _domain_src(reg_name):
    s = src("lab-mds_DomainA_Server_topo_20261207", DOMAIN_OBJ, parts=("icarecords", "mdssic"))
    s.names.append(DOMAIN_REG)
    s._memo[DOMAIN_REG] = REG.format(n=reg_name)
    return s


def test_domain_registry_check():
    d = build(_domain_src("cn=cp_mgmt,o=Domain_A_Server..3zh5kr"), "lab-mds", domain="Domain_A_Server")
    me = next(n for n in d["nodes"] if n["id"] == "Domain_A_Server")
    assert me["sic"]["registry"] == "cn=cp_mgmt,o=Domain_A_Server..3zh5kr"
    assert not [f for f in me["findings"] if f["check"] == 5]
    d = build(_domain_src("cn=cp_mgmt,o=Other..x"), "lab-mds", domain="Domain_A_Server")
    me = next(n for n in d["nodes"] if n["id"] == "Domain_A_Server")
    assert [f["check"] for f in me["findings"] if f["level"] == "error"] == [5]


def test_mds_entry_with_domain_files_is_mds_map():
    from cpinfo_viewer.topology.sources import scope
    s = src("lab-mds_topo_20261207", "/opt/CPmds-R82/conf/objects_5_0.C")
    s.names.append(DOMAIN_OBJ)
    s._memo[DOMAIN_OBJ] = (FX / "lab-mds_DomainA_Server_topo_20261207__objects.txt").read_text()
    scoped = Sources(scope(s.names, None), s.text)
    assert build(scoped, "lab-mds")["kind"] == "mds"
