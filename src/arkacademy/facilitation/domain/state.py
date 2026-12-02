"""The state of `ClassSession` (specs/011-facilitation data-model.md §3): what the invariants of `invariants.md` are stated over.

The state is a function of the event stream, `fold(evolve, ⊥, log)` (O4); it holds no log, no clock and no id generator. Its `repr`
shows no plan, no nickname and no word. Names are the data model's in snake_case. The mappings are plain dictionaries that are never
changed in place: `evolve` builds a new one. `eligible`, `invitable`, `ahead` and `next_invitee` are functions of the state and are
never stored (FAC-I1 S4, FAC-I2).

Where the build generalized the model (FAC-D25): the safety hold and the pending safe response are fields of the room (a flag in one
room does not hold another), and a room remembers a few more facts the rules read: the kind of Lumi's current speech, whether the
phase introduction and a resume cue are due, the credited utterance an echo may repeat, the script position, the silence since
Lumi's last prompt, the labels of the last utterances and the last credited children.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from arkacademy.shared.childdata import Nickname, RedactedText

from .plan import GroupPlan, Phase, PlanRef
from .values import (
    Attribution,
    ClassStatus,
    DriftKind,
    EndReason,
    Facets,
    Floor,
    MoveKind,
    RoomMode,
    SpeakerKind,
)


@dataclass(frozen=True)
class Participant:
    """An admitted child. A person with no consent record has none (FAM-D30); a teacher is never one (A7)."""

    nickname: Nickname = field(repr=False)
    facets: Facets
    epoch_at_join: int

    @property
    def eligible(self) -> bool:
        return self.facets.eligible


@dataclass(frozen=True)
class Teacher:
    """A class operator and the time of the console's last heartbeat (None: never connected)."""

    last_ack_at: datetime | None = None


@dataclass(frozen=True)
class Ledger:
    """A child's turn ledger in a room: class state, never a statement made to the room (FAC-I5). `declines` counts in a row."""

    turns: int = 0
    invites: int = 0
    declines: int = 0
    wait: int = 0
    released: bool = False


@dataclass(frozen=True)
class Ladder:
    """An open re-anchoring episode (FAC-I4): the rung (1 to L), when it was reached, whether its move was said, and since when
    every signal has been quiet (None: some signal is active)."""

    rung: int
    since: datetime
    said: bool = False
    eased_since: datetime | None = None


@dataclass(frozen=True)
class Hold:
    """A safety hold awaiting the teacher (FAC-D10)."""

    cause: str
    utterance: str | None = None


@dataclass(frozen=True)
class Heard:
    """An utterance as recorded, once (FAC-I6 S2): its room, the attribution as stored, the kind, the length, the time, the
    redacted text (only for a `Known` child), the classifier's label and the threshold it was judged under."""

    room: str
    attribution: Attribution
    kind: SpeakerKind
    duration_ms: int
    at: datetime
    text: RedactedText | None = field(repr=False)
    off_topic: bool
    tau: float


@dataclass(frozen=True)
class Room:
    kind: str  # `main` or `breakout`
    members: frozenset[str]
    mode: RoomMode
    floor: Floor
    since: datetime
    deadline: datetime | None
    speaking: str | None  # the move id of Lumi's one outbound speech; equals the `Lumi(m)` floor (FAC-I2 S4)
    ledger: dict[str, Ledger]
    round: int = 0
    last_invitee: str | None = None
    ladder: Ladder | None = None
    drift: dict[DriftKind, datetime] = field(default_factory=dict)
    last_action: datetime | None = None
    speaking_kind: MoveKind | None = None
    speaking_to: str | None = None  # the addressee of Lumi's current speech
    intro_due: bool = False
    cue_due: bool = False
    echo_due: tuple[str, str] | None = None  # (child, utterance) just credited
    directed: str | None = None  # a child the teacher asked Lumi to invite
    script_pos: int = 0
    recent: tuple[MoveKind, ...] = ()  # the kinds of the last four committed moves
    silent_since: datetime | None = None  # since Lumi's last prompt ended, with no speech after it
    credits: tuple[str, ...] = ()  # the last credited children, newest last
    labels: tuple[bool, ...] = ()  # `off_topic` of the last `Known` child utterances, newest last
    cleared_at: datetime | None = None  # the last `DriftCleared`
    hold: Hold | None = None
    safe_pending: str | None = None  # the group safe response the room is owed (`safe_response_pending`)


@dataclass(frozen=True)
class ClassSession:
    class_id: str
    plan_ref: PlanRef
    plan: GroupPlan = field(repr=False)
    status: ClassStatus
    end_reason: EndReason | None
    epoch: int
    applied: frozenset[str]
    seq: int
    version: int
    last_now: datetime
    started_at: datetime | None
    tseq: int
    cursor: int
    phase_start: datetime | None
    teachers: dict[str, Teacher]
    participants: dict[str, Participant]
    rooms: dict[str, Room]
    heard: dict[str, Heard]
    credited: frozenset[str] = frozenset()

    @property
    def phase(self) -> Phase:
        return self.plan.phases[self.cursor]

    @property
    def last_cursor(self) -> int:
        return len(self.plan.phases) - 1


# --- the derived values (never stored) -------------------------------------------------------------------------------------------


def eligible(s: ClassSession, p: str) -> bool:
    """`consent ∧ gate ∧ present ∧ ¬optedOut` of an admitted child; nobody else is eligible (FAC-I1 S4)."""
    member = s.participants.get(p)
    return member is not None and member.facets.eligible


def invitable(s: ClassSession, room: str, p: str) -> bool:
    r = s.rooms.get(room)
    if r is None or p not in r.members or not eligible(s, p):
        return False
    entry = r.ledger.get(p)
    return entry is not None and not entry.released


def invitables(s: ClassSession, room: str) -> tuple[str, ...]:
    """The invitable children of a room in key order `(wait desc, id asc)` (FAC-I2)."""
    r = s.rooms[room]
    return tuple(sorted((p for p in r.members if invitable(s, room, p)), key=lambda p: (-r.ledger[p].wait, p)))


def ahead(s: ClassSession, room: str, p: str) -> int:
    """The number of other invitable children whose key precedes `p`'s."""
    order = invitables(s, room)
    return order.index(p) if p in order else 0


def next_invitee(s: ClassSession, room: str) -> str | None:
    """The first child in key order whose id is not `last_invitee`, or None (FAC-I2 S3)."""
    last = s.rooms[room].last_invitee
    for p in invitables(s, room):
        if p != last:
            return p
    return None


def room_of(s: ClassSession, p: str) -> str | None:
    for room_id, r in s.rooms.items():
        if p in r.members:
            return room_id
    return None
