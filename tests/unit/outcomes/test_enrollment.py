"""The enrollment register: sequence numbers, assignments from the locked list, consent and assent, eligibility, the delay window and
completion, with the exact refusals (OUT-I3, with the guard of OUT-I1). Synthetic data only."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.protocol import ProtocolState, Status
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes.strategies import at, draft_state, locked_state, owner, synthetic_content

PROTOCOL = locked_state(synthetic_content(blocks=("ABBA", "BAAB"), target=8))
ARMS = "ABBABAAB"
GOOD_CONSENT = E.ConsentFacts(True, frozenset({"core", "research"}), 2)


def opened(protocol: ProtocolState = PROTOCOL) -> E.EnrollmentRegister:
    register = E.fold([E.RegisterOpened("register-synthetic", protocol.locked_hash)])
    assert register is not None
    return register


def command(n: int = 1, **changes) -> E.Enroll:
    base = E.Enroll(f"child-synthetic-{n}", f"participant-{n}", GOOD_CONSENT, at(hours=-1), 60, True, "typical", owner(OwnerAction.ENROLL), at())
    return dataclasses.replace(base, **changes)


def apply(register: E.EnrollmentRegister, cmd, protocol: ProtocolState = PROTOCOL) -> E.EnrollmentRegister:
    outcome = E.decide(register, cmd, protocol)
    assert not isinstance(outcome, Rejection), outcome
    for event in outcome:
        register = E.evolve(register, event)
    return register


def refused(outcome, code: str, detail: str) -> None:
    assert outcome == Rejection(code, detail)


# --- OUT-I3 ------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I3", "unit")
def test_two_enrollments_in_a_row_get_consecutive_numbers_and_the_arms_of_the_list() -> None:
    register = apply(apply(opened(), command(1)), command(2))
    assert [(e.seq, e.child_id, e.arm) for e in register.enrollments] == [(1, "child-synthetic-1", "A"), (2, "child-synthetic-2", "B")]
    assert register.next_seq == 3 and register.version == 3


@pytest.mark.invariant("OUT-I3", "unit")
def test_the_arm_of_each_child_is_the_lists_entry_for_the_number_and_blocks_are_balanced() -> None:
    register = opened()
    for n in range(1, 9):
        register = apply(register, command(n))
    assert "".join(e.arm for e in register.enrollments) == ARMS
    assert [sorted(e.arm for e in register.enrollments[i:i + 4]) for i in (0, 4)] == [["A", "A", "B", "B"]] * 2


@pytest.mark.invariant("OUT-I3", "unit")
def test_a_withdrawn_child_keeps_the_number_and_the_next_child_gets_the_next_one() -> None:
    register = apply(apply(apply(opened(), command(1)), command(2)), command(3))
    register = apply(register, E.Withdraw("child-synthetic-3", "guardian", at(days=2)))  # the last number is the one that could be reused
    assert register.of("child-synthetic-3").seq == 3 and register.next_seq == 4
    register = apply(register, command(4))
    assert [e.seq for e in register.enrollments] == [1, 2, 3, 4] and register.of("child-synthetic-4").arm == ARMS[3]


@pytest.mark.invariant("OUT-I3", "unit")
def test_withdrawing_changes_the_status_and_nothing_about_the_assignment() -> None:
    register = apply(opened(), command(1))
    before = register.of("child-synthetic-1")
    withdrawn = apply(register, E.Withdraw("child-synthetic-1", "child_stopped", at(days=3))).of("child-synthetic-1")
    assert withdrawn == dataclasses.replace(before, status=E.EnrollmentStatus.WITHDRAWN, ended_at=at(days=3), withdrawn_reason="child_stopped")
    assert (withdrawn.seq, withdrawn.arm, withdrawn.child_id, withdrawn.participant_key) == (before.seq, before.arm, before.child_id, before.participant_key)


@pytest.mark.invariant("OUT-I3", "unit")
def test_the_list_has_no_entry_beyond_its_end() -> None:
    register = opened()
    for n in range(1, 9):
        register = apply(register, command(n))
    refused(E.decide(register, command(9), PROTOCOL), "randomization_list_exhausted", "the locked list has no entry for the next number")


# --- the guards of Enroll, one by one ------------------------------------------------------------------------------------------


def test_an_enrollment_runs_only_on_the_owners_word() -> None:
    for word in (None, owner(OwnerAction.LOCK_PROTOCOL), owner(OwnerAction.RECORD_OFFER)):
        refused(E.decide(opened(), command(word=word), PROTOCOL), "owner_word_required", "a pilot enrollment runs only on the owner's word")


def test_enrollment_needs_a_locked_register_and_protocol() -> None:
    refused(E.decide(None, command(), PROTOCOL), "no_register", "the register is not open")
    draft = draft_state(synthetic_content())
    refused(E.decide(opened(), command(), draft), "protocol_not_locked", "enrollment needs the locked protocol")
    closed = locked_state(PROTOCOL.content, status=Status.CLOSED)
    refused(E.decide(opened(closed), command(), closed), "protocol_not_locked", "enrollment needs the locked protocol")
    other = locked_state(synthetic_content(tweak=1))
    refused(E.decide(opened(), command(), other), "protocol_mismatch", "the register belongs to another protocol")


def test_a_register_opens_only_under_a_locked_protocol_and_opens_once() -> None:
    refused(E.decide(None, E.OpenRegister("register-synthetic"), draft_state(synthetic_content())), "protocol_not_locked",
            "a register opens under a locked protocol")
    refused(E.decide(None, E.OpenRegister("register-synthetic"), locked_state(PROTOCOL.content, status=Status.CLOSED)), "protocol_not_locked",
            "a register opens under a locked protocol")
    assert E.decide(None, E.OpenRegister("register-synthetic"), PROTOCOL) == (E.RegisterOpened("register-synthetic", PROTOCOL.locked_hash),)
    assert E.decide(opened(), E.OpenRegister("register-synthetic"), PROTOCOL) == ()
    for bad in ("not an id", ""):
        with pytest.raises(ValueError, match="^a register id is a short identifier$"):
            E.OpenRegister(bad)


def test_a_child_and_a_participant_key_are_in_the_register_once() -> None:
    register = apply(opened(), command(1))
    refused(E.decide(register, command(1, participant_key="participant-other"), PROTOCOL), "already_enrolled", "the child is already in the register")
    refused(E.decide(register, command(2, participant_key="participant-1"), PROTOCOL), "participant_key_taken", "a participant key names one child")
    withdrawn = apply(register, E.Withdraw("child-synthetic-1", "guardian", at(days=1)))
    refused(E.decide(withdrawn, command(1), PROTOCOL), "already_enrolled", "the child is already in the register")  # not again after withdrawing


@pytest.mark.parametrize("consent", [
    E.ConsentFacts(False, frozenset({"core", "research"}), 1),
    E.ConsentFacts(True, frozenset({"core"}), 1),
    E.ConsentFacts(True, frozenset({"research"}), 1),
    E.ConsentFacts(True, frozenset(), 1),
    E.ConsentFacts(True, frozenset({"audio", "vision"}), 1),
])
def test_consent_must_be_granted_with_the_core_and_research_scopes(consent: E.ConsentFacts) -> None:
    assert not consent.covers_research()
    refused(E.decide(opened(), command(consent=consent), PROTOCOL), "research_consent_missing",
            "consent with the core and research scopes is required")


def test_consent_with_more_scopes_than_the_two_is_enough() -> None:
    assert E.ConsentFacts(True, frozenset({"core", "research", "audio"}), 1).covers_research()
    apply(opened(), command(consent=E.ConsentFacts(True, frozenset({"core", "research", "audio"}), 5)))


def test_the_childs_assent_comes_first() -> None:
    refused(E.decide(opened(), command(assent_at=None), PROTOCOL), "assent_missing", "the child's assent is required")
    refused(E.decide(opened(), command(assent_at=at() + timedelta(seconds=1)), PROTOCOL), "assent_missing", "the child's assent is required")
    assert apply(opened(), command(assent_at=at())).of("child-synthetic-1").assent_at == at()  # at the very moment is enough


@pytest.mark.parametrize("age, placement, eligible", [
    (53, True, False), (54, True, True), (63, True, True), (72, True, True), (73, True, False), (60, False, False),
])
def test_eligibility_is_the_age_band_in_months_and_the_academys_placement(age: int, placement: bool, eligible: bool) -> None:
    outcome = E.decide(opened(), command(age_months=age, placement_ok=placement), PROTOCOL)
    if eligible:
        assert not isinstance(outcome, Rejection)
    else:
        refused(outcome, "not_eligible", "the child does not meet the eligibility of the protocol")


def test_enrollment_is_open_on_the_protocols_enrollment_days_in_korea() -> None:
    last_minute = datetime(2027, 1, 15, 14, 59, tzinfo=UTC)  # 23:59 on the 15th in Seoul
    assert not isinstance(E.decide(opened(), command(at=last_minute, assent_at=last_minute), PROTOCOL), Rejection)
    for when in (datetime(2027, 1, 15, 15, 0, tzinfo=UTC), datetime(2027, 1, 10, 14, 59, tzinfo=UTC)):  # 00:00 on the 16th; 23:59 on the 10th
        refused(E.decide(opened(), command(at=when, assent_at=when), PROTOCOL), "outside_enrollment_window",
                "enrollment is open on the protocol's enrollment days")
    first_minute = datetime(2027, 1, 10, 15, 0, tzinfo=UTC)  # 00:00 on the 11th in Seoul
    assert not isinstance(E.decide(opened(), command(at=first_minute, assent_at=first_minute), PROTOCOL), Rejection)


def test_the_event_keeps_what_the_enrollment_rests_on() -> None:
    event = E.decide(opened(), command(1, stratum="speech_language_difference", word=owner(OwnerAction.ENROLL, "owner-msg-3")), PROTOCOL)
    assert event == (E.Enrolled(1, "child-synthetic-1", "participant-1", "A", "speech_language_difference", 2, at(hours=-1), "owner-msg-3", at()),)


# --- the delay window and completion -------------------------------------------------------------------------------------------


WINDOW_DAY = at(days=21)  # 2027-02-01 in Seoul: the delay window opens on its calendar day


def test_the_delay_window_opens_on_its_day_and_only_when_no_open_lesson_carries_a_taught_word() -> None:
    register = apply(opened(), command(1))
    refused(E.decide(register, E.OpenDelayWindow("child-synthetic-1", (), at(days=19, hours=20)), PROTOCOL), "window_not_due",
            "the delay window opens on its calendar day")
    refused(E.decide(register, E.OpenDelayWindow("child-synthetic-1", ("lesson-1",), WINDOW_DAY), PROTOCOL), "lessons_still_open",
            "an open lesson still carries a taught word")
    register = apply(register, E.OpenDelayWindow("child-synthetic-1", (), WINDOW_DAY))
    assert register.of("child-synthetic-1").window_opened_at == WINDOW_DAY
    assert E.decide(register, E.OpenDelayWindow("child-synthetic-1", ("lesson-1",), WINDOW_DAY), PROTOCOL) == ()  # already open: a repeat


def test_the_window_opens_at_midnight_in_seoul() -> None:
    register = apply(opened(), command(1))
    midnight = datetime(2027, 1, 31, 15, 0, tzinfo=UTC)  # 00:00 on 2027-02-01 in Seoul
    assert not isinstance(E.decide(register, E.OpenDelayWindow("child-synthetic-1", (), midnight), PROTOCOL), Rejection)
    refused(E.decide(register, E.OpenDelayWindow("child-synthetic-1", (), midnight - timedelta(seconds=1)), PROTOCOL), "window_not_due",
            "the delay window opens on its calendar day")


def test_the_enrollment_completes_with_the_delayed_test_and_not_before_the_window() -> None:
    register = apply(opened(), command(1))
    refused(E.decide(register, E.Complete("child-synthetic-1", at(days=30)), PROTOCOL), "window_not_open",
            "the delayed test is given in the delay window")
    register = apply(apply(register, E.OpenDelayWindow("child-synthetic-1", (), WINDOW_DAY)), E.Complete("child-synthetic-1", at(days=30)))
    done = register.of("child-synthetic-1")
    assert done.status is E.EnrollmentStatus.COMPLETED and done.ended_at == at(days=30) and done.window_opened_at == WINDOW_DAY
    assert E.decide(register, E.Complete("child-synthetic-1", at(days=31)), PROTOCOL) == ()
    refused(E.decide(register, E.Withdraw("child-synthetic-1", "guardian", at(days=31)), PROTOCOL), "already_completed",
            "the child has completed the pilot")
    refused(E.decide(register, E.OpenDelayWindow("child-synthetic-1", (), WINDOW_DAY), PROTOCOL), "not_active", "the enrollment is not active")


def test_a_withdrawn_child_neither_opens_a_window_nor_completes() -> None:
    register = apply(apply(opened(), command(1)), E.Withdraw("child-synthetic-1", "guardian", at(days=2)))
    assert E.decide(register, E.Withdraw("child-synthetic-1", "other", at(days=3)), PROTOCOL) == ()  # a repeat changes nothing
    refused(E.decide(register, E.OpenDelayWindow("child-synthetic-1", (), WINDOW_DAY), PROTOCOL), "not_active", "the enrollment is not active")
    refused(E.decide(register, E.Complete("child-synthetic-1", at(days=30)), PROTOCOL), "withdrawn", "the child withdrew")


def test_commands_about_a_child_who_is_not_enrolled_are_refused() -> None:
    for cmd in (E.Withdraw("child-synthetic-9", "guardian", at()), E.OpenDelayWindow("child-synthetic-9", (), WINDOW_DAY),
                E.Complete("child-synthetic-9", at())):
        refused(E.decide(opened(), cmd, PROTOCOL), "not_enrolled", "the child is not enrolled")
        refused(E.decide(None, cmd, PROTOCOL), "no_register", "the register is not open")


def test_a_command_that_is_not_one_is_a_type_error() -> None:
    with pytest.raises(TypeError, match="^not a register command$"):
        E.decide(apply(opened(), command(1)), object(), PROTOCOL)  # type: ignore[arg-type]


# --- logs that this aggregate did not produce ---------------------------------------------------------------------------------


def test_a_log_that_decide_could_not_have_produced_is_refused() -> None:
    opened_event = E.RegisterOpened("register-synthetic", PROTOCOL.locked_hash)
    enrolled = E.Enrolled(1, "c1", "p1", "A", "typical", 1, at(), "owner-msg-1", at())
    bad = [
        [enrolled],  # no register
        [opened_event, opened_event],
        [opened_event, dataclasses.replace(enrolled, seq=2)],  # a number out of turn
        [opened_event, enrolled, enrolled],  # the same number and child twice
        [opened_event, enrolled, dataclasses.replace(enrolled, seq=2)],  # the same child again
        [opened_event, E.Withdrawn("c1", "guardian", at())],  # nobody enrolled
        [opened_event, enrolled, E.Withdrawn("c1", "guardian", at()), E.DelayWindowOpened("c1", at())],  # a window after withdrawing
        [opened_event, enrolled, E.DelayWindowOpened("c1", at()), E.DelayWindowOpened("c1", at())],
        [opened_event, enrolled, E.EnrollmentCompleted("c1", at())],  # completed before the window
        [opened_event, enrolled, E.Withdrawn("c1", "guardian", at()), E.Withdrawn("c1", "guardian", at())],
    ]
    for log in bad:
        with pytest.raises(E.RegisterLogError, match="^the log is not one that the register's commands produce$"):
            E.fold(log)
    assert E.fold([]) is None
    assert E.fold([opened_event, enrolled]).next_seq == 2


# --- values and commands refuse what is malformed -----------------------------------------------------------------------------


def test_enrollment_commands_are_made_at_utc_times_with_ids_and_a_known_stratum() -> None:
    seoul = datetime(2027, 1, 11, 10, tzinfo=timezone(timedelta(hours=9)))
    for changes in ({"at": seoul}, {"at": datetime(2027, 1, 11)}, {"assent_at": seoul}):
        with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
            command(**changes)
    with pytest.raises(ValueError, match="^the stratum is typical or speech_language_difference$"):
        command(stratum="other")
    with pytest.raises(ValueError, match="^a child id is a short identifier$"):
        command(child_id="not an id")
    with pytest.raises(ValueError, match="^a participant key is a short identifier$"):
        command(participant_key="not a key")
    for make in (lambda: E.Withdraw("child-synthetic-1", "guardian", datetime(2027, 1, 1)), lambda: E.OpenDelayWindow("c", (), datetime(2027, 1, 1)),
                 lambda: E.Complete("c", datetime(2027, 1, 1))):
        with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
            make()
    for make in (lambda: E.Withdraw("not an id", "guardian", at()), lambda: E.OpenDelayWindow("not an id", (), at()),
                 lambda: E.Complete("not an id", at())):
        with pytest.raises(ValueError, match="^a child id is a short identifier$"):
            make()
    with pytest.raises(ValueError, match="^a withdrawal reason is a short identifier$"):
        E.Withdraw("child-synthetic-1", "a reason with spaces", at())
