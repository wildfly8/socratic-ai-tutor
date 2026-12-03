"""Ports of the tutoring application (specs/001-tutoring contracts/ports.md; constitution IV: every call that leaves the process
has a timeout and a typed failure).

The neighbours' own ports are imported from their `contracts` (`ChildGate`, `Guard`, `CurriculumPort`, `ProgressPort`,
`EscalationRecording`, `ModelPort`/`SyncModelPort`, `HeldOutPort`); this module holds what only this context asks for:

* the event store as the committer uses it (`SessionStore`, `StoreTx`), with the rows' guarantees (A1, A2: append-only, an expected
  version, a unique `(session_id, cmd_id)`), the checkpoint store (an execution cursor and a cache, TUT-D2, TUT-D14) and the session
  index the jobs read;
* the edges to the voice gateway (`SpeechOut`, `Acknowledger`): speech takes only a `SpeakableUtterance` (TUT-P1);
* what the turn graph needs from outside and the contracts do not publish yet (the permit a model call carries, the guard policies
  that were revoked, the published items, a verdict for a curriculum fallback), each a small Protocol with a fake in the tests.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from socratic_ai_tutor.curriculum.contracts import PublishedItem
from socratic_ai_tutor.family.contracts import AudioGate, GateRefusal, Tx
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import LessonSession, ObjectiveId, VerdictRef

from .speakable import SpeakableUtterance
from .stored import NewEvent, StoredEvent


class StoreConflict(Exception):
    """The stream moved since it was read, or the command id is already stored (A1, A2): decide again on fresh state."""


class StoreBusy(Exception):
    """A command could not be committed within the allowed attempts, because other writers kept getting in first."""


class StoreTx(Protocol):
    """One transaction of the event store: the session's rows, its index row and its outbox rows commit together or not at all. It is
    also the child gate's `Tx`, so that the gate's lock and the commit share one transaction (FAM-D3)."""

    @property
    def tx(self) -> Tx: ...

    def load(self, session_id: str) -> tuple[StoredEvent, ...]:
        """The session's events in version order."""

    def append(self, session_id: str, learner_id: str, expected_version: int, events: Sequence[NewEvent]) -> tuple[StoredEvent, ...]:
        """Stores `events` at versions `expected_version + 1` on; `StoreConflict` when the stream is not at `expected_version` or a
        command id is already stored. Nothing is ever updated or deleted (A1)."""

    def set_index(self, session_id: str, learner_id: str, status: str, at: datetime, plan_id: str) -> None:
        """The session's row of the read model (status, time of the last event, the plan it is on) that the jobs and the assembler read."""

    def add_outbox(self, topic: str, payload: Mapping[str, Any]) -> None:
        """A row for the relay, written in this transaction (LRN-P1, SAF-P1)."""

    def commit(self) -> None: ...

    def rollback(self) -> None:
        """Ends the transaction without writing; harmless when it has ended."""


class SessionStore(Protocol):
    def begin(self, scope: LearnerScope) -> AbstractContextManager[StoreTx]:
        """A transaction in the child's scope (row-level security reads it): committed when the block ends, rolled back when it raises
        or when `rollback()` was called inside."""

    def read(self, scope: LearnerScope, session_id: str) -> tuple[StoredEvent, ...]:
        """The session's events, read without a write."""

    def completed_plans(self, scope: LearnerScope) -> frozenset[str]:
        """The ids of the plans the child's lessons completed (`CurriculumPort.next_plan` takes them: 001 knows what it closed)."""


@dataclass(frozen=True)
class CommitResult:
    """What a command did. `events` are the events it produced, or, for a command id that was applied before, the events stored
    under it first (`adopted`: TUT-D3, first writer wins). A rejection is the domain's, a refusal the child gate's; neither wrote
    anything."""

    events: tuple[StoredEvent, ...] = ()
    adopted: bool = False
    rejection: Rejection | None = None
    refusal: GateRefusal | None = None
    state: LessonSession | None = None  # the session after the command (or as it was, when nothing was written)

    @property
    def ok(self) -> bool:
        return self.rejection is None and self.refusal is None


@dataclass(frozen=True)
class IndexRow:
    session_id: str
    learner_id: str
    status: str
    updated_at: datetime
    plan_id: str


class SessionIndex(Protocol):
    """The read model the jobs scan across children (a role that may read every child's row: `009-platform` roles)."""

    def with_status(self, status: str, updated_before: datetime) -> tuple[IndexRow, ...]:
        """The sessions in `status` whose last event is older than `updated_before`, oldest first."""


class CheckpointStore(Protocol):
    """The execution cursor of a session: a JSON object per session, replaced as a whole. A cache: the event store is the truth."""

    def load(self, scope: LearnerScope, session_id: str) -> dict[str, Any] | None: ...

    def save(self, scope: LearnerScope, session_id: str, state: Mapping[str, Any]) -> None: ...

    def delete(self, scope: LearnerScope, session_id: str) -> bool:
        """True when there was a checkpoint to delete (TUT-D14)."""


class SpeechOut(Protocol):
    """Speech takes only a committed utterance (TUT-P1); the voice gateway checks the text against the verdict's hash again (S-P1.2)."""

    def speak(self, utterance: SpeakableUtterance) -> None: ...


class Acknowledger(Protocol):
    def ack(self, utterance_id: str) -> None:
        """The response to `utterance_id` was committed or found applied: the gateway stops redelivering it (VOX-I2)."""


class PermitSource(Protocol):
    """The permit a model call carries: a token read under the child gate's share lock, valid only inside the block (`004-family`
    FAM-P1, FAM-P2). `family.contracts.AudioGate` is its shape."""

    def for_child(self, child_id: str) -> AudioGate: ...


class RevokedPolicies(Protocol):
    def revoked(self) -> frozenset[str]:
        """The guard policy versions `005-safety` has revoked, as of now."""


class NoRevocations:
    def revoked(self) -> frozenset[str]:
        return frozenset()


class ItemSource(Protocol):
    def items(self, objectives: Sequence[ObjectiveId]) -> Mapping[ObjectiveId, PublishedItem]:
        """The published items of a plan's objectives at their pinned versions (immutable: CUR-I3); one that is not published is left
        out, not an error."""


class FallbackVerdicts(Protocol):
    def verdict_for(self, verdict_ref: str, text: str) -> VerdictRef | None:
        """The pre-approved verdict that a curriculum fallback's reference names, bound to `text`; none when it is not one."""


__all__ = [
    "Acknowledger", "CheckpointStore", "CommitResult", "FallbackVerdicts", "IndexRow", "ItemSource", "NewEvent", "NoRevocations",
    "PermitSource", "RevokedPolicies", "SessionIndex", "SessionStore", "SpeakableUtterance", "SpeechOut",
    "StoreBusy", "StoreConflict", "StoreTx", "StoredEvent",
]
