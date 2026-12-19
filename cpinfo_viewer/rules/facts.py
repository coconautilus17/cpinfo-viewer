"""Library facts (hostname, type, version, date, model) from the Facts rules."""
from __future__ import annotations

import re

from .. import machine, vsx
from ..topology import sources as S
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
    out.update(_machine(idx, secs, out, "".join(body) if sec is not None else ""))
    return out


def _machine(idx: IndexDB, secs, found: dict, vsx_text: str) -> dict[str, str]:
    """Type and Platform from what the machine says about itself (machine.classify). A VS0 entry's VS parts
    ([VS n ...] sections) and attached log sources (@srcN files) are other machines' and are not read."""
    own = [s for s in secs if not s.name.startswith("[VS ")]

    def body(rx: str, kind: str = "") -> str:
        r = re.compile(rx, re.I)
        s = next((s for s in own if r.search(s.name) and (not kind or s.kind == kind)), None)
        return idx.text(s.id) if s is not None else ""
    ctx = found.get("VSX context")
    vsx_type = ""
    if ctx and ctx != "0":
        dev = next((d for d in vsx.vsx_stat(vsx_text)["devices"] if str(d["vsid"]) == ctx), None)
        vsx_type = dev["type"] if dev else ""
    return machine.classify(general_info=body(r"^General Info$"), registry=body(S.REGISTRY, "file"),
                            cphaprob=body(S.CPHAPROB), assets=body(r"^OS Assets$"),
                            vsx={k: v for k, v in found.items() if k.startswith("VSX ")}, vsx_type=vsx_type,
                            names=[s.name for s in own])
