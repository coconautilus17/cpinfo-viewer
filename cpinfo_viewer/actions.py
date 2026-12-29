"""Action log: one line per library action (upload, attach, index, re-index, delete, retention), written to the
server's console (docker logs) and to actions.log in the data folder (rotated, about 3 MB kept).

Lines carry entry ids, sizes, durations and the error the user saw, never file names, host names or anything else
read from an archive. Debug mode (CPV_DEBUG=1, or switched on from the Library's Action log) makes failures
verbose: the upload's file name, the exception type and where it was raised, and the full traceback in the log;
error answers from the API then carry the traceback too (field "debug").
"""
from __future__ import annotations

import logging
import sys
import threading
import traceback
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = "cpinfo_viewer"
log = logging.getLogger(ROOT + ".actions")
FILE = "actions.log"
_state = {"debug": False, "dir": None}
_lock = threading.Lock()


def setup(data_dir: Path, debug: bool = False) -> None:
    """Send the app's loggers (cpinfo_viewer.*) at INFO to stderr and to <data>/actions.log. Safe to call again
    (a new app in the same process replaces the handlers)."""
    with _lock:
        root = logging.getLogger(ROOT)
        for h in [h for h in root.handlers if getattr(h, "_cpv", False)]:
            root.removeHandler(h)
            h.close()
        fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S%z")
        handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            handlers.append(RotatingFileHandler(data_dir / FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8"))
        except OSError:
            pass    # a read-only data folder still gets the console log; storage.check reports the folder
        for h in handlers:
            h.setFormatter(fmt)
            h._cpv = True  # type: ignore[attr-defined]
            root.addHandler(h)
        root.setLevel(logging.INFO)
        root.propagate = False
        _state["dir"] = data_dir
        _state["debug"] = bool(debug) or (data_dir / ".debug").exists()


def debug() -> bool:
    return bool(_state["debug"])


def set_debug(on: bool) -> bool:
    """Switch debug mode; it lasts across restarts (a .debug file in the data folder)."""
    _state["debug"] = bool(on)
    d = _state["dir"]
    if d is not None:
        flag = Path(d) / ".debug"
        try:
            flag.touch() if on else flag.unlink(missing_ok=True)
        except OSError:
            pass
    log.info("debug mode %s", "on" if on else "off")
    return debug()


def _fields(kw: dict) -> str:
    return " ".join(f"{k}={v}" for k, v in kw.items() if v not in (None, ""))


_listeners: list = []


def listen(fn) -> None:
    """fn(action, entry, fields, error) after every action line (error: None, or the text the user saw)."""
    _listeners.append(fn)


def unlisten(fn) -> None:
    if fn in _listeners:
        _listeners.remove(fn)


def _tell(action: str, entry: str, kw: dict, error: str | None) -> None:
    for fn in list(_listeners):
        try:
            fn(action, entry, kw, error)
        except Exception:  # noqa: BLE001 - a listener must never break the action it hears about
            log.exception("action listener failed")


def ok(action: str, entry: str = "-", **kw) -> None:
    log.info("%-9s %s %s", action, entry or "-", _fields(kw))
    _tell(action, entry, kw, None)


def ext(filename: str) -> str:
    """The file's type from its name (".info.gz", ".tar", ".log"), without the name itself."""
    parts = Path(filename or "").name.lower().split(".")[1:][-2:]
    parts = [p for p in parts if p.isalnum() and len(p) <= 8]
    return "." + ".".join(parts) if parts else "(none)"


def name(filename: str) -> str | None:
    """The file name, only in debug mode (it can carry a host or customer name)."""
    return filename if debug() else None


def where(ex: BaseException) -> str:
    """'TypeName at module.py:123': the exception type and the frame that raised it."""
    tb = traceback.extract_tb(ex.__traceback__)
    at = f" at {Path(tb[-1].filename).name}:{tb[-1].lineno}" if tb else ""
    return f"{type(ex).__name__}{at}"


def message(ex: BaseException) -> str:
    """The error as the user sees it; in debug mode with its type and place appended."""
    text = str(ex).strip("'\"") or type(ex).__name__
    return f"{text} ({where(ex)})" if debug() else text


def failed(action: str, entry: str, ex: BaseException, **kw) -> None:
    text = str(ex).strip("'\"") or type(ex).__name__
    tb = trace(ex)
    log.warning("%-9s %s FAILED %s: %s%s", action, entry or "-", _fields(kw) + " " if kw else "", text, "\n" + tb if tb else "")
    _tell(action, entry, kw, text)


def trace(ex: BaseException) -> str | None:
    """The traceback for an API error answer, only in debug mode."""
    if not debug():
        return None
    return "".join(traceback.format_exception(type(ex), ex, ex.__traceback__)).rstrip()


def tail(n: int = 300) -> list[str]:
    """The last n lines of the log (the current file and, when short, the rotated one before it)."""
    d = _state["dir"]
    if d is None:
        return []
    out: deque[str] = deque(maxlen=max(1, n))
    for p in (Path(d) / f"{FILE}.1", Path(d) / FILE):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                for line in f:
                    out.append(line.rstrip("\n"))
        except OSError:
            continue
    return list(out)
