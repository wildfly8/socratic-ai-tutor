"""T049, T061, T070: the lesson's use cases: start with the child-gate co-transaction, attach and resume, pause and end (FR-TUT-1, FR-TUT-10,
FR-TUT-12; TUT-D3, TUT-D11; FAM-D3, FAM-I2, FAM-I3)."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application import ids
from socratic_ai_tutor.tutoring.application.assembler import AssemblyRefused
from socratic_ai_tutor.tutoring.application.ports import StoreConflict
from socratic_ai_tutor.tutoring.application.service import Attached, NotAttached, Started, StartRefused
from socratic_ai_tutor.tutoring.domain import EndReason, PauseReason, SessionResumed, SessionStarted, Status, rehydrate
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import FakeSafeResponses
from tests.fixtures.tutoring.lesson import CONSENT_EPOCH
from tests.fixtures.tutoring.world import CHILD, SCOPE, SESSION, TutoringWorld, names


def start(world: TutoringWorld, session: str = SESSION):  # type: ignore[no-untyped-def]
    return asyncio.run(world.start(session))


def state(world: TutoringWorld, session: str = SESSION):  # type: ignore[no-untyped-def]
    return rehydrate(s.event for s in world.store.read(SCOPE, session))


# --- start ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_start_commits_the_session_with_the_frozen_plan_the_granted_budget_and_the_consent_epoch() -> None:
    world = TutoringWorld()
    started = start(world)
    assert isinstance(started, Started)
    assert (started.session_id, started.epoch, started.budget_s, started.plan_ref.plan_id, started.cause) == (SESSION, 1, 720, "A1", ids.start_id(SESSION))
    [stored] = world.store.read(SCOPE, SESSION)
    event = stored.event
    assert isinstance(event, SessionStarted) and event.cmd_id == ids.start_id(SESSION) and event.learner_id == CHILD
    assert event.consent_epoch_at_start == world.gate.gate(CHILD).epoch and event.plan.params.budget_s == 720 and len(event.plan.fallbacks) == 22
    assert world.gate.gate(CHILD).lease == SESSION  # the lease and the event commit together
    assert [r.topic for r in world.store.outbox] == ["tutoring.lifecycle"]


@pytest.mark.invariant("TUT-P2", "unit")
@pytest.mark.parametrize(("setup", "code"), [
    (lambda w: w.gate.revoke_consent(CHILD), "consent-not-granted"),
    (lambda w: w.gate.gate(CHILD).__setattr__("blocks", frozenset({"evt-9"})), "safety-block"),
    (lambda w: w.gate.gate(CHILD).__setattr__("lease", "another-session"), "lease-held"),
    (lambda w: w.gate.use_minutes(CHILD, 28), "no-minutes-left"),
    (lambda w: w.gate.gate(CHILD).__setattr__("scopes", frozenset()), "core-scope-missing"),
])
def test_a_start_the_gate_refuses_says_why_and_writes_nothing(setup, code: str) -> None:  # type: ignore[no-untyped-def]
    world = TutoringWorld()
    setup(world)
    refused = start(world)
    assert refused == StartRefused(code)
    assert world.store.read(SCOPE, SESSION) == () and world.store.outbox == [] and world.store.index_rows() == ()
    assert world.gate.gate(CHILD).lease in (None, "another-session")


def test_the_budget_is_what_the_gate_reserved_when_the_day_has_less_than_twelve_minutes_left() -> None:
    world = TutoringWorld()
    world.gate.use_minutes(CHILD, 20)  # 10 of 30 minutes remain
    started = start(world)
    assert isinstance(started, Started) and started.budget_s == 600
    assert state(world).plan.params.budget_s == 600  # type: ignore[union-attr]
    other = TutoringWorld()
    other.gate.use_minutes(CHILD, 18)  # exactly 12 minutes remain: the plan's own budget
    assert start(other).budget_s == 720  # type: ignore[union-attr]


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_second_start_while_the_lesson_lives_is_refused_by_the_lease_and_a_failed_assembly_leaves_the_gate_untouched() -> None:
    world = TutoringWorld()
    assert isinstance(start(world), Started)
    assert start(world, "session-synthetic-2") == StartRefused("lease-held")
    broken = TutoringWorld()
    broken.held_out.words[CHILD] = frozenset({_brave()})
    assert start(broken) == StartRefused("held_out_in_plan")
    assert broken.gate.gate(CHILD).lease is None and broken.store.read(SCOPE, SESSION) == ()  # the reservation rolled back with the transaction


def _brave():  # type: ignore[no-untyped-def]
    from socratic_ai_tutor.tutoring.testing.golden_world import BRAVE_REF

    return BRAVE_REF


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_course_with_no_plan_is_refused_with_the_curriculums_code() -> None:
    world = TutoringWorld()
    assert asyncio.run(world.service.start(SCOPE, SESSION, "no-such-course")) == StartRefused("no_plan:unknown_course")
    assert world.gate.log == []  # the gate was not asked: nothing to reserve


@pytest.mark.invariant("TUT-P1", "unit")
def test_no_lesson_starts_where_the_safe_response_is_not_approved_for_its_languages() -> None:
    world = TutoringWorld(safe=FakeSafeResponses(languages=("ko",)))
    assert start(world) == StartRefused("safe_response_unavailable")
    korean = TutoringWorld(safe=FakeSafeResponses(languages=("en",)))
    korean.curriculum.korean = True  # a plan with first-language support also needs the Korean script
    assert start(korean) == StartRefused("safe_response_unavailable")
    english = TutoringWorld(safe=FakeSafeResponses(languages=("en",)))
    assert isinstance(start(english), Started)  # no Korean in the plan: the English script suffices
    assert korean.gate.log == [] and world.gate.log == []


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_start_that_meets_a_writer_on_the_same_session_is_a_conflict() -> None:
    world = TutoringWorld()
    original = world.committer.run

    def conflicting(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise StoreConflict("another writer started it")

    world.committer.run = conflicting  # type: ignore[method-assign]
    assert start(world) == StartRefused("conflict")
    world.committer.run = original  # type: ignore[method-assign]
    assert world.gate.gate(CHILD).lease is None  # nothing committed
    assert isinstance(start(world), Started)


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_retried_start_is_the_same_start_and_reports_the_plan_the_session_holds() -> None:
    """A start is a command with an id derived from the session (TUT-D3): asked again it is adopted, whatever the curriculum published
    since, and what comes back is the stored session's plan and budget."""
    world = TutoringWorld()
    first = start(world)
    assert isinstance(first, Started)
    world.curriculum.publish_new_version()  # the plan is updated overnight
    world.gate.gate(CHILD).lease = None  # the gate would grant the lease again
    again = start(world)
    assert again == first and again.plan_ref.version == 1  # type: ignore[union-attr]
    assert len(world.store.read(SCOPE, SESSION)) == 1 and world.store.outbox[0].topic == "tutoring.lifecycle" and len(world.store.outbox) == 1


