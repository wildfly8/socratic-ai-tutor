"""Class timers against a real PostgreSQL 16 (the throwaway server of `tests/pg.py`; skipped where it is not installed): the table
`public.class_timers` held to the in-memory store step by step, two sweeps that claim at the same instant, the application's role under forced
row-level security on `app.class_id`, the table's own checks, and the sweep run by the scheduler on PostgreSQL (specs/009-platform FR-PLT-19, T065,
PLT-D31). Synthetic ids only."""

from __future__ import annotations

import asyncio
import os
import random
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pytest

from arkacademy.platform.adapters.memory_class_timers import MemoryTimerStore
from arkacademy.platform.adapters.pg_catalog import read_table_facts
from arkacademy.platform.adapters.pg_class_timers import PgTimerStore
from arkacademy.platform.adapters.pg_jobs import PgJobStore
from arkacademy.platform.adapters.pg_migrations import PgMigrationStore, discover
from arkacademy.platform.application.class_timers import RunningClass, class_jobs
from arkacademy.platform.application.jobs import Scheduler
from arkacademy.platform.application.migrator import migrate
from arkacademy.platform.application.scope import scoped_transaction
from arkacademy.platform.domain.class_timers import Timer, TimerKind, TimerState
from arkacademy.platform.domain.rls import errors_of, is_class_data, lint_tables
from arkacademy.shared.clock import ManualClock
from arkacademy.shared.scope import ClassScope

pytestmark = pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory store; PostgreSQL runs in the normal suite")

NOW = datetime(2027, 1, 18, 18, 0, tzinfo=UTC)
C1 = ClassScope("class-1", "op-1")  # type: ignore[arg-type]
C2 = ClassScope("class-2", "op-2")  # type: ignore[arg-type]


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


async def migrated(pg_database: Any) -> Any:
    connection = await pg_database.connect()
    files, problems = discover()
    assert problems == []
    await migrate(files, PgMigrationStore(connection))
    return connection


def as_app(pg_database: Any) -> Any:
    async def connect() -> Any:
        connection = await pg_database.connect()
        await connection.execute("SET ROLE arkacademy_app")
        return connection

    return connect


def timer(class_id: str, timer_id: str, due: datetime = NOW, kind: TimerKind = TimerKind.PHASE) -> Timer:
    return Timer(class_id, timer_id, kind, due)


# --- the table is a class table and the lint lets it in ----------------------------------------------------------------------------------------


def test_the_table_is_a_protected_class_table_and_nothing_else_names_a_class(pg_database: Any) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            tables = {t.name: t for t in await read_table_facts(connection)}
            facts = tables["public.class_timers"]
            assert is_class_data(facts) and facts.rls_enabled and facts.rls_forced and facts.class_violations() == ()
            assert [p.class_scoped for p in facts.policies] == [True] and facts.policies[0].command == "all"
            assert errors_of(lint_tables(tables.values(), {})) == ()
            grants = await connection.fetchval(
                "SELECT string_agg(privilege_type, ',' ORDER BY privilege_type) FROM information_schema.role_table_grants "
                "WHERE grantee = 'arkacademy_app' AND table_name = 'class_timers'")
            assert grants == "INSERT,SELECT,UPDATE"  # no delete: the history stays
        finally:
            await connection.close()

    run(scenario())


# --- held to the reference ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_random_course_of_calls_gives_the_same_answers_on_the_table_as_on_the_reference(pg_database: Any, seed: int) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            real, reference = PgTimerStore(as_app(pg_database)), MemoryTimerStore()
            chance, now = random.Random(seed), NOW
            for step in range(150):
                now += timedelta(seconds=chance.choice([0, 1, 7, 31]))
                scope = chance.choice([C1, C2])
                action = chance.choice(["arm", "arm", "claim", "claim", "fire", "release", "cancel", "get"])
                timer_id = chance.choice(["t-1", "t-2", "t-3", "t-4"])
                if action == "arm":
                    new = timer(scope.class_id, timer_id, now + timedelta(seconds=chance.choice([-5, 0, 3, 20])), chance.choice(list(TimerKind)))
                    assert await real.arm(scope, new) == await reference.arm(scope, new)
                elif action == "claim":
                    lease, limit = chance.choice([5.0, 30.0]), chance.choice([1, 2, 10])
                    assert await real.claim_due(scope, now, lease, limit) == await reference.claim_due(scope, now, lease, limit)
                elif action == "fire":
                    assert await real.mark_fired(scope, timer_id, now) == await reference.mark_fired(scope, timer_id, now)
                elif action == "release":
                    assert await real.release(scope, timer_id) == await reference.release(scope, timer_id)
                elif action == "cancel":
                    assert await real.cancel_class(scope) == await reference.cancel_class(scope)
                for check in (C1, C2):
                    for each in ("t-1", "t-2", "t-3", "t-4"):
                        assert await real.get(check, each) == await reference.get(check, each), (step, action)
            assert await connection.fetchval("SELECT count(*) FROM public.class_timers") == len(reference.timers) > 3
        finally:
            await connection.close()

    run(scenario())


# --- row-level security on app.class_id ----------------------------------------------------------------------------------------------------------


