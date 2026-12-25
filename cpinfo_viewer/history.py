"""Logs history: time series found in an entry's log sections, written at index time to one SQLite file shaped like
a CPView history database (extras/history.cpview.db), so the CPView workspace charts it with no change.

Shape: every table has an integer epoch `Timestamp` column and declared column types; `VALID` holds every sample
time (schema() takes the range from it); `cpview_ref_table` exists and is empty. Converters read sections through
the index (the main upload has no files on disk), with the section banner stripped, and turn machine-local times
into epochs with the machine's time zone.

A converter is fn(lines, ctx, out): lines is an iterator of str without newlines, ctx the zone, the entry date (for
logs that print no year) and the section path, out collects rows per table. CONVERTERS maps a section path (its
`@srcN` suffix for added logs removed) to its converter.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from itertools import chain
from pathlib import Path
from typing import Callable, Iterable, Iterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import hcp, sectionstore

DB_NAME = "history.cpview.db"
LABEL = "Logs history"
PRESETS = Path(__file__).resolve().parent / "history_charts" / "presets.xml"
MON = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
SRC = re.compile(r"@src\d+$")


@dataclass
class Ctx:
    tz: tzinfo
    ref: date               # the entry's date: logs that print no year take it (or the year before)
    path: str = ""
    boot: int | None = None  # when the machine booted (capture time minus uptime): for logs stamped from boot


def year_for(month: int, ref: date) -> int:
    """A log line with no year ('[18 Jan 10:00:00]'): the entry's year, or the year before for a later month."""
    return ref.year if month <= ref.month else ref.year - 1


def _epoch(y: int, mo: int, d: int, h: int, mi: int, s: int, tz: tzinfo) -> int | None:
    try:
        return int(datetime(y, mo, d, h, mi, s, tzinfo=tz).timestamp())
    except ValueError:
        return None


