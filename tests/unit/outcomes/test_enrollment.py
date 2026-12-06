"""The enrollment register: sequence numbers, assignments from the locked list, consent and a minor's assent, eligibility by declared band,
the enrollment days, the delay window of the learner's own schedule and completion, with the exact refusals (OUT-I3, with the guard of
OUT-I1). Synthetic data only: the learners are `learner-synthetic-N` and the days are counted from the learner's enrollment day."""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta, timezone

import pytest

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.protocol import Eligibility, ProtocolState, Status
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes.strategies import at, draft_state, locked_state, owner, synthetic_content

PROTOCOL = locked_state(synthetic_content(blocks=("ABBA", "BAAB"), target=8))
ARMS = "ABBABAAB"
GOOD_CONSENT = E.ConsentFacts(True, frozenset({"core", "research"}), 2, "adult")
WHO = "learner-synthetic-1"


def opened(protocol: ProtocolState = PROTOCOL) -> E.EnrollmentRegister:
    register = E.fold([E.RegisterOpened("register-synthetic", protocol.locked_hash)])
    assert register is not None
    return register


def command(n: int = 1, **changes) -> E.Enroll:
    base = E.Enroll(f"learner-synthetic-{n}", f"participant-{n}", GOOD_CONSENT, None, True, "typical", owner(OwnerAction.ENROLL), at())
    return dataclasses.replace(base, **changes)


def apply(register: E.EnrollmentRegister, cmd, protocol: ProtocolState = PROTOCOL) -> E.EnrollmentRegister:
    outcome = E.decide(register, cmd, protocol)
    assert not isinstance(outcome, Rejection), outcome
    for event in outcome:
        register = E.evolve(register, event)
    return register


def refused(outcome, code: str, detail: str) -> None:
    assert outcome == Rejection(code, detail)


def enrollment_of(register: E.EnrollmentRegister, who: str = WHO) -> E.Enrollment:
    found = register.of(who)
    assert found is not None
    return found


def with_schedule(**changes) -> ProtocolState:
    content = PROTOCOL.content
    return locked_state(dataclasses.replace(content, schedule=dataclasses.replace(content.schedule, **changes)))


# --- OUT-I3 ------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I3", "unit")
def test_two_enrollments_in_a_row_get_consecutive_numbers_and_the_arms_of_the_list() -> None:
    register = apply(apply(opened(), command(1)), command(2))
    assert [(e.seq, e.learner_id, e.arm) for e in register.enrollments] == [(1, "learner-synthetic-1", "A"), (2, "learner-synthetic-2", "B")]
    assert register.next_seq == 3 and register.version == 3


@pytest.mark.invariant("OUT-I3", "unit")
def test_the_arm_of_each_learner_is_the_lists_entry_for_the_number_and_blocks_are_balanced() -> None:
    register = opened()
    for n in range(1, 9):
        register = apply(register, command(n))
    assert "".join(e.arm for e in register.enrollments) == ARMS
    assert [sorted(e.arm for e in register.enrollments[i:i + 4]) for i in (0, 4)] == [["A", "A", "B", "B"]] * 2


@pytest.mark.invariant("OUT-I3", "unit")
def test_a_withdrawn_learner_keeps_the_number_and_the_next_learner_gets_the_next_one() -> None:
    register = apply(apply(apply(opened(), command(1)), command(2)), command(3))
    register = apply(register, E.Withdraw("learner-synthetic-3", "owner_decision", at(days=2)))  # the last number is the one that could be reused
    assert enrollment_of(register, "learner-synthetic-3").seq == 3 and register.next_seq == 4
    register = apply(register, command(4))
    assert [e.seq for e in register.enrollments] == [1, 2, 3, 4] and enrollment_of(register, "learner-synthetic-4").arm == ARMS[3]


@pytest.mark.invariant("OUT-I3", "unit")
def test_withdrawing_changes_the_status_and_nothing_about_the_assignment() -> None:
    register = apply(opened(), command(1))
    before = enrollment_of(register)
    withdrawn = enrollment_of(apply(register, E.Withdraw(WHO, "learner_stopped", at(days=3))))
    assert withdrawn == dataclasses.replace(before, status=E.EnrollmentStatus.WITHDRAWN, ended_at=at(days=3), withdrawn_reason="learner_stopped")
    assert (withdrawn.seq, withdrawn.arm, withdrawn.learner_id, withdrawn.participant_key) == (before.seq, before.arm, before.learner_id,
                                                                                            before.participant_key)


