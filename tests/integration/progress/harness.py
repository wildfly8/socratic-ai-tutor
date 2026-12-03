"""A progress service wired to in-memory neighbours, for the application-level tests: the consumer, the store, the gate, and the
outbox rows that `001-tutoring` would publish. Synthetic data only."""

from __future__ import annotations

import asyncio
from datetime import timedelta, timezone

from socratic_ai_tutor.progress.adapters.memory import InMemoryProgressStore
from socratic_ai_tutor.progress.application.consumer import EvidenceConsumer
from socratic_ai_tutor.progress.application.intake import EVIDENCE_TOPIC, LIFECYCLE_TOPIC, Delivery
from socratic_ai_tutor.progress.domain.evidence import Evidence, Kind, LessonFact, Outcome
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from tests.integration.progress.fakes import AuditedUnitOfWork, FakeGate, FaultPlan
from tests.property.progress.strategies import LEARNER

KST = timezone(timedelta(hours=9))

# the inverse of intake: what `001` publishes for each evidence outcome (kind, outcome, hint level, grade)
PUBLISHED_AS = {
    (Kind.INTRODUCTION, Outcome.ANSWERED): ("Elicit", "Correct", 1, "Confident"),
    (Kind.INTRODUCTION, Outcome.REVEALED): ("Elicit", "Revealed", 3, None),
    (Kind.RECALL, Outcome.INDEPENDENT): ("Check", "Correct", 0, "Confident"),
    (Kind.RECALL, Outcome.UNVERIFIED): ("Check", "Correct", 0, "Doubtful"),
    (Kind.RECALL, Outcome.SUPPORTED): ("Check", "Correct", 2, "Confident"),
    (Kind.RECALL, Outcome.FAILED): ("Check", "Revealed", 3, None),
}


def evidence_row(e: Evidence, *, learner: str = LEARNER, frus: int = 2) -> Delivery:
    """The `tutoring.evidence` outbox row of a resolved question, as `001` writes it (session-events.md)."""
    kind, outcome, hint, grade = PUBLISHED_AS[(e.kind, e.outcome)]
    payload: dict = {"qid": f"q-{e.event_id}", "objective": {"item_id": e.item_id, "version": e.item_version}, "kind": kind,
                     "step": 3, "outcome": outcome, "hint": hint, "frus": frus}
    if grade is not None:
        payload["grade"] = grade
    return Delivery(EVIDENCE_TOPIC, e.event_id, learner, e.session_id, "QuestionResolved@v1", e.occurred_at, payload)


def closed_row(fact: LessonFact, *, learner: str = LEARNER) -> Delivery:
    status = "Completed" if fact.completed else "Ended"
    return Delivery(LIFECYCLE_TOPIC, fact.event_id, learner, fact.session_id, "SessionClosed@v1", fact.closed_at,
                    {"status": status, "active_s": fact.active_seconds})


class World:
    """The consumer, the store, the gate and a ghost record of what the gate said in each committed transaction."""

    def __init__(self, *, faults: FaultPlan | None = None, zone=KST) -> None:
        self.gate = FakeGate()
        self.store = InMemoryProgressStore(self.gate)
        self.uow = AuditedUnitOfWork(self.store, faults)
        self.consumer = EvidenceConsumer(self.uow, zone)

    async def progress(self, learner: str = LEARNER) -> LearnerProgress:
        async with self.store.begin(learner, read_only=True) as tx:
            return await tx.load()


def run(coroutine):
    return asyncio.run(coroutine)


class FakeLabels:
    """`003-curriculum`'s words for the guardian's text, by item id (synthetic words)."""

    def __init__(self, labels: dict[str, str]) -> None:
        self._labels = labels
        self.calls: list[tuple[str, ...]] = []

    async def labels(self, item_ids):
        self.calls.append(tuple(item_ids))
        return {item: self._labels[item] for item in item_ids if item in self._labels}