class Out:
    """Rows per table; column types come from the first non-empty value of each column (Timestamp is INTEGER)."""

    def __init__(self):
        self.tables: dict[str, dict] = {}

    def add(self, table: str, row: dict, ident: str | None = None) -> None:
        t = self.tables.setdefault(table, {"cols": {}, "ident": ident, "rows": []})
        for k, v in row.items():
            if k not in t["cols"] and v is not None:
                t["cols"][k] = "INTEGER" if k == "Timestamp" else "REAL" if isinstance(v, (int, float)) else "TEXT"
        t["rows"].append(row)

    def _per_hour(self) -> None:
        ev = self.tables.get("events")
        if not ev:
            return
        n: Counter = Counter()
        for r in ev["rows"]:
            n[(r["Timestamp"] // 3600 * 3600, r["source"])] += r.get("n") or 1
        for (t, src), c in sorted(n.items()):
            self.add("events_per_hour", {"Timestamp": t, "source": src, "n": c}, "source")

    def write(self, path: Path) -> bool:
        """Write the DB (atomically); False, and nothing written, when no table has rows."""
        self._per_hour()
        tables = {k: v for k, v in self.tables.items() if v["rows"]}
        if not tables:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.unlink(missing_ok=True)
        con = sqlite3.connect(tmp)
        try:
            stamps: set[int] = set()
            for name, t in sorted(tables.items()):
                cols = ["Timestamp"] + [c for c in dict.fromkeys(chain.from_iterable(t["rows"])) if c != "Timestamp"]
                decl = ", ".join(f'"{c}" {t["cols"].get(c, "REAL")}' for c in cols)
                con.execute(f'create table "{name}" ({decl})')
                con.executemany(f'insert into "{name}" values ({",".join("?" * len(cols))})',
                                ([r.get(c) for c in cols] for r in sorted(t["rows"], key=lambda r: r["Timestamp"])))
                con.execute(f'create index "ix_{name}" on "{name}"(Timestamp)')
                stamps.update(r["Timestamp"] for r in t["rows"])
            con.execute("create table VALID (Timestamp INTEGER primary key)")
            con.executemany("insert into VALID values (?)", ((s,) for s in sorted(stamps)))
            con.execute("create table cpview_ref_table (seq INTEGER primary key, val TEXT)")
            con.commit()
        finally:
            con.close()
        os.replace(tmp, path)
        return True


def strip_banner(lines: Iterable[str]) -> Iterator[str]:
    """Drop a section's title block: '-----' / name / '-----', then for a command section the blank lines and
    "Issuing '<cmd>' :" that follow it."""
    it = iter(lines)
    first = next(it, None)
    if first is None:
        return
    if not re.fullmatch(r"-{6,}\s*", first):
        yield first
        yield from it
        return
    head = []
    for ln in it:
        head.append(ln)
        if re.fullmatch(r"-{6,}\s*", ln) or len(head) > 4:
            break
    else:
        return
    if not re.fullmatch(r"-{6,}\s*", head[-1]):
        yield from head           # not a banner after all
    lead = True
    for ln in it:
        if lead and (not ln.strip() or ln.startswith("Issuing '")):
            continue
        lead = False
        yield ln


# ---------------------------------------------------------------- sar
SAR_IDENT = {"CPU", "IFACE", "DEV", "INTR", "TTY", "FILESYSTEM", "BUS", "TEMP", "DEVICE", "FAN", "IN"}
SAR_NAMES = {("CPU", "%usr"): "sar_cpu", ("CPU", "%user"): "sar_cpu", ("proc/s",): "sar_proc", ("pswpin/s",): "sar_swap",
             ("tps", "rtps"): "sar_io", ("kbmemfree",): "sar_mem", ("runq-sz",): "sar_load", ("DEV", "tps"): "sar_dev",
             ("IFACE", "rxpck/s"): "sar_net", ("IFACE", "rxerr/s"): "sar_neterr"}
SAR_RENAME = {"user_pct": "usr_pct", "system_pct": "sys_pct"}       # plain sar's names, as sar -A's
SAR_TIME = re.compile(r"^(\d\d):(\d\d):(\d\d)(?:\s+(AM|PM))?\s+(.*)$")
SAR_DAY = re.compile(r"^Linux \S+ \([^)]*\)\s+(\d{4}-\d\d-\d\d|\d\d/\d\d/\d\d)")


def _sar_col(c: str) -> str:
    c = c.strip()
    c = (c[1:] + "_pct" if c.startswith("%") else c).replace("/", "_").replace("-", "_").lower()
    return SAR_RENAME.get(c, c)


def _num(s: str) -> float | None:
    try:
        return float(s)
    except ValueError:
        return None


def sar(lines, ctx: Ctx, out: Out) -> None:
    """sar text: a `Linux …` line starts a day (YYYY-MM-DD or MM/DD/YY; an all-days file has one per day); a header
    row starts a block, a blank line ends it. sar -A restarts the clock for each section, so a day change is only
    counted inside one block (time going back by over an hour)."""
    day = None
    cur = None                # (table, ident column, columns)
    prev = None
    dayoff = 0
    names: dict[tuple, str] = {}
    for ln in lines:
        m = SAR_DAY.match(ln)
        if m:
            d = m.group(1)
            day = datetime.strptime(d, "%Y-%m-%d" if "-" in d else "%m/%d/%y").date()
            cur, prev, dayoff = None, None, 0
            continue
        if not ln.strip():
            cur = None
            continue
        if day is None or ln.startswith("Average:"):
            continue
        m = SAR_TIME.match(ln)
        if not m:
            continue
        hh, mm, ss, ampm, rest = m.groups()
        h = int(hh)
        if ampm:
            h = h % 12 + (12 if ampm == "PM" else 0)
        if "RESTART" in rest:
            cur = None
            continue
        tok = rest.split()
        tod = h * 3600 + int(mm) * 60 + int(ss)
        if tok and all(_num(t) is None for t in tok):          # a header row
            if cur is None:
                prev, dayoff = None, 0
            key = tuple(tok)
            name = names.get(key)
            if name is None:      # unknown sections still get a table, named from their first column
                name = names[key] = SAR_NAMES.get(key[:2]) or SAR_NAMES.get(key[:1]) or "sar_" + _sar_col(key[0]).strip("_")
            ident = tok[0] if tok[0] in SAR_IDENT else None
            cur = (name, _sar_col(ident) if ident else None, [_sar_col(t) for t in tok])
            continue
        if cur is None:
            continue
        name, ident, cols = cur
        if len(tok) != len(cols):
            continue
        if prev is not None and tod < prev - 3600:
            dayoff += 1
        prev = tod
        t = datetime(day.year, day.month, day.day, tzinfo=ctx.tz) + timedelta(days=dayoff, seconds=tod)
        row: dict = {"Timestamp": int(t.timestamp())}
        for c, v in zip(cols, tok):
            row[c] = v if c == ident else _num(v)
        if name == "sar_cpu" and row.get("idle_pct") is not None:
            row["busy_pct"] = round(100 - row["idle_pct"], 2)
        out.add(name, row, ident)


# ---------------------------------------------------------------- Java heap report (cpm.elg, smartview.log, RFL.log)
HEAP = re.compile(r"Memory Report: Total Memory - (\d+) MB; Used - (\d+) MB, Free - (\d+) MB, Heap - (\d+) MB, "
                  r"Non Heap - (\d+) MB, Percent Used - (\d+) %")
D_DMY = re.compile(r"^(\d\d)/(\d\d)/(\d\d) (\d\d):(\d\d):(\d\d)")
D_YMD = re.compile(r"^(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d):(\d\d)")


def java_heap(lines, ctx: Ctx, out: Out) -> None:
    low = ctx.path.lower()
    proc = "cpm" if "cpm" in low else "smartview" if "smartview" in low else "rfl" if "rfl" in low else "java"
    for ln in lines:
        if "Memory Report" not in ln:
            continue
        m = HEAP.search(ln)
        if not m:
            continue
        d = D_DMY.match(ln)
        if d:
            dd, mo, yy, h, mi, s = map(int, d.groups())
            t = _epoch(2000 + yy, mo, dd, h, mi, s, ctx.tz)
        else:
            d = D_YMD.match(ln)
            t = _epoch(*map(int, d.groups()), ctx.tz) if d else None
        if t is None:
            continue
        tot, used, free, heap, non, pct = map(int, m.groups())
        out.add("java_heap", {"Timestamp": t, "process": proc, "total_mb": tot, "used_mb": used, "free_mb": free,
                              "heap_mb": heap, "nonheap_mb": non, "used_pct": pct}, "process")


# ---------------------------------------------------------------- management API calls (api.csv)
def api_csv(lines, ctx: Ctx, out: Out) -> None:
    per: dict[tuple, list] = {}
    for r in csv.reader(lines):
        if len(r) < 8:
            continue
        try:
            t = int(datetime.strptime(f"{r[0]} {r[1]}", "%Y-%m-%d %H:%M:%S %z").timestamp())
            dur = float(r[7])
        except ValueError:
            continue
        failed = 0 if r[6] == "PASSED" else 1
        out.add("api_calls", {"Timestamp": t, "command": r[5], "duration_ms": dur, "failed": failed, "user": r[2],
                              "client_ip": r[3].split()[0] if r[3].split() else ""}, "command")
        c = per.setdefault((t // 60 * 60, r[5]), [0, 0, 0.0])
        c[0] += 1
        c[1] += failed
        c[2] = max(c[2], dur)
    for (t, cmd), (n, f, mx) in sorted(per.items()):
        out.add("api_calls_per_min", {"Timestamp": t, "command": cmd, "calls": n, "failed": f, "max_ms": mx}, "command")


# ---------------------------------------------------------------- events (markers)
ELG = re.compile(r"^\[[^\]]*\]@[^\[]*\[(\d+) (\w{3}) +(\d+):(\d\d):(\d\d)\] (.*)$")
CPWD = [(re.compile(r"(\w+) \(pid=\d+\) did not send keep-alive"), "keep-alive missed"),
        (re.compile(r"Process (\w+) terminated"), "terminated"),
        (re.compile(r"failed on stop (\w+), process has been already terminated"), "already down on stop"),
        (re.compile(r"(?:\] )?(\w+) path \S+, command .* start"), "started")]
FWD = re.compile(r"change (\S+) status to Status (\w+) description: (.*)$")
FAILED_TASK = re.compile(r"/failed_tasks/([^/]+)/[^/]*?_(\d{4})_(\d\d)_(\d\d)_(\d\d)(\d\d)(\d\d)\.t(?:ar\.)?gz$")
LS_CORE = re.compile(r"^[-l][rwxsStT-]{9}\S*\s+\d+\s+\S+\s+\S+\s+\d+\s+(\w{3})\s+(\d+)\s+(\d\d:\d\d|\d{4})\s+(\S*core\S*)$")


def _event(out: Out, t: int, source: str, kind: str, detail: str, n: int = 1) -> None:
    out.add("events", {"Timestamp": t, "source": source, "kind": kind, "detail": detail[:200], "n": n}, "source")


def _spike(out: Out, row: dict) -> None:
    """One spike, once: spike_detective writes the same spike to its CSV and to /var/log/messages."""
    seen = out.__dict__.setdefault("_spikes", set())
    key = (row["Timestamp"], row["process"])
    if key not in seen:
        seen.add(key)
        out.add("spike_events", row, "process")


def events(lines, ctx: Ctx, out: Out) -> None:
    """cpwd.elg (process starts, terminations, missed keep-alives), fwd.elg (log server connection), and core files
    in an `ls -l` of the usermode dump folder."""
    p = ctx.path
    if p.endswith("usermode"):
        for ln in lines:
            m = LS_CORE.match(ln.strip())
            if not m or m.group(1) not in MON:
                continue
            mon, d, when, name = m.groups()
            mo = MON[mon]
            if ":" in when:
                h, mi = map(int, when.split(":"))
                t = _epoch(year_for(mo, ctx.ref), mo, int(d), h, mi, 0, ctx.tz)
            else:
                t = _epoch(int(when), mo, int(d), 0, 0, 0, ctx.tz)
            if t is not None:
                _event(out, t, "core dump", name.split(".")[0], name)
        return
    cpwd = "cpwd" in p
    for ln in lines:
        m = ELG.match(ln)
        if not m:
            continue
        dd, mon, h, mi, s, msg = m.groups()
        mo = MON.get(mon)
        if not mo:
            continue
        t = _epoch(year_for(mo, ctx.ref), mo, int(dd), int(h), int(mi), int(s), ctx.tz)
        if t is None:
            continue
        if cpwd:
            for rx, kind in CPWD:
                e = rx.search(msg)
                if e:
                    _event(out, t, "cpwd " + e.group(1), kind, msg)
                    break
        else:
            e = FWD.search(msg)
            if e:
                _event(out, t, "fwd log server " + e.group(1), e.group(3).strip(), msg)


def path_events(path: str, ctx: Ctx, out: Out) -> None:
    """Events read from a section's path alone: a failed task's log archive (its time is in the name)."""
    m = FAILED_TASK.search(path)
    if m:
        cat, *p = m.groups()
        t = _epoch(*map(int, p), ctx.tz)
        if t is not None:
            _event(out, t, "failed task", cat, path.rsplit("/", 1)[-1])


# ---------------------------------------------------------------- collector: spike detective, health check report
def spikes(lines, ctx: Ctx, out: Out) -> None:
    """spike_detective.csv (Maestro: spike_detective.csv_cpdiag): one row per CPU or thread spike."""
    for r in csv.DictReader(lines):
        try:
            row = {"Timestamp": int(float(r["spike_start_time"])), "process": r.get("thread_name") or "(none)",
                   "duration_sec": float(r["spike_duration_sec"]), "avg_cpu": float(r["average_cpu_usage"]),
                   "peak_cpu": float(r["initial_cpu_usage"]), "kind": r.get("spike_type") or "",
                   "core_or_thread": r.get("cpu_core_or_thread_id") or "", "top_funcs": (r.get("perf_top_funcs") or "")[:400]}
        except (KeyError, ValueError, TypeError):
            continue
        _spike(out, row)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def hcp_charts(lines, ctx: Ctx, out: Out) -> None:
    """The health check report's results/sample.js (`var dynamicContentDict = {...}`): per chart, one table
    hcp_<product>_<section> with a row per trace point. A trace's first timestamp is a local date string and its
    first label a value; every later one is a delta added to the previous point (series run backwards in time).
    Boot time profiling is not a time series (x is elapsed seconds) and is left out. The report's timeline items
    become events."""
    d = hcp.parse("\n".join(lines))
    if d is None:
        return
    for mem in d.get("members") or []:
        for pk, p in ((mem.get("charts") or {}).get("products") or {}).items():
            for sk, sec in (p.get("sections") or {}).items():
                for c in (sec.get("charts") or {}).values():
                    if "boot time" in (c.get("name") or "").lower():
                        continue
                    table = "hcp_" + _slug(f"{pk}_{sk}")
                    for tn, tr in (c.get("traces") or {}).items():
                        stamps, vals = tr.get("timestamps") or [], tr.get("labels") or []
                        if not stamps or not isinstance(stamps[0], str) or len(vals) != len(stamps):
                            continue
                        try:
                            t = datetime.strptime(" ".join(stamps[0].split()), "%a %b %d %H:%M:%S %Y").replace(tzinfo=ctx.tz).timestamp()
                            v = float(vals[0])
                            for i in range(len(stamps)):
                                if i:
                                    t += float(stamps[i])
                                    v += float(vals[i])
                                out.add(table, {"Timestamp": int(t), "trace": str(tn), "value": round(v, 3)}, "trace")
                        except (TypeError, ValueError):
                            continue
        for it in (mem.get("wts") or {}).get("items") or []:
            try:
                t = datetime.strptime(" ".join(str(it["start"]).split()), "%b %d %H:%M:%S %Y").replace(tzinfo=ctx.tz)
            except (KeyError, ValueError):
                continue
            _event(out, int(t.timestamp()), "hcp", str(it.get("content", "")), str(it.get("title", "")))


# ---------------------------------------------------------------- syslog, policy installs, failovers, postgres, dmesg
SYSLOG_GAIA = re.compile(r"^(\w{3}) +(\d+) (\d\d):(\d\d):(\d\d)(?: (\d{4}))? \S+ ([^:\[]+?)(?:\[\d+\])?: ?(.*)$")
SYSLOG_SPARK = re.compile(r"^(\d{4}) (\w{3}) +(\d+) (\d\d):(\d\d):(\d\d) \S+ \w+\.\w+ ([^:]+): +(.*)$")
REPEATED = re.compile(r"message repeated (\d+) times: \[ ?(.*)\]$")
NOISE = re.compile(r"SATA link (up|down)|login_notifier_server|fwha_get_machine_list_ex_do failed|"
                   r"Configuration changed from|Write protecting the kernel|ntpdate\[\d+\]: step time server")
CLUS = r"CLUS-\d+-[\w-]+: "
SYSLOG_EVENTS = [  # kind, pattern on the message, detail from the groups; first match wins
    ("cluster state", re.compile(CLUS + r"State (?:change|remains): (.*?) \| Reason: (.*)"), lambda m: f"{m[1]} · {m[2]}"),
    ("cluster policy", re.compile(CLUS + r"Cluster policy installation (started|finished|completed|failed)(.*)"), lambda m: (m[1] + m[2]).strip()),
    ("link down", re.compile(r"(\S+?):? (?:NIC )?[Ll]ink is (?:now )?[Dd]own"), lambda m: m[1]),
    ("link up", re.compile(r"(\S+?):? (?:NIC )?[Ll]ink is (?:now )?[Uu]p"), lambda m: m[1]),
    ("hung task", re.compile(r"task (\S+?):\d+ blocked for more than (\d+) seconds"), lambda m: f"{m[1]} ({m[2]} s)"),
    ("segfault", re.compile(r"segfault at .* in (\S+)"), lambda m: m[1]),
    ("out of memory", re.compile(r"Out of memory|oom-killer|Killed process \d+ \((\S+)\)"), lambda m: m[0]),
    ("fs error", re.compile(r"I/O error|EXT\d-fs error|XFS .*(?:error|corrupt)|Remounting filesystem read-only"), lambda m: m[0]),
    ("ntp", re.compile(r"clock_step|time reset|no server suitable|Peer \S+ is unreachable|invalid host address"), lambda m: m[0]),
    ("auth failure", re.compile(r"Failed password|auth failed|login denied|authentication failure"), lambda m: m[0]),
]
SPIKE_LINE = re.compile(r"spike info: type: (\w+), cpu core: (\d+), top consumer: (\S+), start time: (\d\d)/(\d\d)/(\d\d) "
                        r"(\d\d):(\d\d):(\d\d), spike duration \(sec\): (\d+), initial cpu usage: (\d+), average cpu usage: (\d+)")


def _syslog_event(msg: str, prog: str, t: int, n: int, source: str, out: Out, prefix: str = "") -> None:
    for kind, rx, detail in SYSLOG_EVENTS:
        m = rx.search(msg)
        if m:
            _event(out, t, source, kind, prefix + (detail(m) or msg), n)
            return


def messages(lines, ctx: Ctx, out: Out) -> None:
    """/var/log/messages*: Gaia (R82 prints the year after the time; older ones none) and Spark layouts. Cluster
    states and policy installs, links, hung tasks, segfaults, OOM, file system errors, NTP and failed logins become
    events (a "message repeated N times" counts N); spike_detective's lines become spikes. Configuration daemons'
    chatter and other known noise are skipped."""
    for ln in lines:
        m = SYSLOG_GAIA.match(ln)
        if m:
            mon, d, hh, mi, ss, y, prog, msg = m.groups()
            mo = MON.get(mon)
            if not mo:
                continue
            y = int(y) if y else year_for(mo, ctx.ref)
        else:
            m = SYSLOG_SPARK.match(ln)
            if not m:
                continue
            y, mon, d, hh, mi, ss, prog, msg = m.groups()
            mo = MON.get(mon)
            if not mo:
                continue
            y = int(y)
        n, r = 1, REPEATED.search(msg)
        if r:
            n, msg = int(r.group(1)), r.group(2)
        if NOISE.search(msg) or NOISE.search(ln):
            continue
        t = _epoch(int(y), mo, int(d), int(hh), int(mi), int(ss), ctx.tz)
        if t is None:
            continue
        s = SPIKE_LINE.search(msg)
        if s:
            g = s.groups()
            st = _epoch(2000 + int(g[5]), int(g[4]), int(g[3]), int(g[6]), int(g[7]), int(g[8]), ctx.tz)
            _spike(out, {"Timestamp": st or t, "process": g[2], "duration_sec": float(g[9]), "avg_cpu": float(g[11]),
                         "peak_cpu": float(g[10]), "kind": g[0], "core_or_thread": g[1], "top_funcs": ""})
            continue
        _syslog_event(msg, prog.strip(), t, n, "messages", out)


INSTALL_TS = re.compile(r"^(\d\d)/(\d\d)/(\d\d) (\d\d):(\d\d):(\d\d),\d+ ")
INSTALL_START = re.compile(r"Starting policy installation for domain '([^']*)'.*by administrator '([^']*)'")
INSTALL_DONE = re.compile(r"Completed policy installation\s*$|Completed asynchronous policy installation task")
INSTALL_OK = re.compile(r"(?:Security Gateway|Threat Prevention|QoS|Desktop Security) [Pp]olicy installed successfully on (\S+?)(?:\.\.\.)?(?:&\S*)?$")
INSTALL_THREW = re.compile(r" ERROR .*Throwing exception (?:[\w.$]+\.)?(\w+(?:Exception|Error)): ?(.*)$")
INSTALL_BAD = re.compile(r"(?:Security Gateway|Threat Prevention|QoS) [Pp]olicy installation failed for (?:Security Gateway |the cluster )?(\S+)")
INSTALL_WHY = re.compile(r"Installation failed\. Reason: (.*?)(?:&\w+)?\s*$")
INSTALL_PERF = re.compile(r"PERF_MSG_IDENTIFY#*\**\s*(\{.*\})")


def install_mgmt(lines, ctx: Ctx, out: Out) -> None:
    """install_policy.elg (management): an install from "Starting policy installation" to the next "Completed",
    with the targets and failure reason from the untimed compiler / loader lines between, and the phase timings
    (PERF_MSG_IDENTIFY JSON). Installs log from several threads, so a start pairs with the next end in file
    order; a start with no end is kept ("no end logged"). One row per install in policy_installs; failed and
    unfinished installs are also events."""
    cur, last = None, None

    def flush(c: dict, end: int | None) -> None:
        row = {"Timestamp": c["t"], "domain": c["domain"], "admin": c["admin"],
               "duration_s": float(end - c["t"]) if end is not None else None, "ok": c["ok"], "failed": c["failed"],
               "targets": ", ".join(c["targets"]), "reason": c["reason"] or ("" if end is not None else "no end logged")}
        row.update({f"{k}_s": round(v, 3) for k, v in c["phases"].items()})
        out.add("policy_installs", row, "domain")
        if end is None:
            _event(out, c["t"], "policy", "install, no end logged", f'{c["domain"]} by {c["admin"]}')
        elif c["failed"] or c["threw"]:
            _event(out, c["t"], "policy", "install failed", f'{c["domain"]} by {c["admin"]}: {c["reason"] or row["targets"]}')

    for ln in lines:
        m = INSTALL_TS.match(ln)
        if m:
            d, mo, y, hh, mi, ss = map(int, m.groups())
            last = _epoch(2000 + y, mo, d, hh, mi, ss, ctx.tz)
        s = INSTALL_START.search(ln)
        if s and last is not None:
            if cur:
                flush(cur, None)
            cur = {"t": last, "domain": s.group(1), "admin": s.group(2), "ok": 0, "failed": 0, "targets": [],
                   "reason": "", "threw": False, "phases": Counter()}
            continue
        if cur is None:
            continue
        if INSTALL_DONE.search(ln) and last is not None:
            flush(cur, last)
            cur = None
            continue
        if (g := INSTALL_OK.search(ln)):
            cur["ok"] += 1
            cur["targets"].append(g.group(1))
        elif (g := INSTALL_BAD.search(ln)):
            cur["failed"] += 1
            cur["targets"].append("!" + g.group(1))
        elif (g := INSTALL_WHY.search(ln)) and not cur["reason"]:
            cur["reason"] = g.group(1)[:160]
        elif (g := INSTALL_THREW.search(ln)):
            cur["threw"] = True
            cur["reason"] = cur["reason"] or f"{g.group(1)}: {g.group(2)}"[:160]
        if (g := INSTALL_PERF.search(ln)):
            try:
                for x in json.loads(g.group(1)).get("duration_data", []):
                    phase = str(x["name"]).split("#")[0].removeprefix("duration_of_")
                    cur["phases"][re.sub(r"\W+", "_", phase)] += float(x["duration"])
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
    if cur:
        flush(cur, None)


INSTALL_GW_TIME = re.compile(r"^Installation time: \w{3} (\w{3}) +(\d+) (\d\d):(\d\d):(\d\d) (\d{4})")
INSTALL_GW_BLADE = re.compile(r"install_policy_history_?([^/]*?)\.elg")


def install_gw(lines, ctx: Ctx, out: Out) -> None:
    """install_policy_history_<blade>.elg (gateway): blocks of Installation time / result / Policy directory /
    Full command, one event per fetch (kind = the result)."""
    m = INSTALL_GW_BLADE.search(ctx.path)
    blade = (m.group(1) if m else "") or "policy"
    t, res = None, None

    def flush(cmd: str = "") -> None:
        if t is not None and res:
            _event(out, t, "policy fetch", res, f"{blade}: {cmd}".rstrip(": "))

    for ln in lines:
        m = INSTALL_GW_TIME.match(ln)
        if m:
            flush()
            mon, d, hh, mi, ss, y = m.groups()
            t, res = _epoch(int(y), MON.get(mon, 0), int(d), int(hh), int(mi), int(ss), ctx.tz), None
        elif ln.startswith("Installation result:"):
            res = ln.split(":", 1)[1].strip()
        elif ln.startswith("Full command:") and res:
            flush(ln.split(":", 1)[1].strip())
            t, res = None, None
    flush()


FAILOVER = re.compile(r"^\s*\d+\s+\w{3} (\w{3}) +(\d+) (\d\d):(\d\d):(\d\d) (\d{4})\s+(Member \S+ -> Member \S+)\s+\d+\s+(.*?)\s*$")
SP_STATE = re.compile(r"^\w{3} (\w{3}) +(\d+) (\d\d):(\d\d):(\d\d) (\d{4}): (VS_\d+) : (.+?)\s+changed from\s+(\S+) --> "
                      r"(\S+?)\.?(?:\s+Reason: (.*?))?\.?\s*$")


def failovers(lines, ctx: Ctx, out: Out) -> None:
    """cphaprob -h show_failover (since the last reboot or reset) and Maestro's sp_failover_data (member, site and
    SMO state changes) as events."""
    for ln in lines:
        m = FAILOVER.match(ln)
        if m:
            mon, d, hh, mi, ss, y, tr, why = m.groups()
            t = _epoch(int(y), MON.get(mon, 0), int(d), int(hh), int(mi), int(ss), ctx.tz)
            if t is not None:
                _event(out, t, "failover", "failover", f"{tr} · {why}")
            continue
        m = SP_STATE.match(ln)
        if m:
            mon, d, hh, mi, ss, y, vs, who, a, b, why = m.groups()
            t = _epoch(int(y), MON.get(mon, 0), int(d), int(hh), int(mi), int(ss), ctx.tz)
            if t is not None:
                _event(out, t, "failover", "state change", f"{vs} {who.strip()}: {a} -> {b}" + (f" · {why}" if why else ""))


PG_LINE = re.compile(r"^(\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d)\.\d+ (\S+) .*?\b(LOG|ERROR|FATAL|PANIC|WARNING):\s+(.*)$")
PG_SLOW = re.compile(r"^duration: ([\d.]+) ms\s+(.*)")
PG_CKPT = re.compile(r"^checkpoint complete: .*total=([\d.]+) s")
PG_EVENTS = [("checkpoints too frequent", re.compile(r"^checkpoints are occurring too frequently")),
             ("deadlock", re.compile(r"deadlock detected")),
             ("restart", re.compile(r"database system is ready|database system was shut down|database system is shut down|received fast shutdown"))]


def _pg_zone(abbr: str, wall: datetime, machine: tzinfo) -> tzinfo:
    """postgres logs in its own log_timezone: UTC / GMT as such. Any other abbreviation is read in the machine's zone:
    either it is one of that zone's names (IST / IDT), or it is ambiguous (IST is Israel, India and Ireland) and the
    machine's zone is the best guess."""
    if abbr in ("UTC", "GMT"):
        return timezone.utc
    return machine


def _template(msg: str) -> str:
    return re.sub(r"\d+", "N", re.sub(r'"[^"]*"', '"…"', msg))[:160]


def postgres(lines, ctx: Ctx, out: Out) -> None:
    """postgres.elg: slow statements (pg_slow, ms), checkpoint times (pg_checkpoint, s), and as events the
    restarts, deadlocks, too-frequent checkpoints and ERROR / FATAL / PANIC lines, the last counted per hour and
    message template (one repeating error can be most of the file)."""
    per_hour: Counter = Counter()
    for ln in lines:
        m = PG_LINE.match(ln)
        if not m:
            continue
        y, mo, d, hh, mi, ss, abbr, level, msg = m.groups()
        wall = datetime(int(y), int(mo), int(d), int(hh), int(mi), int(ss))
        t = int(wall.replace(tzinfo=_pg_zone(abbr, wall, ctx.tz)).timestamp())
        if level == "LOG":
            if (g := PG_SLOW.match(msg)):
                out.add("pg_slow", {"Timestamp": t, "ms": float(g.group(1)), "statement": g.group(2)[:300]})
            elif (g := PG_CKPT.match(msg)):
                out.add("pg_checkpoint", {"Timestamp": t, "total_s": float(g.group(1))})
            else:
                kind = next((k for k, rx in PG_EVENTS if rx.search(msg)), None)
                if kind:
                    _event(out, t, "postgres", kind, msg)
        elif level in ("ERROR", "FATAL", "PANIC"):
            kind = next((k for k, rx in PG_EVENTS if rx.search(msg)), None)
            if kind:
                _event(out, t, "postgres", kind, msg)
            else:
                per_hour[(t // 3600 * 3600, level.lower(), _template(msg))] += 1
        elif (kind := next((k for k, rx in PG_EVENTS if rx.search(msg)), None)):
            _event(out, t, "postgres", kind, msg)
    for (t, kind, tmpl), n in sorted(per_hour.items()):
        _event(out, t, "postgres", kind, tmpl, n)


DMESG = re.compile(r"^\[\s*(\d+)\.\d+\]\s*(.*)$")
UPTIME = re.compile(r"up\s+(?:(\d+)\s+days?,\s*)?(?:(\d+):(\d\d)|(\d+)\s+min)")


def boot_time(captured_at: datetime | None, uptime: str, tz: tzinfo) -> int | None:
    """When the machine booted: the capture time minus its uptime ("up 102 days, 21:41", "up 24 min")."""
    m = UPTIME.search(uptime or "")
    if not captured_at or not m:
        return None
    days, h, mi, mins = m.groups()
    up = int(days or 0) * 86400 + (int(h) * 3600 + int(mi) * 60 if h else int(mins or 0) * 60)
    return int(captured_at.replace(tzinfo=tz).timestamp()) - up


def dmesg(lines, ctx: Ctx, out: Out) -> None:
    """Spark's "Dmesg output" (its messages has no kernel lines, so this is where its ClusterXL events are):
    stamps are seconds since boot, so times are boot + seconds and drift a little ("about" in the detail)."""
    if ctx.boot is None:
        return
    for ln in lines:
        m = DMESG.match(ln)
        if m:
            _syslog_event(m.group(2), "kernel", ctx.boot + int(m.group(1)), 1, "dmesg", out, "about: ")


FWM_BLOCKED = re.compile(r"\[(\d{1,2}) (\w{3}) (\d\d):(\d\d):(\d\d)\].*cp_timed_blocker_handler: A handler \S+ blocked for (\d+) seconds")


def fwm_blocked(lines, ctx: Ctx, out: Out) -> None:
    """fwm.elg: "A handler [...] blocked for N seconds", when the management daemon stalled."""
    for ln in lines:
        m = FWM_BLOCKED.search(ln)
        if m:
            d, mon, hh, mi, ss, secs = m.groups()
            mo = MON.get(mon)
            t = _epoch(year_for(mo, ctx.ref), mo, int(d), int(hh), int(mi), int(ss), ctx.tz) if mo else None
            if t is not None:
                _event(out, t, "fwm", "blocked handler", f"{secs} s")


# ---------------------------------------------------------------- SmartEvent / log server / management logs
ISO_LINE = re.compile(r"^(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d):(\d\d)[,.]\d+\s+(\w+)\s+(.*)$")
SOLR_REQ = re.compile(r"\[(\w+?)(?:_\d+)?\]\s+webapp=\S+\s+path=(\S+).*?\bstatus=(\d+)\s+QTime=(\d+)")
SOLR_EVENTS = [("solr start", re.compile(r"SolrDispatchFilter\.init|Logging initialized")),
               ("core load", re.compile(r"Loading core|CoreContainer\.load"))]
DOMAIN = re.compile(r"/customers/([^/]+)/")


def _iso(m: re.Match, tz: tzinfo) -> int | None:
    y, mo, d, hh, mi, ss = (int(x) for x in m.groups()[:6])
    return _epoch(y, mo, d, hh, mi, ss, tz)


def _domain(path: str) -> str:
    """'<domain> ' for a log under an MDS domain's folder, else ''."""
    m = DOMAIN.search(path)
    return m.group(1) + " " if m else ""


def solr(lines, ctx: Ctx, out: Out) -> None:
    """solr.log: requests per minute per core and handler (solr_requests: count, average and highest QTime ms,
    errors = status not 0), and as events Solr starts, core loads and ERROR lines (per minute and template)."""
    req: dict[tuple[int, str], list] = {}
    errs: Counter = Counter()
    for ln in lines:
        m = ISO_LINE.match(ln)
        if not m or (t := _iso(m, ctx.tz)) is None:
            continue
        level, rest = m.group(7), m.group(8)
        minute = t // 60 * 60
        if (r := SOLR_REQ.search(rest)):
            a = req.setdefault((minute, f"{r.group(1)} {r.group(2)}"), [0, 0, 0, 0])
            q = int(r.group(4))
            a[0] += 1; a[1] += q; a[2] = max(a[2], q); a[3] += r.group(3) != "0"
        elif level == "ERROR":
            msg = rest.split(" - ", 1)[-1]
            errs[(minute, _template(msg))] += 1
        else:
            kind = next((k for k, rx in SOLR_EVENTS if rx.search(rest)), None)
            if kind:
                _event(out, t, "solr", kind, rest.split(" - ", 1)[-1])
    for (t, series), (n, qsum, qmax, bad) in sorted(req.items()):
        out.add("solr_requests", {"Timestamp": t, "series": series, "count": n, "qtime_avg": round(qsum / n, 1),
                                  "qtime_max": qmax, "errors": bad}, "series")
    for (t, tmpl), n in sorted(errs.items()):
        _event(out, t, "solr", "solr error", tmpl, n)


def _int(s: str | None) -> int | None:
    try:
        return int(float(s)) if s not in (None, "") else None
    except ValueError:
        return None


def journal(lines, ctx: Ctx, out: Out) -> None:
    """journal.csv (the log server's query journal): one rfl_queries row per Response, with its client and the
    total, response, RFL and Solr times (ms) and the result count."""
    rows = csv.reader(lines)
    head = next(rows, None)
    if not head:
        return
    col = {c.strip(): i for i, c in enumerate(head)}
    def get(r, name):
        i = col.get(name)
        return r[i] if i is not None and i < len(r) else None
    for r in rows:
        if get(r, "Type") != "Response" or not (m := re.match(r"(\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d)", get(r, "Time") or "")):
            continue
        t = _epoch(*(int(x) for x in m.groups()), ctx.tz)
        if t is None:
            continue
        out.add("rfl_queries", {"Timestamp": t, "client": get(r, "Client") or "", "total_ms": _int(get(r, "Total Time (ms)")),
                                "response_ms": _int(get(r, "Response Time (ms)")), "rfl_ms": _int(get(r, "RFL Total Time (ms)")),
                                "solr_ms": _int(get(r, "Solr Total Time (ms)")), "results": _int(get(r, "Solr Results Number"))},
                "client")


SQL_DURATION = re.compile(r"SQL Query duration: (\d+) ms")


def smartview_sql(lines, ctx: Ctx, out: Out) -> None:
    """smartview-service.log: SQL queries per minute (smartview_sql: count, average and highest ms)."""
    per: dict[int, list] = {}
    for ln in lines:
        m = ISO_LINE.match(ln)
        if not m or not (d := SQL_DURATION.search(m.group(8))) or (t := _iso(m, ctx.tz)) is None:
            continue
        a = per.setdefault(t // 60 * 60, [0, 0, 0])
        ms = int(d.group(1))
        a[0] += 1; a[1] += ms; a[2] = max(a[2], ms)
    for t, (n, s, mx) in sorted(per.items()):
        out.add("smartview_sql", {"Timestamp": t, "count": n, "ms_avg": round(s / n, 1), "ms_max": mx})


RFL_KINDS = [("solr shard unreachable", re.compile(r"ping failed for server.*?IP Address: \[([^\]]*)\]")),
             ("sic cert invalid", re.compile(r"certificate", re.I)),
             ("log server request failed", re.compile(r"Error while handling request(?: to \[([^\]]*)\])?"))]


def rfl_errors(lines, ctx: Ctx, out: Out) -> None:
    """RFL.log ERROR lines as events, counted per minute: an unreachable Solr shard (its IP), an invalid
    certificate, a failed request to a log server; any other ERROR per minute and message template."""
    n: Counter = Counter()
    for ln in lines:
        m = ISO_LINE.match(ln)
        if not m or m.group(7) != "ERROR" or (t := _iso(m, ctx.tz)) is None:
            continue
        msg = m.group(8).split(" - ", 1)[-1]
        for kind, rx in RFL_KINDS:
            if (k := rx.search(msg)):
                n[(t // 60 * 60, kind, (k.group(1) or "") if k.groups() else "")] += 1
                break
        else:
            n[(t // 60 * 60, "rfl error", _template(msg))] += 1
    for (t, kind, detail), c in sorted(n.items()):
        _event(out, t, "rfl", kind, detail, c)


def se_blocked(lines, ctx: Ctx, out: Out) -> None:
    """cpsead.elg / cpsemd.elg: "A handler [...] blocked for N seconds" (the SmartEvent daemons stalled), per
    minute with the longest stall."""
    src = "cpsemd" if "cpsemd" in ctx.path else "cpsead"
    per: dict[int, list] = {}
    for ln in lines:
        m = FWM_BLOCKED.search(ln)
        if not m:
            continue
        d, mon, hh, mi, ss, secs = m.groups()
        mo = MON.get(mon)
        t = _epoch(year_for(mo, ctx.ref), mo, int(d), int(hh), int(mi), int(ss), ctx.tz) if mo else None
        if t is not None:
            a = per.setdefault(t // 60 * 60, [0, 0])
            a[0] += 1; a[1] = max(a[1], int(secs))
    for t, (c, mx) in sorted(per.items()):
        _event(out, t, src, "blocked handler", f"max {mx} s", c)


ELG_STAMP = r"\[(\d{1,2}) (\w{3})\s+(\d{1,2}):(\d\d):(\d\d)\]"
READ_RATE = re.compile(ELG_STAMP + r" Files read rate \[([^\]]+)\] : Current=(\d+) Avg=(\d+)")
EXPORT_RATE = re.compile(ELG_STAMP + r" refreshCpViewData::.*?Exporter: ([^,]+), .*?Rate: (\d+) logs/sec, Size: (\d+) bytes/sec"
                         r"(?:, Logs in this interval: (\d+))?")


def indexer_rates(lines, ctx: Ctx, out: Out) -> None:
    """log_indexer.elg: the indexer's file read rate per log type (indexer_rate: current, average), and Log
    Exporter targets' rates (exporter_rate: logs/s, bytes/s), the last value of each minute. Under an MDS
    domain, the names start with the domain."""
    dom = _domain(ctx.path)
    last: dict[tuple[str, int, str], dict] = {}
    for ln in lines:
        m = READ_RATE.search(ln) or EXPORT_RATE.search(ln)
        if not m:
            continue
        d, mon, hh, mi, ss = m.groups()[:5]
        mo = MON.get(mon)
        t = _epoch(year_for(mo, ctx.ref), mo, int(d), int(hh), int(mi), 0, ctx.tz) if mo else None
        if t is None:
            continue
        if m.re is READ_RATE:
            last[("indexer_rate", t, dom + m.group(6))] = {"current": int(m.group(7)), "avg": int(m.group(8))}
        else:
            last[("exporter_rate", t, dom + m.group(6).strip())] = {"logs_s": int(m.group(7)), "bytes_s": int(m.group(8)),
                                                                     "logs_interval": int(m.group(9)) if m.group(9) else None}
    for (table, t, name), v in sorted(last.items()):
        ident = "log" if table == "indexer_rate" else "exporter"
        out.add(table, {"Timestamp": t, ident: name, **v}, ident)


def rad_flows(lines, ctx: Ctx, out: Out) -> None:
    """rad_flows.csv (the Resource Advisor daemon's cloud lookups): one row per flow, with its service, whether
    it failed, its duration, the curl time and retries, and the flows active then."""
    rows = csv.DictReader(lines)
    for r in rows:
        stamp = (r.get("timestamp") or "").split(":", 1)[0]
        if not stamp.isdigit():
            continue
        def f(k):
            try:
                return float(r.get(k) or "")
            except ValueError:
                return None
        out.add("rad_flows", {"Timestamp": int(stamp), "service": r.get("service") or "",
                              "error": int((r.get("flow_status") or "") != "Success"), "duration_s": f("flow_duration"),
                              "curl_s": f("curl_total_time"), "retries": _int(r.get("curl_nretries")),
                              "active": _int(r.get("active_flows")), "error_msg": (r.get("error_msg") or "")[:200]},
                "service")


TX_LINE = re.compile(r"^(\d\d)/(\d\d)/(\d{4}) (\d\d):(\d\d):(\d\d),\d+ (\S+) (.*)$")
TX_LOCK = re.compile(r"Lock was acquired while transaction was active\. method:(\S+)")


def tx_locks(lines, ctx: Ctx, out: Out) -> None:
    """incorrect-tx-locks.elg / inactive-tx.elg: management transaction warnings per hour, the locks by method
    (most are one method repeating), the transactions that never touched the database as one count."""
    n: Counter = Counter()
    for ln in lines:
        m = TX_LINE.match(ln)
        if not m:
            continue
        d, mo, y, hh, mi, ss, abbr, msg = m.groups()
        try:
            wall = datetime(int(y), int(mo), int(d), int(hh), int(mi), int(ss))
        except ValueError:
            continue
        t = int(wall.replace(tzinfo=_pg_zone(abbr, wall, ctx.tz)).timestamp())
        if (k := TX_LOCK.search(msg)):
            n[(t // 3600 * 3600, "lock in transaction", k.group(1))] += 1
        elif "Transaction ended with no actual database access" in msg:
            n[(t // 3600 * 3600, "transaction without database access", "")] += 1
    for (t, kind, detail), c in sorted(n.items()):
        _event(out, t, "transactions", kind, detail, c)


CONVERTERS: list[tuple[re.Pattern, Callable]] = [
    (re.compile(r"(^|/)sar\d\d$|sar_all_days_.*\.txt$|^sar$"), sar),
    (re.compile(r"/fw1/log/api\.csv(\.\d+)?$|(^|/)api\.csv(\.\d+)?$"), api_csv),
    (re.compile(r"(^|/)(cpm\.elg|smartview\.log|RFL\.log)(\.\d+| \(debug [^)]*\))?$", re.I), java_heap),
    (re.compile(r"(^|/)(cpwd|fwd)\.elg(\.\d+| \(debug [^)]*\))?$|(^|/)usermode$"), events),
    (re.compile(r"(^|/)spike_detective\.csv[^/]*$"), spikes),
    (re.compile(r"/hcp_report_[^/]*\.d/results/sample\.js$|(^|/)results/sample\.js$"), hcp_charts),
    (re.compile(r"(^|/)var/log/messages(\.\d+)?$"), messages),
    (re.compile(r"(^|/)install_policy\.elg(\.\d+| \(debug [^)]*\))?$"), install_mgmt),
    (re.compile(r"(^|/)install_policy_history[^/]*\.elg$"), install_gw),
    (re.compile(r"show_failover\)?$|(^|/)sp_failover_data$"), failovers),
    (re.compile(r"(^|/)postgres\.elg(\.\d+| \(debug [^)]*\))?$"), postgres),
    (re.compile(r"^Dmesg output$"), dmesg),
    (re.compile(r"(^|/)fwm\.elg(\.\d+| \(debug [^)]*\))?$"), fwm_blocked),
    (re.compile(r"(^|/)solr\.log(\.\d+)?$"), solr),
    (re.compile(r"(^|/)journal\.csv(\.\d+)?$"), journal),
    (re.compile(r"(^|/)smartview-service\.log(\.\d+)?$"), smartview_sql),
    (re.compile(r"(^|/)RFL\.log(\.\d+| \(debug [^)]*\))?$"), rfl_errors),
    (re.compile(r"(^|/)cpse(ad|md)\.elg(\.\d+)?$"), se_blocked),
    (re.compile(r"(^|/)log_indexer\.elg(\.\d+)?$"), indexer_rates),
    (re.compile(r"(^|/)rad_flows\.csv(\.\d+)?$"), rad_flows),
    (re.compile(r"(^|/)(incorrect-tx-locks|inactive-tx)\.elg(\.\d+)?$"), tx_locks),
]
SGM = re.compile(r"/cpdata_collector_sp/(SGM_\d+_\d+)/")


def db_name(sgm: str = "") -> str:
    return f"history_{sgm}.cpview.db" if sgm else DB_NAME


def is_history(name: str) -> bool:
    return name == DB_NAME or bool(re.fullmatch(r"history_SGM_\d+_\d+\.cpview\.db", name))


# ---------------------------------------------------------------- the machine's time zone
def tz_for(name: str) -> tzinfo:
    """A zone name as machine_zone gives it (Area/City, Etc/GMT-3, UTC+05:30) as a tzinfo; UTC when unknown."""
    m = re.fullmatch(r"UTC([+-])(\d\d):(\d\d)", name or "")
    if m:
        off = timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
        return timezone(off if m.group(1) == "+" else -off)
    try:
        return ZoneInfo(name) if name else timezone.utc
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return timezone.utc


def machine_zone(read: Callable[[str], str | None], date_text: str = "") -> tuple[str, str]:
    """The machine's time zone and where it was read, first found wins: Gaia's Show Configuration
    (`set timezone Area / City`), /etc/sysconfig/clock, a collector's config/active, then the offset in the
    `date` output (`GMT+0300`, a fixed offset: Etc/GMT-3, the sign reversed in Etc names). ("UTC", "") when none."""
    t = read("Show Configuration") or ""
    m = re.search(r"^set timezone (.+?)\s*$", t, re.M)
    if m:
        return re.sub(r"\s*/\s*", "/", m.group(1)), "Show Configuration"
    m = re.search(r'^ZONE="?(?:/usr/share/zoneinfo/)?([^"\s]+)"?', read("/etc/sysconfig/clock") or "", re.M)
    if m:
        return m.group(1), "/etc/sysconfig/clock"
    m = re.search(r"^timezone (\S+)\s*$", read("config/active") or "", re.M)
    if m:
        return m.group(1), "config/active"
    m = re.search(r"GMT([+-])(\d\d):?(\d\d)", date_text or "")
    if m:
        sign, hh, mm = m.group(1), int(m.group(2)), m.group(3)
        if mm == "00":
            return ("Etc/GMT" + ("-" if sign == "+" else "+") + str(hh)) if hh else "UTC", "date offset"
        return f"UTC{sign}{hh:02d}:{mm}", "date offset"
    return "UTC", ""


# ---------------------------------------------------------------- the step in the index job
def _lines(idx, s) -> Iterator[str]:
    for b in sectionstore.iter_lines(idx.src, s.start, s.end):
        yield b.rstrip(b"\r\n").decode("utf-8", "replace")


def zone_of(idx, facts: dict) -> tuple[str, str]:
    by_name: dict[str, object] = {}
    for s in idx.sections():
        by_name.setdefault(SRC.sub("", s.name), s)

    def read(name: str) -> str | None:
        s = by_name.get(name) or next((v for k, v in by_name.items() if k.endswith("/" + name)), None)
        return "\n".join(strip_banner(_lines(idx, s))) if s is not None else None
    return machine_zone(read, facts.get("Date", ""))


def _merge(out: Out, part: Out, seen: Counter) -> None:
    """Add one section's rows to out. The same log can come twice (in the cpinfo and again in an added archive, or a
    later collection that holds the earlier lines too): a row is added only as many times as one copy holds it more
    than the copies before, so the copy is not counted twice and lines repeated inside a file still are."""
    mine: Counter = Counter()
    for name, t in part.tables.items():
        for r in t["rows"]:
            k = (name, tuple(sorted(r.items())))
            mine[k] += 1
            if mine[k] > seen[k]:
                seen[k] += 1
                if name == "spike_events":
                    _spike(out, r)
                else:
                    out.add(name, r, t["ident"])


def build(idx, extras_dir: Path, facts: dict, progress: Callable[[float], None] | None = None) -> list[str]:
    """Run every converter over the entry's sections (through idx) and write extras_dir/DB_NAME, or for a Maestro
    collector one history_SGM_<site>_<member>.cpview.db per SGM (series take one identifier column, so a member
    column would not chart per core). Returns the names written; old ones not written again are removed.
    facts: Date (for logs without a year, and with the uptime section the boot time) and Timezone."""
    from .machine import captured
    zone = facts.get("Timezone") or zone_of(idx, facts)[0]
    when = captured(facts.get("Date", ""))
    ref = (when or datetime.now()).date()
    tz = tz_for(zone)
    secs = idx.sections()
    up = next((s for s in secs if re.fullmatch(r"(/commands/)?uptime", SRC.sub("", s.name))), None)
    boot = boot_time(when, "\n".join(_lines(idx, up)), tz) if up is not None else None
    outs: dict[str, Out] = {}
    seen: dict[tuple[int, str], Counter] = {}
    todo = []
    for s in secs:
        path = SRC.sub("", s.name)
        m = SGM.search(path)
        out = outs.setdefault(m.group(1) if m else "", Out())
        tmp = Out()
        path_events(path, Ctx(tz, ref, path), tmp)
        _merge(out, tmp, seen.setdefault((id(out), "path:" + path), Counter()))
        if s.end > s.start:          # every converter whose path matches (RFL.log: heap lines and errors)
            todo += [(s, path, f, out) for rx, f in CONVERTERS if rx.search(path)]
    total = sum(s.end - s.start for s, *_ in todo) or 1
    done = 0
    for s, path, fn, out in todo:
        tmp = Out()
        fn(strip_banner(_lines(idx, s)), Ctx(tz, ref, path, boot), tmp)
        _merge(out, tmp, seen.setdefault((id(out), path, fn.__name__), Counter()))
        done += s.end - s.start
        if progress:
            progress(done / total)
    written = sorted(db_name(k) for k, out in outs.items() if out.write(Path(extras_dir) / db_name(k)))
    if Path(extras_dir).is_dir():
        for p in Path(extras_dir).iterdir():
            if is_history(p.name) and p.name not in written:
                p.unlink(missing_ok=True)
    return written


def presets() -> list:
    """The history charts, part of the built-in rules for every profile (they show only on a DB with their tables)."""
    from .rules.xmlio import _load_cpview
    try:
        return _load_cpview(ET.parse(PRESETS).getroot())
    except (OSError, ET.ParseError):
        return []
