"""In-memory implementations of the application ports: the fakes the tests run on and the shape of the PostgreSQL adapter.

`InMemoryCatalog` behaves as the schema of CUR-D8 does: a published or retired version's content cannot be updated (the trigger), the
index rows are written only with the publication that makes a version published and in the same transaction (`commit_publication`: the
status and the rows, or neither), and the index query's predicate is the one of invariants.md S3: inquiry id, version, content hash,
question and a usage the phase allows. The other classes are the reviewers' directory, a stand-in for `005-safety`'s pre-approval, the
retrieval log, the import log and an in-memory knowledge base.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from ..application.ports import (
    ApprovalRef,
    FrozenVersionError,
    ImportRecord,
    KbDocument,
    KbFailure,
    KbText,
    PreapprovalRefused,
    Preapproved,
    RetrievalLogEntry,
)
from ..domain.canonical import HASH_PREFIX, sha256_hex
from ..domain.content import Usage
from ..domain.course import Course
from ..domain.inquiry import FROZEN, IndexRow, InquiryVersion


class InMemoryCatalog:
    """Inquiry versions, the retrieval index and courses, in memory. `before_status_write` is a test hook that runs between the index rows
    and the status of a publication, to simulate a crash in the middle of the transaction."""

    def __init__(self, before_status_write: Callable[[], None] | None = None) -> None:
        self._versions: dict[tuple[str, int], InquiryVersion] = {}
        self._rows: dict[tuple[str, int, str], tuple[IndexRow, ...]] = {}
        self._courses: dict[str, Course] = {}
        self._before_status_write = before_status_write

    # InquiryRepository
    def get(self, inquiry_id: str, version: int) -> InquiryVersion | None:
        return self._versions.get((inquiry_id, version))

    def versions(self, inquiry_id: str) -> list[InquiryVersion]:
        return sorted((v for (iid, _), v in self._versions.items() if iid == inquiry_id), key=lambda v: v.version)

    def all_versions(self) -> list[InquiryVersion]:
        return [self._versions[key] for key in sorted(self._versions)]

    def save(self, state: InquiryVersion) -> None:
        existing = self._versions.get((state.inquiry_id, state.version))
        if existing is not None and existing.status in FROZEN and (
            state.content != existing.content or state.published_hash != existing.published_hash or state.status not in FROZEN
        ):
            raise FrozenVersionError("a published version's content cannot be updated")
        self._versions[(state.inquiry_id, state.version)] = state

    def commit_publication(self, state: InquiryVersion, rows: Sequence[IndexRow]) -> None:
        saved_rows, saved_versions = dict(self._rows), dict(self._versions)
        try:
            self._rows[(state.inquiry_id, state.version, state.content_hash)] = tuple(rows)
            if self._before_status_write is not None:
                self._before_status_write()
            self._versions[(state.inquiry_id, state.version)] = state
        except BaseException:
            self._rows, self._versions = saved_rows, saved_versions
            raise

    # RetrievalIndex
    def query(self, inquiry_id: str, version: int, content_hash: str, question_id: str, usages: Sequence[Usage]) -> list[IndexRow]:
        return [
            row for row in self._rows.get((inquiry_id, version, content_hash), ())
            if row.question_id == question_id and row.usage in usages
        ]

    def rows_of(self, inquiry_id: str, version: int, content_hash: str) -> list[IndexRow]:
        return list(self._rows.get((inquiry_id, version, content_hash), ()))

    # CourseRepository (`get` and `save` are the inquiry repository's names too: the course view is `CourseStore`)
    def get_course(self, course_id: str) -> Course | None:
        return self._courses.get(course_id)

    def save_course(self, course: Course) -> None:
        self._courses[course.course_id] = course

    def all_courses(self) -> list[Course]:
        return [self._courses[key] for key in sorted(self._courses)]


class CourseStore:
    """The `CourseRepository` view of an `InMemoryCatalog` (the port's methods are `get`, `save` and `all_courses`)."""

    def __init__(self, catalog: InMemoryCatalog) -> None:
        self._catalog = catalog

    def get(self, course_id: str) -> Course | None:
        return self._catalog.get_course(course_id)

    def save(self, course: Course) -> None:
        self._catalog.save_course(course)

    def all_courses(self) -> list[Course]:
        return self._catalog.all_courses()


class InMemoryReviewers:
    """The directory of the people who may approve (CUR-D36)."""

    def __init__(self, reviewers: Sequence[str] = ()) -> None:
        self._reviewers = frozenset(reviewers)

    def is_reviewer(self, reviewer_id: str) -> bool:
        return reviewer_id in self._reviewers


class FakePreapproval:
    """A stand-in for `005-safety`'s pre-approval: a `Preapproved` verdict for the exact text, unless it is told to refuse that text."""

    def __init__(self, refuse: frozenset[str] = frozenset()) -> None:
        self._refuse = refuse
        self.asked: list[tuple[str, ApprovalRef]] = []

    def preapprove(self, text: str, approval_ref: ApprovalRef) -> Preapproved | PreapprovalRefused:
        self.asked.append((text, approval_ref))
        if text in self._refuse:
            return PreapprovalRefused("the output guard blocked this text")
        digest = sha256_hex(text)
        return Preapproved(f"verdict-{digest[:16]}", digest)


class ListRetrievalLog:
    def __init__(self) -> None:
        self.entries: list[RetrievalLogEntry] = []

    def record(self, entry: RetrievalLogEntry) -> None:
        self.entries.append(entry)


class ListImportLog:
    def __init__(self) -> None:
        self._records: list[ImportRecord] = []

    def record(self, record: ImportRecord) -> None:
        self._records.append(record)

    def records(self) -> list[ImportRecord]:
        return list(self._records)


class InMemoryKnowledgeBase:
    """A knowledge base held in memory: documents with their bodies, and the failures a read may give (for the tests)."""

    def __init__(self) -> None:
        self._documents: dict[str, KbDocument] = {}
        self._bodies: dict[str, str] = {}
        self._failures: dict[str, KbFailure] = {}

    def add(self, document: KbDocument, body: str) -> None:
        self._documents[document.document_id] = document
        self._bodies[document.document_id] = body

    def add_failing(self, document: KbDocument, reason: str) -> None:
        self._documents[document.document_id] = document
        self._failures[document.document_id] = KbFailure(document.document_id, reason)  # type: ignore[arg-type]

    def documents(self) -> Sequence[KbDocument]:
        return list(self._documents.values())

    def read(self, document_id: str) -> KbText | KbFailure:
        if document_id in self._failures:
            return self._failures[document_id]
        document = self._documents.get(document_id)
        if document is None:
            return KbFailure(document_id, "not_found")
        body = self._bodies[document_id]
        return KbText(document, body, HASH_PREFIX + sha256_hex(body))


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    """A UTC time, for the fakes' documents."""
    return datetime(year, month, day, hour, minute, tzinfo=UTC)
