"""Library facts (hostname, type, version, date, model) from the Facts rules."""
from __future__ import annotations

from ..index import IndexDB
from . import general_info
from .model import Ruleset


def extract(rs: Ruleset, idx: IndexDB) -> dict[str, str]:
    out: dict[str, str] = {}
    for pairs in general_info.evaluate(rs.facts, idx).values():
        for label, value in pairs:
            out.setdefault(label, value)
    return out
