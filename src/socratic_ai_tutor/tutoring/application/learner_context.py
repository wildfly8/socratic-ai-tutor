"""The realizer's view of the learner, built only from the session's `LearnerScope` (specs/001-tutoring FR-TUT-5, T081, T126;
contracts/ports.md "LearnerContext"; `009-platform` PLT-P2 S4, constitution I).

What the model that writes the tutor's words may know of the learner is the display name when the learner gave one, the audience and the
jurisdiction the session recorded in its plan, and the last turns of this session. **No interests**, no age, no history of other sessions,
no id and nothing of another learner (FAM-D1). A `LearnerContext` cannot be made any other way than `LearnerContext.from_scope(scope,
facts, turns)`, and that refuses a value that was read under another scope (`require_scope`): one learner's name or words can therefore not
reach another learner's prompt, siblings on one tablet included. Its `repr` shows only sizes.

The audience and the jurisdiction come from the session's plan (they were recorded in `SessionStarted`, so a later change of the profile
changes no running session, `005` SAF-D34); the display name is read from `004-family`'s `LearnerProfiles` under the learner's scope.
`recent_turns` reads the turns from the session's own stored events (the redacted words the store keeps, never audio or an unredacted
transcript).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from socratic_ai_tutor.platform.contracts import ScopedValue, require_scope
from socratic_ai_tutor.safety.contracts import Turn
from socratic_ai_tutor.shared.learnerdata import Nickname, RedactedText
from socratic_ai_tutor.shared.scope import LearnerScope
from socratic_ai_tutor.tutoring.domain import Audience, MoveCommitted, ResponseRecorded, SessionPlan

from .ports import LearnerProfiles, SessionStore
from .stored import StoredEvent

MAX_TURNS = 6  # the realizer's window: the guard's context holds at most 10 (`safety.contracts.GuardContext`)
_TURN_CHARS = 2000  # what a `RedactedText` holds


@dataclass(frozen=True)
class LearnerFacts:
    """The three facts about the learner that a prompt may hold: how to address them (if they gave a name), the audience and the
    jurisdiction. `display_name` is the learner's own words and stays hidden from `repr`."""

    display_name: Nickname | None
    audience: Audience
    jurisdiction: str | None

    def __post_init__(self) -> None:
        if self.display_name is not None and not isinstance(self.display_name, Nickname):
            raise ValueError("a display name is learner data")
        if not isinstance(self.audience, Audience):
            raise ValueError("an audience is minor or adult")

    @classmethod
    def of(cls, plan: SessionPlan, display_name: Nickname | None) -> LearnerFacts:
        """The audience and the jurisdiction as the plan froze them, and the name as `004` gives it now."""
        return cls(display_name, plan.audience, plan.jurisdiction)

    def __repr__(self) -> str:
        return f"LearnerFacts(audience={self.audience.value!r}, named={self.display_name is not None})"


def read_display_name(store: SessionStore, profiles: LearnerProfiles, scope: LearnerScope) -> ScopedValue[Nickname | None]:
    """The learner's display name, read in a short transaction of the learner's scope (`LearnerProfiles.profile_of`): none for a learner
    the profile does not know or that gave none. It writes nothing, so the transaction is rolled back."""
    with store.begin(scope) as t:
        profile = profiles.profile_of(t.tx, scope.learner_id)
        t.rollback()
    return ScopedValue(scope, None if profile is None else profile.nickname)


_BUILDING = object()


class LearnerContext:
    """The realizer's context for one learner. Built only by `from_scope`."""

    __slots__ = ("_facts", "_scope", "_turns")

    def __init__(self, token: object, scope: LearnerScope, facts: LearnerFacts, turns: tuple[Turn, ...]) -> None:
        if token is not _BUILDING:
            raise TypeError("a LearnerContext is built only by LearnerContext.from_scope(scope, facts, turns)")
        self._scope, self._facts, self._turns = scope, facts, turns

    @classmethod
    def from_scope(cls, scope: LearnerScope, facts: ScopedValue[LearnerFacts], turns: ScopedValue[tuple[Turn, ...]]) -> LearnerContext:
        """The context of `scope`'s learner from values read under that scope; a value read under another scope is a `ScopeError`."""
        require_scope(scope, cast("ScopedValue[object]", facts), cast("ScopedValue[object]", turns))
        return cls(_BUILDING, scope, facts.value, tuple(turns.value[-MAX_TURNS:]))

    @property
    def scope(self) -> LearnerScope:
        return self._scope

    @property
    def display_name(self) -> Nickname | None:
        return self._facts.display_name

    @property
    def audience(self) -> Audience:
        return self._facts.audience

    @property
    def jurisdiction(self) -> str | None:
        return self._facts.jurisdiction

    @property
    def turns(self) -> tuple[Turn, ...]:
        return self._turns

    def __repr__(self) -> str:  # the name and the words are the learner's
        return f"LearnerContext(turns={len(self._turns)})"


def recent_turns(events: Sequence[StoredEvent], limit: int = MAX_TURNS) -> tuple[Turn, ...]:
    """The last turns of the session, oldest first: what the tutor said (`MoveCommitted`) and what the learner answered
    (`ResponseRecorded`, redacted; a silence says nothing and is no turn)."""
    turns: list[Turn] = []
    for stored in events:
        event = stored.event
        if isinstance(event, MoveCommitted):
            # a committed move has words (the domain refuses a blank text); one longer than a `RedactedText` can hold is cut, not refused
            turns.append(Turn("tutor", RedactedText(event.text.strip()[:_TURN_CHARS])))
        elif isinstance(event, ResponseRecorded) and event.text is not None:
            turns.append(Turn("learner", event.text))
    return tuple(turns[-limit:])
