"""Scheduled jobs against a real PostgreSQL 16: the table of runs held to the in-memory store step by step, two schedulers that race for a slot, the
application's role, the table's own checks, and the operator's command (specs/009-platform FR-PLT-15, T052, PLT-D26). Synthetic names only."""

from __future__ import annotations

import asyncio
import os
import random
from datetime import UTC, datetime, time, timedelta
from typing import Any

import asyncpg
import pytest

from socratic_ai_tutor.platform.adapters import jobs_admin as cli
from socratic_ai_tutor.platform.adapters.memory_jobs import MemoryJobStore
from socratic_ai_tutor.platform.adapters.pg_jobs import PgJobStore
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.application.jobs import Job, RunOutcome, Scheduler
from socratic_ai_tutor.platform.application.migrator import migrate
from socratic_ai_tutor.platform.domain.outbox import RetryPolicy
from socratic_ai_tutor.platform.domain.schedule import Daily, Every
from socratic_ai_tutor.shared.clock import ManualClock

pytestmark = pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory store; PostgreSQL runs in the normal suite")

START = datetime(2027, 1, 18, 3, 10, tzinfo=UTC)
SLOT = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)


def run(coroutine):
    return asyncio.run(coroutine)


async def migrated(pg_database: Any) -> Any:
    connection = await pg_database.connect()
    files, problems = discover()
    assert problems == []
    await migrate(files, PgMigrationStore(connection))
    return connection


def as_app(pg_database: Any):
    async def connect() -> Any:
        connection = await pg_database.connect()
        await connection.execute("SET ROLE socratic_ai_tutor_app")
        return connection

    return connect


class Work:
    def __init__(self, failures: int = 0, pause: float = 0.0) -> None:
        self.calls, self.failures, self.pause = 0, failures, pause

    async def __call__(self) -> None:
        self.calls += 1
        if self.pause:
            await asyncio.sleep(self.pause)
        if self.failures > 0:
            self.failures -= 1
            raise RuntimeError("away")


# --- the table is held to the reference -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_a_random_course_of_calls_gives_the_same_answers_on_the_table_as_on_the_reference(pg_database, seed: int) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            real, reference = PgJobStore(pg_database.connect), MemoryJobStore()
            chance = random.Random(seed)
            names = ["progress.weekly_report", "outcomes.delay_window", "family.nightly_audit"]
            now = START
            attempt_of: dict[tuple[str, datetime], int] = {}
            for _ in range(250):
                now += timedelta(seconds=chance.choice([0, 1, 30, 61, 600]))
                name, slot = chance.choice(names), SLOT + timedelta(hours=chance.randrange(0, 3))
                action = chance.choice(["begin", "begin", "end", "requeue", "recent"])
                if action == "begin":
                    lease = chance.choice([10.0, 100.0])
                    got = await real.begin(name, slot, now, lease)
                    assert got == await reference.begin(name, slot, now, lease)
                    if got is not None:
                        attempt_of[(name, slot)] = got
                elif action == "end":
                    attempt = attempt_of.get((name, slot), 1) + chance.choice([0, 0, 0, 1])  # sometimes a late finisher's, sometimes a wrong one
                    outcome = chance.choice(["ok", "retry", "failed"])
                    code = None if outcome == "ok" else chance.choice(["timeout", "error:runtimeerror", "cancelled"])
                    next_at = now + timedelta(seconds=chance.choice([0, 60])) if outcome == "retry" else None
                    await real.end(name, slot, attempt, now, outcome, code, next_at)
                    await reference.end(name, slot, attempt, now, outcome, code, next_at)
                elif action == "requeue":
                    assert await real.requeue(name, now) == await reference.requeue(name, now)
                else:
                    limit = chance.choice([1, 5, 100])
                    which = chance.choice([None, name])
                    assert await real.recent(which, limit) == await reference.recent(which, limit)
                assert await real.recent(None, 100) == await reference.recent(None, 100)
            assert await connection.fetchval("SELECT count(*) FROM public.job_runs") == len(reference.runs) > 3
        finally:
            await connection.close()

    run(scenario())


