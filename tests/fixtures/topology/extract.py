"""Cut topology test fixtures out of the lab cpinfos, through a running cpinfo-viewer.

    python tests/fixtures/topology/extract.py http://localhost:4441 tests/fixtures/topology [file-name-prefix ...]

The viewer must have imported ~/cpinfo-samples/lab-2026-12-07/ (see README.md here). Object files are trimmed
to the objects and attributes the topology map reads, so the fixtures stay small.
"""
import json
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from cpinfo_viewer.policy import Node, parse_c  # noqa: E402

KEEP_CLASSES = {"host_ckp", "gateway_ckp", "gateway_cluster", "cluster_member", "OPSEC_application",
                "gateway_plain", "gateway_profile"}
KEEP_ATTRS = {"type", "ipaddr", "sic_name", "sic_error_code", "connection_state", "management", "primary_management",
              "log_server", "event_analyzer", "reporting_server", "log_indexer", "firewall", "svn_version_name",
              "log_servers", "masters", "cluster_members", "cluster_object", "host", "AdminInfo", "cp_products_installed"}
TABLES = ("network_objects", "netobj", "opsec")
SECTIONS = {   # short name -> section name regex (case-insensitive)
    "registry": r"/registry/HKLM_registry\.data$",
    "masters": r"/fw1/conf/masters$",
    "cphaprob": r"^High Availability State \(cphaprob state\)$",
    "icarecords": r"^FWDIR directory listing$",
    "cmas": r"/conf/mdsdb/webservices_cmas_ports\.conf$",
    "mdssic": r"/tmp/mds_sic_name\.dat$",
}
OBJECTS = [r"/customers/[^/]+/CPsuite-R[^/]*/fw1/conf/objects_5_0\.C$", r"/CPmds-R[^/]*/conf/objects_5_0\.C$",
           r"/fw1/conf/objects_5_0\.C$", r"/fw1/database/objects\.C$"]


def get(url):
    return urllib.request.urlopen(url).read()


def names(tree):
    out = []

    def walk(n):
        if isinstance(n, dict):
            if n.get("id") is not None:
                out.append((n["id"], str(n.get("path") or n.get("name") or "")))
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(tree)
    return out


def quote(s):
    return s if s and re.fullmatch(r"[^\s()\"]+", s) else '"' + (s or "").replace('"', '\\"') + '"'


def write(node: Node, key: str, depth: int, out: list):
    tab = "\t" * depth
    head = f"{tab}:{key} (" + (quote(node.name) if node.name is not None else "")
    if not node.attrs:
        out.append(head + ")")
        return
    out.append(head)
    for k, v in node.attrs:
        write(v, k, depth + 1, out)
    out.append(tab + ")")


def trim_object(o: Node) -> Node:
    keep = [(k, v) for k, v in o.attrs if k in KEEP_ATTRS]
    keep = [(k, Node(v.name, [(kk, vv) for kk, vv in v.attrs if kk in ("ClassName", "global_level", "LastModified")])) if k == "AdminInfo" else (k, v)
            for k, v in keep]
    return Node(o.name, keep)


def trim_objects(text: str) -> str:
    root = parse_c(text)
    out = ["("]
    plain_kept = False
    opsec = root.get("opsec")
    opsec_hosts = {o.get("host").get("Name").name for o in (opsec.items() if opsec else [])
                   if o.get("host") is not None and o.get("host").get("Name") is not None}
    for t in TABLES:
        table = root.get(t)
        if table is None:
            continue
        objs = []
        for o in table.items():
            adm = o.get("AdminInfo")
            cls = adm.text("ClassName") if adm else ""
            keep = bool(o.text("sic_name")) or cls in KEEP_CLASSES or o.name in opsec_hosts
            if cls == "host_plain" and not plain_kept:
                keep = plain_kept = True    # one plain host, to prove it is dropped
            if keep:
                objs.append(trim_object(o))
        tn = Node(table.name, [("", o) for o in objs])
        write(tn, t, 1, out)
    out.append(")")
    return "\n".join(out) + "\n"


def trim_registry(text: str, key: str = r":mysicname\s*\(") -> str:
    """Keep only the block holding `key` (SIC: MySICname; PROVIDER-1: LoginServer) and the lines that open its
    parent keys. Several trimmed blocks can be concatenated: the readers scan for their own block."""
    lines = text.splitlines()
    at = next((i for i, l in enumerate(lines) if re.search(key, l, re.I)), None)
    if at is None:
        return ""
    ind = lambda l: len(l) - len(l.lstrip("\t"))   # noqa: E731
    start = next(i for i in range(at, -1, -1) if ind(lines[i]) < ind(lines[at]))
    end = next(i for i in range(at, len(lines)) if lines[i].strip() == ")" and ind(lines[i]) == ind(lines[start]))
    parents, depth = [], ind(lines[start])
    for i in range(start - 1, -1, -1):
        if ind(lines[i]) < depth and "(" in lines[i] and ")" not in lines[i]:
            parents.insert(0, lines[i])
            depth = ind(lines[i])
    closers = ["\t" * ind(p) + ")" for p in reversed(parents)]
    return "\n".join(parents + lines[start:end + 1] + closers) + "\n"


def main(base, out_dir, *only):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    entries = json.loads(get(f"{base}/api/entries"))
    entries = entries if isinstance(entries, list) else entries["entries"]
    for e in entries:
        stem = e["filename"].split(".info")[0]
        if only and not any(stem.startswith(p) for p in only):
            continue
        secs = names(json.loads(get(f"{base}/api/entries/{e['id']}/tree")))
        for short, rx in SECTIONS.items():
            hit = next((i for i, n in secs if re.search(rx, n, re.I)), None)
            if hit is None:
                continue
            text = get(f"{base}/api/entries/{e['id']}/sections/{hit}/export").decode("utf-8", "replace")
            if short == "registry":
                text = trim_registry(text) + trim_registry(text, r":loginserver\s*\(")
            if short == "icarecords":      # SIC session cache records, with the directory line above them
                keep, last_dir = [], None
                for l in text.splitlines():
                    if l.startswith("/") and l.rstrip().endswith(":"):
                        last_dir = l
                    elif "rec_" in l:
                        if last_dir:
                            keep.append(last_dir)
                            last_dir = None
                        keep.append(l)
                text = "\n".join(keep) + "\n"
            (out_dir / f"{stem}__{short}.txt").write_text(text)
        for rx in OBJECTS:
            hit = next(((i, n) for i, n in secs if re.search(rx, n, re.I)), None)
            if hit:
                text = get(f"{base}/api/entries/{e['id']}/sections/{hit[0]}/export").decode("utf-8", "replace")
                (out_dir / f"{stem}__objects.txt").write_text(f"# from {hit[1]}\n" + trim_objects(text))
                break
        hit = next(((i, n) for i, n in secs if re.search(r"/fw1/database/objects\.C$", n, re.I)), None)
        if hit and stem.startswith("lab-logserver"):     # a log server's installed database: who logs to it
            text = get(f"{base}/api/entries/{e['id']}/sections/{hit[0]}/export").decode("utf-8", "replace")
            (out_dir / f"{stem}__dbobjects.txt").write_text(f"# from {hit[1]}\n" + trim_objects(text))
        print(stem)


if __name__ == "__main__":
    main(*sys.argv[1:])
