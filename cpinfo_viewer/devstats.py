"""The dev page's numbers (CPV_DEV_PAGE=1 only): what the server is doing now, what went wrong, where the disk goes,
the last 30 days, and what uploads cost in disk (capacity).

devstats.json in the data folder keeps the days, the last problems and the watched index peaks across restarts.
Nothing here records an address, a user, a file name or a tab id: open browsers are counted from heartbeats whose
random tab id is held in memory for TAB_WINDOW_S and never written or shown.

`current` is the running app's instance, or None when the page is off; the search code calls the module function,
which does nothing then.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from collections import Counter, deque
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from . import actions, capacity, procs

FILE = "devstats.json"
TAB_WINDOW_S = 90       # Chrome runs background tabs' timers once a minute: a 60 s window would drop them
DAYS = 30
SAMPLE_S = 10           # CPU and memory
SPACE_OPEN_S = 60       # the disk is walked this often while the page is open,
SPACE_IDLE_S = 3600     # and this often otherwise, so every day has its size
PROBLEMS = 20           # kept
PEAKS = 50              # kept per kind
ARCHIVE_PARTS = {"tar", "tgz", "gz", "zip", "bz2", "xz", "7z", "tbz", "tbz2", "txz"}

current: "DevStats | None" = None


def _ms(xs, q: float):
    if not xs:
        return None
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(q * len(s)))] * 1000, 1)


def is_archive(ext: str) -> bool:
    return any(p in ARCHIVE_PARTS for p in (ext or "").lower().split(".") if p)


class DevStats:
    def __init__(self, data_dir: Path, library, version: str):
        self.data_dir, self.lib, self.version = Path(data_dir), library, version
        self.started = time.time()
        self._lock = threading.RLock()
        self._tabs: dict[str, float] = {}
        self._search: deque = deque(maxlen=500)
        self._search_n = self._search_cut = 0
        d = self._load()
        self._days: dict[str, dict] = d.get("days") or {}
        self._problems: deque = deque(d.get("problems") or [], maxlen=PROBLEMS)
        self._pending: set[str] = set(d.get("pending") or [])     # uploads whose first index has not ended
        self._peaks: dict[str, list[float]] = d.get("peaks") or {}
        self._space: dict | None = None
        self._space_at = 0.0
        self._walk = threading.Lock()
        self._viewed = 0.0
        self._prev = (time.monotonic(), procs.tree())
        self._use = {"cpu_percent": 0.0, "memory_bytes": sum(m for _, m in self._prev[1].values()), "workers": 0}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._sample, name="cpv-devstats", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    # ---------- the file ----------
    def _load(self) -> dict:
        try:
            d = json.loads((self.data_dir / FILE).read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        keep = sorted(self._days)[-DAYS:]
        self._days = {k: self._days[k] for k in keep}
        tmp = self.data_dir / (FILE + ".tmp")
        try:
            tmp.write_text(json.dumps({"days": self._days, "problems": list(self._problems),
                                       "pending": sorted(self._pending), "peaks": self._peaks}))
            tmp.replace(self.data_dir / FILE)
        except OSError:
            pass

    def _today(self) -> dict:
        d = self._days.setdefault(date.today().isoformat(), {})
        for f in ("archives", "files", "bytes", "failures", "generic"):
            d.setdefault(f, 0)
        d.setdefault("added", max(0, d["archives"] + d["files"] - d["failures"]))    # a day begun before 0.6.0
        return d

    # ---------- the sampler: runs without the page, so no number depends on who is looking ----------
    def _sample(self) -> None:
        self._space_at = time.monotonic()
        while not self._stop.wait(SAMPLE_S):
            now, use = time.monotonic(), procs.tree()
            then, prev = self._prev
            secs = sum(max(0.0, cpu - prev.get(pid, (0.0, 0))[0]) for pid, (cpu, _) in use.items())
            self._prev = (now, use)
            self._use = {"cpu_percent": round(100 * secs / max(now - then, 1e-6), 1),
                         "memory_bytes": sum(m for _, m in use.values()), "workers": len(use) - 1}
            if now - self._space_at >= (SPACE_OPEN_S if now - self._viewed < 3 * SAMPLE_S else SPACE_IDLE_S):
                try:
                    self._measure_space()
                except Exception:  # noqa: BLE001 - an entry may go away under the walk; the next one gets it
                    actions.log.exception("dev page: measuring the disk failed")

    # ---------- events ----------
    def on_action(self, action: str, entry: str, fields: dict, error: str | None) -> None:
        with self._lock:
            day = self._today()
            if error is not None:
                if action not in ("upload", "attach", "index", "add-logs", "search"):
                    return
                again = action == "index" and entry not in self._pending
                if action in ("upload", "attach") or (action == "index" and not again):
                    day["failures"] += 1
                self._pending.discard(entry)
                self._problem("re-index" if again else action, error)
            elif action in ("upload", "attach"):
                day["archives" if is_archive(str(fields.get("type") or "")) else "files"] += 1
                day["bytes"] += int(fields.get("bytes") or 0)
                if action == "attach" or fields.get("joined"):
                    day["added"] += 1
                else:
                    self._pending.add(entry)
            elif action == "index" and entry in self._pending and fields.get("status") == "ready":
                self._pending.discard(entry)
                day["added"] += 1
                if fields.get("source") == "generic":
                    day["generic"] += 1
            elif action == "size" and fields.get("group") and (fields.get("upload") or 0) >= capacity.SMALLEST:
                seen = self._peaks.setdefault(fields["group"], [])
                seen.append(round(fields["tmp_peak"] / fields["upload"], 2))
                del seen[:-PEAKS]
            else:
                return
            self._save()

    def _problem(self, what: str, reason: str) -> None:
        self._problems.append({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "what": what, "reason": reason[:300]})

    def server_error(self, route: str, method: str, status: int) -> None:
        with self._lock:
            self._problem(f"{method} {route}", f"The server answered {status}. The action log has the details.")
            self._save()

    def search(self, secs: float, cut: bool) -> None:
        with self._lock:
            self._search.append(secs)
            self._search_n += 1
            self._search_cut += cut

    def beat(self, tab: str) -> None:
        with self._lock:
            self._tabs[tab] = time.time()
            self._drop_tabs()

    def _drop_tabs(self) -> None:
        now = time.time()
        self._tabs = {t: at for t, at in self._tabs.items() if now - at <= TAB_WINDOW_S}

    # ---------- the page ----------
    def _measure_space(self) -> dict:
        """One walk of the data folder: its size by part and by entry, and what each kind of upload costs."""
        with self._walk:
            entries = {e.id: e for e in self.lib.list()}
            parts: Counter = Counter()
            folders: dict[str, Counter] = {}
            for root, _, files in os.walk(self.data_dir):
                where = Path(root).relative_to(self.data_dir).parts
                eid = where[1] if len(where) > 1 and where[0] == "cpinfos" else None
                for name in files:
                    try:
                        size = os.lstat(os.path.join(root, name)).st_size
                    except OSError:
                        continue
                    if eid is None:
                        parts["Section store" if where[:1] == ("store",) else "Other"] += size
                        continue
                    top = where[2] if len(where) > 2 else name
                    part = ("Uploads" if name.startswith("original") else
                            "Word index" if top.startswith("index.search") else
                            "Full index" if top.startswith("index.full") else
                            "Added logs" if top == "attached" else
                            "CPView and extras" if top in ("extras", "cpview", "embedded") else
                            "Sections and maps" if top.startswith(("index.db", "text.json")) else "Other")
                    parts[part] += size
                    f = folders.setdefault(eid, Counter())
                    f["all"] += size
                    f["upload"] += size if name.startswith("original") else 0
                    f["full"] += size if part == "Full index" else 0
                    f["packed"] += name.startswith("original") and name.endswith(".gz")
                    f["charts"] += top == "cpview"
                    if "cpviewdb" in name.lower():
                        f["cpview_gz" if name.endswith(".gz") else "cpview_open"] += size
            store = self.lib.store.totals()
            total = sum(parts.values())
            cost = []
            for eid, f in folders.items():
                e = entries.get(eid)
                if e is None or e.status != "ready" or not f["upload"]:
                    continue
                # charts not opened yet: count the database they will unpack (its packed copy goes then)
                later = 0 if f["cpview_open"] else f["cpview_gz"] * (capacity.CPVIEW_GROWTH - 1)
                if e.kind == "cpview" and f["packed"] and not f["charts"]:
                    later = f["upload"] * capacity.CPVIEW_GROWTH
                cost.append({"kind": capacity.kind_of(e.kind, e.facts, bool(f["cpview_gz"] or f["cpview_open"])),
                             "upload": f["upload"], "folder": f["all"] - f["full"] + later})
            ready = [e for e in entries.values() if e.status == "ready"]
            with self._lock:
                peaks = {k: list(v) for k, v in self._peaks.items()}
                self._today()["disk_bytes"] = total
                self._save()
            self._space = {
                "parts": [{"part": k, "bytes": v} for k, v in parts.most_common()], "total": total,
                "store": {**store, "saved_bytes": store["stored_bytes_unshared"] - store["stored_bytes"]},
                "largest": [{"name": entries[k].nickname or entries[k].filename, "kind": entries[k].kind,
                             "bytes": f["all"]} for k, f in sorted(folders.items(), key=lambda x: -x[1]["all"])
                            if k in entries][:10],
                "capacity": {"kinds": capacity.ratios(cost, store["stored_bytes"], peaks),
                             "entry_bytes": round((sum(c["folder"] for c in cost) + store["stored_bytes"]) / len(cost))
                             if cost else None,
                             "upload_bytes": round(median(c["upload"] for c in cost)) if cost else None,
                             "entries": len(ready), "kept": sum(e.keep for e in ready),
                             "jobs": self.lib.max_workers, "retention_days": self.lib.settings.retention_days}}
            self._space_at = time.monotonic()
            return self._space

    def snapshot(self) -> dict:
        self._viewed = time.monotonic()
        space = self._space or self._measure_space()
        es = self.lib.list()
        du = shutil.disk_usage(self.data_dir)
        with self._lock:
            self._drop_tabs()
            days = []
            for i in range(DAYS - 1, -1, -1):
                k = (date.today() - timedelta(days=i)).isoformat()
                d = self._days.get(k, {})
                n = d.get("archives", 0) + d.get("files", 0)
                days.append({"day": k, "archives": d.get("archives", 0), "files": d.get("files", 0), "received": n,
                             "added": d.get("added", max(0, n - d.get("failures", 0))),
                             "failed": d.get("failures", 0), "bytes": d.get("bytes", 0), "generic": d.get("generic", 0),
                             "disk_bytes": d.get("disk_bytes")})
            return {
                "version": self.version, "uptime_s": round(time.time() - self.started),
                "browsers": len(self._tabs), "cpus": os.cpu_count(), **self._use,
                "queue": {"waiting": sum(e.status == "indexing" and e.stage == "Waiting" for e in es),
                          "indexing": sum(e.status == "indexing" and e.stage != "Waiting" for e in es),
                          "searching": sum(e.status == "ready" and "building" in (e.search_status, e.full_status)
                                           for e in es)},
                "disk": {"total": du.total, "free": du.free},
                "search": {"n": self._search_n, "p50_ms": _ms(self._search, 0.5), "p95_ms": _ms(self._search, 0.95),
                           "cut": self._search_cut},
                "problems": list(self._problems)[::-1], "days": days, "space": space}


# ---------- module functions (no-ops when the page is off) ----------
def start(data_dir: Path, library, version: str) -> DevStats:
    global current
    stop()
    current = DevStats(data_dir, library, version)
    actions.listen(current.on_action)
    return current


def stop() -> None:
    global current
    if current is not None:
        actions.unlisten(current.on_action)
        current.close()
        current = None


def search(secs: float, cut: bool = False) -> None:
    if current is not None:
        current.search(secs, cut)


class Middleware:
    """Notes every /api request the server failed to answer (5xx), by its route."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        status = [500]

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                status[0] = msg["status"]
            await send(msg)
        try:
            await self.app(scope, receive, wrapped)
        finally:
            route = getattr(scope.get("route"), "path", None)
            if current is not None and status[0] >= 500 and route and route.startswith("/api/"):
                current.server_error(route, scope.get("method", "GET"), status[0])
