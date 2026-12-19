"""Dated SIC evidence from a management's logs. An object's sic_error_code and connection_state are written only by
SIC init/reset (lab, R82: not by test-sic-status, policy installs or outages), so they go stale and a working object
can carry an old or garbage code. What the logs show after the object last changed says whether SIC worked:

- install_policy.elg: a policy installed successfully on X (ok), or failed with a SIC reason (fail); a failure for
  another reason, such as TCP connectivity, says nothing about SIC (other_fail). The result lines carry no time:
  they belong to the dated line above them.
- cpm.elg: a dated "XML reply: <transaction>" whose next lines name <sender>X</sender>: X answered over SIC (reply);
  "connectionState was changed to COMMUNICATING for object [...] 'X'" (state; logged for management servers).

Not evidence (checked in the lab): rec_ files in the SIC session cache (their time also changes on failed attempts),
"GW object name" dispatch lines (outbound only)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Iterator

DATED = re.compile(r"^(\d\d/\d\d/\d\d \d\d:\d\d:\d\d)")
OK = re.compile(r"policy installed successfully on (.+?)(?: \(member of [^)]*\))?\.\.\.")
FAIL = re.compile(r"MSG_IDENTIFY##\*\*\d+&2&Installation failed\. Reason: (.*?)\s*&([^&]+)&")
REPLY = re.compile(r"^<sender>([^<]+)</sender>")
STATE = re.compile(r"connectionState was changed to COMMUNICATING for object \[[^]]*\] '([^']+)'")
SIC_REASON = re.compile(r"\bSIC\b")


@dataclass(frozen=True)
class Event:
    when: datetime
    name: str
    kind: str          # ok | fail | other_fail | reply | state
    detail: str
    source: str


def stamp(line: str) -> datetime:
    return datetime.strptime(DATED.match(line).group(1), "%d/%m/%y %H:%M:%S")


def events(text: str, source: str) -> Iterator[Event]:
    when, reply = None, False
    for line in text.splitlines():
        if DATED.match(line):
            when = stamp(line)
            reply = line.rstrip().endswith("XML reply: <transaction>")
            if (m := STATE.search(line)):
                yield Event(when, m.group(1), "state", "SIC state changed to communicating", source)
            continue
        if when is None:
            continue
        if (m := OK.search(line)):
            yield Event(when, m.group(1), "ok", "policy installed successfully", source)
        elif (m := FAIL.search(line)):
            reason = m.group(1).strip()
            yield Event(when, m.group(2), "fail" if SIC_REASON.search(reason) else "other_fail",
                        f"policy install failed: {reason}", source)
        elif reply and (m := REPLY.match(line)):
            yield Event(when, m.group(1), "reply", "answered a management command", source)
            reply = False


def last_modified(text: str | None) -> datetime | None:
    try:
        return datetime.strptime(" ".join((text or "").split()), "%a %b %d %H:%M:%S %Y")
    except ValueError:
        return None


def latest(evs: list[Event], name: str, since: datetime | None) -> Event | None:
    """The newest event that says something about name's SIC, at or after since (the object's LastModified). With
    no since nothing counts: an undated object cannot be compared with the logs."""
    if since is None:
        return None
    key = name.lower()                     # object names are case-insensitive; the logs may spell them differently
    hits = [e for e in evs if e.name.lower() == key and e.kind != "other_fail" and e.when >= since]
    return max(hits, key=lambda e: e.when) if hits else None


def last_worked(evs: list[Event], name: str) -> Event | None:
    """The newest event, at any time, that shows name's SIC working (for context when nothing newer is known)."""
    key = name.lower()
    hits = [e for e in evs if e.name.lower() == key and e.kind in ("ok", "reply", "state")]
    return max(hits, key=lambda e: e.when) if hits else None


def describe(e: Event) -> str:
    return f"{e.detail} at {e.when.strftime('%d/%m/%y %H:%M:%S')}"
