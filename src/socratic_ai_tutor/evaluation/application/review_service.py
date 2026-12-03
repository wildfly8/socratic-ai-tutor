"""Educator review over the event store: the use cases behind the review page (specs/007-evaluation FR-EVL-8, EVL-I5).

The page itself is out of scope (a minimal authenticated form for educators, EVL-D10); what it calls is here. `serve_view` is the one
function that hands an item to a reviewer, and it returns exactly the allow-listed fields of `review.project`: whatever a batch holds
besides (the reasons it was sampled, a judge's score, an experiment arm, the learner's pseudonym) never leaves the store through it.
`usable_labels` hands out the batch's labels only when Krippendorff's alpha is measured and at least 0.67 for every criterion
(FR-EVL-8); until then a batch's labels are not evidence. `educator_scores` turns usable labels into the scores of a run.

A review also carries what `008-outcomes` reads (EVL-D21): the educator's mark of each graded question of the item (the level of the
rubric's sub-item 2a and the marks "too early" and "help withheld") and whether a critical failure was found. `usable_summary` hands out a
closed batch's counts only when its labels are usable, and `review_summaries` those of every such batch: what `008`'s acceptance reads
(SC-OUT-3b, 3c, 7).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from socratic_ai_tutor.evaluation.domain.results import Score
from socratic_ai_tutor.evaluation.domain.review import (
    MIN_ALPHA,
    Adjudicate,
    Assign,
    Close,
    QuestionMark,
    Questions,
    ReviewBatch,
    ReviewItem,
    ReviewSummary,
    Scores,
    Submit,
)
from socratic_ai_tutor.shared.result import Rejection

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


def normalized(questions: Sequence[QuestionMark]) -> Questions:
    """The marks as the aggregate takes them: by question id, each question's marks sorted without repeats. The page may send them in the
    order of the transcript; a question marked twice stays twice, and the aggregate refuses it."""
    return tuple(sorted((QuestionMark(q.qid, q.level, tuple(sorted(set(q.marks)))) for q in questions), key=lambda q: q.qid))


async def submit(store: EventStore, batch_id: str, reviewer: str, item_id: str, scores: Scores, at: datetime,
                 questions: Sequence[QuestionMark] = (), critical: bool = False) -> ReviewBatch | Rejection:
    return await _command(store, batch_id, Submit(reviewer, item_id, scores, normalized(questions), critical), at)


async def adjudicate(store: EventStore, batch_id: str, adjudicator: str, item_id: str, scores: Scores, at: datetime,
                     questions: Sequence[QuestionMark] = (), critical: bool = False) -> ReviewBatch | Rejection:
    return await _command(store, batch_id, Adjudicate(adjudicator, item_id, scores, normalized(questions), critical), at)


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


async def usable_summary(store: EventStore, batch_id: str, min_alpha: float = MIN_ALPHA) -> ReviewSummary | Rejection:
    """The counts of a closed batch whose labels may be used (FR-EVL-8); a batch still open, or one whose reviewers do not agree enough,
    has none to give: partial or contested marks are not evidence (constitution X)."""
    batch = await load_batch(store, batch_id)
    if batch is None:
        return Rejection("unknown_stream", "there is no such batch")
    if not batch.closed:
        return Rejection("not_closed", "a batch's results are read when it is closed")
    if not batch.labels_usable(min_alpha):
        return Rejection("labels_unusable", "the reviewers' agreement is not measured or is below the threshold for a criterion")
    return batch.summary()


async def review_summaries(store: EventStore, min_alpha: float = MIN_ALPHA) -> tuple[ReviewSummary, ...]:
    """The summary of every educator-reviewed batch that may be used, by batch id: what `008-outcomes` reads. Absent is absent: a batch
    that is open or contested is left out, never guessed."""
    found = [await usable_summary(store, batch_id, min_alpha) for batch_id in await store.stream_ids("review_batch")]
    return tuple(summary for summary in found if isinstance(summary, ReviewSummary))


def educator_scores(batch_id: str, labels: Mapping[tuple[str, int], int]) -> tuple[Score, ...]:
    """The labels as scores of a run: `rubric.<criterion>` from the educators of the batch, in a stable order."""
    reviewer = f"{EDUCATORS}:{batch_id}"
    return tuple(Score(item, f"rubric.{criterion}", float(level), "educator", None, reviewer)
                 for (item, criterion), level in sorted(labels.items()))


def judge_educator_pairs(labels: Mapping[tuple[str, int], int], judged: Mapping[tuple[str, int], int],
                         criterion: int) -> tuple[tuple[int, int], ...]:
    """The (judge level, educator level) pairs of one criterion over the transcripts both scored: the week's overlap for the drift alarm."""
    return tuple((judged[key], labels[key]) for key in sorted(labels) if key[1] == criterion and key in judged)
