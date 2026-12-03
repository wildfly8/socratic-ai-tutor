"""The operator's command for the outbox relay's dead letters (specs/009-platform T044, FR-PLT-10): what is dead, and putting it back.

    python -m socratic_ai_tutor.platform.adapters.outbox_admin dead [--source tutoring.outbox]
    python -m socratic_ai_tutor.platform.adapters.outbox_admin requeue --source tutoring.outbox --row 17 [--handler progress.evidence]
    python -m socratic_ai_tutor.platform.adapters.outbox_admin requeue --source tutoring.outbox --all

It reads the database address from the environment variable `SOCRATIC_AI_TUTOR_DATABASE_URL` (a secret: it is never printed) and connects as the
schema owner. It prints ids, names, codes and counts, never a payload, and shows times in Pacific time (AGENTS.md). Exit status: 0 done
(`requeue`: at least one delivery was put back), 1 nothing was put back, 2 it could not run (no address, no connection, a refusal of
the database, a request that names nothing).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Mapping, Sequence
from zoneinfo import ZoneInfo

import asyncpg

from socratic_ai_tutor.platform.adapters.pg_deadletters import PgDeadLetters
from socratic_ai_tutor.platform.application.deadletters import DeadLetter, NothingNamed, Selection, dead_letters, requeue
from socratic_ai_tutor.platform.domain.outbox import OutboxSource
from socratic_ai_tutor.shared.clock import Clock, SystemClock

ENV = "SOCRATIC_AI_TUTOR_DATABASE_URL"
PACIFIC = ZoneInfo("America/Los_Angeles")


def describe(letter: DeadLetter) -> str:
    when = letter.dead_at.astimezone(PACIFIC).strftime("%Y-%m-%d %H:%M %Z")
    return (
        f"#{letter.id} {letter.source} row {letter.row_id} handler {letter.handler} topic {letter.topic} "
        f"after {letter.attempts} attempt(s): {letter.code} ({when})"
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="outbox_admin", description="The outbox relay's dead letters.")
    commands = parser.add_subparsers(dest="command", required=True)
    dead = commands.add_parser("dead", help="list the deliveries that are dead now")
    dead.add_argument("--source", help="only this outbox table, such as tutoring.outbox")
    back = commands.add_parser("requeue", help="put dead deliveries back for the relay")
    back.add_argument("--source", required=True, help="the outbox table, such as tutoring.outbox")
    back.add_argument("--row", help="the row's id in that table")
    back.add_argument("--handler", help="only this handler of the row (with --row)")
    back.add_argument("--all", action="store_true", help="every dead delivery of the table")
    back.add_argument("--id-column", default="row_id", help="the table's id column, when it is not the standard outbox table")
    back.add_argument("--done-column", default="done_at", help="the table's done column, when it is not the standard outbox table")
    return parser


async def run(dsn: str, args: argparse.Namespace, clock: Clock) -> int:
    selection: Selection | None = None
    sources: dict[str, OutboxSource] = {}
    try:
        if args.command == "requeue":
            selection = Selection(args.source, args.row, args.handler, args.all)
            sources[args.source] = OutboxSource(args.source, id_column=args.id_column, done_column=args.done_column)
    except (NothingNamed, ValueError) as problem:
        print(f"error: {problem}")
        return 2
    try:
        connection = await asyncpg.connect(dsn)
    except (OSError, asyncpg.PostgresError) as problem:
        print(f"cannot connect to the database ({type(problem).__name__})")
        return 2
    try:
        store = PgDeadLetters(connection, sources)
        if selection is None:
            letters = await dead_letters(store, args.source)
            print("\n".join(describe(letter) for letter in letters) if letters else "no dead letters")
            return 0
        result = await requeue(store, clock, selection)
    except asyncpg.PostgresError as problem:  # the type's name, never the statement or its data
        print(f"the database refused ({type(problem).__name__})")
        return 2
    finally:
        await connection.close()
    skipped = f"; skipped {result.skipped} (not dead any more, or its row is gone)" if result.skipped else ""
    print(f"put back {result.requeued} delivery(ies){skipped}")
    return 0 if result.requeued else 1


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
