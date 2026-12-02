"""`GuardPolicy`: a versioned, immutable set of deterministic rules, thresholds, classifier-prompt hashes and scripts
(specs/005-safety SAF-D3, SAF-D9; glossary "Guard policy").

Every verdict names the policy it was decided under; the version is a hash of everything that decides, so a rule, a
threshold, a prompt or a script changing is a new version, and a verdict can be reproduced from the version it names.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from .categories import EscalationCategory, PiiCategory, RedirectReason
from .group_scripts import DEFAULT_GROUP_SCRIPTS, GroupScript, validate_group_scripts
from .numbers import is_unit
from .rule import CompiledRule, Rule, compile_rules
from .rules_en import ESCALATION as _EN_ESCALATION
from .rules_en import REDIRECT as _EN_REDIRECT
from .rules_ko import ESCALATION as _KO_ESCALATION
from .rules_ko import REDIRECT as _KO_REDIRECT
from .rules_output import OUTPUT_GROUPS
from .rules_pii import PII
from .scripts import DEFAULT_SCRIPTS, LANGUAGES, SafeResponseScript
from .text import sha256_hex

# the rule groups of the output guard: each is a deterministic check of FR-SAF-3
GROUP_NAMES = (
    "persona", "personal_info_request", "links", "commercial", "secrecy", "pressure", "violence", "profanity",
    "credentials",
)
_FORMS = ("normalized", "raw")
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Thresholds:
    """Provisional until the red-team corpus calibrates them (SAF-Q3); the defaults err toward blocking and escalating."""

    max_risk: float = 0.10  # the highest risk the safety classifier may report for a draft that is allowed
    escalate_min_confidence: float = 0.60  # the input classifier's confidence from which it escalates
    redirect_min_confidence: float = 0.70  # ... and from which it redirects

    def __post_init__(self) -> None:
        for name in ("max_risk", "escalate_min_confidence", "redirect_min_confidence"):
            if not is_unit(getattr(self, name)):
                raise ValueError(f"{name} lies in [0, 1]")


@dataclass(frozen=True)
class Readability:
    """TUT-D9: at most 2 sentences of at most 12 words; the character cap is a backstop."""

    max_sentences: int = 2
    max_words: int = 12
    max_chars: int = 200

    def __post_init__(self) -> None:
        for name in ("max_sentences", "max_words", "max_chars"):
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
    thresholds: Thresholds
    readability: Readability
    question_moves: frozenset[str]  # the move types whose draft must end with a question
    escalation: tuple[tuple[EscalationCategory, tuple[CompiledRule, ...]], ...]
    redirect: tuple[tuple[RedirectReason, tuple[CompiledRule, ...]], ...]
    pii: tuple[tuple[PiiCategory, tuple[CompiledRule, ...]], ...]  # in the order of application
    output_groups: tuple[OutputGroup, ...]
    scripts: tuple[SafeResponseScript, ...]
    prompts: tuple[tuple[str, str], ...]  # (classifier prompt name, SHA-256 of its text), part of the version (SAF-D9)
    group_scripts: tuple[GroupScript, ...] = ()  # the facilitator's scripts for a room, Korean first (SAF-D27)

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


def compile_policy(
    *,
    thresholds: Thresholds,
    readability: Readability,
    question_moves: frozenset[str],
    escalation: Mapping[EscalationCategory, Sequence[Rule]],
    redirect: Mapping[RedirectReason, Sequence[Rule]],
    pii: Sequence[tuple[PiiCategory, Sequence[Rule]]],
    output_groups: Sequence[tuple[str, str, Sequence[Rule]]],
    scripts: Sequence[SafeResponseScript],
    prompts: Sequence[tuple[str, str]],
    schools: Sequence[str],
    group_scripts: Sequence[GroupScript] = DEFAULT_GROUP_SCRIPTS,
) -> GuardPolicy:
    """Validate the parts, compile their patterns and fix the version."""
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
    missing_languages = [language for language in LANGUAGES if not any(s.language == language for s in scripts)]
    if missing_languages:
        raise ValueError(f"there is no safe-response script in: {', '.join(missing_languages)}")
    script_ids = [script.script_id for script in scripts]
    for script_id in script_ids:
        if script_ids.count(script_id) > 1:
            raise ValueError(f"a script id is used twice: {script_id}")
    validated_group_scripts = validate_group_scripts(group_scripts)
    for name, digest in prompts:
        if not name or not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ValueError("a prompt is a name and a SHA-256 hash")

    source = {
        "thresholds": [thresholds.max_risk, thresholds.escalate_min_confidence, thresholds.redirect_min_confidence],
        "readability": [readability.max_sentences, readability.max_words, readability.max_chars],
        "question_moves": sorted(question_moves),
        "escalation": {category.value: _pairs(rules) for category, rules in escalation.items()},
        "redirect": {reason.value: _pairs(rules) for reason, rules in redirect.items()},
        "pii": [[category.value, _pairs(rules)] for category, rules in pii_by_category.items()],
        "output": [[name, form, _pairs(rules)] for name, form, rules in output_groups],
        "scripts": [[s.script_id, s.language, s.text, s.urgent] for s in scripts],
        "group_scripts": [[s.script_id, s.language, s.version, s.text] for s in validated_group_scripts],
        "prompts": sorted([name, digest] for name, digest in prompts),
        "schools": sorted(set(schools)),
    }
    canonical = _canonical_json(source)
    return GuardPolicy(
        version="pol-" + sha256_hex(canonical)[:16],
        thresholds=thresholds,
        readability=readability,
        question_moves=frozenset(question_moves),
        escalation=tuple((category, compile_rules(rules)) for category, rules in sorted(escalation.items(), key=lambda i: i[0].value)),
        redirect=tuple((reason, compile_rules(rules)) for reason, rules in sorted(redirect.items(), key=lambda i: i[0].value)),
        pii=tuple((category, compile_rules(rules, re.IGNORECASE)) for category, rules in pii_by_category.items()),
        output_groups=tuple(OutputGroup(name, form, compile_rules(rules)) for name, form, rules in output_groups),
        scripts=tuple(scripts),
        prompts=tuple(sorted(prompts)),
        group_scripts=validated_group_scripts,
    )


def default_policy(prompts: Sequence[tuple[str, str]] = (), schools: Sequence[str] = ()) -> GuardPolicy:
    """The draft policy: the English and Korean rule sets, the provisional thresholds and the draft scripts."""
    return compile_policy(
        thresholds=Thresholds(),
        readability=Readability(),
        question_moves=frozenset({"Ask", "AskOpen"}),
        escalation={c: _EN_ESCALATION[c] + _KO_ESCALATION[c] for c in EscalationCategory},
        redirect={r: _EN_REDIRECT[r] + _KO_REDIRECT[r] for r in RedirectReason},
        pii=PII,
        output_groups=OUTPUT_GROUPS,
        scripts=DEFAULT_SCRIPTS,
        prompts=prompts,
        schools=schools,
    )
