"""Topology map of the Check Point machines a cpinfo knows: who manages whom, where policy comes from, where logs
go, clusters, and SIC findings. Read-only, built from the cpinfo's own files."""
from __future__ import annotations

import re
from dataclasses import asdict

from . import evidence as E
from . import sources as S
from . import vsxmap
from .model import ROLE_TITLE, Link, Machine, dn_org, from_objects
from .sic import SicContext, check, same_dn

KIND_TITLE = {"vsx": "VSX", "management": "Management", "gateway": "Gateway", "mds": "Multi-Domain Server", "domain": "Domain",
              "log_server": "Log server"}
LOG_KINDS = {"logs": "main", "backup_logs": "backup", "alerts": "alerts"}
INSTALLED_DB = r"/fw1/database/objects\.C$"


def _log_server_view(machines: list[Machine], links: list[Link], this: str, notes: list[str]):
    """A log server's map: the gateways and clusters that send it logs (main or backup) or alerts, the members of
    those clusters, and the management that manages it. Their other lines belong on their own maps."""
    by = {m.id: m for m in machines}
    into = [l for l in links if l.dst == this and l.kind in LOG_KINDS and l.src in by]
    keep = {this} | {l.src for l in into}
    for l in into:
        sender = by[l.src]
        keep |= {m for m in sender.members if m in by}
        how = {LOG_KINDS[x.kind] for x in into if x.src == l.src}
        role = " and ".join(f"{h} log server" for h in ("main", "backup") if h in how)
        sender.label = (f"this is its {role}" if role else "sends alerts here") + \
            ("; alerts too" if role and "alerts" in how else "")
    managers = [l for l in links if l.src == this and l.kind == "managed_by"]
    keep |= {l.dst for l in managers}
    if not into:
        notes.append("No gateway sends logs or alerts to this log server in its installed database "
                     "($FWDIR/database/objects.C).")
    return [m for m in machines if m.id in keep], into + managers
MASTERS_KINDS = {"policy": "policy", "log": "logs", "alert": "alerts", "backup": "backup_logs"}


def _org_host(dn: str | None) -> str | None:
    """The CA name in a SIC name is "<management host>..<random>": the host part."""
    org = re.search(r"(?:^|,)\s*o=([^,]+)", dn or "", re.I)
    return org.group(1).split("..")[0] if org else None


def _mds_machines(src: S.Sources, hostname: str | None, mds_dn: str | None, used: list[str]):
    """The MDS-level map of an MDS, a secondary MDS or an MLM: this server, the domain servers or domain log
    servers it hosts, the primary MDS (from the registry) and other MDS servers seen in the SIC session cache."""
    me = hostname or "MDS"
    reg_path = src.find(S.REGISTRY)
    reg_text = src.text(reg_path) if reg_path else ""
    role_flags = S.registry_mds(reg_text) if reg_text else None
    reg = S.registry_sic(reg_text) if reg_text else None
    if role_flags is None or role_flags.get("primary") in (True, None):
        role = "mds"
    else:
        role = "secondary_mds" if role_flags.get("login_server") else "mlm"
    machines = [Machine(id=me, name=me, roles=[role], tier="mds", cls="MDS server",
                        sic={"name": mds_dn or "", "state": "", "error_code": ""},
                        source=reg_path if role_flags else (src.find(S.MDS_SIC) or ""))]
    links: list[Link] = []
    have = {me}
    if role != "mds" and reg and reg.get("ica_dn"):          # the primary MDS holds the CA this server trusts
        primary = _org_host(reg["ica_dn"])
        if primary and primary not in have:
            machines.append(Machine(id=primary, name=primary, roles=["mds"], tier="mds", cls="MDS server",
                                    ip=reg.get("ica_ip") or "", source=reg_path,
                                    label="primary MDS (from the registry ICAdn / ICAip)"))
            links.append(Link(me, primary, "managed_by", reg_path))
            have.add(primary)
    listing = src.find(S.LISTING)
    cache = S.session_cache(src.text(listing)) if listing else []
    cmas = src.find(S.CMAS)
    if cmas:
        used.append(cmas)
        for d in S.cma_servers(src.text(cmas)):
            if role == "mlm":                                 # an MLM hosts domain log servers
                machines.append(Machine(id=d["name"], name=d["name"], roles=["domain_log_server"], tier="servers",
                                        cls="domain log server", ip=d["ip"], source=cmas))
                links.append(Link(d["name"], me, "hosted_on", cmas))
                for r in cache:                               # its domain: the domain server it holds sessions with
                    dom = _org_host(r["dn"]) if r["owner"] == d["name"] and re.match(r"cn=cp_mgmt,", r["dn"], re.I) else None
                    if dom:
                        if dom not in have:
                            machines.append(Machine(id=dom, name=dom, roles=["domain_server"], tier="management",
                                                    cls="domain server", source=listing,
                                                    label="domain server (from its log server's SIC session cache)"))
                            have.add(dom)
                        links.append(Link(d["name"], dom, "managed_by", listing))
                        used.append(listing)
            else:
                machines.append(Machine(id=d["name"], name=d["name"], roles=["domain_server"], tier="management",
                                        cls="domain server", ip=d["ip"], source=cmas))
                links.append(Link(d["name"], me, "hosted_on", cmas))
            have.add(d["name"])
    org = dn_org(mds_dn)
    for r in cache:                                           # other MDS servers this one holds sessions with
        m = re.match(r"cn=cp_mgmt_([^,]+),o=(.+)$", r["dn"], re.I)
        if r["owner"] is None and m and org and m.group(2).strip().lower() == org and m.group(1) not in have:
            used.append(listing)
            machines.append(Machine(id=m.group(1), name=m.group(1), roles=["mds_server"], tier="mds",
                                    cls="MDS server", label="MLM or secondary MDS (its type is not in this cpinfo)",
                                    sic={"name": r["dn"], "state": "", "error_code": ""}, source=listing))
            links.append(Link(m.group(1), me, "managed_by", listing))
            have.add(m.group(1))
    return machines, links


