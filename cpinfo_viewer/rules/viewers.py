"""Default viewer per section (SectionDefaults semantics)."""
from __future__ import annotations

from ..parser import Section
from .model import TableRule, ViewerRule


def default_for(section: Section, rules: list[ViewerRule], table_rules: list[TableRule]) -> str:
    """Last matching SectionDefaults rule, else Text Viewer (DV 10.11: Table Viewer is never the default)."""
    chosen = None
    for r in rules:
        if r.matches(section.name):
            chosen = r.viewer
    return chosen or "Text Viewer"


def available_for(section: Section, table_rules: list[TableRule]) -> list[str]:
    out = ["Text Viewer", "Table Viewer"]
    if section.uue:
        out.append("Sqlite Viewer")
    return out
