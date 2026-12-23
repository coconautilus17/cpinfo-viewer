"""The dev page's numbers (CPV_DEV_PAGE=1 only): space, resources, requests, uploads, use and open browsers.

Counters live in memory; a small daily totals file (devstats.json in the data folder) keeps "today" and the last
30 days across restarts. Nothing here records an address, a user, a file name or a tab id: open browsers are
counted from heartbeats whose random tab id is held in memory for TAB_WINDOW_S and never written or shown.

`current` is the running app's instance, or None when the page is off; the library and the search code call the
module functions, which do nothing then.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from collections import Counter, defaultdict, deque
from datetime import date, timedelta
from pathlib import Path
from statistics import median

from . import actions

FILE = "devstats.json"
TAB_WINDOW_S = 90       # Chrome runs background tabs' timers once a minute: a 60 s window would drop them
DAYS = 30
ARCHIVE_PARTS = {"tar", "tgz", "gz", "zip", "bz2", "xz", "7z", "tbz", "tbz2", "txz"}
# what a request to a route says the person opened (GET only)
VIEWS = [("/api/entries/{eid}/tree", "Viewer (cpinfo opened)"),
         ("/api/entries/{eid}/sections/{sid}/lines", "Section pages read"),
         ("/api/entries/{eid}/sections/{sid}/table", "Table view"),
         ("/api/entries/{eid}/sections/{sid}/sqlite", "SQLite view"),
         ("/api/entries/{eid}/sections/{sid}/download", "Section downloads"),
         ("/api/entries/{eid}/sections/{sid}/export", "Section exports"),
         ("/api/entries/{eid}/general-info", "General info"),
         ("/api/entries/{eid}/topology", "Topology"),
         ("/api/entries/{eid}/policy", "Policy"),
         ("/api/entries/{eid}/cpview/series", "CPView charts drawn"),
         ("/api/entries/{eid}/performance", "Performance"),
         ("/api/search", "Search across cpinfos"),
         ("/api/shares/{code}", "Shared links opened")]

current: "DevStats | None" = None


def _pct(xs, q: float):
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
        self._lock = threading.Lock()
        self._tabs: dict[str, float] = {}
        self._minutes: deque = deque(maxlen=60)          # [minute, requests, errors]
        self._routes: dict[str, dict] = defaultdict(lambda: {"n": 0, "4xx": 0, "5xx": 0, "t": deque(maxlen=300)})
        self._search: dict[str, deque] = defaultdict(lambda: deque(maxlen=500))
        self._search_cut: Counter = Counter()
        self._views: Counter = Counter()
        self._stages: dict[str, deque] = defaultdict(lambda: deque(maxlen=200))   # stage -> (secs, MB)
        self._pending: dict[str, tuple[str, int]] = {}    # uploaded entries waiting for their first index: ext, bytes
        self._failures: deque = deque(maxlen=20)
        self._cpu = (time.monotonic(), self._cpu_secs())
        self._space: tuple[float, dict] | None = None
        self._days = self._load()

    # ---------- the daily totals file ----------
    def _load(self) -> dict:
        try:
            d = json.loads((self.data_dir / FILE).read_text())
            return d.get("days", {}) if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        keep = sorted(self._days)[-DAYS:]
        self._days = {k: self._days[k] for k in keep}
        tmp = self.data_dir / (FILE + ".tmp")
        try:
            tmp.write_text(json.dumps({"days": self._days}))
            tmp.replace(self.data_dir / FILE)
        except OSError:
            pass

    def _today(self) -> dict:
        k = date.today().isoformat()
        d = self._days.setdefault(k, {})
        for f in ("archives", "files", "bytes", "failures", "generic"):
            d.setdefault(f, 0)
        d.setdefault("kinds", {})
        return d

    # ---------- events ----------
    def on_action(self, action: str, entry: str, fields: dict, error: str | None) -> None:
        with self._lock:
            day = self._today()
            if error is not None:
                if action in ("upload", "attach", "index", "add-logs"):
                    day["failures"] += 1
                    self._failures.append({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "action": action,
                                           "reason": error[:300]})
                    self._pending.pop(entry, None)
                    self._save()
                return
            if action in ("upload", "attach"):
                ext, size = str(fields.get("type") or ""), int(fields.get("bytes") or 0)
                day["archives" if is_archive(ext) else "files"] += 1
                day["bytes"] += size
                if action == "attach" or fields.get("joined"):
                    kind = f"Added log ({fields.get('kind') or 'joined a case entry'})"
                    day["kinds"][kind] = day["kinds"].get(kind, 0) + 1
                else:
                    self._pending[entry] = (ext, size)
                self._save()
            elif action == "index" and entry in self._pending and fields.get("status") == "ready":
                self._pending.pop(entry)
                kind = fields.get("kind") or "cpinfo"
                label = {"cpinfo": "cpinfo", "cpview": "CPView history"}.get(kind)
                if label is None:
                    src = fields.get("source") or "generic"
                    label = f"{fields.get('source_title') or 'Log collection'} ({src})"
                    if src == "generic":
                        day["generic"] += 1
                day["kinds"][label] = day["kinds"].get(label, 0) + 1
                self._save()

    def request(self, route: str, method: str, status: int, secs: float) -> None:
        minute = int(time.time() // 60)
        with self._lock:
            if not self._minutes or self._minutes[-1][0] != minute:
                self._minutes.append([minute, 0, 0])
            self._minutes[-1][1] += 1
            r = self._routes[f"{method} {route}" if method != "GET" else route]
            r["n"] += 1
            r["t"].append(secs)
            if 400 <= status < 500:
                r["4xx"] += 1
            elif status >= 500:
                r["5xx"] += 1
                self._minutes[-1][2] += 1
            if method == "GET" and status < 400:
                for prefix, view in VIEWS:
                    if route.startswith(prefix):
                        self._views[view] += 1
                        break

    def search(self, mode: str, secs: float, cut: bool) -> None:
        with self._lock:
            self._search[mode].append(secs)
            if cut:
                self._search_cut[mode] += 1

    def stage_times(self, times: dict[str, float], size_bytes: int) -> None:
        mb = max(size_bytes / 1e6, 0.001)
        with self._lock:
            for stage, secs in times.items():
                self._stages[stage].append((secs, mb))

    def beat(self, tab: str) -> None:
        now = time.time()
        with self._lock:
            self._tabs[tab] = now
            for t in [t for t, at in self._tabs.items() if now - at > TAB_WINDOW_S]:
                del self._tabs[t]

    # ---------- the page ----------
    @staticmethod
    def _cpu_secs() -> float:
        t = os.times()
        return t.user + t.system

    @staticmethod
    def _memory() -> int | None:
        try:
            with open("/proc/self/statm") as f:
                return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        except (OSError, ValueError, AttributeError):
            pass
        try:
            import resource
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        except (ImportError, AttributeError):
            return None

    def _space_now(self) -> dict:
        if self._space and time.time() - self._space[0] < 10:
            return self._space[1]
        parts: Counter = Counter()
        entries = {}
        root = self.data_dir / "cpinfos"
        for d in (root.iterdir() if root.is_dir() else []):
            for p in d.rglob("*"):
                if not p.is_file():
                    continue
                rel = p.relative_to(d).as_posix()
                part = ("Uploads" if rel.startswith("original") else
                        "Word index" if rel.startswith("index.search") else
                        "Full index" if rel.startswith("index.full") else
                        "Added logs" if rel.startswith("attached/") else
                        "CPView and extras" if rel.startswith(("extras/", "cpview/", "embedded/")) else
                        "Sections and maps" if rel.startswith(("index.db", "text.json")) else "Other")
                parts[part] += p.stat().st_size
        store = self.lib.store.totals()
        parts["Section store"] = sum(p.stat().st_size for p in (self.data_dir / "store").rglob("*") if p.is_file())
        known = sum(parts.values())
        total = sum(p.stat().st_size for p in self.data_dir.rglob("*") if p.is_file())
        parts["Other"] += max(0, total - known)
        for e in self.lib.list():
            entries[e.id] = {"name": e.nickname or e.filename, "kind": e.kind, "bytes": e.disk_bytes or e.size_bytes}
        du = shutil.disk_usage(self.data_dir)
        out = {"parts": [{"part": k, "bytes": v} for k, v in sorted(parts.items(), key=lambda x: -x[1])],
               "total": total, "store": {**store, "saved_bytes": store["stored_bytes_unshared"] - store["stored_bytes"]},
               "largest": sorted(entries.values(), key=lambda x: -x["bytes"])[:10],
               "disk": {"total": du.total, "used": du.used, "free": du.free}}
        with self._lock:
            self._today()["disk_bytes"] = total
        self._space = (time.time(), out)
        return out

    def snapshot(self) -> dict:
        space = self._space_now()
        now_m, now_cpu = time.monotonic(), self._cpu_secs()
        then_m, then_cpu = self._cpu
        self._cpu = (now_m, now_cpu)
        cpu_pct = round(100 * (now_cpu - then_cpu) / max(now_m - then_m, 1e-6), 1)
        es = self.lib.list()
        with self._lock:
            now = time.time()
            for t in [t for t, at in self._tabs.items() if now - at > TAB_WINDOW_S]:
                del self._tabs[t]
            days = []
            for i in range(DAYS - 1, -1, -1):
                k = (date.today() - timedelta(days=i)).isoformat()
                d = self._days.get(k, {})
                days.append({"day": k, "archives": d.get("archives", 0), "files": d.get("files", 0),
                             "bytes": d.get("bytes", 0), "failures": d.get("failures", 0),
                             "disk_bytes": d.get("disk_bytes")})
            month: Counter = Counter()
            for d in self._days.values():
                month.update(d.get("kinds", {}))
            routes = [{"route": k, "n": r["n"], "4xx": r["4xx"], "5xx": r["5xx"], "p50_ms": _pct(r["t"], 0.5),
                       "p95_ms": _pct(r["t"], 0.95)} for k, r in self._routes.items()]
            stages = {s: {"n": len(v), "secs_per_mb": round(median(x / mb for x, mb in v), 4) if v else None,
                          "p50_s": round(median(x for x, _ in v), 2) if v else None}
                      for s, v in self._stages.items()}
            out = {
                "browsers": {"open": len(self._tabs), "window_s": TAB_WINDOW_S},
                "uploads": {"today": dict(self._today()), "days": days, "kinds_30d": dict(month),
                            "recent_failures": list(self._failures)[::-1]},
                "requests": {"per_minute": [{"minute": m * 60, "n": n, "errors": e} for m, n, e in self._minutes],
                             "routes": sorted(routes, key=lambda r: -(r["p95_ms"] or 0))},
                "search": {"modes": {m: {"n": len(v), "p50_ms": _pct(v, 0.5), "p95_ms": _pct(v, 0.95),
                                         "cut": self._search_cut[m]} for m, v in self._search.items()}},
                "index": {"stages": stages},
                "use": dict(self._views.most_common()),
            }
        out["space"] = space
        out["resources"] = {
            "version": self.version, "uptime_s": round(time.time() - self.started), "pid": os.getpid(),
            "cpu_percent": cpu_pct, "cpu_seconds": round(now_cpu, 1), "memory_bytes": self._memory(),
            "cpus": os.cpu_count(), "cache": self.lib.store.cache.stats(),
            "queue": {"waiting": sum(e.status == "indexing" and e.stage == "Waiting" for e in es),
                      "indexing": sum(e.status == "indexing" and e.stage != "Waiting" for e in es),
                      "search_building": sum(e.status == "ready" and e.search_status == "building" for e in es),
                      "full_building": sum(e.full_status == "building" for e in es)},
            "entries": len(es)}
        return out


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
        current = None


def search(mode: str, secs: float, cut: bool = False) -> None:
    if current is not None:
        current.search(mode, secs, cut)


def stage_times(times: dict[str, float], size_bytes: int) -> None:
    if current is not None:
        current.stage_times(times, size_bytes)


class Middleware:
    """Times every /api request by its route (outside /api/dev/)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        t = time.monotonic()
        status = [500]

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                status[0] = msg["status"]
            await send(msg)
        try:
            await self.app(scope, receive, wrapped)
        finally:
            route = getattr(scope.get("route"), "path", None)
            stats = current
            if stats is not None and route and route.startswith("/api/") and not route.startswith("/api/dev/"):
                stats.request(route, scope.get("method", "GET"), status[0], time.monotonic() - t)
