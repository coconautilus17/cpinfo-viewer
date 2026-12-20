"""Machines, roles and links from object files (fixtures cut from the 2026-12-07 lab cpinfos)."""
from pathlib import Path

from cpinfo_viewer.policy import parse_c
from cpinfo_viewer.topology.model import from_objects, refs

FX = Path(__file__).parent / "fixtures" / "topology"


def load(stem):
    text = (FX / f"{stem}__objects.txt").read_text()
    machines, links = from_objects(parse_c(text), "/x/objects_5_0.C")
    return {m.id: m for m in machines}, {(l.src, l.dst, l.kind) for l in links}


def test_management_roles():
    m, _ = load("sandbox-lab-gaia_topo_20261207_1050")
    mgmt = m["sandbox-lab-gaia"]
    assert mgmt.roles[0] == "primary_management" and {"log_server", "smartevent"} <= set(mgmt.roles)
    assert mgmt.tier == "management"
    assert m["lab-secondary-mgmt"].roles[0] == "secondary_management" and m["lab-secondary-mgmt"].tier == "management"
    assert m["lab-smartevent"].roles[0] == "smartevent" and m["lab-smartevent"].tier == "servers"
    assert m["lab-logserver"].roles[0] == "log_server" and m["lab-logserver2"].roles[0] == "log_server"
    assert m["lab-cluster"].roles[0] == "cluster" and m["lab-cluster"].members == ["lab-gw", "lab-gw2"]
    assert m["lab-gw"].roles[0] == "cluster_member" and m["lab-gw"].cluster == "lab-cluster"
    assert m["lab-gw"].tier == "gateways"
    assert m["Tufin_SecureTrack"].tier == "other" and "tufin-securetrack" in m["Tufin_SecureTrack"].label
    assert m["Tufin_SecureTrack"].ip == "192.168.138.70"
    assert m["lab-gw"].sic == {"name": "CN=lab-gw,O=sandbox-lab-gaia..9woj3u", "state": "communicating",
                               "error_code": "48", "last_modified": ""}
    assert m["lab-gw"].ip == "192.168.138.30" and m["lab-cluster"].version == "R82"
    assert "plain-host-should-be-ignored" not in m and "CP_RESERVED_MS" not in m


def test_management_links():
    _, l = load("sandbox-lab-gaia_topo_20261207_1050")
    assert {("lab-cluster", "sandbox-lab-gaia", "policy"), ("lab-cluster", "lab-logserver", "logs"),
            ("lab-cluster", "sandbox-lab-gaia", "alerts"), ("lab-cluster", "lab-logserver", "alerts"),
            ("lab-cluster", "sandbox-lab-gaia", "backup_logs"),
            ("Tufin_SecureTrack", "tufin-securetrack", "opsec_host"),
            ("lab-logserver", "sandbox-lab-gaia", "managed_by"),
            ("lab-secondary-mgmt", "sandbox-lab-gaia", "managed_by")} <= l
    assert not [x for x in l if x[0] in ("lab-gw", "lab-gw2") and x[2] == "logs"]


def test_refs_both_styles():
    root = parse_c("(\n\t:a (\n\t\t:0 (ReferenceObject\n\t\t\t:Name (x)\n\t\t)\n\t)\n"
                   "\t:b (\n\t\t: (ReferenceObject\n\t\t\t:Name (y)\n\t\t)\n\t)\n)\n")
    assert refs(root, "a") == ["x"] and refs(root, "b") == ["y"] and refs(root, "c") == []


def test_gateway_objects():
    m, l = load("lab-gw_topo_20261207_1050")
    assert m["lab-gw"].roles[0] == "cluster_member" and m["lab-gw"].cluster == "lab-cluster"
    assert m["lab-cluster"].roles[0] == "cluster" and sorted(m["lab-cluster"].members) == ["lab-gw", "lab-gw2"]
    assert m["sandbox-lab-gaia"].roles[0] == "primary_management"
    assert ("lab-cluster", "lab-logserver", "logs") in l and ("lab-cluster", "sandbox-lab-gaia", "policy") in l


def test_domain_objects():
    m, l = load("lab-mds_DomainA_Server_topo_20261207")
    assert m["Domain_A_Server"].roles[0] == "primary_management"
    assert m["Domain_A_LogServer"].roles[0] == "log_server"
    assert m["domA-gw"].roles[0] == "gateway"
    assert m["lab-sme"].roles[0] == "smartevent"
    assert ("domA-gw", "Domain_A_LogServer", "logs") in l and ("domA-gw", "Domain_A_Server", "backup_logs") in l
    assert "CP_RESERVED_MS" not in m


def test_global_objects_marked():
    m, _ = load("lab-mds_DomainA_Server_topo_20261207")
    assert m["lab-sme"].is_global is True
    assert m["Domain_A_LogServer"].is_global is False and m["domA-gw"].is_global is False


def test_member_links_fold_into_cluster():
    m, l = load("lab-gw_topo_20261207_1050")
    assert ("lab-cluster", "lab-logserver", "logs") in l and ("lab-cluster", "sandbox-lab-gaia", "policy") in l
    assert not [x for x in l if x[0] in ("lab-gw", "lab-gw2") and x[2] in ("logs", "alerts", "backup_logs", "policy")]


def test_member_with_own_settings_keeps_lines_and_is_flagged():
    text = (FX / "lab-gw_topo_20261207_1050__objects.txt").read_text()
    start = text.index("\t\t: (lab-gw2\n")
    i = text.index("lab-logserver", start)            # lab-gw2's first log target
    machines, links = from_objects(parse_c(text[:i] + "other-log" + text[i + len("lab-logserver"):]), "/x/objects.C")
    l = {(x.src, x.dst, x.kind) for x in links}
    # no cluster object in a gateway's own file and the members disagree: each keeps its lines, both flagged
    assert ("lab-gw2", "other-log", "logs") in l and ("lab-gw", "lab-logserver", "logs") in l
    assert not [x for x in l if x[0] == "lab-cluster"]
    for mid in ("lab-gw", "lab-gw2"):
        f = next(x for x in machines if x.id == mid).findings
        assert [(x["level"], x["check"]) for x in f] == [("warn", 7)] and "lab-cluster" in f[0]["text"]


def test_cluster_node_label_names_its_mode():
    from cpinfo_viewer.policy import parse_c
    from cpinfo_viewer.topology.model import from_objects

    def label(attrs):
        text = ('(\n\t:netobj (\n\t\t: (cl-a\n\t\t\t:AdminInfo (\n\t\t\t\t:ClassName (gateway_cluster)\n\t\t\t)\n'
                '\t\t\t:type (gateway_cluster)\n' + "".join(f"\t\t\t:{k} ({v})\n" for k, v in attrs.items()) +
                '\t\t)\n\t)\n)\n')
        ms, _ = from_objects(parse_c(text), "objects_5_0.C")
        return next(m.label for m in ms if m.id == "cl-a")
    assert label({"availability_mode": "HighAvailability", "HA_mode": "ActiveUp"}) == "ClusterXL HA (Active Up)"
    assert label({"availability_mode": "HighAvailability", "HA_mode": "HigherUp"}) == "ClusterXL HA (Primary Up)"
    assert label({"availability_mode": "LoadSharing", "cluster_LS_mode": "Unicast"}) == "ClusterXL Load Sharing, Unicast"
    assert label({"availability_mode": "HighAvailability", "is_clusterXL_VRRP": "true"}) == "VRRP"
    assert label({}) == ""