@pytest.mark.invariant("OUT-I3", "unit")
def test_the_list_has_no_entry_beyond_its_end() -> None:
    register = opened()
    for n in range(1, 9):
        register = apply(register, command(n))
    refused(E.decide(register, command(9), PROTOCOL), "randomization_list_exhausted", "the locked list has no entry for the next number")


@pytest.mark.invariant("OUT-I3", "unit")
def test_a_refused_enrollment_takes_no_number() -> None:
    register = apply(opened(), command(1))
    for bad in (command(2, word=None), command(2, placement_ok=False), command(2, participant_key="participant-1")):
        assert isinstance(E.decide(register, bad, PROTOCOL), Rejection)
    assert apply(register, command(2)).next_seq == 3 and [e.seq for e in apply(register, command(2)).enrollments] == [1, 2]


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


def test_a_learner_and_a_participant_key_are_in_the_register_once() -> None:
    register = apply(opened(), command(1))
    refused(E.decide(register, command(1, participant_key="participant-other"), PROTOCOL), "already_enrolled",
            "the learner is already in the register")
    refused(E.decide(register, command(2, participant_key="participant-1"), PROTOCOL), "participant_key_taken",
            "a participant key names one learner")
    withdrawn = apply(register, E.Withdraw(WHO, "learner_stopped", at(days=1)))
    refused(E.decide(withdrawn, command(1), PROTOCOL), "already_enrolled", "the learner is already in the register")  # not again after withdrawing


@pytest.mark.parametrize("consent", [
    E.ConsentFacts(False, frozenset({"core", "research"}), 1, "adult"),
    E.ConsentFacts(True, frozenset({"core"}), 1, "adult"),
    E.ConsentFacts(True, frozenset({"research"}), 1, "adult"),
    E.ConsentFacts(True, frozenset(), 1, "adult"),
    E.ConsentFacts(True, frozenset({"audio", "vision"}), 1, "adult"),
])
def test_consent_must_be_granted_with_the_core_and_research_scopes(consent: E.ConsentFacts) -> None:
    assert not consent.covers_research()
    refused(E.decide(opened(), command(consent=consent), PROTOCOL), "research_consent_missing",
            "consent with the core and research scopes is required")


def test_consent_with_more_scopes_than_the_two_is_enough() -> None:
    assert E.ConsentFacts(True, frozenset({"core", "research", "audio"}), 1, "adult").covers_research()
    apply(opened(), command(consent=E.ConsentFacts(True, frozenset({"core", "research", "audio"}), 5, "adult")))


def test_a_declared_adult_gives_their_own_consent_and_needs_no_assent() -> None:
    assert GOOD_CONSENT.adult
    enrolled = enrollment_of(apply(opened(), command(assent_at=None)))
    assert enrolled.assent_at is None and enrolled.consent_epoch == 2


def test_the_band_of_the_gate_is_adult_minor_or_unknown_and_unknown_is_read_as_a_minor() -> None:
    assert [E.ConsentFacts(True, frozenset(), 1, band).adult for band in ("adult", "minor", "")] == [True, False, False]
    assert E.ConsentFacts(True, frozenset(), 1).band == ""


def test_a_minors_assent_comes_first_when_the_owner_admits_minors() -> None:
    both = locked_state(dataclasses.replace(PROTOCOL.content, eligibility=Eligibility(bands=("adult", "minor"))))
    minor = E.ConsentFacts(True, frozenset({"core", "research"}), 2, "minor")
    refused(E.decide(opened(both), command(consent=minor, assent_at=None), both), "assent_missing", "a minor's assent is required")
    refused(E.decide(opened(both), command(consent=minor, assent_at=at() + timedelta(seconds=1)), both), "assent_missing",
            "a minor's assent is required")
    assert enrollment_of(apply(opened(both), command(consent=minor, assent_at=at()), both)).assent_at == at()  # at the very moment is enough
    assert enrollment_of(apply(opened(both), command(consent=minor, assent_at=at(hours=-1)), both)).assent_at == at(hours=-1)


def test_an_unknown_band_is_read_as_a_minor_and_needs_assent_too() -> None:
    both = locked_state(dataclasses.replace(PROTOCOL.content, eligibility=Eligibility(bands=("adult", "minor", ""))))
    unknown = E.ConsentFacts(True, frozenset({"core", "research"}), 2)
    refused(E.decide(opened(both), command(consent=unknown, assent_at=None), both), "assent_missing", "a minor's assent is required")


