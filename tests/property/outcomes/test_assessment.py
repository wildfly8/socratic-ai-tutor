"""OUT-I2: assessment gives no feedback or hints, keeps the locked order, covers every item and never states what it asks about
(specs/008-outcomes invariants.md; T101, T102).

pt-init: a session that has begun satisfies J. pt-step: from every session that satisfies J (at every cursor and in every phase,
running, ended or withdrawn, with any mix of answers) and nothing else, every command, valid or not, leaves a session that satisfies J
and is accepted exactly when the spec says. pt-trace: random runs from Init, with a *shadow* session that receives the same commands
but the opposite answers: everything the tutor says must be identical in both, whatever the answers were (neutrality); rehydration
(O4) folds the log back to the same state.
"""

from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain.exposure import Exposure
from socratic_ai_tutor.shared.lexicon import states
from socratic_ai_tutor.shared.result import Rejection
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import (
    LEARNER,
    answer_for,
    assessment_commands,
    assessment_sessions,
    at,
    item_lists,
    wrong_when_right,
)

NO_EXPOSURE_NEEDED = Exposure(())


def apply(session: A.AssessmentSession | None, command):
    outcome = A.decide(session, command)
    if isinstance(outcome, Rejection):
        return session, outcome
    new = session
    for event in outcome:
        new = A.evolve(new, event)
    return new, outcome


def step(session: A.AssessmentSession, command) -> A.AssessmentSession:
    spaced = None
    if isinstance(command, A.Prompt) and command.exposure is not None and command.index < len(session.items):
        spaced = oracles.spaced(command.exposure.sessions, oracles.key_of(session.items[command.index].claim), command.at)
    new, outcome = apply(session, command)
    assert new is not None
    assert (not isinstance(outcome, Rejection)) is oracles.accepts_assessment(session, command, spaced), (session.phase, command, outcome)
    assert oracles.j2(new), (session.status, session.phase, command, new.phase)
    # nothing already committed changes; a session that is over commits nothing more
    assert new.moves[:len(session.moves)] == session.moves and new.responses[:len(session.responses)] == session.responses
    if session.status is not A.Status.RUNNING:
        assert new == session
    # (a) the only moves that were added are the envelope's, and the only words the tutor said are an item's prompt or ACKS[i mod |ACKS|]
    said = [m for m in new.moves[len(session.moves):]]
    assert all(isinstance(m, (A.Prompted, A.Repeated, A.Acknowledged, A.Ended)) for m in said) and len(said) <= 1
    for move in said:
        if isinstance(move, (A.Prompted, A.Repeated)):
            assert move.text == session.items[move.index].prompt
        if isinstance(move, A.Acknowledged):
            assert move.text == A.ACKS[move.index % len(A.ACKS)]
    return new


# --- pt-init ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I2", "pt-init")
@given(item_lists(), st.sampled_from(list(A.AssessmentKind)))
def test_a_session_that_has_begun_satisfies_j2(items, kind) -> None:
    session, outcome = apply(None, A.Begin("assessment-synthetic-1", LEARNER, kind, items, at()))
    assert session is not None and oracles.j2(session)
    assert session.status is A.Status.RUNNING and session.phase is A.Phase.PROMPT_DUE and session.cursor == 0
    assert session.moves == () and session.responses == () and session.items == items and session.last_at == at()
    assert outcome == (A.Begun("assessment-synthetic-1", LEARNER, kind, items, at()),)


@pytest.mark.invariant("OUT-I2", "pt-init")
@given(item_lists(), st.sampled_from(list(A.AssessmentKind)), st.data())
def test_a_stem_that_states_a_concealed_term_of_its_claim_is_never_begun(items, kind, data: st.DataObject) -> None:
    """(d): the stem is checked against the concealed terms of its own claim, however it is worded; the same words in the options are
    allowed (a published `choice` question may state the claim, CUR-D6), and a session whose items are all clean begins."""
    index = data.draw(st.integers(0, len(items) - 1))
    term = items[index].concealed[0].forms[0]
    stem = data.draw(st.sampled_from([f"Is it about {term}?", f"What is {term.upper()}?", f"Tell me about the {term}."]))
    leaking = (*items[:index], dataclasses.replace(items[index], prompt=stem), *items[index + 1:])
    outcome = A.decide(None, A.Begin("assessment-synthetic-1", LEARNER, kind, leaking, at()))
    assert isinstance(outcome, Rejection) and outcome.code == "stem_leaks"
    assert any(states(item.prompt, spec) for item in leaking for spec in item.concealed)
    begun = A.decide(None, A.Begin("assessment-synthetic-1", LEARNER, kind, items, at()))
    assert not isinstance(begun, Rejection)
    assert any(states(option.text, spec) for item in items for option in item.options for spec in item.concealed) or not any(
        item.options for item in items)  # the options state the claim and are not checked


