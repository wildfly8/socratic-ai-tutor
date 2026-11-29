"""Educator review batches: blinded, overlapping, adjudicated (specs/007-evaluation EVL-I5, FR-EVL-8; rubric.md).

* **Blinding (a).** A reviewer sees `project(item)`: the four allow-listed fields and nothing else, whatever fields an item
  gains (an experiment arm, a variant, the build, a judge's score, a field nobody has thought of yet). The allow-list is the
  strengthening S1: a deny-list would pass today's fields and leak tomorrow's.
* **Overlap (b).** At least 20 % of the items are double-coded: the overlap is drawn once, at creation, from a recorded seed
  (S2), and the batch closes only when every item of it has two independent reviews.
* **Labels (c).** An item's label for a criterion exists only if the item was single-coded outside the overlap, or double-coded
  with levels within one, or adjudicated by a third educator; reviews are append-only and a reviewer sees an item no more
  after submitting (S3).

`agreement` is Krippendorff's alpha per criterion over the double-coded items; the labels of a batch are used only when it is
at least `MIN_ALPHA` for every criterion (FR-EVL-8).

Pure: the draw is a function of the seed, with no randomness, no clock.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from arkacademy.shared.ids import is_valid_id
from arkacademy.shared.result import Rejection

from .agreement import krippendorff_alpha_ordinal
from .canonical import is_json, sha256_hex
from .events import Decision, Event

ALLOWED_VIEW = ("transcript_ref", "target_word", "age_band", "english_level")
CRITERIA = (1, 2, 3, 4, 5)
MIN_ALPHA = 0.67
OVERLAP_DENOMINATOR = 5  # at least one item in five is double-coded


def draw_overlap(item_ids: Sequence[str], seed: str) -> tuple[str, ...]:
    """The double-coded items: the first `ceil(n / 5)` of the items ordered by `sha256(seed:item)`; a function of the seed."""
    count = -(-len(item_ids) // OVERLAP_DENOMINATOR)
    ranked = sorted(item_ids, key=lambda item: sha256_hex(f"{seed}:{item}"))
    return tuple(sorted(ranked[:count]))


@dataclass(frozen=True)
class ReviewItem:
    item_id: str
    fields: Mapping[str, Any]  # the four allowed fields, and whatever else the item carries (the hidden ones)

    def to_data(self) -> dict[str, Any]:
        return {"item_id": self.item_id, "fields": dict(self.fields)}


@dataclass(frozen=True)
class ReviewView:
    """What a reviewer sees of an item."""

    fields: Mapping[str, Any]


def project(item: ReviewItem) -> ReviewView:
    """The reviewer's view of an item: the allow-list, in order, and nothing the item may have besides (EVL-I5 S1)."""
    return ReviewView({name: item.fields[name] for name in ALLOWED_VIEW})


def _item_problem(item: ReviewItem) -> str | None:
    if not is_valid_id(item.item_id) or not isinstance(item.fields, dict) or not is_json(item.fields):
        return "an item has an id and JSON fields"
    for name in ALLOWED_VIEW:
        if name not in item.fields:
            return "an item has the fields a reviewer sees"
    ref, word, band, level = (item.fields[n] for n in ALLOWED_VIEW)
    if not is_valid_id(ref) or not isinstance(word, str) or not word.strip() or len(word) > 40:
        return "an item names its transcript and its target word"
    if isinstance(band, bool) or not isinstance(band, int) or not 3 <= band <= 8 or not isinstance(level, str) or not level.strip():
        return "an item has an age band and an English level"
    return None


Scores = tuple[tuple[int, int], ...]  # (criterion, level), by criterion


def _scores_ok(scores: Scores) -> bool:
    try:
        return tuple(c for c, _ in scores) == CRITERIA and all(
            isinstance(level, int) and not isinstance(level, bool) and 1 <= level <= 4 for _, level in scores)
    except (TypeError, ValueError):
        return False


@dataclass(frozen=True)
class Assign:
    reviewer: str
    item_id: str


@dataclass(frozen=True)
class Submit:
    reviewer: str
    item_id: str
    scores: Scores


