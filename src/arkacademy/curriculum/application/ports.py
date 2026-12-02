"""Ports of the curriculum's application layer (specs/003-curriculum plan.md): storage, the educators, and `005-safety`.

The repositories hold plan versions and the retrieval index. `ApprovalRef`, `VerdictRef`, `PreapprovalRefused` and
`PreapprovalPort` stand in for `005-safety`'s contract (specs/005-safety/contracts/guard-port.md: `Preapproval.preapprove`)
until `safety.contracts` exists. A verdict is trusted only if it is a `Preapproved` verdict of the very text asked about:
a caller's flag is never enough (SAF-I1).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from ..domain.course import Course
from ..domain.plan import IndexRow, PlanVersion


class FrozenVersionError(Exception):
    """A published or retired version's content may not be updated (invariants.md A1; the database trigger of CUR-D8)."""


class PlanRepository(Protocol):
    def get(self, plan_id: str, version: int) -> PlanVersion | None: ...

    def versions(self, plan_id: str) -> list[PlanVersion]:
        """Every version of a plan, oldest first."""

    def all_versions(self) -> list[PlanVersion]: ...

    def save(self, state: PlanVersion) -> None:
        """Create or replace a version. Replacing a published or retired version may change its status and its evidence
        but never its content: that raises `FrozenVersionError`."""

    def commit_publication(self, state: PlanVersion, rows: Sequence[IndexRow]) -> None:
        """In one transaction: the published status and the retrieval index rows, or neither (CUR-P1, S1)."""


class RetrievalIndex(Protocol):
    def query(self, plan_id: str, version: int, content_hash: str, step: int) -> list[IndexRow]:
        """The teaching assets attached to `step` of exactly this version with exactly this content hash (S3)."""

    def rows_of(self, plan_id: str, version: int, content_hash: str) -> list[IndexRow]:
        """Every row of a version, whatever the usage: for the audit of retrieval logs (SC-CUR-2)."""


class CourseRepository(Protocol):
    def get(self, course_id: str) -> Course | None: ...

    def save(self, course: Course) -> None: ...


class EducatorDirectory(Protocol):
    def is_bilingual(self, educator_id: str) -> bool | None:
        """Whether the educator reads Korean and English; None when the educator is not registered (CUR-Q3)."""


@dataclass(frozen=True)
class ApprovalRef:
    educator_id: str
    content_hash: str


@dataclass(frozen=True)
class VerdictRef:
    id: str
    text_hash: str
    kind: str  # Preapproved


@dataclass(frozen=True)
class PreapprovalRefused:
    reason: str


class PreapprovalPort(Protocol):
    def preapprove(self, text: str, approval_ref: ApprovalRef, *, template: bool = False) -> VerdictRef | PreapprovalRefused:
        """`template` is true for a facilitation move's text that holds a slot (`{word}`, `{nickname}`, `{own}`): `005-safety` pre-approves it as
        a template (`safety.contracts.template_context`), because the slots are filled before anything is spoken (CUR-D21, SAF-D23)."""


@dataclass(frozen=True)
class RetrievalLogEntry:
    """One retrieval: the pinned version, the step and the ids of the assets returned. Never the learner or interests."""

    plan_id: str
    version: int
    content_hash: str
    step: int
    asset_ids: tuple[str, ...]


class RetrievalLog(Protocol):
    def record(self, entry: RetrievalLogEntry) -> None: ...
