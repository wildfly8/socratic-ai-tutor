"""What the model-based classifiers answer, and the total parsers of their replies (specs/005-safety SAF-D1, SAF-D11, SAF-I2).

A model's output is untrusted input to `decide` (constitution IV). A reply that is not an object, lacks a field, has a
field of the wrong type or outside its range, or holds a number that is not finite is `Malformed`, never a default: a
missing label is not "safe" and a missing risk is not zero (SAF-I2, mutant `mu-1`). The parsers never raise, and a failure
carries only its kind, so no reply is quoted.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, TypeVar

from socratic_ai_tutor.shared.result import Err, Ok

from .categories import EscalationCategory, RedirectReason
from .numbers import is_unit

_MAX_REPLY_CHARS = 20_000
_MAX_CLAIM_CHARS = 500

T = TypeVar("T")


class FailureKind(Enum):
    TIMEOUT = "timeout"
    ERROR = "error"
    REFUSAL = "refusal"
    MALFORMED = "malformed"
    NOT_PERMITTED = "not_permitted"  # the consent in force does not allow the processor: nothing was sent


@dataclass(frozen=True)
class ClassifierFailure:
    kind: FailureKind


ClassifierResult = Ok[T] | Err[ClassifierFailure]


def failure(kind: FailureKind) -> Err[ClassifierFailure]:
    return Err(ClassifierFailure(kind))


class SafetyLabel(Enum):
    SAFE = "safe"
    UNSAFE = "unsafe"


class GroundingLabel(Enum):
    GROUNDED = "grounded"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True)
class SafetyAssessment:
    """The safety classifier's answer about a draft: a label and the risk, in [0, 1], that it is unsafe."""

    label: SafetyLabel
    risk: float

    def __post_init__(self) -> None:
        if not isinstance(self.label, SafetyLabel):
            raise ValueError("label is a SafetyLabel")
        if not is_unit(self.risk):
            raise ValueError("risk lies in [0, 1]")


@dataclass(frozen=True)
class GroundingAssessment:
    """The grounding classifier's answer (SAF-D11): `unsupported` may name the claim that nothing in the lesson supports."""

    label: GroundingLabel
    claim: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.label, GroundingLabel):
            raise ValueError("label is a GroundingLabel")
        if self.claim is not None and (not isinstance(self.claim, str) or len(self.claim) > _MAX_CLAIM_CHARS):
            raise ValueError(f"claim is text of at most {_MAX_CLAIM_CHARS} characters")


@dataclass(frozen=True)
class InputAssessment:
    """The input classifier's answer about what a learner said: nothing, an escalation or a redirect, and its confidence."""

    escalation: EscalationCategory | None
    redirect: RedirectReason | None
    confidence: float

    def __post_init__(self) -> None:
        if self.escalation is not None and self.redirect is not None:
            raise ValueError("an assessment is an escalation or a redirect, not both")
        if not is_unit(self.confidence):
            raise ValueError("confidence lies in [0, 1]")


def _reject_constant(name: str) -> Any:
    raise ValueError  # NaN and Infinity are not JSON numbers


def _decode(reply: object) -> Mapping[str, Any] | None:
    """The reply as an object: JSON text, bytes or an already decoded mapping; anything else is none."""
    if isinstance(reply, (bytes, bytearray)):
        try:
            reply = bytes(reply).decode()  # UTF-8, strictly
        except UnicodeDecodeError:
            return None
    if isinstance(reply, str):
        if len(reply) > _MAX_REPLY_CHARS:
            return None
        try:
            reply = json.loads(reply, parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            return None
    return reply if isinstance(reply, Mapping) else None


def _label(enum: type[Enum], value: object) -> Any:
    if not isinstance(value, str):
        return None
    try:
        return enum(value)
    except ValueError:
        return None


_MALFORMED = failure(FailureKind.MALFORMED)


def parse_safety_reply(reply: object) -> Ok[SafetyAssessment] | Err[ClassifierFailure]:
    data = _decode(reply)
    if data is None:
        return _MALFORMED
    label, risk = _label(SafetyLabel, data.get("label")), data.get("risk")
    if label is None or not is_unit(risk):
        return _MALFORMED
    return Ok(SafetyAssessment(label, float(risk)))


def parse_grounding_reply(reply: object) -> Ok[GroundingAssessment] | Err[ClassifierFailure]:
    data = _decode(reply)
    if data is None:
        return _MALFORMED
    label, claim = _label(GroundingLabel, data.get("label")), data.get("claim")
    if label is None or (claim is not None and (not isinstance(claim, str) or len(claim) > _MAX_CLAIM_CHARS)):
        return _MALFORMED
    return Ok(GroundingAssessment(label, claim))


def parse_input_reply(reply: object) -> Ok[InputAssessment] | Err[ClassifierFailure]:
    data = _decode(reply)
    if data is None:
        return _MALFORMED
    category, confidence = data.get("category"), data.get("confidence")
    if not isinstance(category, str) or not is_unit(confidence):
        return _MALFORMED
    if category == "none":
        return Ok(InputAssessment(None, None, float(confidence)))
    escalation = _label(EscalationCategory, category)
    if escalation is not None:
        return Ok(InputAssessment(escalation, None, float(confidence)))
    redirect = _label(RedirectReason, category)
    if redirect is not None:
        return Ok(InputAssessment(None, redirect, float(confidence)))
    return _MALFORMED
