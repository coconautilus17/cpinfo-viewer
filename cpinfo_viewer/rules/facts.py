"""Library facts (hostname, type, version, date, model) from the Facts rules."""
from __future__ import annotations

from .. import vsx
from ..index import IndexDB
from . import general_info
from .model import Ruleset


def extract(rs: Ruleset, idx: IndexDB) -> dict[str, str]:
    out: dict[str, str] = {}
    for pairs in general_info.evaluate(rs.facts, idx).values():
        for label, value in pairs:
            out.setdefault(label, value)
    secs = idx.sections()
    sec = next((s for s in secs if s.kind == "section" and s.name.startswith("VSX Information")), None)  # not a part's
    if sec is not None:
        body = [idx.text(sec.id)]
        for s in secs[sec.id + 1:]:
            if s.kind == "section":
                break
            body.append(idx.text(s.id))
        out.update(vsx.facts("".join(body)))
    return out
