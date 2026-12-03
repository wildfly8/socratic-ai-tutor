"""What every implementation of the tutoring storage ports must do, in memory and on PostgreSQL (specs/001-tutoring T014 `IT-TUT-RH`,
T046; contracts/ports.md; invariants A1, A2): the append-only log at the version the writer read, the command id that is applied once,
the transaction that commits the events with the index row and the outbox rows or not at all, the scope that is the child's alone,
and the execution cursor replaced as a whole. The PostgreSQL variant is skipped where PostgreSQL 16 is not installed."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import chain
from typing import Any

import pytest

from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.adapters.memory import MemoryCheckpoints, MemoryIndex, MemoryStore
from socratic_ai_tutor.tutoring.application.ports import StoreConflict
from socratic_ai_tutor.tutoring.application.stored import NewEvent
from socratic_ai_tutor.tutoring.domain import Classification, Grade, MoveType
from tests.fixtures.tutoring.lesson import LEARNER, SESSION, Driver

OTHER = "child-synthetic-2"
ME = LearnerScope(LEARNER)  # type: ignore[arg-type]
THEM = LearnerScope(OTHER)  # type: ignore[arg-type]


@dataclass
class Kit:
    store: Any
    checkpoints: Any
    index: Any
    outbox: Any  # a function: () -> list of (topic, payload) committed so far
    close: Any = lambda: None


@pytest.fixture(params=["memory", "pg"])
def kit(request: pytest.FixtureRequest) -> Any:
    if request.param == "memory":
        store = MemoryStore()
        yield Kit(store, MemoryCheckpoints(), MemoryIndex(store), lambda: [(r.topic, r.payload) for r in store.outbox])
        return
    from socratic_ai_tutor.tutoring.adapters.pg_event_store import PgCheckpoints, PgSessionIndex, PgSessionStore
    from tests.fixtures.tutoring.pg import PgKit

    database = request.getfixturevalue("pg_database")  # skips when PostgreSQL 16 is not installed
    pg = PgKit(database)

    def outbox() -> list[tuple[str, Any]]:
        rows = pg.owner.run(_fetch(pg, "SELECT topic, payload FROM tutoring.outbox ORDER BY row_id"))
        return [(r["topic"], json.loads(r["payload"]) if isinstance(r["payload"], str) else r["payload"]) for r in rows]

    yield Kit(PgSessionStore(pg.db), PgCheckpoints(pg.db), PgSessionIndex(pg.db), outbox, pg.close)
    pg.close()


async def _fetch(pg: Any, sql: str) -> Any:
    import asyncpg

    connection = await asyncpg.connect(pg.database.dsn)
    try:
        return await connection.fetch(sql)
    finally:
        await connection.close()


def events_of_a_lesson() -> list[NewEvent]:
    """Real events of a lesson on the aggregate: started, the story and the question, a correct answer and its confirmation, which
    resolves the question (two events of one command)."""
    driver = Driver()
    driver.until_waiting()
    driver.respond(Classification.CORRECT, Grade.CONFIDENT)
    driver.move(MoveType.CONFIRM)
    return [NewEvent(f"evt-{n}", event) for n, event in enumerate(driver.log, start=1)]


def commands(new: list[NewEvent]) -> list[list[NewEvent]]:
    """The events grouped by the command that made them, in order: a command is committed whole."""
    groups: list[list[NewEvent]] = []
    for item in new:
        if groups and groups[-1][0].event.cmd_id == item.event.cmd_id:
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


def commit(kit: Kit, scope: LearnerScope, new: list[NewEvent], expected: int, *, plan: str = "plan-synthetic", status: str = "Active") -> None:
    with kit.store.begin(scope) as t:
        t.append(SESSION, scope.child_id, expected, new)
        t.set_index(SESSION, scope.child_id, status, new[-1].event.at, plan)
        t.add_outbox("tutoring.lifecycle", {"event_id": new[0].event_id, "session_id": SESSION})


def test_what_was_committed_reads_back_as_the_events_that_were_appended(kit: Kit) -> None:
    new = events_of_a_lesson()
    commit(kit, ME, new, 0)
    stored = kit.store.read(ME, SESSION)
    assert [s.event for s in stored] == [n.event for n in new] and [s.version for s in stored] == list(range(1, len(new) + 1))
    assert [s.event_id for s in stored] == [n.event_id for n in new] and all(s.session_id == SESSION for s in stored)
    assert kit.outbox() == [("tutoring.lifecycle", {"event_id": "evt-1", "session_id": SESSION})]


def test_a_writer_that_lost_the_race_gets_a_conflict_and_writes_nothing(kit: Kit) -> None:
    grouped = commands(events_of_a_lesson())
    first, second, third = (list(chain.from_iterable(grouped[a:b])) for a, b in ((0, 2), (2, 3), (3, 4)))
    commit(kit, ME, first, 0)
    with pytest.raises(StoreConflict):
        commit(kit, ME, second, 1)  # it read the log at version 1: the log is at 2
    commit(kit, ME, second, len(first))
    commit(kit, ME, third, len(first) + len(second))
    assert [s.event for s in kit.store.read(ME, SESSION)] == [n.event for n in first + second + third]


def test_a_command_id_is_applied_once_whatever_the_version_it_is_offered_at(kit: Kit) -> None:
    new = events_of_a_lesson()
    head = list(chain.from_iterable(commands(new)[:3]))
    commit(kit, ME, head, 0)
    again = [NewEvent("evt-again", head[-1].event)]  # the same command, at the next version
    with pytest.raises(StoreConflict):
        commit(kit, ME, again, len(head))
    assert len(kit.store.read(ME, SESSION)) == len(head)


def test_events_of_one_command_share_its_id_and_are_stored_together(kit: Kit) -> None:
    new = events_of_a_lesson()
    groups = {n.event.cmd_id for n in new}
    assert len(groups) < len(new), "the lesson has a command that made several events (a move that resolves a question)"
    commit(kit, ME, new, 0)
    assert len(kit.store.read(ME, SESSION)) == len(new)


def test_nothing_follows_the_close_of_a_lesson(kit: Kit) -> None:
    driver = Driver()
    driver.until_waiting()
    driver.respond(Classification.STOP_REQUEST)
    driver.until_waiting()
    new = [NewEvent(f"evt-{n}", e) for n, e in enumerate(driver.log, start=1)]
    commit(kit, ME, new, 0, status="Ended")
    with pytest.raises(StoreConflict):
        commit(kit, ME, [NewEvent("evt-late", driver.log[1])], len(new))


def test_a_rolled_back_transaction_leaves_no_event_no_index_row_and_no_outbox_row(kit: Kit) -> None:
    new = events_of_a_lesson()
    with kit.store.begin(ME) as t:
        t.append(SESSION, LEARNER, 0, new)
        t.set_index(SESSION, LEARNER, "Active", new[-1].event.at, "plan-synthetic")
        t.add_outbox("tutoring.lifecycle", {"event_id": "evt-1"})
        t.rollback()
    assert kit.store.read(ME, SESSION) == () and kit.outbox() == [] and kit.index.with_status("Active", datetime.now(UTC) + timedelta(days=1)) == ()
    with pytest.raises(RuntimeError), kit.store.begin(ME) as t:
        t.append(SESSION, LEARNER, 0, new)
        raise RuntimeError("the block failed")
    assert kit.store.read(ME, SESSION) == ()


def test_one_childs_lesson_is_invisible_to_another_and_cannot_be_written_for_them(kit: Kit) -> None:
    new = events_of_a_lesson()
    commit(kit, ME, new, 0)
    assert kit.store.read(THEM, SESSION) == ()  # another child's scope finds no row (forced row-level security)
    assert kit.store.completed_plans(THEM) == frozenset()
    with pytest.raises(PermissionError), kit.store.begin(THEM) as t:
        t.append(SESSION, LEARNER, 0, new)  # a row is written for the scope's child only
    with pytest.raises(StoreConflict), kit.store.begin(THEM) as t:
        t.append(SESSION, OTHER, 0, [NewEvent("evt-other", new[0].event)])  # nor under a session that is another child's


def test_the_index_row_follows_the_lesson_and_the_jobs_find_it_across_children(kit: Kit) -> None:
    new = events_of_a_lesson()
    commit(kit, ME, new, 0)
    later = new[-1].event.at + timedelta(minutes=5)
    [row] = kit.index.with_status("Active", later)
    assert (row.session_id, row.learner_id, row.status, row.plan_id) == (SESSION, LEARNER, "Active", "plan-synthetic")
    assert kit.index.with_status("Active", new[-1].event.at) == ()  # not older than the time asked
    assert kit.index.with_status("Paused", later) == ()
    with kit.store.begin(ME) as t:
        t.set_index(SESSION, LEARNER, "Completed", later, "plan-synthetic")
    assert kit.store.completed_plans(ME) == frozenset({"plan-synthetic"}) and kit.index.with_status("Active", later) == ()


def test_the_cursor_is_replaced_as_a_whole_read_back_alone_and_deleted_once(kit: Kit) -> None:
    assert kit.checkpoints.load(ME, SESSION) is None
    kit.checkpoints.save(ME, SESSION, {"node": "ingest", "n": [1, 2]})
    kit.checkpoints.save(ME, SESSION, {"node": "realize"})
    assert kit.checkpoints.load(ME, SESSION) == {"node": "realize"} and kit.checkpoints.load(THEM, SESSION) is None
    loaded = kit.checkpoints.load(ME, SESSION)
    loaded["node"] = "changed"
    assert kit.checkpoints.load(ME, SESSION) == {"node": "realize"}  # a copy out
    assert kit.checkpoints.delete(THEM, SESSION) is False and kit.checkpoints.delete(ME, SESSION) is True
    assert kit.checkpoints.delete(ME, SESSION) is False and kit.checkpoints.load(ME, SESSION) is None
