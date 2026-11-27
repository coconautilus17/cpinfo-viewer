# Frozen copy of the original line-by-line parser; the fast parser must produce identical sections.
"""Streaming cpinfo section parser.

Format (confirmed on R61 and R82 files):
  level 1 section  : name between two lines of exactly 46 '='
  level 2          : name between two lines of exactly 24 '-'
  level 3          : name between two lines of exactly 23 '-'
  embedded file    : absolute path between two lines of exactly 66 '-'
A section's own range runs from its opening marker to the next header of any kind,
so a parent's text is only the part before its first child.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Literal

# marker bytes -> (kind, level). Adjust here if a cpinfo version uses other lengths.
MARKERS: dict[bytes, tuple[str, int]] = {
    b"=" * 46: ("section", 1),
    b"-" * 24: ("subsection", 2),
    b"-" * 23: ("subsection", 3),
    b"-" * 66: ("file", 0),
}
UUE_BEGIN = re.compile(rb"^begin [0-7]{3,4} ")
BANNER_VERSION = re.compile(rb"CPinfo\s+(.+?)\s*$")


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


def _marker(line: bytes) -> bytes | None:
    s = line.rstrip()
    return s if s in MARKERS else None


def parse(path: Path) -> ParseResult:
    sections: list[Section] = []
    version: str | None = None
    open_by_level: dict[int, Section] = {}  # 1, 2, 3 -> currently open section
    in_file = False
    window: list[tuple[int, int, bytes]] = []  # (byte offset, line index, line) of the last 2 lines
    pending_uue_check: Section | None = None
    uue_lines_left = 0
    offset = 0
    lineno = 0
    with open(path, "rb") as f:
        for line in f:
            if version is None and lineno < 40:
                m = BANNER_VERSION.search(line)
                if m:
                    version = m.group(1).decode("utf-8", "replace")
            if pending_uue_check is not None:
                if UUE_BEGIN.match(line):
                    pending_uue_check.uue = True
                    pending_uue_check = None
                else:
                    uue_lines_left -= 1
                    if uue_lines_left <= 0:
                        pending_uue_check = None
            mk = _marker(line)
            header = None
            if mk is not None and len(window) == 2:
                (o0, n0, a), (_o1, _n1, name_line) = window
                if _marker(a) == mk and _marker(name_line) is None:
                    header = (o0, n0, mk, name_line)
            if header:
                o0, n0, mk, name_line = header
                kind, level = MARKERS[mk]
                name = name_line.rstrip(b"\r\n").decode("utf-8", "replace").rstrip()
                accept = True
                if kind == "file" and not name.startswith("/"):
                    accept = False
                if kind == "subsection" and in_file:
                    accept = False  # dashes inside an embedded file are content
                if accept:
                    if sections:
                        prev = sections[-1]
                        prev.end = o0
                        prev.line_count = n0 - prev._start_line  # type: ignore[attr-defined]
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
                    sec = Section(len(sections), parent, name, kind, level, o0, o0, 0,
                                  uue=name.upper().endswith(".UUE"))
                    sec._start_line = n0  # type: ignore[attr-defined]
                    sections.append(sec)
                    if level:
                        open_by_level[level] = sec
                    pending_uue_check = None   # fix (found by fuzzing): a new header ends the previous section's check
                    if not sec.uue:
                        pending_uue_check, uue_lines_left = sec, 5
                    window = []
                    offset += len(line)
                    lineno += 1
                    continue
            window.append((offset, lineno, line))
            if len(window) > 2:
                window.pop(0)
            offset += len(line)
            lineno += 1
    if sections:
        last = sections[-1]
        last.end = offset
        last.line_count = lineno - last._start_line  # type: ignore[attr-defined]
    for s in sections:
        s.__dict__.pop("_start_line", None)
    return ParseResult(version, sections)
