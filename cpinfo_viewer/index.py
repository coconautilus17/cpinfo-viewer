"""Per-entry index, built in two phases so big cpinfos open fast.

Phase 1 (build_structure, seconds even for GB files): sections table in <name>.db.
Phase 2 (build_search, background): line offsets + full-text chunks + FTS5 in <name>.search.db,
written in large blocks with bulk inserts; the file appears only when complete.

Line numbers are 1-based and count from the section's opening separator, like
DiagnosticsView's GeneralInfo `line=` attribute.
"""
from __future__ import annotations

import re
import sqlite3
import threading
from array import array
from dataclasses import dataclass
from itertools import accumulate
from pathlib import Path
from typing import Callable, Literal

from .parser import Section, parse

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
TRIGRAM = "create virtual table fts_tri using fts5(text, content='chunk_text', content_rowid='id', tokenize='trigram');"
FAST_PRAGMAS = "pragma journal_mode=off; pragma synchronous=off; pragma temp_store=memory; pragma cache_size=-65536;"


def search_db_path(db_path: Path) -> Path:
    """The search manifest; it exists only once every shard is complete."""
    return db_path.with_name(db_path.stem + ".search.json")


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


def _build_shard(info_path: Path, out: Path, sections: list[Section], progress=None, trigram: bool = False) -> None:
    """Search data (line offsets, chunks, FTS) for a contiguous run of sections, into one SQLite file."""
    tmp = out.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(FAST_PRAGMAS + SEARCH_SCHEMA + (TRIGRAM if trigram else ""))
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
    if trigram:
        con.execute("insert into fts_tri(fts_tri) values ('rebuild')")
    con.execute("create index chunk_section on chunk_text(section_id)")
    con.commit()
    con.close()
    tmp.replace(out)

def _shard_worker(args) -> None:
    info_path, out, sections, trigram, slot = args
    def progress(n, _slot=slot):
        with _PROGRESS.get_lock():
            _PROGRESS[_slot] += n
    _build_shard(Path(info_path), Path(out), [Section(*s) for s in sections], progress, trigram)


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


def build_search(info_path: Path, db_path: Path, progress: Callable[[int, int], None] | None = None,
                 trigram: bool = False, workers: int | None = None) -> None:
    """Phase 2. Large files are split into contiguous shards built in parallel processes; the
    manifest (<name>.search.json) is written last, so search switches on only when all shards exist."""
    import json
    import multiprocessing as mp
    import os
    from concurrent.futures import ProcessPoolExecutor, wait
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
        _build_shard(info_path, outs[0], groups[0], one, trigram)
    else:
        ctx = mp.get_context("spawn")
        shared = ctx.Array("q", len(groups))
        jobs = [(str(info_path), str(o), [tuple(vars(s).values()) for s in g], trigram, i)
                for i, (o, g) in enumerate(zip(outs, groups))]
        with ProcessPoolExecutor(max_workers=len(groups), mp_context=ctx, initializer=_init_worker,
                                 initargs=(shared,)) as pool:
            futs = [pool.submit(_shard_worker, j) for j in jobs]
            while wait(futs, timeout=0.5).not_done:
                if progress:
                    progress(sum(shared[:]), total)
            for f in futs:
                f.result()
    shards = [{"file": o.name, "first": g[0].id if g else 0, "last": g[-1].id if g else -1}
              for o, g in zip(outs, groups)]
    tmp = manifest.with_suffix(".building")
    tmp.write_text(json.dumps({"shards": shards, "trigram": trigram}))
    tmp.replace(manifest)
    if progress:
        progress(total, total)


def build_index(info_path: Path, db_path: Path, progress: Callable[[int, int], None] | None = None,
                trigram: bool = False) -> None:
    """Both phases (used by tests and tools)."""
    build_structure(info_path, db_path)
    con = sqlite3.connect(db_path)
    con.execute("insert or replace into meta values ('trigram', ?)", ("1" if trigram else "0",))
    con.commit()
    con.close()
    build_search(info_path, db_path, progress, trigram)


