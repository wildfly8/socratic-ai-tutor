"""TUT-I7: Learned-set soundness and the evidence grade (specs/001-tutoring invariants.md; tasks.md T026).

pt-init: the state after `SessionStarted` with any well-formed plan satisfies J. pt-step: from every state that satisfies J of
TUT-I7 and nothing else (the fields it does not constrain are perturbed: `strategies.WILD`), any command, valid or not, leads to
a state that satisfies J, is decided and answered as the spec says, and keeps the step properties. pt-trace: random commands
from Init with the log kept as a ghost record, J checked after every step.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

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


# --- pt-trace ---------------------------------------------------------------------------------------------------------

TestLearnedTrace = trace_case("TUT-I7", "LearnedTrace")
TestLearnedTrace = pytest.mark.invariant("TUT-I7", "pt-trace")(TestLearnedTrace)


# --- the upcaster: O5, every upcaster maps J-logs to J-logs -----------------------------------------------------------------------

import copy  # noqa: E402

from socratic_ai_tutor.tutoring.contracts import decode_event, encode_event  # noqa: E402
from socratic_ai_tutor.tutoring.domain import Grade, rehydrate  # noqa: E402
from tests.property.tutoring.machine import J as ALL_J  # noqa: E402
from tests.property.tutoring.strategies import histories  # noqa: E402


@pytest.mark.invariant("TUT-I7", "pt-step")
@given(histories())
def test_the_upcaster_of_events_written_before_the_grade_maps_a_log_that_satisfies_j_to_one_that_does(log) -> None:
    """Each row loses its `grade` (a `ResponseRecorded@v1` and a `QuestionResolved@v1` of the first design); decoded, a correct answer
    is `Doubtful`; the log the rows stand for still satisfies every J, and nothing is counted as learned that was not confidently heard."""
    old = []
    for event in log:
        row = encode_event(event)
        payload = copy.deepcopy(row.payload)
        payload.pop("grade", None)
        old.append(decode_event(row.type_ref, row.cmd_id, row.at, payload))
    state = rehydrate(old)
    assert state.learned == frozenset()
    for invariant_id, j in ALL_J.items():
        assert j(state, tuple(old)), invariant_id
    for was, now in zip(log, old, strict=True):
        if hasattr(was, "grade") and was.grade is not None:
            assert now.grade is Grade.DOUBTFUL


@pytest.mark.invariant("TUT-I7", "pt-step")
@given(histories())
def test_a_log_survives_its_trip_through_the_published_rows_unchanged(log) -> None:
    rebuilt = [decode_event(*(lambda r: (r.type_ref, r.cmd_id, r.at, r.payload))(encode_event(e))) for e in log]
    assert rebuilt == list(log) and rehydrate(rebuilt) == rehydrate(log)
