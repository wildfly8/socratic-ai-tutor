"""The evidence consumer: a handler of the outbox relay (specs/002-learner-progress LRN-D5, FR-LRN-1, FR-LRN-5; LRN-P1).

Every delivery is handled in one transaction that holds the child gate's share lock (FAM-P1): the gate is read inside it, the
record is applied with set semantics (LRN-I1, so duplicates and any arrival order are harmless), and the `processed_events` row
is written with it. A learner whose consent is not active gets nothing applied; the drop is recorded without the learner (nothing
about a child is written after consent ends). A crash inside the transaction commits nothing and the relay redelivers (A3).

The consumer asks the gate in every transaction and keeps no token between deliveries: a revocation or deletion that committed
before this transaction began is seen by it (S2).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import tzinfo
from enum import Enum

from socratic_ai_tutor.progress.domain.evidence import Evidence, LessonFact
from socratic_ai_tutor.progress.domain.progress import ApplyResult
from socratic_ai_tutor.shared.ids import is_valid_id

from .intake import EVIDENCE_TOPIC, LIFECYCLE_TOPIC, Delivery, Dropped, Ignored, decode_evidence, decode_lesson
from .ports import DELETED, Handled, ProcessedRecord, ProgressTransaction, ProgressUnitOfWork, drop_reason

_HANDLED = {ApplyResult.APPLIED: Handled.APPLIED, ApplyResult.DUPLICATE: Handled.DUPLICATE, ApplyResult.CONFLICT: Handled.CONFLICT}


@dataclass(frozen=True)
class DeliveryResult:
    handled: Handled
    reason: str | None = None  # the code of a drop


class DeletionResult(Enum):
    PURGED = "purged"
    NOT_DELETED = "not_deleted"  # the gate is not `Deleted`: nothing was purged (S4)
    INVALID = "invalid"


class EvidenceConsumer:
    def __init__(self, uow: ProgressUnitOfWork, zone: tzinfo) -> None:
        self._uow = uow
        self._zone = zone  # the learners' time zone: the local day of a lesson (Asia/Seoul for the pilot)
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
        if delivery.topic == EVIDENCE_TOPIC:
            decoded: Evidence | LessonFact | Dropped | Ignored = decode_evidence(delivery, self._zone)
        else:
            decoded = decode_lesson(delivery, self._zone)
        if isinstance(decoded, Ignored):
            return DeliveryResult(Handled.IGNORED), None
        if isinstance(decoded, Dropped):
            return self._dropped(delivery, decoded.reason, learner=delivery.learner_id)
        progress = await tx.load()
        if isinstance(decoded, Evidence):
            progress, applied = progress.apply_evidence(decoded)
        else:
            progress, applied = progress.apply_lesson(decoded)
        if applied is ApplyResult.APPLIED:
            await tx.save(progress)
        handled = _HANDLED[applied]
        return DeliveryResult(handled), ProcessedRecord(delivery.event_id, delivery.topic, handled, None, delivery.learner_id)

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
        """`family.deletion`: purge the learner's evidence, state, reports and processed rows (FR-LRN-5), once the gate says the
        child is `Deleted` (S4); a purge on any other word is refused, because it would destroy a child's progress."""
        if not is_valid_id(learner_id):
            return DeletionResult.INVALID
        async with self._uow.begin(learner_id) as tx:
            if tx.token.consent_status != DELETED:
                self._counts["purge_refused"] += 1
                return DeletionResult.NOT_DELETED
            await tx.purge()
        self._counts["purged"] += 1
        return DeletionResult.PURGED
