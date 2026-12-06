"""A progress service over a real PostgreSQL 16 with `004`'s real gate on the same database: shared by the PostgreSQL tests of the
progress context (`test_postgres_store.py`) and by the cross-context scenarios (`tests/integration/cross`). Synthetic data only."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import ClassVar

import asyncpg

from socratic_ai_tutor.family.domain.learner_gate import RequestDeletion, RevokeConsent
from socratic_ai_tutor.progress.adapters.family import FamilyGate
from socratic_ai_tutor.progress.adapters.pg_progress import PgProgressStore
from socratic_ai_tutor.progress.application.consumer import EvidenceConsumer
from socratic_ai_tutor.progress.application.intake import ConfiguredZone
from socratic_ai_tutor.progress.domain.progress import LearnerProgress
from tests.fixtures.family.pg import pg_storage
from tests.fixtures.family.world import World as FamilyWorld
from tests.integration.progress.fakes import DELETED, REVOKED, AuditedUnitOfWork, FaultPlan
from tests.property.progress.strategies import LEARNER, ZONE

MIGRATION = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "progress" / "adapters" / "migrations" / "0001_progress.sql"


class CountingConnection:
    """The store's asyncpg connection, which dies at the n-th statement (`execute`, `fetch` or `fetchval`): a worker killed between
    two statements of one transaction, the records of one event included. Everything else is the real connection's."""

    def __init__(self, inner: asyncpg.Connection, statements: FaultPlan) -> None:
        self._inner, self._statements = inner, statements

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    async def execute(self, *args, **keywords):
        self._statements.hit("statement")
        return await self._inner.execute(*args, **keywords)

    async def fetch(self, *args, **keywords):
        self._statements.hit("statement")
        return await self._inner.fetch(*args, **keywords)

    async def fetchval(self, *args, **keywords):
        self._statements.hit("statement")
        return await self._inner.fetchval(*args, **keywords)


class PgWorld:
    """The real consumer over the PostgreSQL store, with `004`'s real gate on the same database (the family storage reads it
    `FOR SHARE` on connections of its own) and the ghost record of the audited unit of work.

    `app_role`: the store connects as a role that holds privileges on the schema `progress` and on nothing else, so it cannot
    touch `family` (the gate is read by the family storage, under the family's role), and row-level security binds it.
    `audit_role`: the nightly audits connect as a role that bypasses row-level security (T036).
    `statements`: a plan whose point `"statement"` kills the store's connection at the n-th statement it runs."""

    open_worlds: ClassVar[list[PgWorld]] = []

    def __init__(self, pg_database, *, faults: FaultPlan | None = None, delay: float = 0.0, app_role: bool = False,
                 audit_role: bool = False, max_hold_s: float = 60.0, family_options: dict | None = None,
                 statements: FaultPlan | None = None) -> None:
        self.database, self.app_role, self.audit_role = pg_database, app_role, audit_role
        self.faults, self.delay, self.max_hold_s, self.statements = faults, delay, max_hold_s, statements
        self.family_options = family_options or {}  # what the family world is built with: its registry rows, its consent policy
        self.role = "app_" + uuid.uuid4().hex[:10]  # roles belong to the server, not to a database: one per world
        self.audit = "audit_" + uuid.uuid4().hex[:10]
        self.family: FamilyWorld
        self._closed = False
        PgWorld.open_worlds.append(self)

    async def setup(self, *learners: str, grant: bool = True) -> PgWorld:
        """`grant`: a gate with consent `core` for each learner (the default learner when none is named), as a guardian's grant leaves
        it; without it the family world is empty and the test builds its own households and consents."""
        # the family schema as the platform's migrator makes it, and the family storage as a login that is no superuser reaches it
        self.storage = await asyncio.to_thread(pg_storage, self.database)
        admin = await self.database.connect()
        try:
            await admin.execute(MIGRATION.read_text(encoding="utf-8"))
            if self.app_role:
                await admin.execute(f"CREATE ROLE {self.role} LOGIN; GRANT USAGE ON SCHEMA progress TO {self.role}; "
                                    f"GRANT ALL ON ALL TABLES IN SCHEMA progress TO {self.role}")
            if self.audit_role:
                await admin.execute(f"CREATE ROLE {self.audit} LOGIN BYPASSRLS; GRANT USAGE ON SCHEMA progress TO {self.audit}; "
                                    f"GRANT SELECT ON ALL TABLES IN SCHEMA progress TO {self.audit}")
        finally:
            await admin.close()
        self.family = FamilyWorld(storage=self.storage, **self.family_options)
        for learner in (learners or (LEARNER,)) if grant else ():
            self.family.granted_learner(learner)

        async def connect() -> asyncpg.Connection:
            real = (await asyncpg.connect(host=self.database.socket_dir, user=self.role, database=self.database.name) if self.app_role
                    else await self.database.connect())
            return real if self.statements is None else CountingConnection(real, self.statements)  # type: ignore[return-value]

        async def connect_audit() -> asyncpg.Connection:
            return await asyncpg.connect(host=self.database.socket_dir, user=self.audit, database=self.database.name)

        self.connect = connect
        self.gate = FamilyGate(self.family.gates, lambda who: self.family.begin(30, who), max_hold_s=self.max_hold_s)
        self.store = PgProgressStore(connect, self.gate, connect_audit=connect_audit if self.audit_role else None)
        self.uow = AuditedUnitOfWork(self.store, self.faults, self.delay)
        self.consumer = EvidenceConsumer(self.uow, ConfiguredZone(ZONE))
        return self

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            if hasattr(self, "storage"):
                self.storage.close()

    def _change(self, learner: str, command) -> None:
        with self.family.begin(60, learner) as tx:  # waits for every transaction that holds the gate row, as a guardian's change does
            self.family.gates.apply(tx, learner, command)

    async def change_gate(self, learner: str, status: str) -> None:
        """`RevokeConsent` or `RequestDeletion` through the family gate's own service: it takes the row `FOR UPDATE`, so it waits
        for every share lock."""
        await asyncio.to_thread(self._change, learner, {REVOKED: RevokeConsent(), DELETED: RequestDeletion()}[status])

    async def progress(self, learner: str = LEARNER) -> LearnerProgress:
        async with self.store.begin(learner, read_only=True) as tx:
            return await tx.load()

    async def sql(self, statement: str, *args):
        connection = await self.database.connect()
        try:
            return await connection.fetch(statement, *args)
        finally:
            await connection.close()
