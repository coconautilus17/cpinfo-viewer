"""Runtime settings, read from CPV_* environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_DEFAULTS = Path(__file__).resolve().parent.parent / "defaults" / "checkpoint"
# The shared "global" profile: .user.xml files shipped in the public repo; saving in the UI writes them here.
GLOBAL_DIR = Path(__file__).resolve().parent / "global_profile"


def _global_dir() -> Path:
    return GLOBAL_DIR


def _default_defaults_dir() -> Path | None:
    return REPO_DEFAULTS if REPO_DEFAULTS.is_dir() else None


@dataclass
class Settings:
    data_dir: Path
    host: str = "127.0.0.1"
    port: int = 4434
    max_upload_bytes: int = 4 * 1024**3
    max_ratio: int = 50
    defaults_dir: Path | None = field(default_factory=_default_defaults_dir)
    inbox_interval_s: float = 5
    global_dir: Path = field(default_factory=_global_dir)
    dev_page: bool = False            # the hidden dev page (space, resources, use); CPV_DEV_PAGE=1
    cache_mb: int = 512               # unpacked text blocks kept in memory, shared by every user and entry
    retention_days: int = 15          # delete cpinfos this many days after they were added; 0 keeps them forever
    retention_check_s: float = 3600   # how often the server looks for expired cpinfos
    watchdog_s: float = 30            # restart the server when it stops responding this long; 0 turns it off
    watchdog_child: bool = False      # set in the server process that runs under the watchdog's supervisor
    debug: bool = False               # verbose failures in the action log and API errors (also switchable at run time)

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ
        dd = e.get("CPV_DEFAULTS_DIR")
        return cls(
            data_dir=Path(e.get("CPV_DATA_DIR", "./data")).expanduser(),
            host=e.get("CPV_HOST", "127.0.0.1"),
            port=int(e.get("CPV_PORT", "4434")),
            max_upload_bytes=int(e.get("CPV_MAX_UPLOAD_BYTES", str(4 * 1024**3))),
            max_ratio=int(e.get("CPV_MAX_RATIO", "50")),
            defaults_dir=Path(dd).expanduser() if dd else _default_defaults_dir(),
            inbox_interval_s=float(e.get("CPV_INBOX_INTERVAL", "5")),
            global_dir=Path(e["CPV_GLOBAL_DIR"]).expanduser() if e.get("CPV_GLOBAL_DIR") else _global_dir(),
            retention_days=int(e.get("CPV_RETENTION_DAYS", "15")),
            cache_mb=int(e.get("CPV_CACHE_MB", "512")),
            dev_page=e.get("CPV_DEV_PAGE", "").strip().lower() in ("1", "true", "yes", "on"),
            watchdog_s=float(e.get("CPV_WATCHDOG_SECONDS", "30")),
            debug=e.get("CPV_DEBUG", "").strip().lower() in ("1", "true", "yes", "on"),
        )
