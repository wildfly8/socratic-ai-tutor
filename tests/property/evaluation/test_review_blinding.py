"""EVL-I5: blinded, overlapping educator review (specs/007-evaluation invariants.md). Property evidence.

J = P and S1 to S4 (S4, EVL-D21: a review marks exactly the graded questions its item names). pt-init: a new batch has its overlap drawn
from the seed (a fifth of the items at least) and no review. pt-step: from every batch satisfying J (items with any hidden fields, graded
questions, partial reviews, adjudications, closed batches), every command (assign, submit with or without the right marks, adjudicate, close,
view) leads to a batch that satisfies J; a reviewer's view holds exactly the allow-list; a batch closes only with the overlap double-reviewed;
labels of criteria and of questions, and the critical findings, are exactly the ones the rule allows. pt-trace: random runs from creation with
a ghost record of the hidden fields of every item.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule

from socratic_ai_tutor.evaluation.domain.review import (
    ALLOWED_VIEW,
    Adjudicate,
    Assign,
    Close,
    ReviewBatch,
    ReviewView,
    Submit,
    draw_overlap,
)
from socratic_ai_tutor.shared.result import Rejection
from tests.property.evaluation.oracles import (
    i5_critical,
    i5_labels,
    i5_marks_name_the_items_questions,
    i5_p,
    i5_question_labels,
    i5_s,
    i5_view_fields,
    i5_view_has_no_secret,
)
from tests.property.evaluation.strategies import question_choices, review_items, review_states, score_vectors

REVIEWERS = ("rev-1", "rev-2", "rev-3", "lead-1")


def run(batch: ReviewBatch, command) -> tuple[ReviewBatch, bool]:
    decision = batch.decide(command)
    if not isinstance(decision, tuple):
        return batch, False
    for event in decision:
        batch = batch.evolve(event)
    return batch, True


@st.composite
def review_commands(draw, batch: ReviewBatch):
    """A command chosen with the state in mind: usually one that can be accepted (a review by an assigned reviewer who has not
    submitted, with the marks of the item's questions; an adjudication by a third educator), sometimes one that cannot (an unknown item, a
    second review, no assignment, marks that miss a question or name another)."""
    item_ids = [i.item_id for i in batch.items]

    def marks(item_id: str):
        item = batch.item(item_id)
        assert item is not None
        return draw(question_choices(item, batch.items))

    kind = draw(st.sampled_from(["assign", "submit", "submit", "adjudicate", "close", "wild"]))
    if kind == "assign":
        return Assign(draw(st.sampled_from(REVIEWERS)), draw(st.sampled_from(item_ids)))
    if kind == "submit":
        open_pairs = sorted((r, i) for r, i in batch.assignments if r not in batch.reviewers_of(i))
        if open_pairs and draw(st.sampled_from([True, True, False])):
            reviewer, item = draw(st.sampled_from(open_pairs))
        else:
            reviewer, item = draw(st.sampled_from(REVIEWERS)), draw(st.sampled_from(item_ids))
        return Submit(reviewer, item, draw(score_vectors()), marks(item), draw(st.booleans()))
    if kind == "adjudicate":
        options = [(i, a) for i in item_ids if len(batch.reviewers_of(i)) >= 2 for a in REVIEWERS if a not in batch.reviewers_of(i)]
        if options and draw(st.booleans()):
            item, adjudicator = draw(st.sampled_from(options))
        else:
            item, adjudicator = draw(st.sampled_from(item_ids)), draw(st.sampled_from(REVIEWERS))
        return Adjudicate(adjudicator, item, draw(score_vectors()), marks(item), draw(st.booleans()))
    return draw(st.sampled_from([Assign("rev-1", "item-unknown"), Submit("rev-1", "item-unknown", draw(score_vectors())),
                                 Adjudicate("lead-1", "item-unknown", draw(score_vectors()))]))


def check_views(batch: ReviewBatch) -> None:
    """(a): whatever an item carries, a reviewer's view is the allow-list, in order, and nothing else."""
    for item in batch.items:
        for reviewer in REVIEWERS:
            view = batch.view(reviewer, item.item_id)
            if isinstance(view, ReviewView):
                assert i5_view_fields(view) and i5_view_has_no_secret(view, item)
                assert (reviewer, item.item_id) in batch.assignments and reviewer not in batch.reviewers_of(item.item_id)


# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I5", "pt-init")
@given(st.integers(1, 12), st.sampled_from(["seed-a", "seed-b"]), st.data())
def test_a_new_batch_has_its_overlap_and_no_review(count: int, seed: str, data) -> None:
    items = [data.draw(review_items(i)) for i in range(count)]
    decision = ReviewBatch.create("batch-1", items, seed)
    assert isinstance(decision, tuple)
    batch = ReviewBatch.rehydrate(decision)
    assert batch is not None and i5_s(batch) and i5_p(batch)
    assert batch.reviews == () and batch.adjudications == () and not batch.closed and batch.assignments == frozenset()
    assert batch.overlap == frozenset(draw_overlap([i.item_id for i in items], seed))
    assert len(batch.overlap) * 5 >= count


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("EVL-I5", "pt-step")
@given(review_states(), st.data())
def test_every_command_preserves_j5(batch: ReviewBatch, data) -> None:
    assert i5_s(batch) and i5_p(batch)  # the generator draws only J states
    check_views(batch)
    command = data.draw(review_commands(batch))
    new, accepted = run(batch, command)
    assert i5_s(new) and i5_p(new), command
    check_views(new)
    assert new.overlap == batch.overlap and new.items == batch.items, "the overlap or an item moved after creation"
    assert new.reviews[: len(batch.reviews)] == batch.reviews, "a review was edited or removed"
    if isinstance(command, Close) and accepted:
        assert all(len({r.reviewer for r in new.reviews if r.item_id == i}) >= 2 for i in new.overlap)
    if isinstance(command, Submit) and accepted:
        assert (command.reviewer, command.item_id) in batch.assignments and command.reviewer not in batch.reviewers_of(command.item_id)
        assert isinstance(new.view(command.reviewer, command.item_id), Rejection)  # a submitted item is not shown again
        item = batch.item(command.item_id)
        assert item is not None and [q.qid for q in command.questions] == sorted(item.fields.get("questions", []))  # S4: exactly its questions
    if isinstance(command, Adjudicate) and accepted:
        item = batch.item(command.item_id)
        assert item is not None and [q.qid for q in command.questions] == sorted(item.fields.get("questions", []))
    if not accepted:
        assert new == batch


@pytest.mark.invariant("EVL-I5", "pt-step")
@given(review_states(), st.data(), st.integers(1, 8))
def test_a_burst_of_commands_preserves_j5(batch: ReviewBatch, data, length: int) -> None:
    for _ in range(length):
        batch, _ = run(batch, data.draw(review_commands(batch)))
        assert i5_s(batch) and i5_p(batch)
        check_views(batch)


@pytest.mark.invariant("EVL-I5", "pt-step")
@given(review_states(max_items=6), st.data())
def test_labels_exist_only_where_the_rule_allows(batch: ReviewBatch, data) -> None:
    for _ in range(data.draw(st.integers(0, 10))):
        batch, _ = run(batch, data.draw(review_commands(batch)))
    labels = batch.labels()
    assert labels == i5_labels(batch)
    for (item_id, criterion), level in labels.items():
        mine = [dict(r.scores)[criterion] for r in batch.reviews if r.item_id == item_id]
        if len(mine) == 1:
            assert item_id not in batch.overlap and level == mine[0]  # single-coded, outside the overlap
        elif max(mine) - min(mine) <= 1:
            assert level == min(mine)  # double-coded, within one level
        else:
            adjudication = next(a for a in batch.adjudications if a.item_id == item_id)
            assert level == dict(adjudication.scores)[criterion]  # adjudicated


