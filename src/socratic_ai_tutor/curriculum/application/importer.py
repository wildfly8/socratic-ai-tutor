"""The import use cases: inquiry and course files become drafts and a course; essays become draft files; drift is reported
(specs/003-curriculum FR-CUR-6, FR-CUR-19, CUR-D4, CUR-D31, CUR-D38, contracts/knowledge-base-importer.md §6).

Nothing here publishes, approves, submits or pre-approves anything. The importer calls `create_draft` and `edit` of the workflow and no
other command of it (A4): it has no reviewer id. It sees files only as `InquiryDocument` and `CourseDocument` (an adapter reads the
format) and the knowledge base only through its port.

**Import of an inquiry file.** The file's content is a draft for the inquiry. By the latest version of the inquiry in the store:

* none, or published or retired: a new draft version (`created`), unless the file's content is the latest version's (`unchanged`);
* a draft: `unchanged` when the content is the same; when the file is an **untouched proposal** (every unit `ai-drafted`) and the draft
  holds an approval or a unit written by a person, the draft is left alone and `draft_in_progress` is reported; otherwise the draft is
  edited in place (`updated`; approvals stay bound to hashes);
* in review: left alone and reported (`in_review`).

**Provenance.** A file's `source.origin` whose `content_hash` is not yet a hash (a draft written by an AI assistant's session leaves it to
the importer, CUR-D39) is completed from the essay it names by `document_id`: its name, modified time and hash as the knowledge base reads
them now. An origin that already holds a hash is the draft's own record of the essay it was derived from: it is kept, and the drift check
compares it with the export later.

**A course file** lists the inquiries of a course in order and extra prerequisites; for each member the prerequisites its latest published
version declares that are themselves members are added too. The course aggregate refuses a cycle or an order that breaks one, and the file
is refused with the precise reason (CUR-I1).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal, Protocol

from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.result import Rejection

from ..domain.canonical import is_hash, sha256_hex
from ..domain.content import IN_HOUSE, ORIGIN_SYSTEM, Authorship, DraftRef, Provenance, Source
from ..domain.course import AddInquiry, AddPrerequisite, Course
from ..domain.course import apply as apply_course
from ..domain.inquiry import FROZEN, InquiryContent, InquiryVersion, Status, UnitAuthor
from .admission import Excluded, consider
from .ports import (
    CourseRepository,
    DraftingFailure,
    ImportLog,
    ImportRecord,
    InquiryDraft,
    InquiryDrafter,
    InquiryRepository,
    KbDocument,
    KbFailure,
    KbText,
    KnowledgeBase,
)
from .workflow import InquiryWorkflow


@dataclass(frozen=True)
class InquiryDocument:
    """An inquiry file as an adapter read it: the content, who wrote each unit and the model call that proposed the drafted ones."""

    name: str  # the file's name, for reports
    inquiry_id: str
    content: InquiryContent
    authorship: tuple[UnitAuthor, ...]  # one per unit of the content
    draft_ref: DraftRef | None = None

    @property
    def proposal(self) -> bool:
        """An untouched proposal: every unit is `ai-drafted`."""
        return bool(self.authorship) and all(author.authorship is Authorship.AI_DRAFTED for author in self.authorship)


@dataclass(frozen=True)
class CourseDocument:
    name: str
    course_id: str
    inquiries: tuple[str, ...]
    prerequisites: tuple[tuple[str, str], ...] = ()


OutcomeStatus = Literal["created", "updated", "unchanged", "draft_in_progress", "in_review", "refused"]


@dataclass(frozen=True)
class InquiryOutcome:
    inquiry_id: str
    status: OutcomeStatus
    version: int | None = None
    code: str | None = None  # the rejection code of a refusal


@dataclass(frozen=True)
class ImportReport:
    outcomes: tuple[InquiryOutcome, ...]
    courses: tuple[str, ...]  # ids of the courses saved
    notes: tuple[str, ...]  # `<inquiry id>: <code>` for provenance completed or unresolved
    errors: tuple[str, ...]  # `<course or inquiry id>: <code> ...`: what was refused, by id and reason, never a text

    def by_status(self, status: OutcomeStatus) -> tuple[InquiryOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes if outcome.status == status)

    @property
    def ok(self) -> bool:
        return not self.errors and not self.by_status("refused")


# --- provenance --------------------------------------------------------------------------------------------------------------


def complete_provenance(content: InquiryContent, kb: KnowledgeBase | None) -> tuple[InquiryContent, str | None]:
    """The content with its origin completed from the knowledge base when its hash is not yet one, and a note code (or None)."""
    origin = content.source.origin
    if origin is None or is_hash(origin.content_hash):
        return content, None
    if kb is None:
        return content, "origin_unresolved"
    document = next((candidate for candidate in kb.documents() if candidate.document_id == origin.document_id), None)
    if document is None:
        return content, "origin_unresolved"
    text = kb.read(document.document_id)
    if not isinstance(text, KbText):
        return content, f"origin_unreadable_{text.reason}"
    completed = Provenance(ORIGIN_SYSTEM, document.document_id, document.name, document.modified_at, text.content_hash)
    return replace(content, source=replace(content.source, origin=completed)), "origin_completed"


# --- inquiry files -----------------------------------------------------------------------------------------------------------


def _has_work(state: InquiryVersion) -> bool:
    """A draft that holds an approval or a unit a person wrote: what an untouched proposal must not replace."""
    return bool(state.approvals) or any(author.authorship is Authorship.PERSON for author in state.authorship)


def _import_inquiry(
    document: InquiryDocument, content: InquiryContent, store: InquiryRepository, workflow: InquiryWorkflow,
) -> InquiryOutcome:
    versions = store.versions(document.inquiry_id)
    latest = versions[-1] if versions else None
    if latest is not None and latest.content.hash == content.hash and latest.status is not Status.IN_REVIEW:
        return InquiryOutcome(document.inquiry_id, "unchanged", latest.version)
    if latest is not None and latest.status is Status.IN_REVIEW:
        return InquiryOutcome(document.inquiry_id, "in_review", latest.version)
    if latest is None or latest.status in FROZEN:
        created = workflow.create_draft(document.inquiry_id, content, document.authorship)
        if isinstance(created, Rejection):
            return InquiryOutcome(document.inquiry_id, "refused", None, created.code)
        return InquiryOutcome(document.inquiry_id, "created", created.version)
    if document.proposal and _has_work(latest):
        return InquiryOutcome(document.inquiry_id, "draft_in_progress", latest.version)
    edited = workflow.edit(document.inquiry_id, latest.version, content, document.authorship)
    if isinstance(edited, Rejection):
        return InquiryOutcome(document.inquiry_id, "refused", latest.version, edited.code)
    return InquiryOutcome(document.inquiry_id, "updated", edited.version)


# --- course files ------------------------------------------------------------------------------------------------------------


def _latest_published(store: InquiryRepository, inquiry_id: str) -> InquiryVersion | None:
    published = [state for state in store.versions(inquiry_id) if state.status is Status.PUBLISHED]
    return published[-1] if published else None


def _build_course(document: CourseDocument, store: InquiryRepository) -> Course | str:
    """The course of a file, or the precise reason it is refused: `<course id>: <code> <first> <then>`."""
    course = Course(document.course_id)
    for index, inquiry_id in enumerate(document.inquiries):
        outcome = apply_course(course, AddInquiry(inquiry_id, index))
        if isinstance(outcome, Rejection):
            return f"{document.course_id}: {outcome.code} {inquiry_id}"
        course = outcome[0]
    declared = [(first, then) for then in document.inquiries for first in _declared(store, then) if first in document.inquiries]
    for first, then in (*document.prerequisites, *declared):
        outcome = apply_course(course, AddPrerequisite(first, then))
        if isinstance(outcome, Rejection):
            return f"{document.course_id}: {outcome.code} {first} {then}"
        course = outcome[0]
    return course


def _declared(store: InquiryRepository, inquiry_id: str) -> tuple[str, ...]:
    published = _latest_published(store, inquiry_id)
    return published.content.prerequisites if published is not None else ()


# --- the use case ------------------------------------------------------------------------------------------------------------


def import_documents(
    inquiries: Sequence[InquiryDocument],
    courses: Sequence[CourseDocument],
    *,
    store: InquiryRepository,
    workflow: InquiryWorkflow,
    course_store: CourseRepository,
    kb: KnowledgeBase | None = None,
) -> ImportReport:
    """Import inquiry files as drafts, then course files. A file that is refused does not stop the others."""
    outcomes: list[InquiryOutcome] = []
    notes: list[str] = []
    errors: list[str] = []
    for document in inquiries:
        content, note = complete_provenance(document.content, kb)
        if note is not None:
            notes.append(f"{document.inquiry_id}: {note}")
        outcome = _import_inquiry(document, content, store, workflow)
        outcomes.append(outcome)
        if outcome.status == "refused":
            errors.append(f"{document.inquiry_id}: {outcome.code}")
    saved: list[str] = []
    for course_document in courses:
        built = _build_course(course_document, store)
        if isinstance(built, str):
            errors.append(built)
            continue
        course_store.save(built)
        saved.append(built.course_id)
    return ImportReport(tuple(outcomes), tuple(saved), tuple(notes), tuple(errors))


# --- the drafting command ----------------------------------------------------------------------------------------------------


class DraftSink(Protocol):
    """Where a draft file is written (an adapter formats it): `write` returns the name of the file it wrote. A proposal is written beside an
    existing draft file under its own name and never over it."""

    def exists(self, name: str) -> bool: ...

    def write(self, inquiry_id: str, draft: InquiryDraft, proposal_of: str | None = None) -> str: ...


DraftStatus = Literal["written", "proposal_written", "unchanged", "excluded", "failed"]


@dataclass(frozen=True)
class DraftOutcome:
    document_id: str
    status: DraftStatus
    inquiry_id: str | None = None
    code: str | None = None  # the exclusion reason or the drafting failure
    file: str | None = None  # the name of the file written


@dataclass(frozen=True)
class DraftReport:
    outcomes: tuple[DraftOutcome, ...]

    def by_status(self, status: DraftStatus) -> tuple[DraftOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes if outcome.status == status)

    def exclusions(self) -> dict[str, int]:
        """How many documents each reason excluded."""
        counts: dict[str, int] = {}
        for outcome in self.by_status("excluded"):
            counts[str(outcome.code)] = counts.get(str(outcome.code), 0) + 1
        return counts


def inquiry_id_for(document: KbDocument, taken: set[str]) -> str:
    """The inquiry id derived from the file name: a slug of its stem; a collision takes the first eight hex digits of the hash of the
    document id as a suffix."""
    stem = document.name.rsplit(".", 1)[0] if "." in document.name else document.name
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")[:80] or "inquiry"
    return slug if slug not in taken else f"{slug}-{sha256_hex(document.document_id)[:8]}"


def _record(log: ImportLog, clock: Clock, document: KbDocument, content_hash: str | None, admission: Literal["admitted", "excluded"],
            reason: str | None, inquiry_id: str | None, prompt_version: str | None) -> None:
    log.record(ImportRecord(document.document_id, document.name, document.modified_at, content_hash, admission, reason, inquiry_id,
                            prompt_version, clock.now()))


def draft_essays(
    *,
    kb: KnowledgeBase,
    drafter: InquiryDrafter,
    sink: DraftSink,
    log: ImportLog,
    clock: Clock,
    document_id: str | None = None,
) -> DraftReport:
    """Admit the essays of the export, run the drafting step on each and write a draft file for a reviewer to edit. The same essay with the
    same prompt produces no new file; a changed essay writes a proposal beside the draft file and never over it. Nothing is stored as an
    inquiry: a draft file becomes a draft version only by `import_documents`."""
    outcomes: list[DraftOutcome] = []
    for document in kb.documents():
        if document_id is not None and document.document_id != document_id:
            continue
        decision, text = consider(kb, document)
        if isinstance(decision, Excluded):
            content_hash = text.content_hash if isinstance(text, KbText) else None
            _record(log, clock, document, content_hash, "excluded", decision.reason, None, None)
            outcomes.append(DraftOutcome(document.document_id, "excluded", None, decision.reason))
            continue
        assert isinstance(text, KbText)
        outcomes.append(_draft_one(document, text, drafter, sink, log, clock))
    return DraftReport(tuple(outcomes))


def _draft_one(document: KbDocument, text: KbText, drafter: InquiryDrafter, sink: DraftSink, log: ImportLog, clock: Clock) -> DraftOutcome:
    prompt_version = drafter.prompt_version
    records = [record for record in log.records() if record.inquiry_id is not None]
    mine = [record for record in records if record.document_id == document.document_id]
    if any(record.content_hash == text.content_hash and record.prompt_version == prompt_version for record in mine):
        return DraftOutcome(document.document_id, "unchanged", mine[-1].inquiry_id)
    inquiry_id = mine[-1].inquiry_id if mine and mine[-1].inquiry_id else inquiry_id_for(
        document, {record.inquiry_id for record in records if record.inquiry_id})
    assert inquiry_id is not None
    proposal = sink.exists(f"{inquiry_id}.yaml") or bool(mine)
    suffix = text.content_hash.removeprefix("sha256:")[:8]
    if proposal and sink.exists(f"{inquiry_id}.proposal-{suffix}.yaml"):
        return DraftOutcome(document.document_id, "unchanged", inquiry_id)
    drafted = drafter.draft(text)
    if isinstance(drafted, DraftingFailure):
        _record(log, clock, document, text.content_hash, "admitted", f"draft_failed:{drafted.reason}", None, prompt_version)
        return DraftOutcome(document.document_id, "failed", inquiry_id, drafted.reason)
    origin = Provenance(ORIGIN_SYSTEM, document.document_id, document.name, document.modified_at, text.content_hash)
    source = Source(IN_HOUSE, IN_HOUSE, origin)  # the importer sets the source and its provenance, never the model
    stamped = replace(drafted, content=replace(drafted.content, source=source))
    written = sink.write(inquiry_id, stamped, suffix if proposal else None)
    _record(log, clock, document, text.content_hash, "admitted", None, inquiry_id, prompt_version)
    return DraftOutcome(document.document_id, "proposal_written" if proposal else "written", inquiry_id, None, written)


# --- the drift check ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DriftEntry:
    inquiry_id: str
    version: int
    document_id: str
    kind: Literal["changed", "renamed", "missing", "unreadable"]


def drift(inquiries: InquiryRepository, kb: KnowledgeBase) -> list[DriftEntry]:
    """Compare the provenance of every published version with the essay as the export now holds it (FR-CUR-19, CUR-D38): changed (the body's
    hash differs), renamed (the file's name differs), missing (the export no longer lists it) or unreadable. Nothing is changed."""
    listed = {document.document_id: document for document in kb.documents()}
    found: list[DriftEntry] = []
    for state in inquiries.all_versions():
        origin = state.content.source.origin
        if state.status is not Status.PUBLISHED or origin is None:
            continue
        document = listed.get(origin.document_id)
        if document is None:
            found.append(DriftEntry(state.inquiry_id, state.version, origin.document_id, "missing"))
            continue
        if document.name != origin.name:
            found.append(DriftEntry(state.inquiry_id, state.version, origin.document_id, "renamed"))
        text = kb.read(origin.document_id)
        if isinstance(text, KbFailure):
            found.append(DriftEntry(state.inquiry_id, state.version, origin.document_id, "unreadable"))
        elif text.content_hash != origin.content_hash:
            found.append(DriftEntry(state.inquiry_id, state.version, origin.document_id, "changed"))
    return found
