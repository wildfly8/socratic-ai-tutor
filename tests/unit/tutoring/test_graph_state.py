"""The state schema of the turn graph (specs/001-tutoring contracts/turn-graph.md "State (checkpointed)"; T161): the contract's keys and the extension
keys of `nodes.py`, one last-value channel for each, so that the library itself refuses two writers of one key in one super-step."""

from __future__ import annotations

import json
from typing import Any

import pytest
from langgraph.channels.last_value import LastValue
from langgraph.errors import InvalidUpdateError
from langgraph.graph import END, START, StateGraph

from socratic_ai_tutor.tutoring.adapters.checkpointer import in_memory_checkpointer
from socratic_ai_tutor.tutoring.application import turn_state
from socratic_ai_tutor.tutoring.application.graph import NodeLabel, OutcomeLabel, build_graph
from socratic_ai_tutor.tutoring.application.nodes import EXTENSION_KEYS, NODES, STATE_KEYS
from socratic_ai_tutor.tutoring.application.turn_state import LEARNER_KEY, THREAD_KEY, TURN_KEYS, TurnState, thread_config
from tests.unit.tutoring.graph_stubs import StubNodes


def test_the_schema_has_the_contracts_keys_and_the_extension_keys_and_nothing_else():
    assert set(STATE_KEYS) | set(EXTENSION_KEYS) == TURN_KEYS
    assert len(TURN_KEYS) == len(STATE_KEYS) + len(EXTENSION_KEYS)  # no key is both


def test_every_key_of_the_state_is_a_last_value_channel_so_no_key_has_a_reducer():
    graph = build_graph(StubNodes(), in_memory_checkpointer())
    channels: dict[str, Any] = graph._graph.channels
    for key in TURN_KEYS:
        assert isinstance(channels[key], LastValue), key


def test_the_library_refuses_a_super_step_in_which_two_nodes_write_the_same_key():
    """The contract's "disjoint keys" of the parallel pair is not a convention: the schema has no reducer, so the library raises."""

    def first(state: TurnState) -> dict[str, Any]:
        return {"label": "Claim"}

    def second(state: TurnState) -> dict[str, Any]:
        return {"label": "Question"}

    builder: StateGraph[TurnState] = StateGraph(TurnState)
    builder.add_node("first", first)
    builder.add_node("second", second)
    builder.add_edge(START, "first")
    builder.add_edge(START, "second")
    builder.add_edge("first", END)
    builder.add_edge("second", END)
    with pytest.raises(InvalidUpdateError):
        builder.compile().invoke({"session_id": "session-synthetic-1"})


def test_two_nodes_that_write_different_keys_in_one_super_step_both_land():
    def first(state: TurnState) -> dict[str, Any]:
        return {"input_verdict": {"kind": "Allow"}}

    def second(state: TurnState) -> dict[str, Any]:
        return {"label": "Claim", "band": "High"}

    builder: StateGraph[TurnState] = StateGraph(TurnState)
    builder.add_node("first", first)
    builder.add_node("second", second)
    builder.add_edge(START, "first")
    builder.add_edge(START, "second")
    out = builder.compile().invoke({"session_id": "session-synthetic-1"})
    assert out["input_verdict"] == {"kind": "Allow"} and out["label"] == "Claim" and out["band"] == "High"


def test_a_key_written_twice_in_successive_steps_keeps_the_last_value_even_when_it_goes_back_to_none():
    graph = build_graph(StubNodes(updates={"entry": {"draft": {"text": "a"}}, "route": {"draft": None}}), in_memory_checkpointer())
    graph.run("session-synthetic-1", "learner-synthetic-1", 1, "conn-1")
    assert graph.snapshot("session-synthetic-1", "learner-synthetic-1").values["draft"] == {"text": "a"}  # type: ignore[union-attr]


def test_the_state_of_a_checkpoint_is_json_primitive_all_through_a_run():
    nodes = StubNodes(goto={"route": ["decide_move", "end"]}, updates={"decide_move": {"allowed": ["Ask", "Probe"], "attempts": 1}})
    graph = build_graph(nodes, in_memory_checkpointer())
    feed = iter(
        [
            {
                "utterance_id": "u-1",
                "modality": "typed",
                "text": "words",
                "hypotheses": [],
                "pasted": False,
                "at": "2026-12-03T12:00:00+00:00",
            }
        ]
    )
    graph.run("session-synthetic-1", "learner-synthetic-1", 1, "conn-1", lambda: next(feed, None))
    history = graph.history("session-synthetic-1", "learner-synthetic-1")
    assert history
    for snapshot in history:
        assert json.loads(json.dumps(snapshot.values)) == snapshot.values


def test_the_config_of_a_thread_names_the_session_and_the_learner_and_nothing_else():
    config = thread_config("session-synthetic-1", "learner-synthetic-1")
    assert config["configurable"] == {THREAD_KEY: "session-synthetic-1", LEARNER_KEY: "learner-synthetic-1"}
    assert thread_config("s-1", "l-1", note="x")["configurable"]["note"] == "x"  # type: ignore[typeddict-item]
    assert turn_state.RECURSION_LIMIT > 25


def test_the_labels_of_the_spans_name_every_node_and_every_way_a_node_ends():
    assert {label.value for label in NodeLabel} == set(NODES) and {label.name for label in NodeLabel} == set(NODES)
    ends = {"continued", "waiting", "closed", "paused", "fenced", "unknown_session", "refused", "stuck", "blocked"}
    assert {label.value for label in OutcomeLabel} == ends and {label.name for label in OutcomeLabel} == ends
