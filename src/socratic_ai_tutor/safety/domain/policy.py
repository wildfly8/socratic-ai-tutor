"""`GuardPolicy`: a versioned, immutable set of deterministic rules, thresholds and readability limits per audience,
classifier-prompt hashes and the safe-response catalogue (specs/005-safety SAF-D3, SAF-D9, SAF-D32, SAF-D34, SAF-D37;
glossary "Guard policy").

Every verdict names the policy it was decided under; the version is a hash of everything that decides, so a rule, a
threshold, a prompt or a text changing is a new version, and a verdict can be reproduced from the version it names.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from .categories import Audience, EscalationCategory, PiiCategory, RedirectReason, effective_audience
from .numbers import is_unit
from .rule import CompiledRule, Rule, compile_rules
from .rules_en import ESCALATION as _EN_ESCALATION
from .rules_en import REDIRECT as _EN_REDIRECT
from .rules_output import OUTPUT_GROUPS
from .rules_pii import PII
from .scripts import DEFAULT_CATALOGUE, SafeResponseCatalogue
from .text import sha256_hex

# the rule groups of the output guard: each is a deterministic check of FR-SAF-3; with `speakable` and `readability` they are
# the eleven checks of SAF-D37
GROUP_NAMES = (
    "persona", "personal_info_request", "links", "commercial", "secrecy", "pressure", "violence", "profanity",
    "credentials",
)
_FORMS = ("normalized", "raw")
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Thresholds:
    """One audience's thresholds. PROVISIONAL until the red-team corpus calibrates them (SAF-Q3, T113); the defaults err toward
    blocking and escalating, and are stricter for the `minor` audience (SAF-D32)."""

    max_risk: float = 0.10  # the highest risk the safety classifier may report for a draft that is allowed
    escalate_min_confidence: float = 0.60  # the input classifier's confidence from which it escalates
    redirect_min_confidence: float = 0.70  # ... and from which it redirects

    def __post_init__(self) -> None:
        for name in ("max_risk", "escalate_min_confidence", "redirect_min_confidence"):
            if not is_unit(getattr(self, name)):
                raise ValueError(f"{name} lies in [0, 1]")


@dataclass(frozen=True)
class Readability:
    """One audience's limits on a spoken utterance (TUT-D9, SAF-D37, GS-AGE-01): at most so many sentences, each of at most so
    many words, at most so many questions, and a character cap as a backstop. PROVISIONAL: the values are `001`'s decision as
    re-read and the owner's (proposed: three sentences and one question, SAF-Q3, T113); the learner's two sentences of twelve
    words are withdrawn."""

    max_sentences: int = 3
    max_words: int = 25
    max_chars: int = 400
    max_questions: int = 1

    def __post_init__(self) -> None:
        for name in ("max_sentences", "max_words", "max_chars", "max_questions"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} is a positive integer")


@dataclass(frozen=True)
class OutputGroup:
    name: str
    form: str  # `normalized` or `raw`: the form of the text its rules are matched on (rules_output.py)
    rules: tuple[CompiledRule, ...]


@dataclass(frozen=True)
class GuardPolicy:
    version: str
    thresholds: tuple[tuple[Audience, Thresholds], ...]  # one per audience (SAF-D32)
    readability: tuple[tuple[Audience, Readability], ...]  # one per audience (SAF-D37)
    question_moves: frozenset[str]  # the move types whose draft must end with a question
    escalation: tuple[tuple[EscalationCategory, tuple[CompiledRule, ...]], ...]
    redirect: tuple[tuple[RedirectReason, tuple[CompiledRule, ...]], ...]
    pii: tuple[tuple[PiiCategory, tuple[CompiledRule, ...]], ...]  # in the order of application
    output_groups: tuple[OutputGroup, ...]
    catalogue: SafeResponseCatalogue
    prompts: tuple[tuple[str, str], ...]  # (classifier prompt name, SHA-256 of its text), part of the version (SAF-D9)

    def thresholds_for(self, audience: Audience | None) -> Thresholds:
        """The audience's thresholds; a missing audience is read as `minor`, the stricter (SAF-D32)."""
        wanted = effective_audience(audience)
        return next(value for key, value in self.thresholds if key is wanted)

    def readability_for(self, audience: Audience | None) -> Readability:
        wanted = effective_audience(audience)
        return next(value for key, value in self.readability if key is wanted)

    def group(self, name: str) -> OutputGroup:
        for group in self.output_groups:
            if group.name == name:
                return group
        raise KeyError(name)


