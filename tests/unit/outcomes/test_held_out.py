"""Held-out confinement as pure functions (OUT-P1 S1 and S3): the held-out set at each schedule boundary and the lessons the delay-window job
must end. Synthetic words only."""

from __future__ import annotations

import dataclasses

import pytest

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain.exposure import SessionFact
from socratic_ai_tutor.outcomes.domain.held_out import held_out_words, lessons_to_end
from socratic_ai_tutor.outcomes.domain.words import WordRef
from tests.property.outcomes.strategies import at, synthetic_content, word

CONTENT = synthetic_content(size=3)  # A: w-00..w-02, B: w-03..w-05, C: w-06, w-07
A_WORDS = frozenset(word(i) for i in range(3))
B_WORDS = frozenset(word(i) for i in range(3, 6))


def enrollment(arm: str = "A", **changes) -> E.Enrollment:
    base = E.Enrollment(1, "child-synthetic-1", "participant-1", arm, "typical", 1, at(-1), at())
    return dataclasses.replace(base, **changes)


@pytest.mark.invariant("OUT-P1", "unit")
def test_the_held_out_set_at_each_schedule_boundary() -> None:
    enrolled = enrollment("A")  # taught A, held out B
    assert held_out_words(CONTENT, enrolled) == B_WORDS  # from the enrollment, through teaching: U
    opened = dataclasses.replace(enrolled, window_opened_at=at(days=21))
    assert held_out_words(CONTENT, opened) == A_WORDS | B_WORDS  # the delay window: U and T
    completed = dataclasses.replace(opened, status=E.EnrollmentStatus.COMPLETED, ended_at=at(days=30))
    assert held_out_words(CONTENT, completed) == frozenset()  # the delayed test is complete: released
    other = enrollment("B")  # taught B, held out A
    assert held_out_words(CONTENT, other) == A_WORDS
    assert held_out_words(CONTENT, dataclasses.replace(other, window_opened_at=at(days=21))) == A_WORDS | B_WORDS


@pytest.mark.invariant("OUT-P1", "unit")
def test_a_learner_who_is_not_in_the_pilot_has_no_held_out_words() -> None:
    assert held_out_words(CONTENT, None) == frozenset()
    withdrawn = enrollment("A", status=E.EnrollmentStatus.WITHDRAWN, ended_at=at(days=3), withdrawn_reason="guardian")
    assert held_out_words(CONTENT, withdrawn) == frozenset()  # the confinement ends with the study (OUT-D16)


def session(session_id: str, words: set[str], concealed: set[str] = frozenset(), *, closed: bool = False) -> SessionFact:
    return SessionFact(session_id, frozenset(words), frozenset(concealed), at(days=5), at(days=6) if closed else None)


@pytest.mark.invariant("OUT-P1", "unit")
def test_the_lessons_to_end_are_the_open_ones_that_do_not_conceal_every_taught_word() -> None:
    taught = tuple(sorted(A_WORDS, key=lambda w: w.item_id))
    ids = {w.item_id for w in A_WORDS}
    sessions = [
        session("s-plan-has-a-taught-word", {"w-00", "w-06"}),  # the plan holds a taught word, not concealed
        session("s-only-c-words", {"w-06", "w-07"}),  # no taught word in the plan, but nothing conceals them: it could say one
        session("s-conceals-some", {"w-06"}, {"w-00", "w-01"}),  # conceals two of the three
        session("s-conceals-all", {"w-06"}, ids),  # a lesson started in the window: safe
        session("s-conceals-all-and-more", {"w-06"}, ids | {"w-03", "w-04", "w-05"}),
        session("s-closed", {"w-00"}, closed=True),  # already closed: nothing to end
    ]
    assert lessons_to_end(sessions, taught) == ("s-conceals-some", "s-only-c-words", "s-plan-has-a-taught-word")
    assert lessons_to_end([], taught) == ()
    assert lessons_to_end(sessions, ()) == ()  # nothing is taught, nothing to conceal


def test_the_lessons_to_end_are_named_by_item_not_by_version() -> None:
    taught = (WordRef("w-00", 2),)
    assert lessons_to_end([session("s-1", {"w-00"})], taught) == ("s-1",)
    assert lessons_to_end([session("s-1", {"w-00"}, {"w-00"})], taught) == ()
