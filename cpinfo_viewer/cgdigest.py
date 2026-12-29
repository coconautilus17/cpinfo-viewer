"""CloudGuard digest: every cloud_proxy.elg rotation (a controller collection holds ~100 of 100MB each) read once,
in bounded memory, into a small SQLite file that the controller report, the object list and an object's log report
read. Built as an indexing stage (cloudguard.db in the entry folder), or in memory for sections given directly."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import statistics
import time
from datetime import datetime, timezone
from collections import Counter, deque
from functools import lru_cache
from pathlib import Path

from . import cgobjects, cloudguard, sectionstore
from .perf import ANSI, SRC

DB_NAME = "cloudguard.db"
BUILD_LOG = "cloudguard_builds.jsonl"   # one line per build in the data folder: sizes and timings, no names
DEFAULT_RATE = 35_000_000                # bytes of log a second, measured on 10GB of synthetic log
SMALL = 20_000_000                       # a log this size reads in under a second: no stage, no note
MIN_SAMPLE = 50_000_000                  # builds smaller than this say little about speed
VERSION = 1
KEEP = 20000          # newest lines without a problem kept per object for its log report; problems are all kept
KEEP_PROBLEMS = 200_000
MAX_IDS = 5000        # distinct identifiers seen in the log per object; the rest are counted
PENDING = 200_000     # lines kept for a scanner thread before the line that names its data center
# a cheap look before running every identifier pattern on a line
MAYBE_ID = re.compile(r"arn:aws|\b(?:i|vpc|subnet|sg|eni|tgw)-[0-9a-f]{8}|/subscriptions/|/resourceGroups/|/providers/"
                      r"|\bprojects/|\b(?:vm|host|domain-c|datastore|dvportgroup|resgroup|group-v)-\d|\b(?:app|net)/"
                      r"|-(?:gov-)?(?:north|south|east|west|central)", re.I)


@lru_cache(maxsize=200_000)
def _ids_in(msg: str) -> tuple[tuple[str, str], ...]:
    """Every identifier in a message. Scanner lines repeat word for word each mapping cycle, so this is cached."""
    if not MAYBE_ID.search(msg):
        return ()
    return tuple((i["label"], i["value"]) for i in cgobjects._ids([msg]))


class IndexSrc:
    """An indexed entry's sections, streamed from the section store (nothing kept in memory)."""

    def __init__(self, idx):
        self.idx = idx

    def sections(self) -> list[tuple[int, str]]:
        return [(s.id, SRC.sub("", s.name)) for s in self.idx.sections() if s.end > s.start]

    def rows(self, sid: int):
        """(line number from 1, byte offset, text) of each line."""
        s = self.idx.section(sid)
        pos = s.start
        for n, b in enumerate(sectionstore.iter_lines(self.idx.src, s.start, s.end), 1):
            yield n, pos, ANSI.sub("", b.rstrip(b"\r\n").decode("utf-8", "replace"))
            pos += len(b)

    def text(self, sid: int) -> str:
        return "\n".join(t for _, _, t in self.rows(sid))

    def after(self, sid: int, line: int, pos, n: int) -> list[str]:
        """The line at pos and up to n lines after it."""
        out = []
        for b in sectionstore.iter_lines(self.idx.src, pos, self.idx.section(sid).end, 16 << 10):
            out.append(ANSI.sub("", b.rstrip(b"\r\n").decode("utf-8", "replace")))
            if len(out) > n:
                break
        return out


class FinderSrc:
    """Sections given as a perf.Finder (tests, and anything read without an index)."""

    def __init__(self, f):
        self.f = f

    def sections(self) -> list[tuple[int, str]]:
        return [(sid, name) for sid, name, _ in self.f.items]

    def _lines(self, sid: int) -> list[str]:
        return next(self.f._read(s, lines) for s, _, lines in self.f.items if s == sid)

    def rows(self, sid: int):
        return ((n, None, t) for n, t in enumerate(self._lines(sid), 1))

    def text(self, sid: int) -> str:
        return "\n".join(self._lines(sid))

    def after(self, sid: int, line: int, pos, n: int) -> list[str]:
        return self._lines(sid)[line - 1:line + n]


