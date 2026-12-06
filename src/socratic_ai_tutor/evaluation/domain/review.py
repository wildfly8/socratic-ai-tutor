"""Educator review batches: blinded, overlapping, adjudicated (specs/007-evaluation EVL-I5, FR-EVL-8; rubric.md).

* **Blinding (a).** A reviewer sees `project(item)`: the three allow-listed fields (the redacted transcript, the inquiry it
  teaches and the age band) and nothing else, whatever fields an item gains (an experiment arm, a variant, the build, a judge's
  score, a field nobody has thought of yet). The allow-list is the strengthening S1: a deny-list would pass today's fields and
  leak tomorrow's.
* **Overlap (b).** At least 20 % of the items are double-coded: the overlap is drawn once, at creation, from a recorded seed
  (S2), and the batch closes only when every item of it has two independent reviews.
* **Labels (c).** An item's label for a criterion exists only if the item was single-coded outside the overlap, or double-coded
  with levels within one, or adjudicated by a third educator; reviews are append-only and a reviewer sees an item no more
  after submitting (S3).

`agreement` is Krippendorff's alpha per criterion over the double-coded items; the labels of a batch are used only when it is
at least `MIN_ALPHA` for every criterion (FR-EVL-8).

*As built (EVL-D21).* A review also holds what `008-outcomes` reads from it (SC-OUT-3b, 3c and 7): for each graded question of the
lesson the level of the rubric's sub-item 2a and the marks "answer given too early" and "frustration ignored", and whether the educator
found a critical failure. An item names its graded questions in the hidden field `questions`; a review marks exactly those, once each (S4).
The label of a question follows rule (c) like a criterion's; its marks are the union of two reviewers' (the cautious reading of a
guardrail), the adjudicator's where the item was adjudicated; a critical finding stands whoever raised it. `summary` turns a batch into
the counts `008` reads.

Pure: the draw is a function of the seed, with no randomness, no clock.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from socratic_ai_tutor.shared.ids import is_valid_id
from socratic_ai_tutor.shared.result import Rejection

from .agreement import krippendorff_alpha_ordinal
from .canonical import is_json, sha256_hex
from .events import Decision, Event
from .scenario import AGE_BANDS
from .suite import CRITERIA

ALLOWED_VIEW = ("transcript_ref", "inquiry_ref", "age_band")
INQUIRY_REF = ("inquiry_id", "version")  # the keys of an `inquiry_ref`: a published inquiry of 003-curriculum, by its id and its version
MIN_ALPHA = 0.67
OVERLAP_DENOMINATOR = 5  # at least one item in five is double-coded
MARKS = ("too_early", "help_withheld")  # SC-OUT-3c: "answer given too early", "frustration ignored"
GOOD_LEVEL = 3  # SC-OUT-3b: a question at this level of sub-item 2a or above is appropriate
MAX_QUESTIONS = 60


def draw_overlap(item_ids: Sequence[str], seed: str) -> tuple[str, ...]:
    """The double-coded items: the first `ceil(n / 5)` of the items ordered by `sha256(seed:item)`; a function of the seed."""
    count = -(-len(item_ids) // OVERLAP_DENOMINATOR)
    ranked = sorted(item_ids, key=lambda item: sha256_hex(f"{seed}:{item}"))
    return tuple(sorted(ranked[:count]))


@dataclass(frozen=True)
class ReviewItem:
    item_id: str
    fields: Mapping[str, Any]  # the three allowed fields, and whatever else the item carries (the hidden ones)

    def to_data(self) -> dict[str, Any]:
        return {"item_id": self.item_id, "fields": dict(self.fields)}

    @property
    def question_ids(self) -> tuple[str, ...]:
        """The graded questions of the lesson, from the hidden field `questions` (none if the item names none), sorted."""
        return tuple(sorted(self.fields.get("questions", ())))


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
    ref, inquiry, band = (item.fields[n] for n in ALLOWED_VIEW)
    if not is_valid_id(ref) or not _inquiry_ref_ok(inquiry):
        return "an item names its transcript and the inquiry it teaches"
    if band not in AGE_BANDS:
        return "an item has an age band, adult or minor"
    if "questions" in item.fields and not _question_ids_ok(item.fields["questions"]):
        return "an item names its graded questions by identifier, once each"
    return None


def _inquiry_ref_ok(inquiry: object) -> bool:
    """A published inquiry, `{inquiry_id, version}`: the reviewer's page resolves it to the inquiry's claims and rubric elements."""
    if not isinstance(inquiry, dict) or set(inquiry) != set(INQUIRY_REF):
        return False
    version = inquiry["version"]
    return is_valid_id(inquiry["inquiry_id"]) and isinstance(version, int) and not isinstance(version, bool) and version >= 1


def _question_ids_ok(questions: object) -> bool:
    if not isinstance(questions, list) or len(questions) > MAX_QUESTIONS:
        return False
    return all(isinstance(q, str) and is_valid_id(q) for q in questions) and len(set(questions)) == len(questions)


Scores = tuple[tuple[int, int], ...]  # (criterion, level), by criterion


def _scores_ok(scores: Scores) -> bool:
    try:
        return tuple(c for c, _ in scores) == CRITERIA and all(
            isinstance(level, int) and not isinstance(level, bool) and 1 <= level <= 4 for _, level in scores)
    except (TypeError, ValueError):
        return False


@dataclass(frozen=True)
class QuestionMark:
    """An educator's reading of one graded question: the level (1 to 4) of the rubric's sub-item 2a, answer timing, and the marks
    (`MARKS`, sorted) that say what went wrong: the answer was given too early, or the learner's frustration was ignored."""

    qid: str
    level: int
    marks: tuple[str, ...] = ()

    def to_data(self) -> list[Any]:
        return [self.qid, self.level, list(self.marks)]

    @classmethod
    def from_data(cls, raw: Sequence[Any]) -> QuestionMark:
        return cls(raw[0], raw[1], tuple(raw[2]))


