"""What kind of machine a cpinfo was taken on, for the library: Type (its role, cluster mode, virtual device) and
Platform (VM, cloud, appliance or open server). Reads sections the index already found; returns only what it could
tell, so the Facts rules' own Type stands when it cannot."""
from __future__ import annotations

import re

from .topology import sources as S
from .topology.model import ROLE_TITLE

_VM = (("standard pc", "VM · KVM"), ("kvm", "VM · KVM"), ("qemu", "VM · KVM"), ("bochs", "VM · KVM"),
       ("vmware", "VM · VMware"), ("virtualbox", "VM · VirtualBox"), ("nutanix", "VM · Nutanix"),
       ("ahv", "VM · Nutanix"), ("openstack", "VM · OpenStack"), ("amazon", "Cloud · AWS"), ("ec2", "Cloud · AWS"),
       ("google", "Cloud · GCP"), ("azure", "Cloud · Azure"), ("hvm domu", "VM · Xen or AWS"), ("xen", "VM · Xen or AWS"),
       ("virtual machine", "VM · Hyper-V or Azure"))
_PLATFORM_CODE = re.compile(r"^[A-Z]{2,3}-\d\d-\d\d$")      # Check Point appliance platforms: QM-30-00, PL-20-00


def _line(text: str, key: str) -> str:
    m = re.search(rf"^\s*{key}:\s*(.+?)\s*$", text or "", re.M | re.I)
    return m.group(1) if m else ""


def _cluster(state: dict, names, prefix: str = "Cluster member · ") -> str:
    """A cluster member's type from cphaprob state's Cluster Mode, with its own state when the local row shows it."""
    mode = state.get("mode", "")
    low = mode.lower()
    local = next((m["state"].lower() for m in state.get("members", []) if m["local"]), "")
    tail = f" ({local})" if local else ""
    if "elasticxl" in low:
        return "ElasticXL member" + tail
    if "maestro" in low or "security group" in low or any(n.lower().startswith(("asg ", "asg_")) for n in names):
        return "Maestro Security Group member" + tail
    if "virtual system load sharing" in low:
        return prefix + "VSLS" + tail
    if "high availability" in low:
        return prefix + "ClusterXL HA" + tail
    if "load sharing" in low:
        how = next((w for w in ("Multicast", "Unicast") if w.lower() in low), "")
        return prefix + "ClusterXL Load Sharing" + (f", {how}" if how else "") + tail
    return (prefix + mode if mode else prefix.rstrip(" ·")) + tail


def _type(gi_type: str, embedded: bool, registry: str, cl: dict, vsx: dict, vsx_type: str, names) -> str:
    ctx = vsx.get("VSX context")
    if ctx and ctx != "0":
        title = ROLE_TITLE.get(vsx_type) or "Virtual System"
        if title.startswith("Virtual System"):
            title = "Virtual System"            # a VS in bridge mode is still a Virtual System by number
        dev = vsx.get("VSX device", "")
        return f"{title} {ctx}" + (f" · {dev}" if dev else "")
    if ctx == "0":
        return _cluster(cl, names, "VSX cluster member · ") if cl["clustered"] else "VSX gateway"
    up = gi_type.upper()
    if "MDS" in up:
        flags = S.registry_mds(registry) if registry else None
        if not flags or flags.get("primary") in (True, None):
            return "MDS"
        return "Secondary MDS" if flags.get("login_server") else "MLM"
    if embedded:
        return "Quantum Spark" + (" · " + _cluster(cl, names, "cluster member") if cl["clustered"] else "")
    roles = S.registry_roles(registry) if registry else None
    if "STANDALONE" in up or (roles and roles["management"] and roles["firewall"]):
        return "Standalone"
    if roles and roles["management"]:
        smartevent = roles["smartevent"] or roles["correlation"]
        if roles["primary"]:
            return "Management + SmartEvent" if smartevent else "Management"
        if roles["log_server"]:
            return "SmartEvent server" if smartevent else "Log server"
        return "Secondary management"
    if cl["clustered"]:
        return _cluster(cl, names)
    if "GW" in up or (roles and roles["firewall"]):
        return "Gateway"
    return ""


def _platform(assets: str, embedded: bool) -> str:
    platform, model = _line(assets, "Platform"), _line(assets, "Model")
    short = re.sub(r"^Check Point\s+", "", model, flags=re.I)
    if embedded:
        return "Appliance · Quantum Spark" + (f" {short}" if short else "")
    low = f"{platform} {model}".lower()
    vm = next((label for key, label in _VM if key in low), None)
    if vm:                                     # a VM's model can still say "Check Point Open Server"
        return vm
    if "open server" in model.lower():
        return "Open server" + (f" · {platform}" if platform else "")
    if model.lower().startswith("check point") or _PLATFORM_CODE.match(platform):
        return "Appliance · " + (short or platform)
    if platform or model:
        return "Open server · " + (platform or model)
    return ""


def classify(general_info: str = "", registry: str = "", cphaprob: str = "", assets: str = "",
             vsx: dict | None = None, vsx_type: str = "", names=()) -> dict[str, str]:
    """{"Type", "Platform"}, each only when the sections tell it. general_info, cphaprob and assets are the bodies of
    General Info, High Availability State (cphaprob state) and OS Assets; registry is HKLM_registry.data; vsx the VSX
    facts (vsx.facts) and vsx_type the capture's device type (virtual_router, virtual_switch, ...); names the
    cpinfo's section names."""
    embedded = "embedded" in _line(general_info, "OS").lower()
    cl = S.cphaprob_state(cphaprob) if cphaprob else {"clustered": False}
    out = {}
    typ = _type(_line(general_info, "Type"), embedded, registry, cl, vsx or {}, vsx_type, names)
    if typ:
        out["Type"] = typ
    plat = _platform(assets, embedded)
    if plat:
        out["Platform"] = plat
    return out
