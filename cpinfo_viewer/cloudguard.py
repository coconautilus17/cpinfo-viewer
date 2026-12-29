"""CloudGuard Controller report: the state of each data center now (cpstat vsec) and its history (cloud_proxy.elg):
mapping runs that finished or failed and why, since when it fails, the scanner's errors, controller restarts, and the
gateways that enforce data center objects. Read through a perf.Finder, from a cpinfo or the cgcontroller archive."""
from __future__ import annotations

import json
import re
from collections import Counter

CPSTAT = [r"(^|/)cpstat_vsec\.txt$", r"^cpstat vsec$"]
PROXY = re.compile(r"(^|/)cloud_proxy\.elg(\.(\d+))?$")
LINE = re.compile(r"^(\d\d)/(\d\d)/(\d\d) (\d\d):(\d\d):(\d\d),\d+\s+(\w+)\s+(\S+) \[([^\]]+)\]: (.*)$")
LOG = re.compile(r"Log (\{.*\}) was sen[dt]")
NAMED = re.compile(r"(\[[^\]]+\]|'[^']+'(?: \(URL: [^)]+\))?)")
MAPPING = re.compile(r"Mapping of (?:Generic )?Data Center " + NAMED.pattern)
CONNECTING = re.compile(r"Exception while connecting to " + NAMED.pattern)
OPEN = re.compile(r"cmsObjectName: ([^,]+),\s*cmsTypeName: ([^,]+)")
REASON = re.compile(r"failed,?\s*(.*?)\.*\s*(Next mapping is in \d+ seconds\.?)?$")
STARTING = "CloudGuard Controller process is starting up"
RESTATED = re.compile(r"^(Log \{|Mapping of |Error during scan|Exception while connecting to )")
TIMELINE = 60


def _named(s: str) -> tuple[str, str]:
    """"[name]" or "'name' (URL: u)" as (name, url)."""
    m = re.match(r"^\[(.+)\]$|^'([^']+)'(?: \(URL: ([^)]+)\))?$", s.strip())
    if not m:
        return s.strip(), ""
    return (m.group(1) or m.group(2) or "").strip(), m.group(3) or ""


def _template(msg: str) -> str:
    msg = re.sub(r"\b\d{1,3}(\.\d{1,3}){3}(:\d+)?\b", "<ip>", msg)
    msg = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<uid>", msg)
    return re.sub(r"\d+", "N", msg)[:200]


BUILT_IN = {"OnlineServices"}     # data center objects every management ships with, whether or not it uses CloudGuard


def _cpstat(text: list[str]) -> dict:
    counts, tables, cur = {}, [], None
    for x in text:
        if x.startswith("|") and x.rstrip().endswith("|"):
            cells = [c.strip() for c in x.strip()[1:-1].split("|")]
            if cur is None:
                cur = {"head": cells, "rows": []}
                tables.append(cur)
            else:
                cur["rows"].append(cells)
        elif not x.strip() or re.fullmatch(r"\s*-+\s*", x):
            continue
        elif (m := re.match(r"^([^|:][^:]*?):\s+(.*\S)\s*$", x)):
            counts[m.group(1).strip()] = m.group(2)
            cur = None
        else:
            cur = None                                   # a table title: the next |row| is its header
    dcs, gws = [], []
    for t in tables:
        head = [h.lower() for h in t["head"]]
        if head[:2] == ["controller", "type"]:
            for r in t["rows"]:
                r = dict(zip(head, r))
                status, _, since = (r.get("status") or "").partition(", since ")
                dcs.append({"name": r.get("controller", ""), "type": r.get("type", ""), "status": status, "since": since,
                            "imported": _int(r.get("imported objects")), "updates": _int(r.get("controller updates"))})
        elif head[:2] == ["name", "ip"]:
            gws += [{"name": r[0], "ip": r[1], "version": r[2] if len(r) > 2 else "",
                     "update_status": r[3] if len(r) > 3 else ""} for r in t["rows"]]
    return {"status": counts.pop("vSEC Controller Status", ""), "counts": counts, "datacenters": dcs, "gateways": gws}


