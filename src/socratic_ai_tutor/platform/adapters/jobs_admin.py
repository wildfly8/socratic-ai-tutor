"""The operator's command for scheduled jobs (specs/009-platform FR-PLT-15, T052; PLT-D26): what ran, and putting a run that was given up
on back for one more attempt.

    python -m socratic_ai_tutor.platform.adapters.jobs_admin runs [--name progress.weekly_report] [--limit 20]
    python -m socratic_ai_tutor.platform.adapters.jobs_admin requeue --name progress.weekly_report

`runs` lists the latest runs, newest slot first, with their outcome, their attempts and the code of a failure. `requeue` puts the
latest run of a job back, if it was given up on, as a retry that is due now: the next poll of any scheduler begins it, as one more
attempt. It runs nothing itself (the jobs are the composition root's), and it never starts a slot that is not due.

It reads the database address from the environment variable `SOCRATIC_AI_TUTOR_DATABASE_URL` (a secret: it is never printed) and connects as
the schema owner. It prints names, codes and counts, never a payload, and shows times in Pacific time (AGENTS.md). Exit status: 0
done, 1 nothing was put back, 2 it could not run (no address, no connection, a refusal of the database, a request that is not one).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from zoneinfo import ZoneInfo

import asyncpg

from socratic_ai_tutor.platform.adapters.pg_jobs import PgJobStore
from socratic_ai_tutor.platform.application.jobs import RunRecord
from socratic_ai_tutor.platform.domain.schedule import check_name
from socratic_ai_tutor.shared.clock import Clock, SystemClock

ENV = "SOCRATIC_AI_TUTOR_DATABASE_URL"
PACIFIC = ZoneInfo("America/Los_Angeles")
MAX_LIMIT = 1000


def _pacific(moment: datetime) -> str:
    return moment.astimezone(PACIFIC).strftime("%Y-%m-%d %H:%M %Z")


def describe(record: RunRecord) -> str:
    line = f"{_pacific(record.slot)} {record.name} {record.outcome} after {record.attempts} attempt(s)"
    if record.code:
        line += f": {record.code}"
    if record.next_attempt_at is not None:
        line += f", next at {_pacific(record.next_attempt_at)}"
    return line


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="jobs_admin", description="The scheduled jobs' runs.")
    commands = parser.add_subparsers(dest="command", required=True)
    runs = commands.add_parser("runs", help="the latest runs, newest slot first")
    runs.add_argument("--name", help="only this job, such as progress.weekly_report")
    runs.add_argument("--limit", default="20", help="how many runs at most (1 to 1000, default 20)")
    back = commands.add_parser("requeue", help="put the latest run of a job back for one more attempt, if it was given up on")
    back.add_argument("--name", required=True, help="the job, such as progress.weekly_report")
    return parser


async def run(dsn: str, args: argparse.Namespace, clock: Clock) -> int:
    try:  # what can be wrong with the request is said before the database is asked anything
        if args.name is not None:
            check_name(args.name)
        limit = 0
        if args.command == "runs":
            if not (isinstance(args.limit, str) and args.limit.isascii() and args.limit.isdigit() and 1 <= int(args.limit) <= MAX_LIMIT):
                raise ValueError("the limit is a whole number from 1 to 1000")
            limit = int(args.limit)
    except ValueError as problem:
        print(f"error: {problem}")
        return 2
    store = PgJobStore(lambda: asyncpg.connect(dsn))
    try:
        if args.command == "runs":
            records = await store.recent(args.name, limit)
            print("\n".join(describe(record) for record in records) if records else "no runs")
            return 0
        done = await store.requeue(args.name, clock.now())
    except (OSError, asyncpg.PostgresError) as problem:  # the type's name, never the statement, the address or its data
        if isinstance(problem, OSError | asyncpg.InterfaceError | asyncpg.InvalidCatalogNameError | asyncpg.InvalidPasswordError):
            print(f"cannot connect to the database ({type(problem).__name__})")
        else:
            print(f"the database refused ({type(problem).__name__})")
        return 2
    if not done:
        print(f"nothing to put back: the latest run of {args.name} is not given up on")
        return 1
    print(f"put back the latest run of {args.name} for one more attempt")
    return 0


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None, clock: Clock | None = None) -> int:
    args = _parser().parse_args(argv)
    env = os.environ if environ is None else environ
    dsn = env.get(ENV, "").strip()
    if not dsn:
        print(f"{ENV} is not set")
        return 2
    return asyncio.run(run(dsn, args, clock or SystemClock()))


if __name__ == "__main__":
    sys.exit(main())
