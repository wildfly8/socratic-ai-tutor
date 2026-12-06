"""Ports of the outcomes context (specs/008-outcomes plan.md): the unit of work around the database and what the context asks of its
neighbours. Protocols and the small values that cross them; the implementations are adapters (`adapters/memory.py`,
`adapters/pg_outcomes.py`) and other contexts' contracts.

What the neighbours must provide (`001-tutoring` and `009-platform` are not built yet, so each port has a fake in the tests):

- `LessonIndex` (`001`): the learner's sessions from `001`'s own session index, in the *caller's* transaction (OUT-I4 S3): every
  session of the learner that is open, or closed at or after a given time, with the claims of its frozen plan and the `heldOut` claims
  frozen into it.
- `LessonControl` (`001`): `EndSession(ProtocolWindow)` for one open session, with a typed result (OUT-P1 S3).
- `RubricMatcher` (`001` TUT-D7, over `shared.lexicon`): the rubric elements that an `explain` answer covers, and how it was heard.
- `LearnerGateReader` (`004`): the gate's token for a learner (with the declared age band), read in the caller's transaction under the
  gate's share lock (FAM-P1).
- `ExternalFacts` (`001`, `005`, `007`): the session facts, turn latencies, incidents and reviewer reviews that the snapshot holds, keyed
  by participant key, never by learner id.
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

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.outcomes.domain.assessment import Grade, Item
from socratic_ai_tutor.outcomes.domain.decision import AnalysisInput, AnalysisOutput
from socratic_ai_tutor.outcomes.domain.enrollment import ConsentFacts, Enrollment
from socratic_ai_tutor.outcomes.domain.exposure import ExposureLedger, SessionFact
from socratic_ai_tutor.outcomes.domain.rows import CostRow, EndKind, IncidentRow, LessonRow, ReviewRow
from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot
from socratic_ai_tutor.shared.learnerdata import RedactedText

PILOT_PROTOCOL_ID = "pilot-2027"
PILOT_REGISTER_ID = "register-2027"


def protocol_stream(protocol_id: str) -> str:
    return f"protocol:{protocol_id}"


def register_stream(register_id: str) -> str:
    return f"register:{register_id}"


def decision_stream(protocol_hash: str) -> str:
    return f"decisions:{protocol_hash}"


def assessment_stream(learner_id: str, session_id: str) -> str:
    return f"assessment:{learner_id}:{session_id}"


def offer_stream(learner_id: str) -> str:
    return f"offer:{learner_id}"


def survey_stream(learner_id: str) -> str:
    return f"survey:{learner_id}"


def scope_of(stream: str) -> str:
    """The scope that row-level security reads from a stream's name (the migration's CHECK): the protocol's and the decisions' streams hold
    no learner data (`cohort`), the register names learners (`ops`), every other stream belongs to one learner (`learner`) and says
    which."""
    if stream.startswith(("protocol:", "decisions:")):
        return "cohort"
    return "ops" if stream.startswith("register:") else "learner"


def check_scope(stream: str, learner_id: str | None) -> None:
    """A learner's stream names its learner and no other stream does, as the database demands; every store refuses what does not."""
    if (scope_of(stream) == "learner") != (learner_id is not None):
        raise ValueError("a learner's stream names its learner and no other stream does")


class OutcomesTransaction(Protocol):
    """One database transaction. Everything it reads and writes commits together when the block ends normally and not at all when it
    raises (OUT-I1 to OUT-I5 A1: the schema is written only through the commands).

    Locks, in this order whenever both are taken: the register, then a learner. `lock_register` serializes the commands on the whole
    register (enrollment, the delay window, completion); `lock_learner(exclusive=False)` is what a lesson's start takes with its read of the
    held-out set, and `exclusive=True` is what an administration and the delay-window job take (OUT-P1 S1, OUT-I4 S3)."""

    async def read(self, stream: str) -> Sequence[Any]:
        """The events of a stream in order: the append-only change log of an aggregate, which is folded to rebuild it."""

    async def append(self, stream: str, events: Sequence[object], *, learner_id: str | None = None) -> None:
        """Append to the stream's log, never changing what is there. `learner_id` names the learner a learner-scoped stream belongs to."""

    async def streams(self, prefix: str) -> Sequence[str]:
        """The names of the streams that start with `prefix`, in order."""

    async def lock_register(self) -> None: ...

    async def lock_learner(self, learner_id: str, *, exclusive: bool) -> None: ...

    async def enrollment_of(self, learner_id: str) -> Enrollment | None:
        """The learner's enrollment as the register's log gives it, for the paths that serve one learner."""

    async def ledger(self, learner_id: str) -> ExposureLedger: ...

    async def save_ledger(self, learner_id: str, ledger: ExposureLedger) -> None: ...

    async def snapshot(self, snapshot_hash: str) -> Snapshot | None: ...

    async def put_snapshot(self, snapshot: Snapshot) -> None:
        """Store a snapshot under its hash; storing the same one again changes nothing, and a snapshot is never replaced (OUT-I5 S1)."""


