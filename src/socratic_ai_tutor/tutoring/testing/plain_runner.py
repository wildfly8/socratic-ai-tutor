"""A runner of the turn's node functions without a framework (specs/001-tutoring contracts/turn-graph.md; T125, T132).

`PlainRunner` plays what the LangGraph graph of `application/graph.py` does with `application/nodes.py`: it starts a run at `entry` (or
`resume`), applies each node's update to the state, writes a **checkpoint after every node** (a JSON round trip, so a node that leaves an
object in the state fails here as it would in a saver), and follows `goto`; `observe` runs `guard_in` and `understand` on the same state and
joins their disjoint updates. At `ingest` it asks the feed for the next contribution and stops (`waiting`) when there is none, which is the
graph's interrupt. A new `run` starts from the latest checkpoint, merged under the driver's `{session_id, epoch, connection_id}`, exactly as
a thread that is invoked again; `lose_checkpoints` and `rewind` make the checkpoint missing or behind (S-P2.4).

A `CrashInjector` raises `WorkerCrash` at `before`, `after_store` or `after_checkpoint` of a node. The state is then the checkpoints list:
what a restarted worker reads. The runner checks, for every update, that it uses only the keys of the contract and the extension keys of
`nodes.py`. Not a production class: the graph, the driver and the checkpointer are `application/graph.py`, `turn_driver.py` and
`adapters/checkpointer.py`.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.application.nodes import END, EXTENSION_KEYS, OBSERVE, STATE_KEYS, TurnNodes

from .doubles import CrashInjector

Feed = Callable[[], Mapping[str, Any] | None]
WAITING = "waiting"


@dataclass(frozen=True)
class RunResult:
    state: dict[str, Any]
    outcome: str  # `waiting` (the run stopped at its interrupt) or the `outcome` of the node that ended it
    steps: tuple[str, ...]  # the nodes the run executed, in order


def _json(state: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(json.dumps(state))
    return result


class PlainRunner:
    def __init__(self, nodes: TurnNodes, scope: LearnerScope, *, crash: CrashInjector | None = None, max_steps: int = 400) -> None:
        self._nodes, self._scope, self._max_steps = nodes, scope, max_steps
        self.crash = crash
        self.checkpoints: list[dict[str, Any]] = []  # oldest first
        self.trace: list[str] = []  # every node executed by every run, in order

    # --- the thread's checkpoints -----------------------------------------------------------------------------------------------

    @property
    def latest(self) -> dict[str, Any] | None:
        return _json(self.checkpoints[-1]) if self.checkpoints else None

    def lose_checkpoints(self) -> None:
        """The thread's checkpoints are gone (a restored database, a deleted thread): the next run starts from the event store alone."""
        self.checkpoints.clear()

    def rewind(self, count: int = 1) -> None:
        """The thread goes back `count` checkpoints (a checkpoint older than the store, S-P2.4)."""
        del self.checkpoints[max(0, len(self.checkpoints) - count) :]

    # --- running ----------------------------------------------------------------------------------------------------------------

    def _hit(self, node: str, point: str) -> None:
        if self.crash is not None:
            self.crash.hit(node, point)

    def _save(self, state: Mapping[str, Any]) -> None:
        self.checkpoints.append(_json(state))

    @staticmethod
    def _check(node: str, update: Mapping[str, Any]) -> None:
        unknown = set(update) - set(STATE_KEYS) - set(EXTENSION_KEYS)
        assert not unknown, f"{node} wrote keys that are not in the state: {sorted(unknown)}"

    def run(self, session_id: str, epoch: int, connection_id: str, feed: Feed | None = None, *, start: str = "entry") -> RunResult:
        """One run of the session's thread from `start` (`entry`, or `resume` for a reconnection) until the graph ends or waits for the
        learner."""
        state: dict[str, Any] = {**(self.latest or {}), "session_id": session_id, "epoch": epoch, "connection_id": connection_id}
        node, steps = start, list[str]()
        while node != END:
            if len(steps) >= self._max_steps:
                raise RuntimeError("the graph does not stop")
            if node == OBSERVE:
                node = self._observe(state, steps)
                continue
            received: Mapping[str, Any] | None = None
            if node == "ingest":
                received = feed() if feed is not None else None
                if received is None:
                    return RunResult(state, WAITING, tuple(steps))
            self._hit(node, "before")
            update = self._call(node, state, received)
            self._check(node, update)
            steps.append(node)
            self.trace.append(node)
            self._hit(node, "after_store")
            state = {**state, **update}
            self._save(state)
            self._hit(node, "after_checkpoint")
            node = state["goto"]
        return RunResult(state, str(state.get("outcome") or END), tuple(steps))

    def _call(self, node: str, state: dict[str, Any], received: Mapping[str, Any] | None) -> dict[str, Any]:
        if node == "ingest":
            assert received is not None
            return self._nodes.ingest(state, self._scope, received)
        update: dict[str, Any] = getattr(self._nodes, node)(state, self._scope)
        return update

    def _observe(self, state: dict[str, Any], steps: list[str]) -> str:
        """`guard_in` and `understand`: two branches on the same state, disjoint updates, one checkpoint after the join."""
        updates: dict[str, dict[str, Any]] = {}
        for node in ("guard_in", "understand"):
            self._hit(node, "before")
            updates[node] = getattr(self._nodes, node)(state, self._scope)
            self._check(node, updates[node])
            assert "goto" not in updates[node], f"{node} runs in parallel and writes no goto"
            steps.append(node)
            self.trace.append(node)
            self._hit(node, "after_store")
        assert not set(updates["guard_in"]) & set(updates["understand"]), "the two branches of the observation write disjoint keys"
        state.update(updates["guard_in"])
        state.update(updates["understand"])
        self._save(state)
        for node in updates:
            self._hit(node, "after_checkpoint")
        return "commit_response"
