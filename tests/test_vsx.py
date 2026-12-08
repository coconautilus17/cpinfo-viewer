"""VSX readers: the context a capture was taken in, vsx stat, and the box's local.vsall (lab captures, R82)."""
from pathlib import Path

from cpinfo_viewer import vsx

FX = Path(__file__).parent / "fixtures" / "vsx"
VS0 = (FX / "vs0_vsxinfo.txt").read_text()
VS4 = (FX / "vs4_vsxinfo.txt").read_text()
VSALL = (FX / "local_vsall.txt").read_text()
SIC = (FX / "local_sic_name.txt").read_text()


def test_context_box_and_vd():
    assert vsx.context(VS0) == {"vsid": 0, "device": "lab-vsx1", "kind": "box"}
    assert vsx.context(VS4) == {"vsid": 4, "device": "lab-vsx1_vs-b", "kind": "vd"}
    assert vsx.context("Current context is nothing we know") is None


def test_vsx_stat_devices():
    st = vsx.vsx_stat(VS4)
    assert st["box"] == "lab-vsx1"
    assert [(d["vsid"], d["type"], d["name"]) for d in st["devices"]] == [
        (1, "virtual_switch", "vsw-ext"), (2, "virtual_router", "vr-core"), (3, "vs_bridge", "vsbm-a"),
        (4, "virtual_system", "vs-b")]
    vsb = st["devices"][3]
    assert vsb["policy"] == "LabVSB" and vsb["sic"] == "Trust"
    assert st["devices"][0]["policy"] == ""          # <Not Applicable>


def test_vsall_wiring():
    a = vsx.vsall(VSALL)
    assert a["members"] == ["lab-vsx1", "lab-vsx2"]
    d = a["devices"]
    assert sorted(d) == [0, 1, 2, 3, 4]
    assert (d[4]["name"], d[4]["type"], d[4]["domain"], d[4]["masters"]) == (
        "vs-b", "virtual_system", "Domain_B_Server", ["192.168.140.12"])
    assert [(w["dev"], w["to"], w["ip"]) for w in d[4]["wrps"]] == [("wrp256", 1, "172.16.10.2"),
                                                                     ("wrp257", 2, "172.16.20.2")]
    assert any(r["dev"] == "wrp257" and r["dest"] == "0.0.0.0" for r in d[4]["routes"])
    assert [(i["dev"], i["ip"]) for i in d[2]["interfaces"]] == [("eth5", "172.16.30.1")]
    assert d[2]["type"] == "virtual_router" and d[2]["domain"] == "Domain_A_Server"
    assert [i["dev"] for i in d[1]["interfaces"]] == ["eth3"] and d[1]["type"] == "virtual_switch"
    assert [(i["dev"], i["vlan"]) for i in d[3]["interfaces"]] == [("eth4.10", True), ("eth4.20", True)]
    assert d[3]["type"] == "vs_bridge"
    assert [(i["dev"], i["ip"]) for i in d[0]["interfaces"]] == [("eth1", "192.168.140.40"), ("eth2", "")]
    assert d[0]["type"] == "vsx_box" and d[0]["name"] == "lab-vsx-cluster"


def test_box_domain():
    assert vsx.box_domain(SIC) == "domain_a_server"
    assert vsx.box_domain(SIC, vsx.vsall(VSALL)) == "Domain_A_Server"
    assert vsx.box_domain("") == ""


def test_facts_and_non_vsx():
    assert vsx.facts(VS4) == {"VSX context": "4", "VSX device": "vs-b", "VSX box": "lab-vsx1",
                              "VSX devices": "1:vsw-ext,2:vr-core,3:vsbm-a,4:vs-b"}
    assert vsx.facts(VS0)["VSX context"] == "0" and vsx.facts(VS0)["VSX device"] == "lab-vsx1"
    assert vsx.facts("") == {}


def test_no_otp_in_output():
    assert "otp" not in repr(vsx.vsall(VSALL)).lower()


def _info(tmp_path, *sections):
    eq = "=" * 46
    text = "".join(f"{eq}\n{title}\n{eq}\n{body}\n" for title, body in sections)
    p = tmp_path / "x.info"
    p.write_text(text)
    return p


def test_vsx_facts_from_index(tmp_path):
    from cpinfo_viewer.index import IndexDB, build_index
    from cpinfo_viewer.rules import facts, xmlio
    STARTER = Path(__file__).resolve().parent.parent / "cpinfo_viewer" / "starter_profile"
    info = _info(tmp_path, ("General Info", "OS: Gaia\nType: VSX cluster\n"), ("VSX Information (CTX 0)", VS0),
                 ("[VS 4 vs-b] VSX Information (CTX 4)", VS4))
    build_index(info, tmp_path / "i.db")
    got = facts.extract(xmlio.load_dir(STARTER), IndexDB(tmp_path / "i.db", info))
    assert got["VSX context"] == "0" and got["VSX box"] == "lab-vsx1"
    assert got["VSX devices"] == "1:vsw-ext,2:vr-core,3:vsbm-a,4:vs-b"


def test_switch_context_has_no_box_name():
    """In a virtual switch's context vsx stat prints an empty Name: the box comes from the device's own name."""
    sw = VS4.replace("Virtual Device lab-vsx1_vs-b (ID 4)", "Virtual Device lab-vsx1_vsw-ext (ID 1)")
    sw = sw.replace("Name:            lab-vsx1\n", "Name:            \n", 1)
    assert sw != VS4 and "Name:            \n" in sw
    assert vsx.vsx_stat(sw)["box"] == ""
    f = vsx.facts(sw)
    assert (f["VSX context"], f["VSX device"], f["VSX box"]) == ("1", "vsw-ext", "lab-vsx1")


def test_box_domain_with_section_header():
    head = "-" * 66 + "\n/opt/CPsuite-R82/fw1/state/local/VSX/local.sic_name\n" + "-" * 66 + "\n"
    assert vsx.box_domain(head + SIC, vsx.vsall(VSALL)) == "Domain_A_Server"


def test_categories_take_vs_sections_by_their_own_names(tmp_path):
    """A VS part's '[VS n name] X' and '/vs/n/<path>' join whatever category X or <path> is in."""
    from cpinfo_viewer.index import IndexDB, build_index
    from cpinfo_viewer.rules import categories
    from cpinfo_viewer.rules.model import Category, SectionMatcher
    from cpinfo_viewer import attached
    info = tmp_path / "c.info"
    bar = b"=" * 46
    info.write_bytes(bar + b"\nnetstat -nap\n" + bar + b"\nbox sockets\n")
    attached.append_sections(info, "[VS 4 vs-b] files", [("/vs/4/opt/CPsuite-R82/fw1/log/fwd.elg", _txt(tmp_path, "x\n"))])
    with open(info, "ab") as f:
        f.write(bar + b"\n[VS 4 vs-b] netstat -nap\n" + bar + b"\nvs sockets\n")
    build_index(info, tmp_path / "i.db")
    idx = IndexDB(tmp_path / "i.db", info)
    c = Category("Net", [SectionMatcher("netstat -nap"), SectionMatcher("/opt/CPsuite-R82/fw1/log/fwd.elg")])
    names = [idx.sections()[i].name for i in categories.resolve(c, idx)]
    assert names == ["netstat -nap", "/vs/4/opt/CPsuite-R82/fw1/log/fwd.elg", "[VS 4 vs-b] netstat -nap"]


def _txt(tmp_path, text):
    p = tmp_path / "f.txt"
    p.write_text(text)
    return p
