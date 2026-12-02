"""The real-time room: what Lumi hears of a live class, what it may say, and the budget of time it has (specs/009-platform FR-PLT-16,
FR-PLT-17,
PLT-D28, PLT-D29; contracts/room-transport.md).

**Audio only, structurally** (`011` FAC-P3, `010` VIS-P1): a room has tracks of several kinds, and the one admitted is audio (`admit`). A
video track
is never subscribed to and never read: the port has no method for it, and an adapter that is told of one ignores it and counts it.
Lumi joins as one outbound voice (`FACILITATOR`), there is no other role.

**The latency budget** (proposed; the numbers are ratified with `007` EVL-Q11 and are the owner's, PLT-Q14): from a floor change the
domain decided
to the first audio of the invitation reaching a participant, by segment, as p95 over a run:

    floor decision 50 ms · invitation text 100 ms pre-approved or 1.2 s model-worded · output guard 150 ms · synthesis, first chunk 400 ms ·
    transport 300 ms  =  1.0 s end to end for a pre-approved invitation and 2.5 s for a model-worded one; a floor yield (a teacher's
    voice onset to
    Lumi's silence) 800 ms.

The segments of a pre-approved invitation add up to exactly its end-to-end bound, and a model-worded one has 400 ms of slack in its 2.5
s: `LatencyBudget`
refuses numbers whose segments do not fit (the budget is arithmetic first and a measurement second). A late invitation is not waited for
(`is_late`): the domain releases the turn and the next child is invited (`011` FAC-I2).

`evaluate` turns samples into a `LatencyReport`: p95 per segment and end to end, and a finding for each bound exceeded. The report is
what `007`'s
`group-floor` benchmark reads; it carries enums, counts and milliseconds only (PLT-P1).

Pure: the standard library and `shared`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Final, Literal

from arkacademy.shared.ids import require_id

__all__ = [
    "BUDGET", "FACILITATOR", "SPAN_OF", "ActiveSpeaker", "AudioFrame", "DeviceGroup", "Finding", "InvitationSample", "LatencyBudget",
    "LatencyReport", "ParticipantJoined", "ParticipantLeft", "RoomLost", "RoomRef", "Segment", "SpeakFailed", "TrackEnded", "TrackEvent",
    "TrackKind", "TrackLost", "TrackPublished", "Variant", "YieldSample", "admit", "evaluate", "is_late", "percentile",
]

FACILITATOR: Final = "facilitator"
Role = Literal["facilitator"]

ROOM_LOST_CODES: Final = ("room_lost", "already_joined", "unknown_room", "refused")
TRACK_LOST_CODES: Final = ("room_lost", "track_lost", "unknown_track", "not_audio")
SPEAK_FAILED_CODES: Final = ("room_lost", "unknown_room", "already_speaking", "not_joined")


class TrackKind(Enum):
    AUDIO = "audio"
    VIDEO = "video"
    DATA = "data"


def admit(kind: TrackKind) -> bool:
    """Whether a track of this kind may be subscribed to: audio, and nothing else. A video track is ignored at the edge (and counted)."""
    return kind is TrackKind.AUDIO


# --- the room ------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RoomRef:
    class_id: str
    room_id: str

    def __post_init__(self) -> None:
        require_id(self.class_id, "a class id")
        require_id(self.room_id, "a room id")


@dataclass(frozen=True)
class DeviceGroup:
    """Who a track may carry: one participant on their own device, or the children assigned to a shared microphone (`011`'s roster says
    who)."""

    group_id: str
    members: tuple[str, ...]

    def __post_init__(self) -> None:
        require_id(self.group_id, "a device group id")
        if not isinstance(self.members, tuple) or not self.members or len(set(self.members)) != len(self.members):
            raise ValueError("a device group has one or more different members")
        for member in self.members:
            require_id(member, "a participant id")

    @property
    def shared(self) -> bool:
        return len(self.members) > 1


@dataclass(frozen=True)
class TrackPublished:
    participant: str
    track: str
    device_group: DeviceGroup

    def __post_init__(self) -> None:
        require_id(self.participant, "a participant id")
        require_id(self.track, "a track id")


@dataclass(frozen=True)
class TrackEnded:
    track: str

    def __post_init__(self) -> None:
        require_id(self.track, "a track id")


@dataclass(frozen=True)
class ParticipantJoined:
    participant: str

    def __post_init__(self) -> None:
        require_id(self.participant, "a participant id")


@dataclass(frozen=True)
class ParticipantLeft:
    participant: str

    def __post_init__(self) -> None:
        require_id(self.participant, "a participant id")


@dataclass(frozen=True)
class ActiveSpeaker:
    """A hint from the conference platform of who is loudest. Never attribution: a child's words are attributed by the roster and the
    track's device group (`011` FAC-I1), not by this."""

    participant: str

    def __post_init__(self) -> None:
        require_id(self.participant, "a participant id")


