"""Health Check Point (hcp) reports. All of a report's data is one JSON object on one line, `var dynamicContentDict =
{...}`, in results/sample.js (the web app layout, with ~75 static files around it) or in <host>.js and <uid>.js (the
`hcp -r all` layout in /var/log/hcp/last). prepare() keeps one copy of the data as results/sample.js, drops the
static files and writes readable text files next to it; parse() is the one reader of the data.
"""
from __future__ import annotations

import json
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HEAD = b"var dynamicContentDict"
MAX_DATA = 64 << 20
DATA = "results/sample.js"
STATIC_DIRS = ("assets", "css", "dist", "fonts", "images", "js")
STATIC_FILES = ("results/machines.js",)
SECTIONS = ("Summary", "Tests", "Hardening", "Software version", "Timeline", "Interfaces", "CPView metrics")
ORDER = {"error": 0, "warning": 1, "info": 2, "skipped": 3, "success": 4}


def parse(text: str) -> dict | None:
    """The report object from the data file's text, or None."""
    try:
        d = json.loads(text[text.index("{"): text.rindex("}") + 1])
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def is_data(p: Path) -> bool:
    if p.suffix != ".js" or p.stat().st_size > MAX_DATA:
        return False
    with open(p, "rb") as f:
        return f.read(64).lstrip().startswith(HEAD)


def load(p: Path) -> dict | None:
    return parse(p.read_text(encoding="utf-8", errors="replace")) if is_data(p) else None


def strings(items) -> list[str]:
    """The text of a list of typed values ({"type": "string", "value": ...}), tables left out."""
    return [str(x.get("value")) for x in items or [] if isinstance(x, dict) and x.get("type") == "string"
            and x.get("value") not in (None, "")]


