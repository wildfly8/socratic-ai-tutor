"""The teacher alert and the class's escalations (specs/005-safety FR-SAF-10, FR-SAF-11, FR-SAF-13, SAF-D24, SAF-D25, SAF-D26, SAF-D28;
invariant SAF-P1 S5, S6, (b'), (c'), (d)).

`ClassEscalationCommit` is this context's part of `011`'s commit of a class's unsafe event: for an **attributed** flag the child gate's
safety block and the outbox row (as `EscalationCommit` does for a lesson); for an **unattributed** flag, and for a console lost in a
breakout, the outbox row alone: nothing here that takes no child id writes a child-keyed row for an unattributed flag (S6).
`ClassEscalationConsumer` opens one incident per source event, however often the row is delivered. `TeacherAlertNotifier` tells the
teacher's console, a notification channel beside the guardian's (`teacher_console`, unique `(incident_id, channel)`), with retries over
30 seconds and then the reviewer (`MarkTeacherAlertFailed`). It sends the general category and, for an attributed flag, the roster
nickname: no transcript, no contact, no child id.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from arkacademy.family.contracts import Tx
from arkacademy.shared.clock import Clock
from arkacademy.shared.ids import IdGenerator
from arkacademy.shared.result import Err

from ..contracts import (
    CLASS_TOPIC,
    AttributedFlag,
    BlockRefused,
    BreakoutAckLost,
    ClassRoster,
    TeacherAlert,
    TeacherConsole,
    UnattributedFlag,
    decode_class_escalation,
)
from ..domain.categories import Channel, alert_category
from ..domain.incident import MarkTeacherAlerted, MarkTeacherAlertFailed, Open, OpenClass, class_opening, opening
from ..domain.notice import AttemptOutcome, NoticeStatus, begin_attempt, finish_attempt, new_notice
from .incidents import Handled, HandledKind, IncidentService
from .ports import DEFAULT_TIMEOUTS, IncidentRepository, NotificationRepository, Outbox, SafetyBlocks, Timeouts, VerdictRepository


class ClassEscalationCommit:
    """`contracts.ClassEscalationRecording`: called by `011` inside the transaction that appends the class's event."""

    def __init__(self, gate: SafetyBlocks, outbox: Outbox) -> None:
        self._gate = gate
        self._outbox = outbox

    def record_attributed(self, tx: Tx, flag: AttributedFlag) -> None:
        refusal = self._gate.set_safety_block(tx, flag.child_id, flag.source_event_id)  # S5: with the class's event, not after it
        if refusal is not None:
            raise BlockRefused(refusal.code)
        self._outbox.add(tx, CLASS_TOPIC, flag.to_payload())

    def record_unattributed(self, tx: Tx, flag: UnattributedFlag) -> None:
        self._outbox.add(tx, CLASS_TOPIC, flag.to_payload())  # S6: no child, so no block; the gate is not even held here

    def record_console_lost(self, tx: Tx, flag: BreakoutAckLost) -> None:
        self._outbox.add(tx, CLASS_TOPIC, flag.to_payload())


class ClassEscalationConsumer:
    """The consumer of `facilitation.escalation`: one incident per class event, however often it is delivered (SAF-P1 S3)."""

    def __init__(self, *, incidents: IncidentRepository, verdicts: VerdictRepository, ids: IdGenerator, clock: Clock) -> None:
        self._incidents = incidents
        self._verdicts = verdicts
        self._ids = ids
        self._clock = clock
        self.rejected = 0  # a count, never the message

    def handle(self, payload: object) -> Handled:
        decoded = decode_class_escalation(payload)
        if isinstance(decoded, Err):
            self.rejected += 1
            return Handled(HandledKind.REJECTED, None)
        flag = decoded.value
        incident_id, now = self._ids.new(), self._clock.now()
        if isinstance(flag, AttributedFlag):
            language = self._language(flag.verdict_id)
            created = self._incidents.create(opening(Open(
                incident_id, flag.source_event_id, flag.child_id, flag.class_id, flag.verdict_id, flag.category, language, now,
                class_id=flag.class_id, room_id=flag.room_id)))
        elif isinstance(flag, UnattributedFlag):
            created = self._incidents.create(class_opening(OpenClass(
                incident_id, flag.source_event_id, flag.class_id, flag.room_id, flag.verdict_id, flag.category,
                self._language(flag.verdict_id), now)))
        else:
            created = self._incidents.create(class_opening(OpenClass(
                incident_id, flag.source_event_id, flag.class_id, flag.room_id, None, None, None, now)))
        if created:
            return Handled(HandledKind.CREATED, incident_id)
        return Handled(HandledKind.DUPLICATE, self._incidents.find_by_source_event(flag.source_event_id))

    def _language(self, verdict_id: str) -> str | None:
        verdict = self._verdicts.get(verdict_id)
        return verdict.language if verdict is not None else None


