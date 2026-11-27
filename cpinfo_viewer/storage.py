"""Can the server write its data folder? Problems are reported in words a person can act on.

Everything the server writes (uploads, indexes, the library database, the inbox) lives under the data folder,
so a folder owned by another account (a `sudo` command, an earlier run as a different user) breaks uploads.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

SUBFOLDERS = ("", "cpinfos", "tmp", "inbox")


def who() -> str:
    if hasattr(os, "getuid"):
        return f"user {os.getuid()}:{os.getgid()}"
    return f"user {os.environ.get('USERNAME', 'unknown')}"


def fix_hint(folder: Path, data_dir: Path) -> str:
    if hasattr(os, "getuid"):
        return (f"Give the folder to that account, e.g. `sudo chown -R {os.getuid()}:{os.getgid()} {data_dir}`, "
                "then restart (on SELinux hosts also mount it with :Z).")
    return f"Check that this Windows account may write to {folder}."


def problem(folder: Path, data_dir: Path) -> str:
    return f"The server ({who()}) cannot write to {folder}. {fix_hint(folder, data_dir)}"


def check(data_dir: Path) -> list[str]:
    """Create the data folders if needed and try a write in each. Returns one message per unwritable folder."""
    out = []
    for name in SUBFOLDERS:
        d = data_dir / name if name else data_dir
        try:
            d.mkdir(parents=True, exist_ok=True)
            probe = d / f".write-test-{uuid.uuid4().hex}"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError:
            out.append(problem(d, data_dir))
    return out
