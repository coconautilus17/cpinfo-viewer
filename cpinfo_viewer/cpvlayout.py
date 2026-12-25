"""CPView's own screens, rebuilt from the machine's cpview_conf.xml and its CPView history database.

cpview_conf.xml (collected in every cpinfo, $CPDIR/conf) holds CPView's menu tree (<Menus>: Menu, View and
DynamicView by viewtag) and every view's layout (<Views>: Block headings, Stat lines, TABLE stats with Columns, or
Columns of Rows). Each stat names its data by sid: "a.b.c" is column c of table a_b, or table a_b_c for a TABLE
stat. A view, block, stat, column or row can be hidden by machine type (hide_on_mgmt, hide_on_gwy...).

The console shows what CPView shows on that machine (checked screen by screen against CPView's history mode on a
management): a view unless its hide_on_* / only_on_* attributes rule it out for this machine type or its <IsActive>
stat is never set; a view with sid_prefix stats (one per instance: dmd_0_..., cpas_1_...) once per instance the
database holds; a menu when it keeps something. A view without data shows empty values, as CPView does. Values are formatted the way CPView prints them (thousands separators, MB,
percent); a timestamp is passed as epoch for the browser to show in the chosen zone.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from . import cpview

# hide_on_* attribute -> machine flag it applies to (others, such as nonGaia or ui_client, never hide here)
HIDE = {"hide_on_mgmt": "mgmt", "hide_on_gwy": "gwy", "hide_on_mho": "mho", "hide_on_vsx": "vsx",
        "hide_on_vss": "vss", "hide_on_vss_when_vsx_is_on": "vss"}
MAX_INSTANCES = 64
_MGMT = re.compile(r"\b(Management|MDS|MLM|Log server|SmartEvent server|Multi-Domain)\b")


def flags(facts: dict) -> set[str]:
    """The machine flags that hide_on_* attributes test, from the entry's Type fact. A standalone is both a
    management and a gateway, so it hides neither; an unknown type hides nothing."""
    typ = (facts or {}).get("Type") or ""
    if not typ or typ.startswith("Standalone"):
        return set()
    if typ.startswith("Virtual System") or typ.startswith("Virtual Switch") or typ.startswith("Virtual Router"):
        return {"gwy", "vsx", "vss"}
    if "Orchestrator" in typ:
        return {"mho"}
    if _MGMT.search(typ):
        return {"mgmt"}
    out = {"gwy"}
    if typ.startswith("VSX"):
        out.add("vsx")
    return out


@dataclass
class View:
    tag: str
    name: str
    el: ET.Element
    prefix: str = ""                 # sid_prefix of its per-instance stats ("" = one view)


@dataclass
class Conf:
    menus: list = field(default_factory=list)     # [("menu", name, children) | ("view", tag)]
    views: dict = field(default_factory=dict)


ONLY = {"only_on_mho": "mho", "only_on_sp": "sp"}


def _hidden(el: ET.Element, fl: set[str]) -> bool:
    return (any(el.get(a) == "1" and f in fl for a, f in HIDE.items())
            or any(el.get(a) == "1" and f not in fl for a, f in ONLY.items())
            or (el.get("hide_on_dmd_off") == "1" and "dmd" not in fl)
            or (el.get("hide_on_nonUsim") == "1" and "usim" not in fl))


def parse(text: str) -> Conf:
    root = ET.fromstring(text.encode() if isinstance(text, str) else text)
    conf = Conf()
    views = root.find("Views")
    for v in (views if views is not None else []):
        if v.tag != "View" or not v.get("viewtag"):
            continue
        pre = next((s.get("sid_prefix") for s in v.iter() if s.get("sid_prefix")), "")
        conf.views.setdefault(v.get("viewtag"), View(v.get("viewtag"), (v.get("name") or v.get("viewtag")).strip(), v, pre))

    def menu(el):
        out = []
        for c in el:
            if c.tag == "Menu":
                out.append(("menu", c.get("name") or "", menu(c)))
            elif c.tag in ("View", "DynamicView") and c.get("viewtag"):
                out.append(("view", c.get("viewtag")))
        return out
    m = root.find("Menus")
    conf.menus = menu(m) if m is not None else []
    return conf


def _with(sid: str, prefix: str, inst: int | None) -> str:
    if inst is None or not prefix or not sid.startswith(prefix):
        return sid
    return f"{prefix}{inst}{sid[len(prefix):]}"


def _where(sid: str, tables: dict) -> tuple[str, str | None] | None:
    """(table, column) of a sid in this database: column c of table a_b for a.b.c, or table a_b_c itself."""
    parts = sid.split(".")
    whole = "_".join(parts)
    if whole in tables:
        return whole, None
    t, c = "_".join(parts[:-1]), parts[-1]
    if t in tables and any(col["name"] == c for col in tables[t]["columns"]):
        return t, c
    return None


def _sids(el: ET.Element, fl: set[str]) -> list[str]:
    out = []

    def walk(e):
        if _hidden(e, fl):
            return
        if e.get("sid") and e.tag not in ("Limit", "Dynamic", "IsActive"):
            out.append(e.get("sid"))
        for c in e:
            walk(c)
    walk(el)
    return out


def _active(v: View, inst: int | None, db: Path, tables: dict) -> bool:
    """A view with <IsActive sid>: shown only when that stat is set (non-zero) in some sample."""
    act = v.el.find("IsActive")
    if act is None:
        return True
    w = _where(_with(act.get("sid") or "", act.get("sid_prefix") or v.prefix, inst), tables)
    if not w or w[1] is None:
        return False
    return cpview.any_set(db, w[0], w[1])


FALCONS = "falcons_stats_falcons_info"


def _falcons(db: Path, tables: dict) -> list[tuple[int, str]]:
    """The Falcon (Lightspeed) cards as (instance, label): as many as the card table lists at its last sample, named
    as falcons_info names them."""
    rows = tables.get(FALCONS + "_falcons_info_table")
    if not rows:
        return []
    m = cpview.moment(db, [FALCONS + "_falcons_info_table"] + ([FALCONS] if FALCONS in tables else []), 2**62)["tables"]
    n = len(m[0]["rows"])
    names = dict(zip(m[1]["columns"], m[1]["rows"][0])) if len(m) > 1 and m[1]["rows"] else {}
    return [(i, str(names.get(f"falcon_{i}") or f"Falcon{i}")) for i in range(1, n + 1)]


def _instances(v: View, tables: dict, fl: set[str], db: Path) -> list[tuple[int | None, str]]:
    """A view's entries as (instance, label). A plain view is one entry, shown unless its IsActive stat was never
    set. A dynamic view counts its instances as its <Dynamic> says: by a stat's value (sid), or the host or SND
    (instance 0) and the Falcon cards (type host_falcon, snd_falcon, falcon), at most max_views_num."""
    d = v.el.find("Dynamic")
    if d is None:
        return [(None, v.name)] if _active(v, None, db, tables) else []
    most = int(d.get("max_views_num") or MAX_INSTANCES)
    sid = (d.get("sid") or "").strip()
    typ = (d.get("type") or "").strip()
    if sid:
        w = _where(sid, tables)
        n = cpview.max_of(db, w[0], w[1]) if w and w[1] else 0
        return [(i, f"{v.name}{i}") for i in range(min(n, most))]
    host = {"host_falcon": [(0, "Host")], "snd_falcon": [(0, "SND")]}.get(typ, [])
    return (host + _falcons(db, tables))[:most] if typ in ("host_falcon", "snd_falcon", "falcon") else []


def machine_flags(base: set[str], db: Path) -> set[str]:
    """The entry's flags plus what the database says: dmd when a HyperFlow (PPE) instance is active."""
    tables = cpview._schema(db)["tables"]
    fl = set(base)
    for i in range(MAX_INSTANCES):
        w = _where(f"dmd_{i}_producer.activation.is_active", tables)
        if not w:
            break
        if w[1] and cpview.any_set(db, w[0], w[1]):
            fl.add("dmd")
            break
    if "UM_STAT_UM_SYSTEM" in tables:
        m = cpview.moment(db, ["UM_STAT_UM_SYSTEM"], 2**62)["tables"][0]
        row = dict(zip(m["columns"], m["rows"][0])) if m["rows"] else {}
        if any(str(row.get(c) or "").lower().startswith(("enabled", "on", "active", "yes"))
               for c in ("usfw_status", "uppak_status")):
            fl.add("usim")
    return fl