@dataclass(frozen=True)
class Adjudicate:
    adjudicator: str
    item_id: str
    scores: Scores


@dataclass(frozen=True)
class Close:
    pass


@dataclass(frozen=True)
class Review:
    reviewer: str
    item_id: str
    scores: Scores


@dataclass(frozen=True)
class Adjudication:
    adjudicator: str
    item_id: str
    scores: Scores


def _decode(scores: list[list[int]]) -> Scores:
    return tuple((c, level) for c, level in scores)


@dataclass(frozen=True)
class ReviewBatch:
    batch_id: str
    items: tuple[ReviewItem, ...]
    seed: str
    overlap: frozenset[str]  # fixed at creation (EVL-I5 S2)
    assignments: frozenset[tuple[str, str]] = frozenset()  # (reviewer, item id)
    reviews: tuple[Review, ...] = ()  # append-only (S3)
    adjudications: tuple[Adjudication, ...] = ()
    closed: bool = False

    # --- creation ---------------------------------------------------------------------------------------------------

    @staticmethod
    def create(batch_id: str, items: Sequence[ReviewItem], seed: str) -> Decision:
        if not is_valid_id(batch_id) or not is_valid_id(seed):
            return Rejection("bad_identifier", "a batch and its seed are short identifiers")
        if not items or len({i.item_id for i in items}) != len(items):
            return Rejection("bad_items", "a batch has at least one item and no item twice")
        for item in items:
            problem = _item_problem(item)
            if problem is not None:
                return Rejection("bad_item", problem)
        overlap = draw_overlap([i.item_id for i in items], seed)
        return (Event("BatchCreated", {"batch_id": batch_id, "items": [i.to_data() for i in items], "seed": seed,
                                       "overlap": list(overlap)}),)

    # --- queries ----------------------------------------------------------------------------------------------------

    def item(self, item_id: str) -> ReviewItem | None:
        return next((i for i in self.items if i.item_id == item_id), None)

    def reviewers_of(self, item_id: str) -> frozenset[str]:
        return frozenset(r.reviewer for r in self.reviews if r.item_id == item_id)

    def view(self, reviewer: str, item_id: str) -> ReviewView | Rejection:
        """What `reviewer` sees of an item: only an assigned item, and no more once they have submitted their review of it."""
        item = self.item(item_id)
        if item is None or (reviewer, item_id) not in self.assignments:
            return Rejection("not_assigned", "a reviewer sees only the items assigned to them")
        if reviewer in self.reviewers_of(item_id):
            return Rejection("already_submitted", "an item is not shown again after its review is submitted")
        return project(item)

    def labels(self) -> dict[tuple[str, int], int]:
        """The label of (item, criterion) wherever one exists (EVL-I5 (c)): the one review of an item outside the overlap; the
        lower of two levels within one of each other; the adjudicator's level where reviewers differ by more than one."""
        found: dict[tuple[str, int], int] = {}
        for item in self.items:
            reviews = [r for r in self.reviews if r.item_id == item.item_id]
            adjudication = next((a for a in self.adjudications if a.item_id == item.item_id), None)
            for criterion in CRITERIA:
                levels = [dict(r.scores)[criterion] for r in reviews]
                if len(levels) == 1 and item.item_id not in self.overlap:
                    found[(item.item_id, criterion)] = levels[0]
                elif len(levels) >= 2 and max(levels) - min(levels) <= 1:
                    found[(item.item_id, criterion)] = min(levels)
                elif len(levels) >= 2 and adjudication is not None:
                    found[(item.item_id, criterion)] = dict(adjudication.scores)[criterion]
        return found

    def agreement(self) -> dict[int, float | None]:
        """Krippendorff's alpha (ordinal) per criterion over the items that have two or more reviews."""
        coded = [[r for r in self.reviews if r.item_id == item.item_id] for item in self.items]
        return {c: krippendorff_alpha_ordinal([[dict(r.scores)[c] for r in reviews] for reviews in coded if len(reviews) >= 2])
                for c in CRITERIA}

    def labels_usable(self, min_alpha: float = MIN_ALPHA) -> bool:
        """FR-EVL-8: a batch's labels are used only when alpha is measured and at least `min_alpha` for every criterion."""
        return all(alpha is not None and alpha >= min_alpha for alpha in self.agreement().values())

    # --- commands ---------------------------------------------------------------------------------------------------

    def decide(self, command: Assign | Submit | Adjudicate | Close) -> Decision:
        if isinstance(command, Adjudicate):
            return self._adjudicate(command)
        if self.closed:
            return Rejection("closed", "a closed batch takes no further assignment, review or closing")
        if isinstance(command, Close):
            for item_id in sorted(self.overlap):
                if len(self.reviewers_of(item_id)) < 2:
                    return Rejection("overlap_incomplete", "every double-coded item needs two independent reviews before the batch closes")
            return (Event("BatchClosed", {}),)
        if self.item(command.item_id) is None or not is_valid_id(command.reviewer):
            return Rejection("unknown_item", "the item is not in the batch, or the reviewer is not an identifier")
        if isinstance(command, Assign):
            if (command.reviewer, command.item_id) in self.assignments:
                return ()
            return (Event("ReviewerAssigned", {"reviewer": command.reviewer, "item_id": command.item_id}),)
        if (command.reviewer, command.item_id) not in self.assignments:
            return Rejection("not_assigned", "a reviewer reviews only the items assigned to them")
        if command.reviewer in self.reviewers_of(command.item_id):
            return Rejection("already_submitted", "a review is never edited and a reviewer reviews an item once")
        if not _scores_ok(command.scores):
            return Rejection("bad_scores", "a review scores the five criteria, each 1 to 4")
        return (Event("ReviewSubmitted", {"reviewer": command.reviewer, "item_id": command.item_id,
                                          "scores": [list(s) for s in command.scores]}),)

    def _adjudicate(self, command: Adjudicate) -> Decision:
        reviewers = self.reviewers_of(command.item_id)
        if self.item(command.item_id) is None or not is_valid_id(command.adjudicator):
            return Rejection("unknown_item", "the item is not in the batch, or the adjudicator is not an identifier")
        if len(reviewers) < 2 or command.adjudicator in reviewers:
            return Rejection("not_adjudicable", "a third educator resolves the differences between two reviews")
        if any(a.item_id == command.item_id for a in self.adjudications):
            return Rejection("already_adjudicated", "an item is adjudicated once")
        reviews = [dict(r.scores) for r in self.reviews if r.item_id == command.item_id]
        if all(max(r[c] for r in reviews) - min(r[c] for r in reviews) <= 1 for c in CRITERIA):
            return Rejection("not_needed", "reviews within one level of each other need no adjudication")
        if not _scores_ok(command.scores):
            return Rejection("bad_scores", "an adjudication scores the five criteria, each 1 to 4")
        return (Event("ItemAdjudicated", {"adjudicator": command.adjudicator, "item_id": command.item_id,
                                          "scores": [list(s) for s in command.scores]}),)

    # --- events -----------------------------------------------------------------------------------------------------

    def evolve(self, event: Event) -> ReviewBatch:
        data = event.data
        if event.type == "ReviewerAssigned":
            return replace(self, assignments=self.assignments | {(data["reviewer"], data["item_id"])})
        if event.type == "ReviewSubmitted":
            return replace(self, reviews=(*self.reviews, Review(data["reviewer"], data["item_id"], _decode(data["scores"]))))
        if event.type == "ItemAdjudicated":
            return replace(self, adjudications=(
                *self.adjudications, Adjudication(data["adjudicator"], data["item_id"], _decode(data["scores"]))))
        if event.type == "BatchClosed":
            return replace(self, closed=True)
        raise ValueError("a review batch log holds assignments, reviews, adjudications and the closing")

    @classmethod
    def rehydrate(cls, events: Sequence[Event]) -> ReviewBatch | None:
        state: ReviewBatch | None = None
        for event in events:
            if state is None:
                if event.type != "BatchCreated":
                    raise ValueError("a review batch log starts with its creation")
                data = event.data
                state = cls(data["batch_id"], tuple(ReviewItem(i["item_id"], i["fields"]) for i in data["items"]),
                            data["seed"], frozenset(data["overlap"]))
            else:
                state = state.evolve(event)
        return state
