"""Objects and policy from the Check Point "C" files inside a cpinfo (objects_5_0.C, rulebases_5_0.fws).

Format: nested `:key (value)` lists, e.g.
    :network_objects ( : (web-srv :ipaddr (10.1.1.10) :AdminInfo ( :ClassName (host_plain) ) ) )
An entry with an empty key (`: (name ...)`) is a list item; its first token is its name.
"""
from __future__ import annotations

import ipaddress
import re
from collections import defaultdict
from dataclasses import dataclass, field

_TOKEN = re.compile(r'''
    (?P<str>"(?:[^"\\]|\\.)*")
  | (?P<open>\()
  | (?P<close>\))
  | :(?P<key>[^\s()"]*)\s*(?=\()
  | (?P<word>[^\s()"]+)
''', re.X)


@dataclass
class Node:
    name: str | None = None
    attrs: list[tuple[str, "Node"]] = field(default_factory=list)

    def get(self, key: str) -> "Node | None":
        for k, v in self.attrs:
            if k == key:
                return v
        return None

    def items(self) -> list["Node"]:
        return [v for k, v in self.attrs if k == ""]

    def text(self, key: str) -> str:
        n = self.get(key)
        return n.name if n is not None and n.name is not None else ""


def parse_c(text: str) -> Node:
    """Parse a C-format file. Truncated or odd input is tolerated (parsing stops at what is complete)."""
    toks = [(m.lastgroup, m.group(m.lastgroup)) for m in _TOKEN.finditer(text)]
    pos = 0
    n = len(toks)

    def node() -> Node:       # called just after '('
        nonlocal pos
        out = Node()
        words: list[str] = []
        while pos < n:
            kind, val = toks[pos]
            if kind == "close":
                pos += 1
                break
            if kind == "key":
                pos += 1
                if pos < n and toks[pos][0] == "open":
                    pos += 1
                    out.attrs.append((val, node()))
                continue
            if kind == "open":       # stray '(' without a key
                pos += 1
                out.attrs.append(("", node()))
                continue
            words.append(val[1:-1].replace('\\"', '"') if kind == "str" else val)
            pos += 1
        if words:
            out.name = " ".join(words)
        return out

    while pos < n and toks[pos][0] != "open":
        pos += 1
    if pos >= n:
        return Node()
    pos += 1
    return node()


def _to_json(n: Node):
    """Plain JSON for display: leaves become strings, list items go under "items", repeated keys become lists."""
    if not n.attrs:
        return n.name if n.name is not None else ""
    d: dict = {}
    if n.name:
        d["_name"] = n.name
    repeated: set[str] = set()
    for k, v in n.attrs:
        val = _to_json(v)
        if not k:
            d.setdefault("items", []).append(val)
        elif k in d:
            if k not in repeated:
                d[k] = [d[k]]
                repeated.add(k)
            d[k].append(val)
        else:
            d[k] = val
    return d


def _ref_name(n: Node) -> str | None:
    if n.name == "ReferenceObject":
        return n.text("Name") or None
    return n.name


def _prefix(mask: str) -> int | None:
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask}").prefixlen
    except ValueError:
        return None


