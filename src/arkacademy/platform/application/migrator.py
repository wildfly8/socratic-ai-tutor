"""The migrator: applies every context's pending migrations, in order, each in one transaction (specs/009-platform T006, FR-PLT-9,
PLT-D9, PLT-D12).

It refuses, and applies nothing, when the files and the history disagree (a migration that was applied has changed, a version is
missing or out of order: `domain.migrations.plan`); it refuses a migration whose statements destroy data unless a dated amendment
approved it; and it refuses, rolling the migration back, a migration after which a table that holds a child's or a guardian's rows is
not locked to them by forced row-level security (`domain.rls.lint_tables`, read from the catalog inside the transaction). Two
migrators never run at once: `store.exclusive()` is a lock for the whole run.

The store is a port: PostgreSQL in `adapters/pg_migrations.py`. Codes of refusals name contexts, versions, tables and statement kinds,
never SQL text.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol

from ..domain.migrations import CONTEXT_ORDER, ROLE_DDL_GAPS, Applied, MigrationFile, approval_of, destructive, plan, role_statements
from ..domain.rls import KNOWN_GAPS, NOTICE_CODES, TableFacts, errors_of, lint_tables
from ..domain.roles import ROLES, RoleFacts, RoleSpec, role_problems
from ..domain.telemetry import Level
from .telemetry import Telemetry

__all__ = ["MigrationRefused", "MigrationReport", "MigrationStore", "MigrationTx", "Notice", "RoleStore", "ensure_roles", "migrate"]


class MigrationTx(Protocol):
    """One migration's transaction: its SQL runs here, the history row is written here, and the tables are read here."""

    async def execute(self, sql: str) -> None: ...

    async def record(self, migration: MigrationFile) -> None: ...

    async def tables(self) -> Sequence[TableFacts]: ...


class RoleStore(Protocol):
    """The cluster's roles: what the catalog says about the named ones, and the creation of one of the platform's."""

    async def role_facts(self, names: Sequence[str]) -> Sequence[RoleFacts]: ...

    async def create_role(self, name: str) -> None: ...


class MigrationStore(RoleStore, Protocol):
    def exclusive(self) -> AbstractAsyncContextManager[None]: ...

    async def applied(self) -> Sequence[Applied]: ...

    def transaction(self) -> AbstractAsyncContextManager[MigrationTx]: ...


class MigrationRefused(Exception):
    """The migrator refused to go on. `codes` say why (`changed:family:1`, `rls:no-policy:family.children`,
    `destructive:drop-table:progress:2`); what was applied before stays applied, the refused migration does not."""

    def __init__(self, codes: Iterable[str]) -> None:
        self.codes = tuple(codes)
        super().__init__("migration refused: " + ", ".join(self.codes))


@dataclass(frozen=True)
class Notice:
    """Something to tidy or to decide that does not stop a migration: an exemption that no longer applies (the lists of known gaps may
    shrink), a policy that a setting other than the scope's opens (`setting-bypass`, PLT-Q9)."""

    code: str  # stale-exemption, stale-role-exemption, setting-bypass:<policy>
    subject: str  # a table, or `context:version`


@dataclass(frozen=True)
class MigrationReport:
    applied: tuple[Applied, ...]
    notices: tuple[Notice, ...]
    roles_created: tuple[str, ...] = ()


async def ensure_roles(store: RoleStore, required: Mapping[str, RoleSpec] = ROLES) -> tuple[str, ...]:
    """The platform's bootstrap of database roles (PLT-D16): create, once, each role of the registry that does not exist, and refuse
    to go on if one that exists can bypass row-level security, create roles or databases, or replicate. Idempotent. Returns the roles
    it created."""
    names = sorted(required)
    present = {fact.name for fact in await store.role_facts(names)}
    created = tuple(name for name in names if name not in present)
    for name in created:
        await store.create_role(name)
    problems = role_problems(await store.role_facts(names), required)
    if problems:
        raise MigrationRefused(f"roles:{problem}" for problem in problems)
    return created


async def migrate(
    files: Iterable[MigrationFile],
    store: MigrationStore,
    *,
    order: Sequence[str] = CONTEXT_ORDER,
    exemptions: Mapping[str, str] = KNOWN_GAPS,
    role_gaps: Mapping[tuple[str, int], str] = ROLE_DDL_GAPS,
    telemetry: Telemetry | None = None,
) -> MigrationReport:
    async with store.exclusive():
        try:
            created = await ensure_roles(store)
        except MigrationRefused as refusal:
            raise _refused(telemetry, refusal.codes) from refusal
        current = plan(files, await store.applied(), order)
        if current.problems:
            raise _refused(telemetry, tuple(problem.text() for problem in current.problems))
        applied: list[Applied] = []
        notices: list[Notice] = []
        for migration in current.pending:
            hazards = destructive(migration.sql)
            if hazards and approval_of(migration.sql) is None:
                raise _refused(telemetry, tuple(f"destructive:{kind}:{migration.context}:{migration.version}" for kind in hazards))
            roles = role_statements(migration.sql)
            subject = f"{migration.context}:{migration.version}"
            if roles and migration.key not in role_gaps:
                raise _refused(telemetry, tuple(f"roles:{kind}:{subject}" for kind in roles))
            if not roles and migration.key in role_gaps:
                notices.append(Notice("stale-role-exemption", subject))
            async with store.transaction() as tx:
                await tx.execute(migration.sql)
                findings = lint_tables(await tx.tables(), exemptions)
                errors = errors_of(findings)
                if errors:  # raised inside the transaction: it rolls back, and the migration is not recorded
                    raise _refused(telemetry, tuple(f"rls:{finding.code}:{finding.table}" for finding in errors))
                await tx.record(migration)
            notices = [n for n in notices if n.code.split(":")[0] not in NOTICE_CODES]  # the lint's notices: of the tables as they are
            notices.extend(Notice(finding.code, finding.table) for finding in findings if not finding.is_error)
            applied.append(Applied(migration.context, migration.version, migration.name, migration.checksum))
        if telemetry is not None and applied:
            telemetry.count("db.migrations_applied", value=len(applied))
        return MigrationReport(tuple(applied), tuple(notices), created)


def _refused(telemetry: Telemetry | None, codes: tuple[str, ...]) -> MigrationRefused:
    if telemetry is not None:
        telemetry.log(Level.ERROR, "db.migration_refused", telemetry.attrs(count=len(codes)))
    return MigrationRefused(codes)
