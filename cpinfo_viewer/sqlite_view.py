"""Embedded files: decode uuencoded sections once, then browse SQLite ones read-only."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from . import uue

SQLITE_MAGIC = b"SQLite format 3\x00"


def extract_embedded(lib, entry_id: str, section_id: int) -> Path:
    """Decode a uuencoded section to <entry>/embedded/<section_id>.bin (cached) and return the path."""
    idx = lib.index(entry_id)
    s = idx.section(section_id)
    if not s.uue:
        raise ValueError("This section is not an embedded (uuencoded) file.")
    out = lib.entry_dir(entry_id) / "embedded" / f"{section_id}.bin"
    if not out.exists():
        _name, data = uue.decode(idx.raw(section_id).split(b"\n"))
        out.parent.mkdir(exist_ok=True)
        tmp = out.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(out)
    return out


def embedded_name(lib, entry_id: str, section_id: int) -> str:
    name = lib.index(entry_id).section(section_id).name.rsplit("/", 1)[-1]
    return name[:-4] if name.upper().endswith(".UUE") else name


def is_sqlite(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(16) == SQLITE_MAGIC


def _connect(path: Path) -> sqlite3.Connection:
    if not is_sqlite(path):
        raise ValueError("This embedded file is not a SQLite database.")
    con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True, check_same_thread=False)
    con.execute("pragma query_only=1")
    return con


def structure(path: Path) -> dict:
    con = _connect(path)
    try:
        out: dict[str, list] = {"tables": [], "views": [], "indices": [], "triggers": []}
        kinds = {"table": "tables", "view": "views", "index": "indices", "trigger": "triggers"}
        for typ, name, tbl in con.execute("select type, name, tbl_name from sqlite_master order by type, name"):
            item: dict = {"name": name}
            if typ in ("table", "view"):
                item["columns"] = [r[1] for r in con.execute(f'pragma table_info("{name.replace(chr(34), chr(34) * 2)}")')]
                if typ == "table":
                    try:
                        item["rows"] = con.execute(f'select count(*) from "{name.replace(chr(34), chr(34) * 2)}"'
                                                   ).fetchone()[0]
                    except sqlite3.Error:
                        item["rows"] = None
            else:
                item["table"] = tbl
            out[kinds.get(typ, "tables")].append(item)
        return out
    finally:
        con.close()


def _cell(v):
    if isinstance(v, (bytes, bytearray, memoryview)):
        b = bytes(v)
        return f"<blob {len(b)} bytes: {b[:32].hex()}{'...' if len(b) > 32 else ''}>"
    return v


# What a typed query may do: read this one database. ATTACH (other files on the server), PRAGMA and every
# kind of write are refused, so the query box can't reach anything beyond the embedded file being viewed.
_READ_ONLY = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, getattr(sqlite3, "SQLITE_RECURSIVE", 33)}


def _authorize(action: int, *_args) -> int:
    return sqlite3.SQLITE_OK if action in _READ_ONLY else sqlite3.SQLITE_DENY


def query(path: Path, sql: str, limit: int = 1000, timeout_s: float = 10) -> dict:
    con = _connect(path)
    con.set_authorizer(_authorize)
    deadline = time.monotonic() + timeout_s
    timed_out = [False]

    def guard() -> int:
        if time.monotonic() > deadline:
            timed_out[0] = True
            return 1
        return 0

    con.set_progress_handler(guard, 10_000)
    t0 = time.monotonic()
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in (cur.description or [])]
        rows = cur.fetchmany(limit + 1)
    except sqlite3.OperationalError as e:
        if timed_out[0]:
            raise TimeoutError(f"Query stopped after {timeout_s:g} s.") from None
        raise sqlite3.OperationalError(str(e)) from None
    finally:
        con.close()
    return {"columns": cols, "rows": [[_cell(v) for v in r] for r in rows[:limit]], "truncated": len(rows) > limit,
            "elapsed_ms": round((time.monotonic() - t0) * 1000)}
