"""The turn graph's checkpointer on PostgreSQL 16 with the real library, as the application's login (specs/001-tutoring T163, TUT-D39; specs/009-platform
PLT-D40 (3), PLT-P2 S6, A12).

`make_checkpointer(leases)` is LangGraph's own `PostgresSaver`, never mocked, behind the platform's scoped leases (`open_thread_leases`): the pool's
connections open as a login that is a member of `socratic_ai_tutor_app`, is no superuser and has no `BYPASSRLS`, with `tutoring_cp` alone on the
`search_path`, and every operation of the library is one lease of the learner that the config names. The database is the migrator's run of `platform`
and `tutoring` (including `0003_tutoring_cp.sql`), the learners and sessions are invented, and the graphs are small ones of this test's own: what is
checked here is the adapter (what it stores for whom, what it lets no other learner touch, what it does under a parallel pair and a pool of one), not
the tutor's graph, which `test_turn_graph_pg.py` and the crash-point matrix run over the same adapter.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, TypedDict

import pytest
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from socratic_ai_tutor.platform.adapters.pg_scoped_connection import open_thread_leases
from socratic_ai_tutor.platform.application.thread_lease import LeaseStartupFailed
from socratic_ai_tutor.tutoring.adapters.checkpointer import LeasedCheckpointer, MissingLearner, make_checkpointer
from socratic_ai_tutor.tutoring.application.turn_state import LEARNER_KEY, thread_config
from tests.integration.platform.checkpoint_pg import SCHEMA, TABLES, CheckpointDeployment, counts, deployed, learners_of
from tests.integration.platform.checkpoint_pg import emptied as emptied_deployment
from tests.pg import PgServer

pytestmark = [
    pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory variant; PostgreSQL runs in the normal suite"),
    pytest.mark.invariant("TUT-P2", "integration"),
]

CANARY = "ZQ1171 walnut harbour"


@pytest.fixture(scope="module")
def deployment(pg_server: PgServer) -> Iterator[CheckpointDeployment]:
    yield from deployed(pg_server)


@pytest.fixture()
def emptied(deployment: CheckpointDeployment) -> CheckpointDeployment:
    return emptied_deployment(deployment)


@contextmanager
def process(d: CheckpointDeployment, *, pool: int = 2) -> Iterator[LeasedCheckpointer]:
    """One 'process': a pool of leases as the application's login, and the checkpointer over it. Closed when the block ends, as a worker that dies."""
    leases = open_thread_leases(d.app_dsn, min_size=1, max_size=pool, timeout=15)
    try:
        yield make_checkpointer(leases)
    finally:
        leases.close()


class Heard(TypedDict, total=False):
    session_id: str
    heard: str
    spoke: str


def asking(saver: LeasedCheckpointer) -> Any:
    """ingest (an interrupt) then speak: the shape of a session that waits for the learner."""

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


class Pair(TypedDict, total=False):
    session_id: str
    left: str
    right: str
    joined: str


def pair(saver: LeasedCheckpointer) -> Any:
    """Two branches of one super-step writing disjoint keys, as `guard_in` and `understand` do, and a join."""

    def left(state: Pair) -> Pair:
        time.sleep(0.03)  # the two branches overlap, so that their `put_writes` run in two threads at once
        return {"left": "L:" + state["session_id"]}

    def right(state: Pair) -> Pair:
        time.sleep(0.03)
        return {"right": "R:" + state["session_id"]}

    def join(state: Pair) -> Pair:
        return {"joined": state["left"] + "|" + state["right"]}

    builder = StateGraph(Pair)
    builder.add_node("left", left)
    builder.add_node("right", right)
    builder.add_node("join", join)
    builder.add_edge(START, "left")
    builder.add_edge(START, "right")
    builder.add_edge(["left", "right"], "join")
    builder.add_edge("join", END)
    return builder.compile(checkpointer=saver)


# --- a graph over the adapter, across a restart --------------------------------------------------------------------------------


def test_a_graph_interrupted_in_one_process_resumes_in_a_new_one_from_the_database_alone(emptied: CheckpointDeployment) -> None:
    config = thread_config("session-1", "learner-a")
    with process(emptied) as saver:
        asking(saver).invoke({"session_id": "session-1"}, config, durability="sync")
        assert asking(saver).get_state(config).next == ("ingest",)
    with process(emptied) as saver:  # the first worker is gone with its pool: nothing is left of it but the rows
        result = asking(saver).invoke(Command(resume=CANARY), config, durability="sync")
    assert result["heard"] == CANARY and result["spoke"] == "ok: " + CANARY
    with emptied.owner() as owner:
        assert {t: learners_of(owner, t) for t in ("checkpoints", "checkpoint_blobs")} == {t: ["learner-a"] for t in ("checkpoints", "checkpoint_blobs")}
        assert learners_of(owner, "checkpoint_writes") == ["learner-a"]