@pytest.mark.parametrize("band, placement, eligible", [
    ("adult", True, True), ("adult", False, False), ("minor", True, False), ("minor", False, False), ("", True, False), ("other", True, False),
])
def test_eligibility_is_the_declared_band_the_protocol_admits_and_the_english_check(band: str, placement: bool, eligible: bool) -> None:
    consent = E.ConsentFacts(True, frozenset({"core", "research"}), 2, band)
    outcome = E.decide(opened(), command(consent=consent, assent_at=at(hours=-1), placement_ok=placement), PROTOCOL)
    if eligible:
        assert not isinstance(outcome, Rejection)
    else:
        refused(outcome, "not_eligible", "the learner does not meet the eligibility of the protocol")


def test_a_minor_is_eligible_only_where_the_owner_admits_minors() -> None:
    minor = E.ConsentFacts(True, frozenset({"core", "research"}), 2, "minor")
    refused(E.decide(opened(), command(consent=minor, assent_at=at(hours=-1)), PROTOCOL), "not_eligible",
            "the learner does not meet the eligibility of the protocol")
    both = locked_state(dataclasses.replace(PROTOCOL.content, eligibility=Eligibility(bands=("adult", "minor"))))
    assert not isinstance(E.decide(opened(both), command(consent=minor, assent_at=at(hours=-1)), both), Rejection)


def test_enrollment_is_open_on_the_owners_enrollment_days() -> None:
    last_minute = datetime(2027, 1, 15, 23, 59, tzinfo=UTC)
    assert not isinstance(E.decide(opened(), command(at=last_minute), PROTOCOL), Rejection)
    for when in (datetime(2027, 1, 16, 0, 0, tzinfo=UTC), datetime(2027, 1, 10, 23, 59, tzinfo=UTC)):  # the day after; the day before
        refused(E.decide(opened(), command(at=when), PROTOCOL), "outside_enrollment_window",
                "enrollment is open on the protocol's enrollment days")
    first_minute = datetime(2027, 1, 11, 0, 0, tzinfo=UTC)
    assert not isinstance(E.decide(opened(), command(at=first_minute), PROTOCOL), Rejection)


def test_enrollment_days_are_the_learners_calendar_days_by_the_protocols_fixed_offset() -> None:
    plus_nine = with_schedule(utc_offset_minutes=540)  # the owner could decide a fixed offset; no time-zone database is read
    still_the_tenth = datetime(2027, 1, 10, 14, 59, tzinfo=UTC)  # 23:59 on the 10th at +09:00
    first_minute = datetime(2027, 1, 10, 15, 0, tzinfo=UTC)  # 00:00 on the 11th at +09:00
    last_minute = datetime(2027, 1, 15, 14, 59, tzinfo=UTC)  # 23:59 on the 15th at +09:00
    next_day = datetime(2027, 1, 15, 15, 0, tzinfo=UTC)  # 00:00 on the 16th at +09:00
    for when, open_ in ((still_the_tenth, False), (first_minute, True), (last_minute, True), (next_day, False)):
        outcome = E.decide(opened(plus_nine), command(at=when), plus_nine)
        assert (not isinstance(outcome, Rejection)) is open_, when
        if not open_:
            refused(outcome, "outside_enrollment_window", "enrollment is open on the protocol's enrollment days")


def test_the_event_keeps_what_the_enrollment_rests_on() -> None:
    event = E.decide(opened(), command(1, stratum="speech_language_difference", word=owner(OwnerAction.ENROLL, "owner-msg-3")), PROTOCOL)
    assert event == (E.Enrolled(1, "learner-synthetic-1", "participant-1", "A", "speech_language_difference", 2, None, "owner-msg-3", at()),)
    minor = locked_state(dataclasses.replace(PROTOCOL.content, eligibility=Eligibility(bands=("adult", "minor"))))
    kept = E.decide(opened(minor), command(1, consent=E.ConsentFacts(True, frozenset({"core", "research"}), 4, "minor"), assent_at=at(hours=-2)), minor)
    assert kept == (E.Enrolled(1, "learner-synthetic-1", "participant-1", "A", "typical", 4, at(hours=-2), "owner-msg-1", at()),)


# --- the delay window and completion -------------------------------------------------------------------------------------------


