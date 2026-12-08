"""Per-entry index, built in two phases so big cpinfos open fast.

Phase 1 (build_structure, seconds even for GB files): sections table in <name>.db.
Phase 2 (build_search, background): line offsets + full-text chunks + FTS5 in <name>.search.db,
written in large blocks with bulk inserts; the file appears only when complete.

Optional full index (build_full, on request): a trigram index of every chunk, one side file per search
shard, so "contains" and regex searches read only the chunks that can match instead of every chunk.

Line numbers are 1-based and count from the section's opening separator, like
DiagnosticsView's GeneralInfo `line=` attribute.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from array import array
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import accumulate
from pathlib import Path
from typing import Callable, Literal

from .parser import Section, parse
from .rules.model import pyre

STEP = 256            # store the byte offset of every 256th line
CHUNK_LINES = 200     # lines per full-text chunk
BLOCK = 16 << 20      # bytes read per step in phase 2 (bounded memory)
INSERT_BATCH = 2000   # chunk rows per executemany
SHARD_MIN_BYTES = 64 << 20   # smaller files are indexed in one process
MAX_WORKERS = 8


class SearchNotReady(RuntimeError):
    """The full-text index for this cpinfo is still being built."""


@dataclass
class Hit:
    section_id: int
    line: int
    snippet: str  # matches wrapped in \x02 ... \x03


STRUCT_SCHEMA = """
create table meta(key text primary key, value text);
create table sections(id integer primary key, parent_id integer, name text, kind text, level integer,
                      start integer, end integer, line_count integer, uue integer);
