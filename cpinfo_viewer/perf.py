"""The Performance tab: a short list of rows read from the machine's own command output, and the results of the
health checks it ran (hcp, cpm_doctor), failures first.

Every row names its source section, so the tab can open it. A cpinfo and a cpdata_collector archive hold the same
commands under different names (fw ctl pstat / commands/fw_ctl_pstat_m); SOURCES maps both. A source that is not in
the upload leaves its row out: no "unknown" rows."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Callable, Iterable

from .rules import perf as T

ANSI = re.compile(r"\x1b\[[0-9;]*m")
SRC = re.compile(r"@src\d+$")

SOURCES: dict[str, list[str]] = {
    "stats_s": [r"^/commands/fwaccel_stats_s$", r"fwaccel stats -s\)?$"],
    "accel_stat": [r"^/commands/fwaccel_stat$", r"^FW-1 Accelerator status$", r"\(fwaccel stat\)$"],
    "utilize": [r"^/commands/fw_ctl_multik_utilize$", r"fw ctl multik utilize\)?$"],
    "multik_stat": [r"^fw ctl multik stat$", r"^/commands/fw_ctl_multik_stat$"],
    "dispatch": [r"fw_ctl_multik_dynamic_dispatching_get_mode$", r"dynamic_dispatching get_mode\)?$"],
    "heavy": [r"fw_ctl_multik_print_heavy_conn$", r"fw ctl multik print_heavy_conn$"],
    "pstat": [r"^/commands/fw_ctl_pstat_m$", r"^FireWall-1 Statistics \(fw ctl pstat\)$"],
    "license": [r"^/commands/cplic_print$", r"^CP License$"],
    "identity": [r"cpstat_identityServer_f_default$", r"cpstat -f default identityServer\)$"],
    "cpmdoc": [r"cpm_doctor_json_report[^/]*\.json$"],
    "hcp_report": [r"/results/sample\.js$"],
    "hcp_text": [r"^(/usr/bin/)?hcp -r all$"],
}


class Finder:
    """Sections by name: items are (sid, name, lines), where lines is a list of strings or a function returning them
    (read only when a row needs it). find(key) gives (sid, lines) for the first section of SOURCES[key] with more
    than a title in it, or None."""

    def __init__(self, items: Iterable[tuple[int, str, object]]):
        self.items = [(sid, SRC.sub("", name), lines) for sid, name, lines in items]
        self._cache: dict[int, list[str]] = {}

    @classmethod
    def from_index(cls, idx) -> "Finder":
        from .history import _lines
        return cls((s.id, s.name, (lambda s=s: list(_lines(idx, s)))) for s in idx.sections() if s.end > s.start)

    def _read(self, sid: int, lines) -> list[str]:
        if sid not in self._cache:
            self._cache[sid] = [ANSI.sub("", x) for x in (lines() if callable(lines) else lines)]
        return self._cache[sid]

    def find(self, key: str) -> tuple[int, list[str]] | None:
        for rx in SOURCES[key]:
            for sid, name, lines in self.items:
                if re.search(rx, name):
                    text = self._read(sid, lines)
                    if sum(1 for x in text if x.strip() and not re.fullmatch(r"\s*[-=]{6,}\s*", x) and x.strip() != name) > 0:
                        return sid, text
        return None


def _n(s: str) -> int:
    return int(s.replace(",", ""))


def _row(group: str, label: str, value: str, status: str, sid: int) -> dict:
    return {"group": group, "label": label, "value": value, "status": status, "source": sid}


# ---------------------------------------------------------------- rows from command output
def _acceleration(f: Finder) -> list[dict]:
    out = []
    got = f.find("stats_s")
    if got:
        sid, text = got
        t = "\n".join(text)
        acc = re.search(r"Accelerated pkts/Total pkts\s*:\s*([\d,]+)/([\d,]+)\s*\((\d+)%\)", t)
        f2f = re.search(r"F2Fed pkts/Total pkts\s*:\s*([\d,]+)/([\d,]+)\s*\((\d+)%\)", t)
        if acc and f2f:
            total, p = _n(acc.group(2)), int(f2f.group(3))
            if not total:
                out.append(_row("Acceleration", "Acceleration", "no packets counted", "info", sid))
            else:
                st = ("info" if total < T.F2F_MIN_PACKETS else
                      "bad" if p > T.F2F_BAD else "warn" if p > T.F2F_WARN else "ok")
                out.append(_row("Acceleration", "Acceleration", f"F2F {p}% · accelerated {acc.group(3)}% of {total:,} packets", st, sid))
    got = f.find("accel_stat")
    if got:
        sid, text = got
        devs = [(m.group(2).strip(), m.group(3).strip()) for x in text
                if (m := re.match(r"\|\s*(\d+)\s*\|([^|]*)\|([^|]*)\|", x))]
        tmpl = [f"{m.group(1)} templates {m.group(2).lower()}" for x in text
                if (m := re.match(r"\s*(Accept|Drop|NAT) Templates\s*:\s*(\S+)", x))]
        if devs:
            st = "ok" if all(s.lower() == "enabled" for _, s in devs) else "warn"
            out.append(_row("Acceleration", "SecureXL", " · ".join([", ".join(f"{s} ({n})" for n, s in devs)] + tmpl), st, sid))
    return out


def _corexl(f: Finder) -> list[dict]:
    out = []
    got = f.find("utilize")
    if got:
        sid, text = got
        inst = [(int(m.group(1)), int(m.group(2)), int(m.group(3))) for x in text
                if (m := re.match(r"\s*\d+\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*$", x))]
        if inst:
            busiest = max(inst, key=lambda i: i[1])
            queued = sum(i[2] for i in inst)
            st = "warn" if busiest[1] > T.COREXL_WARN else "info" if queued else "ok"
            v = f"{len(inst)} instances · busiest {busiest[1]}% (instance {busiest[0]})" + (f" · {queued:,} queued" if queued else "")
            out.append(_row("CoreXL", "CoreXL load", v, st, sid))
    else:
        got = f.find("multik_stat")
        if got:
            sid, text = got
            inst = [(m.group(1), int(m.group(2)), int(m.group(3))) for x in text
                    if (m := re.match(r"\s*\d+\s*\|\s*(Yes|No)\s*\|\s*\S+\s*\|\s*(\d+)\s*\|\s*(\d+)", x))]
            if inst:
                active = sum(1 for i in inst if i[0] == "Yes")
                st = "ok" if active == len(inst) else "warn"
                v = f"{active} instances active" + ("" if active == len(inst) else f" of {len(inst)}") + \
                    f" · {sum(i[1] for i in inst):,} connections (peak {sum(i[2] for i in inst):,})"
                out.append(_row("CoreXL", "CoreXL load", v, st, sid))
    got = f.find("dispatch")
    if got:
        sid, text = got
        m = re.search(r"Current mode is (\w+)", "\n".join(text))
        if m:
            on = m.group(1).capitalize()
            out.append(_row("CoreXL", "Dynamic dispatching", on, "ok" if on == "On" else "info", sid))
    got = f.find("heavy")
    if got:
        sid, text = got
        n = sum(1 for x in text if re.search(r"Conn:|<?->", x))
        out.append(_row("CoreXL", "Heavy connections", str(n), "warn" if n else "ok", sid))
    return out


def _firewall(f: Finder) -> list[dict]:
    got = f.find("pstat")
    if not got:
        return []
    sid, text = got
    t = "\n".join(text)
    out = []
    mem = re.findall(r"(Physical|Kernel|Virtual)\s+memory used:\s*(\d+)%[^\n]*?-\s*(below|above) watermark", t)
    failed = re.search(r"(\d+) failed alloc", t)
    if mem:
        above = any(w == "above" for _, _, w in mem)
        nf = int(failed.group(1)) if failed else 0
        v = " · ".join(f"{k.lower()} {p}%" for k, p, _ in mem) + (", above watermark" if above else ", below watermark")
        if nf:
            v += f" · {nf:,} failed allocations"
        out.append(_row("Firewall", "FW memory", v, "bad" if above or nf else "ok", sid))
    cur = re.search(r"([\d,]+) concurrent,", t)
    peak = re.search(r"([\d,]+) peak concurrent", t)
    lim = re.search(r"Concurrent Connections:\s*(\d+)%\s*\(([\d,]+) out of ([\d,]+)\)", t)
    if cur or lim:
        pk = f" · peak {_n(peak.group(1)):,}" if peak else ""
        if lim:
            p = int(lim.group(1))
            st = "bad" if p >= T.CONN_BAD else "warn" if p > T.CONN_WARN else "ok"
            out.append(_row("Firewall", "Connections", f"{_n(lim.group(2)):,} of {_n(lim.group(3)):,} ({p}%){pk}", st, sid))
        else:
            out.append(_row("Firewall", "Connections", f"{_n(cur.group(1)):,} (no limit){pk}", "ok", sid))
    m = re.search(r"Aggressive Aging is ([^\n]+)", t)
    if m:
        s = m.group(1).strip().lower()
        if "not active" in s:
            out.append(_row("Firewall", "Aggressive Aging", "Enabled, not active", "ok", sid))
        elif "active" in s:
            out.append(_row("Firewall", "Aggressive Aging", "Active", "warn", sid))
        else:
            out.append(_row("Firewall", "Aggressive Aging", s.capitalize(), "info", sid))
    return out


def _licenses(f: Finder, facts: dict) -> list[dict]:
    got = f.find("license")
    if not got:
        return []
    sid, text = got
    from .machine import captured
    ref = captured(facts.get("Date", "")) or datetime.now()
    rows = [m.group(1) for x in text if (m := re.match(r"\s*\S+\s+(\d{1,2}[A-Z][a-z]{2}\d{4}|never)\s+\S", x))]
    if rows:
        expired, soon = [], []
        for d in rows:
            if d == "never":
                continue
            when = datetime.strptime(d, "%d%b%Y")
            if when < ref:
                expired.append(d)
            elif when < ref + timedelta(days=T.LICENSE_SOON_DAYS):
                soon.append(d)
        v = f"{len(rows)} license" + ("s" if len(rows) != 1 else "")
        if expired:
            v += f" · {len(expired)} expired ({', '.join(dict.fromkeys(expired))})"
        if soon:
            v += f" · {len(soon)} within {T.LICENSE_SOON_DAYS} days ({', '.join(dict.fromkeys(soon))})"
        return [_row("Licenses", "Licenses", v, "bad" if expired else "warn" if soon else "ok", sid)]
    m = re.search(r"trial period will expire in (\d+) days", "\n".join(text))
    if m:
        return [_row("Licenses", "Licenses", f"Trial: {m.group(1)} days left", "warn", sid)]
    return []


def _identity(f: Finder) -> list[dict]:
    got = f.find("identity")
    if not got:
        return []
    sid, text = got
    t = "\n".join(text)
    st = re.search(r"^Status:\s*(.+)$", t, re.M)
    if not st or st.group(1).strip() in ("-", ""):
        return []
    users = re.search(r"^Authenticated Users:\s*(\d+)", t, re.M)
    v = st.group(1).strip() + (f" · {int(users.group(1)):,} users" if users else "")
    return [_row("Identity", "Identity Awareness", v, "ok" if st.group(1).strip().upper() == "OK" else "warn", sid)]


# ---------------------------------------------------------------- cpm_doctor
RESULT = {"OK": "ok", "SUCCESS": "ok", "PASSED": "ok", "INFO": "info", "WARNING": "warning", "ERROR": "error",
          "FAILED": "error", "FAIL": "error", "SKIPPED": "skipped"}
RANK = {"error": 0, "warning": 1, "info": 2, "ok": 3, "skipped": 4}
ROW_STATUS = {"error": "bad", "warning": "warn", "info": "info", "ok": "ok"}
MGMT = re.compile(r"Management|MDS|Multi-Domain", re.I)
MGMT_ROWS = [  # label, cpm_doctor test names
    ("CPM heap", ("Java Xmx Check", "Heap Size Checks")),
    ("Solr", ("D_solr Process CPU Check", "D_solr Process Memory Check")),
    ("Memory and disk", ("Disk/Memory Statistics",)),
    ("Load", ("System Statistics",)),
    ("Database", ("Database Statistics",)),
    ("Core dumps", ("Core Dumps Check",)),
    ("Large logs", ("Big CPM Server Log Files",)),
    ("Failed tasks", ("Failed Tasks Logs Check",)),
    ("API pressure", ("API Usage Check", "WEB API Login Requests Per Minute")),
]


def incidents(raw) -> list[list[str]]:
    """cpm_doctor's incidents: "{[KEY-description]=[value], ...}" or a list of objects, as [text, value] pairs."""
    if isinstance(raw, list):
        return [[" · ".join(f"{v}" for v in x.values()) if isinstance(x, dict) else str(x), ""] for x in raw]
    out = []
    for k, v in re.findall(r"\[([^\]]*)\]=\[([^\]]*)\]", str(raw or "")):
        k = k.replace("-", " ", 1).strip()
        out.append([k, v])
    return out


