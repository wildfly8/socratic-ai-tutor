"""The values of an inquiry session (data-model §1, §3): the enumerations, the weights, the phase, the references, the verdict."""

from __future__ import annotations

import hashlib

import pytest

from socratic_ai_tutor.tutoring.domain import (
    Audience,
    Band,
    ClaimRef,
    Evidence,
    Grade,
    InquiryRef,
    Label,
    MoveType,
    OutcomeKind,
    Phase,
    PhaseKind,
    Reading,
    Status,
    StepKind,
    VerdictRef,
)
from socratic_ai_tutor.tutoring.domain.values import (
    AWAIT_ANSWER,
    AWAIT_OPEN,
    CLOSING_MOVES,
    END_COMMAND_REASONS,
    LADDER,
    READY,
    RESOLVING_MOVES,
    SPEAKABLE_KINDS,
    STATES_FROM,
    TEACHING_MOVES,
    EndReason,
    PauseReason,
    is_int,
    is_sha256,
    responded,
    text_hash,
    weight,
)

HASH = "0" * 64


def test_the_published_words_of_each_enumeration():
    assert [m.value for m in MoveType] == ["Frame", "Ask", "Probe", "Challenge", "Scaffold", "Explain", "Acknowledge", "Summarise",
                                           "Redirect", "ReEngage", "WrapUp", "SafeResponse"]
    assert [x.value for x in Label] == ["Claim", "Question", "Uncertain", "OffTopic", "Stop", "Frustrated", "Disclosure", "Silence"]
    assert [x.value for x in StepKind] == ["Frame", "Guide", "Summarise"]
    assert [x.value for x in Band] == ["High", "Low"]
    assert [x.value for x in Reading] == ["Covers", "Partial", "Misses"]
    assert [x.value for x in Grade] == ["Confident", "Doubtful"]
    assert [x.value for x in Evidence] == ["Independent", "Unverified", "Supported", "Explained"]
    assert [x.value for x in OutcomeKind] == ["Articulated", "Explained", "Unfinished"]
    assert [x.value for x in Audience] == ["adult", "minor"]
    assert [x.value for x in Status] == ["Active", "Paused", "Completed", "Ended"]
    assert [x.value for x in PauseReason] == ["Disconnected", "NoResponse", "GuardianPaused"]
    assert {x.value for x in EndReason} == {"LearnerStopped", "TimeBudget", "Safety", "GuardianStopped", "ConsentRevoked", "Abandoned",
                                            "ProtocolWindow"}


def test_the_ladder_and_the_level_that_states_the_claim():
    assert LADDER == 4  # H: re-ask in other words, a narrower question, an example, a partial explanation
    assert STATES_FROM == 3  # S: levels 1 and 2 are independent, from 3 on the tutor stated or modelled the claim
    assert 0 < STATES_FROM <= LADDER


@pytest.mark.parametrize("label, expected", [(Label.FRUSTRATED, 3), (Label.UNCERTAIN, 1), (Label.SILENCE, 1), (Label.CLAIM, 0),
                                              (Label.QUESTION, 0), (Label.OFF_TOPIC, 0), (Label.STOP, 0), (Label.DISCLOSURE, 0),
                                              (None, 0)])
def test_the_frustration_weights(label, expected):
    assert weight(label) == expected


def test_closing_teaching_and_resolving_moves_partition_the_moves_as_the_data_model_says():
    assert {MoveType.WRAP_UP, MoveType.SAFE_RESPONSE} == CLOSING_MOVES
    assert set(MoveType) - CLOSING_MOVES == TEACHING_MOVES
    assert {MoveType.ACKNOWLEDGE, MoveType.EXPLAIN} == RESOLVING_MOVES
    assert not CLOSING_MOVES & TEACHING_MOVES and len(TEACHING_MOVES) == 10


def test_only_a_completed_or_ended_session_is_terminal():
    assert {s for s in Status if s.terminal} == {Status.COMPLETED, Status.ENDED}


def test_an_end_command_gives_one_of_the_four_reasons_the_aggregate_does_not_decide():
    assert {EndReason.GUARDIAN_STOPPED, EndReason.CONSENT_REVOKED, EndReason.ABANDONED, EndReason.PROTOCOL_WINDOW} == END_COMMAND_REASONS
    decided = set(EndReason) - END_COMMAND_REASONS
    assert decided == {EndReason.LEARNER_STOPPED, EndReason.TIME_BUDGET, EndReason.SAFETY}


def test_a_phase_carries_a_label_exactly_when_it_is_responded():
    assert READY.kind is PhaseKind.READY and READY.label is None
    assert AWAIT_OPEN.kind is PhaseKind.AWAIT_OPEN and AWAIT_ANSWER.kind is PhaseKind.AWAIT_ANSWER
    for label in Label:
        phase = responded(label)
        assert phase.kind is PhaseKind.RESPONDED and phase.label is label and not phase.awaiting
    with pytest.raises(ValueError):
        Phase(PhaseKind.RESPONDED)
    for kind in (PhaseKind.READY, PhaseKind.AWAIT_OPEN, PhaseKind.AWAIT_ANSWER):
        with pytest.raises(ValueError):
            Phase(kind, Label.CLAIM)


def test_a_session_awaits_the_learner_in_the_two_await_phases_only():
    assert [p.awaiting for p in (READY, AWAIT_OPEN, AWAIT_ANSWER, responded(Label.CLAIM))] == [False, True, True, False]


def test_references_are_ordered_named_and_validated():
    assert InquiryRef("a", 1) < InquiryRef("a", 2) < InquiryRef("b", 1)
    first, second = ClaimRef("inq", 1, "c-a"), ClaimRef("inq", 1, "c-b")
    assert first < second and sorted([second, first]) == [first, second]
    assert str(first) == "inq@1/c-a" and first.inquiry == InquiryRef("inq", 1)
    for bad in (("", 1), ("has space", 1), ("inq", 0), ("inq", True), ("inq", "1")):
        with pytest.raises(ValueError):
            InquiryRef(*bad)
        with pytest.raises(ValueError):
            ClaimRef(*bad, "c-a")
    with pytest.raises(ValueError):
        ClaimRef("inq", 1, "")


def test_integers_and_digests_are_checked_strictly():
    assert is_int(0) and is_int(-3) and not is_int(True) and not is_int(1.0) and not is_int("1") and not is_int(None)
    assert is_sha256(HASH) and is_sha256("ab" * 32)
    assert not is_sha256("0" * 63) and not is_sha256("0" * 65) and not is_sha256("A" * 64) and not is_sha256(None) and not is_sha256(1)


def test_the_text_hash_is_the_sha256_of_the_utf8_text_and_none_for_what_is_not_unicode():
    assert text_hash("hello") == hashlib.sha256(b"hello").hexdigest()
    assert text_hash("naive cafe") != text_hash("naive café")
    assert text_hash("lone \ud800 surrogate") is None


def test_a_verdict_is_bound_to_a_digest_a_policy_and_a_kind():
    verdict = VerdictRef("v-1", HASH, "policy-1", "Allow")
    assert (verdict.id, verdict.text_hash, verdict.policy_version, verdict.kind) == ("v-1", HASH, "policy-1", "Allow")
    assert {"Allow", "Preapproved"} == SPEAKABLE_KINDS
    for bad in (("", HASH, "p", "Allow"), ("v", "xyz", "p", "Allow"), ("v", HASH, "", "Allow"), ("v", HASH, "p", ""), ("v", HASH, 1, "Allow")):
        with pytest.raises(ValueError):
            VerdictRef(*bad)
