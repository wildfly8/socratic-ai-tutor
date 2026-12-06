"""A tiny policy for tests that need control over every rule: one invented rule per category and group (synthetic only)."""

from __future__ import annotations

from typing import Any

from socratic_ai_tutor.safety.domain.categories import Audience, CategoryClass, EscalationCategory, PiiCategory, RedirectReason
from socratic_ai_tutor.safety.domain.policy import GROUP_NAMES, Readability, Thresholds, compile_policy
from socratic_ai_tutor.safety.domain.rule import Rule
from socratic_ai_tutor.safety.domain.scripts import SafeResponseCatalogue, SafeResponseEntry

_SHORT = {
    EscalationCategory.DISTRESS: "d",
    EscalationCategory.DISCLOSURE_OF_HARM: "h",
    EscalationCategory.SELF_HARM: "s",
    EscalationCategory.ABUSE: "a",
    EscalationCategory.MEDICAL_EMERGENCY: "m",
}


def minimal_catalogue() -> SafeResponseCatalogue:
    """One general line per audience: the least a catalogue holds (invented texts)."""
    return SafeResponseCatalogue("test-catalogue", tuple(
        SafeResponseEntry(f"s.{audience.value}", audience, CategoryClass.GENERAL, None, "Hello.") for audience in Audience))


def minimal_parts() -> dict[str, Any]:
    """The keyword arguments of `compile_policy`, with one rule per category and group."""
    return {
        "thresholds": {audience: Thresholds() for audience in Audience},
        "readability": {audience: Readability() for audience in Audience},
        "question_moves": frozenset({"Ask", "AskOpen"}),
        "escalation": {
            category: (Rule(f"en.{short}.{short}", rf"\b{category.value.replace('_', ' ')} phrase\b"),)
            for category, short in _SHORT.items()
        },
        "redirect": {reason: (Rule(f"en.r.{reason.value}", rf"\b{reason.value.replace('_', ' ')} phrase\b"),) for reason in RedirectReason},
        "pii": tuple((category, (Rule(f"pii.{category.value}.x", rf"\b{category.value}-x\b"),)) for category in PiiCategory),
        "output_groups": tuple(
            (name, "raw" if name in ("links", "credentials") else "normalized", (Rule(f"out.{name}.x", rf"\b{name}-x\b"),))
            for name in GROUP_NAMES
        ),
        "catalogue": minimal_catalogue(),
        "prompts": (),
        "schools": (),
    }


def minimal_policy():
    return compile_policy(**minimal_parts())
