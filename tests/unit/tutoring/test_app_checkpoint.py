"""T047: the checkpoint of the turn graph and the parallel pair (contracts/turn-graph.md; TUT-D2, TUT-D16; TUT-P2 S-P2.1)."""

from __future__ import annotations

import json
import threading

import pytest

from socratic_ai_tutor.tutoring.application import checkpoint as cp
from socratic_ai_tutor.tutoring.application.checkpoint import Committed, Draft, Heard, Pending, TurnState
from socratic_ai_tutor.tutoring.application.parallel import SequentialParallel, ShuffledParallel, ThreadedParallel


def full_state() -> TurnState:
    return TurnState(
        cp.REALIZE, 2, "conn-2", "cause-1",
        Pending("u-1", "p-1", "a synthetic answer", (("a synthetic answer", 0.9), ("another hearing", 0.4)), 0.9),
        Heard("Correct", "Confident", "a synthetic answer", 0.925, "tolerant", None, False, "verdict-1", None),
        "Hint", "next_hint", 1, True, False,
        Draft("Think of the little bird.", "realizer-golden", 12, "verdict-2", "h" * 64, "policy-synthetic-1", "Allow"),
        Committed("evt-9", "cmd-9", 9), 2, 45, (Pending("u-2", "p-1", "held words", (), 0.8),))


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_checkpoint_survives_json_whole() -> None:
    state = full_state()
    assert TurnState.from_json(json.loads(json.dumps(state.to_json()))) == state
    bare = TurnState(cp.INGEST, 1, "conn-1")
    assert TurnState.from_json(json.loads(json.dumps(bare.to_json()))) == bare


@pytest.mark.invariant("TUT-P2", "unit")
def test_a_checkpoint_missing_optional_parts_reads_with_their_defaults_and_a_broken_one_raises() -> None:
    minimal = TurnState.from_json({"node": cp.INGEST, "epoch": 1, "connection_id": "conn-1"})
    assert minimal == TurnState(cp.INGEST, 1, "conn-1")
    for broken in ({}, {"node": "ingest"}, {"node": "ingest", "epoch": 1, "connection_id": "c", "pending": {"utterance_id": "u"}},
                   {"node": "ingest", "epoch": 1, "connection_id": "c", "draft": {"unexpected": 1}}):
        with pytest.raises((KeyError, TypeError, ValueError)):
            TurnState.from_json(broken)


def test_a_state_moves_to_another_node_without_touching_the_original() -> None:
    state = TurnState(cp.UNDERSTAND, 1, "conn-1", attempts=1)
    moved = state.at(cp.COMMIT_RESPONSE, attempts=0)
    assert (state.node, state.attempts, moved.node, moved.attempts) == (cp.UNDERSTAND, 1, cp.COMMIT_RESPONSE, 0)
    assert moved.connection_id == "conn-1" and moved is not state


def test_what_the_child_said_and_the_tutor_drafted_never_show_in_a_repr() -> None:
    shown = repr(full_state())
    for secret in ("a synthetic answer", "another hearing", "Think of the little bird", "held words"):
        assert secret not in shown


def test_the_nodes_are_the_contracts_and_the_graph_rests_where_it_waits() -> None:
    assert cp.NODES == ("ingest", "understand", "commit_response", "decide_move", "realize", "guard_out", "commit_move", "speak", "route", "end")
    assert frozenset({cp.INGEST, cp.END}) == cp.WAITING


# --- the parallel pair --------------------------------------------------------------------------------------------------------------


def recording() -> tuple[list[str], object, object]:
    order: list[str] = []

    def first() -> int:
        order.append("first")
        return 1

    def second() -> str:
        order.append("second")
        return "two"

    return order, first, second


def test_the_sequential_pair_runs_in_the_given_order() -> None:
    order, first, second = recording()
    assert SequentialParallel().both(first, second) == (1, "two") and order == ["first", "second"]  # type: ignore[arg-type]


def test_the_shuffled_pair_returns_in_the_given_order_whatever_ran_first_and_repeats_for_a_seed() -> None:
    seen: set[tuple[str, ...]] = set()
    for seed in range(12):
        order, first, second = recording()
        assert ShuffledParallel(seed).both(first, second) == (1, "two") and sorted(order) == ["first", "second"]  # type: ignore[arg-type]
        seen.add(tuple(order))
        again, first2, second2 = recording()
        ShuffledParallel(seed).both(first2, second2)  # type: ignore[arg-type]
        assert again == order
    assert seen == {("first", "second"), ("second", "first")}  # both orders happen across seeds


def test_the_shuffled_order_changes_from_one_pair_to_the_next() -> None:
    parallel = ShuffledParallel(7)
    orders = set()
    for _ in range(16):
        order, first, second = recording()
        parallel.both(first, second)  # type: ignore[arg-type]
        orders.add(tuple(order))
    assert len(orders) == 2


def test_the_threaded_pair_overlaps_and_returns_in_the_given_order() -> None:
    parallel = ThreadedParallel()
    try:
        started = threading.Barrier(2, timeout=5)  # both calls must be running at once to pass the barrier

        def first() -> str:
            started.wait()
            return "a"

        def second() -> str:
            started.wait()
            return "b"

        assert parallel.both(first, second) == ("a", "b")
    finally:
        parallel.close()


def test_the_threaded_pair_waits_for_both_before_it_raises_the_firsts_failure_or_the_seconds() -> None:
    parallel = ThreadedParallel()
    try:
        finished = threading.Event()

        def slow() -> str:
            threading.Event().wait(0.05)
            finished.set()
            return "slow"

        def fails() -> int:
            raise KeyError("first")

        with pytest.raises(KeyError):
            parallel.both(fails, slow)
        assert finished.is_set()  # nothing is left running behind the exception
        with pytest.raises(ValueError):
            parallel.both(slow, lambda: (_ for _ in ()).throw(ValueError("second")))
    finally:
        parallel.close()
