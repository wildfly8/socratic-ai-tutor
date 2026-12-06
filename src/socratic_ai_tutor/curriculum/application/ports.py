"""Ports of the curriculum's application layer (specs/003-curriculum plan.md): storage, the reviewers, the knowledge base, the drafting
step and `005-safety`.

The repositories hold inquiry versions, the retrieval index and courses. `ApprovalRef`, `Preapproved`, `PreapprovalRefused` and
`PreapprovalPort` are this context's side of `005-safety`'s `Preapproval` (specs/005-safety/contracts/guard-port.md): the composition root
adapts the real port to this one, so that nothing here imports another context. A verdict is trusted only if it is a `Preapproved` verdict
of the very text asked about (SAF-I1): a caller's flag is never enough.

`KnowledgeBase` and its values are the anti-corruption layer of contracts/knowledge-base-importer.md: the application sees an essay, a
provenance and a failure with a fixed reason, never the knowledge base's own structure. `InquiryDrafter` is the model's only entry
(CUR-D31): it returns a draft or a typed failure and has no path to approval.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from ..domain.content import DraftRef, Usage
from ..domain.course import Course
from ..domain.inquiry import IndexRow, InquiryContent, InquiryVersion, UnitAuthor


class FrozenVersionError(Exception):
    """A published or retired version's content may not be updated (invariants.md A1; the database trigger of CUR-D8)."""


class InquiryRepository(Protocol):
    def get(self, inquiry_id: str, version: int) -> InquiryVersion | None: ...

    def versions(self, inquiry_id: str) -> list[InquiryVersion]:
        """Every version of an inquiry, oldest first."""
        ...

    def all_versions(self) -> list[InquiryVersion]: ...

    def save(self, state: InquiryVersion) -> None:
        """Create or replace a version. Replacing a published or retired version may change its status and its evidence
        but never its content: that raises `FrozenVersionError`."""
        ...

    def commit_publication(self, state: InquiryVersion, rows: Sequence[IndexRow]) -> None:
        """In one transaction: the published status and the retrieval index rows, or neither (CUR-P1, S1)."""
        ...


class RetrievalIndex(Protocol):
    def query(self, inquiry_id: str, version: int, content_hash: str, question_id: str, usages: Sequence[Usage]) -> list[IndexRow]:
        """The rows attached to `question_id` of exactly this version with exactly this content hash, of the given usages (S3)."""
        ...

    def rows_of(self, inquiry_id: str, version: int, content_hash: str) -> list[IndexRow]:
        """Every row of a version, whatever the usage: for the audit of retrieval logs (SC-CUR-2)."""
        ...


class CourseRepository(Protocol):
    def get(self, course_id: str) -> Course | None: ...

    def save(self, course: Course) -> None: ...

    def all_courses(self) -> list[Course]: ...


class ReviewerDirectory(Protocol):
    """The people who may approve (CUR-D36): the owner and the delegates the owner names; configuration, not a table (CUR-Q16)."""

    def is_reviewer(self, reviewer_id: str) -> bool: ...


# --- 005-safety's pre-approval -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ApprovalRef:
    """What this context says it holds when it asks for a verdict: the approval and the hash of the text it was for."""

    approval_id: str
    text_hash: str


@dataclass(frozen=True)
class Preapproved:
    """`005-safety`'s `Preapproved` verdict: its id, and the SHA-256 of the exact text it judged."""

    verdict_id: str
    text_hash: str


@dataclass(frozen=True)
class PreapprovalRefused:
    reason: str


class PreapprovalPort(Protocol):
    def preapprove(self, text: str, approval_ref: ApprovalRef) -> Preapproved | PreapprovalRefused: ...


# --- retrieval log -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RetrievalLogEntry:
    """One retrieval: the pinned version, the question, the phase and the ids of the materials returned. Never the learner."""

    inquiry_id: str
    version: int
    content_hash: str
    question_id: str
    phase: Literal["pre", "explain"]
    material_ids: tuple[str, ...]


class RetrievalLog(Protocol):
    def record(self, entry: RetrievalLogEntry) -> None: ...


# --- the knowledge base (contracts/knowledge-base-importer.md §1) ------------------------------------------------------------


@dataclass(frozen=True)
class KbDocument:
    document_id: str  # the knowledge base's file id: opaque and stable
    name: str  # the file name
    modified_at: datetime  # UTC: the file's modified time
    folder: tuple[str, ...] = ()  # the folders above the file inside the export; empty for a top-level file


@dataclass(frozen=True)
class KbText:
    document: KbDocument
    body: str  # the markdown body: front matter removed, LF newlines, NFC
    content_hash: str  # "sha256:" and the SHA-256 of the body's UTF-8 bytes


KbReason = Literal["not_found", "unreadable", "no_provenance", "too_large"]


@dataclass(frozen=True)
class KbFailure:
    """A read that did not give a text. The reason is a fixed code and never quotes the file."""

    document_id: str
    reason: KbReason


class KnowledgeBase(Protocol):
    """Read-only: no write, delete or share. `documents()` lists everything the export holds, metadata only; a bad file never raises."""

    def documents(self) -> Sequence[KbDocument]: ...

    def read(self, document_id: str) -> KbText | KbFailure: ...


# --- the drafting step (contracts/knowledge-base-importer.md §5) -------------------------------------------------------------


@dataclass(frozen=True)
class InquiryDraft:
    """An inquiry content proposed from an essay, with the authorship of every unit (`ai-drafted` with the call's `DraftRef`)."""

    content: InquiryContent
    authorship: tuple[UnitAuthor, ...]
    draft_ref: DraftRef


DraftingReason = Literal["no_recording", "model_failure", "refused", "malformed", "too_long"]


@dataclass(frozen=True)
class DraftingFailure:
    reason: DraftingReason


class InquiryDrafter(Protocol):
    @property
    def prompt_version(self) -> str:
        """The version of the prompt template: an import record is keyed by it, so a new prompt drafts an essay again."""
        ...

    def draft(self, essay: KbText) -> InquiryDraft | DraftingFailure: ...


# --- import records (data-model §10) -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ImportRecord:
    """One per document the importer considered. It holds no essay text and no learner data."""

    document_id: str
    name: str
    modified_at: datetime
    content_hash: str | None  # None when the essay was not read (excluded before the read, or the read failed)
    admission: Literal["admitted", "excluded"]
    reason: str | None
    inquiry_id: str | None  # the inquiry a draft was made as
    prompt_version: str | None
    at: datetime


class ImportLog(Protocol):
    def record(self, record: ImportRecord) -> None: ...

    def records(self) -> list[ImportRecord]: ...
