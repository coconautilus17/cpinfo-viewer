"""Decode uuencoded payloads embedded in cpinfo files (`begin 0666 name` ... `end`)."""
from __future__ import annotations

import binascii
import re
from typing import Iterable

BEGIN_RE = re.compile(rb"^begin [0-7]{3,4} (.+?)\s*$")


def decode(lines: Iterable[bytes]) -> tuple[str, bytes]:
    """Return (file name, decoded bytes). Lines before `begin` are skipped; stops at `end`."""
    name = ""
    out = bytearray()
    started = False
    for raw in lines:
        line = raw.rstrip(b"\r\n")
        if not started:
            m = BEGIN_RE.match(line)
            if m:
                name = m.group(1).decode("utf-8", "replace")
                started = True
            continue
        if line == b"end":
            break
        if not line or line == b"`":
            continue
        try:
            out += binascii.a2b_uu(line)
        except binascii.Error:
            # Some encoders pad differently; decode by the length byte, ignoring trailing junk.
            n = (line[0] - 32) & 63
            out += binascii.a2b_uu(line[: 1 + ((n + 2) // 3) * 4])[:n]
    if not started:
        raise ValueError("no uuencoded payload found")
    return name, bytes(out)
