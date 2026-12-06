"""The throwaway PostgreSQL itself: it starts, isolates databases, and supports what the repositories rely on."""

from __future__ import annotations

import asyncio


def run(coroutine):
    return asyncio.run(coroutine)


def test_a_fresh_database_per_test_with_the_features_the_repositories_need(pg_database) -> None:
    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            assert (await connection.fetchval("select version()")).startswith("PostgreSQL 16")
            await connection.execute("create table learner_rows (learner_id text, note text)")
            await connection.execute("alter table learner_rows enable row level security; alter table learner_rows force row level security")
            await connection.execute("create role app_role login; grant all on learner_rows to app_role")
            await connection.execute("create policy by_learner on learner_rows using (learner_id = current_setting('app.learner_id', true))")
            await connection.execute("insert into learner_rows values ('c-1', 'a'), ('c-2', 'b')")
            app = await __import__("asyncpg").connect(host=pg_database.socket_dir, user="app_role", database=pg_database.name)
            try:
                async with app.transaction():
                    await app.execute("select set_config('app.learner_id', 'c-1', true)")
                    assert [r["note"] for r in await app.fetch("select note from learner_rows")] == ["a"]  # row-level security holds
                assert await app.fetch("select note from learner_rows") == []  # and sees nothing without a scope
            finally:
                await app.close()
            # SELECT ... FOR UPDATE SKIP LOCKED (the outbox relay) and advisory-free locking work
            await connection.execute("create table outbox (id serial primary key, done boolean default false)")
            await connection.execute("insert into outbox default values")
            first = await pg_database.connect()
            second = await pg_database.connect()
            try:
                async with first.transaction():
                    assert await first.fetch("select id from outbox for update skip locked")
                    async with second.transaction():
                        assert await second.fetch("select id from outbox for update skip locked") == []
            finally:
                await first.close()
                await second.close()
        finally:
            await connection.close()

    run(scenario())


def test_databases_are_isolated_from_each_other(pg_database, pg_server) -> None:
    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            await connection.execute("create table only_here (x int)")
        finally:
            await connection.close()

    run(scenario())
    other = "t_other_" + pg_database.name[2:8]
    pg_server.sql(f'create database "{other}"')
    from tests.pg import PgDatabase

    async def check() -> None:
        connection = await PgDatabase(pg_server.socket_dir, other).connect()
        try:
            assert await connection.fetchval("select to_regclass('only_here')") is None
        finally:
            await connection.close()

    run(check())



# --- a database does not outlive its test: a session of a thousand tests must not leave a thousand databases (7 MB each) behind ---

_LEFT_OPEN: dict[str, object] = {}


def test_a_database_is_dropped_when_its_test_ends_part_one(pg_database) -> None:
    """Leaves a connection OPEN on purpose: dropping must disconnect it (DROP DATABASE ... WITH (FORCE))."""
    import asyncio

    loop = asyncio.new_event_loop()
    _LEFT_OPEN.update(name=pg_database.name, loop=loop, connection=loop.run_until_complete(pg_database.connect()))


def test_a_database_is_dropped_when_its_test_ends_part_two(pg_server) -> None:
    import asyncio

    import asyncpg
    import pytest

    if "name" not in _LEFT_OPEN:
        pytest.skip("part one did not run in this session")

    async def count() -> int:
        connection = await asyncpg.connect(host=pg_server.socket_dir, user="postgres", database="postgres")
        try:
            return await connection.fetchval("select count(*) from pg_database where datname = $1", _LEFT_OPEN["name"])
        finally:
            await connection.close()

    try:
        assert asyncio.run(count()) == 0
    finally:
        _LEFT_OPEN["connection"].terminate()  # the server dropped it already: only the client's object is left to release
        _LEFT_OPEN["loop"].close()