def _cpmdoc(f: Finder) -> tuple[int, list[dict]] | None:
    got = f.find("cpmdoc")
    if not got:
        return None
    sid, text = got
    t = "\n".join(text)              # after the section's title banner
    try:
        tests = json.loads(t[t.index("{"): t.rindex("}") + 1]).get("tests") or []
    except (ValueError, AttributeError):
        return None
    return sid, [t for t in tests if isinstance(t, dict)]


def _one_line(s: str, width: int = 140) -> str:
    """The first line of a (multi-line command output) value, marked with … when there is more."""
    lines = [x.strip() for x in s.strip().splitlines() if x.strip()]
    first = lines[0] if lines else ""
    more = len(lines) > 1 or len(first) > width
    return first[:width].rstrip(" :") + (" …" if more else "")


def _short(k: str) -> str:
    """A row's short form of an incident key: "TOTAL_DB_SIZE Size of whole database ... . If larger, ..." gives
    "Size of whole database ..." (the code name dropped, the first sentence kept); "NGM_CPM_MAX_HEAP is 3072m" stays."""
    m = re.match(r"[A-Z0-9_]{3,}\s+([A-Z].*)", k)
    return re.split(r"\.\s", m.group(1), maxsplit=1)[0].rstrip(".") if m else k


def _mgmt(f: Finder, facts: dict) -> list[dict]:
    if not MGMT.search(facts.get("Type", "")):
        return []
    got = _cpmdoc(f)
    if not got:
        return []
    sid, tests = got
    out = []
    for label, names in MGMT_ROWS:          # by name prefix: "Failed Tasks Logs Check- Collecting Files"
        hit = [t for t in tests if str(t.get("name", "")).startswith(names)
               and RESULT.get(str(t.get("result", "")).upper()) not in (None, "skipped")]
        if not hit:
            continue
        res = min((RESULT[str(t["result"]).upper()] for t in hit), key=RANK.get)
        parts = [_one_line(f"{k}: {v}" if v.strip() and v not in k else k) for t in hit for k, v in
                 ((_short(k), v) for k, v in incidents(t.get("incidents")))]
        v = "; ".join(parts[:4]) or {"ok": "Passed", "info": "No details", "warning": "Warning", "error": "Error"}[res]
        out.append(_row("Management server", label, v, ROW_STATUS[res], sid))       # the status column says the result
    return out