@pytest.mark.invariant("OUT-I2", "pt-init")
@given(item_lists(), st.sampled_from(list(A.AssessmentKind)), st.sampled_from(["no_options", "two_right", "none_right", "no_rubric", "empty_stem"]))
def test_a_malformed_question_is_never_begun(items, kind, flaw) -> None:
    first = items[0]
    broken = {
        "no_options": dataclasses.replace(first, format=A.Format.CHOICE, options=(), rubric=()),
        "two_right": dataclasses.replace(first, format=A.Format.CHOICE, rubric=(), options=tuple(dataclasses.replace(o, correct=True) for o in first.options or (A.Option("o0", "x", True), A.Option("o1", "y", True)))),
        "none_right": dataclasses.replace(first, format=A.Format.CHOICE, rubric=(), options=tuple(dataclasses.replace(o, correct=False) for o in first.options or (A.Option("o0", "x", False), A.Option("o1", "y", False)))),
        "no_rubric": dataclasses.replace(first, format=A.Format.EXPLAIN, options=(), rubric=()),
        "empty_stem": dataclasses.replace(first, prompt="  "),
    }[flaw]
    outcome = A.decide(None, A.Begin("assessment-synthetic-1", LEARNER, kind, (broken, *items[1:]), at()))
    assert isinstance(outcome, Rejection) and outcome.code == "item_malformed"
    assert not oracles.well_formed(broken)


# --- pt-step ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I2", "pt-step")
@given(assessment_sessions(kinds=(A.AssessmentKind.PRE, A.AssessmentKind.POST)), st.data())
def test_every_command_preserves_j2(session: A.AssessmentSession, data: st.DataObject) -> None:
    assert oracles.j2(session)  # the generator draws only J states
    step(session, data.draw(assessment_commands(session)))


@pytest.mark.invariant("OUT-I2", "pt-step")
@given(assessment_sessions(kinds=(A.AssessmentKind.PRE, A.AssessmentKind.POST)), st.lists(st.data(), min_size=1, max_size=12))
def test_a_burst_of_commands_preserves_j2(session: A.AssessmentSession, steps: list) -> None:
    for each in steps:
        session = step(session, each.draw(assessment_commands(session)))


@pytest.mark.invariant("OUT-I2", "pt-step")
@given(assessment_sessions(kinds=(A.AssessmentKind.DELAYED,)), st.data())
def test_every_command_on_a_delayed_session_preserves_j2_given_an_exposure_index_with_nothing_in_the_window(session, data: st.DataObject) -> None:
    step(session, data.draw(assessment_commands(session, NO_EXPOSURE_NEEDED)))


@pytest.mark.invariant("OUT-I2", "pt-step")
@given(item_lists(min_size=2), st.sampled_from(list(A.AssessmentKind)), st.data())
def test_the_acknowledgement_after_an_item_is_the_same_whatever_the_answer(items, kind, data: st.DataObject) -> None:
    """(b): the same item answered right, wrong, doubtfully, refused or not at all gets the same acknowledgement; the mutant that
    chooses the words from the answer's correctness says different things to different learners."""
    heard = set()
    index = data.draw(st.integers(0, len(items) - 1))
    for response_kind in ("answered", "wrong", "partial", "doubtful", "refused", "none"):
        session, _ = apply(None, A.Begin("assessment-synthetic-1", LEARNER, kind, items, at()))
        exposure = Exposure(()) if kind is A.AssessmentKind.DELAYED else None
        clock = at(days=21)
        for i in range(index + 1):
            session, _ = apply(session, A.Prompt(i, clock, exposure))
            clock += timedelta(minutes=1)
            session, _ = apply(session, A.RecordResponse(answer_for(items[i], i, kind=response_kind if i == index else "answered"), clock))
            clock += timedelta(minutes=1)
            session, outcome = apply(session, A.Acknowledge(i, clock))
            clock += timedelta(minutes=1)
        heard.add(outcome[0].text)
    assert heard == {A.ACKS[index % len(A.ACKS)]}


