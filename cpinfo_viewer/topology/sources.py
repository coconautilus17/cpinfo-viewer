"""Find and read the cpinfo sections the topology map uses. Pure functions over section text."""
from __future__ import annotations

import re
from typing import Callable

from ..policy import parse_c

# kind -> (objects file regex, regex that must also match some section, or None); first match wins
KINDS = [
    ("domain", r"/customers/[^/]+/CPsuite-R[^/]*/fw1/conf/objects_5_0\.C$", None),
    ("mds", r"/CPmds-R[^/]*/conf/objects_5_0\.C$", r"/conf/mdsdb/webservices_cmas_ports\.conf$"),
    ("management", r"/fw1/conf/objects_5_0\.C$", None),
    ("gateway", r"/fw1/database/objects\.C$", None),
]
REGISTRY = r"/registry/HKLM_registry\.data$"
MASTERS = r"/fw1/conf/masters$"
CPHAPROB = r"^High Availability State \(cphaprob state\)$"
LISTING = r"^FWDIR directory listing$"
CMAS = r"/conf/mdsdb/webservices_cmas_ports\.conf$"
MDS_SIC = r"/tmp/mds_sic_name\.dat$"


class Sources:
    """The cpinfo's section names plus a reader. Texts are read once."""

    def __init__(self, names: list[str], read: Callable[[str], str], parse: Callable[[str], object] | None = None):
        self.names = list(names)
        self._read = read
        self._parse = parse          # optional shared parser (the app caches one parse per file for /policy too)
        self._memo: dict[str, str] = {}

    def find_all(self, rx: str) -> list[str]:
        r = re.compile(rx, re.I)
        return [n for n in self.names if r.search(n)]

    def find(self, rx: str) -> str | None:
        hits = self.find_all(rx)
        return hits[0] if hits else None

    def parsed(self, name: str):
        """The section parsed as a C file (policy.Node)."""
        return self._parse(name) if self._parse else parse_c(self.text(name))

    def text(self, name: str) -> str:
        if name not in self._memo:
            self._memo[name] = self._read(name)
        return self._memo[name]


def _body(text: str) -> list[str]:
    """Lines of an embedded file or command section without the dashed header around its name."""
    lines = text.splitlines()
    i = 0
    while i < len(lines) and (not lines[i].strip() or set(lines[i].strip()) <= {"-", "="}):
        i += 1
    if i + 1 < len(lines) and lines[i + 1].strip() and set(lines[i + 1].strip()) <= {"-", "="}:
        i += 2            # name line + closing dashes
    return lines[i:]


SME_ROOT = ("/SmartEventCollectLogs/", "/hosts/", "/sources/")   # attached log sources: never part of a map
CUSTOMER = re.compile(r"/customers/([^/]+)/")


def domains(names: list[str]) -> list[str]:
    """The domain servers (or an MLM's domain log servers) whose files a cpinfo holds: folder names after
    /customers/ in its file sections (an MDS cpinfo with the collection script's domain files, or cpinfo -c)."""
    found = {m.group(1) for n in names if n.startswith("/") and not n.startswith(SME_ROOT)
             for m in [CUSTOMER.search(n)] if m}
    return sorted(found)


VS_PART = re.compile(r"\[VS \d+ |/vs/\d+/")


def scope(names: list[str], domain: str | None) -> list[str]:
    """The sections one map reads. No domain: the MDS (or plain machine) level, without any domain's files.
    A domain: command sections (directory listing...) plus that domain's own files."""
    names = [n for n in names if not VS_PART.match(n)]          # a VSX box's VS captures have maps of their own
    if domain is None:
        return [n for n in names if "/customers/" not in n and not n.startswith(SME_ROOT)]
    mine = f"/customers/{domain}/"
    return [n for n in names if not n.startswith("/") or (mine in n and not n.startswith(SME_ROOT))]


def map_kind(src: Sources) -> tuple[str, str | None] | None:
    for kind, objects_rx, also in KINDS:
        hit = src.find(objects_rx)
        if hit and (also is None or src.find(also)):
            return kind, hit
    if src.find(MASTERS):
        return "gateway", None
    return None


def registry_sic(text: str) -> dict | None:
    """The SIC block of HKLM_registry.data (key names in any case)."""
    root = parse_c(text)

    def walk(n):
        for k, v in n.attrs:
            keys = {kk.lower(): vv for kk, vv in v.attrs}
            if "mysicname" in keys:
                return keys
            found = walk(v)
            if found is not None:
                return found
        return None
    keys = walk(root)
    if keys is None:
        return None
    val = lambda k: keys[k].name if k in keys and keys[k].name else None   # noqa: E731
    return {"my_sic_name": val("mysicname"), "ica_dn": val("icadn"), "ica_ip": val("icaip"),
            "has_certificate": val("hascertificate")}


