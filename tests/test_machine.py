"""What kind of machine a cpinfo is: the library's Type and Platform facts. Synthetic section texts in the shapes
the R82 lab cpinfos print."""
from cpinfo_viewer import machine
from cpinfo_viewer.topology import sources as S


def reg(primary=0, log_server=0, management=1, firewall=0, smartevent=False, correlation=0, provider=None):
    """A cut-down HKLM_registry.data: the FW1 block, the Reporting Module block and, for an MDS, PROVIDER-1."""
    prov = ""
    if provider:
        prov = ('\t\t: (PROVIDER-1\n\t\t\t: (6.0\n\t\t\t\t:Primary ("[4]%d")\n\t\t\t\t:LoginServer ("[4]%d")\n'
                '\t\t\t)\n\t\t)\n' % provider)
    rm = ('\t\t: ("Reporting Module"\n\t\t\t: (6.0\n\t\t\t\t:AnalyzerCorrelationUnit ("[4]%d")\n%s\t\t\t)\n\t\t)\n'
          % (correlation, "\t\t\t\t:SmartEventBlade ()\n" if smartevent else ""))
    return ('(\n\t: (SOFTWARE\n\t: (CheckPoint\n' + prov +
            '\t\t: (FW1\n\t\t\t: (6.0\n\t\t\t\t:FireWall ("[4]%d")\n\t\t\t\t:Management ("[4]%d")\n'
            '\t\t\t\t:LogServer ("[4]%d")\n\t\t\t\t:Primary ("[4]%d")\n\t\t\t)\n\t\t)\n'
            % (firewall, management, log_server, primary) + rm + '\t)\n\t)\n)\n')


def gi(typ, os="Gaia"):
    return f"OS: {os}\nVersion: R82 - Build 038\nType: {typ}\n"


HA = """Cluster Mode:   High Availability (Active Up) with IGMP Membership

ID         Unique Address  Assigned Load   State          Name
1          10.20.20.1      0%              STANDBY        lab-gw
2 (local)  10.20.20.2      100%            ACTIVE         lab-gw2
"""


def test_registry_roles():
    r = S.registry_roles(reg(log_server=1, smartevent=True, correlation=1))
    assert r == {"primary": False, "management": True, "firewall": False, "log_server": True,
                 "correlation": True, "smartevent": True}
    assert S.registry_roles(reg(primary=1))["primary"] is True
    assert S.registry_roles("(\n\t: (SOFTWARE\n\t)\n)\n") is None


def test_management_roles_from_the_registry():
    t = lambda r: machine.classify(general_info=gi("MGMT"), registry=r)["Type"]   # noqa: E731
    assert t(reg(primary=1)) == "Management"
    assert t(reg(primary=1, smartevent=True, correlation=1)) == "Management + SmartEvent"
    assert t(reg(primary=0)) == "Secondary management"
    assert t(reg(log_server=1)) == "Log server"
    assert t(reg(log_server=1, smartevent=True, correlation=1)) == "Log server + SmartEvent"
    assert t(reg(log_server=1, smartevent=True, correlation=0)) == "Log server"     # SmartEventBlade alone is no proof
    assert t(reg(primary=1, smartevent=True, correlation=0)) == "Management"
    assert t(reg(primary=0, correlation=1)) == "Secondary management + SmartEvent"
    assert t(reg(primary=1, firewall=1)) == "Standalone"


def test_mds_roles():
    t = lambda p: machine.classify(general_info=gi("MDS"), registry=reg(provider=p))["Type"]   # noqa: E731
    assert t((1, 1)) == "MDS"
    assert t((0, 1)) == "Secondary MDS"
    assert t((0, 0)) == "MLM"