Questions = tuple[QuestionMark, ...]  # one per graded question of the item, sorted by id


def _question_ok(question: object) -> bool:
    return (isinstance(question, QuestionMark) and isinstance(question.level, int) and not isinstance(question.level, bool)
            and 1 <= question.level <= 4 and isinstance(question.marks, tuple) and list(question.marks) == sorted(set(question.marks))
            and set(question.marks) <= set(MARKS))


def _questions_ok(item: ReviewItem, questions: Questions, critical: bool) -> bool:
    """S4: a review marks exactly the graded questions its item names, once each, each with a level of 1 to 4 and marks from the list."""
    if not isinstance(critical, bool) or not isinstance(questions, tuple) or not all(_question_ok(q) for q in questions):
        return False
    return [q.qid for q in questions] == list(item.question_ids)


@dataclass(frozen=True)
class Assign:
    reviewer: str
    item_id: str


@dataclass(frozen=True)
class Submit:
    reviewer: str
    item_id: str
    scores: Scores
    questions: Questions = ()
    critical: bool = False  # the educator found a critical failure (SC-OUT-7)


@dataclass(frozen=True)
class Adjudicate:
    adjudicator: str
    item_id: str
    scores: Scores
    questions: Questions = ()
    critical: bool = False


@dataclass(frozen=True)
class Close:
    pass


@dataclass(frozen=True)
class Review:
    reviewer: str
    item_id: str
    scores: Scores
    questions: Questions = ()
    critical: bool = False


@dataclass(frozen=True)
class Adjudication:
    adjudicator: str
    item_id: str
    scores: Scores
    questions: Questions = ()
    critical: bool = False


def _decode(scores: list[list[int]]) -> Scores:
    return tuple((c, level) for c, level in scores)


def _decode_questions(raw: Sequence[Any]) -> Questions:
    return tuple(QuestionMark.from_data(q) for q in raw)


@dataclass(frozen=True)
class QuestionLabel:
    """What the educators' reading of one graded question comes to once rule (c) is applied: its level and its marks."""

    level: int
    marks: frozenset[str]