@pytest.mark.parametrize(
    "values",
    [
        "'Report', now(), 1, now(), NULL, 'running', NULL, NULL",  # not a code name
        "'report', now(), 1, now(), NULL, 'running', NULL, NULL",  # one segment
        "'a.b', now(), 0, now(), NULL, 'running', NULL, NULL",  # no attempts
        "'a.b', now(), 1, now(), NULL, 'paused', NULL, NULL",  # no such outcome
        "'a.b', now(), 1, now(), now(), 'running', NULL, NULL",  # running and finished
        "'a.b', now(), 1, now(), NULL, 'ok', NULL, NULL",  # finished and not
        "'a.b', now(), 1, now(), now(), 'retry', 'timeout', NULL",  # retry with no time for it
        "'a.b', now(), 1, now(), now(), 'ok', NULL, now()",  # a time for a retry that is not
        "'a.b', now(), 1, now(), now(), 'failed', 'Not A Code', NULL",
    ],
)
def test_the_table_refuses_a_run_that_cannot_be(pg_database, values: str) -> None:
    async def scenario() -> None:
        connection = await migrated(pg_database)
        try:
            with pytest.raises(asyncpg.CheckViolationError):
                await connection.execute(
                    "INSERT INTO public.job_runs (name, slot, attempts, started_at, finished_at, outcome, code, next_attempt_at) "
                    f"VALUES ({values})")
        finally:
            await connection.close()

    run(scenario())


# --- two processes ----------------------------------------------------------------------------------------------------------------


