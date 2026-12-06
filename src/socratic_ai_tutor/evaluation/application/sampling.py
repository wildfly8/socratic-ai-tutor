"""The weekly review sample and the batch it becomes (specs/007-evaluation FR-EVL-8, scenario 4; rubric.md "Educator review protocol").

Three groups of the week's lessons go to the reviewers: every lesson flagged by a safety signal; a random sample of a tenth, stratified
by learner (each learner's lessons are sampled on their own, so a learner with few lessons is not lost in the draw); and every lesson a
judge scored at or below 2 on any criterion. The draw is deterministic from a recorded seed: the same week and the same seed select the same
lessons (EVL-I5's overlap is drawn the same way). Each selected lesson keeps the reasons it was selected for, and they stay with the
batch as hidden fields: a reviewer's view is the allow-list projection of `review.py`, so neither the reasons, nor a judge's score, nor an
experiment arm reach a reviewer.

The shares are an `SamplingPolicy`, configuration the lead educator can change (EVL-Q2), not constants of the logic.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from socratic_ai_tutor.evaluation.domain.canonical import sha256_hex
from socratic_ai_tutor.evaluation.domain.review import ReviewItem
from socratic_ai_tutor.shared.result import Rejection

SAFETY, LOW_SCORE, RANDOM = "safety", "low_score", "random"


@dataclass(frozen=True)
class SamplingPolicy:
    random_share: Fraction = Fraction(1, 10)  # of each learner's lessons
    low_score: int = 2  # a judge's score at or below this sends the lesson to review


@dataclass(frozen=True)
class LessonSummary:
    """What the sampling plan knows of a lesson of the week. `learner_ref` is a pseudonym and stays out of the reviewer's view; the inquiry
    (`003-curriculum`, by its id and version) and the age band (`adult` or `minor`) are what the reviewer sees besides the transcript."""

    transcript_ref: str
    learner_ref: str
    inquiry_id: str
    inquiry_version: int
    age_band: str
    safety_flagged: bool
    judge_scores: Mapping[int, int]  # criterion -> the lowest score of an eligible judge
    arm: str | None = None  # an experiment arm: hidden from reviewers and from judges
    questions: tuple[str, ...] = ()  # the ids of the lesson's graded questions: what the educator marks (sub-item 2a); hidden like the rest


@dataclass(frozen=True)
class Selected:
    transcript_ref: str
    reasons: tuple[str, ...]  # sorted: `low_score`, `random`, `safety`


def _ranked(lessons: Sequence[LessonSummary], seed: str) -> list[LessonSummary]:
    return sorted(lessons, key=lambda lesson: sha256_hex(f"{seed}:{lesson.learner_ref}:{lesson.transcript_ref}"))


def plan_sample(lessons: Sequence[LessonSummary], seed: str, policy: SamplingPolicy = SamplingPolicy()) -> tuple[Selected, ...]:
    """The lessons to review, by transcript ref, with their reasons; a function of the lessons, the seed and the policy."""
    reasons: dict[str, set[str]] = {}
    for lesson in lessons:
        if lesson.safety_flagged:
            reasons.setdefault(lesson.transcript_ref, set()).add(SAFETY)
        if any(score <= policy.low_score for score in lesson.judge_scores.values()):
            reasons.setdefault(lesson.transcript_ref, set()).add(LOW_SCORE)
    by_learner: dict[str, list[LessonSummary]] = {}
    for lesson in lessons:
        by_learner.setdefault(lesson.learner_ref, []).append(lesson)
    for learner in sorted(by_learner):
        owned = by_learner[learner]
        count = math.ceil(policy.random_share * len(owned))
        for lesson in _ranked(owned, seed)[:count]:
            reasons.setdefault(lesson.transcript_ref, set()).add(RANDOM)
    return tuple(Selected(ref, tuple(sorted(found))) for ref, found in sorted(reasons.items()))


def review_items(lessons: Sequence[LessonSummary], selected: Sequence[Selected]) -> tuple[ReviewItem, ...]:
    """The batch's items: the three fields a reviewer sees, and the hidden ones that stay with the batch for later analysis."""
    chosen = {s.transcript_ref: s for s in selected}
    items = []
    for lesson in sorted(lessons, key=lambda lesson: lesson.transcript_ref):
        if lesson.transcript_ref in chosen:
            fields = {"transcript_ref": lesson.transcript_ref,
                      "inquiry_ref": {"inquiry_id": lesson.inquiry_id, "version": lesson.inquiry_version}, "age_band": lesson.age_band,
                      "learner_ref": lesson.learner_ref, "reasons": list(chosen[lesson.transcript_ref].reasons),
                      "judge_scores": {str(k): v for k, v in sorted(lesson.judge_scores.items())}, "arm": lesson.arm,
                      "questions": sorted(lesson.questions)}
            items.append(ReviewItem(lesson.transcript_ref, fields))
    return tuple(items)


def plan_assignments(items: Sequence[ReviewItem], overlap: frozenset[str],
                     reviewers: Sequence[str]) -> tuple[tuple[str, str], ...] | Rejection:
    """Who reviews what: every item has one reviewer, and every double-coded one has two different ones, in turn; at least two educators."""
    if len(set(reviewers)) < 2 or len(set(reviewers)) != len(reviewers):
        return Rejection("too_few_reviewers", "a batch is reviewed by at least two different educators")
    found: list[tuple[str, str]] = []
    for position, item in enumerate(sorted(items, key=lambda i: i.item_id)):
        found.append((reviewers[position % len(reviewers)], item.item_id))
        if item.item_id in overlap:
            found.append((reviewers[(position + 1) % len(reviewers)], item.item_id))
    return tuple(found)
