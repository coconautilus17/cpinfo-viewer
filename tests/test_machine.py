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
    assert t(reg(log_server=1, smartevent=True, correlation=1)) == "SmartEvent server"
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
    assert t("ElasticXL") == "ElasticXL member (active)"
    assert t("Maestro Security Group") == "Maestro Security Group member (active)"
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
    assert got == "Maestro Security Group member (active)"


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
    assert p("Platform: ProLiant DL360 Gen10\n") == "Open server · ProLiant DL360 Gen10"
    assert p("Model: Check Point Open Server\n") == "Open server"
    assert p("Platform: VMware Virtual Platform\nModel: Check Point Open Server\n") == "VM · VMware"
    assert p("") is None


def test_nothing_known_changes_nothing():
    """A collection or a cut-down cpinfo: no General Info, no registry. The Facts rules' Type stands."""
    assert machine.classify() == {}
    assert machine.classify(general_info=gi("MGMT")) == {}