def source(f):
    """A Src for f: a Src as it is, a perf.Finder wrapped."""
    return f if hasattr(f, "rows") else FinderSrc(f)


class _Agg:
    """One object's lines: counts, error types, identifiers seen, and the hits kept for its log report."""

    def __init__(self):
        self.n = self.errors = self.warnings = 0
        self.first = self.last = self.last_problem = None
        self.types: dict[str, dict] = {}
        self.ids: dict[tuple[str, str], list] = {}
        self.ids_more = 0
        self.problems: deque = deque(maxlen=KEEP_PROBLEMS)
        self.recent: deque = deque(maxlen=KEEP)

    def add(self, hit: tuple, ids=()):
        seq, t, problem, typ, how = hit[:5]
        self.n += 1
        self.first = self.first or t
        self.last = t
        if problem:
            self.errors += problem == "error"
            self.warnings += problem == "warning"
            self.last_problem = t
            x = self.types.setdefault(typ, {"text": typ, "problem": problem, "count": 0, "first": t, "last": t})
            x["count"] += 1
            x["last"] = t
            self.problems.append(hit)
        else:
            self.recent.append(hit)
        for key in ids:
            got = self.ids.get(key)
            if got:
                got[0] += 1
                got[2] = t
                if how == "named":
                    got[3] = "named"
            elif len(self.ids) < MAX_IDS:
                self.ids[key] = [1, t, t, how]
            else:
                self.ids_more += 1


def _first_log_line(src, sid: int) -> str | None:
    for _, _, t in src.rows(sid):
        if cloudguard.LINE.match(t):
            return t
    return None


def _files(src, secs) -> tuple[list[int], list[int]]:
    """(the proxy sections to read, oldest rotation first; every proxy section). Copies of one log at different
    paths (the cpinfo's $FWDIR/log and the controller collection's) start with the same log line: the longest is
    read. Counting lines would read each file twice, so the copy read is the one with the most bytes."""
    found = []
    for sid, name in secs:
        m = cloudguard.PROXY.search(name)
        if m:
            found.append((-int(m.group(3) or -1), sid))
    found.sort(key=lambda x: x[0])
    every = [sid for _, sid in found]
    best: dict[str, tuple[int, int, int]] = {}
    for order, (_, sid) in enumerate(found):
        first = _first_log_line(src, sid)
        size = _size(src, sid)
        key = first if first is not None else f"\0{sid}"
        if key not in best or size > best[key][1]:
            best[key] = (order if key not in best else best[key][0], size, sid)
    return [sid for _, _, sid in sorted(best.values())], every


def _size(src, sid: int) -> int:
    idx = getattr(src, "idx", None)
    if idx is not None:
        s = idx.section(sid)
        return s.end - s.start
    return sum(len(t) + 1 for _, _, t in src.rows(sid))


class _DC:
    """A data center's history for the controller report, kept as running totals."""

    def __init__(self):
        self.type = self.url = ""
        self.fails = 0
        self.first_fail = self.last_fail = self.last_ok = None
        self.after_first = self.after_last = None      # failures since the last success
        self.reasons: Counter = Counter()
        self.errors: Counter = Counter()
        self.timeline: deque = deque(maxlen=cloudguard.TIMELINE)

    def event(self, t: str, kind: str, text: str):
        self.timeline.append((t, kind, text))
        if kind == "ok":
            self.last_ok, self.after_first, self.after_last = t, None, None
        else:
            self.fails += 1
            self.first_fail = self.first_fail or t
            self.last_fail = t
            self.reasons[text] += 1
            self.after_first = self.after_first or t
            self.after_last = t

    def dump(self) -> dict:
        return {"type": self.type, "url": self.url, "failures": self.fails, "first_failure": self.first_fail,
                "last_failure": self.last_fail, "last_success": self.last_ok, "after_first": self.after_first,
                "after_last": self.after_last, "reasons": self.reasons.most_common(),
                "errors": self.errors.most_common(20), "timeline": [list(e) for e in self.timeline]}