"""
SEARCH_SCHEMA = """
create table line_offsets(section_id integer primary key, offsets blob);
create table chunk_text(id integer primary key, section_id integer, first_line integer, text text);
create virtual table fts_word using fts5(text, content='chunk_text', content_rowid='id', tokenize='unicode61');
"""
# Contentless, detail=none: rowid -> chunk id only. About a quarter of the text size, and it narrows a
# search to almost the same chunks as a full-detail trigram index (which is ~2x the text).
FULL_SCHEMA = "create virtual table fts_tri using fts5(text, content='', tokenize='trigram', detail='none');"
FULL_BATCH = 500      # chunks per insert while building the full index
FAST_PRAGMAS = "pragma journal_mode=off; pragma synchronous=off; pragma temp_store=memory; pragma cache_size=-65536;"


def search_db_path(db_path: Path) -> Path:
    """The search manifest; it exists only once every shard is complete."""
    return db_path.with_name(db_path.stem + ".search.json")


def full_db_path(db_path: Path) -> Path:
    """The full index manifest; it exists only once every side file is complete."""
    return db_path.with_name(db_path.stem + ".full.json")


def _decode(b: bytes) -> str:
    return b.decode("utf-8", "replace").replace("\r\n", "\n").rstrip("\r")


def build_structure(info_path: Path, db_path: Path) -> list[Section]:
    res = parse(info_path)
    tmp = db_path.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(FAST_PRAGMAS + STRUCT_SCHEMA)
    con.executemany("insert into meta values (?,?)", [("cpinfo_version", res.cpinfo_version),
                                                      ("info_size", str(info_path.stat().st_size))])
    con.executemany("insert into sections values (?,?,?,?,?,?,?,?,?)",
                    [(s.id, s.parent_id, s.name, s.kind, s.level, s.start, s.end, s.line_count, int(s.uue))
                     for s in res.sections])
    con.commit()
    con.close()
    tmp.replace(db_path)
    return res.sections


def _sections_from(db_path: Path) -> list[Section]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return [Section(id=r[0], parent_id=r[1], name=r[2], kind=r[3], level=r[4], start=r[5], end=r[6],
                        line_count=r[7], uue=bool(r[8])) for r in con.execute("select * from sections order by id")]
    finally:
        con.close()


def _build_shard(info_path: Path, out: Path, sections: list[Section], progress=None) -> None:
    """Search data (line offsets, chunks, FTS) for a contiguous run of sections, into one SQLite file."""
    tmp = out.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(FAST_PRAGMAS + SEARCH_SCHEMA)
    rows: list[tuple] = []
    chunk_id = 0

    def flush():
        if rows:
            con.executemany("insert into chunk_text values (?,?,?,?)", rows)
            rows.clear()

    with open(info_path, "rb") as f:
        for s in sections:
            offs = array("Q")
            line_no = 1            # number of the next line to be seen
            pending: list[bytes] = []
            first = 1
            pos = s.start
            indexed_limit = 3 if s.uue else None   # uuencoded payloads: header lines only
            while pos < s.end:
                f.seek(pos)
                block = f.read(min(s.end, pos + BLOCK) - pos)
                if pos + len(block) < s.end:
                    nl = block.rfind(b"\n")
                    if nl >= 0:
                        block = block[:nl + 1]
                stop = pos + len(block)
                lines = block.split(b"\n")
                if block.endswith(b"\n"):
                    lines.pop()
                # byte offset of every STEP-th line (1, 257, 513, ...)
                first_k = (-(line_no - 1)) % STEP
                if first_k < len(lines):
                    cum = [0, *accumulate(len(x) + 1 for x in lines)]
                    offs.extend(pos + cum[k] for k in range(first_k, len(lines), STEP))
                # full-text chunks of CHUNK_LINES lines
                if indexed_limit is not None:
                    room = max(0, indexed_limit - (line_no - 1))
                    lines = lines[:room]
                n_lines_block = block.count(b"\n") + (0 if block.endswith(b"\n") else 1)
                i = 0
                if pending:                       # top up the chunk left over from the previous block
                    i = min(len(lines), CHUNK_LINES - len(pending))
                    pending.extend(lines[:i])
                    if len(pending) == CHUNK_LINES:
                        rows.append((chunk_id, s.id, first, _decode(b"\n".join(pending))))
                        chunk_id += 1
                        first += CHUNK_LINES
                        pending = []
                while i + CHUNK_LINES <= len(lines):  # whole chunks straight from the block
                    rows.append((chunk_id, s.id, first, _decode(b"\n".join(lines[i:i + CHUNK_LINES]))))
                    chunk_id += 1
                    first += CHUNK_LINES
                    i += CHUNK_LINES
                if i < len(lines):
                    pending.extend(lines[i:])
                line_no += n_lines_block
                pos = stop
                if len(rows) >= INSERT_BATCH:
                    flush()
                if progress:
                    progress(len(block))
            if pending:
                rows.append((chunk_id, s.id, first, _decode(b"\n".join(pending))))
                chunk_id += 1
            con.execute("insert into line_offsets values (?,?)", (s.id, offs.tobytes()))
    flush()
    con.execute("insert into fts_word(fts_word) values ('rebuild')")
    con.execute("create index chunk_section on chunk_text(section_id)")
    con.commit()
    con.close()
    tmp.replace(out)

def _build_full_shard(shard: Path, out: Path, progress=None) -> None:
    """The trigram side file for one search shard (rowid = chunk id)."""
    tmp = out.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(FAST_PRAGMAS + FULL_SCHEMA)
    src = sqlite3.connect(f"file:{shard}?mode=ro", uri=True)
    last = -1
    while True:
        rows = src.execute("select id, text from chunk_text where id > ? order by id limit ?",
                           (last, FULL_BATCH)).fetchall()
        if not rows:
            break
        con.executemany("insert into fts_tri(rowid, text) values (?,?)", rows)
        last = rows[-1][0]
        if progress:
            progress(len(rows))
    src.close()
    con.execute("insert into fts_tri(fts_tri) values ('optimize')")
    con.commit()
    con.close()
    tmp.replace(out)


def _shard_worker(args) -> None:
    info_path, out, sections, slot = args
    _build_shard(Path(info_path), Path(out), [Section(*s) for s in sections], _progress_for(slot))


def _full_worker(args) -> None:
    shard, out, slot = args
    _build_full_shard(Path(shard), Path(out), _progress_for(slot))


def _progress_for(slot: int):
    def progress(n):
        with _PROGRESS.get_lock():
            _PROGRESS[slot] += n
    return progress


_PROGRESS = None


def _init_worker(shared) -> None:
    global _PROGRESS
    _PROGRESS = shared


def _partition(sections: list[Section], parts: int) -> list[list[Section]]:
    total = sum(s.end - s.start for s in sections) or 1
    groups: list[list[Section]] = [[]]
    acc = 0
    for s in sections:
        if acc >= total * len(groups) / parts and len(groups) < parts and groups[-1]:
            groups.append([])
        groups[-1].append(s)
        acc += s.end - s.start
    return [g for g in groups if g]


def _run_parallel(worker, jobs: list[tuple], total: int, progress: Callable[[int, int], None] | None) -> None:
    """Run worker(job + (slot,)) for each job in its own process; progress(done, total) from shared counters."""
    import multiprocessing as mp
    from concurrent.futures import ProcessPoolExecutor, wait
    ctx = mp.get_context("spawn")
    shared = ctx.Array("q", len(jobs))
    with ProcessPoolExecutor(max_workers=len(jobs), mp_context=ctx, initializer=_init_worker,
                             initargs=(shared,)) as pool:
        futs = [pool.submit(worker, (*j, i)) for i, j in enumerate(jobs)]
        while wait(futs, timeout=0.5).not_done:
            if progress:
                progress(sum(shared[:]), total)
        for f in futs:
            f.result()


def build_search(info_path: Path, db_path: Path, progress: Callable[[int, int], None] | None = None,
                 workers: int | None = None) -> None:
    """Phase 2. Large files are split into contiguous shards built in parallel processes; the
    manifest (<name>.search.json) is written last, so search switches on only when all shards exist."""
    import json
    import os
    sections = _sections_from(db_path)
    total = info_path.stat().st_size
    if workers is None:
        workers = 1 if total < SHARD_MIN_BYTES else max(1, min(os.cpu_count() or 1, MAX_WORKERS))
    groups = _partition(sections, workers) or [[]]
    manifest = search_db_path(db_path)
    manifest.unlink(missing_ok=True)
    outs = [db_path.with_name(f"{db_path.stem}.search.{i}.db") for i in range(len(groups))]
    if len(groups) == 1:
        done = [0]
        def one(n):
            done[0] += n
            if progress:
                progress(done[0], total)
        _build_shard(info_path, outs[0], groups[0], one)
    else:
        _run_parallel(_shard_worker, [(str(info_path), str(o), [tuple(vars(s).values()) for s in g])
                                      for o, g in zip(outs, groups)], total, progress)
    shards = [{"file": o.name, "first": g[0].id if g else 0, "last": g[-1].id if g else -1}
              for o, g in zip(outs, groups)]
    tmp = manifest.with_suffix(".building")
    tmp.write_text(json.dumps({"shards": shards}))
    tmp.replace(manifest)
    if progress:
        progress(total, total)


def _search_shard_files(db_path: Path) -> list[Path]:
    import json
    man = search_db_path(db_path)
    if not man.exists():
        raise SearchNotReady("The search index for this cpinfo is still being built.")
    return [db_path.with_name(sh["file"]) for sh in json.loads(man.read_text())["shards"]]


def _full_file(shard: Path) -> Path:
    return shard.with_name(shard.name.replace(".search.", ".full.", 1))


def build_full(db_path: Path, progress: Callable[[int, int], None] | None = None) -> None:
    """The optional full index: one trigram side file per search shard, built in parallel processes.
    The manifest (<name>.full.json) is written last, so searches use it only when every file exists."""
    import json
    shards = _search_shard_files(db_path)
    remove_full(db_path)
    total = 0
    for sh in shards:
        con = sqlite3.connect(f"file:{sh}?mode=ro", uri=True)
        total += con.execute("select count(*) from chunk_text").fetchone()[0]
        con.close()
    outs = [_full_file(sh) for sh in shards]
    if len(shards) == 1:
        done = [0]
        def one(n):
            done[0] += n
            if progress:
                progress(done[0], total)
        _build_full_shard(shards[0], outs[0], one)
    else:
        _run_parallel(_full_worker, [(str(sh), str(o)) for sh, o in zip(shards, outs)], total, progress)
    man = full_db_path(db_path)
    tmp = man.with_suffix(".building")
    tmp.write_text(json.dumps({"files": [o.name for o in outs]}))
    tmp.replace(man)
    if progress:
        progress(total, total)


def remove_full(db_path: Path) -> None:
    """Delete the full index (manifest first, so a reader never sees half of it)."""
    full_db_path(db_path).unlink(missing_ok=True)
    for p in db_path.parent.glob(db_path.stem + ".full.*"):
        p.unlink(missing_ok=True)


def full_index_bytes(db_path: Path) -> int:
    return sum(p.stat().st_size for p in db_path.parent.glob(db_path.stem + ".full.*") if p.is_file())


def build_index(info_path: Path, db_path: Path, progress: Callable[[int, int], None] | None = None,
                full: bool = False) -> None:
    """Both phases, and the full index if asked (used by tests and tools)."""
    build_structure(info_path, db_path)
    build_search(info_path, db_path, progress)
    if full:
        build_full(db_path)


POOL_SIZE = 4          # connections per database file, opened as needed
POOL_WAIT_S = 60       # how long a request waits for a free connection before giving up


class _Pool:
    """Read-only connections to one SQLite file, each used by one thread at a time. At most POOL_SIZE are open;
    a request that finds them all busy waits for one. After close(), connections in use close when given
    back, and a late request gets a connection of its own that closes after use."""

    def __init__(self, path: Path, size: int = POOL_SIZE):
        self.path, self.size = path, size
        self._idle: list[sqlite3.Connection] = []
        self._open = 0
        self._closed = False
        self._cv = threading.Condition()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False)

    @contextmanager
    def use(self):
        con = None
        with self._cv:
            while not self._closed and not self._idle and self._open >= self.size:
                if not self._cv.wait(POOL_WAIT_S):
                    raise TimeoutError("The server is too busy right now; try again in a moment.")
            if self._closed:
                pooled = False
            else:
                pooled = True
                if self._idle:
                    con = self._idle.pop()
                else:
                    self._open += 1
        try:
            if con is None:
                con = self._connect()
        except BaseException:
            if pooled:
                with self._cv:
                    self._open -= 1
                    self._cv.notify()
            raise
        try:
            yield con
        finally:
            with self._cv:
                if pooled and not self._closed:
                    self._idle.append(con)
                else:
                    con.close()
                    if pooled:
                        self._open -= 1
                self._cv.notify()

    def close(self) -> None:
        with self._cv:
            self._closed = True
            for con in self._idle:
                con.close()
            self._open -= len(self._idle)
            self._idle.clear()
            self._cv.notify_all()


class IndexDB:
    def __init__(self, db_path: Path, info_path: Path):
        self.db_path = db_path
        self.info_path = info_path
        # The server reads one IndexDB from many threads at once, and a sqlite3 connection must not be used
        # by two threads at a time (#6): every database file has a small pool of connections instead.
        self._main = _Pool(db_path)
        self._shard_pools: list[tuple[int, int, _Pool]] | None = None
        self._full_pools: list[_Pool] | None = None   # full index side files, aligned with _shard_pools
        self._lock = threading.Lock()
        self._sections: list[Section] | None = None

    def close(self) -> None:
        """Close idle connections; ones still in use close when they are given back."""
        self._main.close()
        for _a, _b, pool in self._shard_pools or []:
            pool.close()
        for pool in self._full_pools or []:
            pool.close()

    # ---------- structure ----------
    def meta(self) -> dict[str, str]:
        with self._main.use() as con:
            return dict(con.execute("select key, value from meta"))

    def _rows(self, sql: str) -> list[tuple]:
        with self._main.use() as con:
            return con.execute(sql).fetchall()

    def sections(self) -> list[Section]:
        if self._sections is None:
            self._sections = [Section(id=r[0], parent_id=r[1], name=r[2], kind=r[3], level=r[4], start=r[5],
                                      end=r[6], line_count=r[7], uue=bool(r[8]))
                              for r in self._rows("select * from sections order by id")]
        return self._sections

    def section(self, section_id: int) -> Section:
        secs = self.sections()
        if not 0 <= section_id < len(secs):
            raise KeyError(section_id)
        return secs[section_id]

    def tree(self) -> list[dict]:
        nodes: dict[int, dict] = {}
        roots: list[dict] = []
        files_root = {"id": None, "name": "Files", "kind": "folder", "children": []}
        folders: dict[tuple[str, ...], dict] = {(): files_root}
        for s in self.sections():
            node = {"id": s.id, "name": s.name, "kind": s.kind, "lines": s.line_count, "uue": s.uue,
                    "children": []}
            nodes[s.id] = node
            if s.kind == "file":
                parts = tuple(p for p in s.name.split("/") if p)
                parent = files_root
                for i in range(1, len(parts)):
                    key = parts[:i]
                    if key not in folders:
                        folder = {"id": None, "name": parts[i - 1], "kind": "folder", "children": []}
                        folders[key] = folder
                        parent["children"].append(folder)
                    parent = folders[key]
                node["name"] = parts[-1] if parts else s.name
                node["path"] = s.name
                parent["children"].append(node)
            elif s.parent_id is not None and s.parent_id in nodes:
                nodes[s.parent_id]["children"].append(node)
            else:
                roots.append(node)
        if files_root["children"]:
            roots.append(files_root)
        return roots

    # ---------- search db (phase 2) ----------
    def search_ready(self) -> bool:
        if self._shard_pools is not None:
            return True
        p = search_db_path(self.db_path)
        if not p.exists():
            return False
        import json
        with self._lock:
            if self._shard_pools is None:
                man = json.loads(p.read_text())
                self._shard_pools = [(sh["first"], sh["last"], _Pool(self.db_path.with_name(sh["file"])))
                                     for sh in man["shards"]]
        return True

    def full_ready(self) -> bool:
        """True when the optional full index exists (it is opened on first use)."""
        man = full_db_path(self.db_path)
        if not man.exists() or not self.search_ready():
            return False
        if self._full_pools is None:
            import json
            with self._lock:
                if self._full_pools is None:
                    self._full_pools = [_Pool(self.db_path.with_name(f)) for f in json.loads(man.read_text())["files"]]
        return True

    def _candidates(self, shard: int, literals: list[str]) -> list[int] | None:
        """Chunk ids of one shard that contain every literal, from the full index; None means read every
        chunk (no full index, or no literal of 3+ characters to look up)."""
        terms = sorted({lit[i:i + 3] for lit in literals for i in range(len(lit) - 2)})
        if not terms or not self.full_ready():
            return None
        q = " AND ".join('"' + t.replace('"', '""') + '"' for t in terms)
        with self._full_pools[shard].use() as con:
            return [r[0] for r in con.execute("select rowid from fts_tri where fts_tri match ? order by rowid", (q,))]

    def _shard_for(self, section_id: int) -> "_Pool":
        for first, last, pool in self._shard_pools:
            if first <= section_id <= last:
                return pool
        return self._shard_pools[0][2]

    def _offsets(self, section_id: int) -> array | None:
        if not self.search_ready():
            return None
        with self._shard_for(section_id).use() as con:
            row = con.execute("select offsets from line_offsets where section_id=?", (section_id,)).fetchone()
        a = array("Q")
        if row:
            a.frombytes(row[0])
        return a

    def lines(self, section_id: int, start: int, count: int) -> list[str]:
        s = self.section(section_id)
        if start < 1:
            count += start - 1
            start = 1
        if count <= 0 or start > s.line_count:
            return []
        offs = self._offsets(section_id)
        if offs:
            k = (start - 1) // STEP
            pos, n = offs[k], k * STEP + 1
        else:
            pos, n = s.start, 1   # before phase 2: scan from the section start
        out: list[str] = []
        with open(self.info_path, "rb") as f:
            f.seek(pos)
            while pos < s.end and len(out) < count:
                line = f.readline()
                if not line:
                    break
                pos += len(line)
                if n >= start:
                    out.append(_decode(line.rstrip(b"\n")))
                n += 1
        return out

    def text(self, section_id: int) -> str:
        return self.raw(section_id).decode("utf-8", "replace").replace("\r\n", "\n")

    def raw(self, section_id: int) -> bytes:
        s = self.section(section_id)
        with open(self.info_path, "rb") as f:
            f.seek(s.start)
            return f.read(s.end - s.start)

    def search(self, q: str, mode: Literal["word", "contains", "regex"] = "word",
               section_ids: list[int] | None = None, limit: int = 500, deadline: float | None = None) -> list[Hit]:
        """Matching lines in order. regex: a Python regular expression per line, case-sensitive unless it says
        (?i); it scans every indexed line, so `deadline` (time.monotonic()) bounds it with a TimeoutError."""
        q = q if mode == "regex" else q.strip()
        if not q.strip():
            return []
        rx = None
        if mode == "regex":
            try:
                rx = pyre(q)
            except re.error as e:
                raise ValueError(f"invalid regex {q!r}: {e}") from None
        if not self.search_ready():
            raise SearchNotReady("The search index for this cpinfo is still being built.")
        if section_ids is not None and not section_ids:
            return []
        literals = _required_literals(rx) if rx is not None else [q] if mode == "contains" else []
        hits: list[Hit] = []
        for n, (first, last, pool) in enumerate(self._shard_pools):
            if section_ids is not None and not any(first <= x <= last for x in section_ids):
                continue
            ids = self._candidates(n, literals) if literals else None
            with pool.use() as con:
                if rx is not None:
                    hits += self._regex_shard(con, rx, section_ids, limit - len(hits), deadline, ids)
                else:
                    hits += self._search_shard(con, q, mode, section_ids, limit - len(hits), ids)
            if len(hits) >= limit:
                break
        return hits

    def _search_shard(self, con, q: str, mode: str, section_ids, limit: int, ids: list[int] | None) -> list[Hit]:
        if mode == "word":
            pat = re.compile(r"(?<![\w])" + r"\s+".join(map(re.escape, q.split())) + r"(?![\w])", re.I)
            rows = _chunk_rows(con, section_ids, None, "c.id in (select rowid from fts_word where fts_word match ?)",
                               ['"' + q.replace('"', '""') + '"'])
        else:
            pat = re.compile(re.escape(q), re.I)
            rows = _chunk_rows(con, section_ids, ids, "instr(lower(c.text), lower(?)) > 0" if ids is None else "",
                               [q] if ids is None else [])
        return _matching_lines(rows, pat, limit, None)

    @staticmethod
    def _regex_shard(con, rx: re.Pattern, section_ids, limit: int, deadline: float | None,
                     ids: list[int] | None = None) -> list[Hit]:
        return _matching_lines(_chunk_rows(con, section_ids, ids), rx, limit, deadline)


ID_BATCH = 500   # chunk ids per query when reading the chunks the full index picked


def _chunk_rows(con, section_ids, ids: list[int] | None, cond: str = "", params: list | None = None):
    """(section_id, first_line, text) of a shard's chunks in order: all of them, or only `ids`, then
    narrowed by `cond` and the section scope."""
    where = [cond] if cond else []
    params = list(params or [])
    if section_ids is not None:
        where.append(f"c.section_id in ({','.join('?' * len(section_ids))})")
        params += list(section_ids)
    sql = "select c.section_id, c.first_line, c.text from chunk_text c"
    if ids is None:
        yield from con.execute(sql + (" where " + " and ".join(where) if where else "") + " order by c.id", params)
        return
    for i in range(0, len(ids), ID_BATCH):
        batch = ids[i:i + ID_BATCH]
        w = [f"c.id in ({','.join('?' * len(batch))})", *where]
        yield from con.execute(sql + " where " + " and ".join(w) + " order by c.id", [*batch, *params])


def _matching_lines(rows, pat: re.Pattern, limit: int, deadline: float | None) -> list[Hit]:
    hits: list[Hit] = []
    for sid, first, text in rows:
        if deadline is not None and time.monotonic() > deadline:
            raise TimeoutError("The regex search took too long; make the pattern more specific or narrow the "
                               "scope (section, sections or category).")
        for i, line in enumerate(text.split("\n")):
            if pat.search(line):
                hits.append(Hit(sid, first + i, _snippet(line, pat)))
                if len(hits) >= limit:
                    return hits
    return hits


def _required_literals(rx: re.Pattern) -> list[str]:
    """Plain-text runs (3+ characters) every match of `rx` must contain, for the full index to look up.
    Only what is certain counts: alternatives, optional parts and lookarounds are skipped. Case does not
    matter, the full index ignores it. An empty list means the regex has nothing to look up."""
    try:
        from re import _constants as C, _parser as P
    except ImportError:  # Python < 3.11
        import sre_constants as C  # type: ignore[no-redef]
        import sre_parse as P  # type: ignore[no-redef]
    try:
        tree = P.parse(rx.pattern, rx.flags & ~re.UNICODE if isinstance(rx.pattern, str) else rx.flags)
    except Exception:  # noqa: BLE001 - anything odd: just read every chunk
        return []
    out: list[str] = []

    def walk(items) -> None:
        run: list[str] = []

        def flush() -> None:
            if len(run) >= 3:
                out.append("".join(run))
            run.clear()
        for op, av in items:
            if op is C.LITERAL and chr(av) != "\n":
                run.append(chr(av))
            elif op is C.AT:
                continue                  # anchors take no characters: the run goes on
            elif op is C.SUBPATTERN:
                flush()
                walk(av[-1])
            elif op in (C.MAX_REPEAT, C.MIN_REPEAT, getattr(C, "POSSESSIVE_REPEAT", None)) and av[0] >= 1:
                flush()
                walk(av[2])
            elif op is getattr(C, "ATOMIC_GROUP", None):
                flush()
                walk(av)
            else:
                flush()
        flush()
    walk(tree)
    return out


def _snippet(line: str, pat: re.Pattern, width: int = 240) -> str:
    m = pat.search(line)
    start = max(0, m.start() - width // 3) if m and len(line) > width else 0
    seg = line[start:start + width]
    return pat.sub(lambda mm: "\x02" + mm.group(0) + "\x03", seg)
