"""The exposure index: which lessons showed a child which word, and when (specs/008-outcomes "The model"; invariant OUT-I4).

A lesson *exposes* a word when the word is in its frozen plan and the lesson does not conceal it (`heldOut`, frozen into
`SessionStarted`, OUT-P1 S2). A lesson that is still open counts as exposure *now* (OUT-I4 S1): it may resume and say the word
tomorrow. The delayed test of a word waits until its last exposure is seven days old.

Words are compared by item id, whatever the version: a word taught from version 2 of its item is the word taught from version 1.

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

from .schedule import MIN_EXPOSURE_GAP_DAYS


@dataclass(frozen=True)
class SessionFact:
    """One lesson of a learner as the exposure index knows it. `started_at` is none for a lesson of which only the close has been
    seen so far (its words are then unknown)."""

    session_id: str
    words: frozenset[str] = frozenset()  # item ids of the frozen plan's objectives
    concealed: frozenset[str] = frozenset()  # the item ids of the `heldOut` frozen into the lesson
    started_at: datetime | None = None
    closed_at: datetime | None = None

    def __post_init__(self) -> None:
        require_id(self.session_id, "a session id")

    def exposes(self, word: str) -> bool:
        return word in self.words and word not in self.concealed


@dataclass(frozen=True)
class Exposure:
    sessions: tuple[SessionFact, ...] = ()

    def last_exposure(self, word: str, now: datetime) -> datetime | None:
        """When the word was last shown: the close of the latest lesson that exposes it, and `now` while one is open (S1)."""
        times = [now if s.closed_at is None else s.closed_at for s in self.sessions if s.exposes(word)]
        return max(times, default=None)

    def spaced(self, word: str, now: datetime) -> bool:
        """OUT-I4: the word's last exposure is at least seven days old (or it was never exposed)."""
        last = self.last_exposure(word, now)
        return last is None or last <= now - timedelta(days=MIN_EXPOSURE_GAP_DAYS)

    @staticmethod
    def merged(authoritative: Iterable[SessionFact], ledger: Iterable[SessionFact]) -> Exposure:
        """The facts of the authoritative session index, and of the ledger for the lessons it does not hold (S3)."""
        known = {s.session_id: s for s in ledger}
        known.update({s.session_id: s for s in authoritative})
        return Exposure(tuple(known[session_id] for session_id in sorted(known)))


class ApplyResult(Enum):
    APPLIED = "applied"
    DUPLICATE = "duplicate"  # the same fact was applied before: nothing changed
    CONFLICT = "conflict"  # the same lesson with other content: the first record stands, nothing changed


@dataclass(frozen=True)
class ExposureLedger:
    sessions: tuple[SessionFact, ...] = ()  # by session id

    def _put(self, fact: SessionFact) -> ExposureLedger:
        kept = tuple(s for s in self.sessions if s.session_id != fact.session_id)
        return ExposureLedger(tuple(sorted((*kept, fact), key=lambda s: s.session_id)))

    def get(self, session_id: str) -> SessionFact | None:
        return next((s for s in self.sessions if s.session_id == session_id), None)

    def started(
        self, session_id: str, words: frozenset[str], concealed: frozenset[str], at: datetime
    ) -> tuple[ExposureLedger, ApplyResult]:
        known = self.get(session_id)
        if known is None:
            return self._put(SessionFact(session_id, words, concealed, at)), ApplyResult.APPLIED
        if known.started_at is None:  # the close arrived first
            return self._put(replace(known, words=words, concealed=concealed, started_at=at)), ApplyResult.APPLIED
        same = (known.words, known.concealed, known.started_at) == (words, concealed, at)
        return self, ApplyResult.DUPLICATE if same else ApplyResult.CONFLICT

    def closed(self, session_id: str, at: datetime) -> tuple[ExposureLedger, ApplyResult]:
        known = self.get(session_id)
        if known is None:
            return self._put(SessionFact(session_id, closed_at=at)), ApplyResult.APPLIED
        if known.closed_at is None:
            return self._put(replace(known, closed_at=at)), ApplyResult.APPLIED
        return self, ApplyResult.DUPLICATE if known.closed_at == at else ApplyResult.CONFLICT
