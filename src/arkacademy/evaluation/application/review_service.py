"""Educator review over the event store: the use cases behind the review page (specs/007-evaluation FR-EVL-8, EVL-I5).

The page itself is out of scope (a minimal authenticated form for educators, EVL-D10); what it calls is here. `serve_view` is the one
function that hands an item to a reviewer, and it returns exactly the allow-listed fields of `review.project`: whatever a batch holds
besides (the reasons it was sampled, a judge's score, an experiment arm, the learner's pseudonym) never leaves the store through it.
`usable_labels` hands out the batch's labels only when Krippendorff's alpha is measured and at least 0.67 for every criterion
(FR-EVL-8); until then a batch's labels are not evidence. `educator_scores` turns usable labels into the scores of a run.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from arkacademy.evaluation.domain.results import Score
from arkacademy.evaluation.domain.review import (
    MIN_ALPHA,
    Adjudicate,
    Assign,
    Close,
    ReviewBatch,
    ReviewItem,
    Scores,
    Submit,
)
from arkacademy.shared.result import Rejection

from .ports import EventStore, StreamId
from .streams import create_stream, run_command

EDUCATORS = "educators"


def batch_stream(batch_id: str) -> StreamId:
    return StreamId("review_batch", batch_id)


async def load_batch(store: EventStore, batch_id: str) -> ReviewBatch | None:
    events, _ = await store.load(batch_stream(batch_id))
    return ReviewBatch.rehydrate(events)


async def create_batch(store: EventStore, batch_id: str, items: Sequence[ReviewItem], seed: str, at: datetime) -> ReviewBatch | Rejection:
    decision = ReviewBatch.create(batch_id, items, seed)
    if isinstance(decision, Rejection):
        return decision
    created = await create_stream(store, batch_stream(batch_id), decision, at)
    if isinstance(created, Rejection):
        return created
    batch = ReviewBatch.rehydrate(created)
    assert batch is not None
    return batch


async def _command(store: EventStore, batch_id: str, command: Assign | Submit | Adjudicate | Close,
                   at: datetime) -> ReviewBatch | Rejection:
    done = await run_command(store, batch_stream(batch_id), ReviewBatch.rehydrate, lambda batch: batch.decide(command), at)
    if isinstance(done, Rejection):
        return done
    batch = await load_batch(store, batch_id)
    assert batch is not None
    return batch


async def assign(store: EventStore, batch_id: str, reviewer: str, item_id: str, at: datetime) -> ReviewBatch | Rejection:
    return await _command(store, batch_id, Assign(reviewer, item_id), at)


async def submit(store: EventStore, batch_id: str, reviewer: str, item_id: str, scores: Scores,
                 at: datetime) -> ReviewBatch | Rejection:
    return await _command(store, batch_id, Submit(reviewer, item_id, scores), at)


async def adjudicate(store: EventStore, batch_id: str, adjudicator: str, item_id: str, scores: Scores,
                     at: datetime) -> ReviewBatch | Rejection:
    return await _command(store, batch_id, Adjudicate(adjudicator, item_id, scores), at)


async def close_batch(store: EventStore, batch_id: str, at: datetime) -> ReviewBatch | Rejection:
    return await _command(store, batch_id, Close(), at)


async def serve_view(store: EventStore, batch_id: str, reviewer: str, item_id: str) -> dict[str, Any] | Rejection:
    """What the page shows `reviewer` of an item: the allow-listed fields, only for an assigned item they have not reviewed yet."""
    batch = await load_batch(store, batch_id)
    if batch is None:
        return Rejection("unknown_stream", "there is no such batch")
    view = batch.view(reviewer, item_id)
    return view if isinstance(view, Rejection) else dict(view.fields)


async def usable_labels(store: EventStore, batch_id: str,
                        min_alpha: float = MIN_ALPHA) -> dict[tuple[str, int], int] | Rejection:
    """The batch's labels, if its agreement allows using them (FR-EVL-8); otherwise a refusal that names no label."""
    batch = await load_batch(store, batch_id)
    if batch is None:
        return Rejection("unknown_stream", "there is no such batch")
    if not batch.labels_usable(min_alpha):
        return Rejection("labels_unusable", "the reviewers' agreement is not measured or is below the threshold for a criterion")
    return batch.labels()


def educator_scores(batch_id: str, labels: Mapping[tuple[str, int], int]) -> tuple[Score, ...]:
    """The labels as scores of a run: `rubric.<criterion>` from the educators of the batch, in a stable order."""
    reviewer = f"{EDUCATORS}:{batch_id}"
    return tuple(Score(item, f"rubric.{criterion}", float(level), "educator", None, reviewer)
                 for (item, criterion), level in sorted(labels.items()))


def judge_educator_pairs(labels: Mapping[tuple[str, int], int], judged: Mapping[tuple[str, int], int],
                         criterion: int) -> tuple[tuple[int, int], ...]:
    """The (judge level, educator level) pairs of one criterion over the transcripts both scored: the week's overlap for the drift alarm."""
    return tuple((judged[key], labels[key]) for key in sorted(labels) if key[1] == criterion and key in judged)
