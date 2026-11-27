"""Table Viewer: turn section lines into tables using TableViewPrefs rules or a heuristic."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .model import TableRule, pyre

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
HEUR_SPLIT = re.compile(r"\t+|\s{2,}")


@dataclass
class Table:
    headers: list[str]
    rows: list[list[str]] = field(default_factory=list)
    kind: str = "table"


@dataclass
class Unstructured:
    lines: list[str]
    kind: str = "text"


def _split_sep(line: str, seps: list[str]) -> list[str] | None:
    if all(not s.strip() for s in seps):  # whitespace separator (XML turns tabs into spaces)
        parts = re.split(r"\t+", line) if "\t" in line else HEUR_SPLIT.split(line)
    else:
        rx = "|".join(re.escape(s) for s in seps if s)
        if not re.search(rx, line):
            return None
        parts = re.split(rx, line)
    parts = [p.strip() for p in parts]
    while parts and not parts[-1]:
        parts.pop()
    return parts if len(parts) > 1 else None


def _rows_for(lines: list[str], rule: TableRule | None) -> list[list[str] | None]:
    """One entry per line: the row's cells, or None when the line is not part of a table."""
    if rule and rule.regex:
        rx = pyre(rule.regex)
        out = []
        for l in lines:
            m = rx.search(l)
            out.append([(g or "").strip() for g in m.groups()] if m and m.groups() else None)
        return out
    if rule and rule.separators:
        return [(_split_sep(l, rule.separators) if l.strip() else None) for l in lines]
    # heuristic: runs of 3+ lines with the same column count (2+), split on tabs or 2+ spaces
    cells = [[c for c in HEUR_SPLIT.split(l.strip())] if l.strip() else None for l in lines]
    out: list[list[str] | None] = [None] * len(lines)
    i = 0
    while i < len(lines):
        c = cells[i]
        if c is None or len(c) < 2:
            i += 1
            continue
        j = i
        while j < len(lines) and cells[j] is not None and len(cells[j]) == len(c):
            j += 1
        if j - i >= 3:
            for k in range(i, j):
                out[k] = cells[k]
        i = max(j, i + 1)
    return out


def render(text_lines: list[str], rule: TableRule | None) -> list[Table | Unstructured]:
    lines = [ANSI.sub("", l) for l in text_lines] if (rule and rule.clean_escapes) else list(text_lines)
    rows = _rows_for(lines, rule)
    blocks: list[Table | Unstructured] = []
    pending_text: list[str] = []
    current: list[list[str]] | None = None

    def flush_text():
        if pending_text and any(l.strip() for l in pending_text):
            blocks.append(Unstructured(list(pending_text)))
        pending_text.clear()

    def flush_table():
        nonlocal current
        if current:
            if rule and rule.headers:
                headers, body = list(rule.headers), current
            else:
                headers, body = current[0], current[1:]
            width = max([len(headers)] + [len(r) for r in body])
            headers = headers + [f"Column {i + 1}" for i in range(len(headers), width)]
            blocks.append(Table(headers, [r + [""] * (width - len(r)) for r in body]))
        current = None

    for line, row in zip(lines, rows):
        if row is None:
            if current is not None and not line.strip() and rule and rule.separators:
                continue  # blank lines inside a separator table
            flush_table()
            pending_text.append(line)
        else:
            if current is None:
                flush_text()
                current = []
            current.append(row)
    flush_table()
    flush_text()
    return blocks


def rule_for(section_name: str, rules: list[TableRule], names=None) -> TableRule | None:
    """Last rule naming this section exactly; with a NameIndex, rules whose name matches nothing
    exactly also apply through tolerant matching (DV typos such as 'informaton')."""
    found = None
    for r in rules:
        if r.section == section_name:
            found = r
    if found is None and names is not None:
        for r in rules:
            matched, how = names.match(r.section)
            if how not in (None, "exact") and section_name in matched:
                found = r
    return found