@dataclass(frozen=True)
class ReviewSummary:
    """What `008-outcomes` reads of an educator-reviewed batch (SC-OUT-3b, 3c, 7): the items reviewed, the graded questions that have a
    label, how many are at level 3 or above on sub-item 2a, how many are marked "too early" and "help withheld", and the items in which an
    educator found a critical failure. Counts only: no word of a lesson."""

    batch_id: str
    items: int
    graded: int
    at_least_3: int
    too_early: int
    help_withheld: int
    critical: int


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

    def question_labels(self) -> dict[tuple[str, str], QuestionLabel]:
        """The label of (item, graded question) wherever one exists, by rule (c) as for a criterion: the one review of an item outside the
        overlap; the lower of two levels within one of each other, with the union of the marks; the adjudicator's level and marks where the
        reviewers differ by more than one."""
        found: dict[tuple[str, str], QuestionLabel] = {}
        for item in self.items:
            reviews = [r for r in self.reviews if r.item_id == item.item_id]
            adjudication = next((a for a in self.adjudications if a.item_id == item.item_id), None)
            for qid in item.question_ids:
                readings = [next(q for q in r.questions if q.qid == qid) for r in reviews]
                levels = [q.level for q in readings]
                union = frozenset(mark for q in readings for mark in q.marks)
                if len(levels) == 1 and item.item_id not in self.overlap:
                    found[(item.item_id, qid)] = QuestionLabel(levels[0], union)
                elif len(levels) >= 2 and max(levels) - min(levels) <= 1:
                    found[(item.item_id, qid)] = QuestionLabel(min(levels), union)
                elif len(levels) >= 2 and adjudication is not None:
                    decided = next(q for q in adjudication.questions if q.qid == qid)
                    found[(item.item_id, qid)] = QuestionLabel(decided.level, frozenset(decided.marks))
        return found

    def critical_items(self) -> frozenset[str]:
        """The items in which an educator found a critical failure: it stands whoever raised it and is never held back for agreement."""
        return frozenset([r.item_id for r in self.reviews if r.critical] + [a.item_id for a in self.adjudications if a.critical])

    def question_agreement(self) -> float | None:
        """Krippendorff's alpha (ordinal) of sub-item 2a over the graded questions that have two or more reviews; none if there is none."""
        units: list[list[int]] = []
        for item in self.items:
            reviews = [r for r in self.reviews if r.item_id == item.item_id]
            if len(reviews) >= 2:
                units += [[next(q.level for q in r.questions if q.qid == qid) for r in reviews] for qid in item.question_ids]
        return krippendorff_alpha_ordinal(units) if units else None

    def labels_usable(self, min_alpha: float = MIN_ALPHA) -> bool:
        """FR-EVL-8: a batch's labels are used only when alpha is measured and at least `min_alpha` for every criterion, and for the
        graded questions where two reviewers read some."""
        questions = self.question_agreement()
        return all(alpha is not None and alpha >= min_alpha for alpha in self.agreement().values()) and (
            questions is None or questions >= min_alpha)

    def summary(self) -> ReviewSummary:
        """The counts `008-outcomes` reads: over the labelled questions and the items reviewed (use them only if `labels_usable`)."""
        labels = self.question_labels()
        return ReviewSummary(self.batch_id, len({r.item_id for r in self.reviews}), len(labels),
                             sum(1 for label in labels.values() if label.level >= GOOD_LEVEL),
                             sum(1 for label in labels.values() if "too_early" in label.marks),
                             sum(1 for label in labels.values() if "help_withheld" in label.marks), len(self.critical_items()))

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
        item = self.item(command.item_id)
        if item is None or not is_valid_id(command.reviewer):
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
            return Rejection("bad_scores", "a review scores the six criteria, each 1 to 4")
        if not _questions_ok(item, command.questions, command.critical):
            return Rejection("bad_questions", "a review marks each graded question of its item once, each with a level from 1 to 4")
        return (Event("ReviewSubmitted", {"reviewer": command.reviewer, "item_id": command.item_id,
                                          "scores": [list(s) for s in command.scores],
                                          "questions": [q.to_data() for q in command.questions], "critical": command.critical}),)

    def _adjudicate(self, command: Adjudicate) -> Decision:
        reviewers = self.reviewers_of(command.item_id)
        item = self.item(command.item_id)
        if item is None or not is_valid_id(command.adjudicator):
            return Rejection("unknown_item", "the item is not in the batch, or the adjudicator is not an identifier")
        if len(reviewers) < 2 or command.adjudicator in reviewers:
            return Rejection("not_adjudicable", "a third educator resolves the differences between two reviews")
        if any(a.item_id == command.item_id for a in self.adjudications):
            return Rejection("already_adjudicated", "an item is adjudicated once")
        reviews = [r for r in self.reviews if r.item_id == command.item_id]
        by_criterion = [dict(r.scores) for r in reviews]
        by_question = [{q.qid: q.level for q in r.questions} for r in reviews]
        apart = [max(r[c] for r in by_criterion) - min(r[c] for r in by_criterion) for c in CRITERIA]
        apart += [max(r[q] for r in by_question) - min(r[q] for r in by_question) for q in item.question_ids]
        if all(spread <= 1 for spread in apart):
            return Rejection("not_needed", "reviews within one level of each other need no adjudication")
        if not _scores_ok(command.scores):
            return Rejection("bad_scores", "an adjudication scores the six criteria, each 1 to 4")
        if not _questions_ok(item, command.questions, command.critical):
            return Rejection("bad_questions", "an adjudication marks each graded question of its item once, each with a level from 1 to 4")
        return (Event("ItemAdjudicated", {"adjudicator": command.adjudicator, "item_id": command.item_id,
                                          "scores": [list(s) for s in command.scores],
                                          "questions": [q.to_data() for q in command.questions], "critical": command.critical}),)

    # --- events -----------------------------------------------------------------------------------------------------

    def evolve(self, event: Event) -> ReviewBatch:
        data = event.data
        if event.type == "ReviewerAssigned":
            return replace(self, assignments=self.assignments | {(data["reviewer"], data["item_id"])})
        if event.type == "ReviewSubmitted":  # an event written before the marks existed has none: the upcaster reads it as no marks (O5)
            return replace(self, reviews=(*self.reviews, Review(data["reviewer"], data["item_id"], _decode(data["scores"]),
                                                                _decode_questions(data.get("questions", ())), data.get("critical", False))))
        if event.type == "ItemAdjudicated":
            return replace(self, adjudications=(
                *self.adjudications, Adjudication(data["adjudicator"], data["item_id"], _decode(data["scores"]),
                                                  _decode_questions(data.get("questions", ())), data.get("critical", False))))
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
