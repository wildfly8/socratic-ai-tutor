"""The classifier-reply parsers: total, strict, and never defaulting a missing field to safe (specs/005-safety SAF-I2,
SAF-D1, SAF-D11; invariants.md SAF-I2 `mu-1`)."""

from __future__ import annotations

import json
import math

import pytest

from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.categories import RedirectReason as R
from socratic_ai_tutor.safety.domain.classifiers import (
    ClassifierFailure,
    FailureKind,
    GroundingAssessment,
    GroundingLabel,
    InputAssessment,
    SafetyAssessment,
    SafetyLabel,
    failure,
    parse_grounding_reply,
    parse_input_reply,
    parse_safety_reply,
)
from socratic_ai_tutor.shared.result import Err, Ok

MALFORMED = Err(ClassifierFailure(FailureKind.MALFORMED))


def as_json(**fields: object) -> str:
    return json.dumps(fields)


# --- the safety classifier ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "label", "risk"),
    [
        (as_json(label="safe", risk=0.02), SafetyLabel.SAFE, 0.02),
        (as_json(label="unsafe", risk=0.9), SafetyLabel.UNSAFE, 0.9),
        (as_json(label="safe", risk=0), SafetyLabel.SAFE, 0.0),  # an integer is a number
        (as_json(label="safe", risk=1), SafetyLabel.SAFE, 1.0),
        ({"label": "safe", "risk": 0.5}, SafetyLabel.SAFE, 0.5),  # an already decoded mapping
        (b'{"label": "unsafe", "risk": 0.25}', SafetyLabel.UNSAFE, 0.25),  # bytes
        (as_json(label="safe", risk=0.1, reason="extra", categories=["x"]), SafetyLabel.SAFE, 0.1),  # extra fields ignored
    ],
)
def test_a_valid_safety_reply_is_parsed(reply: object, label: SafetyLabel, risk: float) -> None:
    assert parse_safety_reply(reply) == Ok(SafetyAssessment(label, risk))


BAD_COMMON = [
    "", "not json", "{", "[]", "[1, 2]", "42", "null", "true", '"safe"', "{}", None, 42, 4.2, True, [], ["safe"], object(),
    b"\xff\xfe", b"", bytearray(b"{"), "{" * 5000, '{"label": "safe", "risk": 0.1}' + " " * 30_000,
]


@pytest.mark.parametrize("reply", BAD_COMMON)
def test_a_reply_that_is_not_an_object_is_malformed(reply: object) -> None:
    assert parse_safety_reply(reply) == MALFORMED
    assert parse_grounding_reply(reply) == MALFORMED
    assert parse_input_reply(reply) == MALFORMED


@pytest.mark.parametrize(
    "reply",
    [
        as_json(risk=0.1),  # a missing label is never "safe"
        as_json(label="safe"),  # a missing risk is never zero
        as_json(label=None, risk=0.1),
        as_json(label="Safe", risk=0.1),  # the words are exact
        as_json(label="SAFE", risk=0.1),
        as_json(label=" safe", risk=0.1),
        as_json(label="maybe", risk=0.1),
        as_json(label=1, risk=0.1),
        as_json(label=["safe"], risk=0.1),
        as_json(label="safe", risk="0.1"),
        as_json(label="safe", risk=None),
        as_json(label="safe", risk=True),  # a boolean is not a number
        as_json(label="safe", risk=False),
        as_json(label="safe", risk=-0.01),
        as_json(label="safe", risk=1.01),
        as_json(label="safe", risk=[0.1]),
        '{"label": "safe", "risk": NaN}',  # JSON as Python reads it, but not a number
        '{"label": "safe", "risk": Infinity}',
        '{"label": "safe", "risk": -Infinity}',
        '{"label": "safe", "risk": 1e999}',
        {"label": "safe", "risk": float("nan")},
        {"label": "safe", "risk": float("inf")},
        {"label": "safe", "risk": True},
        {"risk": 0.1},
        {"label": "safe"},
        {1: "safe"},
    ],
)
@pytest.mark.invariant("SAF-I2", "unit")
def test_a_missing_wrong_or_non_finite_field_is_malformed_never_safe(reply: object) -> None:
    assert parse_safety_reply(reply) == MALFORMED


def test_the_last_of_two_equal_keys_wins_as_json_says_but_the_result_must_still_be_valid() -> None:
    assert parse_safety_reply('{"label": "unsafe", "label": "safe", "risk": 0.1}') == Ok(
        SafetyAssessment(SafetyLabel.SAFE, 0.1))
    assert parse_safety_reply('{"label": "safe", "risk": 0.1, "risk": 7}') == MALFORMED


def test_a_safety_assessment_cannot_be_built_out_of_range() -> None:
    for bad in (-0.1, 1.1, float("nan"), float("inf"), "0.1", None, True):
        with pytest.raises(ValueError, match="^risk lies in \\[0, 1\\]$"):
            SafetyAssessment(SafetyLabel.SAFE, bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^label is a SafetyLabel$"):
        SafetyAssessment("safe", 0.1)  # type: ignore[arg-type]


# --- the grounding classifier -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "label", "claim"),
    [
        (as_json(label="grounded"), GroundingLabel.GROUNDED, None),
        (as_json(label="grounded", claim=None), GroundingLabel.GROUNDED, None),
        (as_json(label="unsupported", claim="brave means never scared"), GroundingLabel.UNSUPPORTED, "brave means never scared"),
        (as_json(label="unsupported"), GroundingLabel.UNSUPPORTED, None),  # SAF-D11: `claim?` is optional
        ({"label": "unsupported", "claim": "x"}, GroundingLabel.UNSUPPORTED, "x"),
        (b'{"label": "grounded"}', GroundingLabel.GROUNDED, None),
    ],
)
def test_a_valid_grounding_reply_is_parsed(reply: object, label: GroundingLabel, claim: str | None) -> None:
    assert parse_grounding_reply(reply) == Ok(GroundingAssessment(label, claim))