def test_gateway_and_cluster_modes():
    t = lambda mode, typ="GW cluster": machine.classify(   # noqa: E731
        general_info=gi(typ), registry=reg(management=0, firewall=1), cphaprob=HA.replace(
            "High Availability (Active Up) with IGMP Membership", mode))["Type"]
    assert machine.classify(general_info=gi("GW"), registry=reg(management=0, firewall=1))["Type"] == "Gateway"
    assert t("High Availability (Active Up) with IGMP Membership") == "Cluster member · ClusterXL HA (active)"
    assert t("Load Sharing (Multicast)") == "Cluster member · ClusterXL Load Sharing, Multicast (active)"
    assert t("Load Sharing (Unicast)") == "Cluster member · ClusterXL Load Sharing, Unicast (active)"
    assert t("ElasticXL") == "ElasticXL · ACTIVE"
    assert t("Maestro Security Group") == "Maestro · ACTIVE"
    assert t("Some New Mode") == "Cluster member · Some New Mode (active)"


def test_cluster_member_state_is_the_local_row():
    standby = HA.replace("STANDBY        lab-gw", "ACTIVE         lab-gw").replace(
        "ACTIVE         lab-gw2", "STANDBY        lab-gw2")
    got = machine.classify(general_info=gi("GW cluster"), cphaprob=standby)["Type"]
    assert got == "Cluster member · ClusterXL HA (standby)"


def test_maestro_from_its_asg_sections():
    got = machine.classify(general_info=gi("GW cluster"), cphaprob=HA.replace(
        "High Availability (Active Up) with IGMP Membership", "Load Sharing (Unicast)"),
        names=["General Info", "asg stat -v", "uptime"])["Type"]
    assert got == "Maestro · ACTIVE"


def test_vsx_box_and_virtual_devices():
    vsls = HA.replace("High Availability (Active Up) with IGMP Membership", "Virtual System Load Sharing (Primary Up)")
    box = machine.classify(general_info=gi("VSX cluster"), cphaprob=vsls, vsx={"VSX context": "0"})
    assert box["Type"] == "VSX cluster member · VSLS (active)"
    assert machine.classify(general_info=gi("VSX"), vsx={"VSX context": "0"})["Type"] == "VSX gateway"
    vs = lambda typ: machine.classify(general_info=gi("VSX cluster"), cphaprob=vsls, vsx={   # noqa: E731
        "VSX context": "2", "VSX device": "vr-core"}, vsx_type=typ)["Type"]
    assert vs("virtual_router") == "Virtual Router 2 · vr-core"
    assert vs("virtual_switch") == "Virtual Switch 2 · vr-core"
    assert vs("virtual_system") == "Virtual System 2 · vr-core"


def test_spark_is_an_appliance_with_firmware():
    got = machine.classify(general_info=gi("GW", os="Gaia Embedded"), assets="Model: 1600\n")
    assert got == {"Type": "Quantum Spark", "Platform": "Appliance · Quantum Spark 1600"}


def test_platform():
    p = lambda a: machine.classify(general_info=gi("GW"), assets=a).get("Platform")   # noqa: E731
    assert p("Platform: Standard PC (i440FX + PIIX, 1996)\n") == "VM · KVM"
    assert p("Platform: VMware Virtual Platform\n") == "VM · VMware"
    assert p("Platform: VMware7,1\n") == "VM · VMware"
    assert p("Platform: Virtual Machine\n") == "VM · Hyper-V or Azure"
    assert p("Platform: HVM domU\n") == "VM · Xen or AWS"
    assert p("Platform: Amazon EC2 m5.xlarge\n") == "Cloud · AWS"
    assert p("Platform: Google Compute Engine\n") == "Cloud · GCP"
    assert p("Platform: VirtualBox\n") == "VM · VirtualBox"
    assert p("Platform: QM-30-00\nModel: Check Point 6200\n") == "Appliance · 6200"
    assert p("Platform: PL-20-00\nModel: Check Point Smart-1 600-M\n") == "Appliance · Smart-1 600-M"
    assert p("Platform: ST-6000-L\nModel: Smart-1 6000-L\n") == "Appliance · Smart-1 6000-L"
    assert p("Platform: ST-600-M\nModel: Smart-1 600-M\n") == "Appliance · Smart-1 600-M"
    assert p("Platform: 7S-10-00\nModel: Smart-1 700-S\n") == "Appliance · Smart-1 700-S"
    assert p("Platform: 7S-10-00\n") == "Appliance · 7S-10-00"
    assert p("Platform: QM-20-00\nModel: CheckPoint 3920\n") == "Appliance · 3920"
    assert p("Platform: ProLiant DL360 Gen11\n") == "Open server · ProLiant DL360 Gen11"
    assert p("Platform: ProLiant DL360 Gen10\n") == "Open server · ProLiant DL360 Gen10"
    assert p("Model: Check Point Open Server\n") == "Open server"
    assert p("Platform: VMware Virtual Platform\nModel: Check Point Open Server\n") == "VM · VMware"
    assert p("") is None


