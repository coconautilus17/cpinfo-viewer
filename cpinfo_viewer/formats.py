"""Turn an uploaded file (.info, .cpinfo, .gz, .tar.gz/.tgz, .tar) into a plain cpinfo text file."""
from __future__ import annotations

import gzip
import shutil
import tarfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .config import Settings

CHUNK = 1024 * 1024
BANNER = b"Check Point Support Information"
L1 = b"=" * 46
RATIO_FLOOR = 64 * 1024  # don't judge the ratio of tiny files


class FormatError(Exception):
    """The upload is not a usable cpinfo (with a message fit to show the user)."""


@dataclass
class Materialized:
    info_path: Path | None
    extras: list[Path] = field(default_factory=list)
    kind: str = "cpinfo"          # "cpinfo", or "cpview" for a CPView history database uploaded on its own


def _looks_like_cpinfo(head: bytes) -> bool:
    return BANNER in head or any(line.rstrip() == L1 for line in head.splitlines())


def _is_gzip(p: Path) -> bool:
    with open(p, "rb") as f:
        return f.read(2) == b"\x1f\x8b"


def _is_tar(p: Path) -> bool:
    with open(p, "rb") as f:
        f.seek(257)
        return f.read(5) == b"ustar"


def _gunzip(src: Path, dst: Path, max_ratio: int) -> None:
    compressed = max(src.stat().st_size, 1)
    out = 0
    try:
        with gzip.open(src, "rb") as fi, open(dst, "wb") as fo:
            while chunk := fi.read(CHUNK):
                fo.write(chunk)
                out += len(chunk)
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


def _untar(src: Path, entry_dir: Path) -> Materialized:
    extras_dir = entry_dir / "extras"
    info: Path | None = None
    extras: list[Path] = []
    try:
        with tarfile.open(src, "r:*") as tf:
            for m in tf:
                if not m.isreg():
                    continue
                rel = _safe_member_path(m.name)
                if rel is None:
                    continue
                fi = tf.extractfile(m)
                if fi is None:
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
    except tarfile.TarError as e:
        raise FormatError(f"The tar archive is truncated or corrupt ({e}).") from e
    if info is None:
        raise FormatError("No cpinfo file found inside the archive.")
    return Materialized(info, extras)


def materialize(original: Path, entry_dir: Path, settings: Settings) -> Materialized:
    entry_dir.mkdir(parents=True, exist_ok=True)
    src = original
    tmp: Path | None = None
    if _is_gzip(src):
        tmp = entry_dir / ".unpacked"
        _gunzip(src, tmp, settings.max_ratio)
        src = tmp
    try:
        with open(src, "rb") as f:
            if f.read(16) == b"SQLite format 3\x00":
                return Materialized(None, [], kind="cpview")
        if _is_tar(src):
            result = _untar(src, entry_dir)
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
        return result
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
