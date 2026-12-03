"""The migrator's command line: `python -m socratic_ai_tutor.platform.adapters.migrate` (specs/009-platform T006).

It reads the database address from the environment variable `SOCRATIC_AI_TUTOR_DATABASE_URL` (a secret: it is never printed), applies every
context's pending migrations as the role in it, and prints how many it applied, or the codes of the refusal. Exit status: 0 done,
1 refused (a migration, a file or the history is wrong), 2 it could not run (no address, no connection).
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Mapping, Sequence

import asyncpg

from socratic_ai_tutor.platform.adapters.pg_migrations import PgMigrationStore, discover
from socratic_ai_tutor.platform.application.migrator import MigrationRefused, migrate

ENV = "SOCRATIC_AI_TUTOR_DATABASE_URL"


async def run(dsn: str) -> int:
    files, problems = discover()
    if problems:
        print("migrations refused: " + ", ".join(problem.text() for problem in problems))
        return 1
    try:
        connection = await asyncpg.connect(dsn)
    except (OSError, asyncpg.PostgresError) as problem:
        print(f"cannot connect to the database ({type(problem).__name__})")
        return 2
    try:
        report = await migrate(files, PgMigrationStore(connection))
    except MigrationRefused as refusal:
        print(str(refusal))
        return 1
    except asyncpg.PostgresError as problem:  # e.g. the role lacks CREATEROLE: its name, never the statement or its data
        print(f"the database refused ({type(problem).__name__})")
        return 2
    finally:
        await connection.close()
    print(f"applied {len(report.applied)} migration(s)")
    if report.roles_created:
        print("created role(s): " + ", ".join(report.roles_created))
    for notice in report.notices:
        print(f"notice: {notice.code}: {notice.subject}")
    return 0


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    env = os.environ if environ is None else environ
    dsn = env.get(ENV, "").strip()
    if not dsn:
        print(f"{ENV} is not set")
        return 2
    return asyncio.run(run(dsn))


if __name__ == "__main__":
    sys.exit(main())
