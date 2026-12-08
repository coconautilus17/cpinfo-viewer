"""The inside of a VSX box: the box, its virtual switches and routers, its virtual systems, and the WRP links
between them. Drawn from the VS0 capture's local.vsall (the configuration the management pushed) plus `vsx stat`;
a VS capture on its own has only `vsx stat`, so it shows the devices without their wiring."""
from __future__ import annotations

import re
from dataclasses import asdict

from .. import vsx
from . import sources as S
from .model import TIER, Machine

INFO = r"^VSX Information \(CTX (\d+)\)$"
STAT = r"^VSX stat$"
CONTEXT = r"^Context \(CTX that was set\)$"
VSALL = r"/fw1/state/local/VSX/local\.vsall$"
SIC_NAME = r"/fw1/state/local/VSX/local\.sic_name$"
WIRING_NOTE = ("The wiring (interfaces, WRP links, routes, managing domain) comes from the box's VS0 capture "
               "($FWDIR/state/local/VSX/local.vsall); this capture has only `vsx stat`.")


def is_vsx(src: S.Sources) -> bool:
    return bool(src.find(INFO) or src.find(VSALL))


def _finding(m: Machine, level: str, text: str, source: str) -> None:
    m.findings.append({"level": level, "check": 0, "text": text, "source": source})


def build(src: S.Sources, hostname: str | None) -> dict:
    used: list[str] = []
    notes: list[str] = []
    info = src.find(INFO)
    ctx_sec = src.find(CONTEXT)
    ctx = vsx.context(src.text(ctx_sec)) if ctx_sec else None
    vsid_here = ctx["vsid"] if ctx else int(re.search(INFO, info).group(1)) if info else 0
    stat_sec = src.find(STAT)
    stat = vsx.vsx_stat(src.text(stat_sec)) if stat_sec else {"box": "", "devices": []}
    box_text = src.text(stat_sec) if stat_sec else ""
    if stat_sec:
        used.append(stat_sec)
    vp = src.find(VSALL)
    wiring = vsx.vsall(src.text(vp)) if vp else {"members": [], "devices": {}}
    if vp:
        used.append(vp)
    sp = src.find(SIC_NAME)
    box_dom = vsx.box_domain(src.text(sp), wiring) if sp else ""
    if sp:
        used.append(sp)
    if not vp:
        notes.append(WIRING_NOTE)
    devs = wiring["devices"]
    box_w = devs.get(0, {})
    box_id = box_w.get("name") or stat["box"] or hostname or "VSX"
    m_box = re.search(r"VSX Gateway Status.*?SIC Status:\s*(\S+)", box_text, re.S)
    p_box = re.search(r"VSX Gateway Status.*?Access Control Policy:\s*(.+)", box_text, re.S)
    members = wiring["members"]
    box = Machine(id=box_id, name=box_id, roles=["vsx_box"], tier=TIER["vsx_box"], cls="VSX box",
                  label=("members " + ", ".join(members)) if members else "", source=vp or stat_sec or "",
                  sic={"name": "", "state": m_box.group(1) if m_box else "", "error_code": ""})
    extra = {box_id: {"vsid": 0, "domain": box_dom, "foreign": False, "policy": p_box.group(1).strip() if p_box else "",
                      "interfaces": box_w.get("interfaces", []), "wrps": [], "routes": box_w.get("routes", []),
                      "members": members}}
    machines = [box]
    by_vsid: dict[int, str] = {0: box_id}
    in_stat = {d["vsid"]: d for d in stat["devices"]}
    for vsid in sorted(set(in_stat) | {v for v in devs if v}):
        w, st = devs.get(vsid), in_stat.get(vsid)
        name = (w or {}).get("name") or (st or {}).get("name") or f"VS {vsid}"
        role = (w or {}).get("type") or (st or {}).get("type") or "virtual_system"
        dom = (w or {}).get("domain", "")
        m = Machine(id=name, name=name, roles=[role], tier=TIER[role], cls=vsx.TITLES[role],
                    source=vp if w else stat_sec or "", label=f"VS {vsid}",
                    sic={"name": "", "state": (st or {}).get("sic", ""), "error_code": ""})
        if st and st["sic"] and st["sic"] != "Trust":
            _finding(m, "error", f"SIC is {st['sic']} (vsx stat)", stat_sec or "")
        if st and role in ("virtual_system", "vs_bridge") and not st["policy"]:
            _finding(m, "warn", "No access control policy installed (vsx stat)", stat_sec or "")
        if w and stat_sec and not st:
            _finding(m, "warn", "Configured in local.vsall but not running (not in vsx stat)", vp or "")
        if st and vp and not w:
            _finding(m, "warn", "Running (in vsx stat) but not in local.vsall", stat_sec or "")
        extra[name] = {"vsid": vsid, "domain": dom, "policy": (st or {}).get("policy", ""),
                       "foreign": bool(dom and box_dom and dom.lower() != box_dom.lower()),
                       "interfaces": (w or {}).get("interfaces", []), "wrps": (w or {}).get("wrps", []),
                       "routes": (w or {}).get("routes", [])}
        machines.append(m)
        by_vsid[vsid] = name
    this = by_vsid.get(vsid_here, box_id)
    edges = [{"from": n, "to": box_id, "kind": "hosted_on", "source": vp or stat_sec or "", "label": ""}
             for v, n in by_vsid.items() if v]
    for v, n in by_vsid.items():
        for w in extra[n]["wrps"]:
            if w["to"] in by_vsid:
                edges.append({"from": n, "to": by_vsid[w["to"]], "kind": "wrp", "source": vp,
                              "label": " ".join(x for x in (w["dev"], w["ip"]) if x)})
    for m in machines:
        if m.id == this:
            m.this = True
    nodes = [{**asdict(m), **extra[m.id], "collected": extra[m.id]["vsid"] == vsid_here} for m in machines]
    counts = {"error": 0, "warn": 0, "note": 0}
    for m in machines:
        for f in m.findings:
            counts[f["level"]] += 1
    title = f"VSX {box_id}" + (f", VS {vsid_here} {this}" if vsid_here else "")
    return {"available": True, "kind": "vsx", "title": title, "this": this, "nodes": nodes, "edges": edges,
            "findings_count": counts, "sources": list(dict.fromkeys(used)), "notes": notes}
