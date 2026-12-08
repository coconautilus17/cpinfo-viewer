"""Command line: `cpinfo-viewer serve [--host] [--port] [--data-dir]`."""
from __future__ import annotations

import argparse
from pathlib import Path

from .config import Settings


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="cpinfo-viewer", description="Browse cpinfo files in a browser.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the web server")
    s.add_argument("--host", help="address to listen on (default 127.0.0.1; 0.0.0.0 for the whole LAN)")
    s.add_argument("--port", type=int, help="port (default 4434)")
    s.add_argument("--data-dir", type=Path, help="where cpinfos and indexes are kept (default ./data)")
    args = ap.parse_args(argv)
    settings = Settings.from_env()
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port
    if args.data_dir:
        settings.data_dir = args.data_dir.expanduser()
    print(f"cpinfo-viewer on http://{settings.host}:{settings.port}  (data: {settings.data_dir.resolve()})")
    if settings.watchdog_s > 0:
        from .watchdog import supervise

        raise SystemExit(supervise(settings, log_level="info"))
    import uvicorn

    from .app import create_app

    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
