"""Machines (Check Point roles) and the links between them, from an objects file (objects_5_0.C or a gateway's
objects.C). Plain hosts are left out."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..policy import Node, _ref_name
from ..vsx import device_type

TABLES = ("network_objects", "netobj", "opsec")
ROLE_ORDER = ["mds", "secondary_mds", "mlm", "mds_server", "domain_server", "domain_log_server", "primary_management", "secondary_management", "smartevent", "log_server",
              "vsx_box", "virtual_switch", "virtual_router", "vs_bridge", "virtual_system", "cluster", "cluster_member", "gateway", "copy", "other"]
TIER = {"mds": "mds", "secondary_mds": "mds", "mlm": "mds", "mds_server": "mds", "domain_server": "management",
        "domain_log_server": "servers", "primary_management": "management",
        "secondary_management": "management", "smartevent": "servers", "log_server": "servers", "cluster": "gateways",
        "cluster_member": "gateways", "gateway": "gateways", "copy": "gateways", "other": "other",
        "vsx_box": "management", "virtual_switch": "servers", "virtual_router": "servers", "vs_bridge": "gateways",
        "virtual_system": "gateways"}
COPY_PREFIX = "COPY_._._"   # a dedicated log server keeps copies of the machines it works with, role flags stripped
ROLE_TITLE = {"mds": "Multi-Domain Server", "secondary_mds": "Secondary MDS", "mlm": "MLM", "mds_server": "MDS server",
              "domain_server": "Domain server", "domain_log_server": "Domain log server",
              "primary_management": "Management", "secondary_management": "Secondary management",
              "smartevent": "SmartEvent", "log_server": "Log server", "cluster": "Cluster",
              "cluster_member": "Cluster member", "gateway": "Gateway", "copy": "Check Point machine",
              "other": "Object", "vsx_box": "VSX box", "virtual_switch": "Virtual Switch",
              "virtual_router": "Virtual Router", "vs_bridge": "Virtual System in bridge mode",
              "virtual_system": "Virtual System"}


@dataclass
class Machine:
    id: str
    name: str
    roles: list[str]
    tier: str
    cls: str = ""
    ip: str = ""
    version: str = ""
    sic: dict = field(default_factory=dict)
    findings: list[dict] = field(default_factory=list)
    members: list[str] = field(default_factory=list)
    cluster: str | None = None
    this: bool = False
    missing: bool = False
    label: str = ""
    source: str = ""
    state: str = ""          # cluster member state from cphaprob (ACTIVE, STANDBY, DOWN...)
    is_global: bool = False  # MDS: object comes from the Global domain (AdminInfo global_level 1)
    vsx: bool = False        # a VSX box (gateway or cluster) or one of its members
    vsid: int | None = None  # a VSX virtual device's VS ID
    domain: str = ""         # VSX: the domain a virtual device (or box) is managed in
    foreign: bool = False    # VSX: managed in another domain than this map's
    third_party: bool = False  # not a Check Point machine (interoperable device, no CP products): never has SIC


@dataclass
class Link:
    src: str
    dst: str
    kind: str          # policy, logs, alerts, backup_logs, managed_by, opsec_host
    source: str = ""


def refs(node: Node, key: str) -> list[str]:
    """Object names referenced under node[key], in both list styles (unnamed items and :0, :1 ... keys)."""
    c = node.get(key)
    if c is None:
        return []
    out = []
    for k, v in c.attrs:
        if k == "" or k.isdigit():
            name = _ref_name(v)
            if name:
                out.append(name)
    return out


def _ref(node: Node, key: str) -> str | None:
    c = node.get(key)
    return _ref_name(c) if c is not None else None


def _true(o: Node, key: str) -> bool:
    return o.text(key).lower() == "true"


def roles_of(o: Node, cls: str) -> list[str]:
    typ = o.text("type").lower()
    r = []
    if cls == "object_ckp":          # a log server's copy: only log_server/event_analyzer flags and the SIC name survive
        if re.match(r"\s*cn=cp_mgmt\s*,", o.text("sic_name"), re.I):
            r.append("primary_management")
        if _true(o, "event_analyzer"):
            r.append("smartevent")
        if _true(o, "log_server"):
            r.append("log_server")
        return sorted(r, key=ROLE_ORDER.index) or ["copy"]
    if _true(o, "primary_management"):
        r.append("primary_management")
    elif _true(o, "management"):
        r.append("secondary_management")
    if _true(o, "event_analyzer"):
        r.append("smartevent")
    if _true(o, "log_server"):
        r.append("log_server")
    if cls == "gateway_cluster" or typ == "gateway_cluster":
        r.append("cluster")
    elif cls == "cluster_member" or typ == "cluster_member" or o.get("cluster_object") is not None:
        r.append("cluster_member")
    elif not r and (cls == "gateway_ckp" or typ == "gateway" or o.text("firewall") == "installed"):
        r.append("gateway")
    if not r and (o.text("sic_name") or "opsec" in cls.lower() or "opsec" in typ):
        r.append("other")
    return sorted(r, key=ROLE_ORDER.index)


def _last_modified(o: Node) -> str:
    adm = o.get("AdminInfo")
    lm = adm.get("LastModified") if adm else None
    return lm.text("Time") if lm else ""


def dn_org(dn: str | None) -> str | None:
    m = re.search(r"(?:^|,)\s*o=([^,]+)", dn or "", re.I)
    return m.group(1).strip().lower() if m else None


SETTINGS = ("policy", "logs", "alerts", "backup_logs")


def _fold_member_links(machines: dict[str, Machine], links: list[Link], source: str) -> list[Link]:
    """Lines start at the cluster: members whose policy/log settings equal the cluster's lose their own copies; a
    member with different settings keeps them and gets a finding (spec: cluster vs member settings)."""
    drop: set[int] = set()
    for c in [m for m in machines.values() if "cluster" in m.roles]:
        cl = {(l.dst, l.kind) for l in links if l.src == c.id and l.kind in SETTINGS}
        sets = {mid: {(l.dst, l.kind) for l in links if l.src == mid and l.kind in SETTINGS}
                for mid in c.members if mid in machines}
        if not cl:      # the cluster object is not in this file: lift settings the members share
            filled = [v for v in sets.values() if v]
            if filled and all(v == filled[0] for v in filled):
                cl = filled[0]
                links = links + [Link(c.id, dst, kind, source) for dst, kind in sorted(cl)]
        for mid, mine in sets.items():
            if not mine:
                continue
            if mine == cl:
                drop |= {id(l) for l in links if l.src == mid and l.kind in SETTINGS}
            else:
                text = (f"Policy/log settings differ from its cluster {c.id}" if cl else
                        f"Policy/log settings differ between the members of cluster {c.id}")
                machines[mid].findings.append({"level": "warn", "check": 7, "source": source, "text": text})
    return [l for l in links if id(l) not in drop]


VSX_BOX_CLASSES = ("vsx_cluster_netobj", "vsx_netobj")
VS_CLASSES = ("vs_cluster_netobj", "vs_netobj")
NOT_IN_CAPTURE = "hosted on a VSX box in another domain (not in this capture)"


def slots_of(root: Node) -> dict[str, dict]:
    """VSX slots of an objects file (vs_slot_objects; only the box's own domain has them): device or box name ->
    {vsid, type, domain (target_customer), box}. The per-member copies (vs_slot_base) are left out."""
    out = {}
    table = root.get("vs_slot_objects")
    for o in (table.items() if table else []):
        typ = o.text("type")
        if typ not in ("vs_slot_obj", "vsx_slot_obj") or not o.name:
            continue
        vsid = o.text("vsid")
        out[o.name] = {"vsid": int(vsid) if vsid.isdigit() else None, "domain": o.text("target_customer"),
                       "type": "vsx_box" if typ == "vsx_slot_obj" else device_type(_true(o, "junction"), _true(o, "is_bridge")),
                       "box": _ref(o, "vsx_gateway") or ""}
    return out


def _add_vsx(machines: dict[str, Machine], links: list[Link], root: Node, source: str, slots: dict | None,
             vs_members: dict[str, list[str]]) -> None:
    """Place the virtual devices: their VS ID and domain from the slots, a hosted_on line to their box. A device
    another domain manages (only in this domain's slots) is drawn see-through; a box that lives in another domain
    of the capture is drawn missing and see-through."""
    local = slots_of(root)
    every = {**(slots or {}), **local}
    for name, sl in local.items():                      # this domain hosts the box; the device is managed elsewhere
        if sl["type"] != "vsx_box" and name not in machines:
            machines[name] = Machine(id=name, name=name, roles=[sl["type"]], tier=TIER[sl["type"]], cls="vs_slot_obj",
                                     source=source, label=f"managed in {sl['domain']}", foreign=True)
    for m in list(machines.values()):
        sl = every.get(m.id)
        if m.vsx and sl and sl["type"] == "vsx_box":
            m.domain = sl["domain"]
        if m.roles[0] not in ("virtual_system", "vs_bridge", "virtual_router", "virtual_switch"):
            continue
        m.members = vs_members.get(m.id, [])
        if not sl:
            m.label = m.label or NOT_IN_CAPTURE
            continue
        m.vsid, m.domain = sl["vsid"], sl["domain"]
        box = sl["box"]
        if box and box not in machines:
            where = (every.get(box) or {}).get("domain")
            machines[box] = Machine(id=box, name=box, roles=["cluster"], tier="gateways", cls="vsx box", source=source,
                                    missing=True, foreign=True, vsx=True, domain=where or "",
                                    label=f"{box}, in {where}" if where else box)
        if box:
            links.append(Link(m.id, box, "hosted_on", source))


def cluster_mode(o: Node) -> str:
    """A cluster object's mode, worded like the library's Type: ClusterXL HA (Active Up), ClusterXL Load Sharing,
    Unicast, or VRRP. '' when the object does not say."""
    if _true(o, "is_clusterXL_VRRP"):
        return "VRRP"
    mode = o.text("availability_mode").lower()
    if mode == "highavailability":
        ha = {"activeup": "Active Up", "higherup": "Primary Up"}.get(o.text("HA_mode").lower(), "")
        return "ClusterXL HA" + (f" ({ha})" if ha else "")
    if mode == "loadsharing":
        how = o.text("cluster_LS_mode")
        return "ClusterXL Load Sharing" + (f", {how}" if how else "")
    return ""


def from_objects(root: Node, source: str, slots: dict | None = None) -> tuple[list[Machine], list[Link]]:
    """slots: VSX slots from the capture's other objects files (an MDS's other domains), to find a virtual
    device's box when it lives in another domain."""
    objs: dict[str, tuple[Node, str]] = {}
    for t in TABLES:
        table = root.get(t)
        for o in (table.items() if table else []):
            if o.name:
                adm = o.get("AdminInfo")
                name = o.name[len(COPY_PREFIX):] if o.name.startswith(COPY_PREFIX) else o.name
                objs.setdefault(name, (o, adm.text("ClassName") if adm else ""))
    opsec_hosts = {_ref(o, "host"): o.name for o, cls in objs.values() if _ref(o, "host")}
    machines: dict[str, Machine] = {}
    links: list[Link] = []
    vs_members: dict[str, list[str]] = {}
    for name, (o, cls) in objs.items():
        if cls == "vs_cluster_member":                 # a member's copy of a virtual device: listed on the device
            owner = _ref(o, "cluster_object")
            if owner:
                vs_members.setdefault(owner, []).append(name)
            continue
        roles = [device_type(_true(o, "junction"), _true(o, "is_bridge"))] if cls in VS_CLASSES else roles_of(o, cls)
        label = ""
        if not roles and name in opsec_hosts:
            roles, label = ["other"], f"host of OPSEC application {opsec_hosts[name]}"
        if not roles:
            continue
        if roles == ["copy"]:
            label = "copy kept by this log server; its role is not in this file"
        host = _ref(o, "host")
        ip = o.text("ipaddr")
        if roles[0] == "other" and not label:
            kind = cls or o.text("type") or "object"
            label = f"{kind.replace('_', ' ')} on {host}" if host else kind.replace("_", " ")
            if host and host in objs:
                ip = ip or objs[host][0].text("ipaddr")
        m = Machine(id=name, name=name, roles=roles, tier=TIER[roles[0]], cls=cls or o.text("type"), ip=ip,
                    version=o.text("svn_version_name"), label=label, source=source,
                    is_global=bool(o.get("AdminInfo")) and o.get("AdminInfo").text("global_level") not in ("", "0"),
                    sic={"name": o.text("sic_name"), "state": o.text("connection_state"),
                         "error_code": o.text("sic_error_code"), "last_modified": _last_modified(o)},
                    third_party=cls == "gateway_plain" or o.text("cp_products_installed") == "false")
        if "cluster" in roles:
            m.members = refs(o, "cluster_members")
            m.label = m.label or cluster_mode(o)
        m.cluster = _ref(o, "cluster_object")
        m.vsx = cls in VSX_BOX_CLASSES or cls == "vsx_cluster_member"
        machines[name] = m
        if host:
            links.append(Link(name, host, "opsec_host", source))
        ls = o.get("log_servers")
        if ls is not None:
            for key, kind in (("send_logs_to", "logs"), ("send_alerts_to", "alerts"), ("backup_log_servers", "backup_logs")):
                links += [Link(name, t, kind, source) for t in refs(ls, key)]
        links += [Link(name, t, "policy", source) for t in refs(o, "masters")]
    # a gateway's own objects.C has the members but not the cluster object: make the cluster from their references
    for m in list(machines.values()):
        if m.cluster and m.cluster not in machines:
            machines[m.cluster] = Machine(id=m.cluster, name=m.cluster, roles=["cluster"], tier="gateways",
                                          cls="gateway_cluster", source=source,
                                          label="cluster object not in this file, built from its members")
        if m.cluster:
            c = machines[m.cluster]
            if m.id not in c.members:
                c.members.append(m.id)
    _add_vsx(machines, links, root, source, slots, vs_members)
    links = _fold_member_links(machines, links, source)
    primary = next((m for m in machines.values() if m.roles[0] == "primary_management"), None)
    if primary:
        org = dn_org(primary.sic.get("name"))
        for m in machines.values():
            if m is primary or m.tier == "gateways":
                continue
            if m.roles[0] == "secondary_management" or (org and dn_org(m.sic.get("name")) == org and m.tier != "management"):
                links.append(Link(m.id, primary.id, "managed_by", source))
    return list(machines.values()), links
