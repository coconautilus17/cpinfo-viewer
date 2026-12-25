"""NUL-padded logs: a log truncated while its writer kept its old offset holds a long run of NUL bytes before (or
between) its text. Such a file is text, its NUL runs carry nothing, and they must not count against the ratio limit.

RUN bytes of NUL or more in a row are a run. is_binary() looks past runs; Stripper drops them from a stream, leaving
one marker line per run; counted() is a chunk's size without its runs, for the unpack budgets. Archive streams (tar
pads with NULs) are only counted, never stripped: stripping is for the files taken out of them.
"""
from __future__ import annotations

import re
from pathlib import Path

RUN = 4096
PEEK = 8192                # bytes of text, past the runs, that decide binary or not
SCAN_LIMIT = 64 << 20      # how far is_binary reads looking for text
_RUNS = re.compile(rb"\x00{%d,}" % RUN)
_ANY = re.compile(rb"\x00+")


def _size(n: int) -> str:
    for unit, k in (("GB", 1 << 30), ("MB", 1 << 20), ("KB", 1 << 10)):
        if n >= k:
            return f"{n / k:.1f} {unit}"
    return f"{n} bytes"


def marker(n: int) -> bytes:
    return f"\n[cpinfo-viewer: {_size(n)} of NUL bytes removed]\n".encode()


def counted(chunk: bytes) -> int:
    """The chunk's size without its NUL runs (a run cut by the chunk edge counts as text)."""
    if b"\x00" * RUN not in chunk:
        return len(chunk)
    return len(_RUNS.sub(b"", chunk))


def is_binary(p: Path) -> bool:
    """Binary when a NUL is left in the first PEEK bytes of text once NUL runs are skipped (a stray NUL inside text
    still makes a file binary, as before); a file with no text in its first SCAN_LIMIT bytes is binary."""
    kept = b""
    pending = 0           # NULs at the end of what was read, maybe the start of a run
    read = 0
    with open(p, "rb") as f:
        while len(kept) < PEEK and read < SCAN_LIMIT:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            read += len(chunk)
            for part in re.split(rb"(\x00+)", chunk):
                if not part:
                    continue
                if part[0] == 0:
                    pending += len(part)
                    continue
                if pending:
                    if pending < RUN and kept:
                        return True                  # a short NUL run inside text
                    pending = 0
                kept += part
                if len(kept) >= PEEK:
                    break
    return not kept


class Stripper:
    """Feed chunks, get them back without NUL runs; each run becomes one marker line. Short NUL runs pass through."""

    def __init__(self):
        self.pending = 0
        self.removed = 0
        self.text = 0          # bytes that were not NUL

    def _flush(self) -> bytes:
        n, self.pending = self.pending, 0
        if n >= RUN:
            self.removed += n
            return marker(n)
        return b"\x00" * n

    def feed(self, chunk: bytes) -> bytes:
        if not self.pending and b"\x00" not in chunk:
            self.text += len(chunk)
            return chunk
        out = []
        for part in re.split(rb"(\x00+)", chunk):
            if not part:
                continue
            if part[0] == 0:
                self.pending += len(part)
            else:
                if self.pending:
                    out.append(self._flush())
                self.text += len(part)
                out.append(part)
        return b"".join(out)

    def close(self) -> bytes:
        return self._flush() if self.pending else b""


def copy(fi, fo, chunk_size: int, on_written=None) -> int:
    """Copy a member's bytes from fi to fo without NUL runs; on_written(n) after each write (for a budget).
    A member that is nothing but NULs is written empty (not as a lone marker, which would pass for text).
    Returns the bytes removed."""
    s = Stripper()
    while chunk := fi.read(chunk_size):
        out = s.feed(chunk)
        if out:
            fo.write(out)
            if on_written:
                on_written(len(out))
    tail = s.close()
    if not s.text:
        fo.seek(0)
        fo.truncate()
        return s.removed
    if tail:
        fo.write(tail)
        if on_written:
            on_written(len(tail))
    return s.removed
