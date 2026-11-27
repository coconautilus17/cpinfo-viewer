"""Desktop launcher (the Windows app): run cpinfo-viewer on this computer and open it in the browser.

Data lives in %LOCALAPPDATA%\\cpinfo-viewer (Windows) or ~/.local/share/cpinfo-viewer. The server listens on
127.0.0.1 only, unless CPV_HOST says otherwise. Starting it a second time just opens the browser again.
"""
from __future__ import annotations

import multiprocessing
import os
import shutil
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from .config import GLOBAL_DIR, Settings


def app_home(env: dict, windows: bool) -> Path:
    if windows:
        return Path(env.get("LOCALAPPDATA") or Path(env.get("USERPROFILE", "~")) / "AppData" / "Local") / "cpinfo-viewer"
    return Path(env.get("HOME", "~")).expanduser() / ".local" / "share" / "cpinfo-viewer"


def desktop_settings(env: dict, windows: bool) -> Settings:
    home = app_home(env, windows)
    s = Settings(data_dir=home / "data", host="127.0.0.1", port=8460, global_dir=home / "global_profile")
    if env.get("CPV_HOST"):
        s.host = env["CPV_HOST"]
    if env.get("CPV_PORT"):
        s.port = int(env["CPV_PORT"])
    if env.get("CPV_DATA_DIR"):
        s.data_dir = Path(env["CPV_DATA_DIR"]).expanduser()
    if env.get("CPV_DEFAULTS_DIR"):
        s.defaults_dir = Path(env["CPV_DEFAULTS_DIR"]).expanduser()
    if env.get("CPV_RETENTION_DAYS"):
        s.retention_days = int(env["CPV_RETENTION_DAYS"])
    return s


def seed_global(bundled: Path, target: Path) -> bool:
    """Copy the shipped global profile out of the (read-only) app folder once. Never overwrites edits."""
    if target.exists():
        return False
    target.mkdir(parents=True)
    for f in Path(bundled).glob("*"):
        if f.is_file():
            shutil.copy2(f, target / f.name)
    return True


def browser_url(host: str, port: int) -> str:
    return f"http://{'127.0.0.1' if host in ('0.0.0.0', '::', '') else host}:{port}/"


def already_running(host: str, port: int) -> bool:
    try:
        with urllib.request.urlopen(browser_url(host, port) + "api/health", timeout=1) as r:
            return b'"ok"' in r.read()
    except OSError:
        return False


def main() -> None:
    multiprocessing.freeze_support()   # the indexer's worker processes re-run this executable
    windows = sys.platform == "win32"
    settings = desktop_settings(dict(os.environ), windows)
    url = browser_url(settings.host, settings.port)
    open_browser = os.environ.get("CPV_NO_BROWSER") != "1"
    if already_running(settings.host, settings.port):
        print(f"cpinfo-viewer is already running: {url}", flush=True)
        if open_browser:
            webbrowser.open(url)
        return
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    seed_global(GLOBAL_DIR, settings.global_dir)

    import uvicorn

    from .app import create_app

    server = uvicorn.Server(uvicorn.Config(create_app(settings), host=settings.host, port=settings.port,
                                           log_level="warning"))

    def opener() -> None:
        for _ in range(100):
            if already_running(settings.host, settings.port):
                print(f"cpinfo-viewer is running: {url}\nData: {settings.data_dir}\nClose this window to stop it.", flush=True)
                if open_browser:
                    webbrowser.open(url)
                return
            time.sleep(0.2)

    threading.Thread(target=opener, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
