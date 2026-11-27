"""The cpinfo library: entries in library.db, files under <data>/cpinfos/<id>/.

Entry folder: original.<ext> (the untouched upload), cpinfo.info (plain text), index.db,
extras/ (other files from a tar.gz), meta.json (labels + facts, so the folder explains itself).
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
from typing import BinaryIO, Callable, Literal

from .config import Settings
from .cpview import is_cpview_name
from .formats import FormatError, materialize
from .index import IndexDB, build_search, build_structure
from .rules import facts as facts_mod
from .rules.model import Ruleset

CHUNK = 1024 * 1024
KNOWN_EXT = (".info.tar.gz", ".cpinfo.tar.gz", ".info.tgz", ".info.gz", ".cpinfo.gz", ".tar.gz", ".tgz", ".gz",
             ".tar", ".info", ".cpinfo")


@dataclass
class Entry:
    id: str
    filename: str
    nickname: str = ""
    case_number: str = ""
    note: str = ""
    status: Literal["indexing", "ready", "failed"] = "indexing"
    error: str | None = None
    progress: float = 0.0
    uploaded_at: str = ""
    size_bytes: int = 0
    disk_bytes: int = 0
    facts: dict[str, str] = field(default_factory=dict)
    extras: list[str] = field(default_factory=list)
    search_status: str = ""          # "" (not started), "building", "ready", "failed", "n/a"
    search_progress: float = 0.0
    kind: str = "cpinfo"             # "cpinfo" or "cpview" (a CPView history database on its own)
    cpview: list[str] = field(default_factory=list)   # CPView history DBs among the extras
    keep: bool = False               # pinned: never deleted by the retention policy
    expires_at: str | None = None    # computed: when retention deletes it (None: kept, or retention off)


COLUMNS = ["id", "filename", "nickname", "case_number", "note", "status", "error", "progress", "uploaded_at",
           "size_bytes", "disk_bytes", "facts", "extras", "search_status", "search_progress", "kind", "cpview", "keep"]
log = logging.getLogger("cpinfo_viewer.library")


class _Done(Exception):
    """Internal: phase 1 finished early (CPView-only upload)."""


class NotReady(ValueError):
    """The entry is still indexing or failed, so it can't be browsed."""


def _ext(filename: str) -> str:
    low = filename.lower()
    for e in KNOWN_EXT:
        if low.endswith(e):
            return e
    return ".bin"


def _dir_size(d: Path) -> int:
    return sum(p.stat().st_size for p in d.rglob("*") if p.is_file())