class Model:
    def __init__(self, objects: Node | None, rulebases: Node | None):
        self.root = objects or Node()
        self.rb = rulebases or Node()
        self._tables = {k: v for k, v in self.root.attrs if k and v.items()}
        self._index: dict[tuple[str, str], Node] = {}
        for t, node in self._tables.items():
            for o in node.items():
                if o.name:
                    self._index.setdefault((t, o.name), o)
        self._used: dict[str, list[dict]] | None = None

    # ---------- objects ----------
    def table_counts(self) -> dict[str, int]:
        return {t: len(n.items()) for t, n in self._tables.items()}

    def _row(self, table: str, o: Node) -> dict:
        admin = o.get("AdminInfo")
        addr = ""
        if o.text("ipaddr_first"):
            addr = f"{o.text('ipaddr_first')} - {o.text('ipaddr_last')}"
        elif o.text("ipaddr"):
            p = _prefix(o.text("netmask")) if o.text("netmask") else None
            addr = f"{o.text('ipaddr')}/{p}" if p is not None else o.text("ipaddr")
        return {"name": o.name, "class": admin.text("ClassName") if admin else "", "type": o.text("type"),
                "address": addr, "comments": o.text("comments"), "table": table}

    def objects(self, table: str, q: str = "") -> list[dict]:
        node = self._tables.get(table)
        if node is None:
            raise KeyError(f"No object table {table!r}")
        rows = [self._row(table, o) for o in node.items() if o.name]
        q = q.strip().lower()
        if q:
            rows = [r for r in rows if any(q in str(r[k]).lower() for k in ("name", "address", "comments", "type", "class"))]
        return rows

    def members(self, o: Node) -> list[dict]:
        out = []
        for it in o.items():
            name = _ref_name(it)
            if not name:
                continue
            table = it.text("Table") if it.name == "ReferenceObject" else ""
            if not table:
                table = next((t for t in self._tables if (t, name) in self._index), "")
            out.append({"name": name, "table": table})
        return out

    def _build_used(self) -> dict[str, list[dict]]:
        used: dict[str, list[dict]] = defaultdict(list)
        for t, node in self._tables.items():
            for o in node.items():
                if o.items() and o.name:
                    for m in self.members(o):
                        used[m["name"]].append({"kind": "group", "name": o.name, "table": t})
        for rb_name, rules in self._rulebase_nodes():
            for i, r in enumerate(rules, 1):
                label = f"{rb_name} #{i}{(' ' + r.text('name')) if r.text('name') else ''}"
                for col in ("src", "dst", "services"):
                    c = r.get(col)
                    for it in (c.items() if c else []):
                        name = _ref_name(it)
                        if name and name != "Any":
                            used[name].append({"kind": "rule", "name": label, "column": col})
        return used

    def object(self, table: str, name: str) -> dict:
        o = self._index.get((table, name))
        if o is None:
            raise KeyError(f"No object {name!r} in {table}")
        if self._used is None:
            self._used = self._build_used()
        attrs = _to_json(o)
        if isinstance(attrs, dict):
            attrs.pop("_name", None)
        return {**self._row(table, o), "attrs": attrs, "members": self.members(o),
                "used_by": self._used.get(name, [])}

    # ---------- duplicates ----------
    def duplicates(self) -> list[dict]:
        groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for t, node in self._tables.items():
            for o in node.items():
                if not o.name or o.items():
                    continue
                r = self._row(t, o)
                if not r["address"]:
                    continue
                kind = "range" if " - " in r["address"] else ("network" if "/" in r["address"] else "host")
                groups[(kind, r["address"])].append(r)
        return [{"kind": k, "address": a, "objects": objs}
                for (k, a), objs in sorted(groups.items(), key=lambda kv: (kv[0][0], _sort_ip(kv[0][1])))
                if len(objs) > 1]

    # ---------- rulebases ----------
    def _rulebase_nodes(self) -> list[tuple[str, list[Node]]]:
        out = []
        for k, v in self.rb.attrs:
            if k == "rule-base":
                out.append((v.name or "(unnamed)", [r for kk, r in v.attrs if kk == "rule"]))
        return out

    def rulebases(self) -> list[dict]:
        return [{"name": n, "rules": len(rules)} for n, rules in self._rulebase_nodes()]

    def rulebase(self, name: str) -> list[dict]:
        for n, rules in self._rulebase_nodes():
            if n == name:
                rows = []
                for i, r in enumerate(rules, 1):
                    def refs(col):
                        c = r.get(col)
                        return [x for x in (_ref_name(it) for it in (c.items() if c else [])) if x]
                    first = lambda col: (refs(col) or [""])[0]  # noqa: E731
                    rows.append({"no": i, "name": r.text("name"), "src": refs("src"), "dst": refs("dst"),
                                 "services": refs("services"), "action": first("action"), "track": first("track"),
                                 "disabled": r.text("disabled").lower() == "true", "comments": r.text("comments")})
                return rows
        raise KeyError(f"No rulebase {name!r}")


def _sort_ip(addr: str):
    head = addr.split("/")[0].split(" ")[0]
    try:
        return (0, int(ipaddress.ip_address(head)), addr)
    except ValueError:
        return (1, 0, addr)
