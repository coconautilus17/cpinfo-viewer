"""Turn an uploaded file (.info, .cpinfo, .gz, .tar.gz/.tgz, .tar) into a plain cpinfo text file."""
from __future__ import annotations

import gzip
import shutil
import re
import tarfile
import zlib
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import nulruns as nul
from .config import Settings

CHUNK = 1024 * 1024
BANNER = b"Check Point Support Information"
L1 = b"=" * 46
RATIO_FLOOR = 64 * 1024  # don't judge the ratio of tiny files
DISK_RESERVE = 1 << 30   # an unpack stops before the data disk has less than this free (NUL runs are not budgeted)


class FormatError(Exception):
    """The upload is not a usable cpinfo (with a message fit to show the user)."""


@dataclass
class Materialized:
    info_path: Path | None
    extras: list[Path] = field(default_factory=list)
    kind: str = "cpinfo"          # "cpinfo", or "cpview" for a CPView history database uploaded on its own
    domain_archives: list[Path] = field(default_factory=list)   # extras holding an MDS's customers/<server>/ files
    vs_archives: list[Path] = field(default_factory=list)       # extras holding a VSX's per-VS files (vs/<id>/...)
    origins: dict[str, list[int]] = field(default_factory=dict)  # extras name -> its position in the upload's tar,
    # then in the archive found there, ... (open_member reads it back)


def _looks_like_cpinfo(head: bytes) -> bool:
    return BANNER in head or any(line.rstrip() == L1 for line in head.splitlines())


def _is_gzip(p: Path) -> bool:
    with open(p, "rb") as f:
        return f.read(2) == b"\x1f\x8b"


def _raw_tell(f) -> int:
    """Bytes read so far from the file under a gzip or tar stream (for progress)."""
    while hasattr(f, "fileobj") and f.fileobj is not None and f.fileobj is not f:
        f = f.fileobj
    try:
        return f.tell()
    except (OSError, ValueError, AttributeError):
        return 0


class _Gunzip:
    """The unpacked bytes of a gzip file as a stream, held to the upload limits. NUL runs do not count towards
    max_ratio (a NUL-padded debug log compresses far past it); raw_cap bounds what comes out whatever it holds
    (default: the free disk of folder less DISK_RESERVE)."""

    def __init__(self, src: Path, folder: Path, max_ratio: int, raw_cap: int | None = None,
                 progress: Callable[[float], None] | None = None):
        self.compressed = max(src.stat().st_size, 1)
        self.raw_cap = shutil.disk_usage(folder).free - DISK_RESERVE if raw_cap is None else raw_cap
        self.max_ratio, self.progress = max_ratio, progress
        self.out = self.raw = 0
        self.f = gzip.open(src, "rb")

    def read(self, n: int = CHUNK) -> bytes:
        try:
            chunk = self.f.read(n)
        except (EOFError, OSError, zlib.error) as e:
            raise FormatError(f"The gzip file is truncated or corrupt ({e}).") from e
        self.out += nul.counted(chunk)              # a NUL-padded log inside costs nothing
        self.raw += len(chunk)
        if self.raw > self.raw_cap:
            raise FormatError("Unpacking would fill the disk (less than 1 GB would be left free); "
                              "refusing to unpack.")
        if self.progress:
            self.progress(min(_raw_tell(self.f) / self.compressed, 1.0))
        if self.out > RATIO_FLOOR and self.out / self.compressed > self.max_ratio:
            raise FormatError(f"Decompressed size exceeds {self.max_ratio}x the upload (ratio limit); "
                              "refusing to unpack.")
        return chunk

    def close(self) -> None:
        self.f.close()


def _gunzip(src: Path, dst: Path, max_ratio: int, progress: Callable[[float], None] | None = None,
            raw_cap: int | None = None) -> None:
    """Unpack a gzip file to dst, under _Gunzip's limits; nothing is left behind when it fails."""
    fi = _Gunzip(src, dst.parent, max_ratio, raw_cap, progress)
    try:
        with open(dst, "wb") as fo:
            while chunk := fi.read(CHUNK):
                fo.write(chunk)
    except FormatError:
        dst.unlink(missing_ok=True)
        raise
    finally:
        fi.close()


