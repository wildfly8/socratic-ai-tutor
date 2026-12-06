"""A progress service wired to in-memory neighbours, for the application-level tests: the consumer, the store, the gate, and the
outbox rows that `001-tutoring` would publish (`QuestionResolved@v2` and `SessionClosed@v2`). Synthetic data only."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence

from socratic_ai_tutor.progress.adapters.memory import InMemoryProgressStore
from socratic_ai_tutor.progress.application.consumer import EvidenceConsumer
from socratic_ai_tutor.progress.application.intake import (
    EVIDENCE_TOPIC,
    LIFECYCLE_TOPIC,
    QUESTION_RESOLVED,
    SESSION_CLOSED,
    ConfiguredZone,
    Delivery,
)
from socratic_ai_tutor.progress.application.ports import LearnerZones
from socratic_ai_tutor.progress.domain.evidence import Evidence, Outcome, SessionFact
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from tests.integration.progress.fakes import AuditedUnitOfWork, FakeGate, FaultPlan
from tests.property.progress.strategies import LEARNER, ZONE

# the inverse of intake: what `001` publishes for each evidence outcome (outcome, evidence, grade, scaffold level)
PUBLISHED_AS = {
    Outcome.INDEPENDENT: ("Articulated", "Independent", "Confident", 1),
    Outcome.UNVERIFIED: ("Articulated", "Unverified", "Doubtful", 2),
    Outcome.SUPPORTED: ("Articulated", "Supported", "Confident", 3),
    Outcome.EXPLAINED: ("Explained", "Explained", None, 4),
}


def event_row(records: Sequence[Evidence], *, learner: str = LEARNER, frus: int = 2) -> Delivery:
    """The `tutoring.evidence` outbox row of one resolved question, as `001` writes it (session-events.md): one row for the
    question, one concept for each of the records, which share their event, session, claim, outcome and time."""
    first = records[0]
    shared = (first.event_id, first.session_id, first.inquiry_id, first.inquiry_version, first.claim_id, first.outcome, first.occurred_at)
    assert all((r.event_id, r.session_id, r.inquiry_id, r.inquiry_version, r.claim_id, r.outcome, r.occurred_at) == shared for r in records), \
        "the records of one event share everything but the concept"
    outcome, evidence, grade, ladder = PUBLISHED_AS[first.outcome]
    payload: dict = {"qid": f"q-{first.event_id}", "claim": {"inquiry_id": first.inquiry_id, "version": first.inquiry_version,
                                                              "claim_id": first.claim_id},
                     "concepts": [r.concept_id for r in records], "step": 3, "review": False, "outcome": outcome, "evidence": evidence,
                     "ladder": ladder, "follow": 0, "frus": frus}
    if grade is not None:
        payload["grade"] = grade
    return Delivery(EVIDENCE_TOPIC, first.event_id, learner, first.session_id, QUESTION_RESOLVED, first.occurred_at, payload)


def evidence_row(e: Evidence, *, learner: str = LEARNER, frus: int = 2) -> Delivery:
    """The row of a question that credits one concept."""
    return event_row([e], learner=learner, frus=frus)


def closed_row(fact: SessionFact, *, learner: str = LEARNER) -> Delivery:
    status = "Completed" if fact.completed else "Ended"
    payload: dict = {"status": status, "active_s": fact.active_seconds}
    if not fact.completed:
        payload["reason"] = "LearnerStopped"
    return Delivery(LIFECYCLE_TOPIC, fact.event_id, learner, fact.session_id, SESSION_CLOSED, fact.closed_at, payload)


class World:
    """The consumer, the store, the gate and a ghost record of what the gate said in each committed transaction."""

    def __init__(self, *, faults: FaultPlan | None = None, zone=ZONE, zones: LearnerZones | None = None) -> None:
        self.gate = FakeGate()
        self.store = InMemoryProgressStore(self.gate)
        self.uow = AuditedUnitOfWork(self.store, faults)
        self.consumer = EvidenceConsumer(self.uow, ConfiguredZone(zone) if zones is None else zones)

    async def progress(self, learner: str = LEARNER) -> LearnerProgress:
        async with self.store.begin(learner, read_only=True) as tx:
            return await tx.load()


def run(coroutine):
    return asyncio.run(coroutine)


class FakeLabels:
    """`003-curriculum`'s `ConceptLabels` for the report's text, by concept id (synthetic concepts)."""

    def __init__(self, labels: Mapping[str, str]) -> None:
        self._labels = dict(labels)
        self.calls: list[tuple[str, ...]] = []

    async def labels(self, concept_ids: Sequence[str]) -> Mapping[str, str]:
        self.calls.append(tuple(concept_ids))
        return {concept: self._labels[concept] for concept in concept_ids if concept in self._labels}
