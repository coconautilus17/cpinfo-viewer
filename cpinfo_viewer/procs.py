"""CPU and memory of this server and its index workers, and how large an entry's folder gets while it indexes."""
from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path


def tree(pid: int | None = None) -> dict[int, tuple[float, int]]:
    """This process and everything it started: pid -> (CPU seconds used, memory bytes). Without /proc (Windows,
    macOS) only this process, memory 0."""
    pid = pid or os.getpid()
    parent, use = {}, {}
    tick, page = 100, 4096
    try:
        tick, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except (OSError, ValueError, AttributeError):
        pids = []
    for p in pids:
        try:
            with open(f"/proc/{p}/stat") as f:
                f_ = f.read().rpartition(")")[2].split()       # the name before it may hold spaces
        except OSError:
            continue                                           # ended meanwhile
        parent[int(p)] = int(f_[1])
        use[int(p)] = ((int(f_[11]) + int(f_[12])) / tick, int(f_[21]) * page)
    if pid not in use:
        t = os.times()
        return {pid: (t.user + t.system, 0)}
    out = {}
    for p in use:
        q = p
        while q and q != pid:
            q = parent.get(q, 0)
        if q == pid:
            out[p] = use[p]
    return out


def folder_size(d: Path) -> int:
    """Bytes in a folder that may be changing."""
    n = 0
    for root, _, files in os.walk(d):
        for f in files:
            try:
                n += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return n


class Peak:
    disk = 0             # the folder's largest size seen
    unpacked = 0         # its text unpacked, before it moves into the section store
    memory = 0           # the server's and its workers' largest memory together


@contextmanager
def watch(d: Path, every_s: float = 1.0):
    """Follow a folder's size and the server's memory while a job runs: yields a Peak, final when the block ends."""
    peak, done = Peak(), threading.Event()

    def look() -> None:
        peak.disk = max(peak.disk, folder_size(d))
        try:
            peak.unpacked = max(peak.unpacked, (d / "cpinfo.info").stat().st_size)
        except OSError:
            pass
        peak.memory = max(peak.memory, sum(m for _, m in tree().values()))

    def run() -> None:
        while not done.is_set():
            t = time.monotonic()
            look()
            done.wait(max(every_s, 10 * (time.monotonic() - t)))        # never more than a tenth of a core

    th = threading.Thread(target=run, name="cpv-peak", daemon=True)
    th.start()
    try:
        yield peak
    finally:
        done.set()
        th.join()
        look()