def _head(p: Path, n: int) -> bytes:
    """The first n bytes of a file, unpacked when it is a gzip."""
    try:
        with (gzip.open(p, "rb") if _is_gzip(p) else open(p, "rb")) as f:
            return f.read(n)
    except (EOFError, OSError, zlib.error) as e:
        raise FormatError(f"The gzip file is truncated or corrupt ({e}).") from e


def _safe_member_path(name: str) -> PurePosixPath | None:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        return None
    return p


NESTED = (".info.tar.gz", ".info.tgz", ".info.gz")   # a cpinfo archive inside a tar (the MDS collection script)


def _tar_has(p: Path, rx: str) -> bool:
    """Whether a tar.gz's first 200 member names match rx."""
    try:
        with tarfile.open(p, "r:*") as tf:
            return any(re.search(rx, m.name) for m in tf.getmembers()[:200])
    except (tarfile.TarError, OSError, EOFError, zlib.error):
        return False


def _has_customers(p: Path) -> bool:
    """A tar.gz holding an MDS's per-domain files (paths with /customers/<server>/)."""
    return _tar_has(p, r"customers/")


def _has_vs(p: Path) -> bool:
    """A tar.gz holding a VSX's per-VS files from cpinfo_collect.sh (vs/<id>/cmd/, vs/<id>/files/)."""
    return _tar_has(p, r"^(\./)?vs/\d+/(cmd|files)/")


def _members(tf: tarfile.TarFile, taken: set[str]):
    """The files of an upload's tar, as an entry keeps them: yields (position in the tar, name among the extras,
    first bytes, stream of the rest, what it is: "info" (the cpinfo), "nested" (an archive holding it) or "extra").
    taken: extras names in use; a name already taken gets its folders in front."""
    found = False
    for i, m in enumerate(tf):
        rel = _safe_member_path(m.name) if m.isreg() else None
        fi = tf.extractfile(m) if rel is not None else None
        if fi is None:
            continue
        if not found and rel.name.endswith(NESTED):
            found = True
            yield i, rel.name, b"", fi, "nested"
            continue
        head = fi.read(4096)
        if not found and (rel.name.endswith((".info", ".cpinfo")) or _looks_like_cpinfo(head)):
            found = True
            yield i, rel.name, head, fi, "info"
            continue
        name = rel.name if rel.name not in taken else "_".join(rel.parts)
        taken.add(name)
        yield i, name, head, fi, "extra"


def _untar(tf: tarfile.TarFile, entry_dir: Path, settings: Settings, tell: Callable[[], None],
           taken: set[str]) -> Materialized:
    extras_dir = entry_dir / "extras"
    m = Materialized(None)
    for i, name, head, fi, what in _members(tf, taken):
        tell()
        if what == "nested":
            nested = entry_dir / ".nested"
            with open(nested, "wb") as fo:
                shutil.copyfileobj(fi, fo, CHUNK)
            try:
                inner = materialize(nested, entry_dir, settings, _taken=taken)
            finally:
                nested.unlink(missing_ok=True)
            m.info_path = inner.info_path
            m.extras += inner.extras
            m.origins.update({k: [i, *chain] for k, chain in inner.origins.items()})
            continue
        dst = entry_dir / "cpinfo.info" if what == "info" else extras_dir / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(dst, "wb") as fo:
            fo.write(head)
            shutil.copyfileobj(fi, fo, CHUNK)
        if what == "info":
            m.info_path = dst
            continue
        if dst not in m.extras:
            m.extras.append(dst)
        m.origins[name] = [i]
        if name.endswith((".tgz", ".tar.gz")) and _has_customers(dst):
            m.domain_archives.append(dst)
        elif name.endswith((".tgz", ".tar.gz")) and _has_vs(dst):
            m.vs_archives.append(dst)
    if m.info_path is None:
        raise FormatError("No cpinfo file found inside the archive.")
    return m


