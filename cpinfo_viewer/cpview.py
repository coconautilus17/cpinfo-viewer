"""CPView history database (DiagnosticsView "CPView DB Viewer" equivalent).

The DB is SQLite: one table per counter group, sampled rows keyed by an epoch-second `Timestamp`;
enum columns are declared `REFERENCES cpview_ref_table(seq)` and hold codes resolved through that table.
Table and column names from requests are only ever used after matching the DB's own schema.
"""
from __future__ import annotations

import gzip
import re
import shutil
import sqlite3
import threading
from contextlib import contextmanager, nullcontext
from functools import lru_cache
from pathlib import Path

from .rules.model import CpvCategory

SQLITE_MAGIC = b"SQLite format 3\x00"
DEFAULT_POINTS = 2000
# Many series on one chart share a budget: each gets at least MIN_PER_SERIES buckets, and together about
# SERIES_BUDGET charts' worth. 64 cores at full width would send ~170k points that no one can tell apart.
MIN_PER_SERIES = 200
SERIES_BUDGET = 8
_REF = re.compile(r"references\s+cpview_ref_table", re.I)
_lock = threading.Lock()


def is_cpview_name(name: str) -> bool:
    n = name.lower()
    return "cpview" in n and (n.endswith(".dat") or n.endswith(".dat.gz") or n.endswith(".db") or n.endswith(".db.gz"))


def is_plain(p: Path) -> bool:
    with open(p, "rb") as f:
        return f.read(16) == SQLITE_MAGIC


def prepare(name: str, src: Path | None, cache_dir: Path, fetch, written=lambda: None) -> Path:
    """The plain SQLite file of a CPView DB called name (.dat or .dat.gz). src: its file, None when it is not kept.
    One that is plain already is used where it is; a packed one is unpacked into cache_dir once. fetch() opens it
    from the upload (a context manager yielding (stream, size)) when neither is there. written() is called when it
    was unpacked: from then on src is not needed."""
    out = cache_dir / (name.removesuffix(".gz") + ".sqlite")
    with _lock:
        if src is not None and src.exists():
            if is_plain(src):
                return src
            if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
                return out
        elif out.exists():
            return out
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        try:
            with (_file(src) if src is not None and src.exists() else fetch()) as (f, _size):
                head = f.read(2)
                f.seek(0)
                with (gzip.open(f, "rb") if head == b"\x1f\x8b" else nullcontext(f)) as fi, open(tmp, "wb") as fo:
                    shutil.copyfileobj(fi, fo, 1 << 20)
            if not is_plain(tmp):
                raise ValueError(f"{name} is not a CPView history database.")
            tmp.replace(out)
        finally:
            tmp.unlink(missing_ok=True)
        written()
    return out


@contextmanager
def _file(p: Path):
    with open(p, "rb") as f:
        yield f, p.stat().st_size


def _connect(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True, check_same_thread=False)
    con.execute("pragma query_only=1")
    return con


@lru_cache(maxsize=32)
def _schema_cached(db: str, mtime: float) -> dict:
    con = _connect(Path(db))
    try:
        tables: dict[str, dict] = {}
        for name, sql in con.execute("select name, sql from sqlite_master where type='table'"):
            if name in ("cpview_ref_table", "VALID") or not sql:
                continue
            cols = []
            for cid, cname, ctype, *_ in con.execute(f'pragma table_info("{name}")'):
                cols.append({"name": cname, "type": (ctype or "").upper()})
            if not any(c["name"] == "Timestamp" for c in cols):
                continue
            enum_cols = set()
            body = sql[sql.index("(") + 1:]
            for part in body.split(","):
                w = part.strip().split()
                if w and _REF.search(part):
                    enum_cols.add(w[0])
            if con.execute(f'select 1 from "{name}" limit 1').fetchone() is None:
                continue
            rows = con.execute(f'select count(*) from "{name}"').fetchone()[0]
            tables[name] = {"name": name, "rows": rows, "columns": [
                {"name": c["name"], "type": c["type"], "enum": c["name"] in enum_cols} for c in cols if c["name"] != "Timestamp"]}
        ref = dict(con.execute("select seq, val from cpview_ref_table")) if con.execute(
            "select 1 from sqlite_master where name='cpview_ref_table'").fetchone() else {}
        try:
            lo, hi, n = con.execute("select min(Timestamp), max(Timestamp), count(*) from VALID").fetchone()
        except sqlite3.Error:
            lo = hi = None
            n = 0
        return {"tables": dict(sorted(tables.items())), "ref": ref, "range": [lo, hi], "samples": n}
    finally:
        con.close()


