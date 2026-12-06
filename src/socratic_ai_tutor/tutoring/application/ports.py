"""Ports of the tutoring application (specs/001-tutoring contracts/ports.md; constitution IV: every call that leaves the process
has a timeout and a typed failure).

The neighbours' own ports are imported from their `contracts` and used under their own names: `Guard`, `SafeResponseSource`,
`RevokedPolicies` and `FallbackVerdicts` of `005-safety`, `CurriculumPort` of `003-curriculum`, `ProgressPort` of `002`, `HeldOutPort` of
`008`, `LearnerProfiles` of `004-family`, which also publishes the learner gate (`LearnerGate` here, `ChildGate` there until the mechanical
rename, T136 of `004`) and `AudioGate`. This module holds what only this context asks for, each a small Protocol with a fake in
`tutoring/testing`:

* the event store as the committer uses it (`SessionStore`, `StoreTx`), with the rows' guarantees (A1, A2: append-only, an expected
  version, a unique `(session_id, cmd_id)`), and the session index the jobs read;
* the edges to the voice gateway (`SpeechOut`, `Acknowledger`): speech takes only a `SpeakableUtterance` (TUT-P1);
* `PermitSource` (the permit a model call carries), `InquirySource` (the published inquiries of a plan's sources and their materials)
  and `CheckpointThreads` (the one thing the retention job asks of the graph's checkpointer: its `delete_thread`, in the learner's scope).

**There is no `CheckpointStore`.** Since TUT-D39 the turn graph's execution cursor is LangGraph's checkpointer (`adapters/checkpointer.py`
builds it); the store is the source of truth and a checkpoint is validated against `CommitResult.version` (TUT-P2 S-P2.4).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from socratic_ai_tutor.curriculum.contracts import InquiryRef as PublishedRef
from socratic_ai_tutor.curriculum.contracts import Material, Phase, PublishedInquiry
from socratic_ai_tutor.family.contracts import AudioGate, ChildGate, GateRefusal, LearnerProfiles, Tx
from socratic_ai_tutor.safety.contracts import FallbackVerdicts, RevokedPolicies
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import LessonSession

from .speakable import SpeakableUtterance
from .stored import NewEvent, StoredEvent

LearnerGate = ChildGate
"""`004-family`'s learner gate under the name this context's spec uses (contracts/ports.md): `acquire_for_start`, `check_for_commit`,
`set_safety_block`, `release` and `token`, always inside the caller's transaction. The identifiers it takes are still named `child_id`
there; they are the learner's id (`004` T136 renames them)."""


class StoreConflict(Exception):
    """The stream moved since it was read, or the command id is already stored (A1, A2): decide again on fresh state."""


class StoreBusy(Exception):
    """A command could not be committed within the allowed attempts, because other writers kept getting in first."""


class StoreTx(Protocol):
    """One transaction of the event store: the session's rows, its index row and its outbox rows commit together or not at all. It is
    also the learner gate's `Tx`, so that the gate's lock and the commit share one transaction (FAM-D3)."""

    @property
    def tx(self) -> Tx: ...

    def load(self, session_id: str) -> tuple[StoredEvent, ...]:
        """The session's events in version order."""

    def append(self, session_id: str, learner_id: str, expected_version: int, events: Sequence[NewEvent]) -> tuple[StoredEvent, ...]:
        """Stores `events` at versions `expected_version + 1` on; `StoreConflict` when the stream is not at `expected_version` or a
        command id is already stored. Nothing is ever updated or deleted (A1)."""

    def set_index(self, session_id: str, learner_id: str, status: str, at: datetime, plan_id: str) -> None:
        """The session's row of the read model (status, time of the last event, and `plan_id`: the inquiry the plan starts with, as
        `<inquiry id>:<version>`) that the jobs scan."""

    def add_outbox(self, topic: str, payload: Mapping[str, Any]) -> None:
        """A row for the relay, written in this transaction (LRN-P1, SAF-P1)."""

    def commit(self) -> None: ...

    def rollback(self) -> None:
        """Ends the transaction without writing; harmless when it has ended."""


