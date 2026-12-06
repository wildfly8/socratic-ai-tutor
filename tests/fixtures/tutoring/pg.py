"""A throwaway PostgreSQL migrated with the platform's, the family's and the tutoring migrations, as the application reaches it: through a
login that is a member of the application's role and the purge's and is no superuser (a superuser bypasses row-level security whatever
the tables say). `family.adapters.pg_family.PgDatabase` is the database of the family context, and the tutoring store works through
it, so that the learner gate's co-transactions and the lesson's own rows share one transaction (FAM-D3). Synthetic data only."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import pytest

from socratic_ai_tutor.family.adapters.pg_family import PgDatabase, PgStorage
from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.application.migrator import migrate
from tests.fixtures.family.pg import APP, PURGE, dsn_of, login_role

CONTEXTS = ("platform", "family", "tutoring")
TABLES = ("events", "session_index", "checkpoints", "outbox")


def tutoring_files() -> list[Any]:
    files, problems = discover()
    assert problems == []
    return [f for f in files if f.context in CONTEXTS]


class PgKit:
    """The application's database (a login in the app and purge roles), the owner's for what only the owner may do, and the logins to close."""

    def __init__(self, database: Any, pool_size: int = 4) -> None:
        if os.environ.get("MUTANT_UNDER_TEST"):  # mutmut measures the application with the in-memory store; a server per test would multiply its cost
            pytest.skip("mutmut runs use the in-memory implementation; the PostgreSQL variants run in the normal suite")
        async def prepare() -> str:
            owner = await database.connect()
            try:
                await migrate(tutoring_files(), PgMigrationStore(owner))
                return await login_role(owner, APP, PURGE)
            finally:
                await owner.close()

        self.login = asyncio.run(prepare())
        self.database = database
        self.storage = PgStorage(dsn_of(database, self.login), owner_dsn=database.dsn, pool_size=pool_size)  # the family's repositories
        self.db = self.storage.db  # the one database: the gate's transaction is the lesson's
        self.owner = PgDatabase(database.dsn, pool_size=2, default_role=None)

    def reset(self) -> None:
        self.owner.script("TRUNCATE " + ", ".join(f"tutoring.{table}" for table in TABLES) + " RESTART IDENTITY")

    def close(self) -> None:
        self.storage.close()
        self.owner.close()
