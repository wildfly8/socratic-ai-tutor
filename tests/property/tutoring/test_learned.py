"""TUT-I7: Evidence of learning is honest (specs/001-tutoring invariants.md; tasks.md T147).

pt-init: the state after `SessionStarted` with any well-formed plan satisfies J. pt-step: from every state that satisfies J of
TUT-I7 and nothing else (the fields it does not constrain are perturbed: `strategies.GROUPS`), any command, valid or not, leads to
a state that satisfies J and keeps the step properties; where every J holds the decision and the events are the reference's
(`machine.check_step`). pt-trace: random commands from Init with the log kept as a ghost record, J checked after every step.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.shared.learnerdata import RedactedText
from tests.property.tutoring import oracles as o
from tests.property.tutoring.machine import J, check_all, check_step, init_state, trace_case
from tests.property.tutoring.strategies import commands, j_states, plans

# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I7", "pt-init")
@given(plans())
def test_the_initial_state_satisfies_j(plan) -> None:
    js = init_state(plan)
    assert J["TUT-I7"](js.state, js.log)
    assert js.state == o.ref_fold(js.log)


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I7", "pt-step")
@given(j_states("TUT-I7"), st.data())
def test_every_command_preserves_j(js, data: st.DataObject) -> None:
    """Every move, every classification and the other commands from the J-state, and one random command."""
    check_all("TUT-I7", js)
    check_step("TUT-I7", js, data.draw(commands(js)))


@pytest.mark.invariant("TUT-I7", "pt-step")
@given(j_states("TUT-I7"), st.data())
def test_a_burst_of_commands_preserves_j(js, data: st.DataObject) -> None:
    """The J-state after a step is a J-state again: commands in a row."""
    for number in range(4):
        js = check_step("TUT-I7", js, data.draw(commands(js, fresh=f"b{number}-")))


# --- how a contribution is read (§5a) and what an articulation is worth (§5b) -----------------------------------------------------

from socratic_ai_tutor.tutoring.domain import Band, Label, Question, read_response  # noqa: E402
from tests.property.tutoring.strategies import WORD_KINDS, words_for  # noqa: E402


@pytest.mark.invariant("TUT-I7", "pt-step")
@given(plans(), st.data())
def test_a_contribution_is_read_as_the_spec_says(plan, data: st.DataObject) -> None:
    """`read_response` is the reading rule for every claim of every plan, label, band and kind of words, and the reply to a check-in
    (no open question) has no reading."""
    claim = data.draw(st.sampled_from(plan.claims))
    step = next(i for i, s in enumerate(plan.steps) if s.claim_ref == claim.ref)
    q = Question("q-1", step, claim.ref)
    label, band = data.draw(st.sampled_from(list(Label))), data.draw(st.sampled_from(list(Band)))
    text = None if label is Label.SILENCE else RedactedText(words_for(claim, data.draw(st.sampled_from(WORD_KINDS))))
    found = read_response(plan, q, text, label, band)
    assert (found.found, found.misconception, found.reading, found.grade) == o.read_ref(plan, q, text, label, band)
    if label not in (Label.CLAIM, Label.UNCERTAIN):
        assert found.found == () and found.misconception is None  # a question or a remark is not an attempt at the claim
    unasked = read_response(plan, None, text, label, band)
    assert (unasked.found, unasked.misconception, unasked.reading, unasked.grade) == ((), None, None, None)


# --- pt-trace ---------------------------------------------------------------------------------------------------------

TestLearnedTrace = trace_case("TUT-I7", "LearnedTrace")
TestLearnedTrace = pytest.mark.invariant("TUT-I7", "pt-trace")(TestLearnedTrace)