TrackEvent = TrackPublished | TrackEnded | ParticipantJoined | ParticipantLeft | ActiveSpeaker


@dataclass(frozen=True)
class AudioFrame:
    """A frame of a participant's audio. Audio is child data: its `repr` shows the size only."""

    track: str
    seq: int
    at_ms: float
    pcm: bytes = field(repr=False)

    def __repr__(self) -> str:
        return f"<AudioFrame track={self.track} seq={self.seq} size={len(self.pcm)}>"


@dataclass(frozen=True)
class RoomLost:
    """The room's connection is gone (or could not be made). `011` hands back to the teacher (FAC-P2, FAC-P4)."""

    code: str

    def __post_init__(self) -> None:
        if self.code not in ROOM_LOST_CODES:
            raise ValueError("a room is lost for one of a fixed set of reasons")


@dataclass(frozen=True)
class TrackLost:
    track: str
    code: str

    def __post_init__(self) -> None:
        require_id(self.track, "a track id")
        if self.code not in TRACK_LOST_CODES:
            raise ValueError("a track is lost for one of a fixed set of reasons")


@dataclass(frozen=True)
class SpeakFailed:
    code: str

    def __post_init__(self) -> None:
        if self.code not in SPEAK_FAILED_CODES:
            raise ValueError("speech fails for one of a fixed set of reasons")


# --- the budget ----------------------------------------------------------------------------------------------------------------


class Segment(Enum):
    FLOOR_DECISION = "floor_decision"
    INVITATION_TEXT = "invitation_text"
    OUTPUT_GUARD = "output_guard"
    SYNTHESIS = "synthesis"
    TRANSPORT = "transport"


class Variant(Enum):
    PREAPPROVED = "preapproved"
    WORDED = "worded"


SPAN_OF: Final[Mapping[Segment, str]] = {
    Segment.FLOOR_DECISION: "room.floor_decision",
    Segment.INVITATION_TEXT: "room.invitation_text",
    Segment.OUTPUT_GUARD: "room.output_guard",
    Segment.SYNTHESIS: "room.synthesis",
    Segment.TRANSPORT: "room.transport",
}
"""The span of each segment (`domain.telemetry.SPANS`)."""


@dataclass(frozen=True)
class LatencyBudget:
    """The budget of an invitation after a floor change, and of a floor yield, in milliseconds (p95)."""

    floor_decision_ms: int = 50
    text_preapproved_ms: int = 100
    text_worded_ms: int = 1200
    output_guard_ms: int = 150
    synthesis_ms: int = 400
    transport_ms: int = 300
    end_to_end_preapproved_ms: int = 1000
    end_to_end_worded_ms: int = 2500
    floor_yield_ms: int = 800

    def __post_init__(self) -> None:
        for name, value in self.__dict__.items():
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} is a positive number of milliseconds")
        for variant in Variant:
            if self.segments_sum_ms(variant) > self.end_to_end_ms(variant):
                raise ValueError(f"the segments of a {variant.value} invitation do not fit its end-to-end bound")

    def segment_ms(self, segment: Segment, variant: Variant) -> int:
        if segment is Segment.INVITATION_TEXT:
            return self.text_worded_ms if variant is Variant.WORDED else self.text_preapproved_ms
        return {
            Segment.FLOOR_DECISION: self.floor_decision_ms,
            Segment.OUTPUT_GUARD: self.output_guard_ms,
            Segment.SYNTHESIS: self.synthesis_ms,
            Segment.TRANSPORT: self.transport_ms,
        }[segment]

    def end_to_end_ms(self, variant: Variant) -> int:
        return self.end_to_end_worded_ms if variant is Variant.WORDED else self.end_to_end_preapproved_ms

    def segments_sum_ms(self, variant: Variant) -> int:
        return sum(self.segment_ms(segment, variant) for segment in Segment)


BUDGET: Final = LatencyBudget()


def is_late(elapsed_ms: float, variant: Variant, budget: LatencyBudget = BUDGET) -> bool:
    """Whether an invitation has outlived its end-to-end bound. The domain does not wait for it: it releases the turn (`011` FAC-I2)."""
    return elapsed_ms > budget.end_to_end_ms(variant)


