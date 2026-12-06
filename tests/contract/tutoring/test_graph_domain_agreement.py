"""The turn graph agrees with the domain (specs/001-tutoring contracts/turn-graph.md; TUT-D12, TUT-P2, TUT-P3; T164): the graph is wiring, and the domain decides.

* The commands the graph commits are the commands a loop with no framework commits over the same scripted ports (`PlainRunner`, the plain loop
  of the same nodes): the logs of the two are equal, scenario by scenario.
* At every node the state the node writes agrees with the domain: what `entry` routes to is what `next(rehydrate(store))` says (or the cursor of
  a checkpoint that validates against the store), and what `decide_move` writes as `allowed` and `chosen_move` is `allowed(s)` and `policy(s)`.
* The graph writes no event of its own and takes no decision `decide` refuses: every event in the store came out of the committer's `execute`,
  and no command the graph sent was rejected.
* A mutant of the routing table or of the checkpoint validation is caught by these checks (the two tests at the end).

`check_agreement` is what `tests/integration/tutoring/test_graph_agreement_pg.py` runs over the PostgreSQL saver. Synthetic words only."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import pytest

from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application import graph as graph_module
from socratic_ai_tutor.tutoring.application import nodes as nodes_module
from socratic_ai_tutor.tutoring.application.graph import ROUTES, GraphDefect, build_graph
from socratic_ai_tutor.tutoring.application.nodes import TurnNodes
from socratic_ai_tutor.tutoring.domain import rehydrate
from socratic_ai_tutor.tutoring.domain.envelope import allowed, policy
from socratic_ai_tutor.tutoring.domain.resume import NextKind, next_step
from socratic_ai_tutor.tutoring.testing.doubles import CrashInjector, ScriptedLearner
from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from tests.property.tutoring.factories import validity_plan
from tests.unit.tutoring import test_app_nodes_flows as flows

pytestmark = [pytest.mark.invariant("TUT-P2", "contract"), pytest.mark.invariant("TUT-P3", "contract")]


class Audited:
    """The real nodes, each checked against the domain as it returns (and counted, so that a test knows they were looked at)."""

    def __init__(self, inner: TurnNodes, world: GraphWorld) -> None:
        self._inner, self._world = inner, world
        self.audited: dict[str, int] = {}

    def __getattr__(self, name: str) -> Callable[..., Any]:
        function = getattr(self._inner, name)
        if name not in ("entry", "decide_move"):
            return function  # type: ignore[no-any-return]

        def audit(state: Mapping[str, Any], scope: LearnerScope) -> Any:
            update = function(state, scope)
            s = rehydrate(item.event for item in self._world.events())
            assert s is not None
            self.audited[name] = self.audited.get(name, 0) + 1
            if name == "entry" and update.get("goto") in ("ingest", "decide_move"):
                following = next_step(s)
                assert following is not None, "entry sent the run on in a session that is over"
                if update["goto"] == "ingest":
                    assert following.kind is NextKind.REASK and not s.reengage, "entry waits where the domain says to ask something"
                else:
                    assert following.kind is not NextKind.REASK or s.reengage, "entry decides where the domain says the session waits"
            if name == "decide_move" and update.get("chosen_move") is not None:
                chosen = policy(s)
                assert chosen is not None and update["chosen_move"] == chosen.move.value, "decide_move chose another move than the policy"
                assert set(update["allowed"]) == {move.value for move in allowed(s)}, (
                    "decide_move wrote an envelope that is not the domain's"
                )
            return update

        return audit


class Watched:
    """The committer's `execute`, recorded: what the graph asked, what the domain answered and the events that came out."""

    def __init__(self, world: GraphWorld) -> None:
        self.results: list[Any] = []
        real = world.committer.execute

        def execute(scope: LearnerScope, session_id: str, command: Any) -> Any:
            result = real(scope, session_id, command)
            self.results.append(result)
            return result

        world.committer.execute = execute  # type: ignore[method-assign]