@pytest.mark.invariant("EVL-I5", "pt-step")
@given(review_states(max_items=6), st.data())
def test_question_labels_critical_findings_and_the_marks_follow_the_rule(batch: ReviewBatch, data) -> None:
    for _ in range(data.draw(st.integers(0, 10))):
        batch, _ = run(batch, data.draw(review_commands(batch)))
    assert i5_marks_name_the_items_questions(batch)
    labels = batch.question_labels()
    assert {k: (v.level, v.marks) for k, v in labels.items()} == i5_question_labels(batch)
    assert batch.critical_items() == i5_critical(batch)
    for (item_id, qid), label in labels.items():
        mine = [next(q for q in r.questions if q.qid == qid) for r in batch.reviews if r.item_id == item_id]
        if len(mine) == 1:
            assert item_id not in batch.overlap and (label.level, label.marks) == (mine[0].level, frozenset(mine[0].marks))  # single-coded
        elif max(q.level for q in mine) - min(q.level for q in mine) <= 1:
            assert label.level == min(q.level for q in mine) and label.marks == {m for q in mine for m in q.marks}  # within one: the marks of both
        else:
            adjudication = next(a for a in batch.adjudications if a.item_id == item_id)
            decided = next(q for q in adjudication.questions if q.qid == qid)
            assert (label.level, label.marks) == (decided.level, frozenset(decided.marks))  # adjudicated
    summary = batch.summary()
    assert (summary.graded, summary.at_least_3) == (len(labels), sum(1 for v in labels.values() if v.level >= 3))
    assert summary.critical == len(i5_critical(batch)) and summary.items == len({r.item_id for r in batch.reviews})


# --- pt-trace ---------------------------------------------------------------------------------------------------------


class ReviewTrace(RuleBasedStateMachine):
    """Random runs from creation. `hidden` is the ghost record of every item's fields outside the allow-list."""

    def __init__(self) -> None:
        super().__init__()
        self.batch: ReviewBatch | None = None
        self.hidden: dict[str, set[str]] = {}
        self.submitted: set[tuple[str, str]] = set()

    @initialize(data=st.data(), count=st.integers(1, 8), seed=st.sampled_from(["seed-a", "seed-b"]))
    def create(self, data, count: int, seed: str) -> None:
        items = [data.draw(review_items(i)) for i in range(count)]
        decision = ReviewBatch.create("batch-1", items, seed)
        assert isinstance(decision, tuple)
        self.batch = ReviewBatch.rehydrate(decision)
        self.hidden = {i.item_id: {n for n in i.fields if n not in ALLOWED_VIEW} for i in items}

    def _step(self, command) -> None:
        assert self.batch is not None
        old = self.batch
        self.batch, accepted = run(old, command)
        assert self.batch.reviews[: len(old.reviews)] == old.reviews and self.batch.overlap == old.overlap
        if isinstance(command, Submit) and accepted:
            self.submitted.add((command.reviewer, command.item_id))

    @rule(data=st.data())
    def assign(self, data) -> None:
        assert self.batch is not None
        self._step(Assign(data.draw(st.sampled_from(REVIEWERS)), data.draw(st.sampled_from([i.item_id for i in self.batch.items]))))

    @rule(data=st.data())
    def submit(self, data) -> None:
        assert self.batch is not None
        item = data.draw(st.sampled_from(self.batch.items))
        self._step(Submit(data.draw(st.sampled_from(REVIEWERS)), item.item_id, data.draw(score_vectors()),
                          data.draw(question_choices(item, self.batch.items)), data.draw(st.booleans())))

    @rule(data=st.data())
    def adjudicate(self, data) -> None:
        assert self.batch is not None
        item = data.draw(st.sampled_from(self.batch.items))
        self._step(Adjudicate(data.draw(st.sampled_from(REVIEWERS)), item.item_id, data.draw(score_vectors()),
                              data.draw(question_choices(item, self.batch.items)), data.draw(st.booleans())))

    @rule()
    def close(self) -> None:
        self._step(Close())

    @invariant()
    def j5_holds(self) -> None:
        if self.batch is not None:
            assert i5_s(self.batch) and i5_p(self.batch)

    @invariant()
    def no_view_shows_a_hidden_field_or_follows_a_submission(self) -> None:
        if self.batch is None:
            return
        for item in self.batch.items:
            for reviewer in REVIEWERS:
                view = self.batch.view(reviewer, item.item_id)
                if (reviewer, item.item_id) in self.submitted:
                    assert not isinstance(view, ReviewView)
                if isinstance(view, ReviewView):
                    assert not set(view.fields) & self.hidden[item.item_id]


TestReviewTrace = ReviewTrace.TestCase
TestReviewTrace.pytestmark = [pytest.mark.invariant("EVL-I5", "pt-trace")]
