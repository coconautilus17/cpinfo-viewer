"""The mirror view's server side: one line's time in any log format, the line of another log at that time, and a diff."""
import random
import time
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from cpinfo_viewer import mirror

UTC = timezone.utc
REF = date(2026, 12, 24)
T = datetime(2026, 12, 9, 19, 52, 8, tzinfo=UTC).timestamp()


@pytest.mark.parametrize("line", [
    "[9 Dec 19:52:08][dev_threads] started",
    "[cpd 12345 41234]@gw-1[ 9 Dec 19:52:08] cpd_t: ok",
    "Dec  9 19:52:08 gw-1 kernel: [fw4_1];x",
    "Dec  9 19:52:08 2026 gw-1 kernel: x",
    "[Wed Dec  9 19:52:08 2026] fwaffinity",
    "[Wed Dec 09 19:52:08.123456 2026] [ssl:warn] [pid 1] x",
    "Wed Dec 9 19:52:08 UTC 2026",
    "09/12/26 19:52:08,000  INFO service.X [qtp-1]: hello",
    "INFO 09/12/26 19:52:08 [ INFO] x",
    "2026-12-09 19:52:08,123 x",
    "level=info ts=2026-12-09T19:52:08.123Z event=x",
    "2026-12-09T21:52:08+02:00 x",
    "[09-12-2026 19:52:08][uca] x",
    "09-Dec-26 19:52:08;[INFO];x",
    "9Dec2026 19:52:08 accept",
    '192.0.2.1 - - [09/Dec/2026:21:52:08 +0200] "GET / HTTP/1.1" 200',
])
def test_reads_a_line_time_in_the_formats_check_point_logs_use(line):
    assert int(mirror.stamp(line, REF, UTC)) == T


def test_a_line_without_a_date_has_no_time():
    assert mirror.stamp("up 19:52:08, 3 users", REF, UTC) is None
    assert mirror.stamp("[41 Dec 19:52:08] x", REF, UTC) is None
    assert mirror.stamp("", REF, UTC) is None


def test_local_times_use_the_machine_zone():
    assert int(mirror.stamp("[9 Dec 21:52:08] x", REF, ZoneInfo("Asia/Jerusalem"))) == T


class Log:
    def __init__(self, lines, tz=UTC, ref=REF):
        self.all, self.tz, self.ref, self.total, self.reads = lines, tz, ref, len(lines), 0

    def lines(self, start, count):
        self.reads += 1
        return self.all[max(start, 1) - 1:max(start, 1) - 1 + count]


def log(n, step=1, trace=0, start=T, fmt="%d/%m/%y %H:%M:%S"):
    out = ["header, no time"]
    for i in range(n):
        out.append(datetime.fromtimestamp(start + i * step, UTC).strftime(fmt) + f" line {i}")
        out += ["    at some.trace"] * trace
    return Log(out)


def test_finds_the_line_at_a_time_in_a_log_of_another_format():
    a, b = log(5000, 1), log(1000, 5, trace=3, fmt="[%d %b %H:%M:%S]")
    r = mirror.follow(a, 1002, b)
    assert int(r["time"]) == T + 1000
    assert "line 200" in b.all[r["line"] - 1] and b.reads < 40


def test_follow_applies_the_clock_offset_and_stops_at_the_ends():
    a, b = log(100), log(100)
    assert "line 60" in b.all[mirror.follow(a, 52, b, offset=10)["line"] - 1]
    assert "line 99" in b.all[mirror.follow(a, 90, b, offset=9999)["line"] - 1]
    assert "line 0" in b.all[mirror.follow(a, 2, b, offset=-9999)["line"] - 1]


def test_follow_from_a_trace_line_uses_the_record_it_belongs_to():
    a, b = log(50, 1, trace=5), log(50)
    assert "line 10" in b.all[mirror.follow(a, 2 + 10 * 6 + 3, b)["line"] - 1]


def test_follow_keeps_the_place_within_a_busy_second():
    a = Log([f"[9 Dec 19:52:{s:02}] {k}" for s in range(10) for k in range(6)])
    b = Log(["[9 Dec 19:52:03] extra"] + [x for x in a.all if not x.startswith("[9 Dec 19:52:00]")][12:])
    assert mirror.follow(a, 27, a)["line"] == 27
    assert "19:52:05] 3" in b.all[mirror.follow(a, 34, b)["line"] - 1]
    few = Log(["[9 Dec 19:52:05] only", "[9 Dec 19:52:06] next"])
    assert mirror.follow(a, 34, few)["line"] == 1


def test_follow_says_which_side_has_no_times():
    plain = Log(["a", "b"])
    assert mirror.follow(plain, 1, log(5)) == {"time": None, "line": None, "without": "from"}
    assert mirror.follow(log(5), 3, plain)["without"] == "to"


def apply(a, b, blocks):
    """Rebuild b from a and the blocks: proves they cover every difference."""
    out, at = [], 1
    for a1, a2, b1, b2 in blocks:
        out += a[at - 1:a1 - 1] + b[b1 - 1:b2 - 1]
        at = a2
    return out + a[at - 1:]


def test_diff_marks_added_removed_and_changed_lines():
    a, b = list("abcdef"), list("abXdefg")
    assert mirror.diff(a, b) == [[3, 4, 3, 4], [7, 7, 7, 8]]
    assert mirror.diff(a, a) == []
    assert mirror.diff([], ["x"]) == [[1, 1, 1, 2]]


def test_without_numbers_only_the_events_differ():
    a = ["[cpd 111 9]@gw[ 7 Dec 10:14:51] started", "[cpd 111 9]@gw[ 7 Dec 10:14:52] ok"]
    b = ["[cpd 2222 8]@gw[12 Jan 9:03:04] started", "[cpd 2222 8]@gw[12 Jan 9:03:06] failed"]
    assert mirror.diff(mirror.without_numbers(a), mirror.without_numbers(b)) == [[2, 3, 2, 3]]


def test_diff_always_rebuilds_the_other_side():
    rnd = random.Random(1)
    for _ in range(200):
        a = [rnd.choice("abcdefgh") * rnd.randint(1, 2) for _ in range(rnd.randint(0, 40))]
        b = [x for x in a if rnd.random() > .2] + [rnd.choice("abcxyz") for _ in range(rnd.randint(0, 5))]
        assert apply(a, b, mirror.diff(a, b)) == b


def test_diff_of_big_repetitive_files_is_quick():
    a = [f"\t:attr{i % 50} (value)" if i % 7 else f"\t: (object{i}" for i in range(100_000)]
    b = [x for i, x in enumerate(a) if i % 997] + ["tail"]
    t = time.monotonic()
    blocks = mirror.diff(a, b)
    assert time.monotonic() - t < 5 and apply(a, b, blocks) == b