def masters_file(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    cur = None
    for line in _body(text):
        s = line.strip()
        m = re.fullmatch(r"\[(\w+)\]", s)
        if m:
            cur = out.setdefault(m.group(1).lower(), [])
        elif s and cur is not None:
            cur.append(s)
    return out


def cphaprob_state(text: str) -> dict:
    mode = None
    members = []
    for line in text.splitlines():
        m = re.match(r"\s*Cluster Mode:\s*(.+?)\s*$", line)
        if m:
            mode = m.group(1)
            continue
        m = re.match(r"\s*(\d+)\s*(\(local\))?\s+(\S+)\s+(\S+%)\s+(\S+)\s+(\S+)\s*$", line)
        if m:
            members.append({"id": int(m.group(1)), "address": m.group(3), "load": m.group(4), "state": m.group(5),
                            "name": m.group(6), "local": bool(m.group(2))})
    if mode is None and not members:
        return {"clustered": False}
    return {"clustered": True, "mode": mode or "", "members": members}


def session_cache(listing: str) -> list[dict]:
    """SIC session cache records from a directory listing: rec_NNNN<DN> files in .../SessionCache_N folders, the
    certificate names of peers this machine held SIC sessions with. owner = the domain server or domain log server
    folder (customers/<name>/) the cache belongs to, None for the machine itself. Deduped, in order."""
    out: list[dict] = []
    owner = None
    for line in listing.splitlines():
        if line.startswith("/") and line.rstrip().endswith(":"):
            m = re.search(r"/customers/([^/]+)/", line)
            owner = m.group(1) if m else None
            continue
        m = re.search(r"\brec_\d{4}(\S*=\S*)\s*$", line)
        if m:
            rec = {"dn": m.group(1), "owner": owner}
            if rec not in out:
                out.append(rec)
    return out


def _registry_block(text: str, block: str, keys: tuple[str, ...]) -> dict[str, bool] | None:
    """Flags in the first `: (<block>` of HKLM_registry.data that holds any of keys, sub-blocks included: a [4]1 / [4]0
    value reads as True / False, an empty `()` (a presence key like SmartEventBlade) as True. None when no block
    of that name holds them."""
    lines = text.splitlines()
    head = re.compile(r'\s*:\s*\(\"?' + re.escape(block) + r'\"?\s*$')
    key = re.compile(r'\s*:(' + "|".join(keys) + r')\s*\((?:"?\[4\](\d)|\s*\))', re.I)
    for start in (i for i, l in enumerate(lines) if head.match(l)):
        depth = len(lines[start]) - len(lines[start].lstrip("\t"))
        vals: dict[str, bool] = {}
        for l in lines[start + 1:]:
            if l.strip() == ")" and len(l) - len(l.lstrip("\t")) <= depth:
                break
            m = key.match(l)
            if m and m.group(1).lower() not in vals:
                vals[m.group(1).lower()] = m.group(2) in ("1", None)
        if vals:
            return vals
    return None


def registry_mds(text: str) -> dict | None:
    """This machine's MDS role from SOFTWARE/CheckPoint/PROVIDER-1/<version>: Primary and LoginServer ([4]1 / [4]0).
    None when the registry has no PROVIDER-1 block (not an MDS-type machine)."""
    vals = _registry_block(text, "PROVIDER-1", ("primary", "loginserver"))
    if vals is None:
        return None
    return {"primary": vals.get("primary"), "login_server": vals.get("loginserver")}


def registry_roles(text: str) -> dict | None:
    """What this machine was configured as, from SOFTWARE/CheckPoint/FW1/<version> (Primary, Management, FireWall,
    LogServer) and the Reporting Module (AnalyzerCorrelationUnit, and SmartEventBlade on a SmartEvent server).
    None when the registry has no FW1 block."""
    fw = _registry_block(text, "FW1", ("primary", "management", "firewall", "logserver"))
    if fw is None:
        return None
    rm = _registry_block(text, "Reporting Module", ("analyzercorrelationunit", "smarteventblade")) or {}
    return {"primary": bool(fw.get("primary")), "management": bool(fw.get("management")),
            "firewall": bool(fw.get("firewall")), "log_server": bool(fw.get("logserver")),
            "correlation": bool(rm.get("analyzercorrelationunit")), "smartevent": bool(rm.get("smarteventblade"))}


def cma_servers(text: str) -> list[dict]:
    root = parse_c("\n".join(_body(text)))
    return [{"name": o.name, "ip": o.text("ip_addr")} for o in root.items() if o.name]


def mds_sic_name(text: str) -> str | None:
    lines = [l.strip() for l in _body(text) if l.strip()]
    return lines[0] if lines else None
