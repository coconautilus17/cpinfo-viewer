"""Read, merge and write DiagnosticsView-format rule XML.

Files: Categories.xml, GeneralInfo.xml, TableViewPrefs.xml, SectionDefaults.xml, plus our Facts.xml
(same shape as GeneralInfo). `X.user.xml` beside `X.xml` is merged on top, as DiagnosticsView does.
Extension attributes on a category element (ignored by DiagnosticsView): auto_keywords, auto_content,
auto_min_hits, replace, hidden.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .model import (VIEWERS, AutoSpec, Category, Condition, CpvCategory, CpvSeries, InfoItem, Ruleset, SectionMatcher,
                    TableRule, ViewerRule)

PARTS = ("Categories", "GeneralInfo", "TableViewPrefs", "SectionDefaults", "Facts", "CPViewDbPredefined")
_TAG_OK = re.compile(r"^[A-Za-z][A-Za-z0-9 ]*$")


def _bool(v: str | None) -> bool:
    return (v or "").strip().lower() == "true"


def _tag_to_name(tag: str) -> str:
    return tag.replace("_", " ")


def _parse(path: Path) -> ET.Element:
    return ET.fromstring(path.read_text(encoding="utf-8-sig"))


def _viewer(v: str) -> str:
    for canon in VIEWERS:
        if canon.lower() == (v or "").strip().lower():
            return canon
    return (v or "").strip()


def _load_categories(root: ET.Element) -> list[Category]:
    out = []
    for el in root:
        name = el.get("name") if el.tag == "category" else _tag_to_name(el.tag)
        members = [SectionMatcher(s.get("name", ""), _bool(s.get("regex"))) for s in el.findall("section")]
        auto = None
        if el.get("auto_keywords") is not None or el.get("auto_words") is not None:
            split = lambda v: [k.strip() for k in (v or "").split(",") if k.strip()]  # noqa: E731
            auto = AutoSpec(split(el.get("auto_keywords")), _bool(el.get("auto_content")), int(el.get("auto_min_hits") or 3),
                            split(el.get("auto_words")))
        exclude = [x.get("name", "") for x in el.findall("exclude") if x.get("name")]
        out.append(Category(name or "", members, auto, _bool(el.get("replace")), _bool(el.get("hidden")), exclude))
    return out


def _load_info(root: ET.Element) -> list[InfoItem]:
    out = []
    for tab in root:
        tab_name = tab.get("name") if tab.tag == "tab" else _tag_to_name(tab.tag)
        for it in tab.findall("item"):
            line = (it.get("line") or "").strip().strip('"')
            out.append(InfoItem(
                tab=tab_name or "", label=it.get("label", ""), section=it.get("section", ""),
                line=int(line) if line.isdigit() else None, regex=it.get("regex", "(.*)"),
                append=_bool(it.get("append")),
                conditions=[Condition(c.get("type", "Exactly"), c.get("value", ""), c.get("text", ""))
                            for c in it.findall("condition")],
                hidden=_bool(it.get("hidden"))))
    return out


def _load_tables(root: ET.Element) -> list[TableRule]:
    out = []
    for s in root.findall("section"):
        rx = s.find("regex")
        topic = s.find("topic")
        out.append(TableRule(
            section=s.get("name", ""), regex=rx.get("value") if rx is not None else None,
            separators=[i.get("value", "") for i in s.findall("separators/item")],
            headers=[i.get("value", "") for i in s.findall("headers/item")],
            clean_escapes=_bool(s.get("clean_escape_sequences")),
            topic=topic.get("value") if topic is not None else None))
    return out


def _load_viewers(root: ET.Element) -> list[ViewerRule]:
    return [ViewerRule(s.get("name", ""), _viewer(s.get("dataViewer", "")), _bool(s.get("regex")))
            for s in root.findall("section")]


def _load_cpview(root: ET.Element) -> list[CpvCategory]:
    out = []
    for cat in root.findall("category"):
        series = []
        for s in cat.findall("series"):
            rgb = tuple(int(s.get(k)) for k in ("color_r", "color_g", "color_b")) if s.get("color_r") else None
            series.append(CpvSeries(s.get("name", ""), s.get("table", ""), s.get("axis_x", "Timestamp"), s.get("axis_y", ""),
                                    s.get("identifier") or None, s.get("type", "Line"), rgb))
        out.append(CpvCategory(cat.get("name", ""), series))
    return out


def _load_part(rs: Ruleset, part: str, root: ET.Element) -> None:
    if part == "Categories":
        rs.categories = _load_categories(root)
    elif part == "GeneralInfo":
        rs.info = _load_info(root)
    elif part == "Facts":
        rs.facts = _load_info(root)
    elif part == "TableViewPrefs":
        rs.tables = _load_tables(root)
    elif part == "SectionDefaults":
        rs.viewers = _load_viewers(root)
    elif part == "CPViewDbPredefined":
        rs.cpview = _load_cpview(root)


def load_dir(d: Path) -> Ruleset:
    """Load X.xml files, then merge X.user.xml files from the same folder on top."""
    base, user = Ruleset(), Ruleset()
    for part in PARTS:
        for target, fname in ((base, f"{part}.xml"), (user, f"{part}.user.xml")):
            p = d / fname
            if p.is_file():
                _load_part(target, part, _parse(p))
    return merge(base, user)


def _concat(a: Ruleset, b: Ruleset) -> Ruleset:
    """Combine two override sets exactly as written (no merging: replace/hidden flags must survive)."""
    from dataclasses import fields
    return Ruleset(**{f.name: list(getattr(a, f.name)) + list(getattr(b, f.name)) for f in fields(Ruleset)})


def load_overrides_dir(d: Path) -> Ruleset:
    """Load a folder of X.user.xml override files as written (for a profile kept as files)."""
    rs = Ruleset()
    for part in PARTS:
        p = d / f"{part}.user.xml"
        if p.is_file():
            one = Ruleset()
            _load_part(one, part, _parse(p))
            rs = _concat(rs, one)
    return rs


def load_files(files: dict[str, str]) -> Ruleset:
    """Load overrides from uploaded files ({filename: xml text}); X.xml and X.user.xml both accepted."""
    rs = Ruleset()
    for fname, text in files.items():
        stem = Path(fname).name.split(".")[0]
        if stem not in PARTS:
            raise ValueError(f"Unknown rule file {fname!r}; expected one of {', '.join(p + '.user.xml' for p in PARTS)}")
        try:
            root = ET.fromstring(text.lstrip("﻿"))
        except ET.ParseError as e:
            raise ValueError(f"{fname}: not valid XML ({e})") from None
        part = Ruleset()
        _load_part(part, stem, root)
        rs = _concat(rs, part)
    return rs


# ---------- merge ----------

def _merge_items(base: list[InfoItem], over: list[InfoItem]) -> list[InfoItem]:
    groups: dict[tuple[str, str], list[InfoItem]] = {}
    for i in over:
        groups.setdefault((i.tab, i.label), []).append(i)
    out, emitted = [], set()
    for i in base:
        key = (i.tab, i.label)
        if key in groups:
            if key not in emitted:
                out += groups[key]
                emitted.add(key)
            continue
        out.append(i)
    for key, items in groups.items():
        if key not in emitted:
            out += items
    return out


def _merge_keyed(base: list, over: list, key) -> list:
    replacements = {}
    for o in over:
        replacements[key(o)] = o
    out, emitted = [], set()
    for b in base:
        k = key(b)
        if k in replacements:
            if k not in emitted:
                out.append(replacements[k])
                emitted.add(k)
            continue
        out.append(b)
    for k, o in replacements.items():
        if k not in emitted:
            out.append(o)
    return out


def merge(base: Ruleset, over: Ruleset) -> Ruleset:
    cats = [Category(c.name, list(c.members), c.auto, exclude=list(c.exclude)) for c in base.categories]
    by_name = {c.name: c for c in cats}
    for o in over.categories:
        if o.hidden:
            if o.name in by_name:
                cats.remove(by_name.pop(o.name))
            continue
        if o.name in by_name:
            c = by_name[o.name]
            if o.replace:
                c.members = list(o.members)
            else:
                c.members += [m for m in o.members if m not in c.members]
            if o.auto is not None or o.replace:
                c.auto = o.auto
            c.exclude = list(o.exclude) if o.replace else c.exclude + [x for x in o.exclude if x not in c.exclude]
        else:
            c = Category(o.name, list(o.members), o.auto, exclude=list(o.exclude))
            cats.append(c)
            by_name[o.name] = c
    cpv = [CpvCategory(c.name, list(c.series)) for c in base.cpview]
    cpv_by = {c.name: c for c in cpv}
    for o in over.cpview:   # the profile's series come first: "first available alternative" wins
        if o.name in cpv_by:
            cpv_by[o.name].series = list(o.series) + [s for s in cpv_by[o.name].series if s not in o.series]
        else:
            c = CpvCategory(o.name, list(o.series))
            cpv.append(c)
            cpv_by[o.name] = c
    return Ruleset(
        cpview=cpv,
        categories=cats,
        info=_merge_items(base.info, over.info),
        tables=_merge_keyed(base.tables, over.tables, lambda t: t.section),
        viewers=_merge_keyed(base.viewers, over.viewers, lambda v: (v.section, v.regex)),
        facts=_merge_items(base.facts, over.facts),
    )


# ---------- dump ----------

def _tag_for(name: str, generic: str) -> tuple[str, dict]:
    if _TAG_OK.match(name):
        return name.replace(" ", "_"), {}
    return generic, {"name": name}


def _xml(root: ET.Element) -> str:
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def _t(b: bool) -> str:
    return "true" if b else "false"


def _dump_items(items: list[InfoItem]) -> ET.Element:
    root = ET.Element("tabs")
    tabs: dict[str, ET.Element] = {}
    for i in items:
        if i.tab not in tabs:
            tag, attrs = _tag_for(i.tab, "tab")
            tabs[i.tab] = ET.SubElement(root, tag, attrs)
        a = {"label": i.label, "section": i.section}
        if i.line is not None:
            a["line"] = str(i.line)
        a["regex"] = i.regex
        a["append"] = _t(i.append)
        if i.hidden:
            a["hidden"] = "true"   # cpinfo-viewer only; DiagnosticsView ignores it
        el = ET.SubElement(tabs[i.tab], "item", a)
        for c in i.conditions:
            ET.SubElement(el, "condition", {"type": c.type, "value": c.value, "text": c.text})
    return root


def dump_dir(rs: Ruleset, user: bool = False) -> dict[str, str]:
    """Return {filename: xml}; with user=True the names are X.user.xml. Empty parts are left out."""
    sfx = ".user.xml" if user else ".xml"
    out: dict[str, str] = {}
    if rs.categories:
        root = ET.Element("categories")
        for c in rs.categories:
            tag, attrs = _tag_for(c.name, "category")
            if c.auto is not None:
                attrs.update(auto_keywords=",".join(c.auto.keywords), auto_content=_t(c.auto.match_content),
                             auto_min_hits=str(c.auto.min_hits))
                if c.auto.words:
                    attrs["auto_words"] = ",".join(c.auto.words)
            if c.replace:
                attrs["replace"] = "true"
            if c.hidden:
                attrs["hidden"] = "true"
            el = ET.SubElement(root, tag, attrs)
            for m in c.members:
                a = {"name": m.name}
                if m.regex:
                    a["regex"] = "true"
                ET.SubElement(el, "section", a)
            for x in c.exclude:
                ET.SubElement(el, "exclude", {"name": x})
        out["Categories" + sfx] = _xml(root)
    if rs.info:
        out["GeneralInfo" + sfx] = _xml(_dump_items(rs.info))
    if rs.facts:
        out["Facts" + sfx] = _xml(_dump_items(rs.facts))
    if rs.tables:
        root = ET.Element("sections")
        for t in rs.tables:
            a = {"name": t.section}
            if t.clean_escapes:
                a["clean_escape_sequences"] = "true"
            el = ET.SubElement(root, "section", a)
            if t.regex:
                ET.SubElement(el, "regex", {"value": t.regex})
            if t.separators:
                seps = ET.SubElement(el, "separators")
                for s in t.separators:
                    ET.SubElement(seps, "item", {"value": s})
            if t.headers:
                hs = ET.SubElement(el, "headers")
                for h in t.headers:
                    ET.SubElement(hs, "item", {"value": h})
            if t.topic:
                ET.SubElement(el, "topic", {"value": t.topic})
        out["TableViewPrefs" + sfx] = _xml(root)
    if rs.viewers:
        root = ET.Element("sections")
        for v in rs.viewers:
            a = {"name": v.section, "dataViewer": v.viewer}
            if v.regex:
                a["regex"] = "true"
            ET.SubElement(root, "section", a)
        out["SectionDefaults" + sfx] = _xml(root)
    if rs.cpview:
        root = ET.Element("categories")
        for c in rs.cpview:
            el = ET.SubElement(root, "category", {"name": c.name})
            for s in c.series:
                a = {"name": s.name, "table": s.table, "axis_x": s.axis_x, "axis_y": s.axis_y}
                if s.identifier:
                    a["identifier"] = s.identifier
                a["type"] = s.type
                if s.color:
                    a.update(color_r=str(s.color[0]), color_g=str(s.color[1]), color_b=str(s.color[2]))
                ET.SubElement(el, "series", a)
        out["CPViewDbPredefined" + sfx] = _xml(root)
    return out
