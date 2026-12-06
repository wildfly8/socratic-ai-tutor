"""The parallel pair and its shuffle hook (specs/001-tutoring contracts/turn-graph.md; T161; `007-evaluation` EVL-P2 S2; TUT-D16): `guard_in` and
`understand` write disjoint keys and the join reads them by name, so the order they finish in changes nothing a lesson records. `Turnstile` makes the
order a parameter, and these tests run the same turn with the guard first, understanding first and a seeded mix."""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

from socratic_ai_tutor.tutoring.adapters.checkpointer import in_memory_checkpointer
from socratic_ai_tutor.tutoring.application.graph import JOINED, TurnGraph, build_graph
from socratic_ai_tutor.tutoring.application.nodes import END
from socratic_ai_tutor.tutoring.application.parallel import (
    GUARD_IN,
    PAIR,
    PAIR_WRITES,
    UNDERSTAND,
    Canonical,
    Reversed,
    Shuffled,
    Turnstile,
    TurnstileStuck,
)
from tests.unit.tutoring.graph_stubs import StubNodes

SESSION, LEARNER = "session-synthetic-1", "learner-synthetic-1"
WORDS = {
    "utterance_id": "u-1",
    "modality": "typed",
    "text": "synthetic words",
    "hypotheses": [],
    "pasted": False,
    "at": "2026-12-03T12:00:00+00:00",
}


def graph_with(order: Any, nodes: StubNodes | None = None) -> tuple[TurnGraph, StubNodes, Turnstile]:
    stub = nodes or StubNodes(goto={"commit_response": [END]})
    turnstile = Turnstile(order)
    return build_graph(stub, in_memory_checkpointer(), turnstile=turnstile), stub, turnstile


def turn(graph: TurnGraph, session: str = SESSION) -> Any:
    feed = iter([dict(WORDS)])
    return graph.run(session, LEARNER, 1, "conn-1", lambda: next(feed, None))


# --- the orders and the turnstile ---------------------------------------------------------------------------------------------------


def test_the_orders_name_each_branch_of_the_pair_once():
    assert Canonical().order(1) == (GUARD_IN, UNDERSTAND) and Reversed().order(1) == (UNDERSTAND, GUARD_IN)
    for seed in range(5):
        for run in range(1, 20):
            assert sorted(Shuffled(seed).order(run)) == sorted(PAIR)


def test_a_seeded_order_is_a_function_of_the_seed_and_the_run_and_both_orders_occur():
    first = [Shuffled(7).order(run) for run in range(1, 30)]
    assert first == [Shuffled(7).order(run) for run in range(1, 30)]
    assert {Shuffled(seed).order(1) for seed in range(40)} == {PAIR, PAIR[::-1]}
    assert first != [Shuffled(8).order(run) for run in range(1, 30)]


def test_the_branch_that_is_behind_in_the_order_waits_for_the_one_before_it():
    for order in (Canonical(), Reversed()):
        gate = Turnstile(order)
        seen: list[str] = []

        def branch(name: str, delay: float, gate: Turnstile = gate, seen: list[str] = seen) -> None:
            with gate.passage("thread-1", 5, name):
                time.sleep(delay)
                seen.append(name)

        # the branch that must go second starts first and is slow to finish if it is let in: it is not
        second = order.order(1)[1]
        first = order.order(1)[0]
        threads = [threading.Thread(target=branch, args=(second, 0.0)), threading.Thread(target=branch, args=(first, 0.05))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        assert seen == [first, second] and gate.orders == [order.order(1)]


def test_a_branch_that_raises_releases_the_one_behind_it():
    gate = Turnstile(Canonical())
    done: list[str] = []

    def failing() -> None:
        try:
            with gate.passage("thread-1", 1, GUARD_IN):
                raise RuntimeError("the guard failed")
        except RuntimeError:
            done.append("guard raised")

    def waiting() -> None:
        with gate.passage("thread-1", 1, UNDERSTAND):
            done.append("understand ran")

    threads = [threading.Thread(target=waiting), threading.Thread(target=failing)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert sorted(done) == ["guard raised", "understand ran"]


def test_a_branch_that_waits_too_long_fails_loudly_instead_of_hanging():
    gate = Turnstile(Canonical(), wait_s=0.05)
    with pytest.raises(TurnstileStuck), gate.passage("thread-1", 1, UNDERSTAND):  # the guard never passes
        pass


def test_an_order_that_does_not_name_each_branch_once_is_refused():
    class Bad:
        def order(self, run: int) -> tuple[str, ...]:
            return (GUARD_IN, GUARD_IN)

    with pytest.raises(ValueError), Turnstile(Bad()).passage("thread-1", 1, GUARD_IN):
        pass


def test_steps_of_different_sessions_are_ordered_independently():
    gate = Turnstile(Reversed())
    with gate.passage("thread-a", 1, UNDERSTAND), gate.passage("thread-b", 1, UNDERSTAND):
        pass
    assert gate.orders == [Reversed().order(1), Reversed().order(2)]


# --- the graph with the turnstile ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("order", [Canonical(), Reversed()])
def test_the_pair_runs_in_the_order_the_turnstile_names(order: Any):
    graph, nodes, turnstile = graph_with(order)
    result = turn(graph)
    ran = [name for name in nodes.calls if name in PAIR]
    assert tuple(ran) == order.order(1) and turnstile.orders == [order.order(1)]
    assert result.steps[2:4] == order.order(1) and result.steps[4] == JOINED


def test_the_join_and_everything_after_it_are_the_same_whichever_branch_goes_first():
    outcomes = []
    for order in [Canonical(), Reversed(), *(Shuffled(seed) for seed in range(12))]:
        graph, nodes, _ = graph_with(order)
        result = turn(graph)
        outcomes.append((result.state, [name for name in result.steps if name not in PAIR], nodes.states[JOINED][0]))
    assert all(outcome == outcomes[0] for outcome in outcomes)


def test_a_whole_turn_through_many_moves_is_the_same_under_every_seed():
    script = {"commit_response": ["decide_move"], "decide_move": ["count_attempt", "commit_move"], "route": [END]}
    results = []
    for seed in range(10):
        graph, _, _ = graph_with(Shuffled(seed), StubNodes(script))
        result = turn(graph)
        results.append((result.state, [name for name in result.steps if name not in PAIR]))
    assert all(r == results[0] for r in results)


def test_each_session_has_its_own_pair_even_when_two_turns_run_at_once():
    graph, _, turnstile = graph_with(Shuffled(3))
    sessions = [f"session-synthetic-{i}" for i in range(1, 7)]
    results: dict[str, Any] = {}
    threads = [threading.Thread(target=lambda s=s: results.__setitem__(s, turn(graph, s))) for s in sessions]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(results) == 6 and len(turnstile.orders) == 6
    assert all(set(r.steps[2:4]) == set(PAIR) and r.steps[4] == JOINED for r in results.values())


def test_the_branches_write_disjoint_keys():
    assert not PAIR_WRITES[GUARD_IN] & PAIR_WRITES[UNDERSTAND]
    assert "goto" not in PAIR_WRITES[GUARD_IN] | PAIR_WRITES[UNDERSTAND]
