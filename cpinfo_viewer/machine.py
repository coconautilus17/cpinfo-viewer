"""What kind of machine a cpinfo was taken on, for the library: Type (its role, cluster mode, virtual device) and
Platform (VM, cloud, appliance or open server), plus a few facts that only some machines have (a Spark's Version, a
Maestro or ElasticXL member's Security Group, SGM, SMO Master, Members, Sites, Orchestrators, Serial). Reads sections
the index already found; returns only what it could tell, so the Facts rules' own Type stands when it cannot."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Callable

from .topology import sources as S
from .topology.model import ROLE_TITLE

_VM = (("standard pc", "VM · KVM"), ("kvm", "VM · KVM"), ("qemu", "VM · KVM"), ("bochs", "VM · KVM"),
       ("vmware", "VM · VMware"), ("virtualbox", "VM · VirtualBox"), ("nutanix", "VM · Nutanix"),
       ("ahv", "VM · Nutanix"), ("openstack", "VM · OpenStack"), ("amazon", "Cloud · AWS"), ("ec2", "Cloud · AWS"),
       ("google", "Cloud · GCP"), ("azure", "Cloud · Azure"), ("hvm domu", "VM · Xen or AWS"), ("xen", "VM · Xen or AWS"),
       ("virtual machine", "VM · Hyper-V or Azure"))
# Check Point appliance platforms: QM-30-00, PL-20-00, ST-6000-L, 7S-10-00
_PLATFORM_CODE = re.compile(r"^[A-Z0-9]{2,3}-\d{2,4}(?:-[A-Z0-9]{1,2})?$")
_APPLIANCE_MODEL = re.compile(r"^(check\s?point|smart-1|quantum)\b", re.I)
_CHECK_POINT = re.compile(r"^Check\s?Point\s+", re.I)

# Quantum Spark (no General Info, no OS Assets on the box)
SPARK_SECTIONS = re.compile(r"^(show diag|du /pfrm2\.0|sofaware)$", re.I)
SPARK_VER = re.compile(r"This is Check Point's (\S+) Appliance (R[\d.]+)(?: - Build (\d+))?")

# Maestro and ElasticXL (the SMO stack)
_SMO_MEMBER_MODEL = re.compile(r"^\s*Site \d+ Member \S+ Model:\s*(?:Check\s?Point\s+)?(.+?)\s*$", re.M | re.I)
HCP_SP = re.compile(r'"scalable-platform":\{"enabled":true,"site-id":(\d+),"member-id":(\d+)\}')
SMO_LINE = re.compile(r"^\[(\d+ \w+ +\d+:\d\d:\d\d)\].*\[SMO\]: Current blade \((\d+)_(\d+)\) is (now|no longer) "
                      r"SMO Mgmt Master", re.M)
_SGM_HOST = re.compile(r"^(.+)-s(\d\d)-(\d\d)$")
SMO_TRUST_DAYS = 2           # an SMO Master line counts only this close to the collection date

Read = Callable[[str], str]


def _line(text: str, key: str) -> str:
    m = re.search(rf"^\s*{key}:\s*(.+?)\s*$", text or "", re.M | re.I)
    return m.group(1) if m else ""


def captured(date: str) -> datetime | None:
    """General Info's Date (Mon Dec  7 10:50:44 IST 2026), or a log collection's (2026-12-23 22:36:39), as a
    datetime; None when it does not parse."""
    iso = re.fullmatch(r"\s*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s*", date or "")
    if iso:
        return datetime.strptime(iso.group(1), "%Y-%m-%d %H:%M:%S")
    m = re.search(r"([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d\d:\d\d:\d\d)\s+(?:\S+\s+)?(\d{4})", date or "")
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)} {m.group(4)}", "%b %d %H:%M:%S %Y")
    except ValueError:
        return None


def _local(state: dict) -> str:
    """This member's state from the cphaprob local row, as printed; a trailing (!) reads ", problem"."""
    raw = next((m["state"] for m in state.get("members", []) if m["local"]), "")
    return raw[:-3] + ", problem" if raw.endswith("(!)") else raw