def rows(f: Finder, facts: dict) -> list[dict]:
    """The Performance rows: {group, label, value, status (ok, info, warn, bad), source (section id)}."""
    return _acceleration(f) + _corexl(f) + _firewall(f) + _licenses(f, facts) + _identity(f) + _mgmt(f, facts)


# ---------------------------------------------------------------- check results
def _strings(items) -> list[str]:
    return [str(x.get("value")) for x in items or [] if isinstance(x, dict) and x.get("type") == "string" and x.get("value")]


def _hcp_report(f: Finder) -> list[dict]:
    got = f.find("hcp_report")
    if not got:
        return []
    sid, text = got
    t = "\n".join(text)
    try:
        d = json.loads(t[t.index("{"): t.rindex("}") + 1])
    except ValueError:
        return []
    meta = d.get("applicable-tests") or {}
    out = []
    for m in d.get("members") or []:
        for r in m.get("tests-results") or []:
            info = meta.get(r.get("id"), {})
            res = RESULT.get(str((r.get("status") or {}).get("test", "")).upper(), "info")
            fix = next((s for fnd in r.get("findings") or [] for sol in fnd.get("suggested-solutions") or []
                        for s in _strings(sol)), "")
            summary = " ".join(_strings(r.get("summary")))
            out.append({"tool": "Health check", "test": info.get("name") or r.get("id", ""), "result": res,
                        "summary": "" if summary == "Test Passed" else summary, "fix": fix, "details": [],
                        "sk": list(dict.fromkeys(re.findall(r"\bsk\d+\b", " ".join((info.get("description", ""), summary, fix))))),
                        "group": info.get("section", ""),
                        "source": sid})
    return out


