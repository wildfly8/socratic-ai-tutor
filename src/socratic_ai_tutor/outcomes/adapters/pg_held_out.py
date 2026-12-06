"""`HeldOutPort` over PostgreSQL, synchronously, inside `001`'s start transaction (specs/008-outcomes T094; OUT-P1 S1; FR-OUT-5).

`001`'s lesson assembler is synchronous and passes the `Tx` of its own start transaction (`StoreTx.tx`, which is also the learner gate's
`Tx`; a `family.adapters.pg_family.PgTx` in production). This reads the held-out set **in that very transaction**: it takes the learner's
row of `outcomes.learner_lock` `FOR SHARE` (so the delay-window job, which takes it `FOR UPDATE` before it opens the window, either commits
before the lesson reads or waits for the lesson to end, S1, S3), then reads the enrollment (`outcomes.enrollment_state`) and the locked
protocol (`outcomes.event_log`, the `cohort` scope) and answers exactly what `held_out_refs` answers for the in-memory store. Nothing is
cached: the set is read every time (a cached set is the counterexample to induction of OUT-P1).

Fail closed. A learner's row that the transaction's scope does not show is not "no enrollment": taking the lock is an insert that the
database's row-level security refuses outside the learner's scope, so a caller that cannot see a learner gets an error and no lesson, never
an empty set.

Without a `tx` a read of its own is made, one learner at a time, each in a transaction scoped to that learner (`database.begin(scope=...)`).
"""

from __future__ import annotations

import json
from typing import Any, Protocol

from socratic_ai_tutor.curriculum.contracts import ClaimRef
from socratic_ai_tutor.family.contracts import Tx
from socratic_ai_tutor.outcomes.application.held_out import held_out_refs
from socratic_ai_tutor.outcomes.application.ports import PILOT_PROTOCOL_ID, protocol_stream
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.shared.ids import LearnerId, require_id
from socratic_ai_tutor.shared.scope import LearnerScope

from .codec import decode_event

LOCK_TIMEOUT_S = 5.0  # a call that leaves the process has a timeout (constitution IV)


class Unit(Protocol):
    """A transaction with synchronous SQL (`PgTx` is one)."""

    def execute(self, sql: str, *args: Any) -> str: ...

    def fetch(self, sql: str, *args: Any) -> list[Any]: ...

    def fetchrow(self, sql: str, *args: Any) -> Any: ...

    def fetchval(self, sql: str, *args: Any) -> Any: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def __enter__(self) -> Unit: ...

    def __exit__(self, *exc: Any) -> None: ...


class Database(Protocol):
    def begin(self, lock_timeout_s: float | None = None, *, scope: LearnerScope | None = None, role: str | None = None) -> Unit: ...


_LOG = "SELECT type, payload FROM outcomes.event_log WHERE stream = $1 ORDER BY seq"
_ENROLLMENT = "SELECT * FROM outcomes.enrollment_state WHERE learner_id = $1"


def _payload(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value  # a connection with no jsonb codec gives text


def _enrollment(row: Any) -> E.Enrollment | None:
    if row is None:
        return None
    return E.Enrollment(row["seq"], row["learner_id"], row["participant_key"], row["arm"], row["stratum"], row["consent_epoch"],
                        row["assent_at"], row["enrolled_at"], E.EnrollmentStatus(row["status"]), row["window_opened_at"],
                        row["ended_at"], row["withdrawn_reason"])


class PgHeldOut:
    """`outcomes.contracts.HeldOutPort` over a synchronous PostgreSQL transaction."""

    def __init__(self, database: Database, protocol_id: str = PILOT_PROTOCOL_ID, *, lock_timeout_s: float = LOCK_TIMEOUT_S) -> None:
        self._database, self._protocol_id = database, protocol_id
        self._lock_timeout_s = lock_timeout_s

    # --- reads inside one transaction -------------------------------------------------------------------------------------------

    @staticmethod
    def _lock_shared(unit: Unit, learner_id: str) -> None:
        require_id(learner_id, "a learner id")
        unit.execute("INSERT INTO outcomes.learner_lock (learner_id) VALUES ($1) ON CONFLICT DO NOTHING", learner_id)
        unit.fetchval("SELECT learner_id FROM outcomes.learner_lock WHERE learner_id = $1 FOR SHARE", learner_id)

    @staticmethod
    def _log(unit: Unit, stream: str) -> list[Any]:
        return [decode_event(row["type"], _payload(row["payload"])) for row in unit.fetch(_LOG, stream)]

    def _protocol(self, unit: Unit) -> P.ProtocolState | None:
        return P.fold(self._log(unit, protocol_stream(self._protocol_id)))

    def _own(self, unit: Unit, learner_id: str) -> frozenset[ClaimRef]:
        self._lock_shared(unit, learner_id)
        return held_out_refs(self._protocol(unit), _enrollment(unit.fetchrow(_ENROLLMENT, learner_id)))

    # --- the port ---------------------------------------------------------------------------------------------------------------

    def held_out(self, learner_id: str, tx: Tx | None = None) -> frozenset[ClaimRef]:
        if tx is not None:
            return self._own(self._unit_of(tx), learner_id)
        with self._database.begin(self._lock_timeout_s, scope=LearnerScope(LearnerId(learner_id))) as unit:
            return self._own(unit, learner_id)

    @staticmethod
    def _unit_of(tx: Tx) -> Unit:
        if not (hasattr(tx, "fetchrow") and hasattr(tx, "execute")):
            raise TypeError("the held-out set is read inside a transaction of the PostgreSQL database")
        return tx  # type: ignore[return-value]


__all__ = ["Database", "PgHeldOut", "Unit"]
