"""OUT-I1 and OUT-I3 through the application layer: the protocol's lock and the register's numbers, with the learner gate and concurrent
transactions (specs/008-outcomes invariants.md, Integration). In-memory store; `test_postgres_*.py` repeats the heart of them on PostgreSQL."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date

import pytest

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.draft_protocol import draft_content
from socratic_ai_tutor.outcomes.domain.owner import OwnerAction
from socratic_ai_tutor.outcomes.domain.schedule import CalendarWindow
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.harness import World, person, run
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import at, owner

ARMS = "ABBABAAB"


@pytest.mark.invariant("OUT-I1", "integration")
def test_the_locked_hash_survives_the_store_and_the_analysis_reads_the_locked_content() -> None:
    async def scenario() -> None:
        world = World()
        locked = await world.lock()
        again = await world.protocol.current()  # read back from the store: the log folded
        assert again == locked and again.locked_hash == oracles.oracle_hash(world.content) == P.content_hash(world.content)
        assert [e for e in world.store.peek("protocol:pilot-2027")][-1] == P.ProtocolLocked(again.locked_hash, "owner-msg-1", world.clock.now())
        # the decision's analysis is given the locked content, not a copy that can drift
        await world.enroll_cohort(2)
        snapshot = await world.exporter.export()
        assert snapshot.protocol_hash == locked.locked_hash
        assert await world.protocol.edit(world.content) == Rejection("protocol_locked", "a locked protocol is never edited")
        assert (await world.protocol.current()).locked_hash == oracles.oracle_hash((await world.protocol.current()).content)

    run(scenario())


@pytest.mark.invariant("OUT-I1", "integration")
def test_locking_runs_only_on_the_owners_word_and_never_for_the_draft_of_the_pilot_protocol() -> None:
    async def scenario() -> None:
        world = World()
        assert not isinstance(await world.protocol.draft(world.content), Rejection)
        for word in (None, owner(OwnerAction.ENROLL)):
            assert await world.protocol.lock(word) == Rejection("owner_word_required", "locking the protocol runs only on the owner's word")
        assert (await world.protocol.current()).status is P.Status.DRAFT
        # the real draft: unratified thresholds, no claims, no list, no calendar dates, no price
        other = World()
        assert not isinstance(await other.protocol.draft(draft_content()), Rejection)
        refusal = await other.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL))
        assert refusal == Rejection("content_incomplete", "threshold_not_ratified,randomization_invalid,item_sets_invalid,schedule_invalid,price_invalid")
        assert (await other.protocol.current()).status is P.Status.DRAFT

    run(scenario())


@pytest.mark.invariant("OUT-I1", "integration")
def test_nobody_enrolls_before_the_lock_and_amendments_after_it_are_notes() -> None:
    async def scenario() -> None:
        world = World()
        assert await world.enrollment.open_register() == Rejection("no_such_protocol", "the protocol is not drafted")
        await world.protocol.draft(world.content)
        assert await world.enrollment.open_register() == Rejection("protocol_not_locked", "a register opens under a locked protocol")
        refused = await world.enrollment.enroll(person(1), placement_ok=True, stratum="typical", assent_at=None, word=owner(OwnerAction.ENROLL))
        assert refused == Rejection("no_register", "the register is not open")
        await world.protocol.lock(owner(OwnerAction.LOCK_PROTOCOL))
        await world.enrollment.open_register()
        await world.enroll(1)
        amended = await world.protocol.amend(date(2027, 1, 20), "the enrollment window moved a day")
        assert isinstance(amended, P.ProtocolState) and [a.affects_primary for a in amended.amendments] == [False]
        assert await world.protocol.amend(date(2027, 1, 20), "lower the threshold", affects_primary=True) == Rejection(
            "amendment_affects_primary", "no change after the lock may alter the primary decision")
        assert await world.protocol.amend(date(2027, 1, 20), "") == Rejection("invalid_request", "the request is malformed")
        closed = await world.protocol.close()
        assert closed.status is P.Status.CLOSED
        assert (await world.enrollment.enroll(person(2), placement_ok=True, stratum="typical", assent_at=None,
                                              word=owner(OwnerAction.ENROLL))).code == "protocol_not_locked"

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_concurrent_enrollments_never_share_a_number_and_take_the_lists_arms() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        results = await asyncio.gather(*[world.enroll(n) for n in range(1, 9)])
        assert sorted(e.seq for e in results) == list(range(1, 9))  # consecutive, none twice, whoever got which
        register = await world.register()
        assert [e.seq for e in register.enrollments] == list(range(1, 9)) and register.next_seq == 9
        assert "".join(e.arm for e in register.enrollments) == ARMS
        assert oracles.j3(register, world.content.randomization) and len({e.participant_key for e in register.enrollments}) == 8
        assert E.fold(world.store.peek("register:register-2027")) == register  # the log rebuilds it

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_the_register_reads_the_gate_in_the_enrollment_and_refuses_what_it_does_not_cover() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        world.gate.set(person(1), granted=False)
        world.gate.set(person(2), scopes=frozenset({"core"}))
        for n in (1, 2):
            refusal = await world.enrollment.enroll(person(n), placement_ok=True, stratum="typical", assent_at=None,
                                                    word=owner(OwnerAction.ENROLL))
            assert refusal == Rejection("research_consent_missing", "consent with the core and research scopes is required")
        assert world.gate.reads == 2 and (await world.register()).enrollments == ()  # nothing about a learner without consent
        world.gate.set(person(3), epoch=4)
        enrolled = await world.enroll(3)
        assert enrolled.consent_epoch == 4 and enrolled.seq == 1  # the refused ones took no number

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_a_withdrawal_keeps_its_number_and_the_learner_can_always_leave_without_the_owners_word() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        await world.enroll_cohort(3)
        left = await world.enrollment.withdraw(person(3), "learner_stopped")
        assert left.status is E.EnrollmentStatus.WITHDRAWN and left.seq == 3
        assert (await world.enroll(4)).seq == 4
        assert await world.enrollment.withdraw(person(3), "learner_stopped") == left  # a repeat
        assert await world.enrollment.withdraw("learner-stranger", "learner_stopped") == Rejection("not_enrolled", "the learner is not enrolled")
        assert await world.enrollment.withdraw("not an id", "learner_stopped") == Rejection("invalid_request", "the request is malformed")
        assert await world.held_out.held_out(person(3)) == frozenset()  # the confinement ends with the study (OUT-D16)

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_an_enrollment_needs_the_owners_word_and_a_well_formed_request() -> None:
    async def scenario() -> None:
        world = World()
        await world.lock()
        none = await world.enrollment.enroll(person(1), placement_ok=True, stratum="typical", assent_at=None, word=None)
        assert none == Rejection("owner_word_required", "a pilot enrollment runs only on the owner's word")
        for changes in ({"stratum": "other"}, {}):
            bad = await world.enrollment.enroll("not an id" if not changes else person(1), placement_ok=True,
                                                stratum=changes.get("stratum", "typical"), assent_at=None, word=owner(OwnerAction.ENROLL))
            assert bad == Rejection("invalid_request", "the request is malformed")
        assert (await world.register()).enrollments == ()

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_the_register_use_cases_need_a_drafted_protocol_and_a_well_formed_learner_and_completion_follows_the_window() -> None:
    async def scenario() -> None:
        world = World()
        gone = Rejection("no_such_protocol", "the protocol is not drafted")
        refused = await world.enrollment.enroll(person(1), placement_ok=True, stratum="typical", assent_at=None,
                                                word=owner(OwnerAction.ENROLL))
        assert refused == gone and await world.enrollment.withdraw(person(1), "learner_stopped") == gone
        assert await world.enrollment.complete(person(1)) == gone and await world.enrollment.register() is None
        await world.lock()
        await world.enroll(1)
        assert await world.enrollment.complete("not an id") == Rejection("invalid_request", "the request is malformed")
        assert await world.enrollment.complete(person(9)) == Rejection("not_enrolled", "the learner is not enrolled")
        assert await world.enrollment.complete(person(1)) == Rejection("window_not_open", "the delayed test is given in the delay window")
        assert (await world.register()).of(person(1)).status is E.EnrollmentStatus.ACTIVE  # none of the refusals changed it

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_a_minor_or_a_learner_of_no_known_band_is_not_enrolled_in_a_pilot_of_adult_volunteers() -> None:
    """The pilot is for volunteer adult learners (OUT-D24): an adult gives their own consent and has no assent; a minor needs an assent, and is then
    not eligible under this protocol; a gate that names no band is treated as a minor. Nothing is written by any of the refusals."""
    async def scenario() -> None:
        world = World()
        await world.lock()
        word = owner(OwnerAction.ENROLL)
        for n, band in ((1, "minor"), (2, "")):
            world.gate.set(person(n), band=band)
            no_assent = await world.enrollment.enroll(person(n), placement_ok=True, stratum="typical", assent_at=None, word=word)
            assert no_assent == Rejection("assent_missing", "a minor's assent is required")
            late_assent = await world.enrollment.enroll(person(n), placement_ok=True, stratum="typical", assent_at=at(hours=1), word=word)
            assert late_assent == Rejection("assent_missing", "a minor's assent is required")  # an assent given after the enrollment is none
            assented = await world.enrollment.enroll(person(n), placement_ok=True, stratum="typical", assent_at=at(), word=word)
            assert assented == Rejection("not_eligible", "the learner does not meet the eligibility of the protocol")
        assert (await world.enrollment.enroll(person(3), placement_ok=False, stratum="typical", assent_at=None, word=word)) == Rejection(
            "not_eligible", "the learner does not meet the eligibility of the protocol")  # an adult whose placement check failed
        assert (await world.register()).enrollments == ()
        enrolled = await world.enroll(4)
        assert enrolled.seq == 1 and enrolled.assent_at is None  # an adult: consent of their own, no assent

    run(scenario())


@pytest.mark.invariant("OUT-I3", "integration")
def test_enrollment_is_open_only_on_the_days_the_protocol_names() -> None:
    async def scenario() -> None:
        word = owner(OwnerAction.ENROLL)
        world = World()
        await world.lock()
        world.go_to(at(days=4))  # 2027-01-15, the last day of the window
        assert (await world.enroll(1)).seq == 1
        world.go_to(at(days=5))  # the day after
        late = await world.enrollment.enroll(person(2), placement_ok=True, stratum="typical", assent_at=None, word=word)
        assert late == Rejection("outside_enrollment_window", "enrollment is open on the protocol's enrollment days")
        # a protocol whose window starts a day after the world's first day: today is too early
        later = World()
        later.content = replace(later.content, schedule=replace(later.content.schedule, enrollment=CalendarWindow(date(2027, 1, 12), date(2027, 1, 15))))
        await later.lock()
        early = await later.enrollment.enroll(person(1), placement_ok=True, stratum="typical", assent_at=None, word=word)
        assert early.code == "outside_enrollment_window"
        later.go_to(at(days=1))
        assert (await later.enroll(1)).seq == 1

    run(scenario())