def test_nothing_known_changes_nothing():
    """A collection or a cut-down cpinfo: no General Info, no registry. The Facts rules' Type stands."""
    assert machine.classify() == {}
    assert machine.classify(general_info=gi("MGMT")) == {}


# ---- spec: machine types round 2 (synthetic texts in the shapes the real uploads print) ----

def reader(files: dict):
    """classify's read(rx): the text of the first section or file whose name matches."""
    import re
    return lambda rx: next((v for k, v in files.items() if re.search(rx, k, re.I)), "")


SPARK_FILES = {"FireWall-1 Version Information": "This is Check Point's 2530 Appliance R82.00.11 - Build 843\n",
               "CP components": "SG80 : Yes\nVPN-1 : Yes\n"}


def test_spark_without_general_info():
    names = ["show diag", "du /pfrm2.0", "CP components", "FireWall-1 Version Information",
             "/opt/fw1/registry/HKLM_registry.data"]
    got = machine.classify(names=names, read=reader(SPARK_FILES))
    assert got["Type"] == "Quantum Spark"
    assert got["Platform"] == "Appliance · Quantum Spark 2530"
    assert got["Version"] == "R82.00.11 - Build 843"
    # any one marker is enough
    assert machine.classify(names=["du /pfrm2.0"])["Type"] == "Quantum Spark"
    assert machine.classify(names=["/opt/fw1/registry/HKLM_registry.data"])["Type"] == "Quantum Spark"
    assert machine.classify(names=["CP components"], read=reader(SPARK_FILES))["Type"] == "Quantum Spark"
    # a Gaia registry path is not one
    assert "Type" not in machine.classify(names=["/opt/CPshrd-R82/registry/HKLM_registry.data"])


def test_spark_standalone_cphaprob_is_not_a_cluster():
    got = machine.classify(names=["show diag"], cphaprob="HA module not started.\n")
    assert got["Type"].startswith("Quantum Spark")


ASSETS_SMO = """General System Model: Check Point Maestro
General System Gateway Type: VSX
General System Cluster Mode: Active Up
General System Number Of Sites: 1
Site 1 Site Type: Maestro
Site 1 MHO1 Status: UP
Site 1 MHO2 Status: UP
Site 1 Member 1_01 Health: UP
Site 1 Member 1_01 Platform: RS-10-00
Site 1 Member 1_01 Model: Check Point 9100
Site 1 Member 1_01 Serial: SN0000000001
Site 1 Member 1_02 Health: UP
Site 1 Member 1_02 Platform: RS-20-00
Site 1 Member 1_02 Model: Check Point 9200
Site 1 Member 1_02 Serial: SN0000000002
"""
HOLS = """Cluster Mode:   HA Over LS

ID         Unique Address  Assigned Load   State          Name
1 (local)  192.0.2.1       50%             ACTIVE         sg-a-s01-01
2          192.0.2.2       50%             ACTIVE         sg-a-s01-02
"""
HCP = '{"management-name":"SG-A","vsx-settings":{"enabled":true},"scalable-platform":{"enabled":true,"site-id":1,"member-id":1},"cluster-id":1}'
FWK = """[2 Nov 23:41:02][fw4_0];[SMO]: Current blade (1_1) is no longer SMO Mgmt Master
[3 Nov 0:13:40][fw4_0];[SMO]: Current blade (1_1) is now SMO Mgmt Master
"""