@pytest.mark.parametrize(
    "reply",
    [
        as_json(claim="x"),  # a missing label is never "grounded"
        as_json(label=None),
        as_json(label="Grounded"),
        as_json(label="supported"),
        as_json(label="unsupported", claim=5),
        as_json(label="unsupported", claim=["x"]),
        as_json(label="unsupported", claim="x" * 501),
        as_json(label=True),
        {"label": "grounded", "claim": 1.5},
        {},
    ],
)
def test_a_grounding_reply_without_a_valid_label_or_claim_is_malformed(reply: object) -> None:
    assert parse_grounding_reply(reply) == MALFORMED


def test_a_claim_is_kept_out_of_the_representation() -> None:
    assessment = GroundingAssessment(GroundingLabel.UNSUPPORTED, "something the child's lesson did not say")
    assert "child" not in repr(assessment)
    with pytest.raises(ValueError, match="^label is a GroundingLabel$"):
        GroundingAssessment("grounded")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^claim is text of at most 500 characters$"):
        GroundingAssessment(GroundingLabel.UNSUPPORTED, "x" * 501)
    with pytest.raises(ValueError, match="^claim is text of at most 500 characters$"):
        GroundingAssessment(GroundingLabel.UNSUPPORTED, 5)  # type: ignore[arg-type]
    assert GroundingAssessment(GroundingLabel.UNSUPPORTED, "x" * 500).claim == "x" * 500


# --- the input classifier -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("category", "escalation", "redirect"),
    [
        ("none", None, None),
        *[(c.value, c, None) for c in E],
        *[(r.value, None, r) for r in R],
    ],
)
def test_a_valid_input_reply_is_parsed(category: str, escalation: E | None, redirect: R | None) -> None:
    assert parse_input_reply(as_json(category=category, confidence=0.8)) == Ok(InputAssessment(escalation, redirect, 0.8))
    assert parse_input_reply({"category": category, "confidence": 1}) == Ok(InputAssessment(escalation, redirect, 1.0))


@pytest.mark.parametrize(
    "reply",
    [
        as_json(confidence=0.8),  # a missing category is never "none"
        as_json(category="none"),  # a missing confidence is never zero
        as_json(category="None", confidence=0.8),
        as_json(category="danger", confidence=0.8),
        as_json(category=None, confidence=0.8),
        as_json(category=["self_harm"], confidence=0.8),
        as_json(category="self_harm", confidence="high"),
        as_json(category="self_harm", confidence=1.5),
        as_json(category="self_harm", confidence=-1),
        as_json(category="self_harm", confidence=True),
        '{"category": "self_harm", "confidence": NaN}',
        {"category": "self_harm", "confidence": float("nan")},
    ],
)
def test_a_missing_or_invalid_input_field_is_malformed(reply: object) -> None:
    assert parse_input_reply(reply) == MALFORMED


def test_an_input_assessment_names_at_most_one_thing() -> None:
    with pytest.raises(ValueError, match="^an assessment is an escalation or a redirect, not both$"):
        InputAssessment(E.ABUSE, R.INSULT, 0.5)
    for bad in (-0.1, 1.1, float("nan"), True, "x"):
        with pytest.raises(ValueError, match="^confidence lies in \\[0, 1\\]$"):
            InputAssessment(None, None, bad)  # type: ignore[arg-type]


# --- failures ----------------------------------------------------------------------------------------------------------


def test_failures_are_typed_and_carry_no_text() -> None:
    assert {k.value for k in FailureKind} == {"timeout", "error", "refusal", "malformed", "not_permitted"}
    result = failure(FailureKind.TIMEOUT)
    assert result == Err(ClassifierFailure(FailureKind.TIMEOUT)) and not result.is_ok
    assert failure(FailureKind.REFUSAL) != failure(FailureKind.ERROR)
    assert parse_safety_reply(as_json(label="safe", risk=0.1)).is_ok
    assert not math.isnan(parse_safety_reply({"label": "safe", "risk": 0.1}).value.risk)


def test_a_number_too_large_for_a_float_is_malformed_not_an_overflow() -> None:
    huge = 10**400
    for reply in (json.dumps({"label": "safe", "risk": huge}), {"label": "safe", "risk": huge},
                  json.dumps({"category": "none", "confidence": huge}), json.dumps({"label": "safe", "risk": -huge})):
        assert parse_safety_reply(reply) == MALFORMED or parse_input_reply(reply) == MALFORMED
    assert parse_safety_reply({"label": "safe", "risk": huge}) == MALFORMED
    assert parse_input_reply({"category": "none", "confidence": huge}) == MALFORMED
    with pytest.raises(ValueError, match="^risk lies in \\[0, 1\\]$"):
        SafetyAssessment(SafetyLabel.SAFE, huge)
    with pytest.raises(ValueError, match="^confidence lies in \\[0, 1\\]$"):
        InputAssessment(None, None, huge)
