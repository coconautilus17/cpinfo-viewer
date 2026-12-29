"""The cpinfo library: entries in library.db, files under <data>/cpinfos/<id>/.

Entry folder: original.<ext> (the untouched upload), text.json (its text, in the section store), index.db,
meta.json (labels + facts, so the folder explains itself), extras.json (where the upload's other files are inside it:
they are read back from there, not kept), extras/ (what is not in the upload, and a CPView database until its charts
are opened), cpview/ (that database unpacked).
"""
from __future__ import annotations

import filecmp
import json
import re
import shutil
import sqlite3
import sys
import tarfile
import threading
import time
import uuid
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
from typing import BinaryIO, Callable, Literal

from . import actions, attached, bundles, capacity, cgdigest, cpview, history, logsources, machine, procs, sectionstore
from .config import Settings
from .cpview import is_cpview_name
from .formats import FormatError, Materialized, locate, materialize, open_member
from .index import (IndexDB, build_full, build_search, build_structure, full_index_bytes, read_meta, remove_full,
                    replace_logs, search_db_path)
from . import vsx
from .rules import facts as facts_mod
from .rules.model import Ruleset

CHUNK = 1024 * 1024
KNOWN_EXT = (".info.tar.gz", ".cpinfo.tar.gz", ".info.tgz", ".info.gz", ".cpinfo.gz", ".tar.gz", ".tgz", ".gz",
             ".tar", ".info", ".cpinfo", ".zip", ".log", ".elg", ".txt")
COLLECTION_FALLBACK = ("No cpinfo file found", "does not look like a cpinfo", "(ratio limit)")   # then the upload is a
# log collection (a collection unpacks under the same budget, so a real zip bomb still fails there)
HOLD_S = 900                 # how long pieces replaced by a recut stay, for whoever is still reading them
ORIGINS = "extras.json"      # extras name -> where it is in the upload (formats.open_member)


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
    stage: str = ""                  # while indexing: what it is doing (Unpacking, Adding logs, Reading sections, ...)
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
           "full_status", "full_progress", "full_bytes", "attachments", "stage"]
log = logging.getLogger("cpinfo_viewer.library")


class _Done(Exception):
    """Internal: phase 1 finished early (CPView-only upload)."""


OTHER_HOSTNAMES = "Other hostnames"


def _with_aliases(facts: dict, aliases: set) -> dict:
    """facts with the machine's other names (a renamed machine's old one) as a fact, when it has any."""
    others = sorted(aliases - {facts.get("Hostname", "")})
    facts.pop(OTHER_HOSTNAMES, None)
    if others and facts.get("Hostname"):
        facts[OTHER_HOSTNAMES] = ", ".join(others)
    return facts


def host_names(facts: dict) -> set[str]:
    """Every name an entry's machine answers to."""
    names = {facts.get("Hostname", "")} | {h.strip() for h in facts.get(OTHER_HOSTNAMES, "").split(",")}
    names.discard("")
    return names


class NotReady(ValueError):
    """The entry is still indexing or failed, so it can't be browsed."""


class DuplicateSource(ValueError):
    """Every file of an added archive is already in the entry, from an earlier source."""


def _ext(filename: str) -> str:
    low = filename.lower()
    for e in KNOWN_EXT:
        if low.endswith(e):
            return e
    return ".bin"


def _dir_size(d: Path) -> int:
    return sum(p.stat().st_size for p in d.rglob("*") if p.is_file())


def _sections_bounds(db_path: Path) -> list[int]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return [x for r in con.execute("select start, end from sections") for x in r]
    finally:
        con.close()


