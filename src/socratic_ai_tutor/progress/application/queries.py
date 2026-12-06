"""What `001-tutoring`'s session assembly reads from progress: the concepts due for review and the learner's progress (FR-LRN-4;
specs/001-tutoring contracts/ports.md `ProgressPort`; specs/002-learner-progress contracts/progress-api.md). Read-only: one
snapshot, no gate lock, nothing written.

A learner whose consent is not active is served nothing: no session can start for them (FAM-I3), and the progress of a learner who
withdrew consent is not offered to the tutor.
"""

from __future__ import annotations

from typing import Literal

from socratic_ai_tutor.curriculum.contracts import ConceptRef
from socratic_ai_tutor.progress.contracts import ConceptProgress, ConceptStateName, ProgressView
from socratic_ai_tutor.progress.domain.concept import ConceptSnapshot, ConceptState, Confidence, confidence
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.shared.clock import Clock

from .ports import ProgressUnitOfWork, drop_reason

_STATES: dict[ConceptState, ConceptStateName] = {
    ConceptState.MET: "Met", ConceptState.PRACTICING: "Practicing", ConceptState.UNDERSTOOD: "Understood"}
_CONFIDENCES: dict[Confidence, Literal["low", "high"]] = {Confidence.LOW: "low", Confidence.HIGH: "high"}


def concept_progress(concept_id: str, snapshot: ConceptSnapshot) -> ConceptProgress:
    """The published form of the snapshot of a concept with evidence; a snapshot without an inquiry or a schedule is not one."""
    if snapshot.last_inquiry is None or snapshot.box is None or snapshot.last_at is None or snapshot.next_at is None:
        raise ValueError("a concept with evidence has an inquiry and a schedule")
    inquiry_id, inquiry_version = snapshot.last_inquiry
    return ConceptProgress(concept_id, inquiry_id, inquiry_version, _STATES[snapshot.state], _CONFIDENCES[confidence(snapshot)],
                           snapshot.box, snapshot.last_at, snapshot.next_at)


class ProgressQueries:
    def __init__(self, uow: ProgressUnitOfWork, clock: Clock) -> None:
        self._uow = uow
        self._clock = clock

    async def _read(self, learner_id: str) -> LearnerProgress | None:
        async with self._uow.begin(learner_id, read_only=True) as tx:
            if drop_reason(tx.token) is not None:
                return None
            return await tx.load()

    async def due_reviews(self, learner_id: str, limit: int = 2) -> list[ConceptRef]:
        progress = await self._read(learner_id)
        if progress is None:
            return []
        return [ConceptRef(due.concept_id) for due in progress.due(self._clock.now(), limit)]

    async def progress_view(self, learner_id: str) -> ProgressView:
        progress = await self._read(learner_id)
        if progress is None:
            return ProgressView(learner_id, ())
        return ProgressView(
            learner_id,
            tuple(concept_progress(concept_id, snapshot) for concept_id, snapshot in sorted(progress.concepts.items())),
            {inquiry: tuple(sorted(claims)) for inquiry, claims in sorted(progress.resolved_claims().items())})
