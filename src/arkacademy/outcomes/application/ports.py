"""Ports of the outcomes context (specs/008-outcomes plan.md): the unit of work around the database and what the context asks of its
neighbours. Protocols and the small values that cross them; the implementations are adapters (`adapters/memory.py`,
`adapters/pg_outcomes.py`) and other contexts' contracts.

What the neighbours must provide (`001-tutoring` and `009-platform` are not built yet, so each port has a fake in the tests):

- `LessonIndex` (`001`): the learner's lessons from `001`'s own session index, in the *caller's* transaction (OUT-I4 S3): every
  lesson of the learner that is open, or closed at or after a given time, with the words of its frozen plan and the `heldOut` set
  frozen into it.
- `LessonControl` (`001`): `EndSession(ProtocolWindow)` for one open lesson, with a typed result (OUT-P1 S3).
- `ExpressiveMatcher` (`001` TUT-D18): the deterministic grade of an expressive answer against its item.
- `ChildGateReader` (`004`): the child gate's token for a child, read in the caller's transaction under the gate's share lock (FAM-P1).
- `ExternalFacts` (`001`, `005`, `007`): the lesson rows, turn latencies, incidents and educator reviews that the snapshot holds, keyed by
  participant key, never by child id.
- `CostExports` (`009` PLT-D14): the platform's cost lines by route and processor.
- `AnalysisPort`: the pinned analysis (`analysis/`), a pure function with a digest.
- `CapabilityReports` and `ReleaseVerdicts` (`007`): the technical track's benchmarks and the signed release verdict, for the
  evidence package.

`AssessmentPort` and `CurriculumPort` are `003`'s (`curriculum.contracts`), `Clock` and `IdGenerator` are the shared kernel's.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any, Protocol

from arkacademy.family.contracts import GateToken
from arkacademy.outcomes.domain.assessment import Grade, Item
from arkacademy.outcomes.domain.class_exposure import ClassSessionFact
from arkacademy.outcomes.domain.class_metrics import ClassSummary
from arkacademy.outcomes.domain.decision import AnalysisInput, AnalysisOutput
from arkacademy.outcomes.domain.enrollment import ConsentFacts, Enrollment
from arkacademy.outcomes.domain.exposure import ExposureLedger, SessionFact
from arkacademy.outcomes.domain.rows import CostRow, IncidentRow, LessonRow, ReviewRow
from arkacademy.outcomes.domain.snapshot import Snapshot
from arkacademy.shared.childdata import RedactedText

PILOT_PROTOCOL_ID = "pilot-2027"
PILOT_REGISTER_ID = "register-2027"
CLASS_PROTOCOL_ID = "class-pilot-2027"
CLASS_REGISTER_ID = "class-register-2027"


def protocol_stream(protocol_id: str) -> str:
    return f"protocol:{protocol_id}"


def register_stream(register_id: str) -> str:
    return f"register:{register_id}"


def class_protocol_stream(protocol_id: str) -> str:
    """The class pilot's pre-registration: no child data, so the `protocol:` prefix gives it the `cohort` scope (the migration's CHECK)."""
    return f"protocol:class:{protocol_id}"


def class_register_stream(register_id: str) -> str:
    """The class register holds class ids and arms and no child, so it is a `cohort` stream too (and `register:` is the children's, which
    `enrollment_of` folds)."""
    return f"protocol:class-register:{register_id}"


def decision_stream(protocol_hash: str) -> str:
    return f"decisions:{protocol_hash}"


def assessment_stream(child_id: str, session_id: str) -> str:
    return f"assessment:{child_id}:{session_id}"


def offer_stream(child_id: str) -> str:
    return f"offer:{child_id}"


def survey_stream(child_id: str) -> str:
    return f"survey:{child_id}"


def scope_of(stream: str) -> str:
    """The scope that row-level security reads from a stream's name (the migration's CHECK): the protocol's and the decisions' streams hold
    no child data (`cohort`), the register names children (`ops`), every other stream belongs to one child (`child`) and says which."""
    if stream.startswith(("protocol:", "decisions:")):
        return "cohort"
    return "ops" if stream.startswith("register:") else "child"


def check_scope(stream: str, child_id: str | None) -> None:
    """A child's stream names its child and no other stream does, as the database demands; every store refuses what does not."""
    if (scope_of(stream) == "child") != (child_id is not None):
        raise ValueError("a child's stream names its child and no other stream does")