def about(seconds: float) -> str:
    """A duration as a person says it: under a minute, about 2 minutes, about 1 hour 12 minutes."""
    m = round(seconds / 60)
    if m < 1:
        return "under a minute"
    if m < 60:
        return f"about {m} minute{'s' if m != 1 else ''}"
    h, m = divmod(m, 60)
    return f"about {h} hour{'s' if h != 1 else ''}" + (f" {m} minute{'s' if m != 1 else ''}" if m else "")


def estimate(log: Path, nbytes: int) -> int:
    """Seconds a build of nbytes of log should take here: at the median speed of the last 50 builds in the build
    log big enough to measure, or DEFAULT_RATE before there are any."""
    rates = []
    try:
        for line in Path(log).read_text().splitlines()[-500:]:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("bytes", 0) >= MIN_SAMPLE and r.get("seconds", 0) > 0 and not r.get("error"):
                rates.append(r["bytes"] / r["seconds"])
    except OSError:
        pass
    rate = statistics.median(rates[-50:]) if rates else DEFAULT_RATE
    return max(1, round(nbytes / rate))


def _log_build(log: Path, rec: dict) -> None:
    try:
        with open(log, "a") as fh:
            fh.write(json.dumps(rec) + "\n")
    except OSError:
        pass                                  # the log is for measuring; a build never fails over it


