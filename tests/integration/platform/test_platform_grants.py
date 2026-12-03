"""The platform's own tables are used by the application's role, and by nothing else (specs/009-platform PLT-D24, FR-PLT-10, FR-PLT-12).

The relay runs inside the API process (PLT-D1), so its database identity is the application's role: the grants of `0002_platform_grants.sql`
are what let the relay, the operator's command for the dead letters and the registry's loader work on a real deployment, which the other
integration tests (run as the schema owner, who needs no grant) cannot show. Every context's real migrations are applied, then the work is done
with `SET ROLE socratic_ai_tutor_app`, a role that is no superuser and bypasses nothing. Synthetic rows only."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import asyncpg
import pytest

from socratic_ai_tutor.platform.adapters.pg_deadletters import PgDeadLetters
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.adapters.pg_outbox import PgRelayStore
from socratic_ai_tutor.platform.adapters.pg_registry import load_registry
from socratic_ai_tutor.platform.application.deadletters import Requeued, Selection, dead_letters, requeue
from socratic_ai_tutor.platform.application.migrator import migrate
from socratic_ai_tutor.platform.application.relay import Relay
from socratic_ai_tutor.platform.contracts.outbox import GiveUp, OutboxRow
from socratic_ai_tutor.platform.domain.outbox import OutboxSource, RetryPolicy
from socratic_ai_tutor.platform.domain.roles import ROLES
from socratic_ai_tutor.shared.clock import ManualClock

pytestmark = pytest.mark.skipif("MUTANT_UNDER_TEST" in os.environ, reason="the mutation runs use the in-memory store; PostgreSQL runs in the normal suite")

FAMILY = OutboxSource("family.outbox")
CONSENT = "family.consent"
CANARY = "xylophone canary 93"


def run(coroutine):
    return asyncio.run(coroutine)


class Handler:
    def __init__(self, broken: bool) -> None:
        self.broken, self.attempts = broken, []

    async def handle(self, row: OutboxRow) -> None:
        self.attempts.append(row.attempt)
        if self.broken:
            raise GiveUp("cannot_apply")


async def migrated(pg_database: Any) -> Any:
    connection = await pg_database.connect()
    files, problems = discover()
    assert problems == []
    await migrate(files, PgMigrationStore(connection))
    return connection


async def as_role(pg_database: Any, role: str) -> Any:
    """A connection that has dropped to `role`: a superuser's session after `SET ROLE` is subject to privileges and to row-level security."""
    assert role in ROLES
    connection = await pg_database.connect()
    await connection.execute(f"SET ROLE {role}")
    return connection


def test_the_relay_the_dead_letter_command_and_the_registry_loader_work_as_the_application_role_on_the_real_migrations(pg_database) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        app = await as_role(pg_database, "socratic_ai_tutor_app")
        try:
            assert await app.fetchval("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user") is False
            async with app.transaction():  # the application announces what it did, in its own transaction
                row = int(await app.fetchval(
                    "INSERT INTO family.outbox (topic, payload) VALUES ($1, $2::jsonb) RETURNING row_id", CONSENT, f'{{"text": "{CANARY}"}}'))
            clock = ManualClock()
            broken, steady = Handler(broken=True), Handler(broken=False)
            relay = Relay(PgRelayStore(lambda: as_role(pg_database, "socratic_ai_tutor_app")), clock, policy=RetryPolicy(max_attempts=3, base_delay_s=1.0))
            relay.register(FAMILY, CONSENT, "progress.portal", broken)
            relay.register(FAMILY, CONSENT, "outcomes.exposure", steady)
            counts = await relay.run_once()
            assert (counts.rows, counts.delivered, counts.dead, counts.finished) == (1, 1, 1, 1)  # claimed, recorded and marked done
            assert await app.fetchval("SELECT done_at IS NOT NULL FROM family.outbox WHERE row_id = $1", row)
            assert await app.fetchval("SELECT count(*) FROM public.outbox_dead_letters") == 1  # and a burial written, with its sequence

            store = PgDeadLetters(app)
            assert [(d.source, d.row_id, d.handler, d.code) for d in await dead_letters(store)] == [
                ("family.outbox", str(row), "progress.portal", "cannot_apply")]
            broken.broken = False
            assert await requeue(store, clock, Selection("family.outbox", row_id=str(row))) == Requeued(1, 0)  # its state and the row, reopened
            assert await app.fetchval("SELECT done_at IS NULL FROM family.outbox WHERE row_id = $1", row)
            await relay.run_once()
            assert broken.attempts == [1, 2] and steady.attempts == [1] and await dead_letters(store) == []

            assert (await load_registry(app)).rows() == ()  # the loader reads; this build inserts no entry (PLT-Q5)
        finally:
            await app.close()
            await owner.close()

    run(scenario())


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM public.outbox_deliveries",
        "TRUNCATE public.outbox_deliveries",
        "UPDATE public.outbox_dead_letters SET code = 'edited'",
        "DELETE FROM public.outbox_dead_letters",
        "INSERT INTO public.processor_registry (entry_hash, processor, legal_entity, region, endpoints, purpose, data_categories, scopes) "
        "VALUES (repeat('a', 64), 'p', 'e', 'us', ARRAY['h'], 'x', ARRAY['y'], ARRAY['core'])",
        "UPDATE public.processor_registry SET active = false",
        "SELECT * FROM public.schema_migrations",
        "DROP TABLE public.outbox_deliveries",
    ],
)
def test_the_application_role_cannot_do_to_the_platforms_tables_what_only_the_owner_does(pg_database, statement: str) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        app = await as_role(pg_database, "socratic_ai_tutor_app")
        try:
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await app.execute(statement)
        finally:
            await app.close()
            await owner.close()

    run(scenario())


@pytest.mark.parametrize("role", sorted(set(ROLES) - {"socratic_ai_tutor_app"}))
def test_no_other_role_has_a_grant_on_the_platforms_tables(pg_database, role: str) -> None:
    async def scenario() -> None:
        owner = await migrated(pg_database)
        other = await as_role(pg_database, role)
        try:
            for table in ("public.outbox_deliveries", "public.outbox_dead_letters", "public.processor_registry", "public.schema_migrations",
                          "public.model_usage", "public.cost_entries", "public.job_runs"):
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await other.fetch(f"SELECT 1 FROM {table}")
        finally:
            await other.close()
            await owner.close()

    run(scenario())
