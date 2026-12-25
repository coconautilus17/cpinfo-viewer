"""The management debug tool (R82.10+ mgmt_debug, written in Go): <feature>_debug_<YYYY-MM-DDTHH-MM>/ with session.log
(what was tailed, debug on/off), <name>_debug.log tails of $FWDIR/log/<name>.elg during the debug, and other_files/
(mini_cpinfo.txt, registry, settings). prepare() puts each tail at the log it tails, as "<path> (debug <date>)" (a
separate window, not merged into the real log), and the rest under "Management debug (<feature>, <date>)/".
"""
from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path, PurePosixPath

DIR = re.compile(r"^(?P<feature>[a-z][a-z_-]*)_debug_(?P<stamp>\d{4}-\d\d-\d\dT\d\d-\d\d)$")
HEAD = b"mgmt_debug built:"
TAILED = re.compile(r"tailing file (/\S+)\s*$", re.M)
DEBUGNAME = re.compile(r"basename: '([^']+)'.*debugname: '([^']+)'")
STAMP = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) ", re.M)


def _when(stamp: str) -> str:
    return datetime.strptime(stamp, "%Y-%m-%dT%H-%M").strftime("%Y-%m-%d %H:%M")


def sessions(root: Path) -> list[Path]:
    out = []
    for p in sorted(root.rglob("session.log")):
        if DIR.match(p.parent.name):
            with open(p, "rb") as f:
                if f.read(64).startswith(HEAD):
                    out.append(p)
    return out


def prepare(root: Path) -> list[dict]:
    """Rearrange every debug folder under root. Returns per debug {feature, date, start, end}."""
    out = []
    for session in sessions(root):
        d = session.parent
        m = DIR.match(d.name)
        feature, when = m["feature"], _when(m["stamp"])
        text = session.read_text(encoding="utf-8", errors="replace")
        tailed = {PurePosixPath(p).name: p for p in TAILED.findall(text)}
        names = {dbg: tailed.get(base, "") for base, dbg in DEBUGNAME.findall(text)}
        for p in sorted(d.glob("*_debug.log")):
            real = names.get(p.name) or tailed.get(p.name.replace("_debug.log", ".elg"), "")
            if not real:
                continue                          # no path for it: it stays in the debug folder
            target = root / f"{real.lstrip('/')} (debug {when})"
            target.parent.mkdir(parents=True, exist_ok=True)
            p.replace(target)
        home = root / f"Management debug ({feature}, {when})"
        home.mkdir(parents=True, exist_ok=True)
        for p in list(d.iterdir()):
            p.replace(home / p.name)
        shutil.rmtree(d, ignore_errors=True)
        stamps = STAMP.findall(text)
        out.append({"feature": feature, "date": when, "start": stamps[0] if stamps else "",
                    "end": stamps[-1] if stamps else ""})
    return out


def facts(debugs: list[dict]) -> dict[str, str]:
    if not debugs:
        return {}
    d = debugs[0]
    out = {"Type": f"Management debug ({d['feature']})"}
    if d["start"]:
        out["Date"] = d["start"]
        out["Debug window"] = d["start"] + (f" to {d['end'][11:] if d['end'][:10] == d['start'][:10] else d['end']}"
                                            if d["end"] else "")
    return out