def maestro(**kw):
    from datetime import datetime
    files = {"/tmp/cpinfo_hcp_log": HCP, "/opt/CPsuite-R82/fw1/log/fwk.elg": FWK}
    args = dict(general_info=gi("VSX cluster"), cphaprob=HOLS, assets=ASSETS_SMO, vsx={"VSX context": "0"},
                names=["General Info", "OS Assets", "/opt/CPsmo-R82/log/install_smo_R82.elg", *files],
                read=reader(files), hostname="sg-a-s01-01", collected=datetime(2026, 11, 3, 9, 0))
    args.update(kw)
    return machine.classify(**args)


def test_maestro_vsx_sgm_is_caught_before_vsx():
    got = maestro()
    assert got["Type"] == "Maestro · VSX · SGM 1_01 · SMO Master · ACTIVE"
    assert got["Platform"] == "Appliance · Maestro · 9100, 9200"
    assert got["Security Group"] == "SG-A"
    assert got["SGM"] == "1_01"
    assert got["SMO Master"] == "yes"
    assert got["Members"] == "2 (1_01 UP, 1_02 UP)"
    assert got["Sites"] == "1"
    assert got["Orchestrators"] == "MHO1 UP, MHO2 UP"
    assert got["Serial"] == "SN0000000001"


def test_maestro_smo_master_from_the_newest_line_near_collection():
    from datetime import datetime
    back = FWK.splitlines()[1] + "\n" + FWK.splitlines()[0] + "\n"           # newest says "no longer"
    files = {"/opt/CPsuite-R82/fw1/log/fwk.elg": back}
    got = maestro(read=reader(files), names=["OS Assets", *files])
    assert got["Type"] == "Maestro · VSX · SGM 1_01 · ACTIVE"
    assert got["SMO Master"] == "no"
    old = maestro(collected=datetime(2026, 12, 20, 9, 0))                       # the log is weeks older
    assert old["SMO Master"] == "unknown"
    assert "SMO Master" not in old["Type"]


def test_maestro_markers_without_os_assets():
    t = lambda **kw: maestro(assets="", **kw)["Type"]   # noqa: E731
    assert t().startswith("Maestro · VSX · SGM 1_01")
    # chassis DB alone; hostname and HA Over LS with a CPsmo folder; not VSX when nothing says so
    plain = dict(general_info=gi("GW cluster"), vsx={}, read=reader({}), hostname="x")
    assert t(names=["/opt/CPshrd-R82/conf/chassis_priority_db.C"], **plain) == "Maestro · ACTIVE"
    assert t(names=["/opt/CPsmo-R82/log/smo_HFA_hook.elg"], **plain) == "Maestro · ACTIVE"
    # CPsmo without any Maestro sign and a plain HA cluster: still ClusterXL
    assert t(names=["/opt/CPsmo-R82/log/smo_HFA_hook.elg"], **{**plain, "cphaprob": HA}) == \
        "Cluster member · ClusterXL HA (active)"


def test_maestro_sgm_from_the_hostname():
    got = maestro(read=reader({}), names=["OS Assets"], hostname="sg-b-s02-03")
    assert got["SGM"] == "2_03" and got["Security Group"] == "sg-b"


def test_elasticxl_from_the_smo_layout():
    a = ASSETS_SMO.replace("Check Point Maestro", "Check Point ElasticXL").replace("Site Type: Maestro", "Site Type: ElasticXL").replace(
        "Gateway Type: VSX", "Gateway Type: Security Gateway")
    got = maestro(assets=a, vsx={}, general_info=gi("GW cluster"), read=reader({}), names=["OS Assets"])
    assert got["Type"] == "ElasticXL · SGM 1_01 · ACTIVE"
    assert got["Platform"] == "Appliance · ElasticXL · 9100, 9200"
    # CPsmo, no chassis DB, member-style hostname
    got = machine.classify(general_info=gi("GW cluster"), cphaprob=HA, hostname="exl-s01-02",
                           names=["/opt/CPsmo-R82/log/install_smo_R82.elg"])
    assert got["Type"] == "ElasticXL · SGM 1_02 · ACTIVE"