def _evidence_logs(src: S.Sources, objects_path: str | None) -> list[str]:
    """install_policy.elg and cpm.elg(.N) of the same product folder as the objects file (a domain's own logs on an
    MDS), the SIC evidence for checks 1-2."""
    m = re.match(r"(.*/fw1/)", objects_path or "")
    if not m:
        return []
    base = re.escape(m.group(1))
    return src.find_all(base + r"log/install_policy\.elg$") + src.find_all(base + r"log/cpm\.elg(\.\d+)?$")


def build(src: S.Sources, hostname: str | None = None, domain: str | None = None,
          slots: dict | None = None) -> dict | None:
    """The map of one cpinfo, or of one domain inside an MDS cpinfo (src scoped with sources.scope). slots: VSX
    slots from the capture's other objects files (model.slots_of), to place a virtual device whose box is managed
    in another domain."""
    if vsxmap.is_vsx(src):
        return vsxmap.build(src, hostname)
    found = S.map_kind(src)
    if found is None:
        return None
    kind, objects_path = found
    used: list[str] = []
    machines: list[Machine] = []
    links: list[Link] = []
    if objects_path:
        used.append(objects_path)
        machines, links = from_objects(src.parsed(objects_path), objects_path, slots)
    notes: list[str] = []
    mds_path = src.find(S.MDS_SIC)
    mds_dn = S.mds_sic_name(src.text(mds_path)) if mds_path else None
    if kind == "mds":
        more, more_links = _mds_machines(src, hostname, mds_dn, used)
        mds_id = next((m.id for m in more if m.roles[0] == "mds"), more[0].id)   # global objects: the primary MDS
        for m in machines:                       # global servers signed by the MDS CA
            if m.tier != "gateways" and dn_org(m.sic.get("name")) == dn_org(mds_dn):
                links.append(Link(m.id, mds_id, "managed_by", objects_path or ""))
            if m.tier == "servers":
                m.tier = "management"             # Global-domain servers sit on the domains' row
        machines, links = more + machines, more_links + links
        notes.append("Hosted domain servers (or an MLM's domain log servers) come from webservices_cmas_ports.conf; "
                     "other MDS servers and each log server's domain from the SIC session cache, so a server this "
                     "one has not talked to recently is missing. Each domain's gateways are in that domain's cpinfo "
                     "(cpinfo -c <domain server>).")
    reg_path = src.find(S.REGISTRY)
    # a cpinfo -c capture carries the MDS host's registry, not the domain server's; the collection script's domain
    # files include the domain's own (customers/<server>/CPshrd-R*/registry)
    own = reg_path is not None and (kind != "domain" or "/customers/" in reg_path)
    registry = S.registry_sic(src.text(reg_path)) if own else None
    if reg_path and registry:
        used.append(reg_path)
    by = {m.id: m for m in machines}
    if kind == "domain":
        this = domain if domain in by else next((m.id for m in machines if m.roles[0] == "primary_management"), None)
    elif kind == "mds":
        this = machines[0].id
        registry = None           # its SIC name check differs (cp_mgmt[_host]); the registry served the MDS role
    else:
        reg = (registry or {}).get("my_sic_name")
        this = next((m.id for m in machines if reg and same_dn(m.sic.get("name"), reg)), None)
        if this is None and hostname and hostname in by:
            this = hostname
    if kind == "management" and this in by and by[this].roles[0] in ("log_server", "smartevent"):
        kind = "log_server"       # a dedicated log server: its installed database says who logs to it
        db = src.find(INSTALLED_DB)
        if db:
            used.append(db)
            machines, links = from_objects(src.parsed(db), db)
            by = {m.id: m for m in machines}
            reg = (registry or {}).get("my_sic_name")
            this = next((m.id for m in machines if reg and same_dn(m.sic.get("name"), reg)), this if this in by else None)
        else:
            notes.append("This cpinfo has no installed database ($FWDIR/database/objects.C), so the gateways "
                         "that log here are unknown.")
        if this in by:
            machines, links = _log_server_view(machines, links, this, notes)
            by = {m.id: m for m in machines}
    mpath = src.find(S.MASTERS) if kind == "gateway" else None
    if mpath:
        used.append(mpath)
        if this is None and hostname:
            this = hostname
            if hostname not in by:
                m = Machine(id=hostname, name=hostname, roles=["gateway"], tier="gateways", source=mpath,
                            label="this gateway (no object for it in this cpinfo)")
                machines.append(m)
                by[hostname] = m
        have = {(l.src, l.dst, l.kind) for l in links}
        cluster = by[this].cluster if this in by else None
        for section, targets in S.masters_file(src.text(mpath)).items():
            k = MASTERS_KINDS.get(section)
            for t in (targets if k and this else []):
                if (this, t, k) not in have and (cluster, t, k) not in have:   # the cluster's line already says it
                    links.append(Link(this, t, k, mpath))
                    have.add((this, t, k))
    if this in by:
        by[this].this = True
    cluster_state = None
    hp = src.find(S.CPHAPROB) if kind == "gateway" else None
    if hp:
        used.append(hp)
        cluster_state = S.cphaprob_state(src.text(hp))
    primary = next((m for m in machines if m.roles[0] == "primary_management"), None)
    # only the primary management holds the internal CA; no records at all means the folder is not in the listing
    session = None
    lp = src.find(S.LISTING) if kind in ("management", "domain") and primary is not None and this == primary.id else None
    if lp:
        owner = this if kind == "domain" else None
        session = [r["dn"] for r in S.session_cache(src.text(lp)) if r["owner"] == owner] or None
        if session:
            used.append(lp)
    evs = []
    for lp_ in _evidence_logs(src, objects_path):
        found_evs = list(E.events(src.text(lp_), lp_))
        evs += found_evs
        if found_evs:
            used.append(lp_)
    ctx = SicContext(kind=kind, this=this, registry=registry, session=session, cluster_state=cluster_state, events=evs,
                     own_ca=dn_org(primary.sic.get("name")) if primary else None,
                     mds_ca=dn_org(mds_dn) if kind in ("mds", "domain") else None,
                     sources={"registry": reg_path or "", "session": src.find(S.LISTING) or "",
                              "cphaprob": hp or ""})
    machines += check(machines, links, ctx)
    if not machines:
        return None               # e.g. a SmartEvent server's objects_5_0.C with only CP_RESERVED_MS
    counts = {"error": 0, "warn": 0, "note": 0}
    for m in machines:
        for f in m.findings:
            counts[f["level"]] += 1
    role = by[this].roles[0] if this in by and kind in ("management", "gateway", "mds", "log_server") else None
    title = (ROLE_TITLE.get(role) or KIND_TITLE[kind]) + (f" {this}" if this else "")
    return {"available": True, "kind": kind, "title": title, "this": this,
            "nodes": [asdict(m) for m in machines],
            "edges": [{"from": l.src, "to": l.dst, "kind": l.kind, "source": l.source} for l in links],
            "findings_count": counts, "sources": list(dict.fromkeys(used)), "notes": notes}
