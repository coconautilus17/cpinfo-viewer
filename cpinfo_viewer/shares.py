"""Share links: a short code that stores a viewer state (entry, tabs, search, highlight...)."""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone

from .config import Settings

ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
MAX_STATE = 64 * 1024


class ShareStore:
    def __init__(self, settings: Settings):
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._con = sqlite3.connect(settings.data_dir / "library.db", check_same_thread=False)
        self._con.execute("create table if not exists shares(code text primary key, created_at text, entry_id text,"
                          " state text)")
        self._con.commit()

    def close(self) -> None:
        self._con.close()

    def create(self, entry_id: str, state: dict) -> str:
        if not isinstance(state, dict):
            raise ValueError("Share state must be an object.")
        blob = json.dumps(state)
        if len(blob) > MAX_STATE:
            raise ValueError("Share state is too large.")
        with self._lock:
            while True:
                code = "".join(secrets.choice(ALPHABET) for _ in range(8))
                try:
                    self._con.execute("insert into shares values (?,?,?,?)",
                                      (code, datetime.now(timezone.utc).isoformat(timespec="seconds"), entry_id, blob))
                    self._con.commit()
                    return code
                except sqlite3.IntegrityError:
                    continue

    def get(self, code: str) -> dict:
        with self._lock:   # one connection shared by the server's threads (#6)
            row = self._con.execute("select entry_id, state, created_at from shares where code=?", (code,)).fetchone()
        if row is None:
            raise KeyError(f"No share link {code!r}")
        return {"code": code, "entry": row[0], "state": json.loads(row[1]), "created_at": row[2]}