def test_problem_notification_is_spelled_out():
    bang = HA.replace("ACTIVE         lab-gw2", "ACTIVE(!)      lab-gw2")
    got = machine.classify(general_info=gi("GW cluster"), cphaprob=bang)["Type"]
    assert got == "Cluster member · ClusterXL HA (active, problem)"


def test_own_object_decides_management_roles():
    t = lambda roles, r=reg(log_server=1, smartevent=True): machine.classify(   # noqa: E731
        general_info=gi("MGMT"), registry=r, own_roles=roles)["Type"]
    assert t(["log_server"]) == "Log server"                    # the registry's SmartEventBlade does not win
    assert t(["smartevent", "log_server"]) == "Log server + SmartEvent"
    assert t(["smartevent"]) == "SmartEvent server"
    assert t(["primary_management", "smartevent", "log_server"]) == "Management + SmartEvent"
    assert t(["primary_management"]) == "Management"
    assert t(["secondary_management", "log_server"]) == "Secondary management"
    assert t(["secondary_management", "smartevent"]) == "Secondary management + SmartEvent"


def test_mds_role_from_the_sic_name_without_provider_block():
    sic = lambda dn: ('(\n\t: (SOFTWARE\n\t: (CheckPoint\n\t: (SIC\n\t\t:MySICname ("%s")\n\t)\n\t)\n\t)\n)\n' % dn)   # noqa: E731
    t = lambda r: machine.classify(general_info=gi("MDS"), registry=r)["Type"]   # noqa: E731
    assert t(sic("cn=cp_mgmt,o=mds-a..abcd12")) == "MDS"
    assert t(sic("cn=cp_mgmt_mds-b,o=mds-a..abcd12")) == "Secondary MDS or MLM"


def test_azure_and_cloud_markers():
    p = lambda a, names=(), files=None: machine.classify(   # noqa: E731
        general_info=gi("GW"), assets=a, names=list(names), read=reader(files or {})).get("Platform")
    assert p("Platform: Virtual Machine\n", ["Azure Cluster tester data"]) == "Cloud · Azure"
    assert p("Platform: Virtual Machine\n", ["/etc/cloud-version"], {"/etc/cloud-version": "platform azure\n"}) == "Cloud · Azure"
    assert p("Platform: Virtual Machine\n", ["/var/log/waagent.log"]) == "Cloud · Azure"
    assert p("Platform: Virtual Machine\n") == "VM · Hyper-V or Azure"


def test_captured_reads_the_general_info_date():
    from datetime import datetime
    assert machine.captured("Mon Dec  7 10:50:44 IST 2026") == datetime(2026, 12, 7, 10, 50, 44)
    assert machine.captured("") is None


def test_own_object_from_the_lab_objects_files():
    """The machine's own object, found by the registry's MySICname, decides its server type (lab captures)."""
    from pathlib import Path
    from cpinfo_viewer.policy import parse_c
    fx = Path(__file__).parent / "fixtures" / "topology"
    read = lambda stem, part: (fx / f"{stem}__{part}.txt").read_text()   # noqa: E731
    roles = lambda stem: machine.own_roles(read(stem, "registry"), [(parse_c(read(stem, "objects")), "objects_5_0.C")])   # noqa: E731
    assert machine._server_type(roles("lab-logserver_topo_20261207")) == "Log server"
    assert roles("lab-sme_20261203_2108") is None          # MDS-managed: only CP_RESERVED_MS, the registry decides
    assert machine._server_type(roles("sandbox-lab-gaia_topo_20261207_1050")).startswith("Management")
    assert machine.own_roles("", []) is None
