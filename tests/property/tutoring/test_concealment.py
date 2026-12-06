"""TUT-I6: Concealment: claims and terms are not stated before their time (specs/001-tutoring invariants.md; tasks.md T146).

pt-init: the state after `SessionStarted` with any well-formed plan satisfies J. pt-step: from every state that satisfies J of
TUT-I6 and nothing else (the fields it does not constrain are perturbed: `strategies.GROUPS`), any command, valid or not, leads to
a state that satisfies J and keeps the step properties; where every J holds the decision and the events are the reference's
(`machine.check_step`). pt-trace: random commands from Init with the log kept as a ghost record, J checked after every step.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.property.tutoring import oracles as o
from tests.property.tutoring.machine import J, check_all, check_step, init_state, trace_case
from tests.property.tutoring.strategies import commands, j_states, plans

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


# --- the term matcher: case and punctuation do not matter, a form said as words is stated, an allow-pattern context is not ------

from socratic_ai_tutor.shared.lexicon import states  # noqa: E402
from socratic_ai_tutor.tutoring.domain import forbidden  # noqa: E402
from socratic_ai_tutor.tutoring.domain.plan import hidden_terms  # noqa: E402
from tests.property.tutoring.factories import FALLACY, SOUNDNESS, VALIDITY  # noqa: E402
from tests.property.tutoring.strategies import histories  # noqa: E402

FILLER = ["the", "little", "bird", "sat", "on", "a", "tall", "branch", "and", "looked", "around"]
TERMS = [t for c in (VALIDITY, SOUNDNESS, FALLACY) for t in c.terms]
FORMS = [(t, f) for t in TERMS for f in t.forms]


@pytest.mark.invariant("TUT-I6", "pt-step")
@given(st.lists(st.sampled_from(FILLER), max_size=5), st.sampled_from(FORMS), st.lists(st.sampled_from(FILLER), max_size=5),
       st.sampled_from(["", ".", "!", ",", "?"]), st.booleans())
def test_a_form_of_a_term_said_as_words_is_stated_whatever_the_case_and_the_punctuation(before, chosen, after, mark, shout) -> None:
    spec, form = chosen
    text = " ".join([*before, form + mark, *after])
    assert states(text, spec)
    assert states(text.upper() if shout else text.capitalize(), spec)


@pytest.mark.invariant("TUT-I6", "pt-step")
@given(st.lists(st.sampled_from(FILLER), min_size=1, max_size=8), st.sampled_from(["", ".", "!"]))
def test_a_text_without_any_form_states_no_term(words, mark) -> None:
    text = " ".join(words) + mark
    assert not any(states(text, spec) for spec in TERMS)


@pytest.mark.invariant("TUT-I6", "pt-step")
@given(st.lists(st.sampled_from(FILLER), max_size=4), st.lists(st.sampled_from(FILLER), max_size=4))
def test_an_allow_pattern_context_does_not_state_the_term(before, after) -> None:
    spec = VALIDITY.terms[0]  # "valid", allowed in "valid point"
    assert not states(" ".join([*before, "a valid point", *after]), spec)
    assert states(" ".join([*before, "a valid point and a valid argument", *after]), spec)


# --- the plan hides at a step what the state hides -----------------------------------------------------------------------------

OF_NO_STEP = {o.M.WRAP_UP, o.M.RE_ENGAGE, o.M.SAFE_RESPONSE}  # a move that belongs to no step may be committed anywhere


@pytest.mark.invariant("TUT-I6", "pt-step")
@given(histories())
def test_the_plan_hides_at_a_step_what_the_state_hides_wherever_a_lesson_is(log) -> None:
    """`hidden_terms` (what WF5 checks the fallbacks against, and what `003-curriculum` computes along the plan, CUR-I2) is `forbidden`
    of the state, for every move of a step that the envelope allows, at every point of a lesson."""
    for k in range(1, len(log) + 1):
        state = o.ref_fold(log[:k])
        for move in o.allowed_ref(state) - OF_NO_STEP:
            assert set(forbidden(state, move)) == set(hidden_terms(state.plan, state.cursor, move)), (k, move)


# --- pt-trace ---------------------------------------------------------------------------------------------------------

TestConcealmentTrace = trace_case("TUT-I6", "ConcealmentTrace")
TestConcealmentTrace = pytest.mark.invariant("TUT-I6", "pt-trace")(TestConcealmentTrace)
