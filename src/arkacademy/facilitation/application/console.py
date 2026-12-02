"""The teacher console's backend over the class store (specs/011-facilitation contracts/teacher-console-api.md; FAC-D20).

Commands carry the console's idempotency key as their cause (`ids.teacher_id`): a retried request commits the same id and is adopted. The
console's heartbeat (`acknowledge`) is its own command and does not depend on the runner; the view says whether the facilitator is lost
from the runner's own heartbeat, which also does not need the event store.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from arkacademy.facilitation.domain import AcknowledgeTeacher, ApplyTeacherCommand, TeacherAction
from arkacademy.shared.result import Rejection

from . import ids
from .committer import ClassCommitter, Committed
from .ports import ClassStore, Clock
from .projections import console_view


class ConsoleService:
    def __init__(self, store: ClassStore, committer: ClassCommitter, clock: Clock) -> None:
        self._store, self._committer, self._clock = store, committer, clock
        self._heartbeats: dict[str, datetime] = {}

    def runner_heartbeat(self, class_id: str) -> None:
        self._heartbeats[class_id] = self._clock.now()

    def view(self, class_id: str, alerts: tuple[dict[str, Any], ...] = ()) -> dict[str, Any] | None:
        state = self._store.load(class_id)
        if state is None:
            return None
        return console_view(state, now=self._clock.now(), alerts=alerts, runner_heartbeat_at=self._heartbeats.get(class_id),
                            facilitator_lost_after_s=state.plan.params.deadman_s)

    def command(self, class_id: str, teacher: str, action: TeacherAction, idempotency_key: str) -> Committed | Rejection:
        state = self._store.load(class_id)
        if state is None:
            return Rejection("unknown_class", "the class has not opened")
        return self._committer.apply(class_id, ApplyTeacherCommand(ids.teacher_id(class_id, idempotency_key), state.epoch,
                                                                    max(self._clock.now(), state.last_now), teacher, action))

    def acknowledge(self, class_id: str, teacher: str, heartbeat_id: str) -> Committed | Rejection:
        state = self._store.load(class_id)
        if state is None:
            return Rejection("unknown_class", "the class has not opened")
        return self._committer.apply(class_id, AcknowledgeTeacher(ids.command_id(class_id, "ack", heartbeat_id), state.epoch,
                                                                   max(self._clock.now(), state.last_now), teacher))
