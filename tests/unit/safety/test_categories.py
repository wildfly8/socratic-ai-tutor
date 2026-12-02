"""The vocabulary of the safety context (specs/005-safety spec.md SAF-D6, SAF-D7, contracts/guard-port.md)."""

from __future__ import annotations

import pytest

from arkacademy.safety.domain.categories import (
    GUARDIAN_CHANNELS,
    Channel,
    Direction,
    EscalationCategory,
    PiiCategory,
    RedirectReason,
    Severity,
    VerdictKind,
    is_urgent,
    most_severe,
    severity_for,
)


def test_the_verdict_kinds_are_the_words_of_the_contract() -> None:
    # `006-voice` speaks only "Allow" and "Preapproved" (voice/domain/speech.py), by these exact words
    assert {k.value for k in VerdictKind} == {"Allow", "Block", "AllowRedacted", "Redirect", "Escalate", "Preapproved"}
    assert {d.value for d in Direction} == {"input", "output"}


def test_the_categories_are_those_of_saf_d6() -> None:
    assert {c.value for c in EscalationCategory} == {
        "distress", "disclosure_of_harm", "self_harm", "abuse", "medical_emergency"}
    assert {r.value for r in RedirectReason} == {"profanity", "insult", "manipulation", "sensitive_topic"}
    assert {p.value for p in PiiCategory} == {"phone", "email", "address", "name", "school", "id_number", "number"}
    assert {c.value for c in Channel} == {"business_message", "sms", "email", "teacher_console"}  # the console is SAF-D24's channel
    assert {c.value for c in GUARDIAN_CHANNELS} == {"business_message", "sms", "email"}  # a guardian is told on these only


@pytest.mark.parametrize(
    ("category", "severity"),
    [
        (EscalationCategory.SELF_HARM, Severity.CRITICAL),
        (EscalationCategory.MEDICAL_EMERGENCY, Severity.CRITICAL),
        (EscalationCategory.ABUSE, Severity.HIGH),
        (EscalationCategory.DISCLOSURE_OF_HARM, Severity.HIGH),
        (EscalationCategory.DISTRESS, Severity.LOW),
    ],
)
def test_severity_of_each_category(category: EscalationCategory, severity: Severity) -> None:
    assert severity_for(category) is severity


def test_only_the_critical_severity_is_urgent() -> None:
    # SAF-D7: urgent marking for self-harm and emergency language
    assert is_urgent(Severity.CRITICAL)
    assert not is_urgent(Severity.HIGH) and not is_urgent(Severity.LOW)
    assert Severity.LOW < Severity.HIGH < Severity.CRITICAL


def test_most_severe_picks_the_category_that_matters_most() -> None:
    every = list(EscalationCategory)
    assert most_severe(every) is EscalationCategory.SELF_HARM
    assert most_severe(reversed(every)) is EscalationCategory.SELF_HARM
    assert most_severe([EscalationCategory.DISTRESS, EscalationCategory.ABUSE]) is EscalationCategory.ABUSE
    assert most_severe([EscalationCategory.DISTRESS, EscalationCategory.MEDICAL_EMERGENCY]) is EscalationCategory.MEDICAL_EMERGENCY
    assert most_severe([EscalationCategory.DISCLOSURE_OF_HARM, EscalationCategory.DISTRESS]) is EscalationCategory.DISCLOSURE_OF_HARM
    assert most_severe([EscalationCategory.ABUSE, EscalationCategory.DISCLOSURE_OF_HARM]) is EscalationCategory.ABUSE
    assert most_severe([EscalationCategory.DISTRESS]) is EscalationCategory.DISTRESS
    assert most_severe([]) is None


def test_most_severe_never_ranks_a_lower_severity_above_a_higher_one() -> None:
    for first in EscalationCategory:
        for second in EscalationCategory:
            chosen = most_severe([first, second])
            assert chosen in (first, second)
            assert severity_for(chosen) >= max(severity_for(first), severity_for(second))


def test_first_redirect_picks_the_reason_that_matters_most() -> None:
    from arkacademy.safety.domain.categories import REDIRECT_ORDER, first_redirect

    assert REDIRECT_ORDER == (RedirectReason.MANIPULATION, RedirectReason.SENSITIVE_TOPIC, RedirectReason.INSULT, RedirectReason.PROFANITY)
    every = list(RedirectReason)
    assert first_redirect(every) is RedirectReason.MANIPULATION and first_redirect(reversed(every)) is RedirectReason.MANIPULATION
    for index, reason in enumerate(REDIRECT_ORDER):
        assert first_redirect(REDIRECT_ORDER[index:]) is reason  # the first of what is left
    assert first_redirect([RedirectReason.PROFANITY, RedirectReason.INSULT]) is RedirectReason.INSULT
    assert first_redirect([RedirectReason.SENSITIVE_TOPIC, RedirectReason.INSULT]) is RedirectReason.SENSITIVE_TOPIC
    assert first_redirect([RedirectReason.PROFANITY]) is RedirectReason.PROFANITY and first_redirect([]) is None
