"""The turn graph (specs/001-tutoring contracts/turn-graph.md; TUT-D12, TUT-D39; TUT-P1, TUT-P2, TUT-P3; T161, T166): LangGraph's
`StateGraph` over the node functions of `nodes.py`, compiled with the checkpointer of `adapters/checkpointer.py` and run with durability
`sync` (the checkpoint of a node is persisted before the next node starts).

`nodes.py` holds what each step does and imports no framework; this module holds **where each step goes and what survives a crash**.

* **Edges.** `ROUTES` is the routing table: for each node, the places its `goto` may name (the contract's edges, with the ones the
  application adds: `entry` resumes at any node a checkpoint can be at; a committed move that the aggregate refuses is decided again). The
  conditional edge of a node reads the `goto` it wrote and refuses (`GraphDefect`) a place its row does not list; `observe` fans out to the
  parallel pair `guard_in` and `understand`, a static join edge waits for both, and `commit_response` follows. `start` goes to `entry`, or
  to `resume` for a reconnection (two compiled graphs that differ only in that edge; the input carries no `goto`, so the checkpoint's own
  reaches `entry`).
* **`ingest` interrupts.** Its first pass calls `interrupt()` and the run stops; the driver delivers the contribution with
  `Command(resume=...)` and the node, run again from its first line (nothing before the `interrupt()` has an effect), takes it as
  `received`.
* **Every run after a crash starts at `entry`.** A run is a fresh `invoke` with `{session_id, epoch, connection_id, goto}`: the library
  throws away the tasks the interrupted run had pending, the checkpoint's values are the base of the state, and `entry` validates them
  against the event store (`nodes.checkpoint_cursor`, S-P2.4) before anything is trusted. Nothing here ever calls `invoke(None)`: a
  half-finished super-step is not resumed, it is decided again from the store. `deliver` resumes a waiting thread without `entry` only
  when the thread is at its interrupt, belongs to this connection and is usable against the store, and goes through `entry` first otherwise.
* **A node's update is checked** before the library sees it: only the schema's keys (`turn_state.TURN_KEYS`), JSON values only, a `goto`
  from every node but the two branches of the pair, and from a branch only the keys of its own side (`parallel.PAIR_WRITES`). The same node
  functions pass through `testing.plain_runner.PlainRunner`, which makes the same checks without the framework (the two are compared).
* **Hooks, for tests only.** `crash` (a `CrashInjector`) is called at the three points of every node (`before`, `after_store`: the node's
  store commit is done and its update is not applied, `after_checkpoint`: the checkpoint of its super-step is persisted and the next node
  has not started); `turnstile` (`parallel.Turnstile`) makes the pair's branches pass one at a time in a chosen order.
* **Telemetry** (T166): a `graph.node` span per node execution (the node, the attempt, the outcome; the duration is the span's) and a
  `turn.latency` span per turn, from the contribution being taken at `ingest` to the first move handed to the speech port, through the
  platform's `TelemetryPort`. Ids, labels, counts and flags only: no transcript, draft or name goes into an attribute (the registry of
  `platform.domain.telemetry` refuses a key it does not list, and a label is an `Enum` member).
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Protocol

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END as LANGGRAPH_END
from langgraph.graph import START, StateGraph
from langgraph.types import Command, interrupt

from socratic_ai_tutor.platform.contracts import NullTelemetry, TelemetryPort
from socratic_ai_tutor.platform.contracts.telemetry import SpanPort
from socratic_ai_tutor.shared.ids import LearnerId, is_valid_id
from socratic_ai_tutor.shared.scope import LearnerScope

from .nodes import END, NODES, OBSERVE, TurnPorts, Update, checkpoint_cursor
from .nodes import TurnNodes as TurnNodes
from .parallel import GUARD_IN, PAIR, PAIR_WRITES, UNDERSTAND, Turnstile
from .turn_state import LEARNER_KEY, RECURSION_LIMIT, THREAD_KEY, TURN_KEYS, TurnState, thread_config

WAITING = "waiting"
"""The outcome of a run that stopped at the interrupt of `ingest`, waiting for the learner (every other outcome is the one a node wrote)."""

INGEST = "ingest"
START_AT = ("entry", "resume")
"""The two places a run may start: `entry` (the first run of a connection, a restart, a retry) and `resume` (a reconnection, which ends at
`entry`)."""

ROUTES: dict[str, frozenset[str]] = {
    "entry": frozenset({INGEST, OBSERVE, "commit_response", "decide_move", "guard_out", "commit_move", "speak", "route", END}),
    "resume": frozenset({"entry", END}),
    INGEST: frozenset({OBSERVE}),
    "commit_response": frozenset({"decide_move", "entry", OBSERVE, END}),
    "decide_move": frozenset({INGEST, "count_attempt", "commit_move", END}),
    "count_attempt": frozenset({"call_model", "commit_move", END}),
    "call_model": frozenset({"guard_out", "count_attempt", "commit_move", END}),
    "guard_out": frozenset({"commit_move", "count_attempt", END}),
    "commit_move": frozenset({"speak", "decide_move", "count_attempt", "commit_move", END}),
    "speak": frozenset({"route", "entry", END}),
    "route": frozenset({INGEST, "decide_move", END}),
}
"""The routing table: where the `goto` of each node may lead (`observe` is both branches of the pair, `end` the end of the run). The nodes
that route are all but the two branches of the pair, which write no `goto`: they join at `commit_response`."""

JOINED = "commit_response"
"""The node that follows the pair: a static edge from both branches, taken once both have finished."""

assert set(ROUTES) == set(NODES) - set(PAIR), "every node routes but the two branches of the pair"
assert all(place in {*NODES, OBSERVE, END} for places in ROUTES.values() for place in places), "a route leads to a node, observe or end"


class NodeLabel(Enum):
    """The `node` attribute of a span: an `Enum` member, which is what the platform's registry accepts as a label."""

    entry = "entry"
    resume = "resume"
    ingest = "ingest"
    guard_in = "guard_in"
    understand = "understand"
    commit_response = "commit_response"
    decide_move = "decide_move"
    count_attempt = "count_attempt"
    call_model = "call_model"
    guard_out = "guard_out"
    commit_move = "commit_move"
    speak = "speak"
    route = "route"


