"""Bundles: an archive holding cpinfos (a customer's zip of several machines: fw1/<cpinfo>, fw1/<collector>, fw2/...).
Each cpinfo becomes its own entry and the other members attach to the cpinfo of their folder; see Library._bundle.
"""
from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from . import logsources

CPINFO = re.compile(r"\.(info|cpinfo)(\.(tar\.gz|tgz|gz))?$", re.I)
LIST_LIMIT = 200_000


def is_cpinfo_name(rel: str) -> bool:
    return bool(CPINFO.search(rel)) and not rel.endswith("/")


def cpinfos(filename: str, path: Path) -> list[str]:
    """The cpinfo members of an upload that is a bundle, else []. A cpinfo upload (.info, .info.tar.gz ...) is never
    a bundle. A zip holding cpinfos always is (a zip is not read as a cpinfo); a tar only when its cpinfos are in
    two or more folders: one folder of cpinfos is a VSX capture set, one cpinfo with extras an MDS collection, both
    read as one entry."""
    if is_cpinfo_name(PurePosixPath(filename.replace("\\", "/")).name):
        return []
    names = [n for n in logsources.member_names(path, LIST_LIMIT) if is_cpinfo_name(n)]
    if not names or logsources._magic(path) == "zip":
        return names
    return names if len({PurePosixPath(n).parent for n in names}) >= 2 else []


def display_names(rels: list[str]) -> dict[str, str]:
    """Entry file names: "<parent folder>/<name>", with more of the path where two would be the same."""
    out = {}
    for r in rels:
        parts = PurePosixPath(r).parts
        for k in range(2, len(parts) + 1):
            name = "/".join(parts[-k:])
            if sum("/".join(PurePosixPath(o).parts[-k:]) == name for o in rels) == 1:
                break
        out[r] = name if len(parts) > 1 else parts[-1]
    return out


def assign(cps: list[str], others: list[str]) -> dict[str, str | None]:
    """The cpinfo each other member belongs to: the one in the member's folder or the nearest folder above it.
    None when no cpinfo's folder holds it, or when several cpinfos share that folder (decided by host later)."""
    folders: dict[str, list[str]] = {}
    for c in cps:
        folders.setdefault(PurePosixPath(c).parent.as_posix(), []).append(c)
    out: dict[str, str | None] = {}
    for o in others:
        d = PurePosixPath(o).parent
        owner = None
        for cand in [d, *d.parents]:
            key = cand.as_posix()
            if key in folders:
                owner = folders[key][0] if len(folders[key]) == 1 else None
                break
        out[o] = owner
    return out
