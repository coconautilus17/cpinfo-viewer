"""Library facts (hostname, type, version, date, model) from the Facts rules."""
from __future__ import annotations

import re

from .. import machine, vsx
from ..policy import parse_c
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
    registry = body(S.REGISTRY, "file")
    general = body(r"^General Info$")
    got = machine.classify(general_info=general, registry=registry, cphaprob=body(S.CPHAPROB),
                           assets=body(r"^OS Assets$"),
                           vsx={k: v for k, v in found.items() if k.startswith("VSX ")}, vsx_type=vsx_type,
                           names=[s.name for s in own], read=body, hostname=found.get("Hostname", ""),
                           collected=machine.captured(found.get("Date", "")),
                           own_roles=_own_roles(idx, own, registry, general))
    if "Version" in found:
        got.pop("Version", None)                 # a Spark's firmware line only fills a missing Version
    return got


# this machine's own object: the management objects file, then the conf and installed copies (an MDS-managed
# SmartEvent server's objects_5_0.C holds only CP_RESERVED_MS)
OWN_OBJECTS = (r"/fw1/conf/objects_5_0\.C$", r"/fw1/conf/objects\.C$", r"/fw1/database/objects\.C$")


def _own_roles(idx: IndexDB, own, registry: str, general: str) -> list[str] | None:
    """Only for a management-type machine (the registry says Management, not an MDS): parsing objects files is the
    costly part of the facts."""
    roles = S.registry_roles(registry) if registry else None
    if not roles or not roles["management"] or re.search(r"^\s*Type:.*\bMDS\b", general, re.M | re.I):
        return None
    roots = []
    for rx in OWN_OBJECTS:
        r = re.compile(rx)
        s = next((s for s in own if s.kind == "file" and r.search(s.name) and "/customers/" not in s.name), None)
        if s is not None:
            roots.append((parse_c(idx.text(s.id)), s.name))
    return machine.own_roles(registry, roots)
