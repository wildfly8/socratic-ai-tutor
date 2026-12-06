"""Stub nodes for the wiring tests of the turn graph (specs/001-tutoring contracts/turn-graph.md; T161): thirteen functions with the signatures of
`nodes.TurnNodes` that do nothing but say where the run goes next, so that `graph.py` is tested on its own (the edges, the join, the
interrupt, the checks on a node's update, the crash points, the checkpoint after every node) with no store, no model and no learner.

`StubNodes(goto={"decide_move": ["count_attempt", "commit_move"]})` scripts the `goto` each node writes, call by call; a node with no script
(or an exhausted one) takes the first place of its row of the routing table, the long way round the contract's happy path. `updates` adds
keys to a node's update, `effects` records every call (node, the received contribution for `ingest`), and a node named in `fail` raises."""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable, Mapping
from typing import Any

from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application.nodes import END, NODES, OBSERVE
from socratic_ai_tutor.tutoring.application.parallel import PAIR

HAPPY = {
    "entry": "ingest",
    "resume": "entry",
    "ingest": OBSERVE,
    "commit_response": "decide_move",
    "decide_move": "count_attempt",
    "count_attempt": "call_model",
    "call_model": "guard_out",
    "guard_out": "commit_move",
    "commit_move": "speak",
    "speak": "route",
    "route": "ingest",
}
"""The contract's happy path, one place per node: the turn from a contribution to the next one."""

PAIR_UPDATES = {
    "guard_in": {"input_verdict": {"kind": "Allow", "id": "verdict-1"}},
    "understand": {"label": "Claim", "band": "High", "understanding": {"classifier_model": "stub", "stop_floor": False}},
}


class StubNodes:
    def __init__(
        self,
        goto: Mapping[str, list[str]] | None = None,
        updates: Mapping[str, Mapping[str, Any]] | None = None,
        *,
        fail: Mapping[str, BaseException] | None = None,
        hooks: Mapping[str, Callable[[Mapping[str, Any]], None]] | None = None,
    ) -> None:
        self._goto = {name: list(places) for name, places in (goto or {}).items()}
        self._updates = {name: dict(update) for name, update in (updates or {}).items()}
        self._fail = dict(fail or {})
        self._hooks = dict(hooks or {})
        self._lock = threading.Lock()
        self.calls: list[str] = []
        self.states: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.received: list[Mapping[str, Any]] = []

    def _run(self, name: str, state: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.calls.append(name)
            self.states[name].append(dict(state))
            queue = self._goto.get(name)
            place = queue.pop(0) if queue else HAPPY.get(name)
        if name in self._hooks:
            self._hooks[name](state)
        if name in self._fail:
            raise self._fail[name]
        update: dict[str, Any] = dict(PAIR_UPDATES.get(name, {}))
        update.update(self._updates.get(name, {}))
        if name not in PAIR:
            update["goto"] = place
            if place == END:
                update.setdefault("outcome", "closed")
        return update

    def entry(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("entry", state)

    def resume(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("resume", state)

    def ingest(self, state: Mapping[str, Any], scope: LearnerScope, received: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.received.append(received)
        update = self._run("ingest", state)
        update["pending_input"] = dict(received)
        return update

    def guard_in(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("guard_in", state)

    def understand(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("understand", state)

    def commit_response(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("commit_response", state)

    def decide_move(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("decide_move", state)

    def count_attempt(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("count_attempt", state)

    def call_model(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("call_model", state)

    def guard_out(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("guard_out", state)

    def commit_move(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("commit_move", state)

    def speak(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("speak", state)

    def route(self, state: Mapping[str, Any], scope: LearnerScope) -> dict[str, Any]:
        return self._run("route", state)


assert set(HAPPY) == set(NODES) - set(PAIR)
