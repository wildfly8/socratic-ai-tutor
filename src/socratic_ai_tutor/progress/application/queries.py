"""What `001-tutoring`'s lesson assembly reads from progress: the words due for review and the learner's progress (FR-LRN-4;
specs/001-tutoring contracts/ports.md `ProgressPort`). Read-only: one snapshot, no gate lock, nothing written.

A learner whose consent is not active is served nothing: no lesson can start for them (FAM-I3), and the progress of a child whose
guardian withdrew consent is not offered to the tutor.
"""

from __future__ import annotations

from socratic_ai_tutor.progress.contracts import ItemRef, ProgressView, WordProgress
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from socratic_ai_tutor.shared.clock import Clock

from .ports import ProgressUnitOfWork, drop_reason


class ProgressQueries:
    def __init__(self, uow: ProgressUnitOfWork, clock: Clock) -> None:
        self._uow = uow
        self._clock = clock

    async def _read(self, learner_id: str) -> LearnerProgress | None:
        async with self._uow.begin(learner_id, read_only=True) as tx:
            if drop_reason(tx.token) is not None:
                return None
            return await tx.load()

    async def due_reviews(self, learner_id: str, limit: int = 2) -> list[ItemRef]:
        progress = await self._read(learner_id)
        if progress is None:
            return []
        return [ItemRef(word.item_id, word.item_version) for word in progress.due(self._clock.now(), limit)]

    async def progress_view(self, learner_id: str) -> ProgressView:
        progress = await self._read(learner_id)
        if progress is None:
            return ProgressView(learner_id, ())
        return ProgressView(learner_id, tuple(
            WordProgress(item, word.last_version, word.state.value, word.box, word.last_at, word.next_at)  # type: ignore[arg-type]
            for item, word in sorted(progress.words.items())))
