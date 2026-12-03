"""TUT-I6: Concealment: the answer is not said before its time (specs/001-tutoring invariants.md; tasks.md T025).

pt-init: the state after `SessionStarted` with any well-formed plan satisfies J. pt-step: from every state that satisfies J of
TUT-I6 and nothing else (the fields it does not constrain are perturbed: `strategies.WILD`), any command, valid or not, leads to
a state that satisfies J, is decided and answered as the spec says, and keeps the step properties. pt-trace: random commands
from Init with the log kept as a ghost record, J checked after every step.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.tutoring.domain import MoveType as Move
from socratic_ai_tutor.tutoring.domain import forbidden
from socratic_ai_tutor.tutoring.domain.plan import static_forbidden
from tests.property.tutoring import oracles as o
from tests.property.tutoring.machine import J, check_all, check_step, init_state, trace_case
from tests.property.tutoring.strategies import commands, histories, j_states, plans

# --- pt-init ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I6", "pt-init")
@given(plans())
def test_the_initial_state_satisfies_j(plan) -> None:
    js = init_state(plan)
    assert J["TUT-I6"](js.state, js.log)
    assert js.state == o.ref_fold(js.log)


# --- pt-step ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("TUT-I6", "pt-step")
@given(j_states("TUT-I6"), st.data())
def test_every_command_preserves_j(js, data: st.DataObject) -> None:
    """Every move, every classification and the other commands from the J-state, and one random command."""
    check_all("TUT-I6", js)
    check_step("TUT-I6", js, data.draw(commands(js)))


@pytest.mark.invariant("TUT-I6", "pt-step")
@given(j_states("TUT-I6"), st.data())
def test_a_burst_of_commands_preserves_j(js, data: st.DataObject) -> None:
    """The J-state after a step is a J-state again: commands in a row."""
    for number in range(4):
        js = check_step("TUT-I6", js, data.draw(commands(js, fresh=f"b{number}-")))


# --- pt-trace ---------------------------------------------------------------------------------------------------------

TestConcealmentTrace = trace_case("TUT-I6", "ConcealmentTrace")
TestConcealmentTrace = pytest.mark.invariant("TUT-I6", "pt-trace")(TestConcealmentTrace)


# --- metamorphic properties of the leak guard through `decide` -------------------------------------------------------------------

from socratic_ai_tutor.shared.result import Rejection  # noqa: E402
from socratic_ai_tutor.tutoring.domain import CommitMove, MoveType, decide  # noqa: E402
from tests.property.tutoring.factories import at, started, verdict  # noqa: E402

FILLER = ["the", "little", "bird", "sat", "on", "a", "tall", "branch", "and", "looked", "around"]
FORMS = ["brave", "BRAVE", "Brave", "braver", "bravest", "b-r-a-v-e", "b r a v e", "B.R.A.V.E", "브레이브", "브레이브한", "브레이브를"]


@pytest.mark.invariant("TUT-I6", "pt-step")
@given(st.lists(st.sampled_from(FILLER), max_size=5), st.sampled_from(FORMS), st.lists(st.sampled_from(FILLER), max_size=5),
       st.sampled_from(["", ".", "!", ",", "?"]), st.sampled_from([MoveType.NARRATE]))
def test_a_form_of_the_word_anywhere_in_a_story_that_hides_it_is_refused(before, form, after, mark, move) -> None:
    text = " ".join([*before, form + mark, *after])
    out = decide(started(), CommitMove("c1", 1, at(1), move, text, verdict(text)))
    assert isinstance(out, Rejection) and out.code == "leak"


@pytest.mark.invariant("TUT-I6", "pt-step")
@given(st.lists(st.sampled_from(FILLER), min_size=1, max_size=8), st.sampled_from(["", ".", "!"]))
def test_a_story_without_the_word_in_any_form_is_accepted(words, mark) -> None:
    text = " ".join(words) + mark
    out = decide(started(), CommitMove("c1", 1, at(1), MoveType.NARRATE, text, verdict(text)))
    assert isinstance(out, tuple)


# --- the plan computes what is hidden as the state does -------------------------------------------------------------------------

OF_NO_STEP = {Move.WRAP_UP, Move.RE_ENGAGE, Move.SAFE_RESPONSE}  # a move that belongs to no step may be committed anywhere


@pytest.mark.invariant("TUT-I6", "pt-step")
@settings(max_examples=60, deadline=None)
@given(histories())
def test_the_plan_hides_at_a_step_what_the_state_hides_wherever_a_lesson_is(log) -> None:
    """`static_forbidden` (what WF5 checks the fallbacks against, and what `003-curriculum` computes along the plan, CUR-I2) is
    `forbidden` of the state, for every move of a step that the envelope allows, at every point of a lesson."""
    for k in range(1, len(log) + 1):
        state = o.ref_fold(log[:k])
        for move in o.allowed_ref(state) - OF_NO_STEP:
            assert set(forbidden(state, move)) == set(static_forbidden(state.plan, state.cursor, move)), (k, move)
