"""Retention: a background thread that deletes cpinfos past the retention period (Library.purge_expired)."""
from __future__ import annotations

import logging
import threading

log = logging.getLogger("cpinfo_viewer.retention")


class Janitor:
    def __init__(self, library, interval_s: float = 3600):
        self.library = library
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="cpv-retention", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.is_set():   # first pass right at startup, then every interval
            try:
                self.library.purge_expired()
            except Exception:  # noqa: BLE001 - keep the thread alive; the next pass retries
                log.exception("retention pass failed")
            self._stop.wait(self.interval_s)
