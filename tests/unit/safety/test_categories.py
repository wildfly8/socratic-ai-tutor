"""The vocabulary of the safety context (specs/005-safety spec.md SAF-D6, SAF-D7, contracts/guard-port.md)."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.safety.domain.categories import (
    Audience,
    CategoryClass,
    Channel,
    Direction,
    EscalationCategory,
    PiiCategory,
    RecipientKind,
    RedirectReason,
    Severity,
    VerdictKind,
    class_of,
    effective_audience,
    is_urgent,
    most_severe,
    recipient_kind_for,
    severity_for,
)


def test_the_verdict_kinds_are_the_words_of_the_contract() -> None:
    # `006-voice` speaks only "Allow" and "Preapproved" (voice/domain/speech.py), by these exact words
    assert {k.value for k in VerdictKind} == {"Allow", "Block", "AllowRedacted", "Redirect", "Escalate", "Preapproved"}
    assert {d.value for d in Direction} == {"input", "output"}


def test_the_categories_are_those_of_saf_d6() -> None:
    assert {c.value for c in EscalationCategory} == {
        "distress", "disclosure_of_harm", "self_harm", "abuse", "medical_emergency"}
    # SAF-D6 and SAF-D36: profanity and insults are no input categories for older learners
    assert {r.value for r in RedirectReason} == {"manipulation", "sensitive_topic"}
    # SAF-D5: payment-card numbers and a read-out password, PIN or access code join the others (GS-SAFE-09)
    assert {p.value for p in PiiCategory} == {
        "phone", "email", "address", "name", "school", "id_number", "number", "card", "secret"}
    assert {c.value for c in Channel} == {"sms", "email"}  # the Korean business message is withdrawn (SAF-D7)


def test_the_audience_is_minor_or_adult_and_a_missing_one_is_minor() -> None:
    assert {a.value for a in Audience} == {"minor", "adult"}
    assert effective_audience(None) is Audience.MINOR  # SAF-D32: a missing fact is read in the protective direction
    assert effective_audience(Audience.MINOR) is Audience.MINOR
    assert effective_audience(Audience.ADULT) is Audience.ADULT


def test_the_recipient_follows_the_audience() -> None:
    # SAF-D35: the guardian of a minor; support, by default, for an adult; nobody else
    assert {k.value for k in RecipientKind} == {"guardian", "support"}
    assert recipient_kind_for(Audience.MINOR) is RecipientKind.GUARDIAN
    assert recipient_kind_for(Audience.ADULT) is RecipientKind.SUPPORT


@pytest.mark.parametrize(
    ("category", "klass"),
    [
        (EscalationCategory.SELF_HARM, CategoryClass.SELF_HARM),
        (EscalationCategory.MEDICAL_EMERGENCY, CategoryClass.EMERGENCY),
        (EscalationCategory.ABUSE, CategoryClass.HARM),
        (EscalationCategory.DISCLOSURE_OF_HARM, CategoryClass.HARM),
        (EscalationCategory.DISTRESS, CategoryClass.DISTRESS),
        (None, CategoryClass.GENERAL),
    ],
)
def test_the_category_class_keys_the_safe_response_catalogue(category: EscalationCategory | None, klass: CategoryClass) -> None:
    assert class_of(category) is klass
    assert {c.value for c in CategoryClass} == {"self_harm", "emergency", "harm", "distress", "general"}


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
    from socratic_ai_tutor.safety.domain.categories import REDIRECT_ORDER, first_redirect

    assert REDIRECT_ORDER == (RedirectReason.MANIPULATION, RedirectReason.SENSITIVE_TOPIC)
    every = list(RedirectReason)
    assert first_redirect(every) is RedirectReason.MANIPULATION and first_redirect(reversed(every)) is RedirectReason.MANIPULATION
    for index, reason in enumerate(REDIRECT_ORDER):
        assert first_redirect(REDIRECT_ORDER[index:]) is reason  # the first of what is left
    assert first_redirect([RedirectReason.SENSITIVE_TOPIC]) is RedirectReason.SENSITIVE_TOPIC and first_redirect([]) is None
