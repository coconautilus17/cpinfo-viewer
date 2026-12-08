"""Generate a synthetic modern (R82-style) cpinfo for tests.

All content is invented. Structure follows the real format: level-1 sections
between 46 '=' lines, level-2 between 24 '-', level-3 between 23 '-', embedded
files between 66 '-' lines, placed at the end. Line numbers that DV's own
GeneralInfo rules read (FW1 7/11/12/15, uptime 7, uname -a 8, version line 4)
are kept exact.
"""
from __future__ import annotations

import binascii
import gzip
import io
import sqlite3
import tarfile
import tempfile
from pathlib import Path

EQ, D24, D23, D66 = "=" * 46, "-" * 24, "-" * 23, "-" * 66

BANNER = [
    "*" * 72,
    "                       Check Point Support Information                    ",
    "                           CPinfo 12.0 Build 912000123                           ",
    "",
    "                        (Last Mod.: Jan  1 2026 00:00:00)                              ",
    "",
    "*" * 72,
    "",
]


def l1(name):
    return [EQ, name, EQ]


def l2(name):
    return [D24, name, D24]


def l3(name):
    return [D23, name, D23]


def emb(path):
    return [D66, path, D66]


def _sqlite_bytes(rows: int = 3) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "t.sqlite"
        con = sqlite3.connect(p)
        con.execute("create table t(id integer primary key, name text)")
        con.executemany("insert into t(name) values (?)", [(f"row{i}",) for i in range(rows)])
        con.commit()
        con.close()
        return p.read_bytes()


def _uue(name: str, data: bytes) -> list[str]:
    out = ["", f"begin 0666 {name}"]
    for i in range(0, len(data), 45):
        out.append(binascii.b2a_uu(data[i:i + 45]).decode("ascii").rstrip("\n"))
    out += ["`", "end", ""]
    return out


def build_lines(big_lines: int = 0) -> list[str]:
    L: list[str] = list(BANNER)
    L += l1("General Info") + ["OS: Gaia", "Version: R82 - Build 777", "Type: MGMT", ""]
    L += l1("CP components") + [
        "CPshared                 :\t\tYes\tVer:6.0\t\tSP:5\t\tMSP:5\t\t",
        "MGMT                     :\t\tYes\tVer:6.0\t\tSP:5\t\tMSP:5\t\t",
        "FW1                      :\t\tYes\tVer:6.0\t\tSP:5\t\tMSP:5\t\t",
        "",
    ]
    L += l1("CP Status") + [""] + l2("CP Status - FW") + [""] + \
        l3("CP Status - FW (/opt/CPshrd-R82/bin/cpstat -f policy fw)") + \
        ["Product name:               Firewall", "Policy name:                Standard", ""] + \
        l2("CP Status - OS") + [""] + \
        l3("CP Status - OS (/opt/CPshrd-R82/bin/cpstat -f sensors os)") + ["Temperature Sensors", ""]
    L += l1("FireWall-1 Management (fwm) Version Information") + [
        "This is Check Point Security Management Server R82 - Build 035", ""]
    L += l1("FireWall-1 Version Information") + ["This is Check Point's software version R82 - Build 777", ""]
    L += l1("System Information") + [""]
    L += l2("date") + ["", "Issuing 'date' :  ", "", "Thu Jan  1 10:00:00 IST 2026", ""]
    L += l2("hostname") + ["", "Issuing 'hostname' :  ", "", "synthetic-gw", ""]
    L += l2("uptime") + ["", "Issuing 'uptime' :  ", "", " 10:00:00 up 3 days,  1 user,  load average: 0.10, 0.20, 0.30", ""]
    L += l2("uname -a") + ["", "", "Issuing 'uname -a' :", "",
                           "Linux synthetic-gw 4.18.0-372.9.1cpx86_64 #1 SMP x86_64 x86_64 x86_64 GNU/Linux", ""]
    L += l2("FW1") + [
        "key:\t AddSnmp        \t\tFailed to find the value",
        "key:\t Auth           \t\t0",
        "key:\t Encryption     \t\t1",
        "key:\t FireWall       \t\t1",
        "key:\t FWDIR          \t\t/opt/CPsuite-R82/fw1",
        "key:\t FWManagement   \t\t1",
        "key:\t IsConfigured   \t\t1",
        "key:\t Management     \t\t1",
        "key:\t Primary        \t\t1",
        "key:\t ProductName    \t\tFailed to find the value",
        "key:\t Unlimit        \t\t1",
        "key:\t VSX            \t\tFailed to find the value",
        "",
    ]
    L += l2("OS Assets") + ["Platform: VMware Virtual Platform", "Model: Check Point Open Server", "Number of Cores: 4", ""]
    L += l2("Free Memory Information - free -k -t") + [
        "              total        used        free      shared  buff/cache   available",
        "Mem:        8000000     2000000     1000000      100000     5000000     5500000",
        "Swap:       4000000           0     4000000", ""]
    L += l2("df -k") + ["", "Issuing 'df -k' :  ", "",
                        "Filesystem                      1K-blocks     Used Available Use% Mounted on",
                        "/dev/mapper/vg_splat-lv_current  33538048 17784936  15753112  54% /",
                        "/dev/mapper/vg_splat-lv_log      31441920  7124100  24317820  23% /var/log", ""]
    L += l2("ethtool") + [""] + l3("ethtool eth0") + ["Settings for eth0:", "\tLink detected: yes", ""] + \
        l3("ethtool eth1") + ["Settings for eth1:", "\tLink detected: no", ""]
    L += l2("netstat -nap") + [
        "Active Internet connections (servers and established)",
        "Proto Recv-Q Send-Q Local Address           Foreign Address         State       PID/Program name",
        "tcp        0      0 0.0.0.0:18190           0.0.0.0:*               LISTEN      2001/fwm",
        "tcp       10      0 0.0.0.0:443             0.0.0.0:*               LISTEN      2002/httpd2",
        "tcp        2      0 0.0.0.0:18264           0.0.0.0:*               LISTEN      2003/cpca", ""]
    L += l2("install log") + ["install policy done", "policyserver started", ""]
    L += l1("DLL/EXEC/Kernel/Hotfix versions") + [""] + l2("Hotfix versions") + [
        "fw1_wrapper_HOTFIX_R82_JHF_T42 ;\t998000042 ;\twrapper ;\tHFA_tools ; \t jumbo",
        "cpinfo_HOTFIX ;\t994000001 ;\tcpinfo ;\tHFA_tools ; \t tools", ""]
    L += l1("Log configuratioin") + ["log a", ""]
    L += l1("Log configuratioin") + ["log b", ""]
    L += l1("Java parameters") + ["-Xmx256m", ""]
    L += emb("/opt/CPsuite-R82/fw1/conf/gui-clients") + ["192.0.2.5", ""]
    msgs = ["Jan  1 10:00:00 synthetic-gw kernel: boot ok"] + \
        [f"Jan  1 10:00:{i % 60:02d} synthetic-gw cpd[100]: message number {i}" for i in range(big_lines)]
    L += emb("/var/log/messages") + msgs + [""]
    L += emb("/opt/CPsuite-R82/fw1/log/vpnd.elg") + ["[vpnd 1]@synthetic-gw ike negotiation started", ""]
    L += emb("/var/opt/CPsuite-R82/fw1/state/test.sqlite.UUE") + _uue("test.sqlite", _sqlite_bytes())
    return L