class OutcomeLabel(Enum):
    """The `outcome` attribute of a span: how a node (or a turn) ended, as a lower-case token (`refused:consent_revoked` is `refused`)."""

    continued = "continued"
    waiting = "waiting"
    closed = "closed"
    paused = "paused"
    fenced = "fenced"
    unknown_session = "unknown_session"
    refused = "refused"
    stuck = "stuck"
    blocked = "blocked"


class GraphDefect(RuntimeError):
    """The wiring or a node broke a rule of the graph (an unknown key, a value that is not JSON, a `goto` the edges do not lead to, two
    runs on one thread). A defect of the code, never of a lesson; the message names the node and the rule and never a value of the state
    (it may hold a learner's words)."""


class CrashHook(Protocol):
    """What the graph calls at the three points of every node (`testing.doubles.CrashInjector` is one)."""

    def hit(self, node: str, point: str) -> None: ...


class Nodes(Protocol):
    """The thirteen node functions the graph wires (`nodes.TurnNodes`; a test may give stubs with the same signatures)."""

    def entry(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def resume(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def ingest(self, state: Mapping[str, Any], scope: LearnerScope, received: Mapping[str, Any]) -> Update: ...
    def guard_in(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def understand(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def commit_response(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def decide_move(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def count_attempt(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def call_model(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def guard_out(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def commit_move(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def speak(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...
    def route(self, state: Mapping[str, Any], scope: LearnerScope) -> Update: ...


Feed = Callable[[], Mapping[str, Any] | None]
Usable = Callable[[Mapping[str, Any], LearnerScope, str], bool]


@dataclass(frozen=True)
class RunResult:
    """What a run left: the thread's values when it stopped, why it stopped (`waiting` at the interrupt of `ingest`, or the `outcome` the
    ending node wrote), the nodes it executed in order, and, for `deliver`, whether the contribution was taken."""

    state: dict[str, Any]
    outcome: str
    steps: tuple[str, ...]
    delivered: bool = False

    @property
    def waiting(self) -> bool:
        return self.outcome == WAITING


@dataclass(frozen=True)
class Snapshot:
    """A checkpoint of the session's thread as the library reports it."""

    values: dict[str, Any]
    next: tuple[str, ...]
    waiting: bool  # at the interrupt of `ingest`
    checkpoint_id: str | None
    parent_id: str | None
    step: int | None


@dataclass
class _Run:
    """What one run of one thread collects: the nodes it executed, the nodes whose checkpoint is persisted and not yet reported to the
    crash hook, and the open `turn.latency` span."""

    trace: list[str] = field(default_factory=list)
    finished: list[tuple[int, str]] = field(default_factory=list)  # (super-step, node) whose checkpoint the next step's start can rely on
    turn: SpanPort | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


def _fixed(message: str) -> GraphDefect:
    return GraphDefect(message)


def _outcome_token(update: Mapping[str, Any]) -> str:
    """The outcome of a node as a lower-case token: `refused:consent_revoked` is `refused`, `closed` is `closed`; a node that sends the
    run on is `continued`."""
    if update.get("goto") != END:
        return "continued"
    word = str(update.get("outcome") or "closed").split(":", 1)[0]
    return word if word in OutcomeLabel.__members__ else "stuck"


class TurnGraph:
    """The compiled graph with what runs it: `run` (a fresh run from `entry` or `resume`, with an optional feed of contributions),
    `deliver` (one contribution to a waiting thread), `snapshot` and `history`. One instance serves every session of the process; the
    session and the learner are arguments of every call, and a thread has one run at a time."""

    def __init__(
        self,
        nodes: Nodes,
        saver: BaseCheckpointSaver[Any],
        *,
        crash: CrashHook | None = None,
        turnstile: Turnstile | None = None,
        telemetry: TelemetryPort | None = None,
        usable: Usable | None = None,
    ) -> None:
        self._nodes = nodes
        self._crash = crash
        self._turnstile = turnstile
        self._telemetry: TelemetryPort = telemetry if telemetry is not None else NullTelemetry()
        self._usable = usable
        self._runs: dict[str, _Run] = {}
        self._guard = threading.Lock()
        self.trace: list[str] = []  # every node executed by every run of this graph, in order (a test's reading)
        # one compiled graph per place a run may start at: the two differ only in the edge out of `start`, and share the nodes, the
        # checkpointer and the thread. (A `goto` in the run's input would overwrite the checkpoint's own `goto`, which `entry` validates.)
        self._starts = {place: self._build(saver, place) for place in START_AT}
        self._graph = self._starts["entry"]  # the graph a thread is read and resumed through

    # --- the wiring -----------------------------------------------------------------------------------------------------------------

    def _build(self, saver: BaseCheckpointSaver[Any], start: str) -> Any:
        assert TURN_KEYS, "the state has keys"
        builder: StateGraph[TurnState] = StateGraph(TurnState)
        for name in NODES:
            builder.add_node(name, self._node(name))
        builder.add_edge(START, start)
        for source in ROUTES:
            builder.add_conditional_edges(source, self._router(source), self._destinations(source))
        builder.add_edge(list(PAIR), JOINED)
        return builder.compile(checkpointer=saver)

    @staticmethod
    def _destinations(source: str) -> list[str]:
        places: list[str] = []
        for place in sorted(ROUTES[source]):
            if place == END:
                places.append(LANGGRAPH_END)
            elif place == OBSERVE:
                places.extend(PAIR)
            else:
                places.append(place)
        return places

    @staticmethod
    def _router(source: str) -> Callable[[Mapping[str, Any]], str | list[str]]:
        allowed = ROUTES[source]

        def route(state: Mapping[str, Any]) -> str | list[str]:
            place = state.get("goto")
            if not isinstance(place, str) or place not in allowed:
                raise _fixed(f"the node {source} sent the run to a place its edges do not lead to")
            if place == END:
                return LANGGRAPH_END
            return list(PAIR) if place == OBSERVE else place

        return route

    def edges(self) -> set[tuple[str, str]]:
        """The compiled graph's edges as `(source, target)` pairs of node names (`start` and `end` as `__start__` and `__end__`)."""
        return {(edge.source, edge.target) for graph in self._starts.values() for edge in graph.get_graph().edges}

    # --- one node -------------------------------------------------------------------------------------------------------------------

    def _node(self, name: str) -> Callable[..., dict[str, Any]]:
        if name == INGEST:

            def ingest(state: TurnState, config: RunnableConfig) -> dict[str, Any]:
                # The first pass stops the run here; a resumed pass starts again from this line, and nothing above has an effect.
                received = interrupt({"awaiting": "contribution"})
                self._open_turn(config, state)
                return self._execute(name, state, config, received)

            return ingest

        def node(state: TurnState, config: RunnableConfig) -> dict[str, Any]:
            return self._execute(name, state, config, None)

        return node

    def _execute(self, name: str, state: Mapping[str, Any], config: RunnableConfig, received: Mapping[str, Any] | None) -> dict[str, Any]:
        thread = _thread_of(config)
        scope = _scope_of(config)
        run = self._run_of(thread)
        step = int((config.get("metadata") or {}).get("langgraph_step") or 0)
        passage: AbstractContextManager[None] = (
            self._turnstile.passage(thread, step, name) if self._turnstile is not None and name in PAIR else nullcontext()
        )
        with passage:
            self._report_checkpoints(run, before=step)
            self._hit(name, "before")
            attributes = self._telemetry.attrs(node=NodeLabel[name], attempt=_count(state.get("attempts")), **_ids(state))
            with self._telemetry.span("graph.node", attributes, node=name) as span:
                update = self._call(name, state, scope, received)
                self._check(name, update)
                with run.lock:
                    run.trace.append(name)
                    self.trace.append(name)
                span.add(self._telemetry.attrs(outcome=OutcomeLabel[_outcome_token(update)], **self._fallback_flag(name, state, update)))
                if name == "speak":
                    self._close_turn(run, update)
                self._hit(name, "after_store")
            with run.lock:
                run.finished.append((step, name))
        return update

    def _call(self, name: str, state: Mapping[str, Any], scope: LearnerScope, received: Mapping[str, Any] | None) -> Update:
        if name == INGEST:
            assert received is not None
            return self._nodes.ingest(state, scope, received)
        function: Callable[[Mapping[str, Any], LearnerScope], Update] = getattr(self._nodes, name)
        return function(state, scope)

    @staticmethod
    def _check(name: str, update: Mapping[str, Any]) -> None:
        unknown = set(update) - TURN_KEYS
        if unknown:
            raise _fixed(f"the node {name} wrote keys that are not in the state")
        if name in PAIR:
            if not set(update) <= PAIR_WRITES[name]:
                raise _fixed(f"the node {name} runs in parallel and wrote a key that is not its own")
        elif "goto" not in update:
            raise _fixed(f"the node {name} did not say where the run goes next")
        try:
            json.dumps(update)
        except (TypeError, ValueError):
            raise _fixed(f"the node {name} returned a value that is not JSON") from None

    def _hit(self, node: str, point: str) -> None:
        if self._crash is not None:
            self._crash.hit(node, point)

    def _report_checkpoints(self, run: _Run, *, before: int | None) -> None:
        """The checkpoints of the steps that have finished are persisted (durability `sync`): tell the crash hook, which may kill the worker
        here, after a checkpoint and before the next node's body."""
        with run.lock:
            due = [name for step, name in run.finished if before is None or step < before]
            run.finished = [(step, name) for step, name in run.finished if not (before is None or step < before)]
        for name in due:
            self._hit(name, "after_checkpoint")

    # --- telemetry ------------------------------------------------------------------------------------------------------------------

    def _fallback_flag(self, name: str, state: Mapping[str, Any], update: Mapping[str, Any]) -> dict[str, bool]:
        if name != "commit_move":
            return {}
        draft = state.get("draft") or {}
        return {"fallback": draft.get("model") == "fallback"}

    def _open_turn(self, config: RunnableConfig, state: Mapping[str, Any]) -> None:
        """The learner's contribution was taken: the turn's clock starts (it stops at the first move handed to the speech port)."""
        run = self._runs.get(_thread_of(config))
        if run is None or run.turn is not None:
            return
        span = self._telemetry.span("turn.latency", self._telemetry.attrs(**_ids(state)), node=INGEST)
        span.__enter__()
        run.turn = span

    def _close_turn(self, run: _Run, update: Mapping[str, Any]) -> None:
        turn, run.turn = run.turn, None
        if turn is not None:
            turn.add(self._telemetry.attrs(outcome=OutcomeLabel[_outcome_token(update)]))
            turn.__exit__(None, None, None)

    # --- runs -----------------------------------------------------------------------------------------------------------------------

    def _run_of(self, thread: str) -> _Run:
        run = self._runs.get(thread)
        if run is None:
            raise _fixed("a node ran on a thread that no run of this graph started")
        return run

    def _begin(self, session_id: str) -> _Run:
        with self._guard:
            if session_id in self._runs:
                raise _fixed("a session's thread has one run at a time")
            run = _Run()
            self._runs[session_id] = run
            return run

    def _end(self, session_id: str, run: _Run) -> None:
        with self._guard:
            self._runs.pop(session_id, None)
        # the turn ended without a move handed to the speech port: close its span (the library's crash path is silent)
        if run.turn is not None:
            turn, run.turn = run.turn, None
            turn.__exit__(None, None, None)

    def _config(self, session_id: str, learner_id: str) -> RunnableConfig:
        if not is_valid_id(session_id) or not is_valid_id(learner_id):
            raise ValueError("a run names the session and the learner it is for")
        config = thread_config(session_id, learner_id)
        config["recursion_limit"] = RECURSION_LIMIT
        return config

    def _drive(self, run: _Run, graph_input: Any, config: RunnableConfig, graph: Any = None) -> RunResult:
        out = (graph or self._graph).invoke(graph_input, config, durability="sync")
        self._report_checkpoints(run, before=None)  # the last super-step's checkpoint is persisted too
        waiting = bool(out.get("__interrupt__"))
        state = {key: value for key, value in out.items() if key != "__interrupt__"}
        return RunResult(state, WAITING if waiting else str(state.get("outcome") or END), tuple(run.trace))

    def run(
        self,
        session_id: str,
        learner_id: str,
        epoch: int,
        connection_id: str,
        feed: Feed | None = None,
        *,
        start: str = "entry",
    ) -> RunResult:
        """One run of the session's thread from `start` (`entry`, or `resume` for a reconnection) until the graph ends or waits for the
        learner. A `feed` supplies contributions while the run waits: the run goes on with each one until the feed has none (the same loop
        as `PlainRunner.run`); without one the run stops at the first interrupt."""
        if start not in START_AT:
            raise ValueError("a run starts at entry or at resume")
        config = self._config(session_id, learner_id)
        run = self._begin(session_id)
        try:
            fresh = {"session_id": session_id, "epoch": epoch, "connection_id": connection_id}
            result = self._drive(run, fresh, config, self._starts[start])
            while result.waiting and feed is not None:
                contribution = feed()
                if contribution is None:
                    break
                result = replace(self._drive(run, Command(resume=contribution), config), delivered=True)
            return result
        finally:
            self._end(session_id, run)

    def deliver(self, session_id: str, learner_id: str, epoch: int, connection_id: str, contribution: Mapping[str, Any]) -> RunResult:
        """Give a waiting thread one contribution. A thread at its interrupt, of this connection and usable against the store, is resumed at
        `ingest`; any other thread (none, behind the store, another connection's, at another node) starts a fresh run from `entry` first,
        and the contribution is delivered if that run waits (`delivered` says whether it was taken: a run that ends, closed or fenced,
        does not take it)."""
        config = self._config(session_id, learner_id)
        run = self._begin(session_id)
        try:
            snapshot = self._snapshot(config)
            if not self._resumable(snapshot, session_id, learner_id, epoch, connection_id):
                fresh = {"session_id": session_id, "epoch": epoch, "connection_id": connection_id}
                first = self._drive(run, fresh, config)
                if not first.waiting:
                    return first
            return replace(self._drive(run, Command(resume=contribution), config), delivered=True)
        finally:
            self._end(session_id, run)

    def _resumable(self, snapshot: Snapshot | None, session_id: str, learner_id: str, epoch: int, connection_id: str) -> bool:
        if snapshot is None or not snapshot.waiting:
            return False
        if snapshot.values.get("epoch") != epoch or snapshot.values.get("connection_id") != connection_id:
            return False
        if snapshot.values.get("session_id") != session_id:
            return False
        if self._usable is None:
            return True
        return self._usable(snapshot.values, LearnerScope(LearnerId(learner_id)), session_id)

    # --- reading the thread ---------------------------------------------------------------------------------------------------------

    def _snapshot(self, config: RunnableConfig) -> Snapshot | None:
        raw = self._graph.get_state(config)
        return self._snapshot_of(raw)

    @staticmethod
    def _snapshot_of(raw: Any) -> Snapshot | None:
        if raw.metadata is None and not raw.values:
            return None
        configurable = (raw.config or {}).get("configurable") or {}
        parent = ((raw.parent_config or {}).get("configurable") or {}).get("checkpoint_id")
        waiting = tuple(raw.next) == (INGEST,) and any(task.interrupts for task in raw.tasks)
        step = (raw.metadata or {}).get("step")
        return Snapshot(dict(raw.values), tuple(raw.next), waiting, configurable.get("checkpoint_id"), parent, step)

    def snapshot(self, session_id: str, learner_id: str) -> Snapshot | None:
        """The latest checkpoint of the session's thread, or none if the thread has none."""
        return self._snapshot(self._config(session_id, learner_id))

    def history(self, session_id: str, learner_id: str, limit: int | None = None) -> list[Snapshot]:
        """The thread's checkpoints, newest first."""
        found: list[Snapshot] = []
        for raw in self._graph.get_state_history(self._config(session_id, learner_id), limit=limit):
            snapshot = self._snapshot_of(raw)
            if snapshot is not None:
                found.append(snapshot)
        return found

    def at(self, session_id: str, learner_id: str, checkpoint_id: str) -> Snapshot | None:
        """One checkpoint of the thread by its id."""
        config = self._config(session_id, learner_id)
        config["configurable"]["checkpoint_id"] = checkpoint_id
        return self._snapshot(config)


# --- what a node is given ---------------------------------------------------------------------------------------------------------


def _thread_of(config: RunnableConfig) -> str:
    thread = (config.get("configurable") or {}).get(THREAD_KEY)
    if not is_valid_id(thread):
        raise _fixed("a run is on the thread of a session")
    return str(thread)


def _scope_of(config: RunnableConfig) -> LearnerScope:
    learner = (config.get("configurable") or {}).get(LEARNER_KEY)
    if not is_valid_id(learner):
        raise _fixed("a run names the learner it is for")
    return LearnerScope(LearnerId(str(learner)))


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _ids(state: Mapping[str, Any]) -> dict[str, str]:
    session = state.get("session_id")
    return {"session_id": session} if isinstance(session, str) else {}


def build_graph(
    nodes: Nodes,
    saver: BaseCheckpointSaver[Any],
    *,
    crash: CrashHook | None = None,
    turnstile: Turnstile | None = None,
    telemetry: TelemetryPort | None = None,
    usable: Usable | None = None,
) -> TurnGraph:
    """The graph over any set of nodes with the signatures of `Nodes` (tests give stubs to check the wiring on its own)."""
    return TurnGraph(nodes, saver, crash=crash, turnstile=turnstile, telemetry=telemetry, usable=usable)


def build_turn_graph(
    ports: TurnPorts,
    saver: BaseCheckpointSaver[Any],
    *,
    crash: CrashHook | None = None,
    turnstile: Turnstile | None = None,
    telemetry: TelemetryPort | None = None,
) -> TurnGraph:
    """The turn graph of contracts/turn-graph.md over the real nodes: `TurnNodes(ports)` wired as `ROUTES` says, compiled with `saver`. A
    waiting thread is resumed without `entry` only when `checkpoint_cursor` finds it usable against the event store, at `ingest`."""
    nodes = TurnNodes(ports)

    def usable(values: Mapping[str, Any], scope: LearnerScope, session_id: str) -> bool:
        return checkpoint_cursor(values, ports.store.read(scope, session_id)) == INGEST

    return TurnGraph(nodes, saver, crash=crash, turnstile=turnstile, telemetry=telemetry, usable=usable)


__all__ = [
    "GUARD_IN",
    "INGEST",
    "JOINED",
    "ROUTES",
    "START_AT",
    "UNDERSTAND",
    "WAITING",
    "CrashHook",
    "Feed",
    "GraphDefect",
    "NodeLabel",
    "Nodes",
    "OutcomeLabel",
    "RunResult",
    "Snapshot",
    "TurnGraph",
    "TurnNodes",
    "Usable",
    "build_graph",
    "build_turn_graph",
]
