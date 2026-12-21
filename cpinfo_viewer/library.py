"""The cpinfo library: entries in library.db, files under <data>/cpinfos/<id>/.

Entry folder: original.<ext> (the untouched upload), cpinfo.info (plain text), index.db,
extras/ (other files from a tar.gz), meta.json (labels + facts, so the folder explains itself).
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import sys
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
from typing import BinaryIO, Callable, Literal

from . import actions, attached, logsources, machine
from .config import Settings
from .cpview import is_cpview_name
from .formats import FormatError, Materialized, materialize
from .index import IndexDB, build_full, build_search, build_structure, full_index_bytes, remove_full
from . import vsx
from .rules import facts as facts_mod
from .rules.model import Ruleset

CHUNK = 1024 * 1024
KNOWN_EXT = (".info.tar.gz", ".cpinfo.tar.gz", ".info.tgz", ".info.gz", ".cpinfo.gz", ".tar.gz", ".tgz", ".gz",
             ".tar", ".info", ".cpinfo", ".zip", ".log", ".elg", ".txt")
COLLECTION_FALLBACK = ("No cpinfo file found", "does not look like a cpinfo")   # then the upload is a log collection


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
    kind: str = "cpinfo"             # "cpinfo", "cpview" (a CPView history database on its own) or "collection" (logs, no cpinfo)
    cpview: list[str] = field(default_factory=list)   # CPView history DBs among the extras
    keep: bool = False               # pinned: never deleted by the retention policy
    full_status: str = ""            # optional full index: "" (none), "building", "ready", "failed"
    full_progress: float = 0.0
    full_bytes: int = 0              # disk taken by the full index alone
    attachments: list[dict] = field(default_factory=list)   # attached archives (SmartEventCollectLogs), see attached.py
    expires_at: str | None = None    # computed: when retention deletes it (None: kept, or retention off)


MAX_OPEN_INDEXES = 8   # cpinfos kept open at once (reopening one costs a few milliseconds)
COLUMNS = ["id", "filename", "nickname", "case_number", "note", "status", "error", "progress", "uploaded_at",
           "size_bytes", "disk_bytes", "facts", "extras", "search_status", "search_progress", "kind", "cpview", "keep",
           "full_status", "full_progress", "full_bytes", "attachments"]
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
        self._attach_lock = threading.Lock()
        self._again: set[str] = set()      # entries to re-index once their running index job ends
        self._join_lock = threading.Lock()
        self._con = sqlite3.connect(self.db_path, check_same_thread=False)
        self._con.execute("pragma journal_mode=wal")
        self._con.execute(
            "create table if not exists entries(id text primary key, filename text, nickname text, case_number text,"
            " note text, status text, error text, progress real, uploaded_at text, size_bytes integer,"
            " disk_bytes integer, facts text, extras text)")
        have = {r[1] for r in self._con.execute("pragma table_info(entries)")}
        for col, decl in (("search_status", "text default ''"), ("search_progress", "real default 0"),
                          ("kind", "text default 'cpinfo'"), ("cpview", "text default '[]'"), ("keep", "integer default 0"),
                          ("full_status", "text default ''"), ("full_progress", "real default 0"),
                          ("full_bytes", "integer default 0"), ("attachments", "text default '[]'")):
            if col not in have:
                self._con.execute(f"alter table entries add column {col} {decl}")
        self._con.commit()
        # Open cpinfos, most recently used last. Each holds connections (file handles); a container often
        # allows only 1024 open files, so only the most recent MAX_OPEN_INDEXES stay open.
        self._indexes: OrderedDict[str, IndexDB] = OrderedDict()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="cpv-index") if start_jobs else None
        if self._pool:
            for e in self.list():
                if e.status == "indexing":
                    self._pool.submit(self._index_job, e.id)
                elif e.status == "ready" and e.kind != "cpview" and e.search_status in ("building", ""):
                    self._pool.submit(self._search_job, e.id)   # builds the full index after, if asked
                elif e.full_status == "building" and e.search_status == "ready":
                    self._pool.submit(self._full_job, e.id)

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
        d["attachments"] = json.loads(d.get("attachments") or "[]")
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
                actions.ok("retention", e.id, added=e.uploaded_at, file=actions.name(e.filename))
                gone.append(e.id)
        return gone

    def _save(self, e: Entry) -> None:
        d = asdict(e)
        d["facts"] = json.dumps(d["facts"])
        d["extras"] = json.dumps(d["extras"])
        d["cpview"] = json.dumps(d["cpview"])
        d["attachments"] = json.dumps(d["attachments"])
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
                                               "status", "kind", "facts", "extras", "cpview", "keep", "attachments")}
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
        try:
            joined = self._join_case(e.filename, dst, e.case_number)
        except BaseException:
            shutil.rmtree(d, ignore_errors=True)
            raise
        if joined is not None:
            shutil.rmtree(d, ignore_errors=True)
            return joined
        self._save(e)
        if self._pool:
            self._pool.submit(self._index_job, e.id)
        return e

    def adopt(self, filename: str, src: Path, nickname: str = "", case_number: str = "", note: str = "") -> Entry:
        """Move an already-received file (same filesystem) into a new entry, or, for a log collection whose case
        number already has an entry, into that entry (see _join_case)."""
        joined = self._join_case(filename, src, case_number)
        if joined is not None:
            return joined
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

    def attach(self, entry_id: str, filename: str, src: Path, kind: str | None = None, host: str = "",
               reindex: bool = True, queue: bool = False) -> Entry:
        """Add a log collection to an entry (a cpinfo or a collection): SmartEventCollectLogs, Management API data,
        Deployment Agent logs, cpm_doctor, Shared Objects debug, CloudGuard Controller logs, or any tar / zip / gz /
        text file. Stored under attached/src-<n>/; its text files are appended as sections (by host, deduplicated)
        at the re-index started here. kind forces a kind (and refuses an archive that is not one); host overrides
        the detected host. src is moved into the entry. reindex=False only stores it (the entry stays ready and
        unchanged): adding several at once re-indexes once, with the last. queue=True also takes an entry that is
        still indexing: the logs are stored and it re-indexes again when that ends (case bundling)."""
        e = self.get(entry_id)
        busy_ok = queue and e.status == "indexing"
        if not busy_ok and (e.status != "ready" or e.kind not in ("cpinfo", "collection")):
            raise NotReady("This entry is still being indexed (or failed); add logs once it is ready.")
        d = self.entry_dir(entry_id)
        size = src.stat().st_size if src.exists() else None
        with self._attach_lock:          # two adds at once must not take the same number
            meta = logsources.store(d, logsources.next_n(d), filename, src, self.settings, kind_id=kind or None,
                                    host=host)
        actions.ok("attach", entry_id, type=actions.ext(filename), bytes=size, kind=(meta or {}).get("kind"),
                   reindex="later" if not reindex else None, file=actions.name(filename))
        if reindex:
            with self._lock:
                busy = self.get(entry_id).status == "indexing"
                if busy:
                    self._again.add(entry_id)     # the running index job re-indexes when it ends
            if not busy:
                self.reindex(entry_id)
        return self.get(entry_id)

    @staticmethod
    def _case_key(case: str) -> str:
        return re.sub(r"\s+", "", case or "").casefold()

    def _join_case(self, filename: str, path: Path, case_number: str) -> Entry | None:
        """A log collection uploaded with a case number joins that case's entry, as if added with Add logs: the
        entry of the same host when the case has several, else its newest cpinfo, else its newest entry. A cpinfo
        never joins; without a case number, or a case with no entry yet, nothing joins."""
        key = self._case_key(case_number)
        if not key:
            return None
        cands = [e for e in self.list() if self._case_key(e.case_number) == key and e.status != "failed"
                 and e.kind in ("cpinfo", "collection")]
        if not cands or not logsources.is_log_collection(path):
            return None
        target = cands[0]
        if len(cands) > 1:
            host = logsources.peek_host(path, filename, self.settings,
                                        self.settings.data_dir / "tmp" / f"peek-{uuid.uuid4().hex}")
            same = [e for e in cands if host and e.facts.get("Hostname") == host]
            target = (same or [e for e in cands if e.kind == "cpinfo"] or cands)[0]
        self.attach(target.id, filename, path, queue=True)
        return self.get(target.id)

    def detach(self, entry_id: str, n: int) -> Entry:
        """Remove attachment n and re-index without it."""
        e = self.get(entry_id)
        if e.status == "indexing":
            raise NotReady("This entry is being indexed; try again when it is ready.")
        if int(n) == 0:
            raise ValueError("Source 0 is this entry's own upload; delete the entry instead.")
        d = next((p for k, p, _ in logsources.sources(self.entry_dir(entry_id)) if k == int(n)), None)
        if d is None:
            raise KeyError(f"No attachment {n}")
        shutil.rmtree(d)
        self.reindex(entry_id)
        return self.get(entry_id)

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
            if idx is not None:
                self._indexes.move_to_end(entry_id)
            if idx is None:
                e = self.get(entry_id)
                if e.status != "ready":
                    raise NotReady(f"This cpinfo is not ready (status: {e.status}).")
                if e.kind == "cpview":
                    raise NotReady("This entry is a CPView history database only; open its charts instead.")
                d = self.entry_dir(entry_id)
                idx = IndexDB(d / "index.db", d / "cpinfo.info")
                self._indexes[entry_id] = idx
                while len(self._indexes) > MAX_OPEN_INDEXES:
                    _old, gone = self._indexes.popitem(last=False)
                    gone.close()      # requests still reading it finish first (their connections close after)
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

    # ---------- optional full index ----------
    def build_full_index(self, entry_id: str) -> Entry:
        """Ask for the full index. It is built in the background, right after the search index if that is
        still being built."""
        with self._lock:
            e = self.get(entry_id)
            if e.kind == "cpview":
                raise NotReady("This entry is a CPView history database only; it has no text to index.")
            if e.status != "ready" or e.search_status == "failed":
                raise NotReady(f"This cpinfo is not ready (status: {e.status}, search: {e.search_status or 'none'}).")
            if e.full_status in ("building", "ready"):
                return e
            e.full_status, e.full_progress = "building", 0.0
            self._save(e)
            start = e.search_status == "ready"
        if start and self._pool:
            self._pool.submit(self._full_job, entry_id)
        return self.get(entry_id)

    def remove_full_index(self, entry_id: str) -> Entry:
        """Drop the full index; searches go back to the normal index at once."""
        with self._lock:
            e = self.get(entry_id)
            if e.full_status == "building":
                raise NotReady("The full index is still being built; remove it when it is done.")
            idx = self._indexes.pop(entry_id, None)   # closes the side files before they are deleted
            if idx:
                idx.close()
            d = self.entry_dir(entry_id)
            remove_full(d / "index.db")
            e.full_status, e.full_progress, e.full_bytes = "", 0.0, 0
            e.disk_bytes = _dir_size(d)
            self._save(e)
            return e

    def _set_full_progress(self, entry_id: str, p: float) -> None:
        with self._lock:
            self._con.execute("update entries set full_progress=? where id=?", (round(p, 3), entry_id))
            self._con.commit()

    def _full_job(self, entry_id: str) -> None:
        d = self.entry_dir(entry_id)
        if not d.exists():
            return
        last = [0.0]

        def progress(done: int, total: int) -> None:
            p = done / max(total, 1)
            if p - last[0] >= 0.02:
                last[0] = p
                self._set_full_progress(entry_id, min(p, 0.99))

        try:
            build_full(d / "index.db", progress)
            status = "ready"
        except Exception:  # noqa: BLE001 - shown as failed on the entry; the normal index still works
            actions.failed("full-index", entry_id, sys.exc_info()[1])
            remove_full(d / "index.db")
            status = "failed"
        if not d.exists():
            return
        with self._lock:
            try:
                cur = self.get(entry_id)
            except KeyError:
                return
            cur.full_status, cur.full_progress = status, 1.0 if status == "ready" else last[0]
            cur.full_bytes = full_index_bytes(d / "index.db")
            cur.disk_bytes = _dir_size(d)
            self._save(cur)

    def wait_full(self, entry_id: str, timeout: float = 120) -> Entry:
        end = time.time() + timeout
        while True:
            e = self.get(entry_id)
            if e.full_status != "building" or time.time() > end:
                return e
            time.sleep(0.05)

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

    def _as_collection(self, entry_id: str, d: Path) -> Materialized:
        """An upload with no cpinfo in it: a log collection. The upload is source 0 (unpacked once, the entry's own
        original kept as is), and cpinfo.info starts as a short Sources header that the sources are appended to."""
        if not (d / "attached" / "src-0").is_dir():
            logsources.store(d, 0, self.get(entry_id).filename, self.original_path(entry_id), self.settings,
                             keep_original=False)
        info = d / "cpinfo.info"
        logsources.synthetic_header(info, logsources.sources(d))
        return Materialized(info, kind="collection")

    def _index_job(self, entry_id: str) -> None:
        """Phase 1: unpack, find sections, read facts. The cpinfo is browsable when this ends."""
        try:
            self.get(entry_id)
        except KeyError:
            return
        d = self.entry_dir(entry_id)
        result: dict = {}
        t0 = time.monotonic()
        try:
            for p in d.glob("index*"):
                p.unlink()
            for p in (d / "cpinfo.info",):
                p.unlink(missing_ok=True)
            shutil.rmtree(d / "extras", ignore_errors=True)
            shutil.rmtree(d / "embedded", ignore_errors=True)
            try:
                m = materialize(self.original_path(entry_id), d, self.settings)
            except FormatError as ex:
                if not any(s in str(ex) for s in COLLECTION_FALLBACK):
                    raise
                m = self._as_collection(entry_id, d)
            if m.kind == "cpview":
                name = self.get(entry_id).filename
                (d / "extras").mkdir(exist_ok=True)
                shutil.copyfile(self.original_path(entry_id), d / "extras" / name)
                result.update(status="ready", error=None, progress=1.0, kind="cpview", extras=[name], cpview=[name],
                              facts={"Type": "CPView history"}, search_status="n/a")
                raise _Done()
            collection = m.kind == "collection"
            if not collection:
                m = attached.collect_vs_parts(m, d, self.settings)
                attached.store_domains(m.domain_archives, d, self.settings.max_ratio)
                attached.store_domains(m.vs_archives, d, self.settings.max_ratio, attached.VS_LEAN)
            for again in (False, True):     # a second round only when a VSX box took in separate VS uploads
                if again:
                    (d / "cpinfo.info").unlink(missing_ok=True)
                    shutil.rmtree(d / "extras", ignore_errors=True)
                    shutil.rmtree(d / "embedded", ignore_errors=True)
                    m = attached.collect_vs_parts(materialize(self.original_path(entry_id), d, self.settings), d,
                                                  self.settings)
                host = "" if collection else self.get(entry_id).facts.get("Hostname", "")   # from the last index
                result["attachments"] = attached.apply(d, m.info_path, self.settings, host)
                self._set_progress(entry_id, 0.6)
                for p in d.glob("index*"):
                    p.unlink()
                build_structure(m.info_path, d / "index.db")
                self._set_progress(entry_id, 0.9)
                idx = IndexDB(d / "index.db", m.info_path)
                try:
                    result["facts"] = logsources.merge_facts(logsources.sources(d),
                                                             facts_mod.extract(self.ruleset_provider(), idx), collection)
                finally:
                    idx.close()
                if again or collection or not self._vsx_join(entry_id, result["facts"]):
                    break
            result["extras"] = [str(p.relative_to(d / "extras")) for p in m.extras]
            result["cpview"] = [x for x in result["extras"] if is_cpview_name(x)]
            result.update(status="ready", error=None, progress=1.0, search_status="building", search_progress=0.0,
                          kind="collection" if collection else "cpinfo")
        except _Done:
            pass
        except Exception as ex:  # noqa: BLE001 - any failure is shown to the user on the entry
            result.update(status="failed", error=actions.message(ex), search_status="")
            actions.failed("index", entry_id, ex, secs=f"{time.monotonic() - t0:.1f}")
        else:
            actions.ok("index", entry_id, kind=result.get("kind"), status=result.get("status"),
                       secs=f"{time.monotonic() - t0:.1f}", sources=len(result.get("attachments") or []) or None)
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
            again = entry_id in self._again       # logs joined it while this job ran: index once more
            self._again.discard(entry_id)
        if again and result.get("status") != "failed":
            self.reindex(entry_id)
        elif result.get("status") == "ready" and result.get("kind") != "cpview":
            self._search_job(entry_id)

    # ---------- VSX: a virtual system's capture joins its box's VS0 entry ----------
    JOIN_DAYS = 7

    @staticmethod
    def _captured(facts: dict) -> datetime | None:
        return machine.captured(facts.get("Date", ""))

    def _same_box(self, a: dict, b: dict) -> bool:
        """Two captures of one VSX box: same host, box and device list, taken within JOIN_DAYS of each other (a
        capture without a readable date is not held to the window)."""
        keys = ("Hostname", "VSX box", "VSX devices")
        if any(not a.get(k) or a.get(k) != b.get(k) for k in keys):
            return False
        ta, tb = self._captured(a), self._captured(b)
        return ta is None or tb is None or abs((ta - tb).total_seconds()) <= self.JOIN_DAYS * 86400

    def _vsx_join(self, entry_id: str, facts: dict) -> bool:
        """Called by the index job once the facts are read. A virtual system's capture moves into the VS0 entry of
        its box (and that entry re-indexes); a VS0 takes in the standalone VS entries of its box. Returns True when
        this entry took in parts and must be indexed again."""
        ctx = facts.get("VSX context")
        if ctx is None or (self.entry_dir(entry_id) / attached.DETACHED).exists():
            return False
        with self._join_lock:
            me = self.get(entry_id)
            others = [e for e in self.list() if e.id != entry_id and e.status == "ready" and e.kind == "cpinfo"
                      and self._same_box(facts, e.facts)]
            if ctx != "0":
                box = next((e for e in others if e.facts.get("VSX context") == "0"), None)
                if box is None:
                    return False
                if any(int(ctx) == v for v, _, _ in attached.vs_parts(self.entry_dir(box.id))):
                    who = box.nickname or box.facts.get("Hostname", box.filename)
                    msg = f"Not joined: {who} already has VS {ctx}."
                    if msg not in me.note:
                        self.update(entry_id, note=(me.note + " " + msg).strip())
                    return False
                self._take_part(box.id, me, facts)
                self.reindex(box.id)
                return False
            taken = False
            have = {v for v, _, _ in attached.vs_parts(self.entry_dir(entry_id))}
            for e in others:
                v = e.facts.get("VSX context")
                if v in (None, "0") or int(v) in have or (self.entry_dir(e.id) / attached.DETACHED).exists():
                    continue
                self._take_part(entry_id, e, e.facts)
                have.add(int(v))
                taken = True
            return taken

    def _take_part(self, box_id: str, vs: Entry, facts: dict) -> None:
        """Store vs's upload as a part of box_id (with its labels), give the box the case number if it has none,
        and remove the standalone entry."""
        meta = vsx.part_meta(self.entry_dir(vs.id) / "cpinfo.info") or {"vsid": int(facts["VSX context"])}
        meta = {k: meta.get(k, "") for k in ("vsid", "name", "type")}
        attached.store_vs_part(self.entry_dir(box_id), self.original_path(vs.id), {
            **meta, "filename": vs.filename, "nickname": vs.nickname, "case_number": vs.case_number,
            "note": vs.note, "collected": facts.get("Date", ""), "added_at": vs.uploaded_at})
        box = self.get(box_id)
        if not box.case_number and vs.case_number:
            self.update(box_id, case_number=vs.case_number)
        self.delete(vs.id)

    def detach_vs(self, entry_id: str, vsid: int) -> Entry:
        """Take part vsid out of a VSX box entry: it becomes its own entry again (with its labels) and does not
        join back on its own; the box re-indexes without it."""
        e = self.get(entry_id)
        if e.status == "indexing":
            raise NotReady("This cpinfo is being indexed; try again when it is ready.")
        part = next(((d, meta) for v, d, meta in attached.vs_parts(self.entry_dir(entry_id)) if v == int(vsid)), None)
        if part is None:
            raise KeyError(f"No VS {vsid}")
        d, meta = part
        src = d / meta["filename"]
        new = Entry(id=uuid.uuid4().hex, filename=meta["filename"], nickname=meta.get("nickname", ""),
                    case_number=meta.get("case_number", ""), note=meta.get("note", ""),
                    uploaded_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
        nd = self.entry_dir(new.id)
        nd.mkdir(parents=True)
        (nd / attached.DETACHED).write_text(entry_id)
        dst = nd / f"original{_ext(new.filename)}"
        shutil.move(str(src), dst)
        new.size_bytes = dst.stat().st_size
        shutil.rmtree(d)
        self._save(new)
        if self._pool:
            self._pool.submit(self._index_job, new.id)
        self.reindex(entry_id)
        return new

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
            remove_full(d / "index.db")   # a full index of the old chunks would point at the wrong text
            build_search(d / "cpinfo.info", d / "index.db", progress)
            status = "ready"
        except Exception as ex:  # noqa: BLE001 - shown as search failed on the entry; browsing still works
            actions.failed("search", entry_id, ex)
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
            wants_full = status == "ready" and cur.full_status in ("building", "ready")
            if wants_full:                # asked for earlier, or rebuilt after a re-index
                cur.full_status, cur.full_progress, cur.full_bytes = "building", 0.0, 0
            elif cur.full_status:
                cur.full_status, cur.full_progress, cur.full_bytes = "", 0.0, 0
            cur.disk_bytes = _dir_size(d)
            self._save(cur)
        if wants_full:
            self._full_job(entry_id)
