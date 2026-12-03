"""The realizer's view of the learner, built only from the session's `LearnerScope` (specs/001-tutoring FR-TUT-5, T081;
`009-platform` PLT-P2 S4, constitution I).

What the model that writes the tutor's words may know of the child is the nickname and the interests the guardian gave, the age
band, and the last turns of this session. A `LearnerContext` cannot be made any other way than `LearnerContext.from_scope(scope,
profile, turns)`, and that refuses a value that was read under another scope (`require_scope`): one child's nickname, interests or
words can therefore not reach another child's prompt, siblings on one tablet included. It holds no id, no contact and no surname,
and its `repr` shows only sizes.

`recent_turns` reads the turns from the session's own stored events (the redacted words the store keeps, never audio or an
unredacted transcript).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, cast

from socratic_ai_tutor.platform.contracts import ScopedValue, require_scope
from socratic_ai_tutor.safety.contracts import Turn
from socratic_ai_tutor.shared.childdata import Interests, Nickname, RedactedText
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import MoveCommitted, ResponseRecorded

from .stored import StoredEvent

MAX_TURNS = 6  # the realizer's window: the guard's context holds at most 10 (`safety.contracts.GuardContext`)


@dataclass(frozen=True)
class LearnerProfile:
    """What `004-family` knows of the child that the tutor may use: a nickname and interests (when the guardian gave them) and an
    age band, nothing else (FAM-D1)."""

    nickname: Nickname | None = None
    interests: Interests | None = None
    age_band: str = "5"

    def __post_init__(self) -> None:
        if (self.nickname is not None and not isinstance(self.nickname, Nickname)) or (
                self.interests is not None and not isinstance(self.interests, Interests)):
            raise ValueError("a nickname and interests are child data types")
        if not isinstance(self.age_band, str) or not 1 <= len(self.age_band) <= 10:
            raise ValueError("an age band is a short text")


class LearnerProfiles(Protocol):
    """The profile of the learner of a scope, read under that scope (`004-family` is the owner)."""

    def profile(self, scope: LearnerScope) -> ScopedValue[LearnerProfile]: ...


_BUILDING = object()


class LearnerContext:
    """The realizer's context for one learner. Built only by `from_scope`."""

    __slots__ = ("_age_band", "_interests", "_nickname", "_scope", "_turns")

    def __init__(self, token: object, scope: LearnerScope, profile: LearnerProfile, turns: tuple[Turn, ...]) -> None:
        if token is not _BUILDING:
            raise TypeError("a LearnerContext is built only by LearnerContext.from_scope(scope, profile, turns)")
        self._scope, self._nickname, self._interests, self._age_band, self._turns = (
            scope, profile.nickname, profile.interests, profile.age_band, turns)

    @classmethod
    def from_scope(cls, scope: LearnerScope, profile: ScopedValue[LearnerProfile], turns: ScopedValue[tuple[Turn, ...]]) -> LearnerContext:
        """The context of `scope`'s learner from values read under that scope; a value read under another scope is a `ScopeError`."""
        require_scope(scope, cast("ScopedValue[object]", profile), cast("ScopedValue[object]", turns))
        return cls(_BUILDING, scope, profile.value, tuple(turns.value[-MAX_TURNS:]))

    @property
    def scope(self) -> LearnerScope:
        return self._scope

    @property
    def nickname(self) -> Nickname | None:
        return self._nickname

    @property
    def interests(self) -> Interests | None:
        return self._interests

    @property
    def age_band(self) -> str:
        return self._age_band

    @property
    def turns(self) -> tuple[Turn, ...]:
        return self._turns

    def __repr__(self) -> str:  # the nickname and the words are the child's
        return f"LearnerContext(turns={len(self._turns)})"


def recent_turns(events: Sequence[StoredEvent], limit: int = MAX_TURNS) -> tuple[Turn, ...]:
    """The last turns of the session, oldest first: what the tutor said (`MoveCommitted`) and what the child answered
    (`ResponseRecorded`, redacted; a silence says nothing and is no turn)."""
    turns: list[Turn] = []
    for stored in events:
        event = stored.event
        if isinstance(event, MoveCommitted):
            turns.append(Turn("tutor", RedactedText(event.text)))
        elif isinstance(event, ResponseRecorded) and event.text is not None:
            turns.append(Turn("child", event.text))
    return tuple(turns[-limit:])