def _cluster(state: dict, prefix: str = "Cluster member · ") -> str:
    """A ClusterXL member's type from cphaprob state's Cluster Mode, with its own state when the local row shows it."""
    mode = state.get("mode", "")
    low = mode.lower()
    local = _local(state).lower()
    tail = f" ({local})" if local else ""
    if "virtual system load sharing" in low:
        return prefix + "VSLS" + tail
    if "high availability" in low:
        return prefix + "ClusterXL HA" + tail
    if "load sharing" in low:
        how = next((w for w in ("Multicast", "Unicast") if w.lower() in low), "")
        return prefix + "ClusterXL Load Sharing" + (f", {how}" if how else "") + tail
    return (prefix + mode if mode else prefix.rstrip(" ·")) + tail


# ---------- Spark ----------

def _is_spark(gi_os: str, names, read: Read) -> bool:
    return ("embedded" in gi_os.lower()
            or any(SPARK_SECTIONS.match(n) for n in names)
            or any(n.startswith("/opt/fw1/registry/") for n in names)
            or ("CP components" in names and re.search(r"^\s*SG80\s*:\s*Yes", read(r"^CP components$"), re.M | re.I)
                is not None))


# ---------- Maestro / ElasticXL ----------

def _smo_kind(assets: str) -> str:
    """'Maestro', 'ElasticXL' or '' from OS Assets' SMO layout."""
    m = (re.search(r"^\s*Site \d+ Site Type:\s*(.+?)\s*$", assets or "", re.M)
         or re.search(r"^\s*General System Model:\s*(?:Check\s?Point\s+)?(.+?)\s*$", assets or "", re.M))
    return m.group(1) if m else ""


def _smo_product(assets: str, names, hostname: str, mode: str, hcp: str) -> str:
    """'Maestro', 'ElasticXL' or '' for this machine. Maestro is checked first: an SGM has the chassis DB and runs
    HA Over LS; ElasticXL has the same CPsmo stack without either."""
    kind = _smo_kind(assets).lower()
    low = mode.lower()
    smo = any(re.search(r"(^|/)CPsmo-R", n) for n in names)
    chassis = any(n.endswith("/conf/chassis_priority_db.C") for n in names)
    if ("maestro" in kind or chassis or '"platform":"check point maestro"' in hcp.lower()
            or "maestro" in low or "security group" in low or any(n.lower().startswith(("asg ", "asg_")) for n in names)
            or (smo and "over ls" in low)):
        return "Maestro"
    if ("elasticxl" in kind or "elasticxl" in low or "elasticxl" in hcp.lower()
            or (smo and not chassis and _SGM_HOST.match(hostname or ""))):
        return "ElasticXL"
    return ""


def _sgm_id(hcp: str, hostname: str, fwk: str) -> str:
    m = HCP_SP.search(hcp)
    if m:
        return f"{int(m.group(1))}_{int(m.group(2)):02d}"
    m = _SGM_HOST.match(hostname or "")
    if m:
        return f"{int(m.group(2))}_{int(m.group(3)):02d}"
    lines = SMO_LINE.findall(fwk)
    return f"{int(lines[-1][1])}_{int(lines[-1][2]):02d}" if lines else ""


def _smo_master(fwk: str, cpdiag: str, collected: datetime | None) -> str:
    """'yes', 'no', 'unknown' (the newest line is not from around the collection) or '' (nothing says)."""
    lines = SMO_LINE.findall(fwk)
    if lines:                        # log order is time order; the newest line wins
        when, _, _, now = lines[-1]
        if collected is not None:
            try:
                at = datetime.strptime(f"{' '.join(when.split()[:2])} {collected.year}", "%d %b %Y")
            except ValueError:
                return "unknown"
            if at > collected + timedelta(days=SMO_TRUST_DAYS):
                at = at.replace(year=collected.year - 1)
            if abs((collected - at).days) > SMO_TRUST_DAYS:
                return "unknown"
        return "yes" if now == "now" else "no"
    if "local blade smo" in cpdiag:
        return "yes"
    return ""


