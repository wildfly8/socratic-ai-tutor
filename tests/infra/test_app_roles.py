"""The roles of the service in the test harness are the platform's (specs/009-platform PLT-D16): `tests/pg.py`'s `ensure_app_roles` makes
the four roles that the platform's migrator creates before any context's migration, so that a test can apply a migration by hand to a
bare database. The list is checked against the platform's own registry here and nowhere else, so that the harness cannot drift from it."""

from __future__ import annotations

import asyncio

from socratic_ai_tutor.platform.domain.roles import ROLES, RoleFacts, role_problems
from tests.pg import APP_ROLES, ensure_app_roles


def run(coroutine):
    return asyncio.run(coroutine)


def test_the_harness_lists_exactly_the_roles_of_the_platforms_registry() -> None:
    assert set(APP_ROLES) == set(ROLES) and len(APP_ROLES) == len(set(APP_ROLES)) == len(ROLES)


def test_the_helper_creates_the_roles_idempotently_without_login_or_any_privilege_of_their_own(pg_database) -> None:
    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            await ensure_app_roles(connection)
            await ensure_app_roles(connection)  # a second call, and a role that exists, change nothing
            rows = await connection.fetch(
                "SELECT rolname, rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication, rolcanlogin "
                "FROM pg_roles WHERE rolname = ANY($1::text[])", list(ROLES))
            assert {r["rolname"] for r in rows} == set(ROLES)
            assert not any(r["rolcanlogin"] for r in rows)  # the deployment makes its own logins members of them
            facts = [RoleFacts(r["rolname"], r["rolsuper"], r["rolbypassrls"], r["rolcreaterole"], r["rolcreatedb"], r["rolreplication"])
                     for r in rows]
            assert role_problems(facts) == ()  # the platform's own check of what a role must not be finds nothing
        finally:
            await connection.close()

    run(scenario())


def test_the_helper_leaves_a_role_that_already_exists_as_it_is(pg_database) -> None:
    """Roles belong to the server, not to a database: they outlive the test that made them, and the helper must not touch one."""

    async def scenario() -> None:
        connection = await pg_database.connect()
        try:
            await ensure_app_roles(connection)
            await connection.execute("ALTER ROLE socratic_ai_tutor_app CREATEDB")  # someone gave it another attribute
            try:
                await ensure_app_roles(connection)
                assert await connection.fetchval("SELECT rolcreatedb FROM pg_roles WHERE rolname = 'socratic_ai_tutor_app'") is True
                assert await connection.fetchval("SELECT count(*) FROM pg_roles WHERE rolname LIKE 'socratic_ai_tutor\\_%'") == len(ROLES)
            finally:
                await connection.execute("ALTER ROLE socratic_ai_tutor_app NOCREATEDB")  # the server outlives the test
        finally:
            await connection.close()

    run(scenario())
