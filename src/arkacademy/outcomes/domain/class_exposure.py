"""The class session in the exposure index (specs/008-outcomes OUT-D30, OUT-I4 read with class sessions; T062).

In the home pilot a word is exposed to a child by a lesson of the tutor. In the class pilot Lumi's facilitation of a class is also
exposure, and so is the class's teaching: the delay window of OUT-I4 counts both. A `ClassSessionFact` is what `011`'s class events
give for one class session: the words of the plan's activities, the words frozen as concealed (the class held-out set `H(K)`), the
times, and who was on the roster when (a child who joins late is exposed from the moment they join, a child who leaves stops being
exposed when they leave). `child_fact` turns it into the `SessionFact` that the child's ledger holds, so that the same rules (an
open session counts as exposure now, a word is exposed unless concealed) read both kinds of session. The session id of a class
session is `class.<class_id>`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from arkacademy.shared.ids import require_id

from .exposure import SessionFact

CLASS_SESSION_PREFIX = "class."


@dataclass(frozen=True)
class Presence:
    child_id: str
    joined_at: datetime
    left_at: datetime | None = None

    def __post_init__(self) -> None:
        require_id(self.child_id, "a child id")
        if self.left_at is not None and self.left_at < self.joined_at:
            raise ValueError("a child leaves after joining")


@dataclass(frozen=True)
class ClassSessionFact:
    class_id: str
    words: frozenset[str]  # item ids of the plan's activities
    concealed: frozenset[str]  # item ids of the held-out set frozen into the class
    started_at: datetime
    closed_at: datetime | None = None
    roster: tuple[Presence, ...] = ()

    def __post_init__(self) -> None:
        require_id(self.class_id, "a class id")
        if len({p.child_id for p in self.roster}) != len(self.roster):
            raise ValueError("a child is once on a roster")

    @property
    def session_id(self) -> str:
        return class_session_id(self.class_id)


def class_session_id(class_id: str) -> str:
    return f"{CLASS_SESSION_PREFIX}{class_id}"


def child_fact(fact: ClassSessionFact, presence: Presence) -> SessionFact:
    """The session as the child's ledger holds it: from the time they joined to the earlier of their leaving and the class's end."""
    ends = [t for t in (presence.left_at, fact.closed_at) if t is not None]
    return SessionFact(fact.session_id, fact.words, fact.concealed, presence.joined_at, min(ends, default=None))
