"""T062, T063, T167 (the retention job's port): the job that pauses a lesson nobody is in and abandons one that stays paused, and the
retention of the turn graph's checkpoint threads (specs/001-tutoring FR-TUT-10, FR-TUT-11, TUT-D14, TUT-D17). Synthetic words only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from socratic_ai_tutor.curriculum.contracts.fakes import FakeCurriculum, synthetic_inquiry
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.adapters.memory import MemoryIndex
from socratic_ai_tutor.tutoring.application.assembler import LessonAssembler
from socratic_ai_tutor.tutoring.application.inactivity import InactivityConfig, InactivityJob, JobReport, delete_closed_checkpoints
from socratic_ai_tutor.tutoring.application.ports import CommitResult, IndexRow
from socratic_ai_tutor.tutoring.application.service import LessonService
from socratic_ai_tutor.tutoring.domain import EndReason, PauseReason, SessionPaused, Status
from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import FakeFallbackVerdicts, FakeHeldOut, FakeProgress
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from tests.property.tutoring.factories import SAYS, validity_plan

DAY = 24 * 3600


class Threads:
    """The checkpointer's `delete_thread`, recorded: what the retention job asks of it, `(thread_id, learner_id)`."""

    def __init__(self) -> None:
        self.deleted: list[tuple[str, str]] = []

    def delete_thread(self, thread_id: str, learner_id: str) -> None:
        self.deleted.append((thread_id, learner_id))


class Frozen:
    """The session index as it was read earlier: a second worker that has not seen what the first did (a stale view)."""

    def __init__(self, rows: tuple[IndexRow, ...]) -> None:
        self.rows = rows

    def with_status(self, status: str, updated_before: datetime) -> tuple[IndexRow, ...]:
        return tuple(row for row in self.rows if row.status == status and row.updated_at < updated_before)


class Lesson:
    """A lesson in the world, with the service the job acts through, the index it scans and a threads double."""

    def __init__(self, **config: int) -> None:
        self.world = w = TutoringWorld(validity_plan())
        inquiry = synthetic_inquiry("logic-1", claims=1)
        assembler = LessonAssembler(FakeCurriculum([inquiry], courses={"course-1": ["logic-1"]}), FakeProgress(w.clock), FakeHeldOut(),
                                    FakeFallbackVerdicts())
        self.service = LessonService(w.store, w.committer, assembler, w.gate, w.profiles, w.safe, w.clock)
        self.index, self.threads = MemoryIndex(w.store), Threads()
        self.config = InactivityConfig(**config) if config else None
        assert w.start().ok
        w.run()  # the tutor has asked its first question: the lesson is active and waits for the learner

    @property
    def job(self) -> InactivityJob:
        return InactivityJob(self.index, self.service, self.world.clock, self.config)

    def names(self) -> list[str]:
        return [type(item.event).__name__ for item in self.world.events()]

    def status(self) -> Status:
        return self.world.state().status

    def advance(self, seconds: float) -> None:
        self.world.clock.advance(seconds)

    def complete(self) -> None:
        self.world.run(ScriptedLearner(self.world.says("u-1", SAYS["c-validity"])))
        assert self.status() is Status.COMPLETED

    def sweep(self) -> int:
        return delete_closed_checkpoints(self.index, self.threads, self.world.clock, self.config)