class AlertStep(Enum):
    SKIPPED = "skipped"  # no such incident, not a class's, or its alert's outcome is already recorded
    ALERTED = "alerted"  # the console acknowledged
    FAILED = "failed"  # the budget is spent or the console refuses: the reviewer is told instead
    RETRY = "retry"
    WAITING = "waiting"
    RACED = "raced"


@dataclass(frozen=True)
class AlertResult:
    step: AlertStep
    incident_id: str


class TeacherAlertNotifier:
    def __init__(
        self, *, incidents: IncidentService, notices: NotificationRepository, roster: ClassRoster, console: TeacherConsole,
        clock: Clock, timeouts: Timeouts = DEFAULT_TIMEOUTS,
    ) -> None:
        self._incidents = incidents
        self._notices = notices
        self._roster = roster
        self._console = console
        self._clock = clock
        self._timeouts = timeouts

    def run_due(self) -> list[AlertResult]:
        """One pass over every incident of a class whose teacher alert has no outcome yet (a scheduler calls this every second or two)."""
        waiting = [s.incident_id for s in self._incidents.states()
                   if s.class_id is not None and s.teacher_alerted_at is None and s.teacher_failed_at is None]
        return [self.process(incident_id) for incident_id in waiting]

    def process(self, incident_id: str) -> AlertResult:
        state = self._incidents.get(incident_id)
        if state is None or state.class_id is None or state.room_id is None or state.teacher_alerted_at or state.teacher_failed_at:
            return AlertResult(AlertStep.SKIPPED, incident_id)
        now = self._clock.now()
        notice = self._notices.ensure(new_notice(incident_id, Channel.TEACHER_CONSOLE, max(state.opened_at, now)))
        if notice.status is NoticeStatus.SENT:  # delivered, but the incident was not told (a crash between the two): repair
            return self._alerted(incident_id, notice.sent_at)
        if notice.status is NoticeStatus.FAILED:
            return self._failed(incident_id, notice.failure)
        claimed = begin_attempt(notice, now)
        if claimed is None:
            return AlertResult(AlertStep.WAITING, incident_id)
        if not self._notices.replace(notice, claimed):
            return AlertResult(AlertStep.RACED, incident_id)
        nickname = self._roster.nickname(state.class_id, state.child_id) if state.child_id is not None else None
        category = "console_lost" if state.category is None else alert_category(state.category)
        # an attributed flag names the child by the roster's nickname; a child the roster cannot name is "unknown speaker": the teacher
        # is told at once all the same (SAF-D24)
        alert = TeacherAlert(incident_id, state.class_id, state.room_id, "attributed" if nickname is not None else "unattributed",
                             nickname, category, state.opened_at)
        outcome = self._send(alert)
        finished = finish_attempt(claimed, outcome, self._clock.now())
        self._notices.replace(claimed, finished)
        if finished.status is NoticeStatus.SENT:
            return self._alerted(incident_id, finished.sent_at)
        if finished.status is NoticeStatus.FAILED:
            return self._failed(incident_id, finished.failure)
        return AlertResult(AlertStep.RETRY, incident_id)

    def _send(self, alert: TeacherAlert) -> AttemptOutcome:
        try:
            return self._console.send(alert, timeout_s=self._timeouts.teacher_console,
                                      idempotency_key=f"{alert.incident_id}:{Channel.TEACHER_CONSOLE.value}")
        except Exception:  # noqa: BLE001  (a typed failure at the boundary: a console that raises is a transient failure)
            return AttemptOutcome.TRANSIENT

    def _alerted(self, incident_id: str, at: datetime | None) -> AlertResult:
        self._incidents.execute(incident_id, MarkTeacherAlerted(at if at is not None else self._clock.now()))
        return AlertResult(AlertStep.ALERTED, incident_id)

    def _failed(self, incident_id: str, reason: str | None) -> AlertResult:
        self._incidents.execute(incident_id, MarkTeacherAlertFailed(reason or "unknown", self._clock.now()))
        return AlertResult(AlertStep.FAILED, incident_id)
