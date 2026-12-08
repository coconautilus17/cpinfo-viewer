"""Rule data model shared by XML I/O, evaluators, profiles and the API."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Literal

VIEWERS = ("Text Viewer", "Table Viewer", "Sqlite Viewer")


class RuleError(ValueError):
    """A rule is invalid (message names the rule and the problem)."""


_NAMED = re.compile(r"\(\?<(?![=!])")


@lru_cache(maxsize=4096)
def pyre(pattern: str) -> re.Pattern:
    """Compile a DiagnosticsView (.NET) regex under Python: (?<name>...) becomes (?P<name>...)."""
    return re.compile(_NAMED.sub("(?P<", pattern))


def norm_ws(s: str) -> str:
    """XML attribute values turn tabs into spaces, so comparisons collapse whitespace on both sides."""
    return " ".join(s.split())


@dataclass
class SectionMatcher:
    name: str
    regex: bool = False

    def matches(self, section_name: str) -> bool:
        if self.regex:
            return pyre(self.name).search(section_name) is not None
        return section_name == self.name


@dataclass
class AutoSpec:
    keywords: list[str]              # match anywhere in the section name/path
    match_content: bool = False
    min_hits: int = 3
    words: list[str] = field(default_factory=list)   # match as whole words only


@dataclass
class Category:
    name: str
    members: list[SectionMatcher] = field(default_factory=list)
    auto: AutoSpec | None = None
    replace: bool = False   # override: replace the base members instead of appending
    hidden: bool = False    # override: hide the base category
    exclude: list[str] = field(default_factory=list)   # section names the auto pickers must leave out


@dataclass
class Condition:
    type: Literal["Exactly", "Contains", "NotContains"]
    value: str
    text: str

    def applies(self, matched: str) -> bool:
        v, m = norm_ws(self.value), norm_ws(matched)
        if self.type == "Exactly":
            return m == v
        if self.type == "Contains":
            return v in m
        return v not in m


@dataclass
class InfoItem:
    tab: str
    label: str
    section: str
    line: int | None
    regex: str
    append: bool = False
    conditions: list[Condition] = field(default_factory=list)
    hidden: bool = False    # override: leave this line (tab + label) out of General info


@dataclass
class TableRule:
    section: str
    regex: str | None = None
    separators: list[str] = field(default_factory=list)
    headers: list[str] = field(default_factory=list)
    clean_escapes: bool = False
    topic: str | None = None


@dataclass
class ViewerRule:
    section: str
    viewer: str
    regex: bool = False

    def matches(self, section_name: str) -> bool:
        return SectionMatcher(self.section, self.regex).matches(section_name)


@dataclass
class CpvSeries:
    """One CPView history chart series (DiagnosticsView CPViewDbPredefined.xml <series>)."""
    name: str
    table: str
    axis_x: str = "Timestamp"
    axis_y: str = ""
    identifier: str | None = None
    type: str = "Line"                 # Line | Marker | Scatter
    color: tuple[int, int, int] | None = None


@dataclass
class CpvCategory:
    name: str
    series: list[CpvSeries] = field(default_factory=list)


@dataclass
class Ruleset:
    categories: list[Category] = field(default_factory=list)
    info: list[InfoItem] = field(default_factory=list)
    tables: list[TableRule] = field(default_factory=list)
    viewers: list[ViewerRule] = field(default_factory=list)
    facts: list[InfoItem] = field(default_factory=list)
    cpview: list[CpvCategory] = field(default_factory=list)


def _check(where: str, pattern: str) -> None:
    try:
        pyre(pattern)
    except re.error as e:
        raise RuleError(f"{where}: invalid regex {pattern!r}: {e}") from None


def validate(rs: Ruleset) -> None:
    for c in rs.categories:
        if not c.name.strip():
            raise RuleError("A category needs a name.")
        for m in c.members:
            if m.regex:
                _check(f"Category {c.name!r}", m.name)
        if c.auto and c.auto.min_hits < 1:
            raise RuleError(f"Category {c.name!r}: minimum hits must be at least 1.")
    for kind, items in (("General info", rs.info), ("Facts", rs.facts)):
        for i in items:
            _check(f"{kind} {i.tab}/{i.label}", i.regex)
    for t in rs.tables:
        if t.regex:
            _check(f"Table rule {t.section!r}", t.regex)
    for c in rs.cpview:
        for s in c.series:
            if s.type not in ("Line", "Marker", "Scatter"):
                raise RuleError(f"CPView series {c.name}/{s.name}: type must be Line, Marker or Scatter.")
            if not s.table or not s.axis_y:
                raise RuleError(f"CPView series {c.name}/{s.name}: table and axis_y are required.")
    for v in rs.viewers:
        if v.viewer not in VIEWERS:
            raise RuleError(f"Default viewer {v.section!r}: unknown viewer {v.viewer!r}.")
        if v.regex:
            _check(f"Default viewer {v.section!r}", v.section)


def to_dict(rs: Ruleset) -> dict:
    return asdict(rs)


def from_dict(d: dict) -> Ruleset:
    def cat(c: dict) -> Category:
        auto = c.get("auto")
        return Category(c["name"], [SectionMatcher(**m) for m in c.get("members", [])],
                        AutoSpec(**auto) if auto else None, bool(c.get("replace")), bool(c.get("hidden")),
                        list(c.get("exclude") or []))

    def item(i: dict) -> InfoItem:
        return InfoItem(i["tab"], i["label"], i["section"], i.get("line"), i["regex"], bool(i.get("append")),
                        [Condition(**c) for c in i.get("conditions", [])], bool(i.get("hidden")))

    return Ruleset(
        categories=[cat(c) for c in d.get("categories", [])],
        info=[item(i) for i in d.get("info", [])],
        tables=[TableRule(**t) for t in d.get("tables", [])],
        viewers=[ViewerRule(**v) for v in d.get("viewers", [])],
        facts=[item(i) for i in d.get("facts", [])],
        cpview=[CpvCategory(c["name"], [CpvSeries(**{**s, "color": tuple(s["color"]) if s.get("color") else None})
                                        for s in c.get("series", [])]) for c in d.get("cpview", [])],
    )
