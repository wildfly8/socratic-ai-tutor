"""Class sessions into the exposure index (specs/008-outcomes OUT-D30, OUT-I4 read with class sessions, FR-OUT-15; T062).

`ClassExposureConsumer.apply` takes the class session as `011`'s class events give it (`ClassSessions`, `ClassSessionFact`) and
writes, for each child on the roster, the session into that child's ledger: in one transaction that holds the child's lock
(exclusively, the roster in ascending order, as the administration and the job do) and reads the child gate under its share lock. A
child who is not enrolled and active, or whose consent no longer covers research, gets nothing written (FAM-P1; data minimization).
The ledger has set semantics, so applying the same fact again, or a later fact of the same session, changes nothing that was already
written (the first record stands, `ApplyResult`); a close that was not known before is added.

The ledger is a derived cache, as for the lessons: the administration of a delayed item reads the authoritative session index and
that wins (OUT-I4 S3).
"""

from __future__ import annotations

from collections import Counter

from arkacademy.outcomes.domain.class_exposure import ClassSessionFact, Presence, child_fact
from arkacademy.outcomes.domain.enrollment import EnrollmentStatus
from arkacademy.outcomes.domain.exposure import ApplyResult

from .exposure import NO_RESEARCH_CONSENT, NOT_ACTIVE, NOT_ENROLLED
from .ports import ChildGateReader, OutcomesTransaction, OutcomesUnitOfWork, consent_from_token


class ClassExposureConsumer:
    def __init__(self, uow: OutcomesUnitOfWork, gate: ChildGateReader) -> None:
        self._uow, self._gate = uow, gate
        self._counts: Counter[str] = Counter()

    @property
    def counts(self) -> dict[str, int]:
        """How many roster entries ended each way: counts, never content."""
        return dict(self._counts)

    async def apply(self, fact: ClassSessionFact) -> dict[str, str]:
        """Write the class session into the ledger of each roster child; the result says, for each child id, what happened to it."""
        outcome: dict[str, str] = {}
        async with self._uow.begin() as tx:
            for presence in sorted(fact.roster, key=lambda p: p.child_id):
                child_id = presence.child_id
                await tx.lock_child(child_id, exclusive=True)
                enrollment = await tx.enrollment_of(child_id)
                if enrollment is None:
                    outcome[child_id] = NOT_ENROLLED
                elif enrollment.status is not EnrollmentStatus.ACTIVE:
                    outcome[child_id] = NOT_ACTIVE
                elif not consent_from_token(await self._gate.token(child_id)).covers_research():
                    outcome[child_id] = NO_RESEARCH_CONSENT
                else:
                    outcome[child_id] = await self._write(tx, child_id, fact, presence)
        self._counts.update(outcome.values())
        return outcome

    async def _write(self, tx: OutcomesTransaction, child_id: str, fact: ClassSessionFact, presence: Presence) -> str:
        ledger = await tx.ledger(child_id)
        theirs = child_fact(fact, presence)
        ledger, applied = ledger.started(theirs.session_id, theirs.words, theirs.concealed, presence.joined_at)
        if applied is not ApplyResult.CONFLICT and theirs.closed_at is not None:
            ledger, closed = ledger.closed(theirs.session_id, theirs.closed_at)
            applied = closed if applied is ApplyResult.DUPLICATE else applied
        if applied is ApplyResult.APPLIED:
            await tx.save_ledger(child_id, ledger)
        return applied.value