def build(src, path=":memory:", progress=None, record: dict | None = None) -> "Digest":
    """Read the dumps and every proxy section once and write the digest to path (":memory:" keeps it in memory).
    progress(fraction) is called as the log is read. record {log, trigger, estimate_s}: append the build's sizes
    and timing to that build log (no entry, host, object or file names)."""
    t0 = time.monotonic()
    src = source(src)
    secs = src.sections()
    objs = cgobjects._dumps(src, secs)
    read, every = _files(src, secs)
    by_name = {o["name"]: o for o in objs if o["kind"] == "datacenter"}
    tok: dict[str, set[str]] = {}
    for o in objs:
        for t in cgobjects._tokens(o):
            tok.setdefault(t.lower(), set()).add(o["key"])
    rx = re.compile(r"(?<![\w.-])(" + "|".join(re.escape(t) for t in sorted(tok, key=len, reverse=True)) + r")(?![\w.-])",
                    re.I) if tok else None
    known = {o["key"]: {i["value"].lower() for i in o["ids"]} for o in objs}
    aggs: dict[str, _Agg] = {o["key"]: _Agg() for o in objs}
    dcs: dict[str, _DC] = {}
    thread: dict[str, str] = {}                  # scanner thread -> data center name, as the log names it
    pending: dict[str, list] = {}                # lines of a thread not yet named: (hit, named keys, text)
    pending_errors: dict[str, Counter] = {}
    starts: list[str] = []
    records = 0

    def dc(name: str, url: str = "") -> _DC:
        d = dcs.setdefault(name, _DC())
        d.url = d.url or url
        return d

    def dc_obj(name: str) -> dict:
        o = by_name.get(name)
        if o is None:                            # a data center the log names but the dumps lack
            o = {"key": f"datacenter:{name}", "kind": "datacenter", "name": name, "uid": "", "type": "",
                 "datacenter": "", "cloud_id": "", "ips": [], "props": [], "ids": [], "children": 0, "source": None,
                 "modified": None, "only_in_log": True}
            objs.append(o)
            by_name[name] = o
            aggs[o["key"]] = _Agg()
            known[o["key"]] = set()
        return o

    def name_thread(th: str, name: str):
        thread[th] = name
        key = dc_obj(name)["key"]
        for hit, named, msg in pending.pop(th, ()):
            if key not in named:
                aggs[key].add(hit[:4] + ("thread",) + hit[5:], ids_of(msg, key) if not named else ())
        if th in pending_errors:
            dc(name).errors.update(pending_errors.pop(th))

    def ids_of(text: str, key: str) -> list[tuple[str, str]]:
        found = _ids_in(text)
        if not found:
            return []
        have = known[key]
        return [x for x in found if x[1].lower() not in have]

    total = sum(_size(src, sid) for sid in read) or 1
    done = 0
    seq = 0
    for sid in read:
        for no, pos, text in src.rows(sid):
            done += len(text) + 1
            m = cloudguard.LINE.match(text)
            if not m:
                continue
            records += 1
            seq += 1
            t, th, msg = cloudguard._when(m), m.group(9), m.group(10)
            # the controller report: mapping runs, connections, restarts
            if "Log {" in msg and (j := cloudguard.LOG.search(msg)):
                try:
                    log = json.loads(j.group(1))
                except ValueError:
                    log = None
                if log is not None:
                    desc = str(log.get("calc_desc", ""))
                    if cloudguard.STARTING in desc:
                        starts.append(t)
                    elif (raw := log.get("data_center_name") or ((k := cloudguard.MAPPING.search(desc)) and k.group(1))):
                        name, url = cloudguard._named(raw)
                        d = dc(name, url)
                        name_thread(th, name)
                        if "finished" in desc and "failed" not in desc:
                            d.event(t, "ok", "Mapping finished")
                        elif "failed" in desc:
                            r = cloudguard.REASON.search(desc)
                            d.event(t, "fail", r.group(1).strip() if r and r.group(1).strip() else "Mapping failed")
            elif "connecting to" in msg and (k := cloudguard.CONNECTING.search(msg)):
                name, url = cloudguard._named(k.group(1))
                if not re.match(r"https?://", name):     # SmartConsole's Test Connection, before the object exists
                    dc(name, url)
                    name_thread(th, name)
            elif "cmsObjectName" in msg and (k := cloudguard.OPEN.search(msg)):
                dc(k.group(1).strip()).type = k.group(2).strip()
            if m.group(7) == "ERROR" and not cloudguard.RESTATED.match(msg):
                if th in thread:
                    dc(thread[th]).errors[cloudguard._template(msg)] += 1
                else:
                    pending_errors.setdefault(th, Counter())[cloudguard._template(msg)] += 1
            # the objects: lines that name them, and their data center's scanner thread
            problem, typ = cgobjects._problem(m.group(7), msg)
            named = {k for x in rx.finditer(msg) for k in tok[x.group(1).lower()]} if rx else set()
            hit = (seq, t, problem, typ, "named", sid, no, pos)
            one = next(iter(named)) if len(named) == 1 else None
            for k in named:
                aggs[k].add(hit, ids_of(msg, k) if k == one else ())
            if th in thread:
                key = dc_obj(thread[th])["key"]
                if key not in named:
                    aggs[key].add(hit[:4] + ("thread",) + hit[5:], ids_of(msg, key) if not named else ())
            elif th.startswith("scanner-"):
                p = pending.setdefault(th, [])
                if len(p) < PENDING:
                    p.append((hit, named, msg))
            if progress and seq % 100_000 == 0:
                progress(done / total)
    if progress:
        progress(1.0)
    dg = _write(path, objs, aggs, dcs, starts, every, records, src)
    if record and record.get("log"):
        secs = round(time.monotonic() - t0, 2)
        _log_build(record["log"], {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "version": VERSION,
            "trigger": record.get("trigger", ""), "estimate_s": record.get("estimate_s"), "seconds": secs,
            "bytes": total if read else 0, "files": len(every), "rotations": len(read), "lines": records,
            "objects": len(objs), "dumps": any(o.get("source") is not None for o in objs),
            "mb_per_s": round(total / secs / 1e6, 1) if read and secs else None, "cpus": os.cpu_count() or 1})
    return dg


