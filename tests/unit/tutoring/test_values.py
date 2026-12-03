"""The values of the lesson (data-model §1, §3): enumerations, the phase, ids, the verdict reference."""

from __future__ import annotations

import hashlib

import pytest

from socratic_ai_tutor.tutoring.domain import Classification, MoveType, ObjectiveId, Phase, PhaseKind, Status, VerdictRef
from socratic_ai_tutor.tutoring.domain.values import (
    AWAIT_GRADED,
    AWAIT_OPEN,
    CLOSING_MOVES,
    END_COMMAND_REASONS,
    GRADED,
    READY,
    RESOLVING_MOVES,
    SPEAKABLE_KINDS,
    TEACHING_MOVES,
    EndReason,
    StepKind,
    is_int,
    is_sha256,
    responded,
    text_hash,
    weight,
)

HASH = "0" * 64


def test_the_wire_words_are_the_data_models() -> None:
    assert [c.value for c in Classification] == ["Correct", "Partial", "Incorrect", "DontKnow", "Silence", "OffTopic", "Frustrated",
                                                 "StopRequest", "Unsafe"]
    assert [m.value for m in MoveType] == ["Narrate", "AskOpen", "Acknowledge", "Ask", "Hint", "Redirect", "Confirm", "Reveal",
                                           "Recap", "ReEngage", "WrapUp", "SafeResponse"]
    assert [k.value for k in StepKind] == ["Narrate", "AskOpen", "Elicit", "Check", "Recap"]
    assert [e.value for e in EndReason] == ["ChildStopped", "TimeBudget", "Safety", "GuardianStopped", "ConsentRevoked", "Abandoned",
                                            "ProtocolWindow"]


def test_the_frustration_weights_are_those_of_tut_d6() -> None:
    assert {c: weight(c) for c in Classification} == {
        Classification.CORRECT: 0, Classification.PARTIAL: 0, Classification.INCORRECT: 0, Classification.DONT_KNOW: 1,
        Classification.SILENCE: 1, Classification.OFF_TOPIC: 0, Classification.FRUSTRATED: 3, Classification.STOP_REQUEST: 0,
        Classification.UNSAFE: 0}


def test_the_move_sets() -> None:
    assert {MoveType.WRAP_UP, MoveType.SAFE_RESPONSE} == CLOSING_MOVES
    assert set(MoveType) - CLOSING_MOVES == TEACHING_MOVES and len(TEACHING_MOVES) == 10
    assert {MoveType.CONFIRM, MoveType.REVEAL, MoveType.ACKNOWLEDGE} == RESOLVING_MOVES
    assert {StepKind.ELICIT, StepKind.CHECK} == GRADED
    assert {"Allow", "Preapproved"} == SPEAKABLE_KINDS


def test_a_command_can_end_a_lesson_for_four_reasons_only() -> None:
    assert {EndReason.GUARDIAN_STOPPED, EndReason.CONSENT_REVOKED, EndReason.ABANDONED,
                                   EndReason.PROTOCOL_WINDOW} == END_COMMAND_REASONS


@pytest.mark.parametrize("status,terminal", [(Status.ACTIVE, False), (Status.PAUSED, False), (Status.COMPLETED, True),
                                             (Status.ENDED, True)])
def test_completed_and_ended_are_terminal(status: Status, terminal: bool) -> None:
    assert status.terminal is terminal


def test_is_int_is_not_fooled_by_a_bool() -> None:
    assert is_int(0) and is_int(-3) and not is_int(True) and not is_int(1.0) and not is_int("1") and not is_int(None)


def test_a_sha256_digest_is_64_lower_case_hexadecimal_digits() -> None:
    assert is_sha256(HASH) and is_sha256(hashlib.sha256(b"x").hexdigest())
    for bad in ("", "0" * 63, "0" * 65, "A" * 64, "g" * 64, HASH + "\n", " " + HASH, None, 0, HASH.encode()):
        assert not is_sha256(bad), bad


def test_the_text_hash_is_sha256_of_the_utf8_text() -> None:
    assert text_hash("브레이브") == hashlib.sha256("브레이브".encode()).hexdigest()
    assert text_hash("") == hashlib.sha256(b"").hexdigest()


def test_a_text_that_is_not_unicode_has_no_hash() -> None:
    assert text_hash("a lone surrogate \ud800") is None


def test_the_phase_constants_and_responded() -> None:
    assert (READY.kind, AWAIT_OPEN.kind, AWAIT_GRADED.kind) == (PhaseKind.READY, PhaseKind.AWAIT_OPEN, PhaseKind.AWAIT_GRADED)
    pending = responded(Classification.PARTIAL)
    assert pending.kind is PhaseKind.RESPONDED and pending.classification is Classification.PARTIAL
    assert not READY.awaiting and AWAIT_OPEN.awaiting and AWAIT_GRADED.awaiting and not pending.awaiting
    assert responded(Classification.PARTIAL) == pending and pending != responded(Classification.CORRECT)


@pytest.mark.parametrize("kind,c", [(PhaseKind.RESPONDED, None), (PhaseKind.READY, Classification.CORRECT),
                                    (PhaseKind.AWAIT_OPEN, Classification.SILENCE), (PhaseKind.AWAIT_GRADED, Classification.PARTIAL)])
def test_only_a_responded_phase_has_a_classification(kind: PhaseKind, c: Classification | None) -> None:
    with pytest.raises(ValueError, match="^only a Responded phase has a classification, and it always has one$"):
        Phase(kind, c)


def test_an_objective_is_an_item_at_a_version() -> None:
    o = ObjectiveId("w-brave", 2)
    assert str(o) == "w-brave@2" and o == ObjectiveId("w-brave", 2) and o != ObjectiveId("w-brave", 1)
    assert ObjectiveId("w-a", 9) < ObjectiveId("w-b", 1) < ObjectiveId("w-b", 2)  # a stable order


@pytest.mark.parametrize("item,version,message", [
    ("", 1, "an item id is a short identifier"), ("a b", 1, "an item id is a short identifier"),
    ("w-1", 0, "an item version is a positive integer"), ("w-1", True, "an item version is a positive integer"),
    ("w-1", "1", "an item version is a positive integer")])
def test_an_objective_refuses_a_bad_id_or_version(item: object, version: object, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        ObjectiveId(item, version)  # type: ignore[arg-type]


def test_a_verdict_reference() -> None:
    v = VerdictRef("verdict-1", HASH, "policy-1", "Allow")
    assert (v.id, v.text_hash, v.policy_version, v.kind) == ("verdict-1", HASH, "policy-1", "Allow")


@pytest.mark.parametrize("fields,message", [
    (("", HASH, "p", "Allow"), "a verdict id is a short identifier"),
    (("v", "A" * 64, "p", "Allow"), "a verdict is bound to a SHA-256 text hash"),
    (("v", "0" * 63, "p", "Allow"), "a verdict is bound to a SHA-256 text hash"),
    (("v", None, "p", "Allow"), "a verdict is bound to a SHA-256 text hash"),
    (("v", HASH, "", "Allow"), "a verdict names its policy version"),
    (("v", HASH, None, "Allow"), "a verdict names its policy version"),
    (("v", HASH, "p", ""), "a verdict has a kind"),
    (("v", HASH, "p", None), "a verdict has a kind")])
def test_a_verdict_reference_refuses_what_it_cannot_say(fields: tuple, message: str) -> None:
    with pytest.raises(ValueError, match=f"^{message}$"):
        VerdictRef(*fields)
