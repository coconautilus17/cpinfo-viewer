"""The section store: every entry's text kept once on the whole server, by content.

An entry's text (what used to be its cpinfo.info) is cut at section edges: a section of PIECE_MIN bytes or more
stands alone, smaller neighbours are grouped into runs of up to RUN_MAX. Each of those is cut again by content, after
a line whose checksum ends in CUT_BITS zero bits, so two texts that differ in a few lines (the same table after an
IPS update, a log that grew) share every piece but the ones around the difference. Each piece is stored once, under its sha256, compressed with zstd in BLOCK-sized blocks behind a block table, so reading a page
unpacks one block. The entry keeps a map (text.json: [start, end, hash] covering the same byte offsets the file
had), so sections, line offsets and everything built on them read exactly as they did from the file.

Pieces are counted (refs.db): one count per place an entry uses one, released when the entry goes. The counts are
rebuilt from every entry's map at startup (reconcile), so a crash between two steps cannot leak or lose a piece.

One BlockCache of unpacked blocks is shared by every reader in the process, capped in bytes, least recently used
dropped first; it lives in memory only.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import struct
import threading
import uuid
import zlib
from array import array
from bisect import bisect_right
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Iterator

import zstandard

BLOCK = 1 << 20          # unpacked bytes per compressed block
PIECE_MIN = 64 << 10     # a section this large is a piece of its own (and can be shared)
RUN_MAX = 1 << 20        # smaller sections are grouped into pieces of up to this size
# Measured on 24 entries (4.7 GB of text): whole sections 557 MB on disk, pieces of about 16 KB 486, 64 KB 318,
# 128 KB 273, 256 KB 263. Smaller pieces share more text but lose it again to compression and to the file system.
CUT_MIN, CUT_BITS, CUT_MAX = 64 << 10, 10, 512 << 10      # about 128 KB for lines of 60 to 100 bytes
CUT_WINDOW = 8 << 20
MAP_VERSION = 2          # 1: pieces were whole sections and runs
LEVEL = 3                # zstd level: measured 7% smaller than zlib 6, 7x faster to write, 4x faster to read
MAGIC = b"CPVS\x01"
HEAD = struct.Struct("<QII")    # unpacked length, block size, number of blocks
TEXT_MAP = "text.json"
_tls = threading.local()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _dctx() -> zstandard.ZstdDecompressor:
    d = getattr(_tls, "d", None)
    if d is None:
        d = _tls.d = zstandard.ZstdDecompressor()
    return d


class BlockCache:
    """Unpacked blocks keyed by (hash, block number), shared by the whole process; at most max_bytes."""

    def __init__(self, max_bytes: int):
        self.max_bytes = max(0, int(max_bytes))
        self.bytes = 0
        self.hits = self.misses = 0
        self._d: OrderedDict[tuple[str, int], bytes] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple[str, int]) -> bytes | None:
        with self._lock:
            b = self._d.get(key)
            if b is None:
                self.misses += 1
                return None
            self._d.move_to_end(key)
            self.hits += 1
            return b

    def put(self, key: tuple[str, int], data: bytes) -> None:
        if len(data) > self.max_bytes:
            return
        with self._lock:
            if key in self._d:
                return
            self._d[key] = data
            self.bytes += len(data)
            while self.bytes > self.max_bytes:
                _k, old = self._d.popitem(last=False)
                self.bytes -= len(old)

    def stats(self) -> dict:
        with self._lock:
            n = self.hits + self.misses
            return {"max_bytes": self.max_bytes, "bytes": self.bytes, "blocks": len(self._d), "hits": self.hits,
                    "misses": self.misses, "hit_rate": round(self.hits / n, 3) if n else None}


class Store:
    """Pieces under root/<aa>/<hash>, counted in root/refs.db. Thread-safe; one Store per data folder per process
    (index workers in other processes only read)."""

    def __init__(self, root: Path, cache: BlockCache | None = None, readonly: bool = False):
        self.root = Path(root)
        self.cache = cache or BlockCache(64 << 20)
        self._tables: OrderedDict[str, tuple[int, array]] = OrderedDict()   # hash -> (length, block offsets)
        self._tlock = threading.Lock()
        self._lock = threading.Lock()   # counts and file creation/removal
        self._con: sqlite3.Connection | None = None
        if not readonly:
            self.root.mkdir(parents=True, exist_ok=True)
            self._con = sqlite3.connect(self.root / "refs.db", check_same_thread=False)
            self._con.executescript("pragma journal_mode=wal; pragma synchronous=normal;"
                                    "create table if not exists refs(hash text primary key, n integer, raw integer,"
                                    " stored integer)")

    def close(self) -> None:
        if self._con is not None:
            self._con.close()
            self._con = None

    def path(self, h: str) -> Path:
        return self.root / h[:2] / h

    # ---------- writing ----------
    def put(self, data: bytes) -> str:
        """Store data (once on the server) and count one more use of it. Returns its hash."""
        return self._put(digest(data), lambda fo: _write_blob(fo, data))

    def _put(self, h: str, write) -> str:
        final = self.path(h)
        with self._lock:
            if final.exists():
                self._count(h, +1)
                return h
        final.parent.mkdir(parents=True, exist_ok=True)
        tmp = final.with_name(f".{h}.{uuid.uuid4().hex}.tmp")
        try:
            with open(tmp, "wb") as fo:          # compress outside the lock: other puts go on meanwhile
                raw, stored = write(fo)
            with self._lock:
                if final.exists():
                    tmp.unlink()
                else:
                    os.replace(tmp, final)
                self._count(h, +1, raw, stored)
        finally:
            tmp.unlink(missing_ok=True)
        return h

    def _count(self, h: str, by: int, raw: int | None = None, stored: int | None = None) -> None:
        if raw is None:
            raw, stored = self.size(h), self.path(h).stat().st_size
        self._con.execute("insert into refs values (?,?,?,?) on conflict(hash) do update set n=n+excluded.n",
                          (h, by, raw, stored))
        self._con.commit()

    def release(self, hashes) -> None:
        """One use fewer of each hash (a hash listed twice loses two); a piece nobody uses is deleted."""
        with self._lock:
            for h, k in Counter(hashes).items():
                row = self._con.execute("select n from refs where hash=?", (h,)).fetchone()
                n = (row[0] if row else 0) - k
                if n > 0:
                    self._con.execute("update refs set n=? where hash=?", (n, h))
                else:
                    self._con.execute("delete from refs where hash=?", (h,))
                    self.path(h).unlink(missing_ok=True)
                    with self._tlock:
                        self._tables.pop(h, None)
            self._con.commit()

    def reconcile(self, used: Counter) -> set[str]:
        """Make the counts match `used` (hash -> uses, from every entry's map): delete pieces no entry uses and
        half-written files. Returns the hashes some entry uses that are missing on disk."""
        with self._lock:
            have = {p.name: p for p in self.root.glob("??/*") if p.is_file()}
            for p in self.root.glob("??/.*.tmp"):
                p.unlink(missing_ok=True)
            for h, p in have.items():
                if h.startswith(".") or h not in used:
                    p.unlink(missing_ok=True)
            known = {h: (raw, stored) for h, raw, stored in self._con.execute("select hash, raw, stored from refs")}
            self._con.execute("delete from refs")
            missing = set()
            for h, n in used.items():
                if h not in have:
                    missing.add(h)
                    continue
                stored = have[h].stat().st_size
                raw, was = known.get(h, (0, -1))
                self._con.execute("insert into refs values (?,?,?,?)", (h, n, raw if was == stored else self.size(h), stored))
            self._con.commit()
            with self._tlock:
                self._tables.clear()
            return missing

    def refs(self, h: str) -> int:
        with self._lock:
            row = self._con.execute("select n from refs where hash=?", (h,)).fetchone()
        return row[0] if row else 0

    def totals(self) -> dict:
        """pieces, uses, unpacked bytes stored, bytes on disk, and the bytes the uses would take unshared."""
        with self._lock:
            r = self._con.execute("select count(*), coalesce(sum(n),0), coalesce(sum(raw),0), coalesce(sum(stored),0),"
                                  " coalesce(sum(raw*n),0), coalesce(sum(stored*n),0) from refs").fetchone()
        return dict(zip(("pieces", "uses", "raw_bytes", "stored_bytes", "raw_bytes_unshared",
                         "stored_bytes_unshared"), r))

    def stored_size(self, h: str) -> int:
        try:
            return self.path(h).stat().st_size
        except OSError:
            return 0

    # ---------- reading ----------
    def _table(self, h: str) -> tuple[int, array]:
        with self._tlock:
            t = self._tables.get(h)
            if t is not None:
                self._tables.move_to_end(h)
                return t
        with open(self.path(h), "rb") as f:
            if f.read(len(MAGIC)) != MAGIC:
                raise ValueError(f"not a stored piece: {h}")
            length, _bs, n = HEAD.unpack(f.read(HEAD.size))
            offs = array("Q")
            offs.frombytes(f.read(8 * (n + 1)))
        base = len(MAGIC) + HEAD.size + 8 * (n + 1)
        t = (length, array("Q", (base + o for o in offs)))
        with self._tlock:
            self._tables[h] = t
            while len(self._tables) > 32768:
                self._tables.popitem(last=False)
        return t

    def size(self, h: str) -> int:
        return self._table(h)[0]

    def block(self, h: str, i: int) -> bytes:
        key = (h, i)
        b = self.cache.get(key)
        if b is None:
            _n, offs = self._table(h)
            with open(self.path(h), "rb") as f:
                f.seek(offs[i])
                b = _dctx().decompress(f.read(offs[i + 1] - offs[i]))
            self.cache.put(key, b)
        return b

    def read(self, h: str, start: int, end: int) -> bytes:
        length = self.size(h)
        start, end = max(0, start), min(end, length)
        if end <= start:
            return b""
        first, last = start // BLOCK, (end - 1) // BLOCK
        parts = [self.block(h, i) for i in range(first, last + 1)]
        if len(parts) == 1:
            return parts[0][start - first * BLOCK:end - first * BLOCK]
        joined = b"".join(parts)
        return joined[start - first * BLOCK:end - first * BLOCK]


def _write_blob(fo, data: bytes) -> tuple[int, int]:
    """Write MAGIC, header, block table and the zstd blocks of data. Returns (unpacked length, bytes written)."""
    mv, cctx = memoryview(data), zstandard.ZstdCompressor(level=LEVEL)
    blocks = [cctx.compress(mv[i:i + BLOCK]) for i in range(0, len(data), BLOCK)]
    offs = array("Q", [0])
    for c in blocks:
        offs.append(offs[-1] + len(c))
    head = MAGIC + HEAD.pack(len(data), BLOCK, len(blocks)) + offs.tobytes()
    fo.write(head)
    for c in blocks:
        fo.write(c)
    return len(data), len(head) + offs[-1]


# ---------- an entry's text ----------
def pieces_for(bounds: list[int]) -> list[tuple[int, int]]:
    """Cut the text at section edges (sorted offsets from 0 to the size): large spans alone, small ones grouped."""
    out: list[tuple[int, int]] = []
    run: tuple[int, int] | None = None
    for a, z in zip(bounds, bounds[1:]):
        if z <= a:
            continue
        if z - a >= PIECE_MIN:
            if run:
                out.append(run)
                run = None
            out.append((a, z))
        elif run and z - run[0] <= RUN_MAX:
            run = (run[0], z)
        else:
            if run:
                out.append(run)
            run = (a, z)
    if run:
        out.append(run)
    return out


def chunks(read, start: int, end: int) -> Iterator[bytes]:
    """The text start..end (read(a, z) gives its bytes) cut by content into CUT_MIN..CUT_MAX bytes: where depends on
    the lines around the cut only."""
    mask, crc = (1 << CUT_BITS) - 1, zlib.crc32
    buf, pos, a = b"", start, 0
    while True:
        while pos < end and len(buf) - a <= CUT_MAX:              # a cut is decided with CUT_MAX bytes in view
            more = read(pos, min(end, pos + CUT_WINDOW))
            if not more:
                raise OSError("the text ended before its expected length")
            pos += len(more)
            buf, a = buf[a:] + more, 0
        left = len(buf) - a
        if left <= CUT_MIN:
            if left:
                yield buf[a:]
            return
        lim = cut = min(a + CUT_MAX, len(buf))
        p = buf.find(b"\n", a + CUT_MIN, lim) + 1
        while p:
            q = buf.find(b"\n", p, lim) + 1
            if q and not crc(buf[p:q]) & mask:
                cut = q
                break
            p = q
        yield buf[a:cut]
        a = cut


def _store_cut(store: Store, read, spans) -> list[list]:
    """Store the spans of a text, each cut by content; returns the map [[start, end, hash], ...]. On failure the
    pieces stored so far are released again."""
    done: list[list] = []
    try:
        for a, z in spans:
            for c in chunks(read, a, z):
                done.append([a, a + len(c), store.put(c)])
                a += len(c)
    except BaseException:
        store.release([h for _, _, h in done])
        raise
    return done


def store_file(store: Store, path: Path, bounds: list[int]) -> list[list]:
    """Store a text file as pieces, its sections starting at `bounds`; returns the map."""
    size = path.stat().st_size
    bounds = sorted({0, size, *(b for b in bounds if 0 <= b <= size)})
    with open(path, "rb") as f:
        def read(a: int, z: int) -> bytes:
            f.seek(a)
            return f.read(z - a)
        return _store_cut(store, read, pieces_for(bounds))


def recut(store: Store, size: int, pieces: list[list]) -> list[list]:
    """The map a text stored by an earlier version (its pieces whole sections and runs) gets when it is cut by
    content. The old pieces stay counted: release them once nothing reads them."""
    old = PiecedText(Store(store.root, BlockCache(4 << 20), readonly=True), size, pieces)     # not the shared cache
    return _store_cut(store, old.read, [(a, z) for a, z, _ in pieces])


def write_map(entry_dir: Path, size: int, pieces: list[list]) -> None:
    tmp = entry_dir / (TEXT_MAP + ".building")
    tmp.write_text(json.dumps({"v": MAP_VERSION, "size": size, "pieces": pieces}))
    tmp.replace(entry_dir / TEXT_MAP)


def read_map(entry_dir: Path) -> dict | None:
    try:
        return json.loads((entry_dir / TEXT_MAP).read_text())
    except (OSError, ValueError):
        return None


def map_hashes(entry_dir: Path) -> list[str]:
    m = read_map(entry_dir)
    return [h for _, _, h in m["pieces"]] if m else []


class FileText:
    """An entry's text read from a plain file (entries from before the store, and indexes being built)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    @property
    def size(self) -> int:
        return self.path.stat().st_size

    def read(self, start: int, end: int) -> bytes:
        with open(self.path, "rb") as f:
            f.seek(start)
            return f.read(max(0, end - start))


class PiecedText:
    """An entry's text read through the store, at the byte offsets the file had."""

    def __init__(self, store: Store, size: int, pieces: list[list]):
        self.store, self.size, self.pieces = store, size, pieces
        self._starts = [p[0] for p in pieces]

    def read(self, start: int, end: int) -> bytes:
        start, end = max(0, start), min(end, self.size)
        out: list[bytes] = []
        i = max(0, bisect_right(self._starts, start) - 1)
        while start < end and i < len(self.pieces):
            a, z, h = self.pieces[i]
            if z > start:
                out.append(self.store.read(h, start - a, min(end, z) - a))
                start = min(end, z)
            i += 1
        return b"".join(out)

    def hashes(self) -> list[str]:
        return [h for _, _, h in self.pieces]


def open_text(entry_dir: Path, store: Store | None):
    """The entry's text: its map through the store, or its cpinfo.info from before the store."""
    m = read_map(entry_dir) if store is not None else None
    if m is not None:
        return PiecedText(store, m["size"], m["pieces"])
    return FileText(entry_dir / "cpinfo.info")


def spec_of(text) -> tuple:
    """A picklable description of a text, for index workers in other processes."""
    if isinstance(text, PiecedText):
        return ("store", str(text.store.root), text.size, text.pieces)
    return ("file", str(text.path))


def from_spec(spec: tuple, cache_bytes: int = 64 << 20):
    if spec[0] == "file":
        return FileText(Path(spec[1]))
    return PiecedText(Store(Path(spec[1]), BlockCache(cache_bytes), readonly=True), spec[2], spec[3])


def iter_lines(text, start: int, end: int, window: int = 256 << 10) -> Iterator[bytes]:
    """The lines of text[start:end], each with its newline (the last may have none)."""
    pos, rest = start, b""
    while pos < end:
        b = text.read(pos, min(end, pos + window))
        if not b:
            break
        pos += len(b)
        b = rest + b
        lines = b.split(b"\n")
        rest = lines.pop()
        for ln in lines:
            yield ln + b"\n"
    if rest:
        yield rest
