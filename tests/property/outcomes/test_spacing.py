"""OUT-I4: a delayed item is given only seven days after the word's last exposure (specs/008-outcomes invariants.md).

pt-init: a delayed session that has begun satisfies J, whatever lessons the learner has had. pt-step: from every delayed session and
set of lessons that satisfy J together (lessons that are closed, open or paused for days, that conceal the word or do not, that
started before or after the items already given) and nothing else, a prompt at any time is accepted exactly when the word's last
exposure is seven days old (open lessons counting as now), and the state after it, and after a lesson starts or closes, still
satisfies J. pt-trace: random lesson starts, closes, time passing and prompts, with the authoritative index as the ghost record.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain.exposure import Exposure, SessionFact
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import (
    CHILD,
    answer_for,
    at,
    delayed_items,
    delayed_worlds,
    exposure_sessions,
    prompt_times,
)

WORDS = [f"w-{n:02d}" for n in range(5)]


# --- pt-init ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I4", "pt-init")
@given(exposure_sessions(WORDS, latest_start_day=45), st.integers(1, 5))
def test_a_delayed_session_that_has_begun_satisfies_j4_whatever_lessons_the_learner_has_had(ledger, count) -> None:
    outcome = A.decide(None, A.Begin("assessment-synthetic-d", CHILD, A.AssessmentKind.DELAYED, delayed_items(count), at(days=40)))
    assert not isinstance(outcome, Rejection)
    session = A.fold(outcome)
    assert session is not None and oracles.j4(session, ledger) and oracles.j2(session) and session.moves == ()


# --- pt-step ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I4", "pt-step")
@given(delayed_worlds(), st.data())
def test_a_prompt_is_accepted_exactly_when_the_words_last_exposure_is_seven_days_old(world, data: st.DataObject) -> None:
    session, ledger = world
    assert oracles.j4(session, ledger) and oracles.j2(session)  # the generator draws only J states
    if session.cursor >= len(session.items):
        return
    now = data.draw(prompt_times(session, ledger))
    word_id = session.items[session.cursor].word.item_id
    command = A.Prompt(session.cursor, now, Exposure(ledger))
    outcome = A.decide(session, command)
    due = oracles.spaced(ledger, word_id, now)
    assert (not isinstance(outcome, Rejection)) is due, (word_id, now, ledger)
    if isinstance(outcome, Rejection):
        assert outcome.code == "delayed_item_too_soon"
        return
    new = session
    for event in outcome:
        new = A.evolve(new, event)
    assert oracles.j4(new, ledger) and oracles.j2(new)
    assert [m for m in new.moves if isinstance(m, A.Prompted)][-1] == A.Prompted(session.cursor, session.items[session.cursor].prompt, now)


@pytest.mark.invariant("OUT-I4", "pt-step")
@given(delayed_worlds(), st.data())
def test_a_lesson_that_starts_or_closes_afterwards_does_not_break_j4(world, data: st.DataObject) -> None:
    """A lesson starts after every item already given (the clock is monotone and the index is read in the item's own transaction),
    or an open lesson closes: P about the items already given is not disturbed."""
    session, ledger = world
    latest = max([session.last_at, *[s.started_at for s in ledger if s.started_at is not None],
                  *[s.closed_at for s in ledger if s.closed_at is not None]])
    later = latest + timedelta(minutes=data.draw(st.integers(1, 3000)))
    words = frozenset(data.draw(st.lists(st.sampled_from(WORDS), min_size=1, max_size=3)))
    concealed = frozenset(data.draw(st.lists(st.sampled_from(sorted(words)), max_size=len(words))))
    started = (*ledger, SessionFact("lesson-new", words, concealed, later))
    assert oracles.j4(session, started)
    opened = [s for s in started if s.closed_at is None]
    if opened:
        victim = data.draw(st.sampled_from(opened))
        closed = tuple(replace(s, closed_at=later + timedelta(minutes=5)) if s.session_id == victim.session_id else s for s in started)
        assert oracles.j4(session, closed)


@pytest.mark.invariant("OUT-I4", "pt-step")
@given(delayed_worlds(), st.data())
def test_open_lessons_postpone_the_item_however_old_they_are(world, data: st.DataObject) -> None:
    """S1: an open lesson counts as exposure now. The mutant that ignores open lessons gives the item while a paused lesson that
    has the word is still open."""
    session, ledger = world
    if session.cursor >= len(session.items):
        return
    word_id = session.items[session.cursor].word.item_id
    now = data.draw(prompt_times(session, ledger))
    paused = SessionFact("lesson-paused", frozenset({word_id}), frozenset(), session.last_at - timedelta(days=data.draw(st.integers(1, 30))), None)
    outcome = A.decide(session, A.Prompt(session.cursor, now, Exposure((*ledger, paused))))
    assert isinstance(outcome, Rejection) and outcome.code == "delayed_item_too_soon"


@pytest.mark.invariant("OUT-I4", "pt-step")
@given(delayed_worlds(), st.data())
def test_the_seven_days_run_from_the_close_of_the_lesson_not_from_its_start(world, data: st.DataObject) -> None:
    """The mutant that measures from the start gives the item while a lesson that started long ago closed a day ago."""
    session, ledger = world
    if session.cursor >= len(session.items):
        return
    word_id = session.items[session.cursor].word.item_id
    floor = max([session.last_at, *[s.started_at for s in ledger if s.started_at is not None]])
    now = floor + timedelta(days=data.draw(st.integers(8, 20)))
    long_ago = SessionFact("lesson-long", frozenset({word_id}), frozenset(), now - timedelta(days=20), now - timedelta(days=data.draw(st.integers(0, 6))))
    recent = Exposure((long_ago,))
    outcome = A.decide(session, A.Prompt(session.cursor, now, recent))
    assert isinstance(outcome, Rejection)
    assert oracles.last_exposure([long_ago], word_id, now) == long_ago.closed_at


@pytest.mark.invariant("OUT-I4", "pt-step")
@given(delayed_worlds(), st.data())
def test_a_lesson_that_conceals_the_word_is_not_exposure_and_one_that_does_not_conceal_it_is(world, data: st.DataObject) -> None:
    """S2: only a lesson that does not conceal the word exposes it. The mutant that never looks at `heldOut` ignores every lesson
    that has the word; the other mutant counts them all."""
    session, _ = world
    if session.cursor >= len(session.items):
        return
    word_id = session.items[session.cursor].word.item_id
    now = session.last_at + timedelta(days=data.draw(st.integers(1, 20)))
    closed = now - timedelta(days=data.draw(st.integers(0, 6)))
    exposing = SessionFact("lesson-1", frozenset({word_id}), frozenset(), closed - timedelta(minutes=10), closed)
    concealing = replace(exposing, concealed=frozenset({word_id}))
    assert isinstance(A.decide(session, A.Prompt(session.cursor, now, Exposure((exposing,)))), Rejection)
    assert not isinstance(A.decide(session, A.Prompt(session.cursor, now, Exposure((concealing,)))), Rejection)


# --- pt-trace --------------------------------------------------------------------------------------------------------------------


class SpacingTrace(RuleBasedStateMachine):
    """Random runs from Init. The ghost ledger is the authoritative index of the learner's lessons, kept outside the aggregate; every
    prompt carries the index as read at that moment, as the administration's own transaction reads it (OUT-I4 A3)."""

    def __init__(self) -> None:
        super().__init__()
        self.items = delayed_items(4)
        self.now = at(days=30)
        self.session = A.fold(A.decide(None, A.Begin("assessment-synthetic-d", CHILD, A.AssessmentKind.DELAYED, self.items, self.now)))
        self.log: list = [A.Begun("assessment-synthetic-d", CHILD, A.AssessmentKind.DELAYED, self.items, self.now)]
        self.ghost: list[SessionFact] = []  # every lesson, as it really is
        self.given: list[tuple[str, object]] = []  # ghost: (word, time) of each item given

    def _apply(self, command) -> bool:
        outcome = A.decide(self.session, command)
        if isinstance(outcome, Rejection):
            return False
        for event in outcome:
            self.log.append(event)
            self.session = A.evolve(self.session, event)
        return True

    @rule(days=st.integers(0, 9), hours=st.sampled_from([0, 5, 23]))
    def time_passes(self, days: int, hours: int) -> None:
        self.now += timedelta(days=days, hours=hours)

    @rule(words=st.lists(st.sampled_from(WORDS[:4]), min_size=1, max_size=3, unique=True), conceals=st.booleans())
    def a_lesson_starts(self, words: list[str], conceals: bool) -> None:
        self.now += timedelta(minutes=1)
        self.ghost.append(SessionFact(f"lesson-{len(self.ghost)}", frozenset(words), frozenset(words) if conceals else frozenset(), self.now))

    @precondition(lambda self: any(s.closed_at is None for s in self.ghost))
    @rule(data=st.data())
    def a_lesson_closes(self, data) -> None:
        self.now += timedelta(minutes=1)
        victim = data.draw(st.sampled_from([s.session_id for s in self.ghost if s.closed_at is None]))
        self.ghost = [replace(s, closed_at=self.now) if s.session_id == victim else s for s in self.ghost]

    @precondition(lambda self: self.session.status is A.Status.RUNNING and self.session.cursor < len(self.items))
    @rule()
    def the_next_item_is_asked(self) -> None:
        cursor, item = self.session.cursor, self.items[self.session.cursor]
        if self.session.phase is not A.Phase.PROMPT_DUE:
            return
        due = oracles.spaced(self.ghost, item.word.item_id, self.now)
        accepted = self._apply(A.Prompt(cursor, self.now, Exposure(tuple(self.ghost))))
        assert accepted is due
        if accepted:
            self.given.append((item.word.item_id, self.now))
            assert self._apply(A.RecordResponse(answer_for(item, cursor), self.now))
            assert self._apply(A.Acknowledge(cursor, self.now))

    @invariant()
    def j4_holds(self) -> None:
        assert oracles.j4(self.session, self.ghost) and oracles.j2(self.session)

    @invariant()
    def every_item_given_had_a_word_whose_last_exposure_was_seven_days_old(self) -> None:
        """P, read off the ghost: for each item given, no lesson that had started then and that exposed the word was open or closed
        within the seven days before."""
        for word_id, when in self.given:
            for s in self.ghost:
                if s.started_at <= when and s.exposes(word_id):
                    assert s.closed_at is not None and s.closed_at <= when - timedelta(days=7)

    @invariant()
    def rehydration_gives_the_same_session(self) -> None:
        assert A.fold(self.log) == self.session


TestSpacingTrace = SpacingTrace.TestCase
TestSpacingTrace.pytestmark = [pytest.mark.invariant("OUT-I4", "pt-trace")]