# --- attach ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_first_connection_of_a_new_lesson_takes_epoch_1_without_a_command() -> None:
    world = TutoringWorld()
    start(world)
    attached = world.service.attach(SCOPE, SESSION, "conn-1")
    assert attached == Attached(SESSION, "conn-1", 1, False, ids.start_id(SESSION), None)
    assert names(world) == ["Started"]  # no ResumeSession: the lesson has not begun


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_later_connection_commits_a_resume_with_the_next_epoch_the_gap_and_an_id_from_its_connection() -> None:
    world = TutoringWorld()
    runner = asyncio.run(world.started_runner())
    assert runner.deadline() is not None  # the lesson is waiting for the child
    world.clock.advance(125)
    attached = world.service.attach(SCOPE, SESSION, "conn-2")
    assert isinstance(attached, Attached) and (attached.epoch, attached.resumed, attached.gap_s) == (2, True, 125)
    assert attached.cause == ids.resume_id(SESSION, "conn-2")
    resumed = [s.event for s in world.store.read(SCOPE, SESSION) if isinstance(s.event, SessionResumed)]
    assert len(resumed) == 1 and resumed[0].cmd_id == attached.cause and resumed[0].connection_id == "conn-2" and resumed[0].epoch == 2
    assert state(world).epoch == 2  # type: ignore[union-attr]


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_gap_is_measured_from_the_connections_last_activity_when_the_caller_knows_it() -> None:
    world = TutoringWorld()
    asyncio.run(world.started_runner())
    world.clock.advance(500)
    last = world.clock.now() - timedelta(seconds=40)
    attached = world.service.attach(SCOPE, SESSION, "conn-2", last_activity=last)
    assert isinstance(attached, Attached) and attached.gap_s == 40
    future = world.service.attach(SCOPE, SESSION, "conn-3", last_activity=world.clock.now() + timedelta(seconds=9))
    assert isinstance(future, Attached) and future.gap_s == 0  # a gap is never negative


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_redelivered_open_of_the_same_connection_gets_the_epoch_it_got_and_resumes_nothing_twice() -> None:
    world = TutoringWorld()
    asyncio.run(world.started_runner())
    first = world.service.attach(SCOPE, SESSION, "conn-2")
    again = world.service.attach(SCOPE, SESSION, "conn-2")
    assert isinstance(first, Attached) and isinstance(again, Attached)
    assert (again.epoch, again.cause, again.gap_s) == (first.epoch, first.cause, first.gap_s)
    assert names(world).count("Resumed") == 1


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_connection_that_meets_another_in_the_race_takes_the_next_epoch() -> None:
    world = TutoringWorld()
    asyncio.run(world.started_runner())
    original = world.committer.execute
    calls: list[int] = []

    def race(scope, session_id, command):  # type: ignore[no-untyped-def]
        if not calls:
            calls.append(1)
            world.service.attach(SCOPE, SESSION, "conn-rival")  # the rival resumes first, behind our read
        return original(scope, session_id, command)

    world.committer.execute = race  # type: ignore[method-assign]
    attached = world.service.attach(SCOPE, SESSION, "conn-2")
    assert isinstance(attached, Attached) and attached.epoch == 3  # epoch 2 was the rival's: the stale command was read again


