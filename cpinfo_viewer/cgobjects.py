"""CloudGuard data center objects: every data center (cmsDump.C), imported object (cloudShadowObjectsDump.C) and data
center query or cloud application the management holds, with everything that identifies it (UIDs, the feed's or
cloud's own IDs: AWS, Azure, GCP, vCenter, its addresses and properties, never secrets), and where it shows up in
cloud_proxy.elg: how often, its errors by type and since when. Read through a perf.Finder."""
from __future__ import annotations

import json
import re
from collections import Counter

from . import cloudguard
from .policy import Node, parse_c

DUMPS = [  # (kind, section name)
    ("datacenter", re.compile(r"(^|/)cmsDump\.C$")),
    ("imported", re.compile(r"(^|/)cloudShadowObjectsDump(ForGateway)?\.C$")),
    ("query", re.compile(r"(^|/)DataCenterQueryObjectsDump\.C$")),
    ("application", re.compile(r"(^|/)CloudApplication\.C$")),
]
SECRET = re.compile(r"pass|secret|token|private.?key|credential|api.?key|access.?key|shared.?key|certificate", re.I)
SECRET_TYPES = {"password", "secret", "hidden"}
DETAIL = 40          # continuation lines (a Java trace) kept with a log line

IDS = [  # (label, regex, group): cloud and feed identifiers found in an object's values
    ("AWS ARN", re.compile(r"\barn:aws[\w-]*:[\w-]+:[\w-]*:\d{12}:[^\s,\"')]+"), 0),
    ("AWS account", re.compile(r"\barn:aws[\w-]*:[\w-]+:[\w-]*:(\d{12}):"), 1),
    ("AWS region", re.compile(r"\b((?:us|eu|ap|sa|ca|me|af|il|mx)-(?:gov-)?(?:north|south|east|west|central|northeast|southeast|northwest|southwest)-\d)\b"), 1),
    ("AWS instance", re.compile(r"\b(i-[0-9a-f]{8}(?:[0-9a-f]{9})?)\b"), 1),
    ("AWS VPC", re.compile(r"\b(vpc-[0-9a-f]{8,17})\b"), 1),
    ("AWS subnet", re.compile(r"\b(subnet-[0-9a-f]{8,17})\b"), 1),
    ("AWS security group", re.compile(r"\b(sg-[0-9a-f]{8,17})\b"), 1),
    ("AWS network interface", re.compile(r"\b(eni-[0-9a-f]{8,17})\b"), 1),
    ("AWS transit gateway", re.compile(r"\b(tgw-[0-9a-f]{8,17})\b"), 1),
    ("AWS load balancer", re.compile(r"\b((?:app|net)/[\w-]+/[0-9a-f]{16})\b"), 1),
    ("Azure subscription", re.compile(r"/subscriptions/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I), 1),
    ("Azure resource group", re.compile(r"/resourceGroups/([^/\s\"]+)", re.I), 1),
    ("Azure resource", re.compile(r"/providers/([^\s\",]+)", re.I), 1),
    ("GCP project", re.compile(r"\bprojects/([a-z][-a-z0-9]{4,28}[a-z0-9])\b"), 1),
    ("GCP zone", re.compile(r"\bprojects/[^/\s]+/zones/([a-z]+-[a-z]+\d+-[a-z])\b"), 1),
    ("GCP region", re.compile(r"\bprojects/[^/\s]+/regions/([a-z]+-[a-z]+\d+)\b"), 1),
    ("GCP resource", re.compile(r"\bprojects/[^/\s]+/(?:(?:zones|regions)/[^/\s]+/|global/)?([a-zA-Z]+/[^\s\",/]+)"), 1),
    ("vCenter object", re.compile(r"\b((?:vm|host|domain-c|datastore|dvportgroup|resgroup|group-v)-\d+)\b"), 1),
]
RESTATED = re.compile(r"^Mapping of .*\bfailed\b")
FEED_ID = re.compile(r"^CP_CFO__.+?__(.+)$")
UUID = r"\{?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\}?"


def _uid(s: str) -> str:
    return s.strip().strip("{}").upper()


def _leaves(n: Node, skip=("AdminInfo",)) -> list[tuple[str, str]]:
    """Scalar fields of an object, one level of nesting flattened as parent.child."""
    out = []
    for k, v in n.attrs:
        if not k or k in skip:
            continue
        if not v.attrs:
            if v.name not in (None, ""):
                out.append((k, v.name))
        elif v.name == "ReferenceObject":
            out.append((k, v.text("Name")))
        else:
            out += [(f"{k}.{k2}", v2.name) for k2, v2 in v.attrs if k2 and not v2.attrs and v2.name not in (None, "")]
    return out


def _cms_props(n: Node) -> list[list[str]]:
    out = []
    for p in (n.get("property_fields") or Node()).items():
        label = (p.text("display_name") or p.text("name")).strip()
        value = p.text("value")
        if not value or p.text("type").lower() in SECRET_TYPES or SECRET.search(label) or SECRET.search(p.text("name")):
            continue
        out.append([label, value])
    return out


def _ids(values: list[str]) -> list[dict]:
    seen, out = set(), []
    for v in values:
        for label, rx, g in IDS:
            for m in rx.finditer(v or ""):
                key = (label, m.group(g))
                if key not in seen:
                    seen.add(key)
                    out.append({"label": label, "value": m.group(g)})
    return out


def _object(kind: str, n: Node, sid: int) -> dict:
    admin = n.get("AdminInfo") or Node()
    uid = _uid(admin.text("chkpf_uid")) if admin.text("chkpf_uid") else ""
    name = admin.text("name") or n.name or ""
    o = {"key": uid or f"{kind}:{name}", "kind": kind, "name": name, "uid": uid, "type": "", "datacenter": "",
         "cloud_id": "", "ips": [], "props": [], "ids": [], "children": 0, "source": sid,
         "modified": int(m.name) if (m := (admin.get("LastModified") or Node()).get("last_modified_utc")) and (m.name or "").isdigit() else None}
    if kind == "datacenter":
        o["type"] = n.text("cms_type")
        o["props"] = _cms_props(n)
    elif kind == "imported":
        o["type"] = n.text("inner_object_type") or n.text("cloud_type")
        o["datacenter"] = ((n.get("cms_uid") or Node()).text("Name"))
        o["cloud_id"] = n.text("cloud_id")
        o["ips"] = [x.strip() for x in n.text("ipaddr").split(",") if x.strip()]
        names = [x.name or "" for x in (n.get("dynamic_properties_names") or Node()).items()]
        vals = [x.name or "" for x in (n.get("dynamic_properties") or Node()).items()]
        o["props"] = [[k, v] for k, v in [("Cloud name", n.text("cloud_name")), ("Cloud type", n.text("cloud_type")),
                                          ("In the database", n.text("exist_in_d_b"))] + list(zip(names, vals))
                      if v and not SECRET.search(k)]
    else:
        o["type"] = admin.text("ClassName")
        o["props"] = [[k, v] for k, v in _leaves(n) if not SECRET.search(k)][:40]
    ids = [{"label": "Object UID", "value": uid}] if uid else []
    if o["cloud_id"]:
        ids.append({"label": "Cloud ID", "value": o["cloud_id"]})
        if (m := FEED_ID.match(o["cloud_id"])):
            ids.append({"label": "Feed object ID", "value": m.group(1)})
    o["ids"] = ids + _ids([o["cloud_id"], *(v for _, v in o["props"])])
    return o


def _dumps(src, secs) -> list[dict]:
    """The data center objects in the dump sections (secs: the Src's (sid, name) list)."""
    objs: dict[str, dict] = {}
    for kind, rx in DUMPS:
        for sid, name in secs:
            if not rx.search(name):
                continue
            text = src.text(sid)
            start = text.find("(")
            if start < 0:
                continue
            try:
                root = parse_c(text[start:])
            except Exception:                 # a damaged dump: the others still count
                continue
            for item in root.items():
                o = _object(kind, item, sid)
                objs.setdefault(o["key"], o)  # the gateway copy repeats the objects
    return list(objs.values())


def _tokens(o: dict) -> list[str]:
    """What names an object in a log line: its UID, cloud and feed IDs, provider IDs; a data center's name and URL."""
    out = [o["uid"]] if o["uid"] else []
    out += [i["value"] for i in o["ids"] if i["label"] not in ("AWS region", "AWS account", "GCP zone", "GCP region")]
    if o["kind"] == "datacenter":
        out.append(o["name"])
        out += [v for _, v in o["props"] if re.match(r"https?://", v)]
    elif o["kind"] == "imported":
        cloud = dict(o["props"]).get("Cloud name", "")
        out += [x for x in (o["name"], cloud) if len(x) >= 4]
    return [t for t in dict.fromkeys(out) if t]


def _template(msg: str) -> str:
    msg = re.sub(r"CP_CFO__\S+", "<id>", msg)
    msg = re.sub(UUID, "<id>", msg)
    for _, rx, _g in IDS[3:10]:
        msg = rx.sub("<id>", msg)
    msg = re.sub(r"https?://[^\s)'\"]+", "<url>", msg)
    msg = re.sub(r"\b\d{1,3}(\.\d{1,3}){3}(:\d+)?\b", "<ip>", msg)
    return re.sub(r"\d+", "N", msg).strip()[:200]


def _problem(level: str, msg: str) -> tuple[str | None, str]:
    """('error' | 'warning' | None, the error's type)."""
    if (j := cloudguard.LOG.search(msg)):
        try:
            log = json.loads(j.group(1))
        except ValueError:
            log = {}
        desc = str(log.get("calc_desc", ""))
        try:
            sev = int(log.get("severity", 0))
        except (TypeError, ValueError):
            sev = 0
        if "failed" in desc.lower() or sev >= 3:
            r = cloudguard.REASON.search(desc)
            return "error", (r.group(1).strip().rstrip(".") if r and r.group(1).strip() else _template(desc) or "Mapping failed")
        return None, ""
    lv = level.upper()
    if RESTATED.match(msg):                   # repeats the failed mapping logged just before: one failure, not two
        return None, ""
    if lv in ("ERROR", "FATAL", "SEVERE"):
        return "error", _template(msg)
    if lv in ("WARN", "WARNING"):
        return "warning", _template(msg)
    return None, ""


def _digest(f, dg):
    from . import cgdigest
    return dg if dg is not None else cgdigest.build(f)


def objects(f, dg=None) -> dict | None:
    """{objects: [{key, kind: datacenter | imported | query | application, name, uid, type, datacenter (an imported
    object's), cloud_id, ips, props [[label, value]] (never secrets), ids [{label, value}], log_ids [{label, value,
    count, first, last, how: named | thread}] (identifiers only the log mentions: on lines naming just this object, or
    for a data center on its scanner thread's lines naming no object), log_ids_more, children (a data center's
    imported objects), source (section), appearances, errors, warnings, first_seen, last_seen, last_problem,
    error_types [{text, problem, count, first, last}]}], counts {kind: n}, sources (cloud_proxy.elg sections)};
    None when the upload has neither the dumps nor cloud_proxy.elg. dg: the entry's cgdigest.Digest (built from f
    when not given)."""
    meta = _digest(f, dg).meta
    objs = [dict(o) for o in meta["objects"] if o["type"] not in cloudguard.BUILT_IN]
    if not objs and not meta["records"]:
        return None
    order = {"datacenter": 0, "imported": 1, "query": 2, "application": 3}
    objs.sort(key=lambda o: (order.get(o["kind"], 9), -o["errors"], o["name"].lower()))
    return {"objects": objs, "counts": dict(Counter(o["kind"] for o in objs)), "sources": meta["sources"]}


def log(f, key: str, dg=None, problem: str | None = None, type: str | None = None, how: str | None = None,
        q: str | None = None, limit: int = 2000) -> dict | None:
    """One object's lines in cloud_proxy.elg, oldest first: the newest `limit` that match problem (error | warning |
    problems), type (an error type), how (named | thread) and q (every word of it, any case, in the line with its
    thread and logger, or in its trace). Every problem line is kept; of the
    others the newest cgdigest.KEEP. {key, name, kind, total (all its lines), lines: [{time, level, logger, thread,
    text, detail (its trace), problem, type, how, sid, line}]}; None for an unknown object."""
    from . import cgdigest
    dg = _digest(f, dg)
    o = next((x for x in dg.meta["objects"] if x["key"] == key), None)
    if o is None:
        return None
    src = cgdigest.source(f)
    words = (q or "").lower().split()
    out = []
    for t, prob, typ, hw, sid, line, pos in dg.hits(key, problem, type, how):
        got = src.after(sid, line, pos, DETAIL * 3)
        m = cloudguard.LINE.match(got[0]) if got else None
        if not m:
            continue
        detail = []
        for x in got[1:]:
            if cloudguard.LINE.match(x) or len(detail) >= DETAIL:
                break
            if x.strip() and not re.fullmatch(r"-{6,}", x.strip()):
                detail.append(x)
        if words:
            text = "\n".join([got[0], *detail]).lower()
            if not all(w in text for w in words):
                continue
        out.append({"time": t, "level": m.group(7), "logger": m.group(8), "thread": m.group(9), "text": m.group(10),
                    "detail": detail, "problem": prob, "type": typ or "", "how": hw, "sid": sid, "line": line})
        if len(out) >= limit:
            break
    out.reverse()
    return {"key": key, "name": o["name"], "kind": o["kind"], "total": o["appearances"], "lines": out}