WINDOW_DAY = at(days=15)  # day 15 of a learner enrolled at `at()`: the delay window opens on its day of the learner's own schedule


def window(who: str = WHO, open_sessions: tuple[str, ...] = (), when: datetime = WINDOW_DAY) -> E.OpenDelayWindow:
    return E.OpenDelayWindow(who, open_sessions, when)


def test_the_delay_window_opens_on_day_15_and_only_when_no_open_session_could_state_a_taught_claim() -> None:
    register = apply(opened(), command(1))
    refused(E.decide(register, window(when=at(days=14, hours=13)), PROTOCOL), "window_not_due",
            "the delay window opens on its day of the learner's schedule")
    refused(E.decide(register, window(open_sessions=("session-1",), when=WINDOW_DAY), PROTOCOL), "lessons_still_open",
            "an open session could still state a taught claim")
    register = apply(register, window())
    assert enrollment_of(register).window_opened_at == WINDOW_DAY
    assert E.decide(register, window(open_sessions=("session-1",)), PROTOCOL) == ()  # already open: a repeat


def test_the_window_opens_at_midnight_of_the_learners_day_15_not_after_fifteen_times_twenty_four_hours() -> None:
    register = apply(opened(), command(1))  # enrolled at 10:00 on the 11th: day 15 is the 26th, from 00:00
    midnight = datetime(2027, 1, 26, 0, 0, tzinfo=UTC)
    assert not isinstance(E.decide(register, window(when=midnight), PROTOCOL), Rejection)
    refused(E.decide(register, window(when=midnight - timedelta(seconds=1)), PROTOCOL), "window_not_due",
            "the delay window opens on its day of the learner's schedule")


def test_the_delay_window_day_is_the_schedules_and_counts_from_each_learners_own_enrollment() -> None:
    later = with_schedule(delay_window_start=16, delayed_post=dataclasses.replace(PROTOCOL.content.schedule.delayed_post, first=23))
    register = apply(opened(later), command(1), later)
    refused(E.decide(register, window(when=at(days=15)), later), "window_not_due", "the delay window opens on its day of the learner's schedule")
    assert not isinstance(E.decide(register, window(when=at(days=16)), later), Rejection)
    second = apply(register, command(2, at=at(days=3)), later)  # enrolled on the 14th: day 16 of this learner is the 30th
    refused(E.decide(second, window("learner-synthetic-2", when=at(days=18)), later), "window_not_due",
            "the delay window opens on its day of the learner's schedule")
    assert not isinstance(E.decide(second, window("learner-synthetic-2", when=at(days=19)), later), Rejection)


def test_the_enrollment_completes_with_the_delayed_test_and_not_before_the_window() -> None:
    register = apply(opened(), command(1))
    refused(E.decide(register, E.Complete(WHO, at(days=30)), PROTOCOL), "window_not_open", "the delayed test is given in the delay window")
    register = apply(apply(register, window()), E.Complete(WHO, at(days=30)))
    done = enrollment_of(register)
    assert done.status is E.EnrollmentStatus.COMPLETED and done.ended_at == at(days=30) and done.window_opened_at == WINDOW_DAY
    assert E.decide(register, E.Complete(WHO, at(days=31)), PROTOCOL) == ()
    refused(E.decide(register, E.Withdraw(WHO, "learner_stopped", at(days=31)), PROTOCOL), "already_completed",
            "the learner has completed the pilot")
    refused(E.decide(register, window(), PROTOCOL), "not_active", "the enrollment is not active")


def test_a_withdrawn_learner_neither_opens_a_window_nor_completes() -> None:
    register = apply(apply(opened(), command(1)), E.Withdraw(WHO, "learner_stopped", at(days=2)))
    assert E.decide(register, E.Withdraw(WHO, "other", at(days=3)), PROTOCOL) == ()  # a repeat changes nothing
    refused(E.decide(register, window(), PROTOCOL), "not_active", "the enrollment is not active")
    refused(E.decide(register, E.Complete(WHO, at(days=30)), PROTOCOL), "withdrawn", "the learner withdrew")


def test_commands_about_a_learner_who_is_not_enrolled_are_refused() -> None:
    for cmd in (E.Withdraw("learner-synthetic-9", "learner_stopped", at()), window("learner-synthetic-9"),
                E.Complete("learner-synthetic-9", at())):
        refused(E.decide(opened(), cmd, PROTOCOL), "not_enrolled", "the learner is not enrolled")
        refused(E.decide(None, cmd, PROTOCOL), "no_register", "the register is not open")


