"""Deterministic redaction of personal information (specs/005-safety FR-SAF-2, SAF-D5, SAF-D32, GS-SAFE-02, GS-SAFE-09).

The redacted text is what `001-tutoring` stores, so only the matched span (or the group a pattern names `pii`) is replaced
by its placeholder, and everything else stays the learner's words. The rules apply in the order of `GuardPolicy.pii`; a
candidate payment-card number is replaced only if its digits pass the Luhn rule. School names are redacted for a minor only,
and a missing audience is read as `minor`, the stricter (SAF-D32). Redaction is local and deterministic: it runs at the edge
(`006-voice`) and again in the input guard, so a transcript that reaches the store or a classifier carries no address, phone
number, email, identification or card number, read-out password or code, full name or (for a minor) school name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .categories import Audience, PiiCategory, effective_audience
from .numbers import passes_luhn
from .policy import GuardPolicy
from .rule import CompiledRule
from .rules_pii import PLACEHOLDER
from .text import unwidth

_MERGE = re.compile(r"(\[[a-z-]+\])(?: \1)+")


@dataclass(frozen=True)
class Redacted:
    text: str = field(repr=False)  # the learner's words, with each personal-information span replaced by its placeholder
    counts: tuple[tuple[PiiCategory, int], ...]  # what was found, in the order of application; nothing about its content

    @property
    def redacted(self) -> bool:
        return bool(self.counts)


def redact(text: str, policy: GuardPolicy, audience: Audience | None = None) -> Redacted:
    wanted = effective_audience(audience)
    work = unwidth(text)
    counts: list[tuple[PiiCategory, int]] = []
    for category, rules in policy.pii:
        if category is PiiCategory.SCHOOL and wanted is not Audience.MINOR:
            continue  # an adult's school is no one's concern here (FR-SAF-2: high-school names for minors)
        found = 0
        for rule in rules:
            work, n = _apply(rule, work, category)
            found += n
        if found:
            counts.append((category, found))
    return Redacted(_MERGE.sub(r"\1", work), tuple(counts))


def _apply(rule: CompiledRule, work: str, category: PiiCategory) -> tuple[str, int]:
    """Replace what the rule matches, and count only what was replaced: a card candidate that fails the Luhn rule stays."""
    placeholder = PLACEHOLDER[category]
    replaced = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal replaced
        if category is PiiCategory.CARD and not passes_luhn(match.group(0)):
            return match.group(0)
        replaced += 1
        return _replacement(match, placeholder)

    return rule.regex.sub(replace, work), replaced


def _replacement(match: re.Match[str], placeholder: str) -> str:
    """The whole match, or only the group named `pii` when the pattern has one (the words around a name stay)."""
    if match.re.groupindex.get("pii") is None:
        return placeholder
    start, end = match.span("pii")
    return match.group(0)[: start - match.start()] + placeholder + match.group(0)[end - match.start():]
