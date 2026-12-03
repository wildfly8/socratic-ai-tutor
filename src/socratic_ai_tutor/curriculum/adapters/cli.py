"""The authoring command line (specs/003-curriculum CUR-D7, contracts/curriculum-api.md).

    socratic_ai_tutor curriculum import <directory>
    socratic_ai_tutor curriculum packet --plan <id> --version <n>
    socratic_ai_tutor curriculum approve --plan <id> --version <n> --asset <id> --hash <sha256> --educator <id>
    socratic_ai_tutor curriculum preapprove --plan <id> --version <n>
    socratic_ai_tutor curriculum submit | publish --plan <id> --version <n>

The commands run against the services passed in. The PostgreSQL adapter that would back a real run is not built, so `main`
without services says so and does nothing. Exit status 0 when the step was done, 1 when it was refused, 2 for a
configuration problem. Output names ids and codes, never a child's data (there is none here).
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from socratic_ai_tutor.shared.result import Rejection

from ..application.ports import CourseRepository, PlanRepository
from ..application.review_packet import review_packet
from ..application.workflow import PlanWorkflow
from .content_files import ContentError, import_documents, read_documents


@dataclass(frozen=True)
class Services:
    plans: PlanRepository
    workflow: PlanWorkflow
    courses: CourseRepository


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="socratic_ai_tutor curriculum")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("import").add_argument("directory", type=Path)
    for name in ("packet", "approve", "preapprove", "submit", "publish"):
        command = commands.add_parser(name)
        command.add_argument("--plan", required=True)
        command.add_argument("--version", required=True, type=int)
        if name == "approve":
            command.add_argument("--asset", required=True)
            command.add_argument("--hash", required=True)
            command.add_argument("--educator", required=True)
    return parser


def main(argv: Sequence[str] | None = None, *, services: Services | None = None, out: Callable[[str], None] = print) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    if services is None:
        out("no curriculum store is configured: the PostgreSQL adapter is not built")
        return 2
    if args.command == "import":
        try:
            report = import_documents(read_documents(args.directory), services.plans, services.workflow, services.courses)
        except ContentError as problem:
            out(f"REFUSED {problem}")
            return 1
        for plan_id, version in report.created:
            out(f"draft {plan_id} version {version}")
        out(f"unchanged: {len(report.unchanged)}; courses: {len(report.courses)}; errors: {len(report.errors)}")
        for error in report.errors:
            out(f"ERROR {error}")
        return 1 if report.errors else 0
    state = services.plans.get(args.plan, args.version)
    if args.command == "packet":
        if state is None:
            out("REFUSED unknown_version: that plan version does not exist")
            return 1
        out(review_packet(state).rstrip("\n"))
        return 0
    if args.command == "approve":
        result = services.workflow.approve(args.plan, args.version, args.asset, args.hash, args.educator)
        verb = f"approved {args.asset}"
    elif args.command == "preapprove":
        result = services.workflow.preapprove(args.plan, args.version)
        if not isinstance(result, Rejection):
            report = result[1]
            out(f"pre-approved {len(report.recorded)}; refused {len(report.refused)}; waiting for an educator {len(report.unapproved)}")
            return 1 if report.refused else 0
        verb = ""
    else:
        result = getattr(services.workflow, args.command)(args.plan, args.version)
        verb = f"{args.command} {args.plan} version {args.version}"
    if isinstance(result, Rejection):
        out(f"REFUSED {result.code}: {result.detail}")
        return 1
    out(f"OK {verb}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
