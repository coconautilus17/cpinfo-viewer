"""Evaluate GeneralInfo-style items (DiagnosticsView semantics) against an index."""
from __future__ import annotations

from ..index import IndexDB
from .model import InfoItem, pyre


def _first_by_name(idx: IndexDB) -> dict[str, int]:
    out: dict[str, int] = {}
    for s in idx.sections():
        out.setdefault(s.name, s.id)
    return out


def _value(item: InfoItem, idx: IndexDB, names: dict[str, int]) -> str | None:
    sid = names.get(item.section)
    if sid is None:
        from .categories import name_index
        matched, _how = name_index(idx).match(item.section)
        sid = min((names[n] for n in matched if n in names), default=None)
    if sid is None:
        return None
    rx = pyre(item.regex)
    lines = idx.lines(sid, item.line, 1) if item.line is not None else idx.text(sid).split("\n")
    for line in lines:
        m = rx.search(line)
        if not m:
            continue
        val = m.group(1) if m.re.groups else m.group(0)
        val = (val or "").strip()
        if item.conditions:
            for c in item.conditions:
                if c.applies(val):
                    return c.text
            return None
        return val or None
    return None


def evaluate(items: list[InfoItem], idx: IndexDB) -> dict[str, list[tuple[str, str]]]:
    """Lines by tab, (label, value); a line with a hidden item is left out."""
    return {tab: [(label, value) for label, value, hidden in rows if not hidden]
            for tab, rows in evaluate_all(items, idx).items() if any(not r[2] for r in rows)}


def evaluate_all(items: list[InfoItem], idx: IndexDB) -> dict[str, list[tuple[str, str, bool]]]:
    """Every line by tab as (label, value, hidden), hidden ones included (to show and unhide them)."""
    hidden = {(it.tab, it.label) for it in items if it.hidden}
    names = _first_by_name(idx)
    values: dict[tuple[str, str], list[str]] = {}
    order: list[tuple[str, str]] = []
    for it in items:
        key = (it.tab, it.label)
        if key in values and values[key] and not it.append:
            continue  # first match wins for non-append items
        v = _value(it, idx, names)
        if v is None:
            continue
        if key not in values:
            values[key] = []
            order.append(key)
        if v not in values[key]:
            values[key].append(v)
    out: dict[str, list[tuple[str, str, bool]]] = {}
    for tab, label in order:
        out.setdefault(tab, []).append((label, ", ".join(values[(tab, label)]), (tab, label) in hidden))
    return out
