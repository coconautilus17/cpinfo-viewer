"""Turn an uploaded file (.info, .cpinfo, .gz, .tar.gz/.tgz, .tar) into a plain cpinfo text file."""
from __future__ import annotations

import gzip
import shutil
import re
import tarfile
import zlib
from collections.abc import Callable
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


def _looks_like_cpinfo(head: bytes) -> bool:
    return BANNER in head or any(line.rstrip() == L1 for line in head.splitlines())


def _is_gzip(p: Path) -> bool:
    with open(p, "rb") as f:
        return f.read(2) == b"\x1f\x8b"


def _is_tar(p: Path) -> bool:
    with open(p, "rb") as f:
        f.seek(257)
        return f.read(5) == b"ustar"


def _raw_tell(f) -> int:
    """Bytes read so far from the file under a gzip or tar stream (for progress)."""
    while hasattr(f, "fileobj") and f.fileobj is not None and f.fileobj is not f:
        f = f.fileobj
    try:
        return f.tell()
    except (OSError, ValueError, AttributeError):
        return 0


def _gunzip(src: Path, dst: Path, max_ratio: int, progress: Callable[[float], None] | None = None,
            raw_cap: int | None = None) -> None:
    """NUL runs do not count towards max_ratio (a NUL-padded debug log compresses far past it); raw_cap bounds
    what is written whatever it holds (default: the free disk less DISK_RESERVE)."""
    compressed = max(src.stat().st_size, 1)
    if raw_cap is None:
        raw_cap = shutil.disk_usage(dst.parent).free - DISK_RESERVE
    out = raw = 0
    try:
        with gzip.open(src, "rb") as fi, open(dst, "wb") as fo:
            while chunk := fi.read(CHUNK):
                fo.write(chunk)
                out += nul.counted(chunk)              # a NUL-padded log inside costs nothing
                raw += len(chunk)
                if raw > raw_cap:
                    raise FormatError("Unpacking would fill the disk (less than 1 GB would be left free); "
                                      "refusing to unpack.")
                if progress:
                    progress(min(_raw_tell(fi) / compressed, 1.0))
                if out > RATIO_FLOOR and out / compressed > max_ratio:
                    raise FormatError(
                        f"Decompressed size exceeds {max_ratio}x the upload (ratio limit); refusing to unpack.")
    except (EOFError, OSError, zlib.error) as e:
        dst.unlink(missing_ok=True)
        raise FormatError(f"The gzip file is truncated or corrupt ({e}).") from e
    except FormatError:
        dst.unlink(missing_ok=True)
        raise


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


def _untar(src: Path, entry_dir: Path, settings: Settings,
           progress: Callable[[float], None] | None = None) -> Materialized:
    extras_dir = entry_dir / "extras"
    info: Path | None = None
    extras: list[Path] = []
    domain_archives: list[Path] = []
    vs_archives: list[Path] = []
    try:
        size = max(src.stat().st_size, 1)
        with tarfile.open(src, "r:*") as tf:
            for m in tf:
                if progress:
                    progress(min(_raw_tell(tf.fileobj) / size, 1.0))
                if not m.isreg():
                    continue
                rel = _safe_member_path(m.name)
                if rel is None:
                    continue
                fi = tf.extractfile(m)
                if fi is None:
                    continue
                if info is None and rel.name.endswith(NESTED):
                    nested = entry_dir / ".nested"
                    with open(nested, "wb") as fo:
                        shutil.copyfileobj(fi, fo, CHUNK)
                    try:
                        inner = materialize(nested, entry_dir, settings)
                    finally:
                        nested.unlink(missing_ok=True)
                    info = inner.info_path
                    extras += inner.extras
                    continue
                head = fi.read(4096)
                is_info = info is None and (
                    rel.name.endswith((".info", ".cpinfo")) or _looks_like_cpinfo(head))
                dst = entry_dir / "cpinfo.info" if is_info else extras_dir / rel.name
                if not is_info and dst.exists():
                    dst = extras_dir / "_".join(rel.parts)
                dst.parent.mkdir(parents=True, exist_ok=True)
                with open(dst, "wb") as fo:
                    fo.write(head)
                    shutil.copyfileobj(fi, fo, CHUNK)
                if is_info:
                    info = dst
                else:
                    extras.append(dst)
                    if rel.name.endswith((".tgz", ".tar.gz")) and _has_customers(dst):
                        domain_archives.append(dst)
                    elif rel.name.endswith((".tgz", ".tar.gz")) and _has_vs(dst):
                        vs_archives.append(dst)
    except tarfile.TarError as e:
        raise FormatError(f"The tar archive is truncated or corrupt ({e}).") from e
    if info is None:
        raise FormatError("No cpinfo file found inside the archive.")
    return Materialized(info, extras, domain_archives=domain_archives, vs_archives=vs_archives)


def materialize(original: Path, entry_dir: Path, settings: Settings,
                progress: Callable[[float], None] | None = None) -> Materialized:
    """progress(0..1), by bytes read: a .tar.gz reports its gunzip as the first 60% and its tar as the rest."""
    entry_dir.mkdir(parents=True, exist_ok=True)
    src = original
    tmp: Path | None = None
    report = progress or (lambda _p: None)
    tar_from = 0.0
    if _is_gzip(src):
        tmp = entry_dir / f".unpacked-{original.name}"   # unique per level: a nested archive unpacks here too
        _gunzip(src, tmp, settings.max_ratio, lambda p: report(0.6 * p))
        src = tmp
        tar_from = 0.6
    try:
        with open(src, "rb") as f:
            if f.read(16) == b"SQLite format 3\x00":
                return Materialized(None, [], kind="cpview")
        if _is_tar(src):
            result = _untar(src, entry_dir, settings, lambda p: report(tar_from + (1 - tar_from) * p))
        else:
            with open(src, "rb") as f:
                head = f.read(64 * 1024)
            if not _looks_like_cpinfo(head):
                raise FormatError("This does not look like a cpinfo file (no cpinfo banner or section markers).")
            dst = entry_dir / "cpinfo.info"
            if tmp is not None:
                tmp.replace(dst)
                tmp = None
            else:
                shutil.copyfile(src, dst)
            result = Materialized(dst)
        with open(result.info_path, "rb") as f:
            if not _looks_like_cpinfo(f.read(64 * 1024)):
                raise FormatError("The archive's .info file does not look like a cpinfo.")
        report(1.0)
        return result
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