# --- measurement ---------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class InvitationSample:
    """One invitation: the variant, how long each segment took, and the time from the floor change to the first audio."""

    variant: Variant
    segments: Mapping[Segment, float]
    total_ms: float

    def __post_init__(self) -> None:
        if not isinstance(self.variant, Variant) or not all(isinstance(s, Segment) for s in self.segments):
            raise ValueError("a sample has a variant and the segments of the budget")
        if any(not (isinstance(v, int | float) and v >= 0) for v in (*self.segments.values(), self.total_ms)):
            raise ValueError("a duration is a non-negative number of milliseconds")


@dataclass(frozen=True)
class YieldSample:
    """One floor yield: a teacher's voice onset to Lumi's silence."""

    ms: float

    def __post_init__(self) -> None:
        if not (isinstance(self.ms, int | float) and self.ms >= 0):
            raise ValueError("a duration is a non-negative number of milliseconds")


def percentile(values: Sequence[float], q: float = 95.0) -> float | None:
    """Nearest rank: the smallest value that at least q percent of the values do not exceed. None for no values."""
    if not values:
        return None
    if not 0 < q <= 100:
        raise ValueError("a percentile is above 0 and at most 100")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)]


@dataclass(frozen=True)
class Finding:
    code: str  # segment-over-budget, end-to-end-over-budget, floor-yield-over-budget
    subject: str  # the segment's value, the variant's value or `floor_yield`
    observed_ms: float
    budget_ms: int


@dataclass(frozen=True)
class LatencyReport:
    """What `007`'s `group-floor` benchmark reads: counts, p95 in milliseconds and the findings. Nothing else."""

    invitations: Mapping[Variant, int]
    segment_p95_ms: Mapping[tuple[Variant, Segment], float]
    end_to_end_p95_ms: Mapping[Variant, float]
    floor_yields: int
    floor_yield_p95_ms: float | None
    findings: tuple[Finding, ...]

    @property
    def within_budget(self) -> bool:
        return not self.findings

    def as_dict(self) -> dict[str, object]:
        return {
            "invitations": {v.value: n for v, n in self.invitations.items()},
            "segment_p95_ms": {f"{v.value}.{s.value}": ms for (v, s), ms in sorted(self.segment_p95_ms.items(), key=lambda i:
            (i[0][0].value, i[0][1].value))},
            "end_to_end_p95_ms": {v.value: ms for v, ms in self.end_to_end_p95_ms.items()},
            "floor_yields": self.floor_yields,
            "floor_yield_p95_ms": self.floor_yield_p95_ms,
            "findings": [{"code": f.code, "subject": f.subject, "observed_ms": f.observed_ms, "budget_ms": f.budget_ms} for f in
            self.findings],
        }


def evaluate(
    invitations: Sequence[InvitationSample], yields: Sequence[YieldSample] = (), budget: LatencyBudget = BUDGET
) -> LatencyReport:
    """The p95 of every segment and of the end to end, per variant, and of the floor yield, against the budget. A bound exceeded is a
    finding
    (a finding of the benchmark, not a silent degradation); a variant or a measure with no sample has no p95 and no finding."""
    counts: dict[Variant, int] = {}
    segment_p95: dict[tuple[Variant, Segment], float] = {}
    total_p95: dict[Variant, float] = {}
    findings: list[Finding] = []
    for variant in Variant:
        chosen = [s for s in invitations if s.variant is variant]
        if not chosen:
            continue
        counts[variant] = len(chosen)
        for segment in Segment:
            observed = percentile([s.segments[segment] for s in chosen if segment in s.segments])
            if observed is None:
                continue
            segment_p95[(variant, segment)] = observed
            if observed > budget.segment_ms(segment, variant):
                findings.append(Finding("segment-over-budget", f"{variant.value}.{segment.value}", observed, budget.segment_ms(segment,
                variant)))
        total = percentile([s.total_ms for s in chosen])
        assert total is not None
        total_p95[variant] = total
        if total > budget.end_to_end_ms(variant):
            findings.append(Finding("end-to-end-over-budget", variant.value, total, budget.end_to_end_ms(variant)))
    yield_p95 = percentile([y.ms for y in yields])
    if yield_p95 is not None and yield_p95 > budget.floor_yield_ms:
        findings.append(Finding("floor-yield-over-budget", "floor_yield", yield_p95, budget.floor_yield_ms))
    return LatencyReport(counts, segment_p95, total_p95, len(yields), yield_p95, tuple(findings))
