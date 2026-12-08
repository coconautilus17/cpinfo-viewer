"""The inside of a VSX box, drawn from its VS0 capture (lab fixtures, R82)."""
from pathlib import Path

from cpinfo_viewer import topology
from cpinfo_viewer.topology.sources import Sources

FX = Path(__file__).parent / "fixtures" / "vsx"
VS0 = (FX / "vs0_vsxinfo.txt").read_text()
VS4 = (FX / "vs4_vsxinfo.txt").read_text()
VSALL = (FX / "local_vsall.txt").read_text()
SIC = (FX / "local_sic_name.txt").read_text()
VSALL_P = "/opt/CPsuite-R82/fw1/state/local/VSX/local.vsall"
SIC_P = "/opt/CPsuite-R82/fw1/state/local/VSX/local.sic_name"


def _split(info: str) -> dict[str, str]:
    """The VSX Information body split into its subsections, by name, like the index serves them."""
    out, name, buf = {}, None, []
    lines = info.splitlines()
    i = 0
    while i < len(lines):
        if lines[i] == "-" * 24 and i + 2 < len(lines) and lines[i + 2] == "-" * 24:
            if name:
                out[name] = "\n".join(buf)
            name, buf = lines[i + 1], []
            i += 3
            continue
        buf.append(lines[i])
        i += 1
    if name:
        out[name] = "\n".join(buf)
    return out


def _map(vsid=0, info=VS0, with_vsall=True, extra=None):
    secs = {f"VSX Information (CTX {vsid})": "", **_split(info)}
    if with_vsall:
        secs[VSALL_P], secs[SIC_P] = VSALL, SIC
    secs.update(extra or {})
    return topology.build(Sources(list(secs), lambda n: secs[n]), "lab-vsx1")


def _by(m):
    return {n["id"]: n for n in m["nodes"]}


def test_lab_box_map():
    m = _map()
    assert m["kind"] == "vsx" and m["this"] == "lab-vsx-cluster"
    by = _by(m)
    assert sorted(by) == ["lab-vsx-cluster", "vr-core", "vs-b", "vsbm-a", "vsw-ext"]
    assert [by[x]["roles"][0] for x in ("lab-vsx-cluster", "vsw-ext", "vr-core", "vsbm-a", "vs-b")] == [
        "vsx_box", "virtual_switch", "virtual_router", "vs_bridge", "virtual_system"]
    assert by["vs-b"]["foreign"] and by["vs-b"]["domain"] == "Domain_B_Server"
    assert not by["vr-core"]["foreign"] and by["vr-core"]["domain"] == "Domain_A_Server"
    assert [(i["dev"], i["vlan"]) for i in by["vsbm-a"]["interfaces"]] == [("eth4.10", True), ("eth4.20", True)]
    assert by["vs-b"]["policy"] == "LabVSB" and by["vs-b"]["vsid"] == 4
    wrps = {(e["from"], e["to"]) for e in m["edges"] if e["kind"] == "wrp"}
    assert wrps == {("vs-b", "vsw-ext"), ("vs-b", "vr-core")}
    assert {e["from"] for e in m["edges"] if e["kind"] == "hosted_on"} == {"vsw-ext", "vr-core", "vsbm-a", "vs-b"}
    assert all(e["label"] for e in m["edges"] if e["kind"] == "wrp")
    assert m["findings_count"] == {"error": 0, "warn": 0, "note": 0}


def test_untrusted_vs_is_an_error():
    bad = VS0.replace("   4 | S vs-b                  | LabVSB                |  8Dec2026 17:59 | <No Policy>              | Trust",
                      "   4 | S vs-b                  | LabVSB                |  8Dec2026 17:59 | <No Policy>              | Untrusted")
    assert bad != VS0
    m = _map(info=bad)
    assert any(f["level"] == "error" for f in _by(m)["vs-b"]["findings"])


def test_vs_without_policy_warns():
    bad = VS0.replace("| LabVSB                |  8Dec2026 17:59", "| <No Policy>           |                ")
    assert bad != VS0
    assert any(f["level"] == "warn" for f in _by(_map(info=bad))["vs-b"]["findings"])