def _smo_facts(product: str, assets: str, cl: dict, read: Read, hostname: str, collected,
               vsx_box: bool) -> dict[str, str]:
    hcp = read(r"/tmp/cpinfo_hcp_log$")
    fwk = read(r"/fw1/log/fwk\.elg$")
    sgm = _sgm_id(hcp, hostname, fwk)
    master = _smo_master(fwk, read(r"/cpdiag\.elg$"), collected)
    vsx_on = (vsx_box or _line(assets, "General System Gateway Type").upper() == "VSX"
              or '"vsx-settings":{"enabled":true' in hcp)
    state = _local(cl) if cl.get("clustered") else ""
    parts = [product, "VSX" if vsx_on else "", f"SGM {sgm}" if sgm else "", "SMO Master" if master == "yes" else "",
             state]
    out = {"Type": " · ".join(p for p in parts if p)}
    group = (re.search(r'"management-name":"([^"]+)"', hcp) or
             re.search(r"Context is set to Virtual Device (\S+) \(ID 0\)", read(S.CPHAPROB)) or
             _SGM_HOST.match(hostname or ""))
    if group:
        out["Security Group"] = group.group(1)
    if sgm:
        out["SGM"] = sgm
    if master:
        out["SMO Master"] = master
    health = re.findall(r"^\s*Site \d+ Member (\S+) Health:\s*(\S+)", assets or "", re.M)
    if health:
        out["Members"] = f"{len(health)} (" + ", ".join(f"{m} {h}" for m, h in health) + ")"
    sites = _line(assets, "General System Number Of Sites")
    if sites:
        out["Sites"] = sites
    mho = re.findall(r"^\s*Site \d+ (MHO\d+) Status:\s*(\S+)", assets or "", re.M)
    if mho:
        out["Orchestrators"] = ", ".join(f"{k} {v}" for k, v in mho)
    if sgm:
        serial = re.search(rf"^\s*Site \d+ Member {re.escape(sgm)} Serial:\s*(\S+)", assets or "", re.M)
        if serial:
            out["Serial"] = serial.group(1)
    return out


# ---------- Type ----------

def own_roles(registry: str, roots) -> list[str] | None:
    """The roles (topology.model.roles_of) of this machine's own object: the one whose sic_name is the registry's
    MySICname, in the first of roots [(parsed objects file, its path)] that has it. None when it is not found."""
    from .topology.model import from_objects
    from .topology.sic import same_dn
    sic = (S.registry_sic(registry) or {}).get("my_sic_name") if registry else None
    if not sic:
        return None
    for root, path in roots:
        machines, _ = from_objects(root, path)
        m = next((m for m in machines if same_dn(m.sic.get("name"), sic)), None)
        if m is not None and m.roles != ["copy"]:
            return list(m.roles)
    return None



def _server_type(roles: list[str]) -> str:
    """Management, log server and SmartEvent from the machine's own object (topology.model.roles_of)."""
    se = " + SmartEvent" if "smartevent" in roles else ""
    if "primary_management" in roles:
        return "Management" + se
    if "secondary_management" in roles:
        return "Secondary management" + se
    if "log_server" in roles:
        return "Log server" + se
    if "smartevent" in roles:
        return "SmartEvent server"
    return ""


def _mds(registry: str) -> str:
    flags = S.registry_mds(registry) if registry else None
    if flags and flags.get("primary") is not None:
        if flags["primary"]:
            return "MDS"
        return "Secondary MDS" if flags.get("login_server") else "MLM"
    sic = (S.registry_sic(registry) or {}).get("my_sic_name") if registry else None
    if sic and re.match(r"\s*cn=cp_mgmt_", sic, re.I):          # cn=cp_mgmt_<this host>,o=<the primary's CA>
        return "Secondary MDS or MLM"
    return "MDS"


def _type(gi_type: str, registry: str, cl: dict, own_roles) -> str:
    up = gi_type.upper()
    roles = S.registry_roles(registry) if registry else None
    if "STANDALONE" in up or (roles and roles["management"] and roles["firewall"]):
        return "Standalone"
    own = _server_type(list(own_roles or []))
    if own:
        return own
    if roles and roles["management"]:           # no own object: the registry; AnalyzerCorrelationUnit is SmartEvent
        se = " + SmartEvent" if roles["correlation"] else ""
        if roles["primary"]:
            return "Management" + se
        if roles["log_server"]:
            return "Log server" + se
        return "Secondary management" + se
    if cl["clustered"]:
        return _cluster(cl)
    if "GW" in up or (roles and roles["firewall"]):
        return "Gateway"
    return ""


# ---------- Platform ----------

def _azure(names, read: Read) -> bool:
    if any(n == "Azure Cluster tester data" or "waagent" in n.lower() for n in names):
        return True
    return any(n.endswith("/etc/cloud-version") for n in names) and "azure" in read(r"/etc/cloud-version$").lower()