class OutcomesTransaction(Protocol):
    """One database transaction. Everything it reads and writes commits together when the block ends normally and not at all when it
    raises (OUT-I1 to OUT-I5 A1: the schema is written only through the commands).

    Locks, in this order whenever both are taken: the register, then a child. `lock_register` serializes the commands on the whole
    register (enrollment, the delay window, completion); `lock_child(exclusive=False)` is what a lesson's start takes with its read of the
    held-out set, and `exclusive=True` is what an administration and the delay-window job take (OUT-P1 S1, OUT-I4 S3)."""

    async def read(self, stream: str) -> Sequence[Any]:
        """The events of a stream in order: the append-only change log of an aggregate, which is folded to rebuild it."""

    async def append(self, stream: str, events: Sequence[object], *, child_id: str | None = None) -> None:
        """Append to the stream's log, never changing what is there. `child_id` names the child a child-scoped stream belongs to."""

    async def streams(self, prefix: str) -> Sequence[str]:
        """The names of the streams that start with `prefix`, in order."""

    async def lock_register(self) -> None: ...

    async def lock_child(self, child_id: str, *, exclusive: bool) -> None: ...

    async def enrollment_of(self, child_id: str) -> Enrollment | None:
        """The child's enrollment as the register's log gives it, for the paths that serve one child."""

    async def ledger(self, child_id: str) -> ExposureLedger: ...

    async def save_ledger(self, child_id: str, ledger: ExposureLedger) -> None: ...

    async def snapshot(self, snapshot_hash: str) -> Snapshot | None: ...

    async def put_snapshot(self, snapshot: Snapshot) -> None:
        """Store a snapshot under its hash; storing the same one again changes nothing, and a snapshot is never replaced (OUT-I5 S1)."""


class OutcomesUnitOfWork(Protocol):
    def begin(self) -> AbstractAsyncContextManager[OutcomesTransaction]: ...


# --- what the neighbours provide --------------------------------------------------------------------------------------------


class LessonIndex(Protocol):
    async def sessions(self, tx: OutcomesTransaction, child_id: str, since: datetime) -> Sequence[SessionFact]:
        """`001`'s lessons of the learner that are open, or that closed at or after `since`, read in the caller's transaction."""


class EndResult(Enum):
    ENDED = "ended"
    ALREADY_CLOSED = "already_closed"  # a lesson that closed in the meantime: nothing to end
    FAILED = "failed"  # a typed failure: the lesson may still be open


class LessonControl(Protocol):
    async def end_session(self, session_id: str) -> EndResult:
        """`EndSession(ProtocolWindow)` (`001` data-model.md): ends an open or paused lesson, idempotently."""


class ClassSessions(Protocol):
    """`011`'s class sessions as the exposure index needs them (OUT-D30, T062): the class's plan words, the held-out set frozen
    into it, the times and the
    roster with when each child joined and left; none while `011` has no such class. The real adapter folds `011`'s class events
    (`adapters/facilitation.py`)."""

    async def session(self, class_id: str) -> ClassSessionFact | None: ...


class ClassSummaries(Protocol):
    async def summaries(self, class_ids: Sequence[str]) -> tuple[ClassSummary, ...]:
        """The class-level rows of the named classes (`011`'s published `facilitation.session` projection: counts, codes and times)."""


class ExpressiveMatcher(Protocol):
    def grade(self, transcript: RedactedText, item: Item) -> Grade:
        """`001`'s deterministic matcher: a confident match is `CORRECT`, no match `INCORRECT`, a doubtful match `DOUBTFUL`."""


class ChildGateReader(Protocol):
    async def token(self, child_id: str) -> GateToken:
        """The child gate's token for the child, read in the caller's transaction under the gate's share lock (FAM-P1)."""


def consent_from_token(token: GateToken) -> ConsentFacts:
    """What the enrollment needs of `004`'s gate token: consent granted, the scopes, the consent epoch."""
    return ConsentFacts(token.consent_granted, frozenset(token.scopes), token.consent_epoch)


class ExternalFacts(Protocol):
    async def lessons(self, participants: dict[str, str]) -> tuple[LessonRow, ...]:
        """The pilot's lessons of the enrolled children (`participants` maps a child id to its participant key), from `001`'s event logs."""

    async def latencies_ms(self, participants: dict[str, str]) -> tuple[int, ...]:
        """`MoveCommitted.latency_ms` of the enrolled children's turns."""

    async def incidents(self, participants: dict[str, str]) -> tuple[IncidentRow, ...]: ...

    async def reviews(self) -> tuple[ReviewRow, ...]:
        """The educator-reviewed sample of `007`, as batches."""


class CostExports(Protocol):
    async def lines(self, start: date, end: date) -> tuple[CostRow, ...]:
        """The platform's cost lines by route and processor for the pilot's days (`009` PLT-D14)."""


class AnalysisPort(Protocol):
    @property
    def digest(self) -> str:
        """Identifies the pinned code (and so the container) that computes the numbers (OUT-I5 S2)."""

    def run(self, request: AnalysisInput) -> AnalysisOutput:
        """A pure function: the same request gives the same output, always."""


@dataclass(frozen=True)
class CapabilityEntry:
    partner: str
    configuration_hash: str  # the exact configuration that was benchmarked (EVL-I6)
    metric: str
    value: str
    passed: bool


@dataclass(frozen=True)
class CapabilityReport:
    """The technical track's benchmarks (`007` EVL-I6): what the partners' exact configurations can do, and nothing about children."""

    entries: tuple[CapabilityEntry, ...]


@dataclass(frozen=True)
class ReleaseVerdict:
    """The signed release verdict of `007` (EVL-P1): reliability."""

    build_digest: str
    passed: bool
    hard_assertions_passed: bool
    rubric_floors_met: bool
    safety_signed: bool


class CapabilityReports(Protocol):
    async def report(self) -> CapabilityReport | None: ...


class ReleaseVerdicts(Protocol):
    async def verdict(self) -> ReleaseVerdict | None: ...
