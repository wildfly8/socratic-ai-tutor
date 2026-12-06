"""Ports of the progress context (specs/002-learner-progress plan.md): the unit of work around the database, the learner gate and
the learner's time zone. Protocols only, plus the small values that cross them; the implementations are adapters
(`adapters/memory.py`, `adapters/pg_progress.py`, and `adapters/family.py`, which makes `004-family`'s gate the `GateAccess` the
stores use; `application/intake.py` holds the one configured zone that serves until `004` publishes the learner's own).

The gate's types are `004-family`'s (`family.contracts`, since INTEGRATION 1, 2026-11-29): a `GateToken` says whether consent is
granted, with which scopes, at which epoch, and in which status when it is not (`consent_status`: `none`, `granted`, `revoked` or
`deleted`), and it is bound to the transaction that read it (FAM-P1 S2). The progress consumer asks the gate in its own transaction
and keeps no token; `drop_reason` is progress's reading of a token (why nothing may be applied, in the words `processed_events`
records). The concepts' labels are `003-curriculum`'s port (`curriculum.contracts.ConceptLabels`).
"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import tzinfo
from enum import Enum
from typing import Protocol

from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.progress.domain.progress import LearnerProgress

CORE_SCOPE = "core"
DELETED = "deleted"  # `GateToken.consent_status` of a deleted learner: absorbing (FAM-I1), and what a purge waits for (S4)

# why a token that is not granted lets nothing in, by `consent_status`; any other word, or none, is no consent (fail closed)
_DROP_REASONS = {"none": "no_consent", "revoked": "consent_revoked", DELETED: "consent_deleted"}


def drop_reason(token: GateToken) -> str | None:
    """Why nothing about this learner may be applied, or None when the consent is granted with the `core` scope."""
    if token.consent_granted:
        return None if CORE_SCOPE in token.scopes else "core_scope_missing"
    return _DROP_REASONS.get(token.consent_status, "no_consent")


class Handled(Enum):
    APPLIED = "applied"
    DUPLICATE = "duplicate"  # already applied: nothing changed
    CONFLICT = "conflict"  # the event id was applied with other content: the first record stands
    DROPPED = "dropped"  # nothing applied, for the recorded reason
    IGNORED = "ignored"  # a kind of event this context does not use


@dataclass(frozen=True)
class ProcessedRecord:
    """A `processed_events` row (SC-LRN-2): the event, how it was handled, and why when it was dropped.

    `learner_id` is none for a drop for lack of consent: nothing about a learner is written after consent ends (FAM-P1)."""

    event_id: str
    topic: str
    handled: Handled
    reason: str | None
    learner_id: str | None


class ReadOnlyTransaction(Exception):
    """A write was attempted in a read-only transaction."""


class ProgressTransaction(Protocol):
    """One database transaction on one learner's progress, with the learner gate's share lock held (a write transaction).

    Everything is committed together when the block ends normally and nothing is when it raises (A1, A2)."""

    token: GateToken

    async def load(self) -> LearnerProgress: ...

    async def save(self, progress: LearnerProgress) -> None: ...

    async def record_processed(self, record: ProcessedRecord) -> None:
        """One row per event id (a unique `event_id`): the latest outcome, except that an applied row is never replaced. So an
        event dropped while consent was not active and delivered again under a new consent ends up applied, and a duplicate
        leaves the applied row alone."""

    async def purge(self) -> None:
        """Delete the learner's evidence, state, reports and processed rows (FR-LRN-5)."""


class ProgressUnitOfWork(Protocol):
    def begin(self, learner_id: str, *, read_only: bool = False) -> AbstractAsyncContextManager[ProgressTransaction]:
        """A write transaction takes the gate's share lock (FAM-P1) and then this learner's row lock, so that two transactions
        of one learner never interleave (the assumption A4 of invariants.md). A read-only one reads one snapshot and takes
        neither."""


class ProgressStore(ProgressUnitOfWork, Protocol):
    async def learner_ids(self) -> list[str]: ...

    async def processed_records(self) -> list[ProcessedRecord]: ...


class LearnerZones(Protocol):
    """The time zone in which a learner's local day is counted: understanding needs two such days (LRN-D2, LRN-D9). `004` holds the
    zone the learner declared (FAM-D37) and must publish it to this consumer (LRN-Q4); until it does, one configured zone serves every
    learner (`intake.ConfiguredZone`, UTC by default)."""

    async def zone_of(self, learner_id: str) -> tzinfo: ...


class GateAccess(Protocol):
    """`004-family`'s learner gate as the stores use it: `family.contracts.LearnerGate.token` in a transaction of the gate's own,
    made asynchronous by `adapters/family.py`."""

    def share(self, learner_id: str) -> AbstractAsyncContextManager[GateToken]:
        """Hold the gate's share lock for the block and yield the token read under it: a revocation or deletion, which takes the
        exclusive lock, either commits before this block or waits for it (FAM-P1). The token is bound to the transaction that holds
        the lock and is not current after the block."""

    async def read(self, learner_id: str) -> GateToken:
        """The token read in a transaction that ends at once, so that no lock outlives the call: for reads, which serve nothing to a
        learner whose consent is not active, and write nothing."""
