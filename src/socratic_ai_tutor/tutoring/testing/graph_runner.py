"""The turn graph in the test world (specs/001-tutoring contracts/turn-graph.md "Test ports"; T131, T151 to T153, T164): `GraphRunner` is
`PlainRunner`'s surface over the real LangGraph graph and the in-memory checkpointer, and `GraphWorld` is `TutoringWorld` with that
runner, so that every scenario written for the nodes (the crash matrix, the golden adapter, the agreement tests) runs unchanged through
the real graph.

The runner keeps what a test needs to damage and read the thread: `latest` (the values of the thread's newest checkpoint, as the library
stored them), `lose_checkpoints` (the thread is deleted: a restored database, a deleted thread) and `rewind(n)` (the thread goes back `n`
checkpoints: a checkpoint behind the store, S-P2.4), the nodes' `trace`, and a settable `crash` (`CrashInjector`) that the graph consults
at the three points of every node. This module imports no framework: the graph (`application.graph`) and the checkpointer
(`adapters.checkpointer`) do. Not a production class.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from socratic_ai_tutor.platform.contracts import TelemetryPort
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.checkpointer import LeasedCheckpointer, MemoryLeases, in_memory_checkpointer
from socratic_ai_tutor.tutoring.application.graph import CrashHook, RunResult, Snapshot, TurnGraph, build_turn_graph
from socratic_ai_tutor.tutoring.application.nodes import TurnPorts
from socratic_ai_tutor.tutoring.application.parallel import Turnstile
from socratic_ai_tutor.tutoring.application.turn_state import TURN_KEYS, thread_config
from socratic_ai_tutor.tutoring.domain import SessionPlan

from .doubles import CrashInjector
from .world import TutoringWorld

Feed = Callable[[], Mapping[str, Any] | None]


class _RunnerHook:
    """What the graph calls at a crash point: the runner's current injector, if any (it is set and cleared after the graph is built)."""

    def __init__(self, runner: GraphRunner) -> None:
        self._runner = runner

    def hit(self, node: str, point: str) -> None:
        if self._runner.crash is not None:
            self._runner.crash.hit(node, point)


class GraphRunner:
    def __init__(
        self,
        ports: TurnPorts,
        scope: LearnerScope,
        *,
        crash: CrashInjector | None = None,
        leases: MemoryLeases | None = None,
        saver: LeasedCheckpointer | None = None,
        turnstile: Turnstile | None = None,
        telemetry: TelemetryPort | None = None,
    ) -> None:
        self.crash = crash
        self.leases = leases if leases is not None else MemoryLeases()
        self.saver = saver if saver is not None else in_memory_checkpointer(self.leases)
        hook: CrashHook = _RunnerHook(self)
        self.graph: TurnGraph = build_turn_graph(ports, self.saver, crash=hook, turnstile=turnstile, telemetry=telemetry)
        self._scope = scope
        self._session: str | None = None

    # --- the thread's checkpoints -----------------------------------------------------------------------------------------------

    @property
    def trace(self) -> list[str]:
        """Every node executed by every run of this graph, in order."""
        return self.graph.trace

    @property
    def latest(self) -> dict[str, Any] | None:
        """The values of the thread's newest checkpoint as the library stored them (without the pending writes of a super-step that did not
        finish), or none if the thread has none."""
        if self._session is None:
            return None
        found = self.saver.get_tuple(thread_config(self._session, self._scope.learner_id))
        if found is None:
            return None
        values: dict[str, Any] = found.checkpoint["channel_values"]
        return {key: value for key, value in values.items() if key in TURN_KEYS}

    def snapshots(self) -> list[Snapshot]:
        """The thread's checkpoints, newest first."""
        return [] if self._session is None else self.graph.history(self._session, self._scope.learner_id)

    def lose_checkpoints(self) -> None:
        """The thread's checkpoints are gone (a restored database, a deleted thread): the next run starts from the event store alone."""
        if self._session is not None:
            self.saver.delete_thread(self._session, learner_id=self._scope.learner_id)

    def rewind(self, count: int = 1) -> None:
        """The thread goes back `count` checkpoints (a checkpoint older than the store, S-P2.4)."""
        if self._session is not None:
            self.leases.rewind(self._scope.learner_id, self._session, count)

    # --- running ----------------------------------------------------------------------------------------------------------------

    def run(self, session_id: str, epoch: int, connection_id: str, feed: Feed | None = None, *, start: str = "entry") -> RunResult:
        """One run of the session's thread from `start` (`entry`, or `resume` for a reconnection) until the graph ends or waits for the
        learner."""
        self._session = session_id
        return self.graph.run(session_id, self._scope.learner_id, epoch, connection_id, feed, start=start)


class GraphWorld(TutoringWorld):
    """`TutoringWorld` whose runner is the real graph (the in-memory checkpointer unless a saver is given)."""

    def __init__(
        self,
        plan: SessionPlan,
        *,
        crash: CrashInjector | None = None,
        leases: MemoryLeases | None = None,
        saver: LeasedCheckpointer | None = None,
        turnstile: Turnstile | None = None,
        telemetry: TelemetryPort | None = None,
        **options: Any,
    ) -> None:
        super().__init__(plan, crash=crash, **options)
        self.runner = GraphRunner(  # type: ignore[assignment]
            self.ports, self.scope, crash=crash, leases=leases, saver=saver, turnstile=turnstile, telemetry=telemetry
        )

    @property
    def graph(self) -> TurnGraph:
        return self.runner.graph  # type: ignore[attr-defined]


__all__ = ["Feed", "GraphRunner", "GraphWorld"]