@pytest.mark.invariant("OUT-I2", "pt-step")
@given(item_lists(min_size=2), st.sampled_from([A.AssessmentKind.PRE, A.AssessmentKind.POST]))
def test_the_session_ends_only_when_every_item_has_a_response(items, kind) -> None:
    session, _ = apply(None, A.Begin("assessment-synthetic-1", LEARNER, kind, items, at()))
    clock = at(days=21)
    for i, item in enumerate(items):
        refused = A.decide(session, A.End(clock))
        assert isinstance(refused, Rejection) and refused.code == "items_remaining"  # before the last item, whatever has been answered
        session, _ = apply(session, A.Prompt(i, clock))
        assert isinstance(A.decide(session, A.End(clock)), Rejection)
        session, _ = apply(session, A.RecordResponse(answer_for(item, i, kind="none"), clock))
        assert isinstance(A.decide(session, A.End(clock)), Rejection)  # answered, not yet acknowledged
        session, _ = apply(session, A.Acknowledge(i, clock))
        clock += timedelta(seconds=1)
    session, _ = apply(session, A.End(clock))
    assert session is not None and session.status is A.Status.ENDED and oracles.j2(session) and len(session.scores()) == len(items)


# --- pt-trace --------------------------------------------------------------------------------------------------------------------


class AssessmentTrace(RuleBasedStateMachine):
    """Random runs from Init. The shadow session gets every command the real one gets, except that it is given the opposite answers:
    the words the tutor says must be the same in both."""

    def __init__(self) -> None:
        super().__init__()
        self.session: A.AssessmentSession | None = None
        self.shadow: A.AssessmentSession | None = None
        self.log: list = []
        self.spoken: list[str] = []  # ghost: every word the tutor said, in order
        self.shadow_spoken: list[str] = []

    def _both(self, command, shadow_command=None) -> None:
        shadow_command = shadow_command or command
        outcome = A.decide(self.session, command)
        shadow_outcome = A.decide(self.shadow, shadow_command)
        assert isinstance(outcome, Rejection) == isinstance(shadow_outcome, Rejection)  # answers never change what is allowed
        if isinstance(outcome, Rejection):
            return
        for event in outcome:
            self.log.append(event)
            self.session = A.evolve(self.session, event)
            if isinstance(event, (A.Prompted, A.Repeated, A.Acknowledged)):
                self.spoken.append(event.text)
        for event in shadow_outcome:
            self.shadow = A.evolve(self.shadow, event)
            if isinstance(event, (A.Prompted, A.Repeated, A.Acknowledged)):
                self.shadow_spoken.append(event.text)

    @rule(items=item_lists(min_size=1, max_size=5), kind=st.sampled_from([A.AssessmentKind.PRE, A.AssessmentKind.POST]))
    def begin(self, items, kind) -> None:
        if self.session is None:
            self._both(A.Begin("assessment-synthetic-1", LEARNER, kind, items, at()))

    @rule(data=st.data())
    def a_command(self, data) -> None:
        if self.session is None:
            return
        command = data.draw(assessment_commands(self.session))
        shadow_command = command
        if isinstance(command, A.RecordResponse) and command.response.index < len(self.session.items):
            item = self.session.items[command.response.index]
            shadow_command = A.RecordResponse(wrong_when_right(item, command.response), command.at) if oracles.fits(item, command.response) else command
        self._both(command, shadow_command)

    @invariant()
    def j2_holds(self) -> None:
        if self.session is not None:
            assert oracles.j2(self.session) and oracles.j2(self.shadow)

    @invariant()
    def the_tutor_says_the_same_whatever_the_answers_were(self) -> None:
        assert self.spoken == self.shadow_spoken

    @invariant()
    def every_word_the_tutor_said_is_a_prompt_a_repeat_or_a_neutral_acknowledgement(self) -> None:
        if self.session is not None:
            allowed = {item.prompt for item in self.session.items} | set(A.ACKS)
            assert set(self.spoken) <= allowed

    @invariant()
    def rehydration_gives_the_same_session(self) -> None:
        assert A.fold(self.log) == self.session


TestAssessmentTrace = AssessmentTrace.TestCase
TestAssessmentTrace.pytestmark = [pytest.mark.invariant("OUT-I2", "pt-trace")]
