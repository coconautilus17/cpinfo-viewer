"""Inbox folder: files copied into <data>/inbox/ are imported into the library automatically.

A file is imported once its size and mtime are unchanged between two polls (so an scp in progress
is left alone). Names starting with '.' or ending in .part/.tmp/.crdownload are ignored.
Import failures (not a cpinfo, corrupt gzip) show up as failed library entries, like uploads.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path

from . import actions
from .library import Library

log = logging.getLogger("cpinfo_viewer.inbox")
SKIP_SUFFIXES = (".part", ".tmp", ".crdownload", ".partial")


class Watcher:
    def __init__(self, library: Library, interval_s: float = 5):
        self.lib = library
        self.interval_s = interval_s
        self.inbox = library.settings.data_dir / "inbox"
        self.inbox.mkdir(parents=True, exist_ok=True)
        self._seen: dict[str, tuple[int, float]] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _candidates(self) -> list[Path]:
        return [p for p in self.inbox.iterdir()
                if p.is_file() and not p.name.startswith(".") and not p.name.lower().endswith(SKIP_SUFFIXES)]

    def poll(self) -> list[str]:
        imported: list[str] = []
        current: dict[str, tuple[int, float]] = {}
        for p in self._candidates():
            st = p.stat()
            sig = (st.st_size, st.st_mtime)
            current[p.name] = sig
            if self._seen.get(p.name) == sig:
                try:
                    e = self.lib.adopt(p.name, p, note="imported from inbox")
                    imported.append(e.id)
                    current.pop(p.name, None)
                    actions.ok("inbox", e.id, type=actions.ext(p.name), bytes=sig[0], file=actions.name(p.name))
                except Exception as ex:  # noqa: BLE001
                    actions.failed("inbox", "-", ex, type=actions.ext(p.name), file=actions.name(p.name))
                    failed = self.inbox / "failed"
                    failed.mkdir(exist_ok=True)
                    try:
                        p.replace(failed / p.name)
                    except OSError:
                        pass
                    current.pop(p.name, None)
        self._seen = current
        return imported

    def _run(self) -> None:
        while not self._stop.wait(self.interval_s):
            try:
                self.poll()
            except Exception:  # noqa: BLE001
                log.exception("inbox poll failed")

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="cpv-inbox", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
