"""The turn driver (specs/001-tutoring contracts/turn-graph.md "The driver (not a node)"; TUT-D6, TUT-Q8, TUT-Q11, TUT-I9; T162): held
utterances, the silence timer and its pause after two silences, the budget timer, fencing, the first run of a connection and the re-arming of the
timers after a restart, over the real graph and the in-memory store with a fake clock. Synthetic words only."""

from __future__ import annotations

import ast
import inspect
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import pytest

from socratic_ai_tutor.tutoring.application import ids, turn_driver
from socratic_ai_tutor.tutoring.application.turn_driver import (
    CLOSED,
    END_SILENCE_MS_MAX,
    FENCED,
    HELD,
    IDLE,
    REFUSED,
    TAKEN,
    DriverConfig,
    DriverConfigError,
    TurnDriver,
)
from socratic_ai_tutor.tutoring.domain import MoveCommitted, PauseReason, ResponseRecorded
from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld
from tests.property.tutoring.factories import SAYS, validity_plan

WORDS = SAYS["c-validity"]


class Pauser:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, str]] = []

    def pause(self, scope: Any, session_id: str, reason: Any, cause: str) -> None:
        self.calls.append((reason, cause))


class Reentrant:
    """A runner that hears four more contributions while it delivers the first: the driver is busy, so they are held."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.driver, self.heard = inner, None, []

    def run(self, *args: Any, **options: Any) -> Any:
        return self.inner.run(*args, **options)

    def deliver(self, session_id: str, learner_id: str, epoch: int, connection_id: str, contribution: Mapping[str, Any]) -> Any:
        if self.driver is not None and not self.heard:
            self.heard = [self.driver.hear(contribution_of(n)).outcome for n in range(2, 6)]
        return self.inner.deliver(session_id, learner_id, epoch, connection_id, contribution)


WORLD: GraphWorld


def contribution_of(number: int) -> dict[str, Any]:
    return WORLD.says(f"utterance-{number}", f"held words number {number}")


def setup(config: DriverConfig | None = None, wrap: Any = None) -> tuple[GraphWorld, TurnDriver, Pauser]:
    global WORLD
    world = WORLD = GraphWorld(validity_plan())
    assert world.start().ok
    pauser = Pauser()
    runner = wrap(world.graph) if wrap is not None else world.graph
    driver = TurnDriver(runner, world.store, pauser, world.clock, world.scope, world.session_id, "conn-1", config)
    if wrap is not None:
        runner.driver = driver
    return world, driver, pauser


def responses(world: GraphWorld) -> list[Any]:
    return [item.event for item in world.events() if isinstance(item.event, ResponseRecorded)]


# --- configuration ----------------------------------------------------------------------------------------------------------------


def test_the_silence_timer_must_be_longer_than_the_voice_gateways_silence_window():
    assert END_SILENCE_MS_MAX == 6000 and DriverConfig().silence_s == 20.0 and DriverConfig().max_held == 3
    for refused in (0.5, 6.0, END_SILENCE_MS_MAX / 1000):
        with pytest.raises(DriverConfigError):
            DriverConfig(silence_s=refused)
    assert DriverConfig(silence_s=6.001).silence_s == 6.001
    with pytest.raises(DriverConfigError):
        DriverConfig(max_held=-1)


def test_the_driver_imports_no_framework():
    tree = ast.parse(inspect.getsource(turn_driver))
    named = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)} | {
        alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names
    }
    assert not [name for name in named if name.split(".")[0] in {"langgraph", "langchain_core", "psycopg"}]


# --- connecting -------------------------------------------------------------------------------------------------------------------


def test_the_first_run_of_a_started_session_begins_at_entry_and_arms_the_silence_timer():
    world, driver, _ = setup()
    assert driver.connect() == IDLE
    assert [e.move.value for e in (i.event for i in world.events()) if isinstance(e, MoveCommitted)] == ["Frame", "Ask"]
    assert world.graph.trace[0] == "entry" and "resume" not in world.graph.trace
    assert driver.silence_due_at == world.clock.now() + timedelta(seconds=20)


def test_a_connection_to_a_session_that_has_gone_on_begins_at_resume_and_welcomes_the_learner_back():
    world, first, _ = setup()
    first.connect()
    world.advance(30)
    second = TurnDriver(world.graph, world.store, Pauser(), world.clock, world.scope, world.session_id, "conn-2")
    assert second.connect() == IDLE
    assert "resume" in world.graph.trace and world.state().epoch == 2
    assert first.hear(contribution_of(1)).outcome == FENCED  # the first connection is fenced by the new epoch


# --- the learner and the held utterances -----------------------------------------------------------------------------------------


def test_a_contribution_to_a_waiting_session_is_taken_and_stops_the_silence_timer():
    world, driver, _ = setup()
    driver.connect()
    assert driver.hear(contribution_of(1)).outcome == TAKEN
    assert [r.text.reveal() for r in responses(world)] == ["held words number 1"]
    assert driver.silence_due_at is not None and driver.silence_due_at > world.clock.now()  # re-armed for the new prompt, not the old one


def test_contributions_that_arrive_during_a_run_are_held_up_to_three_in_arrival_order_and_offered_when_the_session_waits():
    world, driver, _ = setup(wrap=Reentrant)
    driver.connect()
    assert driver.hear(contribution_of(1)).outcome == TAKEN
    assert driver._runner.heard == [HELD, HELD, HELD, REFUSED]  # three held, the fourth refused, none dropped silently
    assert [r.text.reveal() for r in responses(world)] == [f"held words number {n}" for n in (1, 2, 3, 4)]
    assert driver.held == 0


def test_a_driver_that_holds_none_refuses_every_contribution_that_arrives_during_a_run():
    _, driver, _ = setup(DriverConfig(max_held=0), wrap=Reentrant)
    driver.connect()
    driver.hear(contribution_of(1))
    assert driver._runner.heard == [REFUSED] * 4


def test_a_session_that_is_closed_takes_nothing():
    world, driver, _ = setup()
    driver.connect()
    # a stop closes the session: the next contribution is refused
    from socratic_ai_tutor.tutoring.application.nodes import stop_control

    driver.hear(stop_control("stop-1", world.at()))
    assert world.state().status.terminal
    assert driver.hear(contribution_of(9)).outcome == REFUSED
    assert driver.tick() == CLOSED


# --- the silence timer ------------------------------------------------------------------------------------------------------------


def test_the_silence_timer_fires_after_its_wait_and_not_before_and_delivers_one_silence_derived_from_the_prompt():
    world, driver, pauser = setup()
    driver.connect()
    prompt = world.state().last_prompt
    assert prompt is not None
    world.advance(19.9)
    driver.tick()
    assert responses(world) == []  # not yet
    world.advance(0.2)
    driver.tick()
    [silence] = responses(world)
    assert silence.cmd_id == ids.response_id(world.session_id, ids.silence_utterance_id(prompt.pid)) and silence.label.value == "Silence"
    driver.tick()  # the timer is for the next prompt now: nothing more fires at this instant
    assert len(responses(world)) == 1 and pauser.calls == []


def test_a_silence_that_fires_again_after_a_restart_records_nothing_twice():
    world, driver, _ = setup()
    driver.connect()
    prompt = world.state().last_prompt
    world.advance(21)
    driver.tick()
    again = TurnDriver(world.graph, world.store, Pauser(), world.clock, world.scope, world.session_id, "conn-1")
    again.rearm()
    again._silence_prompt, again._silence_at = prompt.pid, world.clock.now()  # type: ignore[union-attr]
    again.tick()
    assert len([r for r in responses(world) if r.label.value == "Silence" and r.pid == prompt.pid]) == 1


def test_two_consecutive_silences_pause_the_session_with_no_response():
    world, driver, pauser = setup()
    driver.connect()
    world.advance(21)
    driver.tick()
    assert pauser.calls == []
    world.advance(21)
    driver.tick()
    assert [reason for reason, _ in pauser.calls] == [PauseReason.NO_RESPONSE]


def test_speech_between_two_silences_means_they_are_not_consecutive():
    world, driver, pauser = setup()
    driver.connect()
    world.advance(21)
    driver.tick()
    driver.hear(contribution_of(1))
    world.advance(21)
    driver.tick()
    assert pauser.calls == []


# --- the budget timer -------------------------------------------------------------------------------------------------------------


def test_the_budget_timer_is_armed_from_the_logs_active_time_and_ends_the_lesson_with_a_wrap_up_when_it_fires():
    world, driver, _ = setup()
    driver.connect()
    params = world.state().plan.params
    assert driver.budget_due_at == world.clock.now() + timedelta(seconds=params.budget_s - params.wrap_up_reserve_s)
    world.advance(params.budget_s - params.wrap_up_reserve_s + 1)
    assert driver.silence_due_at is not None and driver.silence_due_at < world.clock.now()  # both are due: the budget comes first
    driver.tick()
    kinds = [i.event.move.value for i in world.events() if isinstance(i.event, MoveCommitted)]
    assert kinds[-1] == "WrapUp"


# --- fencing and restarts ---------------------------------------------------------------------------------------------------------


def test_a_driver_whose_epoch_is_no_longer_the_stores_does_nothing_more():
    world, driver, pauser = setup()
    driver.connect()
    driver.hear(contribution_of(1))
    world.reconnect(connection="conn-2")  # another connection takes the session: a new epoch
    before = len(world.events())
    world.advance(100)
    assert driver.tick() == FENCED and driver.hear(contribution_of(2)).outcome == FENCED
    assert len(world.events()) == before and driver.fenced and driver.silence_due_at is None and driver.budget_due_at is None
    assert pauser.calls == []


def test_after_a_restart_the_timers_are_derived_from_the_store_and_no_run_is_started():
    world, driver, _ = setup()
    driver.connect()
    world.advance(5)
    runs = len(world.graph.trace)
    restarted = TurnDriver(world.graph, world.store, Pauser(), world.clock, world.scope, world.session_id, "conn-1")
    assert restarted.rearm() == IDLE
    assert len(world.graph.trace) == runs  # nothing ran
    assert restarted.silence_due_at == world.clock.now() + timedelta(seconds=20) and restarted.budget_due_at is not None
