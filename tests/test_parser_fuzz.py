"""Randomised equivalence: fast parser vs the original line-by-line parser on generated cpinfo-like files."""
import random
import re
from dataclasses import asdict

import reference_parser
from cpinfo_viewer.parser import parse

MARKS = ["=" * 46, "-" * 24, "-" * 23, "-" * 66]
NOISE = ["=" * 45, "=" * 47, "-" * 25, "-" * 22, "-" * 65, "-" * 67, "-" * 10, "=" * 10, "", " ", "x", "begin 0666 f.db",
         "M4U%,:71E(&9O<FUA=", "`", "end", "key:\t FireWall \t\t1", "/not/a/marker", "=" * 46 + " trailing"]


def gen(rng: random.Random) -> bytes:
    lines = []
    if rng.random() < 0.5:
        lines += ["*" * 72, "   CPinfo 5.0 Build 9140%05d   " % rng.randint(0, 99999), "*" * 72]
    for _ in range(rng.randint(0, 60)):
        r = rng.random()
        if r < 0.35:
            m = rng.choice(MARKS)
            name = rng.choice(["Sec", "System Information", "", "/opt/x/y.C", "/var/log/messages", "uptime",
                               "/a/b.sqlite.UUE", "CP Status - FW (cpstat)", "ethtool lo", "notapath"])
            lines += [m, name, m]
        elif r < 0.45:
            lines.append(rng.choice(MARKS))        # lone marker
        else:
            lines.append(rng.choice(NOISE))
    eol = "\r\n" if rng.random() < 0.2 else "\n"
    text = eol.join(lines)
    if rng.random() < 0.7:
        text += eol
    return text.encode()


UUE = re.compile(rb"^begin [0-7]{3,4} ")


def uue_oracle(data: bytes, s) -> bool:
    """Spec: name ends with .UUE, or one of the first 5 lines of the section's OWN body starts a uuencode payload.
    (The original parser also peeked at the next header's name line in rare cases; that was a bug.)"""
    if s.name.upper().endswith(".UUE"):
        return True
    lines = data[s.start:s.end].split(b"\n")[3:8]   # skip marker, name, marker
    return any(UUE.match(x) for x in lines)


def test_fast_parser_matches_reference_on_2000_random_files(tmp_path):
    rng = random.Random(1234)
    p = tmp_path / "f.info"
    for i in range(2000):
        data = gen(rng)
        p.write_bytes(data)
        a, b = parse(p), reference_parser.parse(p)
        assert a.cpinfo_version == b.cpinfo_version, i
        strip = lambda secs: [{k: v for k, v in asdict(x).items() if k != "uue"} for x in secs]  # noqa: E731
        assert strip(a.sections) == strip(b.sections), (i, data[:400])
        for s in a.sections:
            assert s.uue == uue_oracle(data, s), (i, s)
