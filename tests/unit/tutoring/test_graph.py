"""The turn graph's wiring, on its own (specs/001-tutoring contracts/turn-graph.md "Nodes and edges"; T161; TUT-D39): stub nodes that only say where the
run goes next, over the in-memory checkpointer. What is tested is `graph.py`: the edges, the join of the parallel pair, the interrupt of `ingest`,
the start at `entry` or `resume`, the checks on a node's update, the checkpoint after every node, and the runs of different sessions side by side.
The real nodes through the same graph are `test_graph_flows.py`."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from typing import Any

import pytest

from socratic_ai_tutor.tutoring.adapters.checkpointer import in_memory_checkpointer
from socratic_ai_tutor.tutoring.application.graph import INGEST, JOINED, ROUTES, START_AT, WAITING, GraphDefect, TurnGraph, build_graph
from socratic_ai_tutor.tutoring.application.nodes import END, NODES, OBSERVE
from socratic_ai_tutor.tutoring.application.parallel import PAIR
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


def graph_of(nodes: StubNodes, **options: Any) -> TurnGraph:
    return build_graph(nodes, in_memory_checkpointer(), **options)


def feed_of(*contributions: dict[str, Any]) -> Callable[[], dict[str, Any] | None]:
    queue = deque(contributions)
    return lambda: queue.popleft() if queue else None


def always() -> Callable[[], dict[str, Any] | None]:
    return lambda: dict(WORDS)


# --- the edges ------------------------------------------------------------------------------------------------------------------


def expected_edges() -> set[tuple[str, str]]:
    """The routing table as the library's edges: `observe` is both branches of the pair, `end` is the library's end, and both branches join."""
    edges = {("__start__", name) for name in START_AT}
    for source, places in ROUTES.items():
        for place in places:
            if place == END:
                edges.add((source, "__end__"))
            elif place == OBSERVE:
                edges.update((source, branch) for branch in PAIR)
            else:
                edges.add((source, place))
    edges.update((branch, JOINED) for branch in PAIR)
    return edges


def test_the_compiled_graph_has_exactly_the_edges_of_the_routing_table():
    assert graph_of(StubNodes()).edges() == expected_edges()


def test_the_routing_table_has_a_row_for_every_node_that_routes_and_leads_only_to_nodes():
    assert set(ROUTES) == set(NODES) - set(PAIR)
    assert all(place in {*NODES, OBSERVE, END} for places in ROUTES.values() for place in places)


def successors(node: str) -> list[tuple[str, str]]:
    """(goto word, the node that runs next) for each place a node may lead to; `observe` runs the pair and then the join."""
    return [(place, JOINED if place == OBSERVE else place) for place in sorted(ROUTES[node]) if place != END]


def route_to(target: str) -> tuple[str, list[tuple[str, str]]]:
    """The shortest run to the node `target`: where it starts (`resume` for `resume`, else `entry`) and [(node, goto word it writes)] up to the step
    into `target`."""
    if target == "resume":
        return "resume", []
    seen: dict[str, list[tuple[str, str]]] = {"entry": []}
    queue: deque[str] = deque(["entry"])
    while queue:
        node = queue.popleft()
        if node == target:
            return "entry", seen[node]
        for word, following in successors(node):
            if following not in seen:
                seen[following] = [*seen[node], (node, word)]
                queue.append(following)
    raise AssertionError(f"no run reaches {target}")


def script_to(target: str) -> tuple[str, dict[str, list[str]], list[str]]:
    """(start, the `goto` script that brings a run to `target`, the nodes that run up to and including it)."""
    start, path = route_to(target)
    goto: dict[str, list[str]] = {}
    for node, word in path:
        goto.setdefault(node, []).append(word)
    return start, goto, [node for node, _ in path] + [target]


EDGES = [(source, place) for source, places in sorted(ROUTES.items()) for place in sorted(places)]


@pytest.mark.parametrize(("source", "place"), EDGES)
def test_every_edge_of_the_table_is_taken_when_the_node_says_so(source: str, place: str):
    start, goto, stem = script_to(source)
    goto.setdefault(source, []).append(place)
    after = JOINED if place == OBSERVE else place
    if place not in (END, INGEST):
        goto.setdefault(after, []).append(END)
    graph = graph_of(StubNodes(goto))
    result = graph.run(SESSION, LEARNER, 1, "conn-1", None if place == INGEST else always(), start=start)
    seen = [name for name in result.steps if name not in PAIR]
    tail = [] if place in (END, INGEST) else [after]
    assert seen == stem + tail
    if place == INGEST:
        assert result.waiting
    else:
        assert result.outcome == "closed"
    if place == OBSERVE:  # both branches of the pair ran, between the node and the join
        between = result.steps[result.steps.index(source) + 1 : -1]
        assert set(between) == set(PAIR) and result.steps[-1] == JOINED


def test_a_place_the_edges_do_not_lead_to_is_a_defect_whatever_the_node():
    for source, places in sorted(ROUTES.items()):
        start, goto, _ = script_to(source)
        for bad in sorted((set(NODES) | {OBSERVE, END, "nowhere", None}) - set(places), key=str):
            scripted = {name: list(words) for name, words in goto.items()}
            scripted.setdefault(source, []).append(bad)  # type: ignore[arg-type]
            graph = graph_of(StubNodes(scripted))
            with pytest.raises(GraphDefect):
                graph.run(SESSION, LEARNER, 1, "conn-1", always(), start=start)


# --- where a run starts ---------------------------------------------------------------------------------------------------------


def test_a_run_starts_at_entry_and_a_reconnection_starts_at_resume_and_ends_at_entry():
    nodes = StubNodes()
    graph = graph_of(nodes)
    assert graph.run(SESSION, LEARNER, 1, "conn-1").steps == ("entry",)
    result = graph.run(SESSION, LEARNER, 2, "conn-2", start="resume")
    assert result.steps == ("resume", "entry") and result.outcome == WAITING
    with pytest.raises(ValueError):
        graph.run(SESSION, LEARNER, 1, "conn-1", start="ingest")


def test_the_run_begins_with_the_writers_identity_and_the_values_of_the_last_checkpoint():
    nodes = StubNodes(updates={"entry": {"attempts": 2, "cause_cmd_id": "cmd-1"}})
    graph = graph_of(nodes)
    graph.run(SESSION, LEARNER, 1, "conn-1")
    graph.run(SESSION, LEARNER, 2, "conn-2")
    first, second = nodes.states["entry"]
    assert (first["session_id"], first["epoch"], first["connection_id"]) == (SESSION, 1, "conn-1")
    assert (second["epoch"], second["connection_id"], second["attempts"], second["cause_cmd_id"]) == (2, "conn-2", 2, "cmd-1")


# --- ingest interrupts and deliver resumes ----------------------------------------------------------------------------------------


def test_ingest_stops_the_run_and_deliver_resumes_it_with_the_contribution():
    nodes = StubNodes(goto={"route": [END]})
    graph = graph_of(nodes)
    first = graph.run(SESSION, LEARNER, 1, "conn-1")
    assert first.waiting and first.steps == ("entry",) and nodes.received == []
    snapshot = graph.snapshot(SESSION, LEARNER)
    assert snapshot is not None and snapshot.waiting and snapshot.next == (INGEST,)
    taken = graph.deliver(SESSION, LEARNER, 1, "conn-1", dict(WORDS))
    assert taken.delivered and taken.outcome == "closed" and taken.steps[0] == INGEST  # resumed at ingest: no entry in between
    assert nodes.received == [WORDS] and nodes.states["ingest"][0]["goto"] == "ingest"
    assert nodes.calls.count("entry") == 1 and nodes.calls.count("commit_response") == 1


def test_the_first_pass_of_ingest_runs_no_node_code_and_costs_no_node_step():
    nodes = StubNodes()
    graph = graph_of(nodes)
    graph.run(SESSION, LEARNER, 1, "conn-1")
    assert nodes.calls == ["entry"] and graph.trace == ["entry"]


def test_deliver_starts_from_entry_when_the_thread_is_not_waiting_at_this_connection():
    nodes = StubNodes(goto={"route": [END]})
    graph = graph_of(nodes)
    # no thread at all
    taken = graph.deliver(SESSION, LEARNER, 1, "conn-1", dict(WORDS))
    assert taken.delivered and taken.steps[:2] == ("entry", INGEST)
    # a thread waiting for another connection
    graph.run("session-synthetic-2", LEARNER, 1, "conn-1")
    other = graph.deliver("session-synthetic-2", LEARNER, 2, "conn-2", dict(WORDS))
    assert other.delivered and other.steps[:2] == ("entry", INGEST)


def test_deliver_does_not_take_a_contribution_when_the_run_ends_before_it_waits():
    nodes = StubNodes(goto={"entry": [END]})
    graph = graph_of(nodes)
    result = graph.deliver(SESSION, LEARNER, 1, "conn-1", dict(WORDS))
    assert not result.delivered and result.outcome == "closed" and nodes.received == []


def test_deliver_goes_through_entry_when_the_store_says_the_waiting_thread_is_not_usable():
    seen: list[tuple[str, str]] = []

    def usable(values: Any, scope: Any, session_id: str) -> bool:
        seen.append((session_id, scope.learner_id))
        return len(seen) > 1

    nodes = StubNodes(goto={"route": [END]})
    graph = graph_of(nodes, usable=usable)
    graph.run(SESSION, LEARNER, 1, "conn-1")
    refused = graph.deliver(SESSION, LEARNER, 1, "conn-1", dict(WORDS))
    assert refused.steps[:2] == ("entry", INGEST) and seen == [(SESSION, LEARNER)]
    graph.run(SESSION, LEARNER, 1, "conn-1")
    accepted = graph.deliver(SESSION, LEARNER, 1, "conn-1", dict(WORDS))
    assert accepted.steps[0] == INGEST and len(seen) == 2


def test_a_fresh_run_on_a_waiting_thread_throws_the_interrupt_away_and_starts_at_entry():
    nodes = StubNodes(goto={"route": [END]})
    graph = graph_of(nodes)
    graph.run(SESSION, LEARNER, 1, "conn-1")
    again = graph.run(SESSION, LEARNER, 1, "conn-1")
    assert again.waiting and again.steps == ("entry",) and nodes.calls == ["entry", "entry"]
    assert graph.deliver(SESSION, LEARNER, 1, "conn-1", dict(WORDS)).outcome == "closed"


def test_the_feed_supplies_contributions_while_the_run_waits_and_the_run_stops_when_it_has_none():
    nodes = StubNodes()
    graph = graph_of(nodes)
    second = {**WORDS, "utterance_id": "u-2"}
    result = graph.run(SESSION, LEARNER, 1, "conn-1", feed_of(dict(WORDS), second))
    assert result.waiting and [r["utterance_id"] for r in nodes.received] == ["u-1", "u-2"]
    assert result.steps.count(INGEST) == 2 and result.steps.count("commit_response") == 2


# --- the parallel pair -------------------------------------------------------------------------------------------------------------


def test_the_pair_runs_in_one_step_and_the_join_runs_once_after_both():
    nodes = StubNodes(goto={"commit_response": [END]})
    graph = graph_of(nodes)
    result = graph.run(SESSION, LEARNER, 1, "conn-1", feed_of(dict(WORDS)))
    assert result.steps[:2] == ("entry", INGEST) and set(result.steps[2:4]) == set(PAIR) and result.steps[4] == JOINED
    assert nodes.calls.count(JOINED) == 1
    joined = nodes.states[JOINED][0]
    assert joined["input_verdict"] == {"kind": "Allow", "id": "verdict-1"} and joined["label"] == "Claim" and joined["band"] == "High"


def test_the_two_branches_see_the_same_state_and_neither_sees_the_other_ones_result():
    nodes = StubNodes(goto={"commit_response": [END]})
    graph = graph_of(nodes)
    graph.run(SESSION, LEARNER, 1, "conn-1", feed_of(dict(WORDS)))
    guard, understand = nodes.states["guard_in"][0], nodes.states["understand"][0]
    assert "label" not in guard and "input_verdict" not in understand
    assert guard["pending_input"] == understand["pending_input"] == WORDS


@pytest.mark.parametrize(
    ("branch", "update"),
    [
        ("guard_in", {"label": "Claim"}),
        ("guard_in", {"band": "High"}),
        ("guard_in", {"goto": "commit_response"}),
        ("understand", {"input_verdict": {"kind": "Allow"}}),
        ("understand", {"goto": END}),
        ("understand", {"attempts": 1}),
    ],
)
def test_a_branch_of_the_pair_may_write_only_its_own_keys_and_never_a_goto(branch: str, update: dict[str, Any]):
    graph = graph_of(StubNodes(updates={branch: update}))
    with pytest.raises(GraphDefect):
        graph.run(SESSION, LEARNER, 1, "conn-1", feed_of(dict(WORDS)))


# --- what a node may return ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("node", sorted(NODES))
def test_an_update_with_a_key_that_is_not_in_the_state_is_a_defect(node: str):
    start, goto, _ = script_to(JOINED if node in PAIR else node)
    graph = graph_of(StubNodes(goto, updates={node: {"learner_name": "synthetic"}}))
    with pytest.raises(GraphDefect):
        graph.run(SESSION, LEARNER, 1, "conn-1", always(), start=start)


def test_an_update_that_is_not_json_is_a_defect_and_the_message_holds_no_value():
    graph = graph_of(StubNodes(updates={"entry": {"draft": {"text": object()}}}))
    with pytest.raises(GraphDefect) as caught:
        graph.run(SESSION, LEARNER, 1, "conn-1")
    assert "entry" in str(caught.value) and "object" not in str(caught.value)


def test_a_node_that_does_not_say_where_the_run_goes_is_a_defect():
    class Silent(StubNodes):
        def route(self, state: Any, scope: Any) -> dict[str, Any]:
            super().route(state, scope)
            return {}

    graph = graph_of(Silent(goto={"entry": ["route"]}))
    with pytest.raises(GraphDefect):
        graph.run(SESSION, LEARNER, 1, "conn-1")


def test_a_defect_never_quotes_the_state(monkeypatch: pytest.MonkeyPatch):
    secret = "a learner's synthetic words"
    graph = graph_of(StubNodes(updates={"entry": {"pending_input": {"text": secret}, "learner_name": secret}}))
    with pytest.raises(GraphDefect) as caught:
        graph.run(SESSION, LEARNER, 1, "conn-1")
    assert secret not in str(caught.value)


# --- the run's limits and the thread ----------------------------------------------------------------------------------------------


def test_a_long_run_is_not_cut_at_the_librarys_default_limit_and_a_loop_that_never_stops_is_stopped():
    loops = 80  # a move is up to eight nodes: a run through a handful of moves is far past the library's default of 25 super-steps
    graph = graph_of(StubNodes(goto={"commit_move": ["commit_move"] * loops + [END]}))
    result = graph.run(SESSION, LEARNER, 1, "conn-1", feed_of(dict(WORDS)))
    assert result.outcome == "closed" and result.steps.count("commit_move") == loops + 1
    forever = graph_of(StubNodes(goto={"commit_move": ["commit_move"] * 1000}))
    with pytest.raises(Exception, match="recursion"):
        forever.run("session-synthetic-9", LEARNER, 1, "conn-1", feed_of(dict(WORDS)))


def test_a_run_needs_a_session_and_a_learner_that_are_ids():
    graph = graph_of(StubNodes())
    with pytest.raises(ValueError):
        graph.run("", LEARNER, 1, "conn-1")
    with pytest.raises(ValueError):
        graph.run(SESSION, "not an id!", 1, "conn-1")


def test_the_nodes_are_given_the_learner_of_the_run_as_their_scope():
    scopes: list[str] = []

    class Scoped(StubNodes):
        def entry(self, state: Any, scope: Any) -> dict[str, Any]:
            scopes.append(scope.learner_id)
            return super().entry(state, scope)

    graph = graph_of(Scoped())
    graph.run(SESSION, LEARNER, 1, "conn-1")
    graph.run("session-synthetic-2", "learner-synthetic-2", 1, "conn-1")
    assert scopes == [LEARNER, "learner-synthetic-2"]


def test_two_runs_on_one_thread_at_once_are_a_defect_and_runs_of_different_sessions_do_not_mix():
    inside = threading.Event()
    release = threading.Event()

    def hold(state: Any) -> None:
        inside.set()
        assert release.wait(10)

    nodes = StubNodes(hooks={"entry": hold})
    graph = graph_of(nodes)
    done: list[Any] = []
    worker = threading.Thread(target=lambda: done.append(graph.run(SESSION, LEARNER, 1, "conn-1")))
    worker.start()
    try:
        assert inside.wait(10)
        with pytest.raises(GraphDefect):
            graph.run(SESSION, LEARNER, 1, "conn-1")
    finally:
        release.set()
        worker.join(10)
    assert done and done[0].steps == ("entry",)


def test_runs_of_many_sessions_at_once_each_keep_their_own_steps_and_thread():
    nodes = StubNodes(goto={})
    graph = graph_of(nodes)
    results: dict[str, Any] = {}

    def work(index: int) -> None:
        session, learner = f"session-synthetic-{index}", f"learner-synthetic-{index}"
        results[session] = graph.run(session, learner, 1, "conn-1", feed_of({**WORDS, "utterance_id": f"u-{index}"}))

    threads = [threading.Thread(target=work, args=(i,)) for i in range(1, 9)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(results) == 8
    for index in range(1, 9):
        session = f"session-synthetic-{index}"
        snapshot = graph.snapshot(session, f"learner-synthetic-{index}")
        assert snapshot is not None and snapshot.values["session_id"] == session
        assert snapshot.values["pending_input"]["utterance_id"] == f"u-{index}" and results[session].steps.count(INGEST) == 1


def test_a_thread_is_read_back_with_its_history_newest_first_and_each_checkpoint_by_its_id():
    graph = graph_of(StubNodes(goto={"route": [END]}))
    graph.run(SESSION, LEARNER, 1, "conn-1", feed_of(dict(WORDS)))
    history = graph.history(SESSION, LEARNER)
    assert len(history) > 5 and history[0].step is not None and history[-1].step is not None
    steps = [h.step for h in history]
    assert steps == sorted(steps, reverse=True)
    middle = history[len(history) // 2]
    assert middle.checkpoint_id is not None
    found = graph.at(SESSION, LEARNER, middle.checkpoint_id)
    assert found is not None and found.checkpoint_id == middle.checkpoint_id and found.values == middle.values
    assert graph.snapshot("session-synthetic-404", LEARNER) is None