def _platform(assets: str, spark: bool, spark_line: str, smo: str, names, read: Read) -> str:
    platform, model = _line(assets, "Platform"), _line(assets, "Model")
    short = _CHECK_POINT.sub("", model)
    if spark:
        m = SPARK_VER.search(spark_line)
        name = m.group(1) if m else short
        return "Appliance · Quantum Spark" + (f" {name}" if name else "")
    if smo:
        models = sorted(set(_SMO_MEMBER_MODEL.findall(assets or "")))
        return f"Appliance · {smo}" + (f" · {', '.join(models)}" if models else "")
    if _azure(names, read):
        return "Cloud · Azure"
    low = f"{platform} {model}".lower()
    vm = next((label for key, label in _VM if key in low), None)
    if vm:                                     # a VM's model can still say "Check Point Open Server"
        return vm
    if "open server" in model.lower():
        return "Open server" + (f" · {platform}" if platform else "")
    if _APPLIANCE_MODEL.match(model) or _PLATFORM_CODE.match(platform):
        return "Appliance · " + (short or platform)
    if platform or model:
        return "Open server · " + (platform or model)
    return ""


def classify(general_info: str = "", registry: str = "", cphaprob: str = "", assets: str = "",
             vsx: dict | None = None, vsx_type: str = "", names=(), read: Read | None = None, hostname: str = "",
             collected: datetime | None = None, own_roles=None) -> dict[str, str]:
    """{"Type", "Platform", ...}, each only when the sections tell it. general_info, cphaprob and assets are the bodies
    of General Info, High Availability State (cphaprob state) and OS Assets; registry is HKLM_registry.data; vsx the
    VSX facts (vsx.facts) and vsx_type the capture's device type (virtual_router, virtual_switch, ...); names the
    cpinfo's section and file names; read(rx) the text of the first of them whose name matches rx ('' when none);
    hostname and collected the Hostname and Date facts; own_roles the roles of this machine's own object in its objects
    file (topology.model.roles_of), when it was found.

    Order: virtual device, Maestro / ElasticXL (before VSX: an SGM can be a VSX box), VSX box, MDS, Spark,
    Standalone, management servers, ClusterXL member, gateway."""
    names = list(names)
    read = read or (lambda rx: "")
    vsx = vsx or {}
    cl = S.cphaprob_state(cphaprob) if cphaprob else {"clustered": False}
    out: dict[str, str] = {}
    ctx = vsx.get("VSX context")
    smo = ""
    spark = False
    if ctx and ctx != "0":
        title = ROLE_TITLE.get(vsx_type) or "Virtual System"
        if title.startswith("Virtual System"):
            title = "Virtual System"            # a VS in bridge mode is still a Virtual System by number
        dev = vsx.get("VSX device", "")
        out["Type"] = f"{title} {ctx}" + (f" · {dev}" if dev else "")
    else:
        hcp = read(r"/tmp/cpinfo_hcp_log$") if any(n.endswith("/tmp/cpinfo_hcp_log") for n in names) else ""
        smo = _smo_product(assets, names, hostname, cl.get("mode", "") if cl["clustered"] else "", hcp)
        if smo:
            out.update(_smo_facts(smo, assets, cl, read, hostname, collected, ctx == "0"))
        elif ctx == "0":
            out["Type"] = _cluster(cl, "VSX cluster member · ") if cl["clustered"] else "VSX gateway"
        elif "MDS" in _line(general_info, "Type").upper():
            out["Type"] = _mds(registry)
        else:
            spark = _is_spark(_line(general_info, "OS"), names, read)
            if spark:
                out["Type"] = "Quantum Spark" + (" · " + _cluster(cl, "cluster member") if cl["clustered"] else "")
            else:
                typ = _type(_line(general_info, "Type"), registry, cl, own_roles)
                if typ:
                    out["Type"] = typ
    spark_line = read(r"^FireWall-1 Version Information$") if spark else ""
    if spark:
        m = SPARK_VER.search(spark_line)
        if m:
            out["Version"] = m.group(2) + (f" - Build {m.group(3)}" if m.group(3) else "")
    plat = _platform(assets, spark, spark_line, smo, names, read)
    if plat:
        out["Platform"] = plat
    return out
