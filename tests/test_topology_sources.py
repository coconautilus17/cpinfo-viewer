"""Section readers for the topology map, against fixtures cut from the 2026-12-07 lab cpinfos."""
from pathlib import Path

from cpinfo_viewer.topology import sources as S

FX = Path(__file__).parent / "fixtures" / "topology"
GW = "lab-gw_topo_20261207_1050"
MGMT = "sandbox-lab-gaia_topo_20261207_1050"
MDS = "lab-mds_topo_20261207"


def fx(stem, short):
    return (FX / f"{stem}__{short}.txt").read_text()


def test_registry_gw():
    r = S.registry_sic(fx(GW, "registry"))
    assert r["my_sic_name"] == "CN=lab-gw,O=sandbox-lab-gaia..9woj3u"
    assert r["ica_dn"] == "O=sandbox-lab-gaia..9woj3u"
    assert r["ica_ip"] == "192.168.138.15"
    assert r["has_certificate"] == "[4]1"


def test_registry_key_case():
    text = fx(GW, "registry")
    for key in ("MySicName", "mysicname"):
        assert S.registry_sic(text.replace("MySICname", key))["my_sic_name"] == "CN=lab-gw,O=sandbox-lab-gaia..9woj3u"


def test_registry_absent():
    assert S.registry_sic("(\n\t: (SOFTWARE\n\t)\n)\n") is None


def test_masters_file():
    assert S.masters_file(fx(GW, "masters")) == {
        "policy": ["sandbox-lab-gaia"], "log": ["lab-logserver"], "alert": ["sandbox-lab-gaia", "lab-logserver"],
        "backup": ["sandbox-lab-gaia"]}


def test_cphaprob_cluster():
    c = S.cphaprob_state(fx(GW, "cphaprob"))
    assert c["clustered"] is True and c["mode"].startswith("High Availability")
    m = {x["name"]: x for x in c["members"]}
    assert set(m) == {"lab-gw", "lab-gw2"}
    assert m["lab-gw"] == {"id": 1, "address": "10.10.10.1", "load": "0%", "state": "STANDBY", "name": "lab-gw",
                           "local": True}
    assert m["lab-gw2"]["state"] == "ACTIVE" and m["lab-gw2"]["local"] is False


def test_cphaprob_not_clustered():
    assert S.cphaprob_state("HA module not started.\n\nThis gateway not configured as cluster\n") == {"clustered": False}


def test_session_cache():
    recs = S.session_cache(fx(MGMT, "icarecords"))
    dns = [r["dn"] for r in recs]
    assert dns.count("CN=lab-logserver,O=sandbox-lab-gaia..9woj3u") == 1      # two rec files, one name
    assert "CN=lab-gw,O=sandbox-lab-gaia..9woj3u" in dns
    assert all("=" in d for d in dns) and all(r["owner"] is None for r in recs)  # hex-named CRL cache files skipped


def test_session_cache_owner_per_domain():
    recs = S.session_cache(fx("lab-mlm_20261203_2113", "icarecords"))
    assert {"dn": "cn=cp_mgmt,o=Domain_A_Server..3zh5kr", "owner": "Domain_A_LogServer"} in recs
    assert {"dn": "cn=cp_mgmt,o=Domain_B_Server..2spwsw", "owner": "Domain_B_LogServer"} in recs
    assert {"dn": "cn=cp_mgmt,o=lab-mds..2ysg3a", "owner": None} in recs


def test_registry_mds_role():
    assert S.registry_mds(fx(MDS, "registry")) == {"primary": True, "login_server": True}
    assert S.registry_mds(fx("lab-mlm_20261203_2113", "registry")) == {"primary": False, "login_server": False}
    assert S.registry_mds(fx(GW, "registry")) is None


def test_cma_servers():
    assert S.cma_servers(fx(MDS, "cmas")) == [{"name": "Domain_A_Server", "ip": "192.168.140.11"},
                                              {"name": "Domain_B_Server", "ip": "192.168.140.12"}]


def _src(names):
    return S.Sources(names, lambda n: "")


def test_map_kind():
    dom = ["/opt/CPmds-R82/conf/objects_5_0.C", "/opt/CPmds-R82/conf/mdsdb/webservices_cmas_ports.conf",
           "/opt/CPmds-R82/customers/Domain_A_Server/CPsuite-R82/fw1/conf/objects_5_0.C"]
    assert S.map_kind(_src(dom)) == ("domain", dom[2])
    mds = dom[:2]
    assert S.map_kind(_src(mds)) == ("mds", mds[0])
    mgmt = ["/opt/CPsuite-R82/fw1/database/objects.C", "/opt/CPsuite-R82/fw1/conf/objects_5_0.C"]
    assert S.map_kind(_src(mgmt)) == ("management", mgmt[1])
    gw = ["/opt/CPsuite-R82/fw1/conf/masters", "/opt/CPsuite-R82/fw1/database/objects.C"]
    assert S.map_kind(_src(gw)) == ("gateway", gw[1])
    assert S.map_kind(_src(["/opt/CPsuite-R82/fw1/conf/masters"])) == ("gateway", None)
    assert S.map_kind(_src(["uname -a", "/var/log/messages"])) is None


def test_sources_find_and_memo():
    reads = []
    src = S.Sources(["A/x", "B/y"], lambda n: reads.append(n) or n.upper())
    assert src.find(r"/Y$") == "B/y" and src.find(r"nope") is None
    assert src.find_all(r"^[ab]/") == ["A/x", "B/y"]
    assert src.text("A/x") == "A/X" and src.text("A/x") == "A/X" and reads == ["A/x"]


def test_scope_mds_and_domain():
    from cpinfo_viewer.topology.sources import domains, scope
    names = ["/opt/CPmds-R82/conf/objects_5_0.C", "/opt/CPmds-R82/conf/mdsdb/webservices_cmas_ports.conf",
             "/opt/CPshrd-R82/registry/HKLM_registry.data", "FWDIR directory listing",
             "/opt/CPmds-R82/customers/D1/CPsuite-R82/fw1/conf/objects_5_0.C",
             "/opt/CPmds-R82/customers/D1/CPshrd-R82/registry/HKLM_registry.data",
             "/opt/CPmds-R82/customers/D2/CPsuite-R82/fw1/log/fwm.elg",
             "/SmartEventCollectLogs/opt/CPmds-R82/customers/D3/CPsuite-R82/fw1/log/fwm.elg"]
    assert domains(names) == ["D1", "D2"]
    assert scope(names, None) == names[:4]
    assert scope(names, "D1") == ["FWDIR directory listing", names[4], names[5]]


def test_scope_leaves_out_vs_parts():
    from cpinfo_viewer.topology.sources import scope
    names = ["General Info", "[VS 4 vs-b] General Info", "/opt/CPsuite-R82/fw1/conf/masters", "/vs/4/opt/CPsuite-R82/fw1/conf/masters"]
    assert scope(names, None) == ["General Info", "/opt/CPsuite-R82/fw1/conf/masters"]