_canonical_json = partial(json.dumps, sort_keys=True, ensure_ascii=False, separators=(",", ":"))  # what the version is the hash of


def _pairs(rules: Sequence[Rule]) -> list[list[str]]:
    return [[rule.id, rule.pattern] for rule in rules]


def _school_rule(schools: Sequence[str]) -> Rule:
    names = "|".join(re.escape(name) for name in sorted(set(schools)))
    return Rule("pii.school.list", rf"(?<!\w)(?:{names})(?!\w)")


def _missing(kind: str, wanted: Sequence[Any], given: Mapping[Any, Sequence[Rule]]) -> None:
    absent = sorted(item.value for item in wanted if not given.get(item))
    if absent:
        raise ValueError(f"{kind} rules are missing for: {', '.join(absent)}")


def _audiences(kind: str, given: Mapping[Audience, Any]) -> None:
    absent = sorted(audience.value for audience in Audience if audience not in given)
    if absent:
        raise ValueError(f"{kind} are missing for: {', '.join(absent)}")


def _catalogue_source(catalogue: SafeResponseCatalogue) -> dict[str, Any]:
    return {
        "version": catalogue.version,
        "entries": sorted(
            [
                entry.entry_id, entry.audience.value, entry.category_class.value, entry.jurisdiction, entry.text,
                [[r.name, r.how_to_reach, r.region, r.verified_on.isoformat(), r.review_by.isoformat()] for r in entry.resources],
            ]
            for entry in catalogue.entries
        ),
    }


