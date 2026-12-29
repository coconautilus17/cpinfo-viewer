"""The mirror view: two sections side by side. The time of a log line in any of the formats Check Point logs use, the
line of another log at that time (whatever its format and the machine's zone), and the differences between two
sections."""
from __future__ import annotations

import difflib
import re
from bisect import bisect_left
from datetime import date, datetime, timedelta, timezone, tzinfo

from .history import year_for

MONTHS = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}
MON = "(?P<mon>" + "|".join(MONTHS) + ")"
HMS = r"(?P<h>\d\d):(?P<mi>\d\d):(?P<s>\d\d)(?:[.,]\d+)?"
ZONE = r"(?:\s?(?P<z>Z\b|UTC\b|[+-]\d\d:?\d\d\b))?"
HEAD = 240                 # a line's time is near its start
STAMPS = [re.compile(x) for x in (
    rf"(?<!\d)(?P<y>\d{{4}})-(?P<m>\d\d)-(?P<d>\d\d)[T ]{HMS}{ZONE}",                              # 2026-12-24T19:52:08Z
    rf"(?<!\d)(?P<d>\d{{1,2}})/{MON}/(?P<y>\d{{4}}):{HMS}{ZONE}",                                  # 24/Dec/2026:19:52:08 +0200
    rf"(?<!\d)(?P<d>\d\d?)/(?P<m>\d\d?)/(?P<y>\d{{4}}|\d\d) {HMS}",                                # 24/12/26 19:52:08,000
    rf"(?<!\d)(?P<d>\d\d)-(?P<m>\d\d)-(?P<y>\d{{4}}) {HMS}",                                       # 24-12-2026 19:52:08
    rf"(?<!\d)(?P<d>\d\d?)-?{MON}-?(?P<y>\d{{4}}|\d\d) {HMS}",                                     # 24-Dec-26 or 24Dec2026 19:52:08
    rf"\b{MON} +(?P<d>\d\d?) {HMS}(?: (?:[A-Z]{{2,5}} )?(?P<y>20\d\d)\b)?",                        # Dec 24 19:52:08 [IST] [2026]
    rf"\[ ?(?P<d>\d\d?) {MON} +{HMS}\]",                                                           # [24 Dec 19:52:08]
)]


def stamp(line: str, ref: date, tz: tzinfo) -> float | None:
    """The time (epoch seconds) a log line starts with, or None. ref: the entry's date, for lines without a year; tz:
    the machine's zone, for lines without one."""
    head = line[:HEAD]
    if ":" not in head:
        return None
    best = None
    for rx in STAMPS:
        m = rx.search(head)
        if m and (best is None or m.start() < best.start()):
            best = m
    if best is None:
        return None
    g = best.groupdict()
    mo = MONTHS[g["mon"]] if g.get("mon") else int(g["m"])
    d = int(g["d"])
    if mo > 12 >= d and not g.get("mon"):
        mo, d = d, mo                          # 12/24/26: month first
    y = int(g["y"]) if g.get("y") else year_for(mo, ref)
    z = g.get("z")
    if z:
        tz = timezone.utc if z in ("Z", "UTC") else timezone(
            (1 if z[0] == "+" else -1) * timedelta(hours=int(z[1:3]), minutes=int(z[-2:])))
    try:
        return datetime(y + 2000 if y < 100 else y, mo, d, int(g["h"]), int(g["mi"]), int(g["s"]), tzinfo=tz).timestamp()
    except ValueError:
        return None


class Text:
    """A section to follow: total lines, lines(start, count), its machine's zone and its entry's date."""

    def __init__(self, idx, sid: int, tz: tzinfo, ref: date):
        self.idx, self.sid, self.tz, self.ref = idx, sid, tz, ref
        self.total = idx.section(sid).line_count

    def lines(self, start: int, count: int) -> list[str]:
        return self.idx.lines(self.sid, start, count)


STEP, REACH = 200, 4000    # lines read at a time, and how far to look for a line with a time


def _after(t, line: int, end: int) -> tuple[int, float] | None:
    """The first line with a time in [line, end), at most REACH lines on."""
    end = min(end, t.total + 1, line + REACH)
    while line < end:
        for i, x in enumerate(t.lines(line, min(STEP, end - line))):
            at = stamp(x, t.ref, t.tz)
            if at is not None:
                return line + i, at
        line += STEP
    return None


def _before(t, line: int) -> tuple[int, float] | None:
    """The last line with a time at or before line, at most REACH lines back."""
    stop = max(1, line - REACH)
    while line >= stop:
        start = max(stop, line - STEP + 1)
        got = t.lines(start, line - start + 1)
        for i in range(len(got) - 1, -1, -1):
            at = stamp(got[i], t.ref, t.tz)
            if at is not None:
                return start + i, at
        line = start - 1
    return None