def _key(tag: str, inst: int | None) -> str:
    return tag if inst is None else f"{tag}#{inst}"


def layout(conf: Conf, db: Path, fl: set[str]) -> dict:
    """The menu tree this machine's CPView shows: [{name, children}] and [{name, view}] (view = viewtag, or
    viewtag#instance), kept only where the database has data."""
    tables = cpview._schema(db)["tables"]

    def walk(items):
        out = []
        for it in items:
            if it[0] == "menu":
                kids = walk(it[2])
                if kids:
                    out.append({"name": it[1], "children": kids})
                continue
            v = conf.views.get(it[1])
            if v is None or _hidden(v.el, fl):
                continue
            items = [{"name": label, "view": _key(v.tag, inst)} for inst, label in _instances(v, tables, fl, db)]
            d = v.el.find("Dynamic")
            per = int(d.get("views_per_sub_menu") or 0) if d is not None and (d.get("sid") or "").strip() else 0
            if per > 0:                       # FW-Instance0-5, FW-Instance6-11, ...: a range menu per group
                for k in range(0, len(items), per):
                    group = items[k:k + per]
                    first, last = group[0]["view"].rpartition("#")[2], group[-1]["view"].rpartition("#")[2]
                    out.append({"name": f"{v.name}{first}-{last}", "children": group})
            else:
                out += items
        return out
    return {"menus": walk(conf.menus)}


