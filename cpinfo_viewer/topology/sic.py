"""SIC checks (spec checks 1-7). SIC is good only when the certificate, the registry MySICname and the object's
sic_name agree; names compare case-insensitively."""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import Link, Machine, dn_org

NO_SIC_ROLES = {"cluster", "other", "mds", "secondary_mds", "mlm", "mds_server", "domain_server", "domain_log_server",
                # VSX virtual devices: SIC is on each member's copy (vs_cluster_member), and vsx stat on the box says it
                "virtual_system", "vs_bridge", "virtual_router", "virtual_switch", "vsx_box"}   # no SIC of their own, or not ours to judge
LINK_WORDS = {"policy": "gets policy from", "logs": "sends logs to", "alerts": "sends alerts to",
              "backup_logs": "sends backup logs to", "managed_by": "is managed by", "opsec_host": "runs on",
              "hosted_on": "is hosted on"}


@dataclass
class SicContext:
    kind: str
    this: str | None
    registry: dict | None
    session: list[str] | None      # certificate names in this machine's SIC session cache
    cluster_state: dict | None
    own_ca: str | None
    mds_ca: str | None
    sources: dict[str, str] = field(default_factory=dict)


def same_dn(a: str | None, b: str | None) -> bool:
    norm = lambda s: ",".join(p.strip() for p in (s or "").strip().lower().split(","))   # noqa: E731
    return bool(a) and bool(b) and norm(a) == norm(b)


def _add(m: Machine, check: int, level: str, text: str, source: str):
    m.findings.append({"level": level, "check": check, "text": text, "source": source})


def check(machines: list[Machine], links: list[Link], ctx: SicContext) -> list[Machine]:
    by = {m.id: m for m in machines}
    for m in machines:
        if m.missing or m.roles[0] in NO_SIC_ROLES:
            continue
        name, state, code = m.sic.get("name", ""), m.sic.get("state", ""), m.sic.get("error_code", "")
        if code and code != "0":                                                      # 1
            _add(m, 1, "error", f"SIC error code {code}", m.source)
        if state == "uninitialized" and not name:                                     # 2
            _add(m, 2, "note", "SIC not set up", m.source)
            continue
        if state and state != "communicating":
            _add(m, 2, "warn", f"Connection state is {state}, not communicating", m.source)
        if not name:                                                                  # 3
            _add(m, 3, "error", "No SIC name on the object", m.source)
            continue
        org = dn_org(name)                                                            # 4
        if ctx.own_ca and not m.is_global and org not in {ctx.own_ca, ctx.mds_ca}:   # Global objects: MDS CA
            _add(m, 4, "error", f"SIC name {name} is not from this management's CA (O={ctx.own_ca})", m.source)
        if ctx.session is not None and m.roles[0] != "primary_management" and state == "communicating":   # 5, cert
            rec = next((r for r in ctx.session if same_dn(r, name)), None)
            m.sic["session_cert"] = rec
            if rec is None:      # a cache, so absence is a warning: no recent session with that certificate name
                _add(m, 5, "warn", f"No SIC session in this machine's cache with a certificate named {name} (the "
                     "object's SIC name): the machine may present a different certificate", ctx.sources.get("session", ""))
    this = by.get(ctx.this) if ctx.this else None
    if this is not None and ctx.registry:                                             # 5, registry side
        reg = ctx.registry.get("my_sic_name")
        this.sic["registry"] = reg
        obj = this.sic.get("name")
        if reg and obj and not same_dn(reg, obj):
            _add(this, 5, "error", f"Registry MySICname {reg} does not match the object's SIC name {obj}",
                 ctx.sources.get("registry", ""))
        ica_dn = ctx.registry.get("ica_dn")
        if ica_dn and obj and dn_org(ica_dn) != dn_org(obj):
            _add(this, 5, "error", f"Registry ICAdn {ica_dn} does not match the CA in the SIC name {obj}",
                 ctx.sources.get("registry", ""))
    added: dict[str, Machine] = {}                                                    # 6
    for l in links:
        if l.dst in by or l.src not in by:
            continue
        if l.dst not in added:
            added[l.dst] = Machine(id=l.dst, name=l.dst, roles=["other"], missing=True, source=l.source,
                                   tier="management" if l.kind == "policy" else "servers",
                                   label="not in this cpinfo")
        _add(by[l.src], 6, "warn", f"{LINK_WORDS.get(l.kind, l.kind)} {l.dst}, which is not in this cpinfo", l.source)
    cs = ctx.cluster_state                                                            # 7
    if cs is not None and this is not None and this.cluster and this.cluster in by:
        cluster = by[this.cluster]
        src = ctx.sources.get("cphaprob", "")
        if not cs.get("clustered"):
            _add(cluster, 7, "warn", "The objects make this machine a cluster member, but cphaprob says it is not "
                 "configured as a cluster", src)
        else:
            seen = {x["name"]: x for x in cs.get("members", [])}
            for mid in cluster.members:
                if mid in by and mid in seen:
                    by[mid].state = seen[mid]["state"]
            only_obj = sorted(set(cluster.members) - set(seen))
            only_ha = sorted(set(seen) - set(cluster.members))
            if only_obj or only_ha:
                parts = ([f"not in cphaprob: {', '.join(only_obj)}"] if only_obj else []) + \
                        ([f"only in cphaprob: {', '.join(only_ha)}"] if only_ha else [])
                _add(cluster, 7, "warn", "Cluster members differ from cphaprob (" + "; ".join(parts) + ")", src)
    return list(added.values())