# ---------------------------------------------------------------- text
def table(header: list[str], body: list[list[str]], indent: str = "") -> list[str]:
    """Rows as aligned text columns (two spaces apart)."""
    rows = [[str(c) for c in header]] + [[str(c) for c in r] for r in body]
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n - len(r)) for r in rows]
    w = [max(len(r[i]) for r in rows) for i in range(n)]
    return [indent + "  ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in rows]


def _typed(items, indent: str) -> list[str]:
    out = []
    for x in items or []:
        if not isinstance(x, dict):
            continue
        if x.get("type") == "table":
            v = x.get("value") or {}
            title = (v.get("title") or {}).get("value")
            if title:
                out.append(f"{indent}{title}:")
            out += table([h.get("value", "") for h in v.get("header") or []],
                         [[c.get("value", "") for c in r] for r in v.get("body") or []], indent + "  ")
        elif x.get("value") not in (None, ""):
            out.append(f"{indent}{x.get('value')}")
    return out


def _when(epoch) -> str:
    try:
        return datetime.fromtimestamp(int(epoch), timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except (TypeError, ValueError, OverflowError):
        return ""


def _status(r: dict) -> str:
    return str((r.get("status") or {}).get("test") or "unknown").lower()


def _counts(results: list[dict]) -> str:
    c = Counter(_status(r) for r in results)
    return ", ".join(f"{n} {k}" for k, n in sorted(c.items(), key=lambda kv: (ORDER.get(kv[0], 9), kv[0])))


def _results(results: list[dict], meta: dict) -> str:
    out = []
    for r in sorted(results, key=lambda r: (ORDER.get(_status(r), 9), (meta.get(r.get("id")) or {}).get("name", ""))):
        info = meta.get(r.get("id")) or {}
        head = " / ".join(x for x in (info.get("section"), info.get("name") or r.get("id", "")) if x)
        out.append(f"[{_status(r).upper()}] {head}")
        if info.get("product"):
            out.append(f"  Product: {info['product']}")
        if info.get("description"):
            out.append(f"  About: {info['description']}")
        summ = _typed(r.get("summary"), "    ")
        if summ:
            out += ["  Summary:"] + summ
        for fnd in r.get("findings") or []:
            for line in strings(fnd.get("finding")):
                out.append(f"  Finding: {line}")
            out += _typed([x for x in fnd.get("finding") or [] if x.get("type") == "table"], "    ")
            for sol in fnd.get("suggested-solutions") or []:
                for line in strings(sol):
                    out.append(f"    Solution: {line}")
            if fnd.get("cpdiag-indicator"):
                out.append(f"  Indicator: {fnd['cpdiag-indicator']}")
        if r.get("execution-time"):
            out.append(f"  Took: {r['execution-time']} s")
        out.append("")
    return "\n".join(out)


def _summary(d: dict, m: dict) -> str:
    md, mm = d.get("metadata") or {}, m.get("metadata") or {}
    v = mm.get("version") or {}
    cl = mm.get("cluster-settings") or md.get("cluster-settings") or {}
    sp = cl.get("scalable-platform") or {}
    hv = d.get("hcp_version") or {}
    version = " ".join(x for x in (str(v.get("os") or ""), f"Build: {v['os-build']}" if v.get("os-build") else "",
                                   f"Jumbo take {v['jhf']}" if v.get("jhf") not in (None, "") else "") if x)
    rows = [("Hostname", mm.get("hostname") or md.get("hostname")),
            ("Object name", md.get("management-name")),
            ("Platform", md.get("platform")), ("Hardware", mm.get("hardware")), ("Version", version),
            ("Cluster", (f"enabled, mode {cl.get('mode')}" if cl.get("mode") else "enabled") if cl.get("enabled") else "disabled"),
            ("Scalable", f"site {sp.get('site-id')}, member {sp.get('member-id')}" if sp.get("enabled") else ""),
            ("VSX", "enabled" if (md.get("vsx-settings") or {}).get("enabled") else "disabled"),
            ("Score", m.get("score")), ("Report time", _when(md.get("report-timestamp"))),
            ("HCP build", ", ".join(x for x in (hv.get("rpm_build"), f"autoupdater take {hv['autoupdater_take']}"
                                                if hv.get("autoupdater_take") else "") if x)),
            ("Tests", _counts(m.get("tests-results") or [])),
            ("Hardening", _counts(m.get("hardening-results") or []))]
    kept = [(k, str(val)) for k, val in rows if val not in (None, "")]
    w = max(len(k) for k, _ in kept)
    return "\n".join(f"{k.ljust(w)}  {val}" for k, val in kept) + "\n"


def _software(m: dict) -> str:
    out = []
    for t in (m.get("software-version") or {}).values():
        if isinstance(t, dict) and t.get("header") is not None:
            out += [f"{t.get('title', '')}:"] + table(t.get("header") or [], t.get("body") or [], "  ") + [""]
    return "\n".join(out)


def _timeline(m: dict) -> str:
    out = []
    for it in (m.get("wts") or {}).get("items") or []:
        try:
            t = datetime.strptime(" ".join(str(it["start"]).split()), "%b %d %H:%M:%S %Y")
        except (KeyError, ValueError):
            continue
        end = f" (until {it['end']})" if it.get("end") else ""
        out.append((t, f"{t:%Y-%m-%d %H:%M:%S}  {it.get('className', '')}  {it.get('content', '')}: "
                       f"{it.get('title', '')}{end}"))
    return "\n".join(x for _, x in sorted(out, key=lambda x: x[0])) + ("\n" if out else "")


def _interfaces(d: dict) -> str:
    body = []
    for i in (d.get("topology") or {}).get("interfaces") or []:
        smc = i.get("smc") or {}
        body.append([i.get("name", ""), i.get("kind", ""), i.get("vlan_id") if i.get("vlan_id") is not None else "",
                     ", ".join(f"{a.get('addr')}/{a.get('mask_len')}" for a in i.get("ipv4") or []),
                     i.get("state", ""), smc.get("access", ""),
                     "" if smc.get("anti_spoofing") is None else ("on" if smc.get("anti_spoofing") else "off")])
    return "\n".join(table(["Name", "Kind", "VLAN", "IPv4", "State", "Access", "Anti-spoofing"], body)) + "\n" \
        if body else ""


def _metrics(m: dict) -> str:
    body = []
    for x in (m.get("cpview") or {}).get("metrics") or []:
        vals = "; ".join((f"{v['name']}={v.get('value')}" if v.get("name") else str(v.get("value")))
                         for v in x.get("data") or [])
        body.append([x.get("metric-id", ""), x.get("metric-unit", ""), vals])
    return "\n".join(table(["Metric", "Unit", "Value"], body)) + "\n" if body else ""


def render(d: dict) -> dict[str, str]:
    """The text files of a report, by name (one folder per member when there are several)."""
    meta = d.get("applicable-tests") or {}
    members = d.get("members") or []
    out: dict[str, str] = {}
    for m in members:
        pre = f"{(m.get('metadata') or {}).get('hostname') or 'member'}/" if len(members) > 1 else ""
        texts = {"Summary": _summary(d, m), "Tests": _results(m.get("tests-results") or [], meta),
                 "Hardening": _results(m.get("hardening-results") or [], meta), "Software version": _software(m),
                 "Timeline": _timeline(m), "Interfaces": _interfaces(d), "CPView metrics": _metrics(m)}
        for k in SECTIONS:
            if texts[k].strip():
                out[pre + k] = texts[k]
    return out


def facts(d: dict) -> dict[str, str]:
    md = d.get("metadata") or {}
    m = (d.get("members") or [{}])[0]
    v = (m.get("metadata") or {}).get("version") or {}
    out = {}
    if v.get("os"):
        out["Version"] = str(v["os"])
    if v.get("jhf") not in (None, ""):
        out["Jumbo take"] = str(v["jhf"])
    try:
        out["Date"] = datetime.fromtimestamp(int(md["report-timestamp"]), timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (KeyError, TypeError, ValueError, OverflowError):
        pass
    if m.get("score") is not None:
        out["Score"] = str(m["score"])
    return out


def folder_name(d: dict) -> str:
    try:
        when = datetime.fromtimestamp(int((d.get("metadata") or {})["report-timestamp"]), timezone.utc)
        return f"HCP report ({when:%Y-%m-%d %H:%M} UTC)"
    except (KeyError, TypeError, ValueError, OverflowError):
        return "HCP report"


# ---------------------------------------------------------------- unpacked archives
def prepare(root: Path) -> list[dict]:
    """Every report under root (an unpacked archive, nested copies included): one data copy kept as
    <dir>/results/sample.js, static web files dropped, text files written to <dir>/<folder_name>/. Returns the
    reports' objects."""
    found = []
    for p in sorted(root.rglob("*.js")):
        if not p.is_file() or not is_data(p):
            continue
        d = load(p)
        if d is None:
            continue
        base = p.parent.parent if p.parent.name == "results" and p.name == "sample.js" else p.parent
        found.append((base, p, d))
    out, done = [], set()
    for base, p, d in found:
        if base in done:
            if p != base / DATA:
                p.unlink(missing_ok=True)        # the same report again (<host>.js and <uid>.js)
            continue
        done.add(base)
        target = base / DATA
        if p != target:
            target.parent.mkdir(parents=True, exist_ok=True)
            p.replace(target)
        for name in STATIC_DIRS:
            if (base / name).is_dir():
                shutil.rmtree(base / name, ignore_errors=True)
        for name in STATIC_FILES:
            (base / name).unlink(missing_ok=True)
        folder = base / folder_name(d)
        for name, text in render(d).items():
            f = folder / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
        out.append(d)
    return out