def make_synthetic(out_dir: Path, big_lines: int = 0, name: str = "modern.info") -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / name
    p.write_text("\n".join(build_lines(big_lines)) + "\n", encoding="utf-8", newline="\n")
    return p


def make_gz(info: Path) -> Path:
    gz = info.with_name(info.name + ".gz")
    gz.write_bytes(gzip.compress(info.read_bytes()))
    return gz


def make_tar_gz(info: Path, extra_name: str = "x_migrate_export_out.tgz") -> Path:
    tgz = info.with_name(info.stem + ".info.tar.gz")
    with tarfile.open(tgz, "w:gz") as tf:
        tf.add(info, arcname=f"home/admin/{info.name}")
        data = b"not a real export"
        ti = tarfile.TarInfo(extra_name)
        ti.size = len(data)
        tf.addfile(ti, io.BytesIO(data))
    return tgz


def make_policy_info(out_dir: Path) -> Path:
    """The synthetic cpinfo plus an embedded objects_5_0.C and rulebases_5_0.fws.
    A gateway-style objects.C (netobj table) comes first, as in real R82 cpinfos."""
    from policy_files import OBJECTS_C, RULEBASES_FWS
    lines = build_lines()
    lines += emb("/opt/CPsuite-R82/fw1/conf/objects.C") + ["(", "\t:netobj (", "\t\t: (gw-only", "\t\t\t:ipaddr (10.9.9.9)", "\t\t)", "\t)", ")", ""]
    lines += emb("/opt/CPsuite-R82/fw1/conf/objects_5_0.C") + OBJECTS_C.split("\n")
    lines += emb("/opt/CPsuite-R82/fw1/conf/rulebases_5_0.fws") + RULEBASES_FWS.split("\n")
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "policy.info"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return p


def make_topology_info(out_dir: Path) -> Path:
    """The synthetic cpinfo plus the lab management's objects_5_0.C, registry SIC block and ICA records
    (tests/fixtures/topology), so the topology map has a management to draw."""
    fx = Path(__file__).parent / "topology"
    stem = "sandbox-lab-gaia_topo_20261207_1050"
    lines = build_lines()
    lines += emb("/opt/CPsuite-R82/fw1/conf/objects_5_0.C") + (fx / f"{stem}__objects.txt").read_text().split("\n")
    lines += emb("/opt/CPshrd-R82/registry/HKLM_registry.data") + (fx / f"{stem}__registry.txt").read_text().split("\n")
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "topology.info"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return p