def _write(path, objs, aggs, dcs, starts, every, records, src) -> "Digest":
    counts = Counter(o["datacenter"] for o in objs if o["kind"] == "imported")
    for o in objs:
        if o["kind"] == "datacenter":
            o["children"] = counts.get(o["name"], 0)
        a = aggs[o["key"]]
        o.update(appearances=a.n, errors=a.errors, warnings=a.warnings, first_seen=a.first, last_seen=a.last,
                 last_problem=a.last_problem,
                 error_types=sorted(a.types.values(), key=lambda x: (-x["count"], x["text"])),
                 log_ids=sorted(({"label": k[0], "value": k[1], "count": v[0], "first": v[1], "last": v[2], "how": v[3]}
                                 for k, v in a.ids.items()), key=lambda x: (x["label"], -x["count"], x["value"])),
                 log_ids_more=a.ids_more)
    meta = {"version": VERSION, "objects": objs, "records": records, "sources": every,
            "datacenters": {n: d.dump() for n, d in dcs.items()}, "starts": starts}
    if path != ":memory:":
        Path(path).unlink(missing_ok=True)
    con = sqlite3.connect(str(path))
    con.executescript("create table meta(v text); create table hits(obj text, seq integer, time text, problem text, "
                      "type text, how text, sid integer, line integer, pos integer)")
    con.execute("insert into meta values (?)", (json.dumps(meta),))
    for key, a in aggs.items():
        rows = sorted(list(a.problems) + list(a.recent))
        con.executemany("insert into hits values (?,?,?,?,?,?,?,?,?)", ((key, *h) for h in rows))
    con.execute("create index hits_obj on hits(obj, seq)")
    con.commit()
    return Digest(con=con)


class Digest:
    """A built digest: meta (objects, data center history, sources) and each object's kept lines."""

    def __init__(self, path=None, con=None):
        self.con = con or sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.meta = json.loads(self.con.execute("select v from meta").fetchone()[0])

    def hits(self, key: str, problem=None, typ=None, how=None):
        """The object's kept lines, newest first: (time, problem, type, how, sid, line, pos)."""
        q, args = "select time, problem, type, how, sid, line, pos from hits where obj=?", [key]
        if problem in ("error", "warning"):
            q, args = q + " and problem=?", args + [problem]
        elif problem == "problems":
            q += " and problem is not null"
        if typ:
            q, args = q + " and type=?", args + [typ]
        if how in ("named", "thread"):
            q, args = q + " and how=?", args + [how]
        return self.con.execute(q + " order by seq desc", args)


def _relevant(idx) -> list[tuple[int, str, int, int]]:
    return [(s.id, SRC.sub("", s.name), s.start, s.end) for s in idx.sections() if s.end > s.start and (
        cloudguard.PROXY.search(SRC.sub("", s.name)) or any(rx.search(SRC.sub("", s.name)) for _, rx in cgobjects.DUMPS))]


def plan(entry_dir: Path, idx) -> dict:
    """What a build would read: {digest (a current Digest or None), needed (a build is due), bytes, files, mark}."""
    path = Path(entry_dir) / DB_NAME
    rel = _relevant(idx)
    proxy = [r for r in rel if cloudguard.PROXY.search(r[1])]
    out = {"digest": None, "needed": bool(rel), "bytes": sum(e - s for _, _, s, e in proxy), "files": len(proxy),
           "mark": json.dumps(rel)}
    if rel and path.exists():
        try:
            dg = Digest(path)
            if dg.meta.get("version") == VERSION and dg.meta.get("built_from") == out["mark"]:
                out.update(digest=dg, needed=False)
        except (sqlite3.Error, TypeError, ValueError):
            pass
    return out


def ensure(entry_dir: Path, idx, progress=None, starting=None, log: Path | None = None,
           trigger: str = "index") -> "Digest | None":
    """The entry's digest (entry_dir/cloudguard.db), built when missing or made from other sections; None, and no
    file, when the entry has neither the dumps nor cloud_proxy.elg. starting(estimate seconds) is called before a
    build; log: the build log to estimate from and append to (trigger: index or open)."""
    path = Path(entry_dir) / DB_NAME
    p = plan(entry_dir, idx)
    if not p["needed"]:
        if p["digest"] is None:
            path.unlink(missing_ok=True)
        return p["digest"]
    est = estimate(log, p["bytes"]) if log else max(1, round(p["bytes"] / DEFAULT_RATE))
    if starting and p["bytes"] > SMALL:
        starting(est)
    tmp = path.with_suffix(".tmp")
    built = build(IndexSrc(idx), tmp, progress, {"log": log, "trigger": trigger, "estimate_s": est} if log else None)
    built.con.execute("update meta set v=?", (json.dumps({**built.meta, "built_from": p["mark"]}),))
    built.con.commit()
    built.con.close()
    tmp.replace(path)
    return Digest(path)
