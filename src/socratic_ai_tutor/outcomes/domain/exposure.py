"""The exposure index: which sessions showed a learner which claim, and when (specs/008-outcomes "The model"; invariant OUT-I4).

A session *exposes* a claim when the claim is in its frozen plan (`plan.claims[]` of `SessionStarted@v2`) and the session does not
conceal it (`heldOut`, frozen into the same event, OUT-P1 S2). A session that is still open counts as exposure *now* (OUT-I4 S1): it may
resume and teach the claim tomorrow. The delayed test of a claim waits until its last exposure is seven days old.

Claims are compared by inquiry id and claim id (`ClaimKey`), whatever the version: a claim taught from version 2 of its inquiry is the
claim taught from version 1.

`ExposureLedger` is what the consumer of `tutoring.lifecycle` builds, with set semantics (OUT-I4 A3: exactly once in effect, in any
order, a close that arrives before its start included). It is a derived cache: the administration of a delayed item reads the
authoritative session index of `001` in its own transaction and `Exposure.merged` lets that win (OUT-I4 S3), so a lagging ledger
cannot make a recent lesson invisible.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum

from socratic_ai_tutor.shared.ids import require_id

from .claims import ClaimKey
from .schedule import MIN_EXPOSURE_GAP_DAYS


@dataclass(frozen=True)
class SessionFact:
    """One session of a learner as the exposure index knows it. `started_at` is none for a session of which only the close has been
    seen so far (its claims are then unknown)."""

    session_id: str
    claims: frozenset[ClaimKey] = frozenset()  # the claims of the frozen plan
    concealed: frozenset[ClaimKey] = frozenset()  # the claims of the `heldOut` frozen into the session
    started_at: datetime | None = None
    closed_at: datetime | None = None

    def __post_init__(self) -> None:
        require_id(self.session_id, "a session id")

    def exposes(self, claim: ClaimKey) -> bool:
        return claim in self.claims and claim not in self.concealed


@dataclass(frozen=True)
class Exposure:
    sessions: tuple[SessionFact, ...] = ()

    def last_exposure(self, claim: ClaimKey, now: datetime) -> datetime | None:
        """When the claim was last taught: the close of the latest session that exposes it, and `now` while one is open (S1)."""
        times = [now if s.closed_at is None else s.closed_at for s in self.sessions if s.exposes(claim)]
        return max(times, default=None)

    def spaced(self, claim: ClaimKey, now: datetime) -> bool:
        """OUT-I4: the claim's last exposure is at least seven days old (or it was never exposed)."""
        last = self.last_exposure(claim, now)
        return last is None or last <= now - timedelta(days=MIN_EXPOSURE_GAP_DAYS)

    @staticmethod
    def merged(authoritative: Iterable[SessionFact], ledger: Iterable[SessionFact]) -> Exposure:
        """The facts of the authoritative session index, and of the ledger for the sessions it does not hold (S3)."""
        known = {s.session_id: s for s in ledger}
        known.update({s.session_id: s for s in authoritative})
        return Exposure(tuple(known[session_id] for session_id in sorted(known)))


class ApplyResult(Enum):
    APPLIED = "applied"
    DUPLICATE = "duplicate"  # the same fact was applied before: nothing changed
    CONFLICT = "conflict"  # the same session with other content: the first record stands, nothing changed


@dataclass(frozen=True)
class ExposureLedger:
    sessions: tuple[SessionFact, ...] = ()  # by session id

    def _put(self, fact: SessionFact) -> ExposureLedger:
        kept = tuple(s for s in self.sessions if s.session_id != fact.session_id)
        return ExposureLedger(tuple(sorted((*kept, fact), key=lambda s: s.session_id)))

    def get(self, session_id: str) -> SessionFact | None:
        return next((s for s in self.sessions if s.session_id == session_id), None)

    def started(
        self, session_id: str, claims: frozenset[ClaimKey], concealed: frozenset[ClaimKey], at: datetime
    ) -> tuple[ExposureLedger, ApplyResult]:
        known = self.get(session_id)
        if known is None:
            return self._put(SessionFact(session_id, claims, concealed, at)), ApplyResult.APPLIED
        if known.started_at is None:  # the close arrived first
            return self._put(replace(known, claims=claims, concealed=concealed, started_at=at)), ApplyResult.APPLIED
        same = (known.claims, known.concealed, known.started_at) == (claims, concealed, at)
        return self, ApplyResult.DUPLICATE if same else ApplyResult.CONFLICT

    def closed(self, session_id: str, at: datetime) -> tuple[ExposureLedger, ApplyResult]:
        known = self.get(session_id)
        if known is None:
            return self._put(SessionFact(session_id, closed_at=at)), ApplyResult.APPLIED
        if known.closed_at is None:
            return self._put(replace(known, closed_at=at)), ApplyResult.APPLIED
        return self, ApplyResult.DUPLICATE if known.closed_at == at else ApplyResult.CONFLICT