def _num(v):
    if isinstance(v, (int, float)):
        return v
    try:
        return float(v) if "." in str(v) else int(v)
    except (TypeError, ValueError):
        return None


PROTOCOLS = {1: "ICMP", 6: "TCP", 17: "UDP", 47: "GRE", 50: "ESP", 51: "AH", 58: "ICMPv6", 132: "SCTP"}


def _scale(n: float, base: int, units: list[str]) -> str:
    """CPView's automatic units: the largest unit that leaves at least 100 of it (4,845,051,904 B = 4,620MB)."""
    i = 0
    while i + 1 < len(units) and n / base ** (i + 1) >= 100:
        i += 1
    return f"{int(n / base ** i):,}{units[i]}"


def fmt(v, typ: str = "", units: str = "") -> str:
    """A value as CPView prints it ("" for none: the caller writes N/A or -)."""
    if v is None or v == "":
        return ""
    typ, units = (typ or "").upper(), (units or "")
    n = _num(v)
    if typ == "STRING" or n is None:
        return str(v)
    if typ == "PROTOCOL":
        return PROTOCOLS.get(int(n), str(int(n)))
    if typ == "TIMELEN":
        n = int(n)
        d, r = divmod(n, 86400)
        h, r = divmod(r, 3600)
        m, s = divmod(r, 60)
        return " ".join(f"{x}{u}" for x, u in ((d, "d"), (h, "h"), (m, "m"), (s, "s")) if x) or "0s"
    if typ == "CENTIPERCENT":
        return f"{int(n * 100) / 100:.2f}%"
    if typ == "PERCENT":
        return f"{round(n)}%"
    if units == "no_format" or typ == "INDEX":
        return str(int(n))
    if units.upper() == "AUTOBYTES":
        return _scale(n, 1024, ["B", "KB", "MB", "GB", "TB"])
    if units.upper() == "AUTO":
        return _scale(n, 1000, ["", "K", "M", "G", "T"])
    if units == "MB":
        n = int(n) // (1 << 20)
    elif units == "KB":
        n = int(n) // (1 << 10)
    elif units == "Mb":
        n = int(n) // 10**6
    if typ == "DOUBLE" or isinstance(n, float) and not float(n).is_integer():
        return f"{n:,.2f}"
    return f"{int(n):,}"


