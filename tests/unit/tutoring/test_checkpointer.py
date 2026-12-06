"""The checkpointer adapter's leasing discipline, with no database (specs/001-tutoring T163, TUT-D39; contracts/turn-graph.md "The checkpoint is an
accelerator"; PLT-D40 (3), PLT-P2 S6).

The adapter is LangGraph's `BaseCheckpointSaver` over the platform's scoped leases: every operation of the library (`get_tuple`, `list`, `put`,
`put_writes`, `delete_thread`) runs in ONE lease of the learner named by the config (`configurable["learner_id"]`), never nested, never held after
the operation, whatever it does with the rows, and the learner is read at every call (one saver serves every learner). What the library does with
the connection is the delegate's business, so these tests give it a delegate over `InMemorySaver` with one table per learner (what row-level
security makes of the tables) and a fake lease that fails when a second one is taken inside the first or when the delegate reads after the lease
ended. The same adapter with the real library on a real PostgreSQL 16 as a non-superuser login is `tests/integration/tutoring/test_checkpointer_pg.py`.
Synthetic learners and words only.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, TypedDict

import pytest
from langgraph.checkpoint.base import BaseCheckpointSaver, Checkpoint, CheckpointTuple, empty_checkpoint
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope, ScopeError
from socratic_ai_tutor.tutoring.adapters.checkpointer import (
    LeasedCheckpointer,
    MemoryLeases,
    MissingLearner,
    in_memory_checkpointer,
    make_checkpointer,
)
from socratic_ai_tutor.tutoring.application.turn_state import LEARNER_KEY, thread_config

METADATA: Any = {"source": "input", "step": 0, "parents": {}}


@dataclass
class FakeConnection:
    learner: str
    is_open: bool = True


class FakeLeases:
    """The platform's leases without a database: one per operation, scoped to a learner, and a pool of `limit` connections."""

    def __init__(self, *, limit: int = 1) -> None:
        self.limit = limit
        self.held = 0
        self.log: list[tuple[str, str]] = []  # ("open" | "close", learner)
        self.closed = False

    @contextmanager
    def lease(self, scope: Any) -> Iterator[FakeConnection]:
        if not isinstance(scope, LearnerScope):
            raise ScopeError("a guardian never leases a thread schema")
        assert self.held < self.limit, "a lease was taken while another was held: a pool of that size would wait for ever"
        self.held += 1
        connection = FakeConnection(scope.learner_id)
        self.log.append(("open", scope.learner_id))
        try:
            yield connection
        finally:
            connection.is_open = False
            self.held -= 1
            self.log.append(("close", scope.learner_id))

    def check_startup(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    def opened(self) -> list[str]:
        return [learner for what, learner in self.log if what == "open"]


class Rows:
    """The tables, one per learner, and the delegate over them that the adapter builds for each lease."""

    def __init__(self) -> None:
        self.by_learner: dict[str, InMemorySaver] = {}
        self.calls: list[tuple[str, str]] = []  # (operation, learner), in order
        self.serdes: list[Any] = []

    def delegate(self, connection: FakeConnection, serde: Any) -> BaseCheckpointSaver[str]:
        self.serdes.append(serde)
        return Probe(self, connection)  # type: ignore[return-value]


class Probe:
    def __init__(self, rows: Rows, connection: FakeConnection) -> None:
        self.rows, self.connection = rows, connection
        self.inner = rows.by_learner.setdefault(connection.learner, InMemorySaver())

    def _note(self, operation: str) -> None:
        assert self.connection.is_open, "the library ran after its lease ended"
        self.rows.calls.append((operation, self.connection.learner))

    def get_tuple(self, config: Any) -> CheckpointTuple | None:
        self._note("get_tuple")
        return self.inner.get_tuple(config)

    def list(self, config: Any, *, filter: Any = None, before: Any = None, limit: int | None = None) -> Iterator[CheckpointTuple]:
        self._note("list")
        for item in self.inner.list(config, filter=filter, before=before, limit=limit):
            assert self.connection.is_open, "the library read a row after its lease ended"
            yield item

    def put(self, config: Any, checkpoint: Any, metadata: Any, new_versions: Any) -> Any:
        self._note("put")
        return self.inner.put(config, checkpoint, metadata, new_versions)

    def put_writes(self, config: Any, writes: Any, task_id: str, task_path: str = "") -> None:
        self._note("put_writes")
        self.inner.put_writes(config, writes, task_id, task_path)

    def delete_thread(self, thread_id: str) -> None:
        self._note("delete_thread")
        self.inner.delete_thread(thread_id)

    def get_delta_channel_history(self, *, config: Any, channels: Any) -> Any:
        self._note("get_delta_channel_history")
        return self.inner.get_delta_channel_history(config=config, channels=channels)


def made(*, limit: int = 1) -> tuple[LeasedCheckpointer, FakeLeases, Rows]:
    leases, rows = FakeLeases(limit=limit), Rows()
    return LeasedCheckpointer(leases, delegate=rows.delegate), leases, rows


def cfg(learner: str | None, thread: str = "session-1", checkpoint_id: str | None = None) -> Any:
    configurable: dict[str, Any] = {"thread_id": thread, "checkpoint_ns": ""}
    if learner is not None:
        configurable[LEARNER_KEY] = learner
    if checkpoint_id is not None:
        configurable["checkpoint_id"] = checkpoint_id
    return {"configurable": configurable}


def checkpoint_with(**values: Any) -> Checkpoint:
    checkpoint = empty_checkpoint()
    checkpoint["channel_values"] = dict(values)
    checkpoint["channel_versions"] = {name: checkpoint["id"] for name in values}
    return checkpoint


def put(saver: LeasedCheckpointer, learner: str, thread: str = "session-1", **values: Any) -> Any:
    checkpoint = checkpoint_with(**values)
    return saver.put(cfg(learner, thread), checkpoint, METADATA, dict(checkpoint["channel_versions"]))


# --- one lease per operation, in the scope of the learner of the config ------------------------------------------------------


def test_every_operation_takes_one_lease_of_the_learner_of_the_config_and_gives_it_back() -> None:
    saver, leases, rows = made()
    stored = put(saver, "learner-a", note="alpha")
    saver.put_writes(stored, [("note", "beta")], "task-1")
    assert saver.get_tuple(cfg("learner-a")) is not None
    assert [t.checkpoint["id"] for t in saver.list(cfg("learner-a"))] == [stored["configurable"]["checkpoint_id"]]
    saver.delete_thread("session-1", learner_id="learner-a")
    assert [operation for operation, _ in rows.calls] == ["put", "put_writes", "get_tuple", "list", "delete_thread"]
    assert {learner for _, learner in rows.calls} == {"learner-a"}
    assert leases.opened() == ["learner-a"] * 5
    assert leases.log == [event for learner in ["learner-a"] * 5 for event in (("open", learner), ("close", learner))]  # each lease ends before the next
    assert leases.held == 0


def test_the_learner_is_read_at_every_call_so_that_one_saver_serves_every_learner() -> None:
    saver, leases, _rows = made()
    put(saver, "learner-a", note="alpha")
    put(saver, "learner-b", note="beta")
    assert leases.opened() == ["learner-a", "learner-b"]
    assert [t.checkpoint["channel_values"] for t in saver.list(cfg("learner-a"))] == [{"note": "alpha"}]
    assert [t.checkpoint["channel_values"] for t in saver.list(cfg("learner-b"))] == [{"note": "beta"}]


def test_another_learner_reads_lists_and_deletes_nothing_of_a_thread_it_does_not_own() -> None:
    saver, _leases, _rows = made()
    stored = put(saver, "learner-a", note="alpha")
    assert saver.get_tuple(cfg("learner-b")) is None
    assert saver.get_tuple(cfg("learner-b", checkpoint_id=stored["configurable"]["checkpoint_id"])) is None
    assert list(saver.list(cfg("learner-b"))) == []
    saver.delete_thread("session-1", learner_id="learner-b")  # the rows are not learner-b's to see: nothing of learner-a's goes
    got = saver.get_tuple(cfg("learner-a"))
    assert got is not None and got.checkpoint["channel_values"] == {"note": "alpha"}


def test_a_config_that_names_no_learner_is_refused_before_any_lease_is_taken() -> None:
    saver, leases, rows = made()
    checkpoint = checkpoint_with(note="alpha")
    for config in (cfg(None), {"configurable": {"thread_id": "s", LEARNER_KEY: ""}}, {"configurable": {"thread_id": "s", LEARNER_KEY: 7}}, {}, None):
        with pytest.raises(MissingLearner):
            saver.get_tuple(config)  # type: ignore[arg-type]
        with pytest.raises(MissingLearner):
            saver.list(config)  # raised by the call: an iterator that has not started would hide it until a consumer came
        with pytest.raises(MissingLearner):
            saver.put(config, checkpoint, METADATA, {})  # type: ignore[arg-type]
        with pytest.raises(MissingLearner):
            saver.put_writes(config, [("note", "x")], "task-1")  # type: ignore[arg-type]
    assert leases.log == [] and rows.calls == []


def test_a_learner_id_that_is_not_an_id_is_refused_before_any_lease_is_taken() -> None:
    saver, leases, rows = made()
    with pytest.raises(ValueError):
        saver.get_tuple(cfg("learner a; DROP TABLE"))
    assert leases.log == [] and rows.calls == []


def test_a_guardians_scope_is_refused_by_the_lease_and_the_error_reaches_the_caller() -> None:
    leases = FakeLeases()
    with pytest.raises(ScopeError), leases.lease(GuardianScope("guardian-1", frozenset({"learner-a"}))):  # type: ignore[arg-type]
        pass
    assert leases.log == []


# --- the thread's deletion needs the learner ---------------------------------------------------------------------------------


def test_deleting_a_thread_without_naming_its_learner_is_refused_because_a_scoped_lease_needs_one() -> None:
    saver, leases, _rows = made()
    put(saver, "learner-a", note="alpha")
    before = list(leases.log)
    for refused in (None, ""):
        with pytest.raises(MissingLearner):
            saver.delete_thread("session-1", learner_id=refused)
    with pytest.raises(MissingLearner):
        saver.delete_thread("session-1")
    assert leases.log == before and saver.get_tuple(cfg("learner-a")) is not None  # no lease was taken for any of the three


def test_deleting_a_thread_removes_its_checkpoints_and_writes_and_leaves_the_learners_other_threads() -> None:
    saver, _leases, _rows = made()
    first = put(saver, "learner-a", "session-1", note="alpha")
    saver.put_writes(first, [("note", "beta")], "task-1")
    put(saver, "learner-a", "session-2", note="gamma")
    saver.delete_thread("session-1", learner_id="learner-a")
    assert saver.get_tuple(cfg("learner-a", "session-1")) is None
    assert saver.get_tuple(cfg("learner-a", "session-2")) is not None


# --- a list is read inside its lease and handed out after it -----------------------------------------------------------------


def test_a_list_is_read_in_full_inside_its_lease_so_that_a_consumer_may_call_the_saver_in_its_loop_on_a_pool_of_one() -> None:
    saver, leases, _rows = made(limit=1)
    stored = [put(saver, "learner-a", note=str(n)) for n in range(3)]
    seen = []
    for found in saver.list(cfg("learner-a")):  # the delegate fails when it reads after the lease ended and the lease when a second is taken inside it
        assert leases.held == 0, "the lease is held while the consumer works"
        again = saver.get_tuple(cfg("learner-a", checkpoint_id=found.checkpoint["id"]))
        assert again is not None and again.checkpoint["id"] == found.checkpoint["id"]
        seen.append(found.checkpoint["id"])
    assert sorted(seen) == sorted(s["configurable"]["checkpoint_id"] for s in stored)


def test_a_list_honours_the_limit_the_filter_and_the_bound_of_the_library() -> None:
    saver, _leases, _rows = made()
    stored = [put(saver, "learner-a", note=str(n)) for n in range(4)]
    newest_first = [s["configurable"]["checkpoint_id"] for s in reversed(stored)]
    assert [t.checkpoint["id"] for t in saver.list(cfg("learner-a"))] == newest_first
    assert [t.checkpoint["id"] for t in saver.list(cfg("learner-a"), limit=2)] == newest_first[:2]
    before = cfg("learner-a", checkpoint_id=newest_first[1])
    assert [t.checkpoint["id"] for t in saver.list(cfg("learner-a"), before=before)] == newest_first[2:]
    assert list(saver.list(cfg("learner-a"), filter={"source": "nothing"})) == []


def test_a_list_abandoned_half_way_leaves_no_lease_behind() -> None:
    saver, leases, _rows = made()
    for n in range(3):
        put(saver, "learner-a", note=str(n))
    iterator = iter(saver.list(cfg("learner-a")))
    next(iterator)
    del iterator
    assert leases.held == 0


# --- an error of the library reaches the caller and the lease is given back ---------------------------------------------------


def test_an_error_of_the_library_reaches_the_caller_unchanged_and_the_lease_ends() -> None:
    leases = FakeLeases()

    def failing(connection: Any, serde: Any) -> Any:
        raise RuntimeError("the table is gone")

    saver = LeasedCheckpointer(leases, delegate=failing)
    with pytest.raises(RuntimeError, match="the table is gone"):
        saver.get_tuple(cfg("learner-a"))
    assert leases.log == [("open", "learner-a"), ("close", "learner-a")]
    assert leases.held == 0


# --- versions, serializer, the library's clone, the factories ---------------------------------------------------------------


def test_versions_are_strings_that_increase() -> None:
    saver, _, _ = made()
    first = saver.get_next_version(None, None)
    second = saver.get_next_version(first, None)
    third = saver.get_next_version(second, None)
    assert isinstance(first, str) and first < second < third
    assert saver.get_next_version(7, None) > saver.get_next_version(3, None)  # type: ignore[arg-type]


def test_the_library_derives_a_clone_with_its_own_allowlist_and_the_clone_serves_leases_with_that_serializer() -> None:
    saver, leases, rows = made()
    clone = saver.with_allowlist({("tests.unit.tutoring.test_checkpointer", "Marker")})
    assert isinstance(clone, LeasedCheckpointer)
    put(clone, "learner-a", note="alpha")  # type: ignore[arg-type]
    assert rows.serdes[-1] is clone.serde
    assert leases.opened() == ["learner-a"]  # the clone shares the leases: no second pool


def test_the_factories_return_a_postgres_adapter_over_the_given_leases_and_the_same_adapter_over_memory() -> None:
    leases = FakeLeases()
    made_saver = make_checkpointer(leases)
    assert isinstance(made_saver, LeasedCheckpointer) and isinstance(made_saver, BaseCheckpointSaver)
    memory = in_memory_checkpointer()
    assert isinstance(memory, LeasedCheckpointer)
    assert type(memory.serde) is type(made_saver.serde)
    assert leases.log == []  # making a saver takes no lease


def test_the_in_memory_variant_keeps_the_discipline_of_the_database_one() -> None:
    leases = MemoryLeases(wait_s=0.2)
    saver = in_memory_checkpointer(leases)
    with pytest.raises(MissingLearner):
        saver.get_tuple(cfg(None))
    with pytest.raises(MissingLearner):
        saver.delete_thread("session-1")
    stored = put(saver, "learner-a", note="alpha")
    assert stored["configurable"][LEARNER_KEY] == "learner-a"  # what comes back names the learner, as the library's own configs do not
    assert saver.get_tuple(cfg("learner-b")) is None and list(saver.list(cfg("learner-b"))) == []
    got = saver.get_tuple(cfg("learner-a"))
    assert got is not None and got.checkpoint["channel_values"] == {"note": "alpha"}
    assert got.config["configurable"][LEARNER_KEY] == "learner-a"
    for found in saver.list(cfg("learner-a")):  # a consumer's call inside the loop takes a lease of its own, and none is held
        assert saver.get_tuple(found.config) is not None
    with pytest.raises(ScopeError), leases.lease(GuardianScope("guardian-1", frozenset({"learner-a"}))):  # type: ignore[arg-type]
        pass
    saver.delete_thread("session-1", learner_id="learner-b")
    assert saver.get_tuple(cfg("learner-a")) is not None
    saver.delete_thread("session-1", learner_id="learner-a")
    assert saver.get_tuple(cfg("learner-a")) is None


def test_a_lease_taken_inside_another_one_fails_instead_of_waiting_for_ever_over_memory() -> None:
    leases = MemoryLeases(wait_s=0.1)
    with leases.lease(LearnerScope("learner-a")), pytest.raises(TimeoutError), leases.lease(LearnerScope("learner-a")):  # type: ignore[arg-type]
        pass


def test_the_returned_configs_name_the_learner_so_that_time_travel_from_a_snapshot_works() -> None:
    saver, _leases, _rows = made()
    first = put(saver, "learner-a", note="alpha")
    assert first["configurable"][LEARNER_KEY] == "learner-a"
    second = put(saver, "learner-a", note="beta")
    latest = saver.get_tuple(cfg("learner-a"))
    assert latest is not None and latest.config["configurable"][LEARNER_KEY] == "learner-a"
    assert latest.parent_config is None or latest.parent_config["configurable"][LEARNER_KEY] == "learner-a"
    listed = list(saver.list(cfg("learner-a")))
    assert listed and all(item.config["configurable"][LEARNER_KEY] == "learner-a" for item in listed)
    assert second["configurable"]["checkpoint_id"] == listed[0].checkpoint["id"]


def test_the_adapter_never_creates_the_tables() -> None:
    import ast
    import inspect

    from socratic_ai_tutor.tutoring.adapters import checkpointer

    forbidden = {"setup", "asetup", "from_conn_string", "afrom_conn_string"}
    used = {node.attr for node in ast.walk(ast.parse(inspect.getsource(checkpointer))) if isinstance(node, ast.Attribute)}
    assert used & forbidden == set()  # the schema is the platform's migration (009 T123): the application role has no DDL


# --- a real graph over the adapter: interrupt, a restart, a resume ----------------------------------------------------------


class Heard(TypedDict, total=False):
    session_id: str
    heard: str
    spoke: str


def build(saver: BaseCheckpointSaver[Any]) -> Any:
    def ingest(state: Heard) -> Heard:
        return {"heard": interrupt("waiting")}

    def speak(state: Heard) -> Heard:
        return {"spoke": "ok: " + state["heard"]}

    builder = StateGraph(Heard)
    builder.add_node("ingest", ingest)
    builder.add_node("speak", speak)
    builder.add_edge(START, "ingest")
    builder.add_edge("ingest", "speak")
    builder.add_edge("speak", END)
    return builder.compile(checkpointer=saver)


def test_a_graph_interrupted_over_the_adapter_resumes_in_a_new_graph_over_a_new_adapter() -> None:
    leases, rows = FakeLeases(limit=2), Rows()
    config = thread_config("session-1", "learner-a")
    first = build(LeasedCheckpointer(leases, delegate=rows.delegate))
    first.invoke({"session_id": "session-1"}, config, durability="sync")
    assert first.get_state(config).next == ("ingest",)
    restarted = build(LeasedCheckpointer(leases, delegate=rows.delegate))  # a new process: no memory of the first but the rows
    result = restarted.invoke(Command(resume="hello"), config, durability="sync")
    assert result["spoke"] == "ok: hello" and result["heard"] == "hello"
    assert set(rows.by_learner) == {"learner-a"}  # the library never named another learner: the lease's was the only scope
    assert leases.held == 0


def test_the_same_thread_id_under_another_learner_is_another_thread() -> None:
    leases, rows = FakeLeases(limit=2), Rows()
    saver = LeasedCheckpointer(leases, delegate=rows.delegate)
    graph = build(saver)
    graph.invoke({"session_id": "session-1"}, thread_config("session-1", "learner-a"), durability="sync")
    assert graph.get_state(thread_config("session-1", "learner-a")).next == ("ingest",)
    assert graph.get_state(thread_config("session-1", "learner-b")).next == ()
    assert graph.get_state(thread_config("session-1", "learner-b")).values == {}