def materialize(original: Path, entry_dir: Path, settings: Settings,
                progress: Callable[[float], None] | None = None, _taken: set[str] | None = None) -> Materialized:
    """Unpack an upload into entry_dir: cpinfo.info and extras/. A .tar.gz is read from its gzip stream, so the
    archive never lies unpacked on the disk. progress(0..1), by bytes read. When it fails, what it wrote is removed."""
    entry_dir.mkdir(parents=True, exist_ok=True)
    report = progress or (lambda _p: None)
    try:
        head = _head(original, 64 * 1024)
        if head.startswith(b"SQLite format 3\x00"):
            return Materialized(None, [], kind="cpview")
        zipped = _is_gzip(original)
        if head[257:262] == b"ustar":
            size = max(original.stat().st_size, 1)
            src = _Gunzip(original, entry_dir, settings.max_ratio, progress=report) if zipped else open(original, "rb")
            try:
                with tarfile.open(fileobj=src, mode="r|" if zipped else "r:", bufsize=CHUNK) as tf:
                    result = _untar(tf, entry_dir, settings, (lambda: None) if zipped else
                                    lambda: report(min(src.tell() / size, 1.0)), set() if _taken is None else _taken)
                while zipped and src.read(CHUNK):       # to the end: its checksum says whether it came whole
                    pass
            except tarfile.TarError as e:
                raise FormatError(f"The tar archive is truncated or corrupt ({e}).") from e
            finally:
                src.close()
        else:
            if not _looks_like_cpinfo(head):
                raise FormatError("This does not look like a cpinfo file (no cpinfo banner or section markers).")
            dst = entry_dir / "cpinfo.info"
            if zipped:
                _gunzip(original, dst, settings.max_ratio, report)
            else:
                shutil.copyfile(original, dst)
            result = Materialized(dst)
        with open(result.info_path, "rb") as f:
            if not _looks_like_cpinfo(f.read(64 * 1024)):
                raise FormatError("The archive's .info file does not look like a cpinfo.")
        report(1.0)
        return result
    except FormatError:
        (entry_dir / "cpinfo.info").unlink(missing_ok=True)
        shutil.rmtree(entry_dir / "extras", ignore_errors=True)
        raise


# ---------- reading a file back from the upload ----------
@contextmanager
def open_member(original: Path, chain: list[int]):
    """One file of an upload, by its Materialized.origins chain: yields (stream, size)."""
    with open(original, "rb") as f:
        with _descend(f, original.stat().st_size, chain) as found:
            yield found


@contextmanager
def _descend(f, size: int, chain: list[int]):
    if not chain:
        yield f, size
        return
    with tarfile.open(fileobj=f, mode="r:*") as tf:
        m = next((m for i, m in enumerate(tf) if i == chain[0]), None)
        if m is None:
            raise KeyError(f"No file {chain[0]} in the upload")
        with _descend(tf.extractfile(m), m.size, chain[1:]) as found:
            yield found


def locate(original: Path, same: Callable = lambda name, head, fi: True) -> dict[str, list[int]]:
    """Materialized.origins of an upload unpacked earlier, without writing anything. same(name, first bytes, stream of
    the rest) may leave a file out."""
    def walk(f, taken: set[str]) -> dict[str, list[int]]:
        out: dict[str, list[int]] = {}
        with tarfile.open(fileobj=f, mode="r:*") as tf:
            for i, name, _head, fi, what in _members(tf, taken):
                if what == "extra":
                    if same(name, _head, fi):
                        out[name] = [i]
                    else:
                        out.pop(name, None)
                elif what == "nested":
                    fi.seek(0)
                    try:
                        out.update({k: [i, *c] for k, c in walk(fi, taken).items()})
                    except tarfile.ReadError:
                        pass                     # a cpinfo gzipped on its own: no other files in it
        return out
    try:
        with open(original, "rb") as f:
            return walk(f, set())
    except (tarfile.TarError, OSError, EOFError, zlib.error):
        return {}
