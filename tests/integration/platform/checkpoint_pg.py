"""What the checkpoint tests on PostgreSQL 16 share (specs/009-platform T123, T126, T133; PLT-P2 S6, A12).

`deploy` applies the real migrations of `platform` and `tutoring` with the platform's migrator (as the superuser of the throwaway server, which
owns the schema), and creates what a deployment creates: a login that is a member of `socratic_ai_tutor_app` (the role the graph's saver runs
as: not a superuser, not `BYPASSRLS`, not the owner of a table, so that row-level security applies to it) and one that is a member of
`socratic_ai_tutor_purge`. The test then works synchronously, as the library does: with `psycopg`, through the platform's own
`open_thread_leases`, and with the superuser's connection (`owner()`) for what a test puts in or reads out regardless of policy.

A test module declares two thin fixtures over `deployed` (module scope: one database and one migrator run per module) and `emptied`;
every learner id and thread id in the tests is invented, and every value that must not leak is a unique canary.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import psycopg
from langgraph.checkpoint.base import Checkpoint, empty_checkpoint
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import DictRow, dict_row

from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.application.migrator import migrate
from tests.pg import PgDatabase, PgServer

SCHEMA = "tutoring_cp"
TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes")  # the three that hold a graph's state (`checkpoint_migrations` holds none)
CONTEXTS = frozenset({"platform", "tutoring"})
METADATA = {"source": "input", "step": 0, "parents": {}}


@dataclass(frozen=True)
class CheckpointDeployment:
    database: PgDatabase
    login: str  # a member of socratic_ai_tutor_app
    purge_login: str  # a member of socratic_ai_tutor_purge

    def dsn(self, role: str = "postgres") -> str:
        return f"postgresql://{role}@/{self.database.name}?host={self.database.socket_dir}"

    @property
    def app_dsn(self) -> str:
        return self.dsn(self.login)

    def owner(self) -> psycopg.Connection[DictRow]:
        """A connection of the throwaway server's superuser (which bypasses row-level security): to put in and read out what a test needs."""
        return psycopg.connect(self.dsn(), autocommit=True, row_factory=dict_row)

    def as_login(self, role: str) -> psycopg.Connection[DictRow]:
        """A connection as `role`, opened the way the platform's pool opens one (autocommit, the schema alone on the path) but with no lease."""
        return psycopg.connect(
            self.dsn(role), autocommit=True, prepare_threshold=0, row_factory=dict_row, options=f"-c search_path={SCHEMA}"
        )


def deploy(database: PgDatabase) -> CheckpointDeployment:
    """The migrations of `platform` and `tutoring` applied by the migrator, and the two logins."""
    login, purge_login = "ark_cp_" + uuid.uuid4().hex[:10], "ark_cpp_" + uuid.uuid4().hex[:10]

    async def apply() -> None:
        owner = await database.connect()
        try:
            files, problems = discover()
            assert [p for p in problems if p.context in CONTEXTS] == []
            report = await migrate([f for f in files if f.context in CONTEXTS], PgMigrationStore(owner))
            assert ("tutoring", 3) in {(a.context, a.version) for a in report.applied}, "0003_tutoring_cp.sql was not applied"
            await owner.execute(f'CREATE ROLE "{login}" LOGIN IN ROLE socratic_ai_tutor_app')
            await owner.execute(f'CREATE ROLE "{purge_login}" LOGIN IN ROLE socratic_ai_tutor_purge')
        finally:
            await owner.close()

    asyncio.run(apply())
    return CheckpointDeployment(database, login, purge_login)


def deployed(pg_server: PgServer) -> Iterator[CheckpointDeployment]:
    """The body of a test module's module-scoped fixture: one database and one migrator run per module, removed at its end."""
    name = "t_cp_" + uuid.uuid4().hex[:10]
    pg_server.sql(f'CREATE DATABASE "{name}"')
    deployment = deploy(PgDatabase(pg_server.socket_dir, name))
    try:
        yield deployment
    finally:
        with deployment.owner() as owner:
            for role in (deployment.login, deployment.purge_login):
                with contextlib.suppress(psycopg.Error):
                    owner.execute(f'DROP ROLE IF EXISTS "{role}"')
        with contextlib.suppress(RuntimeError):  # a failure here must not replace the test's own outcome
            pg_server.sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def emptied(deployment: CheckpointDeployment) -> CheckpointDeployment:
    """The deployment with the three tables empty: a test starts from no rows and puts in its own."""
    with deployment.owner() as owner:
        owner.execute(f"TRUNCATE {', '.join(f'{SCHEMA}.{t}' for t in TABLES)}")
    return deployment


def config(thread_id: str, checkpoint_ns: str = "", checkpoint_id: str | None = None) -> Any:
    """The `RunnableConfig` that the saver's methods take."""
    configurable = {"thread_id": thread_id, "checkpoint_ns": checkpoint_ns}
    if checkpoint_id is not None:
        configurable["checkpoint_id"] = checkpoint_id
    return {"configurable": configurable}


def checkpoint_with(**channel_values: Any) -> Checkpoint:
    """A checkpoint of the library's own shape with the given channel values and a version per channel (the checkpoint's own id, so that no
    two checkpoints share a blob). A str, int, float, bool or None stays in the `checkpoints` row; anything else (a list, a dict) goes to
    `checkpoint_blobs`, the table that keeps a learner's words as `bytea`."""
    checkpoint = empty_checkpoint()
    checkpoint["channel_values"] = dict(channel_values)
    checkpoint["channel_versions"] = {name: checkpoint["id"] for name in channel_values}
    return checkpoint


def save(connection: psycopg.Connection[Any], thread_id: str, *, checkpoint_ns: str = "", **channel_values: Any) -> Any:
    """One checkpoint of `channel_values` stored under `thread_id` by the library's own saver on `connection`; the stored checkpoint's config."""
    checkpoint = checkpoint_with(**channel_values)
    return PostgresSaver(connection).put(config(thread_id, checkpoint_ns), checkpoint, METADATA, dict(checkpoint["channel_versions"]))


def counts(owner: psycopg.Connection[DictRow]) -> dict[str, int]:
    """Rows per table, all learners, as the superuser sees them."""
    result: dict[str, int] = {}
    for table in TABLES:
        row = owner.execute(f"SELECT count(*) AS n FROM {SCHEMA}.{table}").fetchone()
        assert row is not None
        result[table] = row["n"]
    return result


def learners_of(owner: psycopg.Connection[DictRow], table: str) -> list[str]:
    return sorted(r["learner_id"] for r in owner.execute(f"SELECT DISTINCT learner_id FROM {SCHEMA}.{table}"))