@pytest.mark.invariant("TUT-P2", "unit")
def test_an_attach_that_can_never_catch_up_is_busy_and_unknown_and_closed_sessions_say_so() -> None:
    world = TutoringWorld()
    assert world.service.attach(SCOPE, SESSION, "conn-1") == NotAttached("unknown_session")
    asyncio.run(world.started_runner())
    original = world.committer.execute
    from socratic_ai_tutor.shared.result import Rejection
    from socratic_ai_tutor.tutoring.application.ports import CommitResult

    world.committer.execute = lambda *a, **k: CommitResult(rejection=Rejection("stale_epoch", "x"))  # type: ignore[method-assign]
    assert world.service.attach(SCOPE, SESSION, "conn-2") == NotAttached("busy")
    world.committer.execute = original  # type: ignore[method-assign]
    assert world.service.end(SCOPE, SESSION, EndReason.GUARDIAN_STOPPED).ok
    assert world.service.attach(SCOPE, SESSION, "conn-3") == NotAttached("closed")


@pytest.mark.invariant("TUT-P2", "unit")
def test_an_attach_the_gate_or_the_aggregate_refuses_is_not_attached_with_its_code() -> None:
    world = TutoringWorld()
    asyncio.run(world.started_runner())
    world.gate.revoke_consent(CHILD)
    assert world.service.attach(SCOPE, SESSION, "conn-2") == NotAttached("consent-not-granted")
    other = TutoringWorld()
    asyncio.run(other.started_runner())
    from socratic_ai_tutor.shared.result import Rejection
    from socratic_ai_tutor.tutoring.application.ports import CommitResult

    other.committer.execute = lambda *a, **k: CommitResult(rejection=Rejection("not_active", "x"))  # type: ignore[method-assign]
    assert other.service.attach(SCOPE, SESSION, "conn-2") == NotAttached("not_active")


