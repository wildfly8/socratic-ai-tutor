"""T049, T061, T070, T124: the lesson's use cases: start with the learner gate's co-transaction, attach and resume, pause and end (FR-TUT-1,
FR-TUT-10, FR-TUT-12; TUT-D3, TUT-D11, TUT-D37; FAM-D3, FAM-I2, FAM-I3; OUT-P1 S1; SAF-D32). The assembler is the real one over the
curriculum's synthetic inquiries and the neighbours' fakes; the session store, the gate and the committer are those of `TutoringWorld`."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from socratic_ai_tutor.curriculum.contracts import ClaimRef as PublishedClaimRef
from socratic_ai_tutor.curriculum.contracts import PublishedInquiry
from socratic_ai_tutor.curriculum.contracts.fakes import FakeCurriculum, synthetic_inquiry
from socratic_ai_tutor.family.contracts import GateRefusal
from socratic_ai_tutor.safety.contracts import Audience as SafetyAudience
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.memory import MemoryTx
from socratic_ai_tutor.tutoring.application import ids
from socratic_ai_tutor.tutoring.application.assembler import LeftOut, LessonAssembler
from socratic_ai_tutor.tutoring.application.ports import CommitResult, StoreConflict
from socratic_ai_tutor.tutoring.application.service import (
    Attached,
    LessonService,
    NotAttached,
    Started,
    StartRefused,
    audience_of,
)
from socratic_ai_tutor.tutoring.domain import (
    Audience,
    EndReason,
    InquiryRef,
    PauseReason,
    SessionPaused,
    SessionResumed,
    SessionStarted,
    StartSession,
    Status,
)
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import FakeFallbackVerdicts, FakeHeldOut, FakeProgress
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from tests.property.tutoring.factories import validity_plan

COURSE = "course-1"
MAIN = synthetic_inquiry("logic-1", claims=2)


class Rig:
    """A `LessonService` over the real assembler, the fakes of the neighbours and the store, gate and committer of a `TutoringWorld`."""

    def __init__(self, main: PublishedInquiry = MAIN, others: tuple[PublishedInquiry, ...] = ()) -> None:
        self.world = w = TutoringWorld(validity_plan())
        self.curriculum = FakeCurriculum([main, *others], courses={COURSE: [main.ref.inquiry_id]})
        self.progress = FakeProgress(w.clock)
        self.held = FakeHeldOut()
        self.verdicts = FakeFallbackVerdicts()
        self.assembler = LessonAssembler(self.curriculum, self.progress, self.held, self.verdicts)
        self.service = LessonService(w.store, w.committer, self.assembler, w.gate, w.profiles, w.safe, w.clock)
        self.learner, self.session, self.scope = w.learner_id, w.session_id, w.scope

    def start(self, session: str | None = None, course: str = COURSE) -> Started | StartRefused:
        return asyncio.run(self.service.start(self.scope, session or self.session, course))

    def lesson(self) -> None:
        """A session that has started and whose tutor has said what it opens with: a lesson waiting for the learner."""
        assert self.world.start().ok
        self.world.run()

    def names(self) -> list[str]:
        return [type(item.event).__name__ for item in self.world.events()]

    def lease(self) -> str | None:
        return self.world.gate.gate(self.learner).lease

    def written(self) -> bool:
        w = self.world
        return bool(w.events() or w.store.outbox or w.store.index_rows())


# --- start ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_start_commits_the_session_with_the_frozen_plan_the_audience_the_jurisdiction_the_budget_and_the_consent_epoch():
    rig = Rig()
    started = rig.start()
    w = rig.world
    assert started == Started(rig.session, 1, InquiryRef("logic-1", 1), 1800, ids.start_id(rig.session))
    [stored] = w.events()
    event = stored.event
    assert isinstance(event, SessionStarted) and event.cmd_id == ids.start_id(rig.session) and event.learner_id == rig.learner
    assert event.consent_epoch_at_start == w.gate.gate(rig.learner).epoch
    assert (event.plan.audience, event.plan.jurisdiction) == (Audience.ADULT, "US")
    assert [(s.inquiry_id, s.version) for s in event.plan.sources] == [("logic-1", 1)] and event.plan.params.budget_s == 1800
    assert rig.lease() == rig.session  # the lease and the event commit together
    assert [r.topic for r in w.store.outbox] == ["tutoring.lifecycle"]
    assert [(row.plan_id, row.status) for row in w.store.index_rows()] == [("logic-1:1", "Active")]


@pytest.mark.parametrize(("band", "audience"), [("adult", Audience.ADULT), ("minor", Audience.MINOR), ("", Audience.MINOR)])
def test_the_audience_is_the_band_the_gate_granted_and_a_band_that_is_not_known_is_a_minor(band, audience):
    rig = Rig(MAIN.__class__(**{**vars(MAIN), "for_minors": True}))
    rig.world.gate.set_band(rig.learner, band)
    assert isinstance(rig.start(), Started)
    assert rig.world.state().plan.audience is audience
    assert audience_of(band) is audience


def test_the_gates_band_decides_not_the_profiles():
    rig = Rig(MAIN.__class__(**{**vars(MAIN), "for_minors": True}))
    rig.world.profiles.set(rig.learner, band="adult")
    rig.world.gate.set_band(rig.learner, "minor")
    assert isinstance(rig.start(), Started) and rig.world.state().plan.audience is Audience.MINOR


def test_an_inquiry_that_is_not_published_for_minors_is_never_planned_for_a_minor_and_the_reservation_goes_back():
    rig = Rig()  # not for minors
    rig.world.gate.set_band(rig.learner, "minor")
    assert rig.start() == StartRefused("not_for_minors")
    assert not rig.written() and rig.lease() is None


@pytest.mark.parametrize(("jurisdiction", "expected"), [("US", "US"), ("KR", "KR"), ("US-CA", "US-CA"), (None, None)])
def test_the_jurisdiction_is_the_learners_declared_one_and_none_for_a_learner_without_a_profile(jurisdiction, expected):
    rig = Rig()
    if jurisdiction is None:
        rig.world.profiles.profiles.clear()
    else:
        rig.world.profiles.set(rig.learner, jurisdiction=jurisdiction)
    assert isinstance(rig.start(), Started)
    assert rig.world.state().plan.jurisdiction == expected


@pytest.mark.parametrize(("setup", "code"), [
    (lambda r: r.world.gate.revoke_consent(r.learner), "consent-not-granted"),
    (lambda r: r.world.gate.gate(r.learner).__setattr__("blocks", frozenset({"evt-9"})), "safety-block"),
    (lambda r: r.world.gate.gate(r.learner).__setattr__("lease", "another-session"), "lease-held"),
    (lambda r: r.world.gate.use_minutes(r.learner, 28), "no-minutes-left"),
    (lambda r: r.world.gate.gate(r.learner).__setattr__("scopes", frozenset()), "core-scope-missing"),
])
def test_a_start_the_gate_refuses_says_why_and_writes_nothing(setup, code):
    rig = Rig()
    setup(rig)
    assert rig.start() == StartRefused(code)
    assert not rig.written() and rig.lease() in (None, "another-session")
    assert rig.progress.asked[0][0] == "progress_view" and rig.held.reads == []  # the held-out set is read once the gate has said yes


def test_the_budget_asked_of_the_gate_is_the_plans_and_the_one_the_plan_keeps_is_what_the_gate_reserved():
    rig = Rig()
    rig.world.gate.use_minutes(rig.learner, 20)  # 10 of 30 minutes remain: 600 s of the 1800 s
    started = rig.start()
    assert isinstance(started, Started) and started.budget_s == 600
    assert rig.world.state().plan.params.budget_s == 600
    assert rig.world.gate.gate(rig.learner).reserved_s == 600
    enough = Rig()
    enough.world.gate.use_minutes(enough.learner, 0)  # nothing used: the plan's own budget
    assert isinstance(enough.start(), Started) and enough.world.state().plan.params.budget_s == 1800
    exact = Rig()
    exact.world.gate.use_minutes(exact.learner, 0)
    exact.world.gate.gate(exact.learner).limit_s = 1800  # exactly the budget remains
    started = exact.start()
    assert isinstance(started, Started) and started.budget_s == 1800


def test_a_second_start_while_the_lesson_lives_is_refused_by_the_lease_and_a_failed_assembly_leaves_the_gate_untouched():
    rig = Rig()
    assert isinstance(rig.start(), Started)
    assert rig.start("session-synthetic-2") == StartRefused("lease-held")
    broken = Rig()
    broken.held.enroll(broken.learner, [PublishedClaimRef(MAIN.ref, "c2")])
    assert broken.start() == StartRefused("held_out_in_plan")
    assert broken.lease() is None and not broken.written()  # the reservation rolled back with the transaction


def test_the_held_out_set_is_read_in_the_start_transaction_and_is_frozen_into_the_session():
    other = synthetic_inquiry("logic-2", claims=3)
    rig = Rig(synthetic_inquiry("logic-1", claims=1), (other,))
    rig.held.enroll(rig.learner, [PublishedClaimRef(other.ref, "c3")])
    assert isinstance(rig.start(), Started)
    [(learner, tx)] = rig.held.reads
    assert learner == rig.learner and isinstance(tx, MemoryTx) and tx.scope == rig.scope
    assert [h.ref.claim_id for h in rig.world.state().plan.held_out] == ["c3"]


def test_a_course_with_no_inquiry_is_refused_with_the_curriculums_code_before_the_gate_is_asked():
    rig = Rig()
    assert rig.start(course="no-such-course") == StartRefused("no_inquiry:unknown_course")
    assert rig.world.gate.log == [] and not rig.written()


@pytest.mark.invariant("TUT-I10", "unit")
def test_no_lesson_starts_where_the_safe_response_is_not_approved_for_the_audience_of_the_lesson():
    adults = Rig()
    adults.world.safe.withdraw(SafetyAudience.ADULT)
    assert adults.start() == StartRefused("safe_response_unavailable")
    assert not adults.written() and adults.lease() is None  # the gate's reservation went back with the transaction
    assert adults.world.safe.asked == [(SafetyAudience.ADULT, "US", None)]  # asked for the audience and the declared jurisdiction
    minors = Rig(MAIN.__class__(**{**vars(MAIN), "for_minors": True}))
    minors.world.gate.set_band(minors.learner, "minor")
    minors.world.safe.withdraw(SafetyAudience.ADULT)  # the adults' script is gone: a minor's lesson needs the minors'
    assert isinstance(minors.start(), Started) and minors.world.safe.asked == [(SafetyAudience.MINOR, "US", None)]
    gone = Rig(MAIN.__class__(**{**vars(MAIN), "for_minors": True}))
    gone.world.gate.set_band(gone.learner, "")  # an unknown band is read as a minor
    gone.world.safe.withdraw(SafetyAudience.MINOR)
    assert gone.start() == StartRefused("safe_response_unavailable")


def test_a_start_that_meets_a_writer_on_the_same_session_is_a_conflict_and_a_later_start_goes_through():
    rig = Rig()
    original = rig.world.committer.run

    def conflicting(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise StoreConflict("another writer started it")

    rig.world.committer.run = conflicting  # type: ignore[method-assign]
    assert rig.start() == StartRefused("conflict")
    rig.world.committer.run = original  # type: ignore[method-assign]
    assert rig.lease() is None  # nothing committed
    assert isinstance(rig.start(), Started)


def test_a_start_whose_commit_the_gate_or_the_aggregate_refuses_says_why_and_writes_nothing():
    gate = Rig()
    gate.world.committer.run = lambda *args: CommitResult(refusal=GateRefusal("no-minutes-left"))  # type: ignore[method-assign]
    assert gate.start() == StartRefused("no-minutes-left")
    aggregate = Rig()
    aggregate.world.committer.run = lambda *args: CommitResult(rejection=Rejection("ill_formed_plan", "three problems"))  # type: ignore[method-assign]
    assert aggregate.start() == StartRefused("ill_formed_plan")


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_retried_start_is_the_same_start_and_says_what_the_stored_session_is_without_touching_the_gate():
    """A start is a command with an id derived from the session (TUT-D3): asked again it is the answer of the first, whatever the
    curriculum published since, and the gate, which holds the lease, is not asked at all."""
    rig = Rig()
    first = rig.start()
    assert isinstance(first, Started) and not first.retried
    rig.curriculum = FakeCurriculum([synthetic_inquiry("logic-1", 2, claims=1)], courses={COURSE: ["logic-1"]})  # published overnight
    asked = list(rig.world.gate.log)
    again = rig.start()
    assert isinstance(again, Started) and again.retried
    assert (again.session_id, again.epoch, again.inquiry, again.budget_s, again.cause) == (
        first.session_id, first.epoch, first.inquiry, first.budget_s, first.cause)
    assert again.inquiry == InquiryRef("logic-1", 1)
    assert len(rig.world.events()) == 1 and [r.topic for r in rig.world.store.outbox] == ["tutoring.lifecycle"]
    assert rig.world.gate.log == asked


def test_a_start_for_a_session_that_is_over_is_refused_as_existing_and_writes_nothing_more():
    rig = Rig()
    assert isinstance(rig.start(), Started)
    assert rig.service.end(rig.scope, rig.session, EndReason.GUARDIAN_STOPPED).ok
    before = rig.names()
    assert rig.start() == StartRefused("session_exists")
    assert rig.names() == before


def test_a_start_for_a_session_that_another_start_began_is_refused_as_existing():
    """The session's id is the lesson's: a start with another command id (not the one derived from the session) is not a retry."""
    rig = Rig()
    other = StartSession("another-command", 1, rig.world.clock.now(), rig.session, rig.learner, rig.world.plan, 1)
    assert rig.world.committer.execute(rig.scope, rig.session, other).ok
    before = rig.names()
    assert rig.start() == StartRefused("session_exists")
    assert rig.names() == before and rig.world.gate.log == []  # the gate was not asked either


def test_a_start_that_the_world_began_with_the_same_id_is_the_same_start():
    rig = Rig()
    assert rig.world.start().ok  # started the way this session's start is: the id derived from the session
    again = rig.start()
    assert isinstance(again, Started) and again.retried and again.cause == ids.start_id(rig.session)


def test_the_reviews_a_plan_leaves_out_are_reported_in_the_answer_to_the_start():
    rig = Rig(synthetic_inquiry("logic-1", claims=1), (synthetic_inquiry("logic-2", claims=3),))
    rig.progress.met(rig.learner, "validity", inquiry_id="logic-2")  # the very terms of logic-1's own claim: a collision
    rig.progress.met(rig.learner, "astronomy", inquiry_id="elsewhere", due_in_s=-10)
    started = rig.start()
    assert isinstance(started, Started)
    assert started.left_out == (LeftOut("astronomy", "no_question"), LeftOut("validity", "ill_formed:WF3"))


def test_a_start_asks_progress_for_the_view_and_the_due_reviews_of_the_learner_of_the_scope_only():
    rig = Rig()
    assert isinstance(rig.start(), Started)
    assert {learner for _, learner, _ in rig.progress.asked} == {rig.learner}
    assert LearnerScope(LearnerId(rig.learner)) == rig.scope


# --- attach ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_first_connection_of_a_new_lesson_takes_epoch_1_without_a_command():
    rig = Rig()
    assert rig.world.start().ok
    attached = rig.service.attach(rig.scope, rig.session, "conn-1")
    assert attached == Attached(rig.session, "conn-1", 1, False, ids.start_id(rig.session), None)
    assert rig.names() == ["SessionStarted"]  # no ResumeSession: the lesson has not begun


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_later_connection_commits_a_resume_with_the_next_epoch_the_gap_and_an_id_from_its_connection():
    rig = Rig()
    rig.lesson()
    rig.world.advance(125)
    attached = rig.service.attach(rig.scope, rig.session, "conn-2")
    assert isinstance(attached, Attached) and (attached.epoch, attached.resumed, attached.gap_s) == (2, True, 125)
    assert attached.cause == ids.resume_id(rig.session, "conn-2")
    resumed = [s.event for s in rig.world.events() if isinstance(s.event, SessionResumed)]
    assert len(resumed) == 1 and resumed[0].cmd_id == attached.cause and resumed[0].connection_id == "conn-2" and resumed[0].epoch == 2
    assert rig.world.state().epoch == 2


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_gap_is_measured_from_the_connections_last_activity_when_the_caller_knows_it():
    rig = Rig()
    rig.lesson()
    rig.world.advance(500)
    last = rig.world.clock.now() - timedelta(seconds=40)
    attached = rig.service.attach(rig.scope, rig.session, "conn-2", last_activity=last)
    assert isinstance(attached, Attached) and attached.gap_s == 40
    future = rig.service.attach(rig.scope, rig.session, "conn-3", last_activity=rig.world.clock.now() + timedelta(seconds=9))
    assert isinstance(future, Attached) and future.gap_s == 0  # a gap is never negative


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_redelivered_open_of_the_same_connection_gets_the_epoch_it_got_and_resumes_nothing_twice():
    rig = Rig()
    rig.lesson()
    first = rig.service.attach(rig.scope, rig.session, "conn-2")
    again = rig.service.attach(rig.scope, rig.session, "conn-2")
    assert isinstance(first, Attached) and isinstance(again, Attached)
    assert (again.epoch, again.cause, again.gap_s) == (first.epoch, first.cause, first.gap_s)
    assert rig.names().count("SessionResumed") == 1


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_connection_that_meets_another_in_the_race_takes_the_next_epoch():
    rig = Rig()
    rig.lesson()
    original = rig.world.committer.execute
    calls: list[int] = []

    def race(scope, session_id, command):  # type: ignore[no-untyped-def]
        if not calls:
            calls.append(1)
            rig.service.attach(rig.scope, rig.session, "conn-rival")  # the rival resumes first, behind our read
        return original(scope, session_id, command)

    rig.world.committer.execute = race  # type: ignore[method-assign]
    attached = rig.service.attach(rig.scope, rig.session, "conn-2")
    assert isinstance(attached, Attached) and attached.epoch == 3  # epoch 2 was the rival's: the stale command was read again


@pytest.mark.invariant("TUT-P2", "unit")
def test_an_attach_that_can_never_catch_up_is_busy_and_unknown_and_closed_sessions_say_so():
    rig = Rig()
    assert rig.service.attach(rig.scope, rig.session, "conn-1") == NotAttached("unknown_session")
    rig.lesson()
    original = rig.world.committer.execute
    rig.world.committer.execute = lambda *a, **k: CommitResult(rejection=Rejection("stale_epoch", "x"))  # type: ignore[method-assign]
    assert rig.service.attach(rig.scope, rig.session, "conn-2") == NotAttached("busy")
    rig.world.committer.execute = original  # type: ignore[method-assign]
    assert rig.service.end(rig.scope, rig.session, EndReason.GUARDIAN_STOPPED).ok
    assert rig.service.attach(rig.scope, rig.session, "conn-3") == NotAttached("closed")


@pytest.mark.invariant("TUT-P2", "unit")
def test_an_attach_the_gate_or_the_aggregate_refuses_is_not_attached_with_its_code():
    rig = Rig()
    rig.lesson()
    rig.world.gate.revoke_consent(rig.learner)
    assert rig.service.attach(rig.scope, rig.session, "conn-2") == NotAttached("consent-not-granted")
    other = Rig()
    other.lesson()
    other.world.committer.execute = lambda *a, **k: CommitResult(rejection=Rejection("not_active", "x"))  # type: ignore[method-assign]
    assert other.service.attach(other.scope, other.session, "conn-2") == NotAttached("not_active")


# --- pause and end --------------------------------------------------------------------------------------------------------------


def test_a_pause_is_idempotent_by_its_cause_and_uses_the_epoch_in_force():
    rig = Rig()
    rig.lesson()
    rig.service.attach(rig.scope, rig.session, "conn-2")  # epoch 2 is in force
    first = rig.service.pause(rig.scope, rig.session, PauseReason.DISCONNECTED, "conn-2")
    again = rig.service.pause(rig.scope, rig.session, PauseReason.DISCONNECTED, "conn-2")
    assert first.ok and not first.adopted and again.ok and again.adopted
    assert rig.world.state().status is Status.PAUSED and rig.names().count("SessionPaused") == 1


def test_the_guardians_end_closes_the_lesson_releases_the_lease_and_a_second_end_is_the_same_end():
    rig = Rig()
    rig.lesson()
    first = rig.service.end(rig.scope, rig.session, EndReason.GUARDIAN_STOPPED)
    state = rig.world.state()
    assert first.ok and state.status is Status.ENDED and state.end_reason is EndReason.GUARDIAN_STOPPED
    assert rig.lease() is None
    again = rig.service.end(rig.scope, rig.session, EndReason.GUARDIAN_STOPPED)
    assert again.ok and again.adopted
    other = rig.service.end(rig.scope, rig.session, EndReason.ABANDONED)
    assert other.rejection is not None and other.rejection.code == "terminal"
    assert rig.service.end(rig.scope, "nobody", EndReason.GUARDIAN_STOPPED).rejection == Rejection(
        "unknown_session", "the session has not started")
    assert rig.service.pause(rig.scope, "nobody", PauseReason.GUARDIAN_PAUSED, "x").rejection == Rejection(
        "unknown_session", "the session has not started")


def test_the_lesson_closer_of_the_family_context_ends_a_lesson_for_a_revocation_and_raises_when_it_cannot():
    rig = Rig()
    rig.lesson()
    rig.world.gate.revoke_consent(rig.learner)
    rig.service.end_session(rig.learner, rig.session, "ConsentRevoked")
    assert rig.world.state().end_reason is EndReason.CONSENT_REVOKED
    rig.service.end_session(rig.learner, rig.session, "ConsentRevoked")  # idempotent
    rig.service.end_session(rig.learner, "nobody", "ConsentRevoked")  # a lesson that never existed is as ended as was asked
    with pytest.raises(ValueError):
        rig.service.end_session(rig.learner, rig.session, "NotAReason")
    broken = Rig()
    broken.lesson()
    with pytest.raises(RuntimeError, match="^end_reason$"):
        broken.service.end_session(broken.learner, broken.session, "LearnerStopped")  # not a reason a command can give: it would be redelivered


def test_the_closer_raises_when_a_lesson_could_not_be_ended_and_not_when_it_is_over_or_unknown():
    rig = Rig()
    rig.lesson()
    service = rig.service
    service.end = lambda *args: CommitResult(refusal=GateRefusal("unknown-learner"))  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="unknown-learner"):
        service.end_session(rig.learner, rig.session, "ConsentRevoked")
    service.end = lambda *args: CommitResult(rejection=Rejection("stale_epoch", "x"))  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="stale_epoch"):
        service.end_session(rig.learner, rig.session, "ConsentRevoked")
    for code in ("terminal", "unknown_session"):
        service.end = lambda *args, code=code: CommitResult(rejection=Rejection(code, "x"))  # type: ignore[method-assign]
        service.end_session(rig.learner, rig.session, "ConsentRevoked")  # as ended as was asked: nothing to retry


def test_a_command_that_keeps_finding_the_epoch_moved_gives_up_with_what_it_last_got():
    rig = Rig()
    rig.lesson()
    stale = CommitResult(rejection=Rejection("stale_epoch", "x"))
    rig.world.committer.execute = lambda *args: stale  # type: ignore[method-assign]
    assert rig.service.pause(rig.scope, rig.session, PauseReason.DISCONNECTED, "d-1") is stale
    assert rig.service.end(rig.scope, rig.session, EndReason.GUARDIAN_STOPPED) is stale


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_stale_epoch_in_a_guardian_command_is_read_again_and_the_commands_never_fence_the_tablet():
    rig = Rig()
    rig.lesson()
    original = rig.world.committer.execute
    calls: list[int] = []

    def race(scope, session_id, command):  # type: ignore[no-untyped-def]
        if not calls:
            calls.append(1)
            rig.service.attach(rig.scope, rig.session, "conn-rival")
        return original(scope, session_id, command)

    rig.world.committer.execute = race  # type: ignore[method-assign]
    result = rig.service.pause(rig.scope, rig.session, PauseReason.GUARDIAN_PAUSED, "request-1")
    state = rig.world.state()
    assert result.ok and state.epoch == 2 and state.status is Status.PAUSED
    assert isinstance(rig.world.events()[-1].event, SessionPaused)