def test_schedulers_on_separate_connections_run_a_slot_once_between_them_and_a_dead_ones_run_is_taken_over(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        try:
            clock = ManualClock(START)
            first, second = Work(pause=0.2), Work(pause=0.2)
            schedulers = []
            for work in (first, second):
                sched = Scheduler(PgJobStore(pg_database.connect), clock)
                sched.register(Job("progress.weekly_report", Every(3600), work, timeout_s=100))
                schedulers.append(sched)
            ran = await asyncio.gather(*(s.run_due() for s in schedulers))
            assert sorted(len(r) for r in ran) == [0, 1] and first.calls + second.calls == 1  # the table decided, not the processes
            assert await owner.fetchval("SELECT count(*) FROM public.job_runs WHERE outcome = 'ok'") == 1

            await owner.execute("DELETE FROM public.job_runs")  # a process began the next slot and was never heard of again
            clock.advance(3600)
            store = PgJobStore(pg_database.connect)
            assert await store.begin("progress.weekly_report", datetime(2027, 1, 18, 4, 0, tzinfo=UTC), clock.now(), 160.0) == 1
            assert [len(r) for r in await asyncio.gather(*(s.run_due() for s in schedulers))] == [0, 0]
            clock.advance(161)
            ran_again = await asyncio.gather(*(s.run_due() for s in schedulers))
            assert sorted(len(r) for r in ran_again) == [0, 1]
            [taken] = next(r for r in ran_again if r)
            assert (taken.attempt, taken.outcome) == (2, RunOutcome.OK)
        finally:
            await owner.close()

    run(scenario())


def test_a_job_that_fails_is_tried_again_through_the_table_and_given_up_after_the_policys_attempts(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        try:
            clock, work = ManualClock(START), Work(failures=99)
            sched = Scheduler(PgJobStore(pg_database.connect), clock, policy=RetryPolicy(max_attempts=2, base_delay_s=60.0))
            sched.register(Job("progress.weekly_report", Daily(time(3, 0), "UTC"), work))
            assert [r.outcome for r in await sched.run_due()] == [RunOutcome.RETRY]
            assert await sched.run_due() == ()
            clock.advance(60)
            assert [r.outcome for r in await sched.run_due()] == [RunOutcome.FAILED]
            clock.advance(3600)
            assert await sched.run_due() == () and work.calls == 2
            row = await owner.fetchrow("SELECT attempts, outcome, code, next_attempt_at FROM public.job_runs")
            assert (row["attempts"], row["outcome"], row["code"], row["next_attempt_at"]) == (2, "failed", "error:runtimeerror", None)
        finally:
            await owner.close()

    run(scenario())


def test_the_application_role_runs_the_scheduler_and_cannot_delete_what_it_ran(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        try:
            connect = as_app(pg_database)
            sched = Scheduler(PgJobStore(connect), ManualClock(START))
            work = Work()
            sched.register(Job("progress.weekly_report", Every(3600), work))
            assert [r.outcome for r in await sched.run_due()] == [RunOutcome.OK] and await PgJobStore(connect).recent(None, 5) != []
            app = await connect()
            try:
                for statement in ("DELETE FROM public.job_runs", "TRUNCATE public.job_runs", "DROP TABLE public.job_runs"):
                    with pytest.raises(asyncpg.InsufficientPrivilegeError):
                        await app.execute(statement)
            finally:
                await app.close()
        finally:
            await owner.close()

    run(scenario())


# --- the command ---------------------------------------------------------------------------------------------------------------------


def test_the_operators_command_lists_the_runs_in_pacific_time_and_puts_a_given_up_run_back(pg_database, capsys: pytest.CaptureFixture[str]) -> None:
    async def prepare() -> None:
        owner = await migrated(pg_database)
        try:
            clock = ManualClock(START)
            sched = Scheduler(PgJobStore(pg_database.connect), clock, policy=RetryPolicy(max_attempts=1))
            work = Work(failures=1)
            sched.register(Job("progress.weekly_report", Every(3600), work))
            sched.register(Job("outcomes.delay_window", Every(3600), Work()))
            await sched.run_due()
        finally:
            await owner.close()

    run(prepare())
    environ = {cli.ENV: pg_database.dsn}
    assert cli.main(["runs"], environ, ManualClock(START)) == 0
    shown = capsys.readouterr().out
    assert shown == (
        "2027-01-17 19:00 PST outcomes.delay_window ok after 1 attempt(s)\n"
        "2027-01-17 19:00 PST progress.weekly_report failed after 1 attempt(s): error:runtimeerror\n"
    ) and pg_database.dsn not in shown
    assert cli.main(["runs", "--name", "progress.weekly_report", "--limit", "1"], environ) == 0
    assert capsys.readouterr().out.count("\n") == 1
    assert cli.main(["runs", "--name", "no.such_job"], environ) == 0 and capsys.readouterr().out == "no runs\n"
    assert cli.main(["requeue", "--name", "outcomes.delay_window"], environ, ManualClock(START)) == 1  # it is done: nothing to put back
    assert capsys.readouterr().out == "nothing to put back: the latest run of outcomes.delay_window is not given up on\n"
    assert cli.main(["requeue", "--name", "progress.weekly_report"], environ, ManualClock(START)) == 0
    assert capsys.readouterr().out == "put back the latest run of progress.weekly_report for one more attempt\n"
    assert cli.main(["runs", "--name", "progress.weekly_report"], environ) == 0
    assert capsys.readouterr().out == "2027-01-17 19:00 PST progress.weekly_report retry after 1 attempt(s): error:runtimeerror, next at 2027-01-17 19:10 PST\n"


@pytest.mark.parametrize("arguments", [["runs", "--name", "Bad Name"], ["runs", "--limit", "0"], ["runs", "--limit", "5000"], ["requeue", "--name", "report"]])
def test_the_command_refuses_a_request_that_is_not_one(pg_database, arguments: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(arguments, {cli.ENV: pg_database.dsn}) == 2
    out = capsys.readouterr().out
    assert out.startswith("error: ") and pg_database.dsn not in out


def test_the_command_says_when_it_cannot_run(pg_database, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["runs"], {}) == 2 and capsys.readouterr().out == "SOCRATIC_AI_TUTOR_DATABASE_URL is not set\n"
    missing = pg_database.dsn.replace(pg_database.name, "no_such_database")
    assert cli.main(["runs"], {cli.ENV: missing}) == 2
    refused = capsys.readouterr().out
    assert refused.startswith("cannot connect to the database (") and missing not in refused
    assert cli.main(["runs"], {cli.ENV: pg_database.dsn}) == 2  # the table is not there
    assert capsys.readouterr().out.startswith("the database refused (")
