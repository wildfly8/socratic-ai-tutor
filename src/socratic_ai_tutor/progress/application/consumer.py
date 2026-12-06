"""The evidence consumer: a handler of the outbox relay (specs/002-learner-progress LRN-D5, FR-LRN-1, FR-LRN-5; LRN-P1).

Every delivery is handled in one transaction that holds the learner gate's share lock (FAM-P1): the gate is read inside it, every
record of the event is applied with set semantics (LRN-I1, so duplicates and any arrival order are harmless), and the
`processed_events` row is written with them, so that an event that credits several concepts takes effect wholly or not at all
(A5). A learner whose consent is not active gets nothing applied and nothing read; the drop is recorded without the learner (nothing
about a learner is written after consent ends). A crash inside the transaction, between two records of one event as well, commits
nothing and the relay redelivers (A3).

The consumer asks the gate in every transaction and keeps no token between deliveries: a revocation or deletion that committed
before this transaction began is seen by it (S2). The learner's zone, which the local day of a record is counted in, is asked of the
`LearnerZones` port after the gate, for the deliveries that are decoded.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum

from socratic_ai_tutor.progress.domain.evidence import Evidence, SessionFact
from socratic_ai_tutor.progress.domain.progress import ApplyResult, LearnerProgress
from socratic_ai_tutor.shared.ids import is_valid_id

from .intake import (
    EVIDENCE_TOPIC,
    LIFECYCLE_TOPIC,
    ConfiguredZone,
    Delivery,
    Dropped,
    Ignored,
    decode_evidence,
    decode_session,
    is_ignored,
)
from .ports import DELETED, Handled, LearnerZones, ProcessedRecord, ProgressTransaction, ProgressUnitOfWork, drop_reason

_HANDLED = {ApplyResult.APPLIED: Handled.APPLIED, ApplyResult.DUPLICATE: Handled.DUPLICATE, ApplyResult.CONFLICT: Handled.CONFLICT}


@dataclass(frozen=True)
class DeliveryResult:
    handled: Handled
    reason: str | None = None  # the code of a drop


class DeletionResult(Enum):
    PURGED = "purged"
    NOT_DELETED = "not_deleted"  # the gate is not `Deleted`: nothing was purged (S4)
    INVALID = "invalid"


def _handled_of(results: list[ApplyResult]) -> Handled:
    """How an event ended, from how each of its records did: a conflict is never hidden by another record's success, and an event that
    changed anything is applied."""
    if ApplyResult.CONFLICT in results:
        return Handled.CONFLICT
    return Handled.APPLIED if ApplyResult.APPLIED in results else Handled.DUPLICATE


class EvidenceConsumer:
    def __init__(self, uow: ProgressUnitOfWork, zones: LearnerZones | None = None) -> None:
        self._uow = uow
        self._zones: LearnerZones = ConfiguredZone() if zones is None else zones  # UTC until `004` publishes the learner's zone (LRN-Q4)
        self._counts: Counter[str] = Counter()

    @property
    def counts(self) -> dict[str, int]:
        """How many deliveries ended each way: counts, never content."""
        return dict(self._counts)

    async def handle(self, delivery: Delivery) -> DeliveryResult:
        if delivery.topic not in (EVIDENCE_TOPIC, LIFECYCLE_TOPIC):
            return self._counted(DeliveryResult(Handled.DROPPED, "unknown_topic"))
        if not (is_valid_id(delivery.learner_id) and is_valid_id(delivery.event_id)):
            return self._counted(DeliveryResult(Handled.DROPPED, "malformed"))  # no transaction for a row that names no one
        async with self._uow.begin(delivery.learner_id) as tx:
            result, record = await self._process(tx, delivery)
            if record is not None:
                await tx.record_processed(record)
        return self._counted(result)  # counted once it is committed

    async def _process(self, tx: ProgressTransaction, delivery: Delivery) -> tuple[DeliveryResult, ProcessedRecord | None]:
        reason = drop_reason(tx.token)
        if reason is not None:
            return self._dropped(delivery, reason, learner=None)
        if is_ignored(delivery):
            return DeliveryResult(Handled.IGNORED), None
        zone = await self._zones.zone_of(delivery.learner_id)
        decoded = decode_evidence(delivery, zone) if delivery.topic == EVIDENCE_TOPIC else decode_session(delivery, zone)
        if isinstance(decoded, Ignored):
            return DeliveryResult(Handled.IGNORED), None
        if isinstance(decoded, Dropped):
            return self._dropped(delivery, decoded.reason, learner=delivery.learner_id)
        progress, applied = self._apply(await tx.load(), decoded)
        if ApplyResult.APPLIED in applied:
            await tx.save(progress)  # the whole event, with the processed row below, in this one transaction (A5)
        handled = _handled_of(applied)
        return DeliveryResult(handled), ProcessedRecord(delivery.event_id, delivery.topic, handled, None, delivery.learner_id)

    @staticmethod
    def _apply(progress: LearnerProgress, decoded: SessionFact | tuple[Evidence, ...]) -> tuple[LearnerProgress, list[ApplyResult]]:
        """Apply a session fact, or the records of one event one after the other, each taking the next version."""
        if isinstance(decoded, SessionFact):
            progress, result = progress.apply_session(decoded)
            return progress, [result]
        results = []
        for record in decoded:
            progress, result = progress.apply_evidence(record)
            results.append(result)
        return progress, results

    @staticmethod
    def _dropped(delivery: Delivery, reason: str, *, learner: str | None) -> tuple[DeliveryResult, ProcessedRecord]:
        record = ProcessedRecord(delivery.event_id, delivery.topic, Handled.DROPPED, reason, learner)
        return DeliveryResult(Handled.DROPPED, reason), record

    def _counted(self, result: DeliveryResult) -> DeliveryResult:
        self._counts[result.handled.value] += 1
        if result.reason is not None:
            self._counts[f"{result.handled.value}:{result.reason}"] += 1
        return result

    async def handle_deletion(self, learner_id: str) -> DeletionResult:
        """`family.deletion`: purge the learner's evidence, state, session facts, reports and processed rows (FR-LRN-5), once the gate
        says the learner is `Deleted` (S4); a purge on any other word is refused, because it would destroy a learner's progress."""
        if not is_valid_id(learner_id):
            return DeletionResult.INVALID
        async with self._uow.begin(learner_id) as tx:
            if tx.token.consent_status != DELETED:
                self._counts["purge_refused"] += 1
                return DeletionResult.NOT_DELETED
            await tx.purge()
        self._counts["purged"] += 1
        return DeletionResult.PURGED