def check_agreement(make: Callable[[], GraphWorld], scenario: str | Callable[[Any], list[Any]]) -> tuple[GraphWorld, Audited]:
    """Play the scenario through the graph over `make()`'s world with every node audited, and check the three agreements; returns the world."""
    world = make()
    assert world.start().ok
    started = len(world.events())
    watched = Watched(world)
    audited = Audited(TurnNodes(world.ports), world)
    graph = build_graph(audited, world.runner.saver, usable=None)  # type: ignore[arg-type, attr-defined]
    script = flows.SCENARIOS[scenario] if isinstance(scenario, str) else scenario
    learner = ScriptedLearner(*script(world))
    graph.run(world.session_id, world.learner_id, world.state().epoch, "conn-1", learner)
    fed = [id_ for result in watched.results for id_ in (i.event_id for i in result.events)]
    stored = [item.event_id for item in world.events()][started:]
    assert set(stored) <= set(fed), "the store holds an event that did not come out of the committer: the graph wrote one of its own"
    assert all(result.rejection is None and result.refusal is None for result in watched.results), "a command of the graph was refused"
    return world, audited


def memory_world() -> GraphWorld:
    return GraphWorld(validity_plan())


@pytest.mark.parametrize("scenario", sorted(flows.SCENARIOS))
def test_the_commands_the_graph_commits_are_the_ones_a_loop_without_the_framework_commits(scenario: str) -> None:
    graph_world, audited = check_agreement(memory_world, scenario)
    plain = flows.fresh()
    plain.run(ScriptedLearner(*flows.SCENARIOS[scenario](plain)))
    assert flows.log(graph_world) == flows.log(plain)
    assert audited.audited.get("entry", 0) >= 1 and audited.audited.get("decide_move", 0) >= 1


def test_the_graph_does_not_exist_apart_from_the_nodes_the_world_of_plain_nodes_is_the_same_world() -> None:
    assert isinstance(flows.fresh(), TutoringWorld) and not isinstance(flows.fresh(), GraphWorld)


# --- a mutant of the routing table, a mutant of the checkpoint validation ---------------------------------------------------------


def test_a_mutant_of_the_routing_table_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    for source, lost in (("count_attempt", "call_model"), ("guard_out", "commit_move"), ("commit_move", "speak"), ("route", "ingest")):
        mutant = {**ROUTES, source: ROUTES[source] - {lost}}
        with monkeypatch.context() as patch:
            patch.setattr(graph_module, "ROUTES", mutant)
            with pytest.raises(GraphDefect):
                check_agreement(memory_world, "covering")


def test_a_mutant_of_the_checkpoint_validation_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    """A validation that trusts any checkpoint (the store is not asked) gives a log that differs from the clean one once a checkpoint is behind
    the store; the crash-point matrix's own assertion (the same commands, each once) is what sees it."""
    monkeypatch.setattr(flows, "TutoringWorld", GraphWorld)  # the scenarios of the nodes, through the graph
    clean = flows.converse("covering")[0]

    def trusting(cp: Mapping[str, Any], stored: Any) -> str | None:
        goto = cp.get("goto")
        return (
            goto if goto in ("ingest", "decide_move", "count_attempt", "call_model", "guard_out", "commit_move", "speak", "route") else None
        )

    caught = 0
    for node in ("commit_response", "decide_move", "commit_move"):
        for damage in ("rewound", "rewound_twice"):
            with monkeypatch.context() as patch:
                patch.setattr(nodes_module, "checkpoint_cursor", trusting)
                patch.setattr(graph_module, "checkpoint_cursor", trusting)
                try:
                    world = flows.converse("covering", CrashInjector(node, "after_store"), damage)[0]
                except Exception:  # noqa: BLE001  (any failure separates the mutant from the real validation)
                    caught += 1
                    continue
                caught += int(flows.log(world) != flows.log(clean))
    assert caught, "no case separates a validation that trusts the checkpoint from the real one"