def _hcp_text(f: Finder) -> list[dict]:
    got = f.find("hcp_text")
    if not got:
        return []
    sid, text = got
    out, seen = [], set()
    for x in text:                       # each test twice: with its status, then again with its runtime
        m = re.match(r"(\S.*?)\.{3,}", x.split("\r")[-1])
        st = re.findall(r"\[(\w+)\]", x)
        if m and st and st[-1].upper() in RESULT and m.group(1).strip() not in seen:
            seen.add(m.group(1).strip())
            out.append({"tool": "Health check", "test": m.group(1).strip(), "result": RESULT[st[-1].upper()], "summary": "",
                        "fix": "", "details": [], "sk": [], "group": "", "source": sid})
    return out


def checks(f: Finder, facts: dict) -> list[dict]:
    """Every check result found ({tool, test, result: error|warning|info|ok|skipped, summary, fix, details,
    sk, group, source}): cpm_doctor's JSON, the health check report (or, without it, the hcp text summary a cpinfo
    holds), errors first."""
    out = []
    got = _cpmdoc(f)
    if got:
        sid, tests = got
        for t in tests:
            desc = str(t.get("description") or "")
            out.append({"tool": "cpm_doctor", "test": str(t.get("name", "")), "result": RESULT.get(str(t.get("result", "")).upper(), "info"),
                        "summary": desc, "fix": "", "details": incidents(t.get("incidents")), "sk": re.findall(r"\bsk\d+\b", desc),
                        "group": str(t.get("type") or ""), "source": sid})
    out += _hcp_report(f) or _hcp_text(f)
    tool = {"cpm_doctor": 0, "Health check": 1}
    return sorted(out, key=lambda c: (RANK.get(c["result"], 2), tool.get(c["tool"], 2)))


def summary(idx, facts: dict) -> dict:
    f = Finder.from_index(idx)
    return {"rows": rows(f, facts), "checks": checks(f, facts)}
