"""Hang watchdog: restart the server when it stops responding, and tell people it happened.

Two processes. `serve` runs a small supervisor (`supervise`) that starts the real server as a child process and
restarts it when it dies. Inside the child, the event loop checks in every HEARTBEAT_S seconds by re-arming
faulthandler's timer. That timer runs in C, outside Python's global lock (GIL), so it still fires when one thread holds
the GIL in a long C call (a regex on a pathological line, see issue #7) and nothing else in Python can run. When the
loop has not checked in for `watchdog_s` seconds, it writes every thread's stack to a file and ends the child; the
supervisor then logs the incident to watchdog.log in the data folder, records it for the web page's warning pop-up, and
starts a new child.

The requests in progress are kept in a memory-mapped file, updated as each request starts and ends, so the
incident shows what was running when it hung, even a request that hung the moment it started.
"""
from __future__ import annotations

import faulthandler
import json
import mmap
import multiprocessing
import os
import signal
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings

HEARTBEAT_S = 2.0
KEEP_INCIDENTS = 50
LOG_MAX_BYTES = 5 * 1024**2
CRASH_RESTART_AFTER_S = 30     # restart a crashed server only if it ran this long (no restart loop on a bad start)
READY_WAIT_S = 120
INFLIGHT_BYTES = 64 * 1024


def wd_dir(data_dir: Path) -> Path:
    return data_dir / "watchdog"


def log_path(data_dir: Path) -> Path:
    return data_dir / "watchdog.log"


def _stacks_path(data_dir: Path) -> Path:
    return wd_dir(data_dir) / "stacks.txt"


def _inflight_path(data_dir: Path) -> Path:
    return wd_dir(data_dir) / "inflight.bin"


def _incidents_path(data_dir: Path) -> Path:
    return wd_dir(data_dir) / "incidents.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_json(path: Path, data) -> None:
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ---------------------------------------------------------------- incidents (read by the API, written by the supervisor)

def incidents(data_dir: Path, since_s: float = 7 * 86400) -> list[dict]:
    """Recent incidents, newest first."""
    cutoff = time.time() - since_s
    out = [i for i in _read_json(_incidents_path(data_dir), []) if i.get("epoch", 0) >= cutoff]
    return sorted(out, key=lambda i: i.get("epoch", 0), reverse=True)


def _save_incident(data_dir: Path, inc: dict) -> None:
    items = [i for i in _read_json(_incidents_path(data_dir), []) if i.get("id") != inc["id"]]
    items.append(inc)
    _write_json(_incidents_path(data_dir), items[-KEEP_INCIDENTS:])


