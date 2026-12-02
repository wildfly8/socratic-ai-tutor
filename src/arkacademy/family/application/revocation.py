"""A change of consent ends the lesson that started under the old one (specs/004-family FAM-P1 (b), liveness).

The gate cuts off every write the moment the change commits (the share and exclusive locks), and a lesson that started
under an earlier consent epoch cannot write under the new one. This closes what is still open: the handler finds the lease
that was taken under an older epoch than the message's and asks `001-tutoring` to end that lesson, whose own close
co-transaction releases the lease. It runs from the outbox, so an interrupted run is redelivered until the lesson is closed,
and it is idempotent: no lease, or a lease of the current epoch (a lesson started after the change), nothing to do.

Since FAM-2026-12-02 (FAM-D29) the lease may be a child's place in a live class: then the handler asks `011-facilitation`
(`ClassParticipation.remove`) to remove that child from the floor and the roster and to release the lease, and the class goes
on for everyone else. A change of consent never ends a class.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from arkacademy.family.application.identity import learner_scope
from arkacademy.family.application.ports import Database, GateRows, LessonCloser, Outbox
from arkacademy.family.contracts import REMOVAL_REASON, ChildDeleted, ClassParticipation, ConsentChanged
from arkacademy.family.domain.child_gate import LeaseKind

END_REASON = "ConsentRevoked"  # `001`'s EndSession reason, for a revocation, a deletion and any change that outdates the lesson


class RevocationHandler:
    def __init__(self, db: Database, gate_rows: GateRows, closer: LessonCloser,
                 participation: ClassParticipation | None = None) -> None:
        self._db = db
        self._gate_rows = gate_rows
        self._closer = closer
        self._participation = participation

    def handle(self, message: object) -> None:
        """Consumes `family.consent` and `family.deletion` messages; anything else is not its business."""
        if isinstance(message, (ConsentChanged, ChildDeleted)):
            self._close_outdated_lesson(message.child_id, message.epoch)

    def _close_outdated_lesson(self, child_id: str, epoch: int) -> None:
        with self._db.begin(scope=learner_scope(child_id)) as tx:
            gate = self._gate_rows.peek(tx, child_id)
        if gate is None or gate.lease is None or gate.lease.consent_epoch >= epoch:
            return
        if gate.lease.kind is LeaseKind.CLASS:
            if self._participation is None:  # a class lease exists only where classes run: not wired is a defect, redelivered
                raise LookupError("a child holds a class lease and no class participation is wired")
            self._participation.remove(child_id, gate.lease.session_id, REMOVAL_REASON)
        else:
            self._closer.end_session(child_id, gate.lease.session_id, END_REASON)


class OutboxRelay:
    """Delivers outbox rows at least once, in order: a row stays pending until every handler of its topic has taken it."""

    def __init__(self, outbox: Outbox, handlers: Mapping[str, Sequence[Callable[[object], None]]]) -> None:
        self._outbox = outbox
        self._handlers = handlers

    def pump(self) -> int:
        """One pass over the pending rows; returns how many were completed. A handler that raises leaves its row pending."""
        completed = 0
        for row in self._outbox.pending():
            try:
                for handler in self._handlers.get(row.topic, ()):
                    handler(row.payload)
            except Exception:  # noqa: BLE001  (a failed delivery is retried by the next pass; nothing is lost)
                continue
            self._outbox.done(row.row_id)
            completed += 1
        return completed
