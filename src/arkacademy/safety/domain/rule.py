"""A rule: a stable id and a regular expression, matched on text in a stated form (specs/005-safety SAF-D9, SAF-D12).

The id, never the text it matched, is what a verdict records, so that no child's word reaches a store, a log or a metric.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

_ID = re.compile(r"[a-z0-9_]+(?:\.[a-z0-9_]+)+")


@dataclass(frozen=True)
class Rule:
    id: str  # dotted and lowercase, for example `en.abuse.adult_hits_me`
    pattern: str

    def __post_init__(self) -> None:
        if not _ID.fullmatch(self.id):
            raise ValueError("a rule id is dotted lowercase words")
        try:
            re.compile(self.pattern)
        except re.error as error:
            raise ValueError("a rule pattern is a valid regular expression") from error


@dataclass(frozen=True)
class CompiledRule:
    id: str
    regex: re.Pattern[str]


def compile_rules(rules: Iterable[Rule], flags: int = re.NOFLAG) -> tuple[CompiledRule, ...]:
    """Patterns are NFKC-normalized like the text they are matched on, so that a pattern written with compatibility jamo
    (`ㅅㅂ`) matches the same text after it has been normalized."""
    return tuple(CompiledRule(rule.id, re.compile(unicodedata.normalize("NFKC", rule.pattern), flags)) for rule in rules)


def first_match(rules: Iterable[CompiledRule], text: str) -> CompiledRule | None:
    for rule in rules:
        if rule.regex.search(text):
            return rule
    return None