def _log(data_dir: Path, text: str) -> None:
    p = log_path(data_dir)
    try:
        if p.exists() and p.stat().st_size > LOG_MAX_BYTES:
            os.replace(p, p.with_name(p.name + ".1"))
        with open(p, "a", encoding="utf-8") as f:
            f.write(text.rstrip("\n") + "\n\n")
    except OSError as e:
        print(f"watchdog: cannot write {p}: {e}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- child side: requests in progress + heartbeat

class InflightMiddleware:
    """Pure ASGI middleware that keeps the HTTP requests in progress (start time, method, path and query) and, once
    `publish_to` is called, mirrors them into a memory-mapped file on every change (a memory copy, no disk write)."""

    def __init__(self, app):
        self.app = app
        self.requests: dict[int, tuple[float, str, str]] = {}
        self.changes = 0
        self._ids = iter(range(1, 1 << 62))
        self._mm: mmap.mmap | None = None

    def publish_to(self, path: Path) -> None:
        with open(path, "w+b") as f:
            f.truncate(INFLIGHT_BYTES)
            self._mm = mmap.mmap(f.fileno(), INFLIGHT_BYTES)
        self._publish()

    def close(self) -> None:
        if self._mm is not None:
            self._mm.close()
            self._mm = None

    def _publish(self) -> None:
        if self._mm is None:
            return
        data = json.dumps(self.snapshot()).encode()
        while len(data) > INFLIGHT_BYTES - 8:
            data = json.dumps(self.snapshot()[: max(0, len(json.loads(data)) // 2)]).encode()
        self._mm[8:8 + len(data)] = data
        self._mm[0:8] = len(data).to_bytes(8, "little")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path") == "/api/health":   # health checks only queue behind a hang
            return await self.app(scope, receive, send)
        rid = next(self._ids)
        qs = scope.get("query_string", b"").decode("latin-1")
        target = scope.get("path", "") + ("?" + qs if qs else "")
        self.requests[rid] = (time.time(), scope.get("method", ""), target[:300])
        self.changes += 1
        self._publish()
        try:
            await self.app(scope, receive, send)
        finally:
            self.requests.pop(rid, None)
            self.changes += 1
            self._publish()

    def snapshot(self) -> list[dict]:
        rows = sorted(self.requests.values())
        return [{"started": t, "method": m, "target": p} for t, m, p in rows[:30]]


def _read_inflight(data_dir: Path) -> list[dict]:
    try:
        raw = _inflight_path(data_dir).read_bytes()
        n = int.from_bytes(raw[:8], "little")
        return json.loads(raw[8:8 + n]) if 0 < n <= len(raw) - 8 else []
    except (OSError, ValueError):
        return []


class Heartbeat:
    """Runs in the server's event loop: re-arms the faulthandler timer, which ends the process if it is not re-armed
    in time."""

    def __init__(self, data_dir: Path, limit_s: float, inflight: InflightMiddleware | None):
        self.data_dir = data_dir
        self.limit_s = limit_s
        self.inflight = inflight
        self._file = None

    def start(self) -> None:
        wd_dir(self.data_dir).mkdir(parents=True, exist_ok=True)
        self._file = open(_stacks_path(self.data_dir), "w", encoding="utf-8")   # kept open: faulthandler writes to its fd
        if self.inflight is not None:
            try:
                self.inflight.publish_to(_inflight_path(self.data_dir))
            except (OSError, ValueError):
                pass
        self.beat()

    def beat(self) -> None:
        faulthandler.dump_traceback_later(self.limit_s, repeat=False, file=self._file, exit=True)

    async def run(self) -> None:
        import asyncio
        parent = multiprocessing.parent_process()
        while True:
            await asyncio.sleep(HEARTBEAT_S)
            if parent is not None and not parent.is_alive():   # the supervisor is gone: do not linger as an orphan
                faulthandler.cancel_dump_traceback_later()
                os._exit(0)
            self.beat()

    def stop(self) -> None:
        faulthandler.cancel_dump_traceback_later()
        if self.inflight is not None:
            self.inflight.close()
        if self._file:
            self._file.close()
            self._file = None


# ---------------------------------------------------------------- supervisor

def _child(settings: Settings, log_level: str) -> None:
    import uvicorn

    from .app import create_app

    settings.watchdog_child = True
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level=log_level)


def _local_url(settings: Settings) -> str:
    host = "127.0.0.1" if settings.host in ("0.0.0.0", "::", "") else settings.host
    if ":" in host:
        host = f"[{host}]"
    return f"http://{host}:{settings.port}/api/health"


def _wait_ready(settings: Settings, proc, limit_s: float = READY_WAIT_S) -> bool:
    end = time.monotonic() + limit_s
    while time.monotonic() < end and proc.is_alive():
        try:
            with urllib.request.urlopen(_local_url(settings), timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(0.5)
    return False


def _fmt_requests(reqs: list[dict], at: float) -> str:
    if not reqs:
        return "  (none)"
    return "\n".join(f"  {r['method']} {urllib.parse.unquote(r['target'])}  (running {at - r['started']:.0f} s)"
                     for r in reqs)


def _incident(settings: Settings, kind: str, code: int | None, started: float) -> dict:
    """Build and log an incident from what the dead child left behind."""
    dd = settings.data_dir
    now = time.time()
    stacks = ""
    try:
        stacks = _stacks_path(dd).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        pass
    reqs = _read_inflight(dd)
    if kind == "hang":
        what = f"stopped responding for {settings.watchdog_s:g} s and was restarted"
        since = now - settings.watchdog_s
    else:
        what = f"stopped unexpectedly (exit code {code}) and was restarted"
        since = now
    # requests that started before the hang (a heartbeat can be up to HEARTBEAT_S old)
    reqs = [r for r in reqs if r.get("started", 0) <= since + HEARTBEAT_S]
    inc = {"id": uuid.uuid4().hex[:12], "kind": kind, "epoch": now, "time": _now(), "seconds": settings.watchdog_s,
           "exit_code": code, "uptime_s": round(now - started), "requests": [
               {"method": r["method"], "target": r["target"], "running_s": round(now - r["started"])} for r in reqs],
           "back_at": None, "log": str(log_path(dd).resolve())}
    _log(dd, f"=== {inc['time']}  The server {what}. ===\n"
             f"Requests in progress:\n{_fmt_requests(reqs, now)}\n"
             + (f"Where each thread was (most recent call last):\n{stacks}" if stacks else "No thread stacks were written."))
    print(f"watchdog: the server {what}; details in {log_path(dd)}", file=sys.stderr, flush=True)
    return inc


def supervise(settings: Settings, log_level: str = "info") -> int:
    """Run the server in a child process and restart it when it hangs or crashes. Returns the exit code."""
    ctx = multiprocessing.get_context("spawn")
    stop = threading.Event()
    proc = None

    def on_signal(signum, _frame):
        stop.set()
        if proc is not None and proc.is_alive():
            proc.terminate()

    for sig in (signal.SIGTERM, signal.SIGINT) + ((signal.SIGHUP,) if hasattr(signal, "SIGHUP") else ()):
        try:
            signal.signal(sig, on_signal)
        except (ValueError, OSError):   # not the main thread
            pass

    dd = settings.data_dir
    wd_dir(dd).mkdir(parents=True, exist_ok=True)
    pending: dict | None = None
    while True:
        for p in (_stacks_path(dd), _inflight_path(dd)):
            p.unlink(missing_ok=True)
        started = time.time()
        proc = ctx.Process(target=_child, args=(settings, log_level), name="cpinfo-viewer-server")
        proc.start()
        if pending is not None:
            if _wait_ready(settings, proc):
                pending["back_at"] = _now()
                pending["down_s"] = round(time.time() - pending["epoch"] + pending["seconds"] * (pending["kind"] == "hang"))
                _save_incident(dd, pending)
                _log(dd, f"=== {pending['back_at']}  The server is answering again. ===")
            pending = None
        try:
            proc.join()
        except KeyboardInterrupt:
            stop.set()
            proc.join()
        code = proc.exitcode
        if stop.is_set():
            return 0
        stacks = ""
        try:
            stacks = _stacks_path(dd).read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
        if code == 1 and stacks.lstrip().startswith("Timeout ("):
            kind = "hang"
        elif code == 0:
            return 0
        elif time.time() - started >= CRASH_RESTART_AFTER_S:
            kind = "crash"
        else:
            return code if isinstance(code, int) and code > 0 else 1
        pending = _incident(settings, kind, code, started)
        _save_incident(dd, pending)   # saved now too, so it is not lost if the new server never comes up
