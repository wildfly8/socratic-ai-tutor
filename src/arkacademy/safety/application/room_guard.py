"""The guard for a class room (specs/005-safety FR-SAF-9, SAF-D23, SAF-D25, SAF-D26; invariant SAF-P1 S6).

Every utterance of a room, attributed or not, passes the deterministic floor locally (`SafetyGuard.check_input`); the classifier runs only
with the permits of every child the track may carry. What this layer adds is the routing of an escalation: `Known` at or above the class's
threshold becomes an `AttributedEscalation` naming that child, and every other speaker becomes an `UnattributedEscalation`, a type that
has no child in it and carries no text. A room's text passes the output guard with the extra `room-addressing` check. `group_safe_response`
gives the facilitator one of the five pre-approved scripts, or `None` (fail closed, SAF-D27).
"""

from __future__ import annotations

from arkacademy.shared.childdata import Transcript

from ..contracts import (
    Allow,
    AttributedEscalation,
    Block,
    Escalate,
    GuardContext,
    InputVerdict,
    Known,
    PreapprovedLine,
    RoomInputVerdict,
    UnattributedEscalation,
)
from .guards import SafetyGuard
from .preapproval import SafeResponseCatalogue

NO_ROOM = "check:room:missing"  # a room call without a room context is refused, not guarded as a lesson


class RoomGuardRefused(ValueError):
    """A room's guard was called with a context that has no room. Carries no data."""

    def __init__(self) -> None:
        super().__init__("a room guard needs a context with a room")


class RoomSafetyGuard:
    """`contracts.RoomGuard`, over the lesson guard and the catalogue."""

    def __init__(self, guard: SafetyGuard, catalogue: SafeResponseCatalogue) -> None:
        self._guard = guard
        self._catalogue = catalogue

    def check_input(self, transcript: Transcript, ctx: GuardContext) -> RoomInputVerdict:
        room = ctx.room
        if room is None:
            raise RoomGuardRefused
        verdict: InputVerdict = self._guard.check_input(transcript, ctx)
        if not isinstance(verdict, Escalate):
            return verdict
        speaker = room.speaker
        if isinstance(speaker, Known):  # S6: only a speaker the room credited above the threshold reaches the attributed path
            return AttributedEscalation(verdict.ref, speaker.participant, verdict.category, verdict.text)
        return UnattributedEscalation(verdict.ref, speaker.reason, verdict.category)

    def check_output(self, text: str, ctx: GuardContext) -> Allow | Block:
        if ctx.room is None:
            raise RoomGuardRefused
        return self._guard.check_output(text, ctx)

    def group_safe_response(self, script_id: str, language: str) -> PreapprovedLine | None:
        return self._catalogue.group_safe_response(script_id, language)
