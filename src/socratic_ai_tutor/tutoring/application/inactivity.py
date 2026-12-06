"""The inactivity and abandonment job (specs/001-tutoring FR-TUT-10, FR-TUT-11, TUT-D17; T062) and the retention of
the turn graph's checkpoint threads (TUT-D14; T063).

A lesson does not stay open for ever. The job scans the session index, across learners (a role that may read them all), and acts on each
session through the service, in that learner's own scope:

* an `Active` lesson with no event for `pause_after_idle_s` is paused (`NoResponse`): the silence timer of a worker that died or went away
  cannot leave the learner's lease held by a lesson nobody is in; the pause's id is derived from the last event's time, so running the job
  again is a no-op;
* a `Paused` lesson that has been paused for `abandon_after_s` (seven days) is ended `Abandoned`; its progress stays in `002` (FR-TUT-10).

`delete_closed_checkpoints` deletes the checkpoint threads (the checkpointer's `delete_thread`, a thread's id being the session's, in the
learner's scope that the index row names) of lessons that closed more than 24 hours ago: a checkpoint holds drafts and fragments that the
event store does not keep (minimization, constitution I), and nothing needs it once the lesson is over (TUT-D14). Deleting the thread of
a session that has none is a no-op, so the job may run again over the same sessions, and does so at every run: it keeps no mark of what it
deleted (no column for one, T167 may add it if a deployment's volume asks). Both are functions of a clock and ports; neither reads a
learner's words.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import EndReason, PauseReason

from .ports import CheckpointThreads, CommitResult, IndexRow, SessionIndex
from .service import LessonService


@dataclass(frozen=True)
class InactivityConfig:
    pause_after_idle_s: int = 120  # an active lesson with no event for this long is paused
    abandon_after_s: int = 7 * 24 * 3600  # a paused lesson stays resumable for seven days (TUT-D6)
    keep_checkpoint_s: int = 24 * 3600  # a closed lesson's checkpoint is deleted after 24 hours (TUT-D14)

    def __post_init__(self) -> None:
        if min(self.pause_after_idle_s, self.abandon_after_s, self.keep_checkpoint_s) < 1:
            raise ValueError("the job's periods are positive")


@dataclass(frozen=True)
class JobReport:
    paused: int = 0
    ended: int = 0
    failed: tuple[str, ...] = field(default=())  # codes of the commands that were refused, never a session's content


class InactivityJob:
    def __init__(self, index: SessionIndex, service: LessonService, clock: Clock, config: InactivityConfig | None = None) -> None:
        self._index, self._service, self._clock, self._config = index, service, clock, config or InactivityConfig()

    def run(self) -> JobReport:
        now = self._clock.now()
        paused = ended = 0
        failed: list[str] = []
        for row in self._index.with_status("Active", now - timedelta(seconds=self._config.pause_after_idle_s)):
            result = self._service.pause(_scope(row), row.session_id, PauseReason.NO_RESPONSE, f"idle-{row.updated_at.isoformat()}")
            paused += _tally(result, failed)
        for row in self._index.with_status("Paused", now - timedelta(seconds=self._config.abandon_after_s)):
            result = self._service.end(_scope(row), row.session_id, EndReason.ABANDONED)
            ended += _tally(result, failed)
        return JobReport(paused, ended, tuple(failed))


def _scope(row: IndexRow) -> LearnerScope:
    return LearnerScope(LearnerId(row.learner_id))


def _tally(result: CommitResult, failed: list[str]) -> int:
    if result.refusal is not None:
        failed.append(result.refusal.code)
        return 0
    if result.rejection is not None:
        if result.rejection.code != "terminal":  # a lesson that ended meanwhile is as ended as was asked
            failed.append(result.rejection.code)
        return 0
    return 1


def delete_closed_checkpoints(index: SessionIndex, threads: CheckpointThreads, clock: Clock, config: InactivityConfig | None = None) -> int:
    """Deletes the checkpoint thread of every lesson that closed (`Completed` or `Ended`) more than `keep_checkpoint_s` ago: for how many
    lessons it asked."""
    before = clock.now() - timedelta(seconds=(config or InactivityConfig()).keep_checkpoint_s)
    asked = 0
    for status in ("Completed", "Ended"):
        for row in index.with_status(status, before):
            threads.delete_thread(row.session_id, row.learner_id)
            asked += 1
    return asked