def _int(s) -> int | None:
    try:
        return int(str(s).strip())
    except (TypeError, ValueError):
        return None


def _when(m: re.Match) -> str:
    d, mo, yy, hh, mi, ss = m.groups()[:6]
    return f"20{yy}-{mo}-{d} {hh}:{mi}:{ss}"


def in_use(f, dg) -> bool:
    """Whether the upload has a data center to report on: one in cpstat vsec, or in the digest (its objects, or the
    log's mappings) other than the ones every management ships with."""
    if any(o["type"] not in BUILT_IN for o in dg.meta["objects"]) or dg.meta["datacenters"]:
        return True
    r = report(f, dg)
    return bool(r and r["datacenters"])


def report(f, dg=None) -> dict | None:
    """{controller: {status, counts, starts}, datacenters: [{name, type, url, status, since, health: ok|bad,
    imported, updates, failures, first_failure, last_failure, last_success, failing_since, recovered_after, reasons,
    errors (the scanner's ERROR lines, not those restating the failure), timeline}], gateways, sources: {cpstat, proxy}}; None when the upload has neither cpstat vsec nor
    cloud_proxy.elg. dg: the entry's cgdigest.Digest (built from f when not given)."""
    from . import cgdigest
    got = None
    for rx in CPSTAT:
        got = next(((sid, f._read(sid, lines)) for sid, name, lines in f.items if re.search(rx, name)
                    and any("|" in x or "Status" in x for x in f._read(sid, lines))), None)
        if got:
            break
    state = _cpstat(got[1]) if got else {"status": "", "counts": {}, "datacenters": [], "gateways": []}
    sids = [sid for sid, name, _ in f.items if PROXY.search(name)] if dg is None else None
    if not got and dg is None and not sids:
        return None
    meta = (dg if dg is not None else cgdigest.build(f)).meta
    if not got and not meta["sources"]:
        return None
    hist = meta["datacenters"]
    out = []
    names = [d["name"] for d in state["datacenters"]] + [n for n in hist if n not in
                                                         {d["name"] for d in state["datacenters"]}]
    now = {d["name"]: d for d in state["datacenters"]}
    for name in names:
        h = hist.get(name) or {"type": "", "url": "", "failures": 0, "first_failure": None, "last_failure": None,
                               "last_success": None, "after_first": None, "after_last": None, "reasons": [],
                               "errors": [], "timeline": []}
        ev = h["timeline"]
        s = now.get(name)
        if s:
            status, health = s["status"], "ok" if s["status"].lower() == "connected" else "bad"
        else:
            status = "Failing" if ev and ev[-1][1] == "fail" else "Mapping finished" if ev else "Unknown"
            health = "bad" if status == "Failing" else "ok" if ev else "unknown"
        after = h["after_first"] is not None
        recovered = bool(s) and health == "ok" and after   # a mapping that works again is not logged
        out.append({"name": name, "type": (s or {}).get("type") or h["type"], "url": h["url"], "status": status,
                    "since": (s or {}).get("since", ""), "health": health,
                    "recovered_after": h["after_last"] if recovered else None,
                    "imported": (s or {}).get("imported"), "updates": (s or {}).get("updates"),
                    "failures": h["failures"], "first_failure": h["first_failure"],
                    "last_failure": h["last_failure"], "last_success": h["last_success"],
                    "failing_since": h["after_first"] if after and not recovered else None,
                    "reasons": [list(x) for x in h["reasons"]], "errors": [list(x) for x in h["errors"]],
                    "timeline": [list(e) for e in ev]})
    out.sort(key=lambda d: (d["health"] != "bad", d["name"].lower()))
    return {"controller": {"status": state["status"], "counts": state["counts"], "starts": meta["starts"]},
            "datacenters": out, "gateways": state["gateways"],
            "sources": {"cpstat": got[0] if got else None, "proxy": meta["sources"]}}