def follow(a, line: int, b, offset: float = 0) -> dict:
    """The line of b at the time of a's line: {time (a's), line (b's at the same time, matching the place within a busy
    second; else its last before it, else its first with a time)}. offset: seconds to add to a's clock. {time or None, line: None, without: from | to} when a side has no
    times. Reads a few hundred lines of b, whatever its size: logs are in time order."""
    here = _before(a, line) or _after(a, line, a.total + 1)
    if here is None:
        return {"time": None, "line": None, "without": "from"}
    want = here[1] + offset
    lo, hi, before, first = 1, b.total + 1, None, None       # b's last line before that time, its first at or after
    while lo < hi:
        mid = (lo + hi) // 2
        got = _after(b, mid, hi)
        if got is None:
            hi = mid
        elif got[1] < want:
            before, lo = got, got[0] + 1
        else:
            first, hi = got, mid
    if first and first[1] == want:
        return {"time": here[1], "line": _nth(b, first, _rank(a, here))}
    found = before or first or _after(b, 1, b.total + 1)
    if found is None:
        return {"time": here[1], "line": None, "without": "to"}
    return {"time": here[1], "line": found[0]}


def _rank(t, at: tuple[int, float]) -> int:
    """How many lines before this one have the same time (at most STEP): a busy second holds many lines."""
    n = 0
    for x in reversed(t.lines(max(1, at[0] - STEP), min(STEP, at[0] - 1))):
        got = stamp(x, t.ref, t.tz)
        if got is not None and got != at[1]:
            break
        n += got is not None
    return n


def _nth(t, first: tuple[int, float], n: int) -> int:
    """The n-th line (from 0) of the second that starts at `first`, or its last."""
    line = first[0]
    for i, x in enumerate(t.lines(first[0], REACH)):
        got = stamp(x, t.ref, t.tz)
        if got is None:
            continue
        if got != first[1]:
            break
        line = first[0] + i
        if n == 0:
            break
        n -= 1
    return line


def without_numbers(lines: list[str]) -> list[str]:
    """Lines with every number made the same (and month names, which a clock also prints)."""
    names = re.compile(r"\b(?:" + "|".join(MONTHS) + r"|Mon|Tue|Wed|Thu|Fri|Sat|Sun)\b")
    digits = re.compile(r" *\d+")            # a clock pads its day with a space
    return [digits.sub("0", names.sub("0", x)) for x in lines]


SMALL = 400                # a gap this short is compared line by line


def diff(a: list[str], b: list[str]) -> list[list[int]]:
    """Where a and b differ: [[a from, a to, b from, b to]], lines from 1, `to` not included, in order. Lines that
    appear once on each side anchor the comparison (patience diff), so big files stay quick."""
    out: list[list[int]] = []
    todo = [(0, len(a), 0, len(b))]
    while todo:
        a1, a2, b1, b2 = todo.pop()
        while a1 < a2 and b1 < b2 and a[a1] == b[b1]:
            a1, b1 = a1 + 1, b1 + 1
        while a1 < a2 and b1 < b2 and a[a2 - 1] == b[b2 - 1]:
            a2, b2 = a2 - 1, b2 - 1
        if a1 == a2 and b1 == b2:
            continue
        if a1 == a2 or b1 == b2:
            out.append([a1, a2, b1, b2])
            continue
        pairs = _anchors(a, a1, a2, b, b1, b2)
        if pairs:
            pa, pb = a1, b1
            for x, y in pairs:
                todo.append((pa, x, pb, y))
                pa, pb = x + 1, y + 1
            todo.append((pa, a2, pb, b2))
        elif a2 - a1 <= SMALL and b2 - b1 <= SMALL:
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a[a1:a2], b[b1:b2], autojunk=False).get_opcodes():
                if tag != "equal":
                    out.append([a1 + i1, a1 + i2, b1 + j1, b1 + j2])
        else:
            out.append([a1, a2, b1, b2])
    merged: list[list[int]] = []
    for x in sorted(out):
        if merged and merged[-1][1] == x[0] and merged[-1][3] == x[2]:
            merged[-1][1], merged[-1][3] = x[1], x[3]
        else:
            merged.append(x)
    return [[v + 1 for v in x] for x in merged]


def _anchors(a, a1, a2, b, b1, b2) -> list[tuple[int, int]]:
    """Lines appearing exactly once in each range, as (a index, b index) pairs in order on both sides (the longest
    such run)."""
    def once(t, lo, hi):
        at: dict[str, int] = {}
        for i in range(lo, hi):
            at[t[i]] = -1 if t[i] in at else i
        return at
    in_b = once(b, b1, b2)
    pairs = [(i, in_b[x]) for x, i in once(a, a1, a2).items() if i >= 0 and in_b.get(x, -1) >= 0]
    pairs.sort()
    tails: list[int] = []                      # the smallest end of a run of each length, and the pair it is
    ends: list[int] = []
    prev = [-1] * len(pairs)
    for k, (_, j) in enumerate(pairs):
        n = bisect_left(tails, j)
        prev[k] = ends[n - 1] if n else -1
        if n == len(tails):
            tails.append(j)
            ends.append(k)
        else:
            tails[n], ends[n] = j, k
    out, k = [], ends[-1] if ends else -1
    while k >= 0:
        out.append(pairs[k])
        k = prev[k]
    return out[::-1]
