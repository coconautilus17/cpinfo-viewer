"""Tiny VSX captures for tests, built from the lab fixtures (tests/fixtures/vsx)."""
import gzip
import io
import tarfile
from pathlib import Path

FX = Path(__file__).parent / "fixtures" / "vsx"
EQ = "=" * 46
F66 = "-" * 66
S24 = "-" * 24


def vsx_info_text(vsid: int, host: str = "lab-vsx1", devices: str | None = None) -> str:
    """The VSX Information body of a capture taken in context vsid (the VS4 fixture, renumbered)."""
    names = {0: None, 1: "vsw-ext", 2: "vr-core", 3: "vsbm-a", 4: "vs-b"}
    t = (FX / ("vs0_vsxinfo.txt" if vsid == 0 else "vs4_vsxinfo.txt")).read_text()
    if vsid not in (0, 4):
        t = t.replace("Virtual Device lab-vsx1_vs-b (ID 4)", f"Virtual Device lab-vsx1_{names[vsid]} (ID {vsid})")
    if devices:
        t = t.replace("vs-b ", devices + " ")
    return t.replace("lab-vsx1", host)


def vsx_cpinfo(tmp: Path, vsid: int, host: str = "lab-vsx1", date: str = "Tue Dec  8 18:00:00 IST 2026",
               devices: str | None = None, gz: bool = True) -> Path:
    body = (f"{EQ}\nGeneral Info\n{EQ}\nOS: Gaia\nVersion: R82 - Build 038\nType: VSX cluster\n"
            f"{EQ}\nSystem Information\n{EQ}\n{S24}\nhostname\n{S24}\n\nIssuing 'hostname' :  \n\n{host}\n\n"
            f"{S24}\ndate\n{S24}\n\nIssuing 'date' :  \n\n{date}\n\n"
            f"{EQ}\nVSX Information (CTX {vsid})\n{EQ}\n{vsx_info_text(vsid, host, devices)}\n")
    if vsid == 0:
        body += f"{EQ}\nFiles\n{EQ}\n{F66}\n/opt/CPsuite-R82/fw1/state/local/VSX/local.vsall\n{F66}\n" \
                + (FX / "local_vsall.txt").read_text() \
                + f"{F66}\n/opt/CPsuite-R82/fw1/state/local/VSX/local.sic_name\n{F66}\n" \
                + (FX / "local_sic_name.txt").read_text()
    name = f"{host}_vs{vsid}.info"
    p = tmp / (name + (".gz" if gz else ""))
    p.write_bytes(gzip.compress(body.encode()) if gz else body.encode())
    return p


def vsx_tar(tmp: Path, order=(0, 1, 4), host: str = "lab-vsx1") -> Path:
    out = tmp / f"{host}_vsx_20261208_1800.tar"
    with tarfile.open(out, "w") as tf:
        for v in order:
            p = vsx_cpinfo(tmp, v, host)
            tf.add(p, arcname=f"{host}_vsx_20261208_1800/{p.name}")
    return out


def vs_lean_tgz(tmp: Path, vsids=(1, 4)) -> Path:
    """The lean per-VS archive cpinfo_collect.sh writes: vs/<id>/cmd/NN.txt (first line the command) and
    vs/<id>/files/<absolute path>."""
    out = tmp / "vs.tgz"
    with tarfile.open(out, "w:gz") as tf:
        def add(name, text):
            data = text.encode()
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
        for v in vsids:
            add(f"vs/{v}/cmd/01.txt", f"ip route\ndefault via 172.16.20.1 dev wrp257 vs{v}\n")
            add(f"vs/{v}/cmd/02.txt", "fw stat\nHOST POLICY DATE\nlocalhost LabVSB 8Dec2026\n")
            add(f"vs/{v}/files/opt/CPshrd-R82/CTX/CTX0000{v}/log/cpd.elg", f"cpd log of vs{v}\n")
    return out


def vsx_collect_tar(tmp: Path, vsids=(1, 4), host: str = "lab-vsx1") -> Path:
    """What cpinfo_collect.sh leaves on a VSX: VS0's cpinfo plus vs.tgz, in one tar."""
    out = tmp / f"{host}_vsx_20261208_2100.tar"
    box = vsx_cpinfo(tmp, 0, host)
    lean = vs_lean_tgz(tmp, vsids)
    with tarfile.open(out, "w") as tf:
        tf.add(box, arcname=f"{host}_vsx_20261208_2100/{box.name}")
        tf.add(lean, arcname=f"{host}_vsx_20261208_2100/vs.tgz")
    return out