# --- the pause and the abandonment ------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_lesson_with_no_event_for_two_minutes_is_paused_and_one_that_is_not_idle_is_left_alone():
    lesson = Lesson()
    lesson.advance(119)
    assert lesson.job.run() == JobReport()  # not yet
    lesson.advance(1)
    assert lesson.job.run() == JobReport()  # exactly two minutes is not yet more than two minutes
    lesson.advance(1)
    assert lesson.job.run() == JobReport(paused=1)
    assert lesson.names()[-1] == "SessionPaused" and lesson.status() is Status.PAUSED
    paused = [item.event for item in lesson.world.events() if isinstance(item.event, SessionPaused)]
    assert [event.reason for event in paused] == [PauseReason.NO_RESPONSE]
    assert lesson.job.run() == JobReport()  # the lesson is paused: nothing more to do, and a second run is a no-op


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_pause_is_one_command_however_often_the_job_runs_for_one_silence():
    lesson = Lesson()
    lesson.advance(200)
    view = Frozen(lesson.index.with_status("Active", lesson.world.clock.now()))  # what a second worker saw before the first one acted
    assert lesson.job.run().paused == 1
    other = InactivityJob(view, lesson.service, lesson.world.clock)
    assert other.run().failed == ()  # the same pause, derived from the same silence: the lesson adopts it, it does not pause twice
    assert lesson.names().count("SessionPaused") == 1


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_second_silence_is_a_second_pause():
    """The pause's id is derived from the time of the last event: a lesson that was resumed and fell silent again is paused again."""
    lesson = Lesson()
    lesson.advance(200)
    assert lesson.job.run().paused == 1
    attached = lesson.service.attach(lesson.world.scope, lesson.world.session_id, "conn-2")
    assert attached.resumed  # type: ignore[union-attr]
    lesson.advance(200)
    assert lesson.job.run().paused == 1
    assert lesson.names().count("SessionPaused") == 2


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_lesson_paused_for_seven_days_is_abandoned_and_gives_back_its_lease():
    lesson = Lesson()
    w = lesson.world
    assert lesson.service.pause(w.scope, w.session_id, PauseReason.DISCONNECTED, "disconnected-1").ok
    lesson.advance(7 * DAY - 1)
    assert lesson.job.run() == JobReport()
    lesson.advance(1)
    assert lesson.job.run() == JobReport()  # exactly seven days is not yet more than seven days
    lesson.advance(1)
    assert lesson.job.run() == JobReport(ended=1)
    closed = w.state()
    assert closed.status is Status.ENDED and closed.end_reason is EndReason.ABANDONED
    assert w.gate.gate(w.learner_id).lease is None  # the close released it (FAM-D3)
    assert lesson.job.run() == JobReport()


def test_an_active_lesson_is_paused_and_never_abandoned_in_one_run_and_a_paused_one_is_not_paused_again():
    lesson = Lesson()
    lesson.advance(8 * DAY)  # silent for eight days: the lesson is still `Active` in the index
    assert lesson.job.run() == JobReport(paused=1)  # paused first
    assert lesson.status() is Status.PAUSED
    lesson.advance(1)
    assert lesson.job.run() == JobReport()  # the seven days run from the pause, not from the last word


def test_the_periods_of_the_job_are_those_of_its_configuration():
    lesson = Lesson(pause_after_idle_s=30, abandon_after_s=60)
    lesson.advance(31)
    assert lesson.job.run() == JobReport(paused=1)
    lesson.advance(61)
    assert lesson.job.run() == JobReport(ended=1)
    default = InactivityConfig()
    assert (default.pause_after_idle_s, default.abandon_after_s, default.keep_checkpoint_s) == (120, 7 * DAY, DAY)


@pytest.mark.parametrize("bad", [{"pause_after_idle_s": 0}, {"abandon_after_s": -1}, {"keep_checkpoint_s": 0}])
def test_the_periods_of_the_job_are_positive(bad):
    with pytest.raises(ValueError, match="positive"):
        InactivityConfig(**bad)


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_command_the_gate_refuses_is_reported_by_its_code_and_does_not_stop_the_job():
    lesson = Lesson()
    lesson.advance(500)
    lesson.world.gate.revoke_consent(lesson.world.learner_id)
    assert lesson.job.run() == JobReport(failed=("consent-not-granted",))
    assert lesson.status() is Status.ACTIVE


def test_the_job_names_the_codes_of_the_commands_that_were_rejected_and_forgives_a_lesson_that_ended_meanwhile():
    lesson = Lesson()
    lesson.advance(500)
    lesson.service.pause = lambda *args: CommitResult(rejection=Rejection("not_active", "x"))  # type: ignore[method-assign]
    assert lesson.job.run() == JobReport(failed=("not_active",))
    lesson.service.pause = lambda *args: CommitResult(rejection=Rejection("terminal", "x"))  # type: ignore[method-assign]
    assert lesson.job.run() == JobReport()  # as ended as was asked
    lesson.service.pause = lambda *args: CommitResult(rejection=Rejection("stale_epoch", "x"))  # type: ignore[method-assign]
    assert lesson.job.run() == JobReport(failed=("stale_epoch",))