def test_a_command_that_is_not_one_is_a_type_error() -> None:
    with pytest.raises(TypeError, match="^not a register command$"):
        E.decide(apply(opened(), command(1)), object(), PROTOCOL)  # type: ignore[arg-type]


# --- logs that this aggregate did not produce ---------------------------------------------------------------------------------


def test_a_log_that_decide_could_not_have_produced_is_refused() -> None:
    opened_event = E.RegisterOpened("register-synthetic", PROTOCOL.locked_hash)
    enrolled = E.Enrolled(1, "c1", "p1", "A", "typical", 1, None, "owner-msg-1", at())
    bad = [
        [enrolled],  # no register
        [opened_event, opened_event],
        [opened_event, dataclasses.replace(enrolled, seq=2)],  # a number out of turn
        [opened_event, enrolled, enrolled],  # the same number and learner twice
        [opened_event, enrolled, dataclasses.replace(enrolled, seq=2)],  # the same learner again
        [opened_event, E.Withdrawn("c1", "learner_stopped", at())],  # nobody enrolled
        [opened_event, enrolled, E.Withdrawn("c1", "learner_stopped", at()), E.DelayWindowOpened("c1", at())],  # a window after withdrawing
        [opened_event, enrolled, E.DelayWindowOpened("c1", at()), E.DelayWindowOpened("c1", at())],
        [opened_event, enrolled, E.EnrollmentCompleted("c1", at())],  # completed before the window
        [opened_event, enrolled, E.Withdrawn("c1", "learner_stopped", at()), E.Withdrawn("c1", "learner_stopped", at())],
    ]
    for log in bad:
        with pytest.raises(E.RegisterLogError, match="^the log is not one that the register's commands produce$"):
            E.fold(log)
    assert E.fold([]) is None
    folded = E.fold([opened_event, enrolled])
    assert folded is not None and folded.next_seq == 2


def test_folding_a_log_rebuilds_what_the_commands_built() -> None:
    register = apply(opened(), command(1))
    log = [E.RegisterOpened("register-synthetic", PROTOCOL.locked_hash)]
    for cmd in (command(1), command(2), window(), E.Complete(WHO, at(days=30)), E.Withdraw("learner-synthetic-2", "learner_stopped", at(days=4))):
        outcome = E.decide(E.fold(log), cmd, PROTOCOL)
        assert not isinstance(outcome, Rejection)
        log.extend(outcome)
    rebuilt = E.fold(log)
    assert rebuilt is not None and rebuilt.version == 1 + len(log) - 1
    assert [(e.seq, e.status) for e in rebuilt.enrollments] == [(1, E.EnrollmentStatus.COMPLETED), (2, E.EnrollmentStatus.WITHDRAWN)]
    assert enrollment_of(register).status is E.EnrollmentStatus.ACTIVE


# --- values and commands refuse what is malformed -----------------------------------------------------------------------------


def test_enrollment_commands_are_made_at_utc_times_with_ids_and_a_known_stratum() -> None:
    plus_nine = datetime(2027, 1, 11, 10, tzinfo=timezone(timedelta(hours=9)))
    for changes in ({"at": plus_nine}, {"at": datetime(2027, 1, 11)}, {"assent_at": plus_nine}):
        with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
            command(**changes)
    with pytest.raises(ValueError, match="^the stratum is typical or speech_language_difference$"):
        command(stratum="other")
    with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
        command(learner_id="not an id")
    with pytest.raises(ValueError, match="^a participant key is a short identifier$"):
        command(participant_key="not a key")
    for make in (lambda: E.Withdraw(WHO, "learner_stopped", datetime(2027, 1, 1)), lambda: E.OpenDelayWindow("c", (), datetime(2027, 1, 1)),
                 lambda: E.Complete("c", datetime(2027, 1, 1))):
        with pytest.raises(ValueError, match="^a command is made at a UTC time$"):
            make()
    for make in (lambda: E.Withdraw("not an id", "learner_stopped", at()), lambda: E.OpenDelayWindow("not an id", (), at()),
                 lambda: E.Complete("not an id", at())):
        with pytest.raises(ValueError, match="^a learner id is a short identifier$"):
            make()
    with pytest.raises(ValueError, match="^a withdrawal reason is a short identifier$"):
        E.Withdraw(WHO, "a reason with spaces", at())