# --- pause and end --------------------------------------------------------------------------------------------------------------


def test_a_pause_is_idempotent_by_its_cause_and_uses_the_epoch_in_force() -> None:
    world = TutoringWorld()
    asyncio.run(world.started_runner())
    world.service.attach(SCOPE, SESSION, "conn-2")  # epoch 2 is in force
    first = world.service.pause(SCOPE, SESSION, PauseReason.DISCONNECTED, "conn-2")
    again = world.service.pause(SCOPE, SESSION, PauseReason.DISCONNECTED, "conn-2")
    assert first.ok and not first.adopted and again.ok and again.adopted
    assert state(world).status is Status.PAUSED and names(world).count("Paused") == 1  # type: ignore[union-attr]


def test_the_guardian_s_end_closes_the_lesson_releases_the_lease_and_a_second_end_is_the_same_end() -> None:
    world = TutoringWorld()
    asyncio.run(world.started_runner())
    first = world.service.end(SCOPE, SESSION, EndReason.GUARDIAN_STOPPED)
    assert first.ok and state(world).status is Status.ENDED and state(world).end_reason is EndReason.GUARDIAN_STOPPED  # type: ignore[union-attr]
    assert world.gate.gate(CHILD).lease is None
    again = world.service.end(SCOPE, SESSION, EndReason.GUARDIAN_STOPPED)
    assert again.ok and again.adopted
    other = world.service.end(SCOPE, SESSION, EndReason.ABANDONED)
    assert other.rejection is not None and other.rejection.code == "terminal"
    assert world.service.end(SCOPE, "nobody", EndReason.GUARDIAN_STOPPED).rejection.code == "unknown_session"  # type: ignore[union-attr]
    assert world.service.pause(SCOPE, "nobody", PauseReason.GUARDIAN_PAUSED, "x").rejection.code == "unknown_session"  # type: ignore[union-attr]


def test_the_lesson_closer_of_the_family_context_ends_a_lesson_for_a_revocation_and_raises_when_it_cannot() -> None:
    world = TutoringWorld()
    asyncio.run(world.started_runner())
    world.gate.revoke_consent(CHILD)
    world.service.end_session(CHILD, SESSION, "ConsentRevoked")
    assert state(world).end_reason is EndReason.CONSENT_REVOKED  # type: ignore[union-attr]
    world.service.end_session(CHILD, SESSION, "ConsentRevoked")  # idempotent
    world.service.end_session(CHILD, "nobody", "ConsentRevoked")  # a lesson that never existed is as ended as was asked
    with pytest.raises(ValueError):
        world.service.end_session(CHILD, SESSION, "NotAReason")
    broken = TutoringWorld()
    asyncio.run(broken.started_runner())
    with pytest.raises(RuntimeError, match="^end_reason$"):
        broken.service.end_session(CHILD, SESSION, "ChildStopped")  # not a reason a command can give: the outbox would deliver it again


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_stale_epoch_in_a_guardian_command_is_read_again_and_the_commands_never_fence_the_tablet() -> None:
    world = TutoringWorld()
    asyncio.run(world.started_runner())
    original = world.committer.execute
    calls: list[int] = []

    def race(scope, session_id, command):  # type: ignore[no-untyped-def]
        if not calls:
            calls.append(1)
            world.service.attach(SCOPE, SESSION, "conn-rival")
        return original(scope, session_id, command)

    world.committer.execute = race  # type: ignore[method-assign]
    result = world.service.pause(SCOPE, SESSION, PauseReason.GUARDIAN_PAUSED, "request-1")
    assert result.ok and state(world).epoch == 2 and state(world).status is Status.PAUSED  # type: ignore[union-attr]
    assert CONSENT_EPOCH == 3 and LearnerScope(CHILD) == SCOPE and isinstance(AssemblyRefused("x"), AssemblyRefused)