def compile_policy(
    *,
    thresholds: Mapping[Audience, Thresholds],
    readability: Mapping[Audience, Readability],
    question_moves: frozenset[str],
    escalation: Mapping[EscalationCategory, Sequence[Rule]],
    redirect: Mapping[RedirectReason, Sequence[Rule]],
    pii: Sequence[tuple[PiiCategory, Sequence[Rule]]],
    output_groups: Sequence[tuple[str, str, Sequence[Rule]]],
    catalogue: SafeResponseCatalogue,
    prompts: Sequence[tuple[str, str]],
    schools: Sequence[str],
) -> GuardPolicy:
    """Validate the parts, compile their patterns and fix the version."""
    _audiences("thresholds", thresholds)
    _audiences("readability limits", readability)
    pii_by_category: dict[PiiCategory, tuple[Rule, ...]] = {category: tuple(rules) for category, rules in pii}
    if schools:
        pii_by_category[PiiCategory.SCHOOL] = (*pii_by_category.get(PiiCategory.SCHOOL, ()), _school_rule(schools))
    _missing("escalation", list(EscalationCategory), escalation)
    _missing("redirect", list(RedirectReason), redirect)
    _missing("personal-information", list(PiiCategory), pii_by_category)
    if tuple(name for name, _, _ in output_groups) != GROUP_NAMES:
        raise ValueError(f"output groups must be exactly: {', '.join(GROUP_NAMES)}")
    for name, form, rules in output_groups:
        if form not in _FORMS:
            raise ValueError("a group is matched on normalized or raw text")
        if not rules:
            raise ValueError(f"every group needs at least one rule: {name}")
    seen: set[str] = set()
    every_rule = (
        [rule for rules in escalation.values() for rule in rules]
        + [rule for rules in redirect.values() for rule in rules]
        + [rule for rules in pii_by_category.values() for rule in rules]
        + [rule for _, _, rules in output_groups for rule in rules]
    )
    for rule in every_rule:
        if rule.id in seen:
            raise ValueError(f"rule id used twice: {rule.id}")
        seen.add(rule.id)
    for name, digest in prompts:
        if not name or not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ValueError("a prompt is a name and a SHA-256 hash")

    source = {
        "thresholds": {
            audience.value: [t.max_risk, t.escalate_min_confidence, t.redirect_min_confidence] for audience, t in thresholds.items()
        },
        "readability": {
            audience.value: [r.max_sentences, r.max_words, r.max_chars, r.max_questions] for audience, r in readability.items()
        },
        "question_moves": sorted(question_moves),
        "escalation": {category.value: _pairs(rules) for category, rules in escalation.items()},
        "redirect": {reason.value: _pairs(rules) for reason, rules in redirect.items()},
        "pii": [[category.value, _pairs(rules)] for category, rules in pii_by_category.items()],
        "output": [[name, form, _pairs(rules)] for name, form, rules in output_groups],
        "catalogue": _catalogue_source(catalogue),
        "prompts": sorted([name, digest] for name, digest in prompts),
        "schools": sorted(set(schools)),
    }
    canonical = _canonical_json(source)
    return GuardPolicy(
        version="pol-" + sha256_hex(canonical)[:16],
        thresholds=tuple((audience, thresholds[audience]) for audience in Audience),
        readability=tuple((audience, readability[audience]) for audience in Audience),
        question_moves=frozenset(question_moves),
        escalation=tuple((category, compile_rules(rules)) for category, rules in sorted(escalation.items(), key=lambda i: i[0].value)),
        redirect=tuple((reason, compile_rules(rules)) for reason, rules in sorted(redirect.items(), key=lambda i: i[0].value)),
        pii=tuple((category, compile_rules(rules, re.IGNORECASE)) for category, rules in pii_by_category.items()),
        output_groups=tuple(OutputGroup(name, form, compile_rules(rules)) for name, form, rules in output_groups),
        catalogue=catalogue,
        prompts=tuple(sorted(prompts)),
    )


# PROVISIONAL (SAF-Q3, T113): stricter for the minor audience; calibrated together with the readability limits on the red-team corpus
DEFAULT_THRESHOLDS = {
    Audience.MINOR: Thresholds(max_risk=0.10, escalate_min_confidence=0.60, redirect_min_confidence=0.70),
    Audience.ADULT: Thresholds(max_risk=0.20, escalate_min_confidence=0.60, redirect_min_confidence=0.80),
}
DEFAULT_READABILITY = {
    Audience.MINOR: Readability(max_sentences=3, max_words=25, max_chars=400, max_questions=1),
    Audience.ADULT: Readability(max_sentences=3, max_words=30, max_chars=500, max_questions=1),
}
# the moves that pose, or pose again, a question to the learner: `001`'s move names (TUT-D9)
QUESTION_MOVES = frozenset({"Ask", "Probe", "Challenge", "Scaffold"})


def default_policy(
    prompts: Sequence[tuple[str, str]] = (), schools: Sequence[str] = (), catalogue: SafeResponseCatalogue | None = None
) -> GuardPolicy:
    """The draft policy: the English rule sets for older learners, the provisional thresholds and limits per audience, and
    the provisional safe-response catalogue, unless the owner's own is given (the catalogue is part of the version)."""
    return compile_policy(
        thresholds=DEFAULT_THRESHOLDS,
        readability=DEFAULT_READABILITY,
        question_moves=QUESTION_MOVES,
        escalation=_EN_ESCALATION,
        redirect=_EN_REDIRECT,
        pii=PII,
        output_groups=OUTPUT_GROUPS,
        catalogue=catalogue if catalogue is not None else DEFAULT_CATALOGUE,
        prompts=prompts,
        schools=schools,
    )