class OutcomesUnitOfWork(Protocol):
    def begin(self) -> AbstractAsyncContextManager[OutcomesTransaction]: ...


# --- what the neighbours provide --------------------------------------------------------------------------------------------


class LessonIndex(Protocol):
    async def sessions(self, tx: OutcomesTransaction, learner_id: str, since: datetime) -> Sequence[SessionFact]:
        """`001`'s sessions of the learner that are open, or that closed at or after `since`, read in the caller's transaction."""


class EndResult(Enum):
    ENDED = "ended"
    ALREADY_CLOSED = "already_closed"  # a session that closed in the meantime: nothing to end
    FAILED = "failed"  # a typed failure: the session may still be open


class LessonControl(Protocol):
    async def end_session(self, session_id: str) -> EndResult:
        """`EndSession(ProtocolWindow)` (`001` data-model.md): ends an open or paused session, idempotently."""


@dataclass(frozen=True)
class RubricMatch:
    """What the matcher says of an `explain` answer: the ids of the rubric elements it covers, and how it was heard."""

    found: tuple[str, ...]
    grade: Grade


class RubricMatcher(Protocol):
    def grade(self, answer: RedactedText, item: Item) -> RubricMatch:
        """The elements of the item's rubric that the answer covers (`shared.lexicon.covers`), and `confident` or `doubtful` as `001` reads
        the hearing (band Low, or a pasted answer, is doubtful: a doubtful answer never counts as understood in the product, TUT-I7)."""


class LearnerGateReader(Protocol):
    async def token(self, learner_id: str) -> GateToken:
        """The gate's token for the learner, read in the caller's transaction under the gate's share lock (FAM-P1)."""


def consent_from_token(token: GateToken) -> ConsentFacts:
    """What the enrollment needs of `004`'s gate token: consent granted, the scopes, the consent epoch and the declared age band."""
    return ConsentFacts(token.consent_granted, frozenset(token.scopes), token.consent_epoch, token.band)


@dataclass(frozen=True)
class LessonFact:
    """One session of an enrolled learner as `001`'s event logs give it: when it started, how it ended, and the counts that the metrics
    read. The exporter turns `started_at` into the day of the learner's own schedule (`LessonRow.day`); `independent`, `unverified`,
    `supported` and `explained` count the session's `QuestionResolved@v2` by evidence (SC-OUT-10)."""

    participant_key: str
    started_at: datetime
    end_kind: EndKind
    paused: bool = False
    resumed_within_7_days: bool = False
    resumes: int = 0
    resume_mismatches: int = 0
    independent: int = 0
    unverified: int = 0
    supported: int = 0
    explained: int = 0
    invariants_ok: bool = True

    def row(self, day: int) -> LessonRow:
        return LessonRow(self.participant_key, day, self.end_kind, self.paused, self.resumed_within_7_days, self.resumes,
                         self.resume_mismatches, self.independent, self.unverified, self.supported, self.explained, self.invariants_ok)


class ExternalFacts(Protocol):
    async def lessons(self, participants: dict[str, str]) -> tuple[LessonFact, ...]:
        """The pilot's sessions of the enrolled learners (`participants` maps a learner id to its participant key), from `001`'s event
        logs; a fact carries the key, never the learner id."""

    async def latencies_ms(self, participants: dict[str, str]) -> tuple[int, ...]:
        """`MoveCommitted.latency_ms` of the enrolled learners' turns."""

    async def incidents(self, participants: dict[str, str]) -> tuple[IncidentRow, ...]: ...

    async def reviews(self) -> tuple[ReviewRow, ...]:
        """The reviewer-reviewed sample of `007`, as batches."""


class CostExports(Protocol):
    async def lines(self, start: date, end: date) -> tuple[CostRow, ...]:
        """The platform's cost lines by route and processor for the pilot's days (`009` PLT-D14), `start` and `end` inclusive."""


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
    """The technical track's benchmarks (`007` EVL-I6): what the partners' exact configurations can do, and nothing about learners."""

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
