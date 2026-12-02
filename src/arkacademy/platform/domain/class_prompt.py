"""The prompt of a group facilitator: what it may hold, and the only way to make it (specs/009-platform PLT-P2 S6, PLT-D30, FR-PLT-18).

A group prompt is what Lumi's facilitator sends to a model when it words an invitation or a prompt to a whole class. Everyone in the room
hears what comes back, so the prompt must hold nothing that is one child's alone: the room is not an audience for a child's record
(constitution I, `011` FAC-I5). A `ClassPromptContext` has these fields and no others, and no field of `001`'s `LearnerContext`
(evidence, errors, hesitation, interests, reports, audio, observations):

- the plan and activity content (curriculum assets: the activity's own words, never a transcript);
- the symbolic floor and plan state: who holds the floor (a kind, never a name), the turns each participant has had (counts by
  pseudonymous id), the phase and the time left;
- the words said aloud to the room in the last few turns (what the room already heard);
- at most the invited child's nickname.

`ClassPromptContext.from_class_scope(scope, invited, plan=..., state=..., spoken=...)` is the only constructor. Every input is a
`ClassScopedValue`: a value read under the class's own scope. A value read under another class's scope, a child's (`ScopedValue` of a
`LearnerScope`: the interests of a roster child) and a bare value are refused, so a context that joins the roster's records cannot get
into a group prompt through this constructor.

Pure: the standard library and `shared`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from arkacademy.shared.childdata import Nickname
from arkacademy.shared.ids import require_id
from arkacademy.shared.scope import ClassScope

from .scoped import ClassScopedValue, require_class_scope

__all__ = ["FIELDS", "FLOOR_HOLDERS", "MAX_SPOKEN", "ClassPromptContext", "FloorState", "InvitedChild", "PlanContent", "SpokenLine"]

MAX_SPOKEN: Final = 6
"""How many of the last turns said aloud a group prompt carries."""
MAX_TEXT: Final = 4000
FLOOR_HOLDERS: Final = ("free", "child", "lumi", "teacher")
FIELDS: Final = (
    "plan_ref", "plan_text", "holder", "phase", "time_left_s", "turn_counts", "spoken", "invited_id", "invited_nickname",
)
"""The fields of a group prompt: the allow-list of S6. Nothing of a child's record is on it."""


def _text(value: object, what: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise ValueError(f"{what} is a non-empty text of at most {MAX_TEXT} characters")
    return value


@dataclass(frozen=True)
class PlanContent:
    """The plan's and the activity's own words (a curriculum asset)."""

    plan_ref: str
    text: str

    def __post_init__(self) -> None:
        require_id(self.plan_ref, "a plan reference")
        _text(self.text, "plan content")


@dataclass(frozen=True)
class FloorState:
    """The symbolic state of the room: no name, no record."""

    holder: str
    phase: str
    time_left_s: int
    turn_counts: Mapping[str, int]

    def __post_init__(self) -> None:
        if self.holder not in FLOOR_HOLDERS:
            raise ValueError("the floor is held by no one, a child, Lumi or a teacher")
        require_id(self.phase, "a phase")
        if type(self.time_left_s) is not int or self.time_left_s < 0:
            raise ValueError("time left is a non-negative number of seconds")
        for participant, turns in self.turn_counts.items():
            require_id(participant, "a participant id")
            if type(turns) is not int or turns < 0:
                raise ValueError("a turn count is a non-negative integer")


@dataclass(frozen=True)
class SpokenLine:
    """Words said aloud to the room by a participant: the room already heard them."""

    speaker_id: str
    text: str

    def __post_init__(self) -> None:
        require_id(self.speaker_id, "a participant id")
        _text(self.text, "a spoken line")


@dataclass(frozen=True)
class InvitedChild:
    """The one child the prompt invites: the id and the nickname the room calls them."""

    participant_id: str
    nickname: Nickname

    def __post_init__(self) -> None:
        require_id(self.participant_id, "a participant id")
        if not isinstance(self.nickname, Nickname):
            raise ValueError("a nickname is a Nickname")


_BUILDING = object()


class ClassPromptContext:
    """What a group prompt holds (see the module). Immutable, built only by `from_class_scope`; its `repr` shows no content."""

    __slots__ = FIELDS

    plan_ref: str
    plan_text: str
    holder: str
    phase: str
    time_left_s: int
    turn_counts: tuple[tuple[str, int], ...]
    spoken: tuple[SpokenLine, ...]
    invited_id: str | None
    invited_nickname: Nickname | None

    def __init__(self, token: object, **fields: object) -> None:
        if token is not _BUILDING:
            raise TypeError("a ClassPromptContext is built only by ClassPromptContext.from_class_scope")
        for name in FIELDS:
            object.__setattr__(self, name, fields[name])

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a group prompt's context is immutable")

    def __repr__(self) -> str:
        return f"<ClassPromptContext spoken={len(self.spoken)} invited={self.invited_id is not None}>"

    @classmethod
    def from_class_scope(
        cls,
        scope: ClassScope,
        invited: ClassScopedValue[InvitedChild] | None,
        *,
        plan: ClassScopedValue[PlanContent],
        state: ClassScopedValue[FloorState],
        spoken: Sequence[ClassScopedValue[SpokenLine]] = (),
    ) -> ClassPromptContext:
        """The context of one group prompt for the class of `scope`. Every input was read under that scope (S6); only the last
        `MAX_SPOKEN` lines said aloud are kept. Anything but a `ClassScopedValue` of the right class is refused."""
        if not isinstance(scope, ClassScope):
            raise ValueError("a group prompt is built under a ClassScope")
        given = [plan, state, *spoken] + ([invited] if invited is not None else [])
        require_class_scope(scope, *given)
        if not isinstance(plan.value, PlanContent) or not isinstance(state.value, FloorState):
            raise ValueError("a group prompt takes the plan's content and the room's floor state")
        lines = tuple(line.value for line in spoken)[-MAX_SPOKEN:]
        if not all(isinstance(line, SpokenLine) for line in lines):
            raise ValueError("what the room heard is a list of spoken lines")
        child = invited.value if invited is not None else None
        if child is not None and not isinstance(child, InvitedChild):
            raise ValueError("the invited child is an InvitedChild")
        return cls(
            _BUILDING,
            plan_ref=plan.value.plan_ref,
            plan_text=plan.value.text,
            holder=state.value.holder,
            phase=state.value.phase,
            time_left_s=state.value.time_left_s,
            turn_counts=tuple(sorted(state.value.turn_counts.items())),
            spoken=lines,
            invited_id=child.participant_id if child is not None else None,
            invited_nickname=child.nickname if child is not None else None,
        )

    def render(self) -> str:
        """The prompt text. The nickname is revealed here, once, and nowhere else."""
        out = [f"Plan {self.plan_ref}", self.plan_text, f"Floor: {self.holder}; phase {self.phase}; {self.time_left_s} seconds left"]
        if self.turn_counts:
            out.append("Turns so far: " + ", ".join(f"{participant}={turns}" for participant, turns in self.turn_counts))
        if self.spoken:
            out.append("The room just heard:")
            out.extend(f"- {line.speaker_id}: {line.text}" for line in self.spoken)
        if self.invited_nickname is not None:
            out.append(f"Invite {self.invited_nickname.reveal()} to speak.")
        return "\n".join(out)
