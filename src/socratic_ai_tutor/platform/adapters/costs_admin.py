"""The operator's command for the cost export (specs/009-platform FR-PLT-13, T090; PLT-D14, PLT-D25): what a range of days cost, and
entering a figure from an invoice.

    python -m socratic_ai_tutor.platform.adapters.costs_admin lines --from 2027-01-18 --to 2027-01-24 --zone America/Los_Angeles
    python -m socratic_ai_tutor.platform.adapters.costs_admin enter --day 2027-01-18 --route voice.speech \\
        --processor "Speech Platform" --category speech --usd 5.25

`lines` prints the lines of the days (the model's measured cost and the entered figures), the total of each category, and how many
replies came from a model with no price. The days are the days of the zone it is given, and it is always given one: there is no default
(PLT-Q20). `enter` keeps one figure for a day, a route, a processor and a category: a second one for the same four replaces the first (a
corrected invoice), and the category `model` is refused, because the gateway measures it. Amounts are dollars with at most six decimals,
written and shown exactly. The audio platform's charges are entered under `infrastructure` (PLT-Q12).

It reads the database address from the environment variable `SOCRATIC_AI_TUTOR_DATABASE_URL` (a secret: it is never printed) and connects
as the schema owner. It prints days, names, categories and amounts, never a payload. Exit status: 0 done, 2 it could not run (no address,
no connection, a request that is not one, a refusal of the database).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import date

import asyncpg

from socratic_ai_tutor.platform.adapters.pg_costs import PgCostEntries, PgUsageStore
from socratic_ai_tutor.platform.application.costs import CostExporter, EntryRefused, enter
from socratic_ai_tutor.platform.domain.costs import VARIABLE_CATEGORIES, CostLine, micro_usd_of, usd_text
from socratic_ai_tutor.shared.clock import Clock, SystemClock

ENV = "SOCRATIC_AI_TUTOR_DATABASE_URL"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="costs_admin", description="The cost export and the figures entered from invoices.")
    commands = parser.add_subparsers(dest="command", required=True)
    lines = commands.add_parser("lines", help="the cost lines of a range of days")
    lines.add_argument("--from", dest="first", required=True, help="the first day, 2027-01-18")
    lines.add_argument("--to", dest="last", required=True, help="the last day, inclusive")
    lines.add_argument("--zone", required=True, help="whose days they are, a time zone such as America/Los_Angeles (there is no default)")
    entering = commands.add_parser("enter", help="enter a figure from an invoice")
    entering.add_argument("--day", required=True, help="the day it is for, 2027-01-18")
    entering.add_argument("--route", required=True, help="what it was spent on, a code name such as voice.speech")
    entering.add_argument("--processor", required=True, help="who was paid, as the processor registry names it")
    entering.add_argument(
        "--category", required=True, help="speech, notification, infrastructure (the audio platform's charges too), ...: not model")
    entering.add_argument("--usd", required=True, help="the amount in dollars, at most six decimals: 5.25")
    return parser


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError("a day is written like 2027-01-18") from None


def describe(line: CostLine) -> str:
    return f"{line.local_day.isoformat()} {line.route} {line.processor} {line.category} ${usd_text(line.amount_micro_usd)}"


async def run(dsn: str, args: argparse.Namespace, clock: Clock) -> int:
    try:  # what can be wrong with the request is said before the database is asked anything
        if args.command == "enter":
            line = CostLine(_day(args.day), args.route, args.processor, args.category, micro_usd_of(args.usd))
            if line.category == "model":
                raise EntryRefused("the model's cost is measured by the gateway, not entered")
        else:
            first, last = _day(args.first), _day(args.last)
            exporter = CostExporter(
                PgUsageStore(lambda: asyncpg.connect(dsn)), PgCostEntries(lambda: asyncpg.connect(dsn)), zone=args.zone)
            if first > last:
                raise ValueError("the first day is not after the last")
    except ValueError as problem:
        print(f"error: {problem}")
        return 2
    try:
        if args.command == "enter":
            await enter(PgCostEntries(lambda: asyncpg.connect(dsn)), clock, line)
            print(f"entered {describe(line)}")
            return 0
        shown = await exporter.lines(first, last)
        unpriced = await exporter.unpriced_calls(first, last)
    except (OSError, asyncpg.PostgresError) as problem:  # the type's name, never the statement, the address or its data
        if isinstance(problem, OSError | asyncpg.InterfaceError | asyncpg.InvalidCatalogNameError | asyncpg.InvalidPasswordError):
            print(f"cannot connect to the database ({type(problem).__name__})")
        else:
            print(f"the database refused ({type(problem).__name__})")
        return 2
    if not shown:
        print("no cost lines")
    else:
        totals: dict[str, int] = {}
        for line in shown:
            print(describe(line))
            totals[line.category] = totals.get(line.category, 0) + line.amount_micro_usd
        print("total " + ", ".join(f"{category} ${usd_text(amount)}" for category, amount in sorted(totals.items())))
        absent = [category for category in VARIABLE_CATEGORIES if category not in totals]
        if absent:  # a cost per learner-month built from these lines would be smaller than it is
            print("no line yet for: " + ", ".join(absent))
            if "infrastructure" in absent:
                print("the audio platform's charges are entered under infrastructure (enter --category infrastructure)")
    if unpriced:
        print(f"{unpriced} call(s) of a model with no price are in no line")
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