class IndexDB:
    def __init__(self, db_path: Path, info_path: Path):
        self.db_path = db_path
        self.info_path = info_path
        self._con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, check_same_thread=False)
        self._shards: list[tuple[int, int, sqlite3.Connection]] | None = None
        self._lock = threading.Lock()
        self._sections: list[Section] | None = None

    def close(self) -> None:
        self._con.close()
        for _a, _b, con in self._shards or []:
            con.close()

    # ---------- structure ----------
    def meta(self) -> dict[str, str]:
        return dict(self._con.execute("select key, value from meta"))

    def sections(self) -> list[Section]:
        if self._sections is None:
            self._sections = [Section(id=r[0], parent_id=r[1], name=r[2], kind=r[3], level=r[4], start=r[5],
                                      end=r[6], line_count=r[7], uue=bool(r[8]))
                              for r in self._con.execute("select * from sections order by id")]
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
        if self._shards is not None:
            return True
        p = search_db_path(self.db_path)
        if not p.exists():
            return False
        import json
        with self._lock:
            if self._shards is None:
                man = json.loads(p.read_text())
                self._shards = [(sh["first"], sh["last"], sqlite3.connect(
                    f"file:{self.db_path.with_name(sh['file'])}?mode=ro", uri=True, check_same_thread=False))
                    for sh in man["shards"]]
        return True

    def _shard_for(self, section_id: int):
        for first, last, con in self._shards:
            if first <= section_id <= last:
                return con
        return self._shards[0][2]

    def _offsets(self, section_id: int) -> array | None:
        if not self.search_ready():
            return None
        row = self._shard_for(section_id).execute("select offsets from line_offsets where section_id=?",
                                                  (section_id,)).fetchone()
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

    def search(self, q: str, mode: Literal["word", "contains"] = "word",
               section_ids: list[int] | None = None, limit: int = 500) -> list[Hit]:
        q = q.strip()
        if not q:
            return []
        if not self.search_ready():
            raise SearchNotReady("The search index for this cpinfo is still being built.")
        hits: list[Hit] = []
        for first, last, con in self._shards:
            if section_ids is not None and not any(first <= x <= last for x in section_ids):
                continue
            hits += self._search_shard(con, q, mode, section_ids, limit - len(hits))
            if len(hits) >= limit:
                break
        return hits

    def _search_shard(self, con, q: str, mode: str, section_ids, limit: int) -> list[Hit]:
        if mode == "word":
            pat = re.compile(r"(?<![\w])" + r"\s+".join(map(re.escape, q.split())) + r"(?![\w])", re.I)
            sql = "select c.id, c.section_id, c.first_line, c.text from fts_word f join chunk_text c on c.id=f.rowid " \
                  "where fts_word match ?"
            params: list = ['"' + q.replace('"', '""') + '"']
        else:
            pat = re.compile(re.escape(q), re.I)
            has_tri = con.execute("select 1 from sqlite_master where name='fts_tri'").fetchone() is not None
            if has_tri and len(q) >= 3:
                sql = "select c.id, c.section_id, c.first_line, c.text from fts_tri f join chunk_text c " \
                      "on c.id=f.rowid where fts_tri match ?"
                params = ['"' + q.replace('"', '""') + '"']
            else:
                sql = "select id, section_id, first_line, text from chunk_text c where instr(lower(text), lower(?)) > 0"
                params = [q]
        if section_ids is not None:
            if not section_ids:
                return []
            sql += f" and c.section_id in ({','.join('?' * len(section_ids))})"
            params += list(section_ids)
        sql += " order by c.id"
        hits: list[Hit] = []
        for _cid, sid, first, text in con.execute(sql, params):
            for i, line in enumerate(text.split("\n")):
                if pat.search(line):
                    hits.append(Hit(sid, first + i, _snippet(line, pat)))
                    if len(hits) >= limit:
                        return hits
        return hits


def _snippet(line: str, pat: re.Pattern, width: int = 240) -> str:
    m = pat.search(line)
    start = max(0, m.start() - width // 3) if m and len(line) > width else 0
    seg = line[start:start + width]
    return pat.sub(lambda mm: "\x02" + mm.group(0) + "\x03", seg)