def test_the_job_acts_on_each_lesson_in_its_own_learners_scope():
    lesson = Lesson()
    lesson.advance(500)
    seen: list[tuple[str, str]] = []
    original = lesson.service.pause

    def spy(scope, session_id, reason, cause):  # type: ignore[no-untyped-def]
        seen.append((scope.learner_id, session_id))
        return original(scope, session_id, reason, cause)

    lesson.service.pause = spy  # type: ignore[method-assign]
    assert lesson.job.run().paused == 1
    assert seen == [(lesson.world.learner_id, lesson.world.session_id)]


# --- the retention of the checkpoint threads ---------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_checkpoint_thread_of_an_ended_lesson_is_deleted_a_day_later_and_never_before():
    lesson = Lesson()
    w = lesson.world
    assert lesson.service.end(w.scope, w.session_id, EndReason.GUARDIAN_STOPPED).ok
    lesson.advance(DAY - 1)
    assert lesson.sweep() == 0 and lesson.threads.deleted == []
    lesson.advance(1)
    assert lesson.sweep() == 0  # exactly a day is not yet more than a day
    lesson.advance(1)
    assert lesson.sweep() == 1
    assert lesson.threads.deleted == [(w.session_id, w.learner_id)]  # the thread is the session's, in the learner's scope


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_checkpoint_thread_of_a_completed_lesson_is_deleted_a_day_later_too():
    lesson = Lesson()
    lesson.complete()
    lesson.advance(DAY - 1)
    assert lesson.sweep() == 0
    lesson.advance(2)
    assert lesson.sweep() == 1 and lesson.threads.deleted == [(lesson.world.session_id, lesson.world.learner_id)]


@pytest.mark.invariant("TUT-P2", "unit")
def test_the_checkpoint_of_a_lesson_that_is_not_over_is_kept():
    lesson = Lesson()
    lesson.advance(10 * DAY)
    assert lesson.sweep() == 0  # active and silent: the job pauses it, the retention does not touch it
    assert lesson.job.run() == JobReport(paused=1)
    lesson.advance(10 * DAY)
    assert lesson.status() is Status.PAUSED and lesson.sweep() == 0 and lesson.threads.deleted == []


def test_the_retention_runs_again_over_the_same_lessons_and_asks_again_it_keeps_no_mark():
    """Deleting a thread that has none is a no-op (the checkpointer's contract), so the job keeps no mark of what it deleted: every run asks
    again for every closed lesson that is past retention (known limit; T167 may add a mark if a deployment's volume asks)."""
    lesson = Lesson()
    lesson.complete()
    lesson.advance(2 * DAY)
    assert lesson.sweep() == 1 and lesson.sweep() == 1
    assert lesson.threads.deleted == [(lesson.world.session_id, lesson.world.learner_id)] * 2


def test_the_retention_period_is_that_of_the_configuration():
    lesson = Lesson(keep_checkpoint_s=3600)
    lesson.complete()
    lesson.advance(3599)
    assert lesson.sweep() == 0
    lesson.advance(2)
    assert lesson.sweep() == 1


def test_the_retention_asks_for_each_lesson_in_the_scope_of_the_learner_the_index_row_names():
    old = datetime(2027, 1, 1, tzinfo=UTC)
    rows = (
        IndexRow("session-a", "learner-a", "Completed", old, "plan-1"),
        IndexRow("session-b", "learner-b", "Ended", old, "plan-1"),
        IndexRow("session-c", "learner-c", "Paused", old, "plan-1"),
        IndexRow("session-d", "learner-d", "Active", old, "plan-1"),
        IndexRow("session-e", "learner-e", "Completed", old + timedelta(days=60), "plan-1"),  # closed after the cut
    )
    lesson = Lesson()
    lesson.world.clock.advance(30 * DAY)  # 2027-02-17: the rows of the first four are more than a day old, the fifth is in the future
    assert delete_closed_checkpoints(Frozen(rows), lesson.threads, lesson.world.clock) == 2
    assert sorted(lesson.threads.deleted) == [("session-a", "learner-a"), ("session-b", "learner-b")]
