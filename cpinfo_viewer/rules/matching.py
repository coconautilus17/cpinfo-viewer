"""Tolerant section-name matching for exact-name rules.

DiagnosticsView rules name sections exactly, and some names drifted between versions or carry typos
("Comptability Pkgs files", "CPWD (Watch Dog) informaton", "ipsctl" vs "ipsctl -a"). An exact match
always wins; only when a rule matches nothing do the fallbacks apply, in this order:
case/spacing-insensitive, command plus extra arguments, then a near-identical spelling.
"""
from __future__ import annotations

import difflib
from functools import lru_cache

from .model import pyre

TYPO_MIN_RATIO = 0.92
TYPO_MIN_LEN = 12


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


class NameIndex:
    def __init__(self, names):
        self.names = list(dict.fromkeys(names))
        self.exact = set(self.names)
        self.by_norm: dict[str, list[str]] = {}
        for n in self.names:
            self.by_norm.setdefault(_norm(n), []).append(n)

    @lru_cache(maxsize=4096)
    def match(self, rule: str, regex: bool = False) -> tuple[frozenset | set, str | None]:
        if regex:
            rx = pyre(rule)
            return {n for n in self.names if rx.search(n)}, "regex"
        if rule in self.exact:
            return {rule}, "exact"
        key = _norm(rule)
        if key in self.by_norm:
            return set(self.by_norm[key]), "case"
        if key and "(" not in key and len(key) >= 3:
            pref = {n for nk, ns in self.by_norm.items() if nk.startswith(key + " ") for n in ns}
            if pref:
                return pref, "prefix"
        if len(key) >= TYPO_MIN_LEN:
            best, score = None, 0.0
            for nk in self.by_norm:
                if abs(len(nk) - len(key)) > 2:
                    continue
                r = difflib.SequenceMatcher(None, key, nk).ratio()
                if r > score:
                    best, score = nk, r
            if best is not None and score >= TYPO_MIN_RATIO:
                return set(self.by_norm[best]), "typo"
        return set(), None