class Library:
    def __init__(self, settings: Settings, ruleset_provider: Callable[[], Ruleset], start_jobs: bool = True,
                 max_workers: int = 2):
        self.settings = settings
        self.max_workers = max_workers
        self.ruleset_provider = ruleset_provider
        self.root = settings.data_dir / "cpinfos"
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = settings.data_dir / "library.db"
        self._lock = threading.RLock()
        self._attach_lock = threading.Lock()
        self._again: set[str] = set()      # entries to re-index once their running index job ends
        self._join_lock = threading.Lock()
        self._working: dict[str, threading.Lock] = {}      # one job at a time on an entry's files
        self._held: list[str] = []         # pieces replaced by a recut, kept for readers that started before it
        self._closing = threading.Event()
        self._tidied = threading.Event()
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
                          ("full_bytes", "integer default 0"), ("attachments", "text default '[]'"),
                          ("stage", "text default ''")):
            if col not in have:
                self._con.execute(f"alter table entries add column {col} {decl}")
        self._con.commit()
        # Open cpinfos, most recently used last. Each holds connections (file handles); a container often
        # allows only 1024 open files, so only the most recent MAX_OPEN_INDEXES stay open.
        self._indexes: OrderedDict[str, IndexDB] = OrderedDict()
        # Entry texts, kept once on the server (sectionstore). The counts are rebuilt from every entry's text map
        # before any job runs; an entry whose pieces went missing is indexed again from its upload.
        self.store = sectionstore.Store(settings.data_dir / "store", sectionstore.BlockCache(settings.cache_mb << 20))
        missing = self.store.reconcile(Counter(h for e in self.list() for h in sectionstore.map_hashes(self.entry_dir(e.id))))
        for e in self.list():
            if e.status == "ready" and missing.intersection(sectionstore.map_hashes(self.entry_dir(e.id))):
                (self.entry_dir(e.id) / sectionstore.TEXT_MAP).unlink(missing_ok=True)
                e.status, e.stage, e.progress = "indexing", "Waiting", 0.0
                self._save(e)
        for e in self.list():          # unpacked log copies of entries stored before they were dropped
            if e.status == "ready" and (self.entry_dir(e.id) / sectionstore.TEXT_MAP).exists():
                logsources.drop_files(self.entry_dir(e.id))
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="cpv-index") if start_jobs else None
        if self._pool:
            for e in self.list():
                if e.status == "indexing":
                    self._pool.submit(self._index_job, e.id)
                elif e.status == "ready" and e.kind != "cpview" and self._is_legacy(e.id):
                    self._pool.submit(self._move_job, e.id)       # a 0.4.7 entry: its text into the store
                elif e.status == "ready" and e.kind != "cpview" and e.search_status in ("building", ""):
                    self._pool.submit(self._search_job, e.id)   # builds the full index after, if asked
                elif e.full_status == "building" and e.search_status == "ready":
                    self._pool.submit(self._full_job, e.id)
            self._pool.submit(self._recount_opened)     # sizes saved before the charts' databases counted
            self._tidier = threading.Thread(target=self._tidy_all, name="cpv-tidy", daemon=True)
            self._tidier.start()

    # ---------- storage ----------
    def close(self) -> None:
        self._closing.set()
        if self._pool:
            self._tidier.join()
            self._pool.shutdown(wait=True, cancel_futures=True)
        with self._lock:
            for idx in self._indexes.values():
                idx.close()
            self._indexes.clear()
            self._con.close()
        self.store.close()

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
        tmp = self.settings.data_dir / "tmp" / f"upload-{e.id}{_ext(e.filename)}"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        try:
            with open(tmp, "wb") as f:
                while chunk := stream.read(CHUNK):
                    size += len(chunk)
                    if size > self.settings.max_upload_bytes:
                        raise FormatError(f"Upload too large (limit {self.settings.max_upload_bytes} bytes).")
                    f.write(chunk)
            return self.adopt(filename, tmp, nickname=nickname, case_number=case_number, note=note)
        finally:
            tmp.unlink(missing_ok=True)

    def adopt(self, filename: str, src: Path, nickname: str = "", case_number: str = "", note: str = "") -> Entry:
        """Move an already-received file (same filesystem) into a new entry, or, for a log collection whose case
        number already has an entry, into that entry (see _join_case)."""
        joined = self._join_case(filename, src, case_number)
        if joined is not None:
            return joined
        labels = {"nickname": nickname, "case_number": case_number, "note": note}
        if bundles.cpinfos(filename, src):
            return self._bundle(filename, src, labels)
        return self._new_entry(Path(filename or "upload").name, src, **labels)

    def _new_entry(self, filename: str, src: Path, nickname: str = "", case_number: str = "", note: str = "") -> Entry:
        """An entry for src (moved into it), queued for indexing."""
        e = Entry(id=uuid.uuid4().hex, filename=filename, nickname=nickname.strip(),
                  case_number=case_number.strip(), note=note.strip(),
                  uploaded_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
        e.stage = "Waiting"
        d = self.entry_dir(e.id)
        d.mkdir(parents=True)
        dst = d / f"original{_ext(e.filename)}"
        shutil.move(str(src), dst)
        e.size_bytes = dst.stat().st_size
        self._save(e)
        if self._pool:
            self._pool.submit(self._index_job, e.id)
        return e

    def _bundle(self, filename: str, src: Path, labels: dict) -> Entry:
        """An upload holding cpinfos: one entry per cpinfo (labels copied), named "<folder>/<name>"; every other
        member is added to the cpinfo of its folder (or the nearest one above), as if added with Add logs. Members
        no folder places are matched by host once the cpinfos are indexed; the rest become one collection entry.
        Returns the first entry, with .bundle the ids of all the cpinfo entries."""
        tmp = self.settings.data_dir / "tmp" / f"bundle-{uuid.uuid4().hex}"
        try:
            up = logsources.unpack_source(src, tmp, filename, self.settings.max_ratio, nested_max=0)
            files = sorted((p.relative_to(tmp).as_posix(), p) for p in up.files)
            cps = [(r, p) for r, p in files if bundles.is_cpinfo_name(r)]
            if not cps:
                return self._new_entry(Path(filename or "upload").name, src, **labels)
            names = bundles.display_names([r for r, _ in cps])
            entries = {r: self._new_entry(names[r], p, **labels) for r, p in cps}
            others = [(r, p) for r, p in files if not bundles.is_cpinfo_name(r)]
            owner = bundles.assign([r for r, _ in cps], [r for r, _ in others])
            groups: dict[str, list[tuple[str, Path]]] = {}
            rest: list[tuple[str, Path]] = []
            for r, p in others:
                (groups.setdefault(owner[r], []) if owner[r] else rest).append((r, p))
            for cp, items in groups.items():
                base = Path(cp).parent.as_posix()
                self._attach_members(entries[cp].id, items, base, tmp)
            if rest:
                hold = self.settings.data_dir / "tmp" / f"bundle-rest-{uuid.uuid4().hex}"
                hold.mkdir(parents=True)
                moved = []
                for r, p in rest:
                    dst = hold / r
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(p), dst)
                    moved.append((r, dst))
                ids = [e.id for e in entries.values()]
                if self._pool:
                    self._pool.submit(self._bundle_rest, filename, ids, moved, hold, labels)
            first = next(iter(entries.values()))
            first.bundle = [e.id for e in entries.values()]
            actions.ok("bundle", first.id, entries=len(entries), attached=sum(map(len, groups.values())),
                       rest=len(rest) or None, file=actions.name(filename))
            return first
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _attach_members(self, entry_id: str, items: list[tuple[str, Path]], base: str, scratch: Path) -> None:
        """Add bundle members to an entry: each archive as its own source, the loose files together as one."""
        loose = []
        for r, p in items:
            if logsources.ARCHIVE.search(r):
                try:
                    self.attach(entry_id, Path(r).name, p, queue=True)
                except (DuplicateSource, FormatError) as ex:
                    actions.failed("bundle-attach", entry_id, ex, file=actions.name(r))
            else:
                loose.append((r, p))
        if loose:
            tar = scratch / f"loose-{uuid.uuid4().hex}.tar"
            with tarfile.open(tar, "w") as tf:
                for r, p in loose:
                    rel = r[len(base) + 1:] if base not in ("", ".") and r.startswith(base + "/") else r
                    tf.add(p, arcname=rel)
            name = f"{(Path(base).name or 'bundle')} files.tar"
            try:
                self.attach(entry_id, name, tar, queue=True)
            except (DuplicateSource, FormatError) as ex:
                actions.failed("bundle-attach", entry_id, ex, file=name)

    def _bundle_rest(self, filename: str, ids: list[str], items: list[tuple[str, Path]], hold: Path,
                     labels: dict) -> None:
        """Bundle members no folder placed: to the cpinfo of the same host, once the cpinfos are indexed; the
        rest into one collection entry."""
        try:
            ready = [e for e in (self.wait(i, 6 * 3600) for i in ids) if e.status == "ready"]
            left = []
            for r, p in items:
                host = logsources.peek_host(p, Path(r).name, self.settings,
                                            self.settings.data_dir / "tmp" / f"peek-{uuid.uuid4().hex}")
                target = next((e for e in ready if host and host in host_names(e.facts)), None)
                if target is None:
                    left.append((r, p))
                    continue
                try:
                    self.attach(target.id, Path(r).name, p, queue=True)
                except (DuplicateSource, FormatError, NotReady) as ex:
                    actions.failed("bundle-attach", target.id, ex, file=actions.name(r))
            if left:
                tar = hold / "rest.tar"
                with tarfile.open(tar, "w") as tf:
                    for r, p in left:
                        tf.add(p, arcname=r)
                stem = re.sub(r"\.(zip|tar|tgz|tar\.(gz|bz2|xz))$", "", Path(filename).name, flags=re.I)
                self._new_entry(f"{stem} (other files).tar", tar, **labels)
        except Exception as ex:                       # noqa: BLE001  (a background job: log it, never raise)
            actions.failed("bundle-rest", ids[0] if ids else "-", ex)
        finally:
            shutil.rmtree(hold, ignore_errors=True)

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

    def case_entries(self, entry_id: str) -> list[Entry]:
        """The entries sharing this one's case number (spaces and case ignored), it first, then newest first; empty
        without a case number."""
        e = self.get(entry_id)
        key = self._case_key(e.case_number)
        return [e] + [x for x in self.list() if x.id != e.id and self._case_key(x.case_number) == key] if key else []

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
        d = self.entry_dir(entry_id)
        hashes = sectionstore.map_hashes(d)
        shutil.rmtree(d, ignore_errors=True)
        self.store.release(hashes)   # an index job still running for it releases what it stored itself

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
            dup = logsources.duplicate_of(d, meta["n"])
            if dup is not None:
                shutil.rmtree(d / "attached" / f"src-{meta['n']}", ignore_errors=True)
                ex = DuplicateSource(f"{filename} is already attached as source {dup}: every file in it is there.")
                actions.failed("attach", entry_id, ex, type=actions.ext(filename), bytes=size,
                               file=actions.name(filename))
                raise ex
        actions.ok("attach", entry_id, type=actions.ext(filename), bytes=size, kind=(meta or {}).get("kind"),
                   reindex="later" if not reindex else None, file=actions.name(filename))
        if reindex:
            with self._lock:
                busy = self.get(entry_id).status == "indexing"
                if busy:
                    self._again.add(entry_id)     # the running index job re-indexes when it ends
            if not busy:
                self.reindex_logs(entry_id)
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
            same = [e for e in cands if host and host in host_names(e.facts)]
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
        self.reindex_logs(entry_id)
        return self.get(entry_id)

    def original_path(self, entry_id: str) -> Path:
        e = self.get(entry_id)
        return self.entry_dir(entry_id) / f"original{_ext(e.filename)}"

    # ---------- the upload's other files ----------
    @contextmanager
    def open_extra(self, entry_id: str, name: str):
        """A file that came with the upload: yields (stream, size), from the entry's folder when it is kept there, else
        from inside the upload."""
        if name not in self.get(entry_id).extras:
            raise KeyError(name)
        p = self.entry_dir(entry_id) / "extras" / name
        try:
            f = open(p, "rb")
        except FileNotFoundError:
            chain = self._origins(entry_id).get(name)
            if chain is None:
                raise KeyError(name) from None
            with open_member(self.original_path(entry_id), chain) as found:
                yield found
            return
        with f:
            yield f, p.stat().st_size

    def cpview_db(self, entry_id: str, name: str) -> Path:
        """The plain SQLite file of one of the entry's CPView databases, unpacked the first time; the packed copy goes
        then (the upload has it)."""
        d = self.entry_dir(entry_id)
        src = d / "extras" / name
        if not src.exists() and self._origins(entry_id).get(name) == []:
            src = self.original_path(entry_id)                 # the upload is the database

        def unpacked() -> None:
            if src.parent.name == "extras" and name in self._origins(entry_id):
                src.unlink(missing_ok=True)
            self.recount(entry_id)
        return cpview.prepare(name, src, d / "cpview", lambda: self.open_extra(entry_id, name), unpacked)

    def _origins(self, entry_id: str) -> dict[str, list[int]]:
        try:
            return json.loads((self.entry_dir(entry_id) / ORIGINS).read_text())
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _drop_extras(d: Path, origins: dict[str, list[int]]) -> None:
        """Remove the extras the upload holds, once origins says where. A CPView database not unpacked yet stays:
        opening its charts would mean reading through the whole upload."""
        tmp = d / (ORIGINS + ".tmp")
        tmp.write_text(json.dumps(origins))
        tmp.replace(d / ORIGINS)
        for name in origins:
            p = d / "extras" / name
            if is_cpview_name(name) and not (d / "cpview" / (name.removesuffix(".gz") + ".sqlite")).exists():
                continue
            p.unlink(missing_ok=True)

    def _entry_work(self, entry_id: str) -> threading.Lock:
        with self._lock:
            return self._working.setdefault(entry_id, threading.Lock())

    def _tidy_all(self) -> None:
        """At startup, entries of earlier versions: what they keep twice goes. One at a time, beside the index jobs."""
        try:
            for e in self.list():
                if self._closing.is_set():
                    return
                try:
                    self._tidy_extras(e.id)
                    self._recut(e.id)
                except KeyError:
                    continue                                   # deleted meanwhile
                except Exception as ex:  # noqa: BLE001 - the entry works as it is; tried again next start
                    actions.failed("tidy", e.id, ex)
        finally:
            self._tidied.set()
        if self._held and not self._closing.wait(HOLD_S):
            self.release_held()

    def release_held(self) -> None:
        held, self._held = self._held, []
        self.store.release(held)

    def _recut(self, entry_id: str) -> None:
        """The text of an entry from before 0.6.0, in whole sections, into pieces that near-identical texts share. Its
        offsets stay, so the index does too; the old pieces go HOLD_S later (or at the next start)."""
        d = self.entry_dir(entry_id)
        with self._entry_work(entry_id):
            e, m = self.get(entry_id), sectionstore.read_map(d)
            if (e.status != "ready" or e.search_status != "ready" or e.full_status == "building" or not m
                    or m.get("v") == sectionstore.MAP_VERSION):
                return
            pieces = sectionstore.recut(self.store, m["size"], m["pieces"])
            try:
                sectionstore.write_map(d, m["size"], pieces)
            except BaseException:
                self.store.release([h for _, _, h in pieces])
                raise
            if not d.exists():
                self.store.release([h for _, _, h in pieces])
            self._held += [h for _, _, h in m["pieces"]]
            with self._lock:
                idx = self._indexes.pop(entry_id, None)
                if idx:
                    idx.close()       # requests still reading it finish first
            self.recount(entry_id)

    def wait_tidy(self, timeout: float) -> bool:
        return self._tidied.wait(timeout)

    def _tidy_extras(self, entry_id: str) -> None:
        d = self.entry_dir(entry_id)
        with self._entry_work(entry_id):
            e = self.get(entry_id)
            if e.status != "ready" or (d / ORIGINS).exists():
                return
            before = procs.folder_size(d)
            extras = d / "extras"
            for p in [p for p in extras.rglob("*") if p.is_file()]:
                if p.relative_to(extras).as_posix() not in e.extras:
                    p.unlink()                                 # a log collection's, listed nowhere

            def same(name: str, head: bytes, rest) -> bool:
                p = extras / name
                if name not in e.extras or not p.exists():
                    return name in e.extras
                with open(p, "rb") as f:
                    if f.read(len(head)) != head:
                        return False
                    while a := rest.read(CHUNK):
                        if f.read(len(a)) != a:
                            return False
                    return not f.read(1)
            original = self.original_path(entry_id)
            if e.kind == "cpview":
                p = extras / e.filename
                origins = {e.filename: []} if not p.exists() or filecmp.cmp(p, original, shallow=False) else {}
                if origins:
                    p.unlink(missing_ok=True)
            else:
                origins = locate(original, same) if any(not history.is_history(x) for x in e.extras) else {}
            self._drop_extras(d, origins)
            for name in e.cpview:                              # a plain database is read where it is
                p = extras / name
                if not p.exists() and origins.get(name) == []:
                    p = original
                if p.exists() and cpview.is_plain(p):
                    (d / "cpview" / (name.removesuffix(".gz") + ".sqlite")).unlink(missing_ok=True)
            self.recount(entry_id)
            freed = before - procs.folder_size(d)
        if freed > 0:
            actions.ok("tidy", entry_id, freed=freed)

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
                idx = IndexDB(d / "index.db", sectionstore.open_text(d, self.store))
                self._indexes[entry_id] = idx
                while len(self._indexes) > MAX_OPEN_INDEXES:
                    _old, gone = self._indexes.popitem(last=False)
                    gone.close()      # requests still reading it finish first (their connections close after)
            return idx

    def total_disk_bytes(self) -> int:
        """Disk the library takes: each entry counts its stored text whole (disk_bytes), so the sharing is taken
        off once here."""
        t = self.store.totals()
        return sum(e.disk_bytes or e.size_bytes for e in self.list()) - t["stored_bytes_unshared"] + t["stored_bytes"]

    def _disk(self, d: Path) -> int:
        """An entry's disk use: its folder plus its text's pieces as stored, counted as if it held them alone."""
        return _dir_size(d) + sum(self.store.stored_size(h) for h in sectionstore.map_hashes(d))

    def recount(self, entry_id: str) -> None:
        """Measure an entry's disk use again: opening its CPView charts unpacks the database into its folder."""
        n = self._disk(self.entry_dir(entry_id))
        with self._lock:
            try:
                e = self.get(entry_id)
            except KeyError:
                return
            if e.disk_bytes != n:
                e.disk_bytes = n
                self._save(e)

    def _recount_opened(self) -> None:
        for e in self.list():
            if e.status == "ready" and (self.entry_dir(e.id) / "cpview").is_dir():
                self.recount(e.id)

    def _is_legacy(self, entry_id: str) -> bool:
        d = self.entry_dir(entry_id)
        return not (d / sectionstore.TEXT_MAP).exists() and (d / "cpinfo.info").exists()

    def _store_text(self, d: Path, info: Path) -> None:
        """Move the entry's text file into the store: pieces cut at its sections, the map written, the file deleted.
        The pieces of an earlier map are released after the new map is in place (shared ones never drop to 0)."""
        old = sectionstore.map_hashes(d)
        pieces = sectionstore.store_file(self.store, info, _sections_bounds(d / "index.db"))
        try:
            sectionstore.write_map(d, info.stat().st_size, pieces)
        except BaseException:
            self.store.release([h for _, _, h in pieces])
            raise
        if not d.exists():                  # deleted meanwhile: nothing will release them later
            self.store.release([h for _, _, h in pieces])
        info.unlink(missing_ok=True)
        self.store.release(old)

    def reindex(self, entry_id: str) -> None:
        e = self.get(entry_id)
        with self._lock:
            idx = self._indexes.pop(entry_id, None)
            if idx:
                idx.close()
        e.status, e.error, e.progress, e.stage = "indexing", None, 0.0, "Waiting"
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
            e.disk_bytes = self._disk(d)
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
            build_full(d / "index.db", progress, sectionstore.open_text(d, self.store))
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
            cur.disk_bytes = self._disk(d)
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
    def _set_progress(self, entry_id: str, p: float, stage: str | None = None) -> None:
        with self._lock:
            if stage is None:
                self._con.execute("update entries set progress=? where id=?", (round(p, 3), entry_id))
            else:
                self._con.execute("update entries set progress=?, stage=? where id=?", (round(p, 3), stage, entry_id))
            self._con.commit()

    def _stager(self, entry_id: str):
        """Progress reports for one index run: stage(name, at) starts a stage at overall progress at; within(lo, hi)
        returns a callback mapping a stage's own 0..1 onto lo..hi. Overall progress never goes back, and the
        database is written at most every 2%."""
        last = [0.0]

        def stage(name: str | None, at: float) -> None:
            last[0] = max(last[0], at)
            self._set_progress(entry_id, last[0], name)

        def within(lo: float, hi: float):
            def cb(p: float) -> None:
                v = lo + (hi - lo) * max(0.0, min(p, 1.0))
                if v - last[0] >= 0.02:
                    last[0] = v
                    self._set_progress(entry_id, v)
            return cb
        return stage, within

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
        """Index an entry (sections, facts, then its search index), and log what it cost in disk and memory."""
        d = self.entry_dir(entry_id)
        store = self.store.totals()["stored_bytes"]
        with self._entry_work(entry_id), procs.watch(d) as peak:
            self._index_run(entry_id)
        try:
            e = self.get(entry_id)
        except KeyError:
            return
        if e.status != "ready":
            return
        upload = sum(p.stat().st_size for p in d.rglob("original*") if p.is_file())
        gz = sum(p.stat().st_size for p in (d / "extras").rglob("*") if p.is_file() and "cpviewdb" in p.name.lower())
        actions.ok("size", entry_id, group=capacity.kind_of(e.kind, e.facts, bool(gz)), upload=upload,
                   disk=procs.folder_size(d), unpacked=peak.unpacked or None, tmp_peak=peak.disk,
                   store_new=max(0, self.store.totals()["stored_bytes"] - store), cpview_gz=gz or None,
                   rss_peak=peak.memory or None)

    def _index_run(self, entry_id: str) -> None:
        """Phase 1: unpack, find sections, read facts. The cpinfo is browsable when this ends."""
        try:
            self.get(entry_id)
        except KeyError:
            return
        d = self.entry_dir(entry_id)
        result: dict = {}
        t0 = time.monotonic()
        stage, within = self._stager(entry_id)
        try:
            for p in d.glob("index*"):
                p.unlink()
            for p in (d / "cpinfo.info", d / ORIGINS):
                p.unlink(missing_ok=True)
            for x in ("extras", "embedded", "cpview"):
                shutil.rmtree(d / x, ignore_errors=True)
            stage("Unpacking", 0.0)
            try:
                m = materialize(self.original_path(entry_id), d, self.settings, within(0.0, 0.5))
            except FormatError as ex:
                if not any(s in str(ex) for s in COLLECTION_FALLBACK):
                    raise
                m = self._as_collection(entry_id, d)
            if m.kind == "cpview":
                name = self.get(entry_id).filename
                self._drop_extras(d, {name: []})               # the upload is the database: nothing to copy
                result.update(status="ready", error=None, progress=1.0, stage="", kind="cpview", extras=[name], cpview=[name],
                              facts={"Type": "CPView history"}, search_status="n/a")
                raise _Done()
            collection = m.kind == "collection"
            unpacked = [attached.DOMAINS] * bool(m.domain_archives) + [attached.VS_LEAN] * bool(m.vs_archives)
            if collection or m.domain_archives or m.vs_archives or (d / "attached").is_dir() or len(m.extras) > 1:
                stage("Adding logs", 0.5)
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
                parts = attached.apply_main(d, m.info_path, self.settings)
                if logsources.sources(d) and m.info_path.stat().st_size and not logsources._ends_nl(m.info_path):
                    with open(m.info_path, "ab") as f:      # what the logs would add first: the main part's end
                        f.write(b"\n")
                # the logs part starts here (see _logs_job); a collection's whole text is its logs: its Sources
                # header lists every source, so it changes with them
                main_size = 0 if collection else m.info_path.stat().st_size
                aliases: set = set()
                result["attachments"] = parts + logsources.apply(d, m.info_path, host, settings=self.settings,
                                                                 aliases_out=aliases)
                stage(None if again else "Reading sections", 0.7)
                for p in d.glob("index*"):
                    p.unlink()
                build_structure(m.info_path, d / "index.db", main_size)
                stage(None if again else "Reading facts", 0.9)
                idx = IndexDB(d / "index.db", m.info_path)
                try:
                    result["facts"] = _with_aliases(logsources.merge_facts(
                        logsources.sources(d), facts_mod.extract(self.ruleset_provider(), idx), collection), aliases)
                finally:
                    idx.close()
                if again or collection or not self._vsx_join(entry_id, result["facts"]):
                    break
            stage("Reading history", 0.93)
            result["extras"] = [str(p.relative_to(d / "extras")) for p in m.extras]
            idx = IndexDB(d / "index.db", m.info_path)
            try:
                result["extras"] = self._history(d, idx, result["facts"], result["extras"], within(0.93, 0.96))
                cgdigest.ensure(d, idx, within(0.96, 0.99), self._cg_stage(stage, 0.96), self._cg_log())
            finally:
                idx.close()
            result["cpview"] = [x for x in result["extras"] if is_cpview_name(x)]
            self._store_text(d, m.info_path)
            logsources.drop_files(d)       # their text is in the store now; unpacked again when the logs change
            for x in unpacked:             # the same, unpacked again from the upload at the next index
                shutil.rmtree(d / "attached" / x, ignore_errors=True)
            self._drop_extras(d, {k: v for k, v in m.origins.items() if k in result["extras"]})
            result.update(status="ready", error=None, progress=1.0, stage="", search_status="building", search_progress=0.0,
                          kind="collection" if collection else "cpinfo")
        except _Done:
            pass
        except Exception as ex:  # noqa: BLE001 - any failure is shown to the user on the entry
            result.update(status="failed", error=actions.message(ex), search_status="", stage="")
            actions.failed("index", entry_id, ex, secs=f"{time.monotonic() - t0:.1f}")
        else:
            src = next((a for a in result.get("attachments") or [] if a.get("n") == 0), None) \
                if result.get("kind") == "collection" else None
            actions.ok("index", entry_id, kind=result.get("kind"), status=result.get("status"),
                       secs=f"{time.monotonic() - t0:.1f}", sources=len(result.get("attachments") or []) or None,
                       source=src.get("kind") if src else None, source_title=src.get("title") if src else None)
        if not d.exists():
            return  # deleted while indexing
        with self._lock:
            try:
                cur = self.get(entry_id)  # re-read: labels may have been edited meanwhile
            except KeyError:
                return
            for k, v in result.items():
                setattr(cur, k, v)
            cur.disk_bytes = self._disk(d)
            self._save(cur)
            again = entry_id in self._again       # logs joined it while this job ran: index once more
            self._again.discard(entry_id)
        if again and result.get("status") != "failed":
            self.reindex_logs(entry_id)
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

    def _part_meta(self, entry_id: str) -> dict | None:
        """vsx.part_meta for an entry, from its text (the VSX Information section and its subsections)."""
        try:
            idx = self.index(entry_id)
        except (NotReady, KeyError):
            return None
        secs = idx.sections()
        top = next((s for s in secs if s.level == 1 and s.name.startswith("VSX Information (CTX")), None)
        if top is None:
            return None
        nxt = next((s for s in secs if s.id > top.id and s.level == 1), None)
        raw = idx.read(top.start, nxt.start if nxt else idx.src.size)      # start: at the title block
        return vsx.part_meta_of(vsx.info_section_of(raw.decode("utf-8", "replace").splitlines(keepends=True)))

    def _take_part(self, box_id: str, vs: Entry, facts: dict) -> None:
        """Store vs's upload as a part of box_id (with its labels), give the box the case number if it has none,
        and remove the standalone entry."""
        meta = self._part_meta(vs.id) or {"vsid": int(facts["VSX context"])}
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

    def _has_parts(self, entry_id: str) -> bool:
        """Indexed with a main part and a logs part apart (by this version), so the logs can be rebuilt alone."""
        d = self.entry_dir(entry_id)
        try:
            meta = read_meta(d / "index.db")
            shards = json.loads(search_db_path(d / "index.db").read_text())["shards"]
        except (OSError, ValueError, sqlite3.Error, KeyError):
            return False
        if "main_size" not in meta or not (d / sectionstore.TEXT_MAP).exists() or any("part" not in s for s in shards):
            return False
        main_size = int(meta["main_size"])
        text = sectionstore.open_text(d, self.store)
        return main_size == 0 or text.read(main_size - 1, main_size) == b"\n"

    def reindex_logs(self, entry_id: str) -> None:
        """The added logs changed: rebuild only the logs part when the entry has one apart, else index it whole."""
        e = self.get(entry_id)
        if e.status != "ready" or e.search_status != "ready" or not self._has_parts(entry_id):
            self.reindex(entry_id)
            return
        with self._lock:
            idx = self._indexes.pop(entry_id, None)
            if idx:
                idx.close()
        e.status, e.error, e.progress, e.stage = "indexing", None, 0.0, "Waiting"
        self._save(e)
        if self._pool:
            self._pool.submit(self._logs_job, entry_id)

    def _cg_log(self) -> Path:
        """The CloudGuard build log: each digest build's sizes and timing, to make the estimates better."""
        return self.settings.data_dir / cgdigest.BUILD_LOG

    @staticmethod
    def _cg_stage(stage, at: float):
        return lambda est: stage(f"Reading the CloudGuard log ({cgdigest.about(est)})", at)

    @staticmethod
    def _history(d: Path, idx: IndexDB, facts: dict, extras: list[str], progress=None) -> list[str]:
        """The Logs history step: set the Timezone fact (when the machine names one) and write
        extras/history.cpview.db from the log sections. Returns the extras list with the history DB in it, or
        without it when there was nothing to chart."""
        zone, where = history.zone_of(idx, facts)
        if where:
            facts["Timezone"], facts["Timezone from"] = zone, where
        names = history.build(idx, d / "extras", facts, progress)
        return [x for x in extras if not history.is_history(x)] + names

    def _logs_job(self, entry_id: str) -> None:
        with self._entry_work(entry_id):
            self._logs_run(entry_id)

    def _logs_run(self, entry_id: str) -> None:
        """Rebuild the logs part (every stored log source, against the main part's own files, deduplicated as a
        whole index would) without unpacking, parsing or searching the main upload again."""
        d = self.entry_dir(entry_id)
        db = d / "index.db"
        stage, within = self._stager(entry_id)
        part = d / "logs.part"
        t0 = time.monotonic()
        try:
            e = self.get(entry_id)
            meta = read_meta(db)
            main_size, main_n = int(meta["main_size"]), int(meta["main_sections"])
            old = sectionstore.read_map(d)
            text = sectionstore.PiecedText(self.store, old["size"], old["pieces"])
            stage("Adding logs", 0.1)
            main_idx = IndexDB(db, text)
            try:
                own = logsources.own_files([s for s in main_idx.sections() if s.id < main_n], text.read)
            finally:
                main_idx.close()
            collection = e.kind == "collection"
            host = "" if collection else e.facts.get("Hostname", "")
            part.write_bytes(b"")
            if collection:
                logsources.synthetic_header(part, logsources.sources(d))
            aliases: set = set()
            logs = logsources.apply(d, part, host, out=part, own=own, read=text.read, settings=self.settings,
                                    aliases_out=aliases)
            stage("Reading sections", 0.5)
            logs_secs = replace_logs(db, part)
            main_pieces = [p for p in old["pieces"] if p[1] <= main_size]
            new = sectionstore.store_file(self.store, part, [x - main_size for s in logs_secs for x in (s.start, s.end)]) \
                if part.stat().st_size else []
            pieces = main_pieces + [[a + main_size, z + main_size, h] for a, z, h in new]
            try:
                sectionstore.write_map(d, main_size + part.stat().st_size, pieces)
            except BaseException:
                self.store.release([h for _, _, h in new])
                raise
            self.store.release([h for a, z, h in old["pieces"] if z > main_size])
            part.unlink(missing_ok=True)
            text = sectionstore.open_text(d, self.store)
            stage("Reading facts", 0.8)
            idx = IndexDB(db, text)
            try:
                facts = _with_aliases(logsources.merge_facts(logsources.sources(d),
                                                             facts_mod.extract(self.ruleset_provider(), idx),
                                                             collection), aliases)
                stage("Reading history", 0.82)
                extras = self._history(d, idx, facts, e.extras, within(0.82, 0.85))
                cgdigest.ensure(d, idx, within(0.85, 0.9), self._cg_stage(stage, 0.85), self._cg_log())
            finally:
                idx.close()
            searching = within(0.9, 0.99)
            stale = build_search(text, db, lambda done, total: searching(done / max(total, 1)), only_logs=True)
            for p in stale:
                p.unlink(missing_ok=True)
            remove_full(db)
            logsources.drop_files(d)
            with self._lock:
                cur = self.get(entry_id)
                cur.attachments = [a for a in cur.attachments if a.get("kind") == "vs"] + logs
                cur.facts = facts
                cur.extras, cur.cpview = extras, [x for x in extras if is_cpview_name(x)]
                cur.status, cur.error, cur.progress, cur.stage = "ready", None, 1.0, ""
                cur.search_status, cur.search_progress = "ready", 1.0
                rebuild_full = cur.full_status in ("ready", "building")
                cur.full_status, cur.full_progress, cur.full_bytes = ("building" if rebuild_full else ""), 0.0, 0
                cur.disk_bytes = self._disk(d)
                self._save(cur)
                again = entry_id in self._again
                self._again.discard(entry_id)
            actions.ok("add-logs", entry_id, sources=len(logs) or None, secs=f"{time.monotonic() - t0:.1f}")
        except KeyError:
            return                                   # deleted meanwhile
        except Exception as ex:  # noqa: BLE001 - the whole index rebuilds the same thing from the stored files
            part.unlink(missing_ok=True)
            actions.failed("add-logs", entry_id, ex, secs=f"{time.monotonic() - t0:.1f}")
            if d.exists():
                self._pool.submit(self._index_job, entry_id) if self._pool else None
            return
        if again:
            self.reindex_logs(entry_id)
        elif rebuild_full:
            self._full_job(entry_id)

    def _move_job(self, entry_id: str) -> None:
        """A 0.4.7 entry (its own cpinfo.info, shards holding the chunk text) into the section store, while it stays
        open and searchable: the text is stored and new shards are built beside the old ones, then the entry
        switches over and the old files go."""
        d = self.entry_dir(entry_id)
        info = d / "cpinfo.info"
        try:
            if not self._is_legacy(entry_id) or self.get(entry_id).status != "ready":
                return
            pieces = sectionstore.store_file(self.store, info, _sections_bounds(d / "index.db"))
            text = sectionstore.PiecedText(self.store, info.stat().st_size, pieces)
            try:
                old_shards = set(d.glob("index.search.*.db"))
                build_search(text, d / "index.db", swap=True)
                sectionstore.write_map(d, text.size, pieces)
            except BaseException:
                self.store.release(text.hashes())
                raise
            with self._lock:
                idx = self._indexes.pop(entry_id, None)
                if idx:
                    idx.close()       # requests still reading it finish first
            remove_full(d / "index.db")   # its chunk ids belonged to the old shards
            for p in old_shards:
                p.unlink(missing_ok=True)
            info.unlink(missing_ok=True)
            with self._lock:
                cur = self.get(entry_id)
                rebuild_full = cur.full_status == "ready"
                if rebuild_full:
                    cur.full_status, cur.full_progress, cur.full_bytes = "building", 0.0, 0
                elif cur.full_status:
                    cur.full_status, cur.full_progress, cur.full_bytes = "", 0.0, 0
                cur.disk_bytes = self._disk(d)
                self._save(cur)
            actions.ok("move-to-store", entry_id, pieces=len(pieces))
            if rebuild_full:
                self._full_job(entry_id)
        except KeyError:
            return
        except Exception as ex:  # noqa: BLE001 - it keeps working from its own file; tried again next start
            actions.failed("move-to-store", entry_id, ex)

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
            build_search(sectionstore.open_text(d, self.store), d / "index.db", progress)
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
            cur.disk_bytes = self._disk(d)
            self._save(cur)
        if wants_full:
            self._full_job(entry_id)
