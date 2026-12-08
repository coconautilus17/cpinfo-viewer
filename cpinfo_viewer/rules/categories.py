"""Resolve a category to section ids: manual matchers (tolerant) plus optional auto pickers, minus exclusions.

Auto pickers: `keywords` match anywhere in a section's name/path; `words` match whole words only (a word is
bounded by anything that is not a letter or digit, so "sic" does not pick "basic_types.xsd").
Exclusions (section names) remove what the auto pickers found; sections added by hand always stay."""
from __future__ import annotations

import re
from collections import Counter

from ..index import IndexDB, SearchNotReady
from .matching import NameIndex
from .model import Category


def name_index(idx: IndexDB) -> NameIndex:
    ni = getattr(idx, "_name_index", None)
    if ni is None:
        ni = NameIndex(s.name for s in idx.sections())
        idx._name_index = ni
    return ni


VS_PREFIX = re.compile(r"^\[VS \d+ [^\]]*\] |^/vs/\d+(?=/)")


def base_name(name: str) -> str:
    """A VS part's section name without its part prefix ("[VS 4 vs-b] netstat -nap" -> "netstat -nap",
    "/vs/4/opt/x.elg" -> "/opt/x.elg"), so it joins the categories its unprefixed name is in."""
    return VS_PREFIX.sub("", name, count=1)


def _base_index(idx: IndexDB) -> tuple[NameIndex, dict[str, list[int]]]:
    """Category matching by base names: a NameIndex over them, and the section ids for each."""
    cached = getattr(idx, "_base_name_index", None)
    if cached is None:
        by_name: dict[str, list[int]] = {}
        for s in idx.sections():
            by_name.setdefault(base_name(s.name), []).append(s.id)
        cached = (NameIndex(by_name), by_name)
        idx._base_name_index = cached
    return cached


def _word_rx(word: str) -> re.Pattern:
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])", re.I)


def _manual(cat: Category, idx: IndexDB) -> dict[int, str]:
    ni, by_name = _base_index(idx)
    why: dict[int, str] = {}
    for m in cat.members:
        matched, how = ni.match(m.name, m.regex)
        for n in matched:
            for sid in by_name.get(n, []):
                why.setdefault(sid, f"{how}: {m.name}" if how != "exact" else "by hand")
    return why


def _auto(cat: Category, idx: IndexDB) -> dict[int, str]:
    why: dict[int, str] = {}
    a = cat.auto
    if not a:
        return why
    kws = [k.lower() for k in a.keywords if k.strip()]
    words = [(w, _word_rx(w)) for w in (x.strip() for x in a.words) if w]
    for s in idx.sections():
        low = s.name.lower()
        hit = next((f"word: {w}" for w, rx in words if rx.search(s.name)), None) or \
            next((f"name: {k}" for k in kws if k in low), None)
        if hit:
            why.setdefault(s.id, hit)
    if a.match_content and (kws or words):
        counts: Counter[int] = Counter()
        try:
            for w, _rx in words:
                for h in idx.search(w, mode="word", limit=1_000_000):
                    counts[h.section_id] += 1
            for k in kws:
                for h in idx.search(k, mode="contains", limit=1_000_000):
                    counts[h.section_id] += 1
        except SearchNotReady:
            counts.clear()   # content matches appear once the search index is built
        for sid, n in counts.items():
            if n >= a.min_hits:
                why.setdefault(sid, f"content: {n} hits")
    return why


def _split(cat: Category, idx: IndexDB) -> tuple[dict[int, str], dict[int, str]]:
    manual, auto = _manual(cat, idx), _auto(cat, idx)
    ex = set(cat.exclude)
    why = dict(manual)
    excluded: dict[int, str] = {}
    for sid, reason in auto.items():
        if sid in why:
            continue
        if idx.sections()[sid].name in ex:
            excluded[sid] = reason
        else:
            why[sid] = reason
    return why, excluded


def explain(cat: Category, idx: IndexDB) -> dict[int, str]:
    """{section id: why it is in the category} (hand picks first, then the auto pickers, minus exclusions)."""
    return _split(cat, idx)[0]


def excluded(cat: Category, idx: IndexDB) -> dict[int, str]:
    """{section id: what the auto pickers matched it by} for sections removed by the category's exclusions."""
    return dict(sorted(_split(cat, idx)[1].items()))


def resolve(cat: Category, idx: IndexDB) -> list[int]:
    return sorted(explain(cat, idx))
