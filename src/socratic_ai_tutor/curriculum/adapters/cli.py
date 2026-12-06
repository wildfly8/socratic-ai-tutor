"""The authoring command line (specs/003-curriculum CUR-D7, contracts/curriculum-api.md, contracts/knowledge-base-importer.md).

    socratic_ai_tutor curriculum kb-list [--kb DIR]
    socratic_ai_tutor curriculum draft [--kb DIR] [--out DIR] [--log FILE] [--document ID]
    socratic_ai_tutor curriculum stamp FILE... [--kb DIR]
    socratic_ai_tutor curriculum import PATH [--kb DIR] [--packet]
    socratic_ai_tutor curriculum packet --inquiry ID --version N
    socratic_ai_tutor curriculum approve --inquiry ID --version N --unit UNIT --hash sha256:... --reviewer ID
    socratic_ai_tutor curriculum preapprove | submit | publish | retire | fork --inquiry ID --version N
    socratic_ai_tutor curriculum drift [--kb DIR]

`kb-list`, `stamp` and `import` work without a store: `kb-list` reads the export (default `content/kb/`) and prints, for each file, its
id, name, modified time (Pacific), content hash and whether the policy admits it, never its content; `stamp` writes the essay's name,
modified time and hash into the `source.origin` of a draft file that left them to the importer (CUR-D39) and changes nothing else;
`import` without a store is a **rehearsal**: it reads the files, completes the provenance, imports them as drafts into memory, reports
what it would have done and, with `--packet`, prints the review packet of each, and stores nothing (the PostgreSQL adapter, T038, is not
built). `draft` needs the drafting step (the `curriculum.draft` route), `packet`, `approve`, `preapprove`, `submit`, `publish`, `retire`,
`fork` and `drift` need a store: without them the command says so and exits 2.

Exit status 0 when the step was done, 1 when it was refused (or, for `import`, when a file was) or when `drift` found something, 2 for a
configuration problem. Output names ids, codes and counts; only `packet` prints content, to the reviewer who asked for it.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from socratic_ai_tutor.shared.clock import Clock, SystemClock
from socratic_ai_tutor.shared.result import Rejection

from ..application.admission import Excluded, consider, count_by_reason
from ..application.importer import OutcomeStatus, complete_provenance, draft_essays, drift, import_documents
from ..application.ports import CourseRepository, ImportLog, InquiryDrafter, InquiryRepository, KbText, KnowledgeBase
from ..application.review_packet import review_packet
from ..application.workflow import InquiryWorkflow
from ..domain.content import Provenance
from .content_files import ContentError, DirectorySink, parse_inquiry, read_documents, stamp_origin, write_atomically
from .import_log import JsonlImportLog
from .kb_directory import KbDirectory
from .memory import CourseStore, FakePreapproval, InMemoryCatalog, InMemoryReviewers

PACIFIC = ZoneInfo("America/Los_Angeles")
NO_STORE = "no curriculum store is configured: the PostgreSQL adapter is not built (T038)"
NO_DRAFTER = "no drafting route is configured: the curriculum.draft route belongs to 009-platform"
DEFAULT_KB = "content/kb"
DEFAULT_DRAFTS = "content/inquiries/drafts"
DONE, REFUSED, NOT_CONFIGURED = 0, 1, 2


@dataclass(frozen=True)
class Services:
    """What a run needs from the composition root. `kb` and `drafter` are optional: `--kb` names an export directory when there is no
    `kb`, and a command that needs a drafter says so when there is none."""

    inquiries: InquiryRepository
    workflow: InquiryWorkflow
    courses: CourseRepository
    clock: Clock
    kb: KnowledgeBase | None = None
    drafter: InquiryDrafter | None = None
    log: ImportLog | None = None


def pacific(moment: datetime) -> str:
    """A time as the owner reads it: Pacific, with its zone name."""
    return moment.astimezone(PACIFIC).strftime("%Y-%m-%d %H:%M:%S %Z")


def _ephemeral() -> Services:
    """The in-memory services of a rehearsal: nobody may approve, nothing is stored."""
    catalog = InMemoryCatalog()
    clock = SystemClock()
    return Services(catalog, InquiryWorkflow(catalog, FakePreapproval(), InMemoryReviewers(), clock), CourseStore(catalog), clock)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="socratic_ai_tutor curriculum")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("kb-list")
    listing.add_argument("--kb", default=DEFAULT_KB)
    drafting = commands.add_parser("draft")
    drafting.add_argument("--kb", default=DEFAULT_KB)
    drafting.add_argument("--out", default=DEFAULT_DRAFTS)
    drafting.add_argument("--log", default=None)
    drafting.add_argument("--document", default=None)
    stamping = commands.add_parser("stamp")
    stamping.add_argument("files", nargs="+", type=Path)
    stamping.add_argument("--kb", default=DEFAULT_KB)
    importing = commands.add_parser("import")
    importing.add_argument("path", type=Path)
    importing.add_argument("--kb", default=DEFAULT_KB)
    importing.add_argument("--packet", action="store_true")
    commands.add_parser("drift").add_argument("--kb", default=DEFAULT_KB)
    for name in ("packet", "approve", "preapprove", "submit", "publish", "retire", "fork"):
        command = commands.add_parser(name)
        command.add_argument("--inquiry", required=True)
        command.add_argument("--version", required=True, type=int)
        if name == "approve":
            command.add_argument("--unit", required=True)
            command.add_argument("--hash", required=True)
            command.add_argument("--reviewer", required=True)
    return parser


Out = Callable[[str], None]


def _kb(args: argparse.Namespace, services: Services | None) -> KnowledgeBase:
    return services.kb if services is not None and services.kb is not None else KbDirectory(Path(args.kb))


# --- the knowledge base ------------------------------------------------------------------------------------------------------


def _kb_list(args: argparse.Namespace, services: Services | None, out: Out) -> int:
    kb = _kb(args, services)
    decisions = []
    for document in kb.documents():
        decision, text = consider(kb, document)
        decisions.append(decision)
        shown = "excluded: " + decision.reason if isinstance(decision, Excluded) else "admitted"
        digest = text.content_hash if isinstance(text, KbText) else "-"
        path = "/".join((*document.folder, document.name))
        out(f"{document.document_id}\t{path}\t{pacific(document.modified_at)}\t{digest}\t{shown}")
    excluded = count_by_reason(decisions)
    admitted = len(decisions) - sum(excluded.values())
    out(f"documents: {len(decisions)}; admitted: {admitted}; excluded: {sum(excluded.values())}"
        + "".join(f"; {reason}: {count}" for reason, count in excluded.items()))
    return DONE


def _draft(args: argparse.Namespace, services: Services | None, out: Out) -> int:
    if services is None or services.drafter is None:
        out(NO_DRAFTER)
        return NOT_CONFIGURED
    out_dir = Path(args.out)
    log = services.log if services.log is not None else JsonlImportLog(Path(args.log) if args.log else out_dir / ".import-records.jsonl")
    try:
        report = draft_essays(kb=_kb(args, services), drafter=services.drafter, sink=DirectorySink(out_dir), log=log, clock=services.clock,
                              document_id=args.document)
    except ValueError as problem:
        out(f"REFUSED {problem}")
        return REFUSED
    for outcome in report.outcomes:
        parts = (outcome.status, outcome.document_id, outcome.inquiry_id or "", outcome.code or "", outcome.file or "")
        out("\t".join(part for part in parts if part))
    excluded = report.exclusions()
    out(f"written: {len(report.by_status('written'))}; proposals: {len(report.by_status('proposal_written'))}; unchanged: "
        f"{len(report.by_status('unchanged'))}; failed: {len(report.by_status('failed'))}; excluded: {sum(excluded.values())}"
        + "".join(f"; {reason}: {count}" for reason, count in excluded.items()))
    return REFUSED if report.by_status("failed") else DONE


def _stamp(args: argparse.Namespace, services: Services | None, out: Out) -> int:
    kb = _kb(args, services)
    status = DONE
    for path in args.files:
        try:
            text = path.read_text(encoding="utf-8")
            document = parse_inquiry(text, path.name)
            if document.content.source.origin is None:
                out(f"{path.name}: no_origin")  # nothing names an essay: nothing to stamp, and nothing wrong
                continue
            completed, note = complete_provenance(document.content, kb)
            origin = completed.source.origin
            if note != "origin_completed" or not isinstance(origin, Provenance):
                out(f"{path.name}: {note or 'already_stamped'}")
                status = status if note is None else REFUSED
                continue
            stamped = stamp_origin(text, origin, path.name)
            if parse_inquiry(stamped, path.name).content.hash != completed.hash:
                raise ContentError(path.name, "would not read back as the completed content")
        except (ContentError, OSError, UnicodeDecodeError) as problem:
            out(f"{path.name}: REFUSED {problem if isinstance(problem, ContentError) else 'cannot be read'}")
            status = REFUSED
            continue
        write_atomically(path, stamped)
        out(f"{path.name}: stamped {origin.content_hash}")
    return status


def _drift(args: argparse.Namespace, services: Services | None, out: Out) -> int:
    if services is None:
        out(NO_STORE)
        return NOT_CONFIGURED
    found = drift(services.inquiries, _kb(args, services))
    for entry in found:
        out(f"{entry.kind}\t{entry.inquiry_id}\tversion {entry.version}\t{entry.document_id}")
    out(f"drift: {len(found)}")
    return REFUSED if found else DONE


# --- import and the review workflow ------------------------------------------------------------------------------------------


def _import(args: argparse.Namespace, services: Services | None, out: Out) -> int:
    path = Path(args.path)
    if not path.exists():
        out(f"REFUSED {path.name}: does not exist")
        return REFUSED
    try:
        inquiries, courses, skipped = read_documents(path)
    except (ContentError, OSError) as problem:
        out(f"REFUSED {problem if isinstance(problem, ContentError) else path.name + ': cannot be read'}")
        return REFUSED
    live = services if services is not None else _ephemeral()
    if services is None:
        out("REHEARSAL: no curriculum store is configured; drafts are imported into memory and nothing is stored")
    report = import_documents(
        inquiries, courses, store=live.inquiries, workflow=live.workflow, course_store=live.courses, kb=_kb(args, services),
    )
    for name in skipped:
        out(f"skipped proposal file {name} (import it by its own name)")
    for outcome in report.outcomes:
        where = f" version {outcome.version}" if outcome.version is not None else ""
        out(f"{outcome.status}\t{outcome.inquiry_id}{where}" + (f"\t{outcome.code}" if outcome.code else ""))
    for note in report.notes:
        out(f"note\t{note}")
    for error in report.errors:
        out(f"ERROR\t{error}")
    statuses: tuple[OutcomeStatus, ...] = ("created", "updated", "unchanged", "draft_in_progress", "in_review", "refused")
    counts = {status: len(report.by_status(status)) for status in statuses}
    seen = ", ".join(f"{status} {count}" for status, count in counts.items() if count) or "none"
    out(f"inquiries: {seen}; courses: {len(report.courses)}")
    if args.packet:
        everything = live.inquiries.all_versions()
        for outcome in report.outcomes:
            state = live.inquiries.get(outcome.inquiry_id, outcome.version) if outcome.version is not None else None
            if state is not None:
                out("")
                out(review_packet(state, everything).rstrip("\n"))
    return DONE if report.ok else REFUSED


def _transition(args: argparse.Namespace, services: Services | None, out: Out) -> int:
    if services is None:
        out(NO_STORE)
        return NOT_CONFIGURED
    workflow = services.workflow
    if args.command == "packet":
        state = services.inquiries.get(args.inquiry, args.version)
        if state is None:
            out("REFUSED unknown_version: that inquiry version does not exist")
            return REFUSED
        out(review_packet(state, services.inquiries.all_versions()).rstrip("\n"))
        return DONE
    if args.command == "preapprove":
        done = workflow.preapprove(args.inquiry, args.version)
        if isinstance(done, Rejection):
            out(f"REFUSED {done.code}: {done.detail}")
            return REFUSED
        report = done[1]
        out(f"pre-approved {len(report.recorded)}; refused {len(report.refused)}; waiting for a reviewer {len(report.unapproved)}")
        return REFUSED if report.refused else DONE
    if args.command == "approve":
        result = workflow.approve(args.inquiry, args.version, args.unit, args.hash, args.reviewer)
        verb = f"approved {args.unit}"
    else:
        result = getattr(workflow, args.command)(args.inquiry, args.version)
        verb = f"{args.command} {args.inquiry} version {args.version}"
        if args.command == "fork" and not isinstance(result, Rejection):
            verb += f" as version {result.version}"
    if isinstance(result, Rejection):
        out(f"REFUSED {result.code}: {result.detail}")
        return REFUSED
    out(f"OK {verb}")
    return DONE


_HANDLERS: dict[str, Callable[[argparse.Namespace, Services | None, Out], int]] = {
    "kb-list": _kb_list, "draft": _draft, "stamp": _stamp, "import": _import, "drift": _drift,
    **dict.fromkeys(("packet", "approve", "preapprove", "submit", "publish", "retire", "fork"), _transition),
}


def main(argv: Sequence[str] | None = None, *, services: Services | None = None, out: Out = print) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as stop:
        return NOT_CONFIGURED if stop.code else DONE
    return _HANDLERS[args.command](args, services, out)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
