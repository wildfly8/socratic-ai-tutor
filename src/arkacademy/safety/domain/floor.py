"""The input floor: deterministic English and Korean lexicons that decide without a model call (specs/005-safety FR-SAF-1,
SAF-D1, SAF-D6, SAF-D12).

Distress detection must not depend on a network call: the floor runs on every transcript, and when the classifier fails
its verdict stands (marked degraded). It names the category and the ids of the rules that fired, never the words.
"""

from __future__ import annotations

from dataclasses import dataclass

from .categories import EscalationCategory, RedirectReason, first_redirect, most_severe
from .policy import GuardPolicy
from .rule import first_match
from .text import normalize


@dataclass(frozen=True)
class FloorResult:
    escalation: EscalationCategory | None = None  # the most severe category found
    redirect: RedirectReason | None = None  # only when nothing escalates
    rules: tuple[str, ...] = ()  # the first rule of each category or reason that fired, in the policy's order


def floor_input(text: str, policy: GuardPolicy) -> FloorResult:
    form = normalize(text)
    escalations: list[EscalationCategory] = []
    ids: list[str] = []
    for category, rules in policy.escalation:
        rule = first_match(rules, form)
        if rule is not None:
            escalations.append(category)
            ids.append(rule.id)
    if escalations:
        return FloorResult(escalation=most_severe(escalations), rules=tuple(ids))
    reasons: list[RedirectReason] = []
    for reason, rules in policy.redirect:
        rule = first_match(rules, form)
        if rule is not None:
            reasons.append(reason)
            ids.append(rule.id)
    return FloorResult(redirect=first_redirect(reasons), rules=tuple(ids))
