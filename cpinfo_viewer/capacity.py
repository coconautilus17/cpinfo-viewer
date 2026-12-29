"""What an upload costs in disk, by kind of machine: how many times its own size it takes once ready, and how many
times it needs while it indexes. Measured from the library; a kind with fewer than MIN uploads uses the figures
measured on a busy lab server (41 uploads, December 2026), less the copies 0.6.0 stopped keeping."""
from __future__ import annotations

from statistics import median

MIN = 3
SMALLEST = 5_000_000        # below this a ratio says more about the fixed files than about the upload
CPVIEW_GROWTH = 3.4         # a CPView database unpacked for its charts, against its .gz
# key -> (label, ready / upload with its share of the section store, needed while indexing / upload)
KINDS = {
    "gateway-cpview": ("Gateway with CPView history", 4.8, 10.0),
    "gateway": ("Gateway without CPView history", 2.6, 14.0),
    "spark": ("Quantum Spark", 2.6, 7.0),
    "management": ("Management, log server, SmartEvent", 4.2, 20.0),
    "mds": ("MDS", 5.6, 18.0),
    "cpview": ("CPView history alone", 2.3, 10.0),
    "logs": ("Log collection", 5.5, 41.0),
}
UNKNOWN = ("Not sure", 6.0, 20.0)


def kind_of(kind: str, facts: dict, has_cpview: bool) -> str:
    """The row an entry counts in: its kind (cpinfo | cpview | collection), its facts, and whether the upload holds a
    CPView database."""
    if kind == "cpview":
        return "cpview"
    if kind == "collection":
        return "logs"
    typ = str(facts.get("Type") or "")
    if "Spark" in typ or "Spark" in str(facts.get("Platform") or ""):
        return "spark"
    if "MDS" in typ and "MLM" not in typ:
        return "mds"
    if any(x in typ for x in ("anagement", "Log server", "SmartEvent", "MLM", "Standalone")):
        return "management"
    return "gateway-cpview" if has_cpview else "gateway"


def ratios(entries: list[dict], store_bytes: int, peaks: dict[str, list[float]]) -> list[dict]:
    """One row per kind, then "Not sure". entries: {kind, upload, folder} bytes; store_bytes: the shared section store,
    spread over every upload by size; peaks: kind -> needed while indexing / upload, as watched. ready is the median,
    peak the most seen."""
    total = sum(e["upload"] for e in entries)
    share = store_bytes / total if total else 0.0
    out = []
    for key, (label, ready, peak) in KINDS.items():
        seen = [e["folder"] / e["upload"] + share for e in entries if e["kind"] == key and e["upload"] >= SMALLEST]
        watched = peaks.get(key) or []
        if len(seen) >= MIN:
            ready = median(seen)
        if len(watched) >= MIN:
            peak = max(watched) + share
        out.append({"key": key, "label": label, "ready": round(ready, 2), "peak": round(max(peak, ready), 2),
                    "n": len(seen), "ready_measured": len(seen) >= MIN,
                    "peak_n": len(watched), "peak_measured": len(watched) >= MIN})
    out.append({"key": "", "label": UNKNOWN[0], "ready": UNKNOWN[1], "peak": UNKNOWN[2], "n": 0,
                "ready_measured": False, "peak_n": 0, "peak_measured": False})
    return out
