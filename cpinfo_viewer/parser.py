"""Fast cpinfo section parser (memory-mapped; only marker lines are handled in Python).

Format (confirmed on R61 and R82 files):
  level 1 section  : name between two lines of exactly 46 '='
  level 2          : name between two lines of exactly 24 '-'
  level 3          : name between two lines of exactly 23 '-'
  embedded file    : absolute path between two lines of exactly 66 '-'
A section's own range runs from its opening marker to the next header of any kind,
so a parent's text is only the part before its first child.

Marker candidates are found with mmap.find (memory speed); line numbers come from counting
newlines in large blocks. tests/reference_parser.py is the original line-by-line parser; the
equivalence tests require identical output.
"""
from __future__ import annotations

import mmap
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

# marker bytes -> (kind, level). Adjust here if a cpinfo version uses other lengths.
MARKERS: dict[bytes, tuple[str, int]] = {
    b"=" * 46: ("section", 1),
    b"-" * 24: ("subsection", 2),
    b"-" * 23: ("subsection", 3),
    b"-" * 66: ("file", 0),
}
NEEDLES = (b"=" * 46, b"-" * 23)  # every marker starts with one of these
UUE_BEGIN = re.compile(rb"^begin [0-7]{3,4} ")
BANNER_VERSION = re.compile(rb"CPinfo\s+(.+?)\s*$")
BLOCK = 64 << 20


@dataclass
class Section:
    id: int
    parent_id: int | None
    name: str
    kind: Literal["section", "subsection", "file"]
    level: int
    start: int
    end: int
    line_count: int
    uue: bool = False


@dataclass
class ParseResult:
    cpinfo_version: str | None
    sections: list[Section]


def count_newlines(buf, a: int, b: int) -> int:
    n = 0
    for i in range(a, b, BLOCK):
        n += buf[i:min(b, i + BLOCK)].count(b"\n")
    return n


def _marker_lines(mm) -> list[tuple[int, int, bytes]]:
    """(line start, line end (index of its newline or EOF), marker) for every exact marker line."""
    size = len(mm)
    starts = set()
    for needle in NEEDLES:
        if mm[:len(needle)] == needle:
            starts.add(0)
        i = mm.find(b"\n" + needle)
        while i != -1:
            starts.add(i + 1)
            i = mm.find(b"\n" + needle, i + 1)
    out = []
    for s in sorted(starts):
        e = mm.find(b"\n", s)
        if e == -1:
            e = size
        line = mm[s:e].rstrip()
        if line in MARKERS:
            out.append((s, e, line))
    return out


def parse(path: Path) -> ParseResult:
    with open(path, "rb") as f:
        if f.seek(0, 2) == 0:
            return ParseResult(None, [])
        mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    try:
        return _parse(mm)
    finally:
        mm.close()


def _version(mm) -> str | None:
    for line in mm[:65536].split(b"\n")[:40]:  # the reference parser looks at the first 40 lines
        m = BANNER_VERSION.search(line)
        if m:
            return m.group(1).decode("utf-8", "replace")
    return None


def _parse(mm) -> ParseResult:
    size = len(mm)
    marks = _marker_lines(mm)
    sections: list[Section] = []
    open_by_level: dict[int, Section] = {}
    in_file = False
    starts_line: list[int] = []
    body_starts: list[int] = []
    last_pos, last_line = 0, 0
    i = 0
    while i < len(marks) - 1:
        s0, e0, m0 = marks[i]
        s1, e1, m1 = marks[i + 1]
        name_end = mm.find(b"\n", e0 + 1) if e0 < size else -1
        if not (m0 == m1 and name_end != -1 and name_end + 1 == s1):
            i += 1
            continue
        kind, level = MARKERS[m0]
        name = mm[e0 + 1:name_end].rstrip(b"\r\n").decode("utf-8", "replace").rstrip()
        # a rejected header only consumes its opening marker: its closing marker may open the next one
        if (kind == "file" and not name.startswith("/")) or (kind == "subsection" and in_file):
            i += 1
            continue
        i += 2
        line_no = last_line + count_newlines(mm, last_pos, s0)
        last_pos, last_line = s0, line_no
        if kind == "file":
            parent = None
            open_by_level.clear()
            in_file = True
        elif level == 1:
            parent = None
            open_by_level.clear()
            in_file = False
        else:
            parent_sec = open_by_level.get(level - 1) or open_by_level.get(1)
            parent = parent_sec.id if parent_sec else None
            for lv in [lv for lv in open_by_level if lv >= level]:
                del open_by_level[lv]
        sec = Section(len(sections), parent, name, kind, level, s0, s0, 0, uue=name.upper().endswith(".UUE"))
        sections.append(sec)
        body_starts.append(e1 + 1)
        starts_line.append(line_no)
        if level:
            open_by_level[level] = sec

    total_lines = last_line + count_newlines(mm, last_pos, size) + (0 if mm[size - 1:size] == b"\n" else 1)
    for k, sec in enumerate(sections):
        if k + 1 < len(sections):
            sec.end = sections[k + 1].start
            sec.line_count = starts_line[k + 1] - starts_line[k]
        else:
            sec.end = size
            sec.line_count = total_lines - starts_line[k]
        if not sec.uue:   # a uuencoded payload starts within the first 5 lines of this section's own body
            peek = mm[body_starts[k]:min(sec.end, body_starts[k] + 4096)].split(b"\n")[:5]
            sec.uue = any(UUE_BEGIN.match(x) for x in peek)
    return ParseResult(_version(mm), sections)
