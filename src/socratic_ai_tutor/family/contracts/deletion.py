"""The deletion manifest: which schemas hold a learner's data, and what a context's purge target asks of the gate (specs/004-family
FR-FAM-7, FAM-D10, FAM-D33; Constitution I).

`LEARNER_DATA_SCHEMAS` is the expected set: the name under which every context that keeps a learner's data (or a class that names a learner)
registers its `PurgeTarget`. A deletion job (`family.application.purge.PurgeService`) finishes only when each of these has a registered
target that succeeded: a schema that holds learner data and has no target is a deletion that cannot complete, never one that completes
without it (fail closed). Adding a schema with a learner column (or a class store that names learners) means adding its name here in the
same change; `tests/integration/cross/test_deletion_manifest.py` reads the PostgreSQL catalog and fails when a schema with a learner or a
class column is not listed, and when a listed one has neither a target nor a declared pending reason.

Names are manifest keys, not always PostgreSQL schemas: `audio` is the voice context's object store of retained recordings, `vision`
holds nothing but memory (VIS-I2) and its target proves it.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol

from .gate import LearnerGate, Tx

DELETED = "deleted"  # `GateToken.consent_status` of a deleted learner: absorbing (FAM-I1), and what a purge waits for

LEARNER_DATA_SCHEMAS: frozenset[str] = frozenset({
    "progress",  # 002: evidence, state, reports, processed rows
    "audio",  # 006: retained recordings in the object store
    "outcomes",  # 008: assessments, offer, surveys, exposure ledger (the enrollment stays under a tombstone, OUT-D17)
    "tutoring",  # 001: events, session index, checkpoints, outbox
    "tutoring_cp",  # 001: the turn graph's LangGraph checkpoint threads, a schema of their own with a learner column (009 PLT-D39, T131)
    "vision",  # 010: nothing is stored (VIS-I2): the target closes what is live and proves nothing is held
    "safety",  # 005: incidents and notifications (its target belongs to the safety context: pending until it lands)
})


class PurgeRefused(Exception):
    """The purge did not happen: the learner id is no id, or the gate does not say `Deleted`. The message is a fixed word."""


class DeletionGate(Protocol):
    """What a purge target asks before it deletes anything: whether the learner's gate says `Deleted`."""

    def is_deleted(self, learner_id: str) -> bool: ...


class GateDeletionReader:
    """`DeletionGate` over `LearnerGate.token`, read in a transaction of the gate's own (scoped to the learner by the platform's unit of
    work, FAM-D3): a revocation is not a deletion, and a purge on any other word would destroy a pilot learner's record."""

    def __init__(self, gate: LearnerGate, begin: Callable[[str], AbstractContextManager[Tx]]) -> None:
        self._gate, self._begin = gate, begin

    def is_deleted(self, learner_id: str) -> bool:
        with self._begin(learner_id) as tx:
            return self._gate.token(tx, learner_id).consent_status == DELETED


def require_deleted(gate: DeletionGate, learner_id: str, *, valid: bool = True) -> None:
    """Raise `PurgeRefused` (a fixed word) unless `learner_id` is a valid id and the gate says the learner is `Deleted`."""
    if not valid:
        raise PurgeRefused("invalid")
    if not gate.is_deleted(learner_id):
        raise PurgeRefused("not_deleted")