class Library:
    def __init__(self, settings: Settings, ruleset_provider: Callable[[], Ruleset], start_jobs: bool = True,
                 max_workers: int = 2):
        self.settings = settings
        self.ruleset_provider = ruleset_provider
        self.root = settings.data_dir / "cpinfos"
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = settings.data_dir / "library.db"
        self._lock = threading.RLock()
        self._con = sqlite3.connect(self.db_path, check_same_thread=False)
        self._con.execute("pragma journal_mode=wal")
        self._con.execute(
            "create table if not exists entries(id text primary key, filename text, nickname text, case_number text,"
            " note text, status text, error text, progress real, uploaded_at text, size_bytes integer,"
            " disk_bytes integer, facts text, extras text)")
        have = {r[1] for r in self._con.execute("pragma table_info(entries)")}
        for col, decl in (("search_status", "text default ''"), ("search_progress", "real default 0"),
                          ("kind", "text default 'cpinfo'"), ("cpview", "text default '[]'"), ("keep", "integer default 0")):
            if col not in have:
                self._con.execute(f"alter table entries add column {col} {decl}")
        self._con.commit()
        self._indexes: dict[str, IndexDB] = {}
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="cpv-index") if start_jobs else None
        if self._pool:
            for e in self.list():
                if e.status == "indexing":
                    self._pool.submit(self._index_job, e.id)
                elif e.status == "ready" and e.kind != "cpview" and e.search_status in ("building", ""):
                    self._pool.submit(self._search_job, e.id)

    # ---------- storage ----------
    def close(self) -> None:
        if self._pool:
            self._pool.shutdown(wait=True, cancel_futures=True)
        with self._lock:
            for idx in self._indexes.values():
                idx.close()
            self._indexes.clear()
            self._con.close()

    def _row_to_entry(self, row) -> Entry:
        d = dict(zip(COLUMNS, row))
        d["facts"] = json.loads(d["facts"] or "{}")
        d["extras"] = json.loads(d["extras"] or "[]")
        d["cpview"] = json.loads(d.get("cpview") or "[]")
        d["kind"] = d.get("kind") or "cpinfo"
        d["keep"] = bool(d.get("keep"))
        e = Entry(**d)
        e.expires_at = self._expiry(e)
        return e

    def _expiry(self, e: Entry) -> str | None:
        days = self.settings.retention_days
        if e.keep or days <= 0 or not e.uploaded_at:
            return None
        return (datetime.fromisoformat(e.uploaded_at) + timedelta(days=days)).isoformat(timespec="seconds")

    def purge_expired(self, now: datetime | None = None) -> list[str]:
        """Delete cpinfos past the retention period (not kept, not still indexing). Returns the deleted ids."""
        if self.settings.retention_days <= 0:
            return []
        now = now or datetime.now(timezone.utc)
        gone = []
        for e in self.list():
            if e.expires_at and e.status != "indexing" and datetime.fromisoformat(e.expires_at) <= now:
                self.delete(e.id)
                log.info("retention: deleted %s (%s), added %s", e.id, e.nickname or e.filename, e.uploaded_at)
                gone.append(e.id)
        return gone

    def _save(self, e: Entry) -> None:
        d = asdict(e)
        d["facts"] = json.dumps(d["facts"])
        d["extras"] = json.dumps(d["extras"])
        d["cpview"] = json.dumps(d["cpview"])
        d["keep"] = int(d["keep"])
        with self._lock:
            sets = ",".join(f"{c}=excluded.{c}" for c in COLUMNS[1:])
            self._con.execute(f"insert into entries({','.join(COLUMNS)}) values ({','.join('?' * len(COLUMNS))})"
                              f" on conflict(id) do update set {sets}", [d[c] for c in COLUMNS])
            self._con.commit()
        self._write_meta(e)

    def _write_meta(self, e: Entry) -> None:
        d = self.entry_dir(e.id)
        if d.is_dir():
            meta = {k: getattr(e, k) for k in ("id", "filename", "nickname", "case_number", "note", "uploaded_at",
                                               "status", "kind", "facts", "extras", "cpview", "keep")}
            (d / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    def entry_dir(self, entry_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", entry_id):
            raise KeyError(entry_id)
        return self.root / entry_id

    # ---------- public API ----------
    def add_upload(self, filename: str, stream: BinaryIO, nickname: str = "", case_number: str = "",
                   note: str = "") -> Entry:
        e = Entry(id=uuid.uuid4().hex, filename=Path(filename or "upload").name, nickname=nickname.strip(),
                  case_number=case_number.strip(), note=note.strip(),
                  uploaded_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
        d = self.entry_dir(e.id)
        d.mkdir(parents=True)
        dst = d / f"original{_ext(e.filename)}"
        size = 0
        try:
            with open(dst, "wb") as f:
                while chunk := stream.read(CHUNK):
                    size += len(chunk)
                    if size > self.settings.max_upload_bytes:
                        raise FormatError(f"Upload too large (limit {self.settings.max_upload_bytes} bytes).")
                    f.write(chunk)
        except BaseException:
            shutil.rmtree(d, ignore_errors=True)
            raise
        e.size_bytes = size
        self._save(e)
        if self._pool:
            self._pool.submit(self._index_job, e.id)
        return e

    def adopt(self, filename: str, src: Path, nickname: str = "", case_number: str = "", note: str = "") -> Entry:
        """Move an already-received file (same filesystem) into a new entry."""
        e = Entry(id=uuid.uuid4().hex, filename=Path(filename or "upload").name, nickname=nickname.strip(),
                  case_number=case_number.strip(), note=note.strip(),
                  uploaded_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
        d = self.entry_dir(e.id)
        d.mkdir(parents=True)
        dst = d / f"original{_ext(e.filename)}"
        shutil.move(str(src), dst)
        e.size_bytes = dst.stat().st_size
        self._save(e)
        if self._pool:
            self._pool.submit(self._index_job, e.id)
        return e

    def add_file(self, path: Path, **labels) -> Entry:
        with open(path, "rb") as f:
            return self.add_upload(path.name, f, **labels)

    def list(self, q: str = "") -> list[Entry]:
        with self._lock:
            rows = self._con.execute(f"select {','.join(COLUMNS)} from entries order by uploaded_at desc, rowid desc"
                                     ).fetchall()
        entries = [self._row_to_entry(r) for r in rows]
        q = q.strip().lower()
        if not q:
            return entries
        def hay(e: Entry) -> str:
            return " ".join([e.nickname, e.case_number, e.note, e.filename, *e.facts.values()]).lower()
        return [e for e in entries if q in hay(e)]

    def get(self, entry_id: str) -> Entry:
        with self._lock:
            row = self._con.execute(f"select {','.join(COLUMNS)} from entries where id=?", (entry_id,)).fetchone()
        if row is None:
            raise KeyError(entry_id)
        return self._row_to_entry(row)

    def update(self, entry_id: str, *, nickname: str | None = None, case_number: str | None = None,
               note: str | None = None, keep: bool | None = None) -> Entry:
        e = self.get(entry_id)
        if keep is not None:
            e.keep = bool(keep)
        if nickname is not None:
            e.nickname = nickname.strip()
        if case_number is not None:
            e.case_number = case_number.strip()
        if note is not None:
            e.note = note.strip()
        self._save(e)
        return self.get(entry_id)

    def delete(self, entry_id: str) -> None:
        self.get(entry_id)
        with self._lock:
            idx = self._indexes.pop(entry_id, None)
            if idx:
                idx.close()
            self._con.execute("delete from entries where id=?", (entry_id,))
            self._con.commit()
        shutil.rmtree(self.entry_dir(entry_id), ignore_errors=True)

    def original_path(self, entry_id: str) -> Path:
        e = self.get(entry_id)
        return self.entry_dir(entry_id) / f"original{_ext(e.filename)}"

    def extra_path(self, entry_id: str, name: str) -> Path:
        e = self.get(entry_id)
        if name not in e.extras:
            raise KeyError(name)
        return self.entry_dir(entry_id) / "extras" / name

    def index(self, entry_id: str) -> IndexDB:
        with self._lock:
            idx = self._indexes.get(entry_id)
            if idx is None:
                e = self.get(entry_id)
                if e.status != "ready":
                    raise NotReady(f"This cpinfo is not ready (status: {e.status}).")
                if e.kind == "cpview":
                    raise NotReady("This entry is a CPView history database only; open its charts instead.")
                d = self.entry_dir(entry_id)
                idx = IndexDB(d / "index.db", d / "cpinfo.info")
                self._indexes[entry_id] = idx
            return idx

    def total_disk_bytes(self) -> int:
        return sum(e.disk_bytes or e.size_bytes for e in self.list())

    def reindex(self, entry_id: str) -> None:
        e = self.get(entry_id)
        with self._lock:
            idx = self._indexes.pop(entry_id, None)
            if idx:
                idx.close()
        e.status, e.error, e.progress = "indexing", None, 0.0
        self._save(e)
        if self._pool:
            self._pool.submit(self._index_job, entry_id)

    def wait_search(self, entry_id: str, timeout: float = 120) -> Entry:
        end = time.time() + timeout
        while True:
            e = self.get(entry_id)
            if e.status == "failed" or e.search_status in ("ready", "failed") or time.time() > end:
                return e
            time.sleep(0.05)

    def set_search_state(self, entry_id: str, status: str, progress: float) -> None:
        with self._lock:
            self._con.execute("update entries set search_status=?, search_progress=? where id=?",
                              (status, round(progress, 3), entry_id))
            self._con.commit()

    def wait(self, entry_id: str, timeout: float = 60) -> Entry:
        end = time.time() + timeout
        while True:
            e = self.get(entry_id)
            if e.status != "indexing" or time.time() > end:
                return e
            time.sleep(0.05)

    # ---------- indexing ----------
    def _set_progress(self, entry_id: str, p: float) -> None:
        with self._lock:
            self._con.execute("update entries set progress=? where id=?", (round(p, 3), entry_id))
            self._con.commit()

    def _index_job(self, entry_id: str) -> None:
        """Phase 1: unpack, find sections, read facts. The cpinfo is browsable when this ends."""
        try:
            self.get(entry_id)
        except KeyError:
            return
        d = self.entry_dir(entry_id)
        result: dict = {}
        try:
            for p in d.glob("index*"):
                p.unlink()
            for p in (d / "cpinfo.info",):
                p.unlink(missing_ok=True)
            shutil.rmtree(d / "extras", ignore_errors=True)
            shutil.rmtree(d / "embedded", ignore_errors=True)
            m = materialize(self.original_path(entry_id), d, self.settings)
            if m.kind == "cpview":
                name = self.get(entry_id).filename
                (d / "extras").mkdir(exist_ok=True)
                shutil.copyfile(self.original_path(entry_id), d / "extras" / name)
                result.update(status="ready", error=None, progress=1.0, kind="cpview", extras=[name], cpview=[name],
                              facts={"Type": "CPView history"}, search_status="n/a")
                raise _Done()
            self._set_progress(entry_id, 0.6)
            build_structure(m.info_path, d / "index.db")
            self._set_progress(entry_id, 0.9)
            idx = IndexDB(d / "index.db", m.info_path)
            try:
                result["facts"] = facts_mod.extract(self.ruleset_provider(), idx)
            finally:
                idx.close()
            result["extras"] = [str(p.relative_to(d / "extras")) for p in m.extras]
            result["cpview"] = [x for x in result["extras"] if is_cpview_name(x)]
            result.update(status="ready", error=None, progress=1.0, search_status="building", search_progress=0.0,
                          kind="cpinfo")
        except _Done:
            pass
        except Exception as ex:  # noqa: BLE001 - any failure is shown to the user on the entry
            result.update(status="failed", error=str(ex) or ex.__class__.__name__, search_status="")
        if not d.exists():
            return  # deleted while indexing
        with self._lock:
            try:
                cur = self.get(entry_id)  # re-read: labels may have been edited meanwhile
            except KeyError:
                return
            for k, v in result.items():
                setattr(cur, k, v)
            cur.disk_bytes = _dir_size(d)
            self._save(cur)
        if result.get("status") == "ready" and result.get("kind") != "cpview":
            self._search_job(entry_id)

    def _search_job(self, entry_id: str) -> None:
        """Phase 2: full-text index and line offsets, built in parallel shards."""
        d = self.entry_dir(entry_id)
        if not d.exists():
            return
        last = [0.0]

        def progress(done: int, total: int) -> None:
            p = done / max(total, 1)
            if p - last[0] >= 0.02 or p >= 1:
                last[0] = p
                self.set_search_state(entry_id, "building", min(p, 0.99))

        try:
            for p in d.glob("index.search*"):
                p.unlink()
            build_search(d / "cpinfo.info", d / "index.db", progress)
            status = "ready"
        except Exception:  # noqa: BLE001
            status = "failed"
        if not d.exists():
            return
        with self._lock:
            idx = self._indexes.get(entry_id)
            if idx is not None and status == "ready":
                idx.search_ready()
            try:
                cur = self.get(entry_id)
            except KeyError:
                return
            cur.search_status, cur.search_progress = status, 1.0 if status == "ready" else last[0]
            cur.disk_bytes = _dir_size(d)
            self._save(cur)