def test_every_row_of_a_run_carries_the_learner_of_the_config_and_the_library_never_named_it(emptied: CheckpointDeployment) -> None:
    with process(emptied) as saver:
        asking(saver).invoke({"session_id": "session-a"}, thread_config("session-a", "learner-a"), durability="sync")
        asking(saver).invoke({"session_id": "session-b"}, thread_config("session-b", "learner-b"), durability="sync")
    with emptied.owner() as owner:
        rows = owner.execute(f"SELECT DISTINCT thread_id, learner_id FROM {SCHEMA}.checkpoints ORDER BY thread_id").fetchall()
        assert [(r["thread_id"], r["learner_id"]) for r in rows] == [("session-a", "learner-a"), ("session-b", "learner-b")]
        for table in ("checkpoint_blobs", "checkpoint_writes"):
            rows = owner.execute(f"SELECT DISTINCT thread_id, learner_id FROM {SCHEMA}.{table} ORDER BY thread_id").fetchall()
            assert {(r["thread_id"], r["learner_id"]) for r in rows} <= {("session-a", "learner-a"), ("session-b", "learner-b")}


def test_the_metadata_of_a_checkpoint_holds_ids_and_counts_and_no_word_of_the_learner(emptied: CheckpointDeployment) -> None:
    """The library copies the scalar keys of `configurable` into every checkpoint's metadata (jsonb, readable): ids only go in."""
    with process(emptied) as saver:
        asking(saver).invoke({"session_id": "session-1"}, thread_config("session-1", "learner-a"), durability="sync")
        asking(saver).invoke(Command(resume=CANARY), thread_config("session-1", "learner-a"), durability="sync")
    with emptied.owner() as owner:
        rows = owner.execute(f"SELECT metadata FROM {SCHEMA}.checkpoints").fetchall()
    assert rows
    for row in rows:
        assert set(row["metadata"]) <= {"source", "step", "parents", LEARNER_KEY}
        assert CANARY not in str(row["metadata"])


def test_another_learner_resumes_reads_and_deletes_nothing_of_a_thread_it_does_not_own(emptied: CheckpointDeployment) -> None:
    with process(emptied) as saver:
        graph = asking(saver)
        graph.invoke({"session_id": "session-1"}, thread_config("session-1", "learner-a"), durability="sync")
        foreign = thread_config("session-1", "learner-b")  # the same thread id under another learner: another thread, which has nothing
        assert graph.get_state(foreign).next == () and graph.get_state(foreign).values == {}
        saver.delete_thread("session-1", learner_id="learner-b")
        assert graph.get_state(thread_config("session-1", "learner-a")).next == ("ingest",)
    with emptied.owner() as owner:
        assert counts(owner)["checkpoints"] >= 1 and learners_of(owner, "checkpoints") == ["learner-a"]


# --- the thread's deletion -------------------------------------------------------------------------------------------------


def test_deleting_a_thread_removes_every_row_of_it_for_its_learner_and_leaves_every_other(emptied: CheckpointDeployment) -> None:
    with process(emptied) as saver:
        graph = asking(saver)
        for session, learner in (("session-1", "learner-a"), ("session-2", "learner-a"), ("session-3", "learner-b")):
            graph.invoke({"session_id": session}, thread_config(session, learner), durability="sync")
            graph.invoke(Command(resume=CANARY), thread_config(session, learner), durability="sync")
        saver.delete_thread("session-1", learner_id="learner-a")
    with emptied.owner() as owner:
        for table in TABLES:
            threads = sorted(r["thread_id"] for r in owner.execute(f"SELECT DISTINCT thread_id FROM {SCHEMA}.{table}"))
            assert "session-1" not in threads and {"session-2", "session-3"} >= set(threads)
        assert {r["thread_id"] for r in owner.execute(f"SELECT DISTINCT thread_id FROM {SCHEMA}.checkpoints")} == {"session-2", "session-3"}


def test_deleting_a_thread_without_naming_its_learner_is_refused_and_touches_nothing(emptied: CheckpointDeployment) -> None:
    with process(emptied) as saver:
        asking(saver).invoke({"session_id": "session-1"}, thread_config("session-1", "learner-a"), durability="sync")
        with emptied.owner() as owner:
            before = counts(owner)
        with pytest.raises(MissingLearner):
            saver.delete_thread("session-1")
        with emptied.owner() as owner:
            assert counts(owner) == before