class SessionStore(Protocol):
    def begin(self, scope: LearnerScope) -> AbstractContextManager[StoreTx]:
        """A transaction in the learner's scope (row-level security reads it): committed when the block ends, rolled back when it raises
        or when `rollback()` was called inside."""

    def read(self, scope: LearnerScope, session_id: str) -> tuple[StoredEvent, ...]:
        """The session's events, read without a write."""


@dataclass(frozen=True)
class CommitResult:
    """What a command did. `events` are the events it produced, or, for a command id that was applied before, the events stored
    under it first (`adopted`: TUT-D3, first writer wins). A rejection is the domain's, a refusal the learner gate's; neither wrote
    anything. `version` is the store's version after the command (the number of events the session holds; as read, when nothing was
    written): what the graph records as `store_version` and validates a checkpoint by (TUT-P2 S-P2.4)."""

    events: tuple[StoredEvent, ...] = ()
    adopted: bool = False
    rejection: Rejection | None = None
    refusal: GateRefusal | None = None
    state: LessonSession | None = None  # the session after the command (or as it was, when nothing was written)
    version: int = 0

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
    """The read model the jobs scan across learners (a role that may read every learner's row: `009-platform` roles)."""

    def with_status(self, status: str, updated_before: datetime) -> tuple[IndexRow, ...]:
        """The sessions in `status` whose last event is older than `updated_before`, oldest first."""


class CheckpointThreads(Protocol):
    """What the retention job asks of the graph's checkpointer: a session's thread (`thread_id` is the session id) deleted, in its learner's
    scope (a thread is deleted by the learner it belongs to, the platform's leases being scoped by learner; the index row names the
    learner). `LeasedCheckpointer.delete_thread` of `adapters/checkpointer.py` has this shape; the application does not import the library.
    Deleting a thread that has no checkpoint is a no-op."""

    def delete_thread(self, thread_id: str, learner_id: str) -> None: ...


class SpeechOut(Protocol):
    """Speech takes only a committed utterance (TUT-P1); the voice gateway checks the text against the verdict's hash again (S-P1.2)."""

    def speak(self, utterance: SpeakableUtterance) -> None: ...


class Acknowledger(Protocol):
    def ack(self, utterance_id: str) -> None:
        """The response to `utterance_id` was committed or found applied: the gateway stops redelivering it (VOX-I2)."""


class PermitSource(Protocol):
    """The permit a model call carries: a token read under the learner gate's share lock, valid only inside the block (`004-family`
    FAM-P1, FAM-P2). `family.contracts.AudioGate` is its shape."""

    def for_learner(self, learner_id: str) -> AudioGate: ...


class InquirySource(Protocol):
    """The published inquiries at their pinned versions and their approved materials (`003-curriculum`'s `CurriculumPort.inquiries` and
    `retrieve`, which satisfy it as they are)."""

    def inquiries(self, refs: Sequence[PublishedRef]) -> list[PublishedInquiry]:
        """The inquiries at the versions the references pin; `UnknownInquiry` for a reference no version holds."""

    def retrieve(self, ref: PublishedRef, question_id: str, k: int, *, phase: Phase = "pre") -> list[Material]:
        """Approved materials of the pinned version attached to the question, at most `k`; for the phase `pre` those that do not state
        the claim, for `explain` the excerpts of the source as well (CUR-P1)."""


__all__ = [
    "Acknowledger",
    "AudioGate",
    "CheckpointThreads",
    "ChildGate",
    "CommitResult",
    "FallbackVerdicts",
    "GateRefusal",
    "IndexRow",
    "InquirySource",
    "LearnerGate",
    "LearnerProfiles",
    "NewEvent",
    "PermitSource",
    "RevokedPolicies",
    "SessionIndex",
    "SessionStore",
    "SpeakableUtterance",
    "SpeechOut",
    "StoreBusy",
    "StoreConflict",
    "StoreTx",
    "StoredEvent",
]
