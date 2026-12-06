"""The tutoring context's entry in the deletion manifest (specs/001-tutoring T097, TUT-D14; specs/004-family FR-FAM-7, FAM-D10, T110).

`TutoringPurgeTarget` is `family.contracts.PurgeTarget` for the schema `tutoring`: `purge(learner_id)` deletes the learner's lessons from
every table that holds them (the event store, the session index, the retired `tutoring.checkpoints` table and the outbox rows that
announce the
lessons' events) and nothing of any other learner's. It is idempotent (a second call finds nothing), and it refuses unless the learner's
gate says `Deleted` (a revocation ends the use of a learner's data and removes none of it): `PurgeRefused` with a fixed word, so that the
job keeps the schema as not yet done and tries again instead of recording a purge that did not happen.

Two purgers satisfy the same `LearnerRowsPurger` port, with the same tests: the in-memory reference (`MemoryStore.purge_learner`)
and `PgTutoringPurger`, which runs as the platform's purge role (`socratic_ai_tutor_purge`, the only role
that may delete a row of this schema, migrations 0001 and 0002) in one transaction, so that a failure leaves every table as it was.
The outbox has no learner column: its rows are found by the learner's id wherever it appears in the payload.
"""

from __future__ import annotations

from typing import Any, Protocol

from socratic_ai_tutor.family.contracts import DeletionGate, require_deleted
from socratic_ai_tutor.shared.ids import is_valid_id

PURGE_ROLE = "socratic_ai_tutor_purge"
SCHEMA = "tutoring"


class LearnerRowsPurger(Protocol):
    def purge_learner(self, learner_id: str) -> int:
        """Delete every row of the learner in this schema and return how many; deleting nothing is not an error."""


def payload_names(value: Any, learner_id: str) -> bool:
    """True when the learner's id appears as a value anywhere in a JSON payload (the outbox's rows carry it in the envelope)."""
    if isinstance(value, str):
        return value == learner_id
    if isinstance(value, dict):
        return any(payload_names(item, learner_id) for item in value.values())
    if isinstance(value, list | tuple):
        return any(payload_names(item, learner_id) for item in value)
    return False


class Database(Protocol):
    def begin(self, lock_timeout_s: float | None = None, *, scope: Any = None, role: str | None = None) -> Any: ...


_DELETES = (
    "DELETE FROM tutoring.events WHERE learner_id = $1 RETURNING 1",
    "DELETE FROM tutoring.session_index WHERE learner_id = $1 RETURNING 1",
    "DELETE FROM tutoring.checkpoints WHERE learner_id = $1 RETURNING 1",
    "DELETE FROM tutoring.outbox WHERE jsonb_path_exists(payload, '$.** ? (@ == $id)', jsonb_build_object('id', $1::text)) RETURNING 1",
)


class PgTutoringPurger:
    """`LearnerRowsPurger` over PostgreSQL: one transaction as the purge role, no scope (the role's policies name no learner)."""

    def __init__(self, db: Database, role: str = PURGE_ROLE) -> None:
        self._db, self._role = db, role

    def purge_learner(self, learner_id: str) -> int:
        deleted = 0
        with self._db.begin(role=self._role) as tx:
            for sql in _DELETES:
                deleted += len(tx.fetch(sql, learner_id))
        return deleted


class TutoringPurgeTarget:
    """`family.contracts.PurgeTarget` for the schema `tutoring`: the stores are purged together or the call raises."""

    schema = SCHEMA

    def __init__(self, gate: DeletionGate, *purgers: LearnerRowsPurger) -> None:
        if not purgers:
            raise ValueError("a target purges at least one store")
        self._gate, self._purgers = gate, purgers

    def purge(self, learner_id: str) -> None:
        require_deleted(self._gate, learner_id, valid=is_valid_id(learner_id))
        for purger in self._purgers:
            purger.purge_learner(learner_id)
