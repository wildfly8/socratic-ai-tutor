"""Deterministic redaction of personal information (specs/005-safety FR-SAF-2, SAF-D5, SAF-D12).

The redacted text is what `001-tutoring` stores, so only the matched span (or the group a pattern names `pii`) is replaced
by its placeholder, and everything else stays the child's words. The rules apply in the order of `GuardPolicy.pii`.
Redaction is local and deterministic: it runs at the edge (`006-voice`) and again in the input guard, so a transcript
that reaches the store or a classifier carries no address, phone number, email, full name or school name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import partial

from .categories import PiiCategory
from .policy import GuardPolicy
from .rules_pii import PLACEHOLDER
from .text import unwidth

_MERGE = re.compile(r"(\[[a-z-]+\])(?: \1)+")


@dataclass(frozen=True)
class Redacted:
    text: str = field(repr=False)  # the child's words, with each personal-information span replaced by its placeholder
    counts: tuple[tuple[PiiCategory, int], ...]  # what was found, in the order of application; nothing about its content

    @property
    def redacted(self) -> bool:
        return bool(self.counts)


def redact(text: str, policy: GuardPolicy) -> Redacted:
    work = unwidth(text)
    counts: list[tuple[PiiCategory, int]] = []
    for category, rules in policy.pii:
        placeholder = PLACEHOLDER[category]
        found = 0
        for rule in rules:
            work, n = rule.regex.subn(partial(_replacement, placeholder=placeholder), work)
            found += n
        if found:
            counts.append((category, found))
    return Redacted(_MERGE.sub(r"\1", work), tuple(counts))


def _replacement(match: re.Match[str], placeholder: str) -> str:
    """The whole match, or only the group named `pii` when the pattern has one (the words around a name stay)."""
    if match.re.groupindex.get("pii") is None:
        return placeholder
    start, end = match.span("pii")
    return match.group(0)[: start - match.start()] + placeholder + match.group(0)[end - match.start():]
