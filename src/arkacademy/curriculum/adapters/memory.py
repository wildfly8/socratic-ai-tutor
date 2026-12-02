"""In-memory implementations of the application ports: the fakes the tests run on and the shape of the PostgreSQL adapter.

`InMemoryCatalog` behaves as the schema of CUR-D8 does: a published or retired version's content cannot be updated (the
trigger), the index rows are written only with the publication that makes a version published and in the same transaction
(`commit_publication`: the status and the rows, or neither), and the index query's predicate is the one of invariants.md S3:
plan id, version, content hash, step and `usage = teaching`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from ..application.ports import (
    ApprovalRef,
    FrozenVersionError,
    PreapprovalRefused,
    RetrievalLogEntry,
    VerdictRef,
)
from ..domain.content import Usage
from ..domain.course import Course
from ..domain.plan import IndexRow, PlanVersion, Status

FROZEN = (Status.PUBLISHED, Status.RETIRED)


class InMemoryCatalog:
    """Plan versions, the retrieval index and courses, in memory. `before_status_write` is a test hook that runs between
    the index rows and the status of a publication, to simulate a crash in the middle of the transaction."""

    def __init__(self, before_status_write: Callable[[], None] | None = None) -> None:
        self._versions: dict[tuple[str, int], PlanVersion] = {}
        self._rows: dict[tuple[str, int, str], tuple[IndexRow, ...]] = {}
        self._courses: dict[str, Course] = {}
        self._before_status_write = before_status_write

    # PlanRepository
    def get(self, plan_id: str, version: int) -> PlanVersion | None:
        return self._versions.get((plan_id, version))

    def versions(self, plan_id: str) -> list[PlanVersion]:
        return sorted((v for (pid, _), v in self._versions.items() if pid == plan_id), key=lambda v: v.version)

    def all_versions(self) -> list[PlanVersion]:
        return [self._versions[key] for key in sorted(self._versions)]

    def save(self, state: PlanVersion) -> None:
        existing = self._versions.get((state.plan_id, state.version))
        if existing is not None and existing.status in FROZEN and (
            state.content != existing.content or state.published_hash != existing.published_hash or state.status not in FROZEN
        ):
            raise FrozenVersionError("a published version's content cannot be updated")
        self._versions[(state.plan_id, state.version)] = state

    def commit_publication(self, state: PlanVersion, rows: Sequence[IndexRow]) -> None:
        saved_rows, saved_versions = dict(self._rows), dict(self._versions)
        try:
            self._rows[(state.plan_id, state.version, state.content_hash)] = tuple(rows)
            if self._before_status_write is not None:
                self._before_status_write()
            self._versions[(state.plan_id, state.version)] = state
        except BaseException:
            self._rows, self._versions = saved_rows, saved_versions
            raise

    # RetrievalIndex
    def query(self, plan_id: str, version: int, content_hash: str, step: int) -> list[IndexRow]:
        return [row for row in self._rows.get((plan_id, version, content_hash), ())
                if row.step == step and row.asset.usage is Usage.TEACHING]

    def rows_of(self, plan_id: str, version: int, content_hash: str) -> list[IndexRow]:
        return list(self._rows.get((plan_id, version, content_hash), ()))

    # CourseRepository
    def get_course(self, course_id: str) -> Course | None:
        return self._courses.get(course_id)

    def save_course(self, course: Course) -> None:
        self._courses[course.course_id] = course


class CourseStore:
    """The `CourseRepository` view of an `InMemoryCatalog` (the port's methods are `get` and `save`)."""

    def __init__(self, catalog: InMemoryCatalog) -> None:
        self._catalog = catalog

    def get(self, course_id: str) -> Course | None:
        return self._catalog.get_course(course_id)

    def save(self, course: Course) -> None:
        self._catalog.save_course(course)


class InMemoryEducators:
    """The registered educators and whether each reads Korean and English (CUR-Q3)."""

    def __init__(self, educators: dict[str, bool]) -> None:
        self._educators = dict(educators)

    def is_bilingual(self, educator_id: str) -> bool | None:
        return self._educators.get(educator_id)


class FakePreapproval:
    """A stand-in for `005-safety`'s pre-approval: a `Preapproved` verdict for the exact text, unless it is told to refuse."""

    def __init__(self, refuse: frozenset[str] = frozenset()) -> None:
        self._refuse = refuse
        self.asked: list[tuple[str, ApprovalRef]] = []
        self.templates: set[str] = set()  # the texts it was asked to pre-approve as templates (a slot in them)

    def preapprove(self, text: str, approval_ref: ApprovalRef, *, template: bool = False) -> VerdictRef | PreapprovalRefused:
        import hashlib

        self.asked.append((text, approval_ref))
        if template:
            self.templates.add(text)
        if text in self._refuse:
            return PreapprovalRefused("the output guard blocked this text")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return VerdictRef(f"verdict-{digest[:16]}", digest, "Preapproved")


class ListRetrievalLog:
    def __init__(self) -> None:
        self.entries: list[RetrievalLogEntry] = []

    def record(self, entry: RetrievalLogEntry) -> None:
        self.entries.append(entry)