def screen(conf: Conf, db: Path, key: str, t: int, fl: set[str]) -> dict:
    """One view at moment t: {at, prev, next, blocks: [{heading, items}]}; items are {kind: stat, name, value,
    hot[, epoch]}, or {kind: table, columns, rows: [[{text, hot[, epoch]}]]}. KeyError when the view is unknown,
    hidden here or has no data."""
    tag, _, inst_s = key.partition("#")
    inst = int(inst_s) if inst_s else None
    v = conf.views.get(tag)
    s = cpview._schema(db)
    tables = s["tables"]
    if v is None or _hidden(v.el, fl) or inst not in [i for i, _ in _instances(v, tables, fl, db)]:
        raise KeyError(f"No CPView view {key!r} with data here")
    sid = lambda e: _with(e.get("sid") or "", v.prefix, inst)
    need = sorted({w[0] for x in _sids(v.el, fl) + [_with(l.get("sid") or "", v.prefix, inst) for l in v.el.iter("Limit")]
                   if (w := _where(_with(x, v.prefix, inst), tables))})
    m = cpview.moment(db, need, t)
    data = {x["name"]: x for x in m["tables"]}

    def scalar(sd):
        w = _where(sd, tables) if sd else None
        if not w or w[1] is None or w[0] not in data:
            return None
        d = data[w[0]]
        return d["rows"][0][d["columns"].index(w[1])] if d["rows"] else None

    def cell(e, value):
        typ, units = e.get("type") or "", e.get("units") or ""
        out = {"text": "" if typ.upper() == "TIMESTAMP" else fmt(value, typ, units) + (e.get("suffix") or "" if value not in (None, "") else ""),
               "hot": False}
        if typ.upper() == "TIMESTAMP" and _num(value):
            out["epoch"] = int(_num(value))
        th = _num(e.get("limit_threshold_percent"))
        n = _num(value)
        if th is not None and n is not None:
            lim = e.find("Limit")
            total = _num(scalar(sid(lim))) if lim is not None else (100 if typ.upper() == "PERCENT" else None)
            out["hot"] = bool(total) and n * 100 / total >= th
        return out

    blocks = []
    for b in v.el.iter("Block"):
        if _hidden(b, fl):
            continue
        items = []
        for st in b.findall("Stat"):
            if _hidden(st, fl):
                continue
            cols = [c for c in st.findall("Column") if not _hidden(c, fl)]
            if (st.get("type") or "").upper() != "TABLE":
                val = scalar(sid(st))
                c = cell(st, val)
                item = {"kind": "stat", "name": (st.get("name") or "").strip(),
                        "value": c["text"] if val not in (None, "") or "epoch" in c else "N/A", "hot": c["hot"]}
                if (st.get("type") or "").upper() == "TIMESTAMP" and "epoch" not in c:
                    item["value"] = "N/A"
                elif "epoch" in c:
                    item["value"] = ""
                if "epoch" in c:
                    item["epoch"] = c["epoch"]
                items.append(item)
            elif cols and all(c.findall("Row") or not c.get("sid") for c in cols):     # a grid: columns of rows
                rows = [[r for r in c.findall("Row")] for c in cols]
                keep = [i for i in range(max(len(r) for r in rows)) if not any(
                    i < len(r) and _hidden(r[i], fl) for r in rows)]
                out, empty = [], []
                for i in keep:
                    line, has, seen = [], False, False
                    for r in rows:
                        e = r[i] if i < len(r) else None
                        if e is None:
                            line.append({"text": "", "hot": False})
                        elif e.get("sid"):
                            has = True
                            val = scalar(sid(e))
                            seen = seen or val not in (None, "")
                            line.append(cell(e, val) if val not in (None, "") else {"text": "N/A", "hot": False})
                        else:
                            line.append({"text": (e.get("name") or "").strip(), "hot": False})
                    out.append(line)
                items.append({"kind": "table", "columns": [(c.get("name") or "").strip() for c in cols], "rows": out})
            else:
                tsid = sid(st) or next((".".join(sid(c).split(".")[:-1]) for c in cols if c.get("sid")), "")
                w = _where(tsid, tables)
                d = data.get(w[0]) if w else None
                out = []

                def label(c, k):
                    rs = c.findall("Row")
                    return {"text": (rs[k].get("name") or "").strip() if k < len(rs) else "", "hot": False}
                if d:
                    idx = [d["columns"].index(sid(c).split(".")[-1]) if sid(c).split(".")[-1] in d["columns"] else None
                           for c in cols]
                    limit = int(_num(st.get("rows_num")) or 0)
                    def tcell(c, v):
                        return cell(c, v) if v not in (None, "") else {"text": "N/A", "hot": False}
                    for k, r in enumerate(d["rows"][:limit or None]):
                        out.append([{"text": str(k + 1), "hot": False} if (c.get("type") or "").upper() == "INDEX"
                                    else label(c, k) if not c.get("sid") else tcell(c, r[i] if i is not None else None)
                                    for c, i in zip(cols, idx)])
                if not out:
                    out = [[label(c, 0) if not c.get("sid") and c.findall("Row") else {"text": "-", "hot": False}
                            for c in cols]]
                items.append({"kind": "table", "columns": [(c.get("name") or "").strip() for c in cols], "rows": out})
        blocks.append({"heading": (b.get("heading") or "").strip(), "items": items})
    return {"at": m["at"], "prev": m["prev"], "next": m["next"], "blocks": blocks}


def generic_layout(db: Path) -> dict:
    """Without a cpview_conf.xml: one screen per table, under menus named by the table's first word."""
    groups: dict[str, list] = {}
    for name in cpview._schema(db)["tables"]:
        groups.setdefault(name.split("_")[0] or name, []).append({"name": name, "view": f"table:{name}"})
    return {"menus": [{"name": g, "children": v} for g, v in sorted(groups.items(), key=lambda x: x[0].lower())]}


def generic_screen(db: Path, key: str, t: int) -> dict:
    name = key.removeprefix("table:")
    m = cpview.moment(db, [name], t)
    d = m["tables"][0]
    rows = [[{"text": fmt(v), "hot": False} for v in r] for r in d["rows"]] or [[{"text": "-", "hot": False} for _ in d["columns"]]]
    return {"at": m["at"], "prev": m["prev"], "next": m["next"],
            "blocks": [{"heading": name, "items": [{"kind": "table", "columns": d["columns"], "rows": rows}]}]}