def test_the_application_sees_a_classs_timers_only_under_that_class_and_cannot_write_another(pg_database: Any) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        app = await as_app(pg_database)()
        try:
            store = PgTimerStore(as_app(pg_database))
            await store.arm(C1, timer("class-1", "a"))
            await store.arm(C2, timer("class-2", "a"))
            assert await owner.fetchval("SELECT count(*) FROM public.class_timers") == 2
            assert await app.fetchval("SELECT count(*) FROM public.class_timers") == 0  # no scope: no rows
            async with scoped_transaction(app, C1):
                assert [r["class_id"] for r in await app.fetch("SELECT class_id FROM public.class_timers")] == ["class-1"]
                assert await app.execute("UPDATE public.class_timers SET kind = 'silence' WHERE class_id = 'class-2'") == "UPDATE 0"
                with pytest.raises(asyncpg.InsufficientPrivilegeError):  # RLS WITH CHECK: a row of another class cannot be written
                    await app.execute("INSERT INTO public.class_timers (class_id, timer_id, kind, due_at) VALUES ('class-2', 'x', 'phase', now())")
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await app.execute("DELETE FROM public.class_timers")  # no grant
            assert await store.get(C1, "a") == timer("class-1", "a") and await store.get(C2, "zz") is None
            with pytest.raises(ValueError, match="^a timer is armed under its own class's scope$"):
                await store.arm(C1, timer("class-2", "x"))
            assert await owner.fetchval("SELECT count(*) FROM public.class_timers") == 2
        finally:
            await app.close()
            await owner.close()

    run(scenario())


@pytest.mark.parametrize(
    "values",
    [
        "'bad id', 't', 'phase', now(), 'armed', NULL, NULL, 0",
        "'c', 'bad id', 'phase', now(), 'armed', NULL, NULL, 0",
        "'c', 't', 'lunch', now(), 'armed', NULL, NULL, 0",
        "'c', 't', 'phase', now(), 'paused', NULL, NULL, 0",
        "'c', 't', 'phase', now(), 'claimed', NULL, NULL, 1",
        "'c', 't', 'phase', now(), 'armed', now(), NULL, 0",
        "'c', 't', 'phase', now(), 'fired', NULL, NULL, 1",
        "'c', 't', 'phase', now(), 'armed', NULL, now(), 0",
        "'c', 't', 'phase', now(), 'armed', NULL, NULL, -1",
    ],
)
def test_the_table_refuses_a_timer_that_cannot_be(pg_database: Any, values: str) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            with pytest.raises(asyncpg.CheckViolationError):
                await connection.execute(
                    f"INSERT INTO public.class_timers (class_id, timer_id, kind, due_at, state, claimed_until, fired_at, attempts) VALUES ({values})")
        finally:
            await connection.close()

    run(scenario())


# --- two sweeps ----------------------------------------------------------------------------------------------------------------------------------


def test_two_sweeps_that_claim_at_the_same_instant_take_different_timers_and_a_dead_ones_claim_lapses(pg_database: Any) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            first, second = PgTimerStore(as_app(pg_database)), PgTimerStore(as_app(pg_database))
            for number in range(8):
                await first.arm(C1, timer("class-1", f"t-{number}"))
            took = await asyncio.gather(*(store.claim_due(C1, NOW, 30.0, 8) for store in (first, second, first, second)))
            ids = [t.timer_id for claimed in took for t in claimed]
            assert sorted(ids) == [f"t-{n}" for n in range(8)] and len(set(ids)) == 8  # every timer taken, none twice
            assert await first.claim_due(C1, NOW + timedelta(seconds=29), 30.0, 8) == []
            again = await second.claim_due(C1, NOW + timedelta(seconds=30), 30.0, 8)  # the claims lapsed: a process died holding them
            assert len(again) == 8 and all(t.attempts == 2 and t.state is TimerState.CLAIMED for t in again)
            assert [await first.mark_fired(C1, t.timer_id, NOW) for t in again[:2]] == [True, True]
            assert await second.mark_fired(C1, again[0].timer_id, NOW) is False  # a double fire is a no-op
        finally:
            await connection.close()

    run(scenario())


class Sink:
    def __init__(self) -> None:
        self.delivered: list[tuple[str, str]] = []

    async def deliver(self, scope: ClassScope, t: Timer) -> None:
        self.delivered.append((scope.class_id, t.timer_id))


class Classes:
    async def running(self) -> list[RunningClass]:
        return [RunningClass(C1, NOW), RunningClass(C2, NOW)]


class Nothing:
    async def hand_back_and_end(self, scope: ClassScope) -> None: ...

    async def close_ended(self, now: datetime) -> list[ClassScope]:
        return []

    async def run(self, now: datetime) -> int:
        return 0


def test_the_sweep_run_by_the_scheduler_on_postgres_delivers_each_timer_once_between_two_processes(pg_database: Any) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            timers, sink, clock = PgTimerStore(as_app(pg_database)), Sink(), ManualClock(NOW)
            await timers.arm(C1, timer("class-1", "a", NOW - timedelta(seconds=3)))
            await timers.arm(C1, timer("class-1", "b", NOW))
            await timers.arm(C2, timer("class-2", "a", NOW))
            await timers.arm(C2, timer("class-2", "later", NOW + timedelta(seconds=50)))
            jobs = {j.name: j for j in class_jobs(clock, timers=timers, sink=sink, classes=Classes(), ops=Nothing(), ledger=Nothing(), audit=Nothing())}
            schedulers = []
            for _ in range(2):
                scheduler = Scheduler(PgJobStore(as_app(pg_database)), clock)
                scheduler.register(jobs["class.timer_sweep"])
                schedulers.append(scheduler)
            await asyncio.gather(*(s.run_due() for s in schedulers))
            assert sorted(sink.delivered) == [("class-1", "a"), ("class-1", "b"), ("class-2", "a")]
            clock.advance(5)
            await asyncio.gather(*(s.run_due() for s in schedulers))
            assert len(sink.delivered) == 3  # nothing fires twice
            clock.advance(50)
            await schedulers[0].run_due()
            assert sink.delivered[-1] == ("class-2", "later")
            states = await connection.fetch("SELECT class_id, timer_id, state FROM public.class_timers ORDER BY 1, 2")
            assert {r["state"] for r in states} == {"fired"}
        finally:
            await connection.close()

    run(scenario())