def test_a_config_with_no_learner_reads_and_writes_nothing(emptied: CheckpointDeployment) -> None:
    with process(emptied) as saver, pytest.raises(MissingLearner):
        asking(saver).invoke({"session_id": "session-1"}, {"configurable": {"thread_id": "session-1"}}, durability="sync")
    with emptied.owner() as owner:
        assert counts(owner) == {"checkpoints": 0, "checkpoint_blobs": 0, "checkpoint_writes": 0}


# --- the pool: a parallel pair, a pool of one, a history read in a loop ------------------------------------------------------


@pytest.mark.parametrize("pool", [1, 2, 4])
def test_two_parallel_branches_write_their_results_through_leases_of_their_own_and_join(emptied: CheckpointDeployment, pool: int) -> None:
    with process(emptied, pool=pool) as saver:
        graph = pair(saver)
        for n in range(4):
            session = f"session-{n}"
            result = graph.invoke({"session_id": session}, thread_config(session, "learner-a"), durability="sync")
            assert result["joined"] == f"L:{session}|R:{session}"
            state = graph.get_state(thread_config(session, "learner-a"))
            assert state.next == () and state.values["joined"] == f"L:{session}|R:{session}"


def test_many_runs_of_different_learners_at_once_keep_every_learner_apart(emptied: CheckpointDeployment) -> None:
    errors: list[BaseException] = []
    results: dict[str, str] = {}
    with process(emptied, pool=4) as saver:
        graph = pair(saver)

        def run(n: int) -> None:
            try:
                session, learner = f"session-{n}", f"learner-{n % 3}"
                results[session] = graph.invoke({"session_id": session}, thread_config(session, learner), durability="sync")["joined"]
            except BaseException as exc:  # noqa: BLE001 - reported to the test thread
                errors.append(exc)

        threads = [threading.Thread(target=run, args=(n,)) for n in range(9)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
    assert errors == [] and results == {f"session-{n}": f"L:session-{n}|R:session-{n}" for n in range(9)}
    with emptied.owner() as owner:
        pairs = {(r["thread_id"], r["learner_id"]) for r in owner.execute(f"SELECT DISTINCT thread_id, learner_id FROM {SCHEMA}.checkpoints")}
    assert pairs == {(f"session-{n}", f"learner-{n % 3}") for n in range(9)}


def test_a_history_is_read_inside_its_lease_so_that_a_loop_that_calls_the_saver_does_not_wait_on_a_pool_of_one(emptied: CheckpointDeployment) -> None:
    config = thread_config("session-1", "learner-a")
    with process(emptied, pool=1) as saver:
        asking(saver).invoke({"session_id": "session-1"}, config, durability="sync")
        asking(saver).invoke(Command(resume="hello"), config, durability="sync")
        history = list(saver.list(config))
        assert len(history) >= 3
        for found in saver.list(config):
            again = saver.get_tuple(found.config)  # a second lease while the loop runs: the first was given back when the list was read
            assert again is not None and again.checkpoint["id"] == found.checkpoint["id"]
            assert again.config["configurable"][LEARNER_KEY] == "learner-a"


def test_time_travel_from_a_snapshot_of_the_history_names_the_learner_and_reads_the_older_state(emptied: CheckpointDeployment) -> None:
    config = thread_config("session-1", "learner-a")
    with process(emptied) as saver:
        graph = asking(saver)
        graph.invoke({"session_id": "session-1"}, config, durability="sync")
        graph.invoke(Command(resume="hello"), config, durability="sync")
        snapshots = list(graph.get_state_history(config))
        assert snapshots[0].values.get("spoke") == "ok: hello"
        waiting = next(s for s in snapshots if s.next == ("ingest",))
        assert graph.get_state(waiting.config).values.get("heard") is None  # the config of a snapshot carries the learner: no MissingLearner
        assert waiting.config["configurable"][LEARNER_KEY] == "learner-a"


# --- the login ------------------------------------------------------------------------------------------------------------


def test_the_adapter_is_built_only_over_the_application_login_never_over_a_superuser(emptied: CheckpointDeployment) -> None:
    with pytest.raises(LeaseStartupFailed):
        open_thread_leases(emptied.dsn(), min_size=1, max_size=1, timeout=15)  # the throwaway server's superuser bypasses row-level security
    with process(emptied) as saver:
        assert isinstance(saver, LeasedCheckpointer)