def _schema(db: Path) -> dict:
    return _schema_cached(str(db), db.stat().st_mtime)


def schema(db: Path) -> dict:
    s = _schema(db)
    return {"tables": list(s["tables"].values()), "range": s["range"], "samples": s["samples"]}


def _col(table: dict, name: str | None) -> dict | None:
    if name is None:
        return None
    if name == "Timestamp":
        return {"name": "Timestamp", "type": "INTEGER", "enum": False}
    for c in table["columns"]:
        if c["name"] == name:
            return c
    raise KeyError(f"No column {name!r} in {table['name']}")


def series(db: Path, table: str, y: str, x: str = "Timestamp", identifier: str | None = None,
           start: int | None = None, end: int | None = None, points: int = DEFAULT_POINTS,
           changes_only: bool = True) -> dict:
    """Points per series for one chart. Results are reused (the DB copy never changes): panning back,
    reopening a tab or a close-up asks for the same window again. A text column keeps only its changes (a status
    line) unless changes_only is False (events drawn as markers, where each repeat is an event)."""
    return _series_cached(str(db), db.stat().st_mtime, table, y, x, identifier, start, end, points, changes_only)


@lru_cache(maxsize=64)
def _series_cached(db_s: str, _mtime: float, table: str, y: str, x: str, identifier: str | None,
                   start: int | None, end: int | None, points: int, changes_only: bool = True) -> dict:
    db = Path(db_s)
    s = _schema(db)
    t = s["tables"].get(table)
    if t is None:
        raise KeyError(f"No table {table!r} in this CPView database")
    ycol, xcol, icol = _col(t, y), _col(t, x), _col(t, identifier)
    ref = s["ref"]
    text = ycol["enum"] or ycol["type"] == "TEXT"
    q = lambda n: '"' + n + '"'  # noqa: E731 - names are validated against the schema above
    where = [f"{q(xcol['name'])} is not null", f"{q(ycol['name'])} is not null"]
    args: list = []
    if start is not None:
        where.append(f"{q(xcol['name'])} >= ?"); args.append(int(start))
    if end is not None:
        where.append(f"{q(xcol['name'])} <= ?"); args.append(int(end))
    if text:
        where.append(f"{q(ycol['name'])} != ''")
    W = " and ".join(where)
    idsel = q(icol["name"]) if icol else "0"
    con = _connect(db)
    try:
        n, ids, lo, hi = con.execute(
            f'select count(*), {("count(distinct " + q(icol["name"]) + ")") if icol else "1"}, '
            f'min({q(xcol["name"])}), max({q(xcol["name"])}) from "{table}" where {W}', args).fetchone()
        ids = ids or 1
        per = min(points, max(MIN_PER_SERIES, SERIES_BUDGET * points // ids))
        downsampled = False
        if not text and n > 2 * per * ids:
            width = max(1, (hi - lo) // per + 1)
            # each bucket's lowest and highest point at the time it happened (SQLite gives a bare column the value
            # of the row that holds the min or max), not at the bucket's edges: a peak is drawn where it was
            ext = {}
            for fn in ("min", "max"):
                for ident, b, tv, v in con.execute(
                        f'select {idsel}, ({q(xcol["name"])} - ?) / ? as b, {q(xcol["name"])}, {fn}({q(ycol["name"])}) '
                        f'from "{table}" where {W} group by 1, 2', [lo, width, *args]):
                    ext.setdefault((ident, b), []).append((tv, v))
            grouped: dict = {}
            for (ident, _b), pair in sorted(ext.items(), key=lambda kv: (_natural(str(kv[0][0])), kv[0][1])):
                pts = grouped.setdefault(ident, [])
                for tv, v in sorted(set(pair)):
                    pts.append([tv, v])
            downsampled = True
        else:
            grouped = {}
            for ident, tv, v in con.execute(
                    f'select {idsel}, {q(xcol["name"])}, {q(ycol["name"])} from "{table}" where {W} '
                    f'order by {(idsel + ", ") if icol else ""}{q(xcol["name"])}', args):
                grouped.setdefault(ident, []).append([tv, v])
    finally:
        con.close()
    out = []
    for ident, pts in grouped.items():
        label = ref.get(ident, ident) if icol and icol["enum"] else ident
        if text:
            vals = [[tv, ref.get(v, v) if ycol["enum"] else v] for tv, v in pts]
            if not changes_only:
                out.append({"id": "" if not icol else str(label), "points": vals})
                continue
            dedup = []
            for p in vals:   # keep changes only (and every point of a custom x axis, deduplicated)
                if not dedup or (x == "Timestamp" and p[1] != dedup[-1][1]) or (x != "Timestamp" and p != dedup[-1]):
                    dedup.append(p)
            pts = dedup
        out.append({"id": "" if not icol else str(label), "points": pts})
    out.sort(key=lambda s_: _natural(s_["id"]))
    return {"table": table, "y": y, "x": x, "identifier": identifier, "kind": "text" if text else "number",
            "downsampled": downsampled, "series": out}


def moment(db: Path, tables: list[str], t: int) -> dict:
    """The console view: every column of each table at one moment. at is the last sample at or before t (the first
    one when t is earlier), prev and next the samples around it; each table gives its rows from its own last sample
    at or before at (its at says which), enum values resolved."""
    s = _schema(db)
    for name in tables:
        if name not in s["tables"]:
            raise KeyError(f"No table {name!r} in this CPView database")
    con = _connect(db)
    try:
        def one(sql: str, *args):
            r = con.execute(sql, args).fetchone()
            return r[0] if r else None
        valid = s["samples"] > 0
        src = "VALID" if valid else f'"{tables[0]}"' if tables else None
        at = None
        if src:
            at = one(f"select max(Timestamp) from {src} where Timestamp <= ?", int(t))
            if at is None:
                at = one(f"select min(Timestamp) from {src}")
        out = []
        for name in tables:
            meta = s["tables"][name]
            cols = [c["name"] for c in meta["columns"]]
            enum = [c["enum"] for c in meta["columns"]]
            tat = one(f'select max(Timestamp) from "{name}" where Timestamp <= ?', at) if at is not None else None
            if tat is None:
                tat = one(f'select min(Timestamp) from "{name}"')
            q = ", ".join(f'"{c}"' for c in cols) or "1"
            rows = [[s["ref"].get(v, v) if e else v for v, e in zip(r, enum)]
                    for r in con.execute(f'select {q} from "{name}" where Timestamp = ? order by rowid', (tat,))]
            out.append({"name": name, "at": tat, "columns": cols, "rows": rows})
        prev = one(f"select max(Timestamp) from {src} where Timestamp < ?", at) if at is not None else None
        nxt = one(f"select min(Timestamp) from {src} where Timestamp > ?", at) if at is not None else None
    finally:
        con.close()
    return {"at": at, "prev": prev, "next": nxt, "tables": out}


def any_set(db: Path, table: str, column: str) -> bool:
    """Whether a column holds a non-zero, non-empty value in any sample."""
    s = _schema(db)
    t = s["tables"].get(table)
    if t is None or not any(c["name"] == column for c in t["columns"]):
        return False
    con = _connect(db)
    try:
        return con.execute(f'select 1 from "{table}" where "{column}" is not null and "{column}" not in (0, \'\', \'0\') '
                           'limit 1').fetchone() is not None
    finally:
        con.close()


def max_of(db: Path, table: str, column: str) -> int:
    """The largest whole number a column ever held (0 when none, or no such column)."""
    t = _schema(db)["tables"].get(table)
    if t is None or not any(c["name"] == column for c in t["columns"]):
        return 0
    con = _connect(db)
    try:
        row = con.execute(f'select max(cast("{column}" as integer)) from "{table}" where "{column}" is not null').fetchone()
    finally:
        con.close()
    return int(row[0]) if row and row[0] is not None else 0


def _natural(s: str):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", s)]


def presets(db: Path, cats: list[CpvCategory]) -> list[dict]:
    """Categories with, per series name, the first alternative whose table and columns exist."""
    s = _schema(db)
    out = []
    for c in cats:
        chosen: dict[str, dict] = {}
        for ser in c.series:
            if ser.name in chosen:
                continue
            t = s["tables"].get(ser.table)
            ok = t is not None and all(
                n is None or n == "Timestamp" or any(col["name"] == n for col in t["columns"])
                for n in (ser.axis_x, ser.axis_y, ser.identifier))
            if ok:
                chosen[ser.name] = {"name": ser.name, "table": ser.table, "axis_x": ser.axis_x, "axis_y": ser.axis_y,
                                    "identifier": ser.identifier, "type": ser.type,
                                    "color": list(ser.color) if ser.color else None, "available": True}
        if chosen:
            out.append({"name": c.name, "series": list(chosen.values())})
    return out