def test_without_vsall_devices_from_vsx_stat():
    m = _map(with_vsall=False)
    assert m["kind"] == "vsx" and len(m["nodes"]) == 5
    assert any("VS0" in n for n in m["notes"])
    assert not [e for e in m["edges"] if e["kind"] == "wrp"]


def test_vs_capture_alone():
    m = _map(vsid=4, info=VS4, with_vsall=False)
    assert m["kind"] == "vsx" and len(m["nodes"]) == 5 and _by(m)["vs-b"]["this"]


# ---------- VSX on a management's map (the MDS domains' objects files) ----------
OBJ_A = (FX / "objects_domain_a.C").read_text()
OBJ_B = (FX / "objects_domain_b.C").read_text()
PA = "/opt/CPmds-R82/customers/Domain_A_Server/CPsuite-R82/fw1/conf/objects_5_0.C"
PB = "/opt/CPmds-R82/customers/Domain_B_Server/CPsuite-R82/fw1/conf/objects_5_0.C"


def _domain_map(domain, files):
    from cpinfo_viewer.policy import parse_c
    from cpinfo_viewer.topology.model import slots_of
    secs = dict(files)
    mine = [n for n in secs if f"/customers/{domain}/" in n]
    others = {}
    for n, t in secs.items():
        if n not in mine:
            others.update(slots_of(parse_c(t)))
    return topology.build(Sources(mine, lambda n: secs[n]), None, domain=domain, slots=others)


def test_domain_a_map():
    m = _domain_map("Domain_A_Server", {PA: OBJ_A, PB: OBJ_B})
    by = _by(m)
    assert by["lab-vsx-cluster"]["vsx"] and by["lab-vsx-cluster"]["roles"][0] == "cluster"
    assert by["lab-vsx1"]["vsx"] and by["lab-vsx1"]["roles"][0] == "cluster_member"
    assert {by[x]["roles"][0] for x in ("vsw-ext", "vr-core", "vsbm-a", "vs-b")} == {
        "virtual_switch", "virtual_router", "vs_bridge", "virtual_system"}
    assert by["vs-b"]["foreign"] and by["vs-b"]["domain"] == "Domain_B" and by["vs-b"]["vsid"] == 4
    assert not by["vr-core"]["foreign"] and by["vr-core"]["vsid"] == 2
    assert {e["from"] for e in m["edges"] if e["kind"] == "hosted_on" and e["to"] == "lab-vsx-cluster"} == {
        "vsw-ext", "vr-core", "vsbm-a", "vs-b"}
    assert not [x for x in by if x.startswith("lab-vsx1_") or x.startswith("lab-vsx2_")]
    assert by["vs-b"]["members"] == [] and sorted(by["vr-core"]["members"]) == ["lab-vsx1_vr-core", "lab-vsx2_vr-core"]


def test_domain_b_map_with_its_box_elsewhere():
    m = _domain_map("Domain_B_Server", {PA: OBJ_A, PB: OBJ_B})
    by = _by(m)
    assert by["vs-b"]["roles"][0] == "virtual_system" and not by["vs-b"]["foreign"] and by["vs-b"]["vsid"] == 4
    box = by["lab-vsx-cluster"]
    assert box["missing"] and box["foreign"] and box["vsx"] and "Domain_A" in box["label"]
    assert any(e["from"] == "vs-b" and e["to"] == "lab-vsx-cluster" and e["kind"] == "hosted_on" for e in m["edges"])
    assert not [x for x in by if x.startswith("lab-vsx1")]


def test_domain_b_map_alone():
    m = _domain_map("Domain_B_Server", {PB: OBJ_B})
    by = _by(m)
    assert by["vs-b"]["roles"][0] == "virtual_system"
    assert "another domain" in by["vs-b"]["label"]
    assert "lab-vsx-cluster" not in by and not [x for x in by if x.startswith("lab-vsx1")]
