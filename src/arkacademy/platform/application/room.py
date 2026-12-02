"""The room transport port and the measurement of its latency budget (specs/009-platform FR-PLT-16, FR-PLT-17, PLT-D28, PLT-D29;
contracts/room-transport.md).

`RoomTransport.join` makes Lumi one outbound voice in a room: `RoomConnection.audio_tracks` says who is there and which audio tracks exist
(a hint of the active speaker is never attribution), `read` is the only subscription there is and gives audio, `speak` is the one
outbound voice
(a second one is refused: `SpeakFailed("already_speaking")`) and gives a handle that can be cut, `yield_floor` stops at once, `leave`
goes. **No
method reaches a video track.** A failure is a typed result (`RoomLost`, `TrackLost`, `SpeakFailed`), never an exception: `011` hands
back to the
teacher on `RoomLost`. The reference implementation is `adapters.fake_room.FakeRoomTransport`; no real adapter is written until the owner
names
the conference platform (PLT-Q13).

`LatencyMeter` measures the budget: an invitation is a span with a span per segment, a floor yield is a span, and each is an observation
with
allow-listed attributes (ids, enums, milliseconds: PLT-P1), so the budget is measured and never inferred. A bound exceeded is counted
(`room.over_budget`) and shows in `report()`, which is what `007`'s `group-floor` benchmark reads.

`class_invitation_route` is the model gateway route of a model-worded invitation, whose timeout is the budget's invitation-text segment
(PLT-D21).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Protocol

from arkacademy.shared.clock import Clock

from ..domain.room_transport import (
    BUDGET,
    SPAN_OF,
    AudioFrame,
    InvitationSample,
    LatencyBudget,
    LatencyReport,
    RoomLost,
    RoomRef,
    Segment,
    SpeakFailed,
    TrackEvent,
    TrackLost,
    Variant,
    YieldSample,
    evaluate,
)
from ..domain.routes import NO_THINKING_OFF, Route
from .telemetry import SpanScope, Telemetry

__all__ = ["InvitationMeasure", "LatencyMeter", "RoomConnection", "RoomTransport", "SpeakHandle", "Speakable", "class_invitation_route"]

MS = 1000.0


class Speakable(Protocol):
    """What speech accepts: a committed utterance (`001`'s `SpeakableUtterance` is one). The port needs its hash and nothing else; the
    text is
    the adapter's to synthesize, never to log."""

    @property
    def text_hash(self) -> str: ...


class SpeakHandle(Protocol):
    @property
    def active(self) -> bool:
        """Whether Lumi's voice is still audible in the room."""

    def cut(self) -> None:
        """Stop speaking: the voice is silent once the outbound buffer has drained (within the floor-yield bound)."""


class RoomConnection(Protocol):
    def audio_tracks(self) -> AsyncIterator[TrackEvent]: ...

    def read(self, track: str) -> AsyncIterator[AudioFrame | TrackLost]:
        """An audio track of the room: the only thing that can be subscribed to. A track that is not audio, is gone or unknown gives a
        `TrackLost` and ends."""

    def speak(self, utterance: Speakable, room: str) -> SpeakHandle | SpeakFailed: ...

    def yield_floor(self, room: str) -> None: ...

    def leave(self) -> None: ...


class RoomTransport(Protocol):
    def join(self, room: RoomRef, role: str) -> RoomConnection | RoomLost:
        """Lumi joins as the facilitator, one outbound voice; there is no other role."""


# --- the measurement -----------------------------------------------------------------------------------------------------------


class InvitationMeasure:
    """One invitation being measured: the segments are timed inside it, and its own time is the floor change to the first audio."""

    def __init__(self, meter: LatencyMeter, class_id: str, room_id: str, variant: Variant) -> None:
        self._meter, self._class_id, self._room_id, self.variant = meter, class_id, room_id, variant
        self.segments: dict[Segment, float] = {}

    @contextmanager
    def segment(self, segment: Segment) -> Iterator[None]:
        meter = self._meter
        started = meter.clock.monotonic()
        with meter.span(SPAN_OF[segment], self._class_id, self._room_id, stage=segment, kind=self.variant):
            yield
        elapsed = round((meter.clock.monotonic() - started) * MS, 3)
        self.segments[segment] = elapsed
        meter.observe_segment(segment, self.variant, elapsed, self._class_id, self._room_id)


class LatencyMeter:
    def __init__(self, telemetry: Telemetry, clock: Clock, budget: LatencyBudget = BUDGET) -> None:
        self._telemetry = telemetry
        self.clock = clock
        self.budget = budget
        self.invitations: list[InvitationSample] = []
        self.yields: list[YieldSample] = []

    def span(self, name: str, class_id: str, room_id: str, **labels: object) -> SpanScope:
        t = self._telemetry
        return t.span(name, t.attrs(class_id=class_id, room_id=room_id, **labels), node=name)

    def observe_segment(self, segment: Segment, variant: Variant, ms: float, class_id: str, room_id: str) -> None:
        t = self._telemetry
        t.observe("room.segment_ms", ms, t.attrs(class_id=class_id, room_id=room_id, stage=segment, kind=variant))
        if ms > self.budget.segment_ms(segment, variant):
            t.count("room.over_budget", t.attrs(class_id=class_id, room_id=room_id, stage=segment, kind=variant))

    @contextmanager
    def invitation(self, class_id: str, room_id: str, *, variant: Variant) -> Iterator[InvitationMeasure]:
        """Measure one invitation from the floor change that the domain decided to the first audio reaching a participant. The sample is
        recorded when the block ends, whether or not it raised: an invitation that failed has no audio and is not a sample."""
        measure = InvitationMeasure(self, class_id, room_id, variant)
        started = self.clock.monotonic()
        with self.span("room.invitation", class_id, room_id, kind=variant):
            yield measure
        total = round((self.clock.monotonic() - started) * MS, 3)
        self.invitations.append(InvitationSample(variant, dict(measure.segments), total))
        t = self._telemetry
        t.observe("room.invitation_ms", total, t.attrs(class_id=class_id, room_id=room_id, kind=variant))
        if total > self.budget.end_to_end_ms(variant):
            t.count("room.over_budget", t.attrs(class_id=class_id, room_id=room_id, kind=variant))

    @contextmanager
    def floor_yield(self, class_id: str, room_id: str) -> Iterator[None]:
        """Measure a floor yield: from a teacher's voice onset to Lumi's silence."""
        started = self.clock.monotonic()
        with self.span("room.floor_yield", class_id, room_id):
            yield
        elapsed = round((self.clock.monotonic() - started) * MS, 3)
        self.yields.append(YieldSample(elapsed))
        t = self._telemetry
        t.observe("room.floor_yield_ms", elapsed, t.attrs(class_id=class_id, room_id=room_id))
        if elapsed > self.budget.floor_yield_ms:
            t.count("room.over_budget", t.attrs(class_id=class_id, room_id=room_id))

    def report(self) -> LatencyReport:
        return evaluate(self.invitations, self.yields, self.budget)


def class_invitation_route(entry_hash: str, budget: LatencyBudget = BUDGET, *, model: str = "claude-haiku-5-5") -> Route:
    """The route of a model-worded invitation: its timeout is the budget's invitation-text segment (1.2 s), the connection's a third of
    it, the
    system prompt's stable prefix (the plan and the activity) is cached, nothing is structured and no thinking is asked for (the lowest
    effort on a model that cannot do without it). The default model is a
    placeholder until the group benchmark (`007` `group-floor`) chooses one; a group prompt holds no child's record (PLT-P2 S6) but its
    nickname
    and the room's words are still a processor's input, so the guardian's permit of purpose `class-model` is asked (`004` FAM-D32)."""
    text_s = budget.text_worded_ms / MS
    thinking_off = model not in NO_THINKING_OFF  # a model that cannot run without thinking is asked for the lowest effort instead
    return Route(
        name="facilitation.invite", model=model, entry_hash=entry_hash, effort=None if thinking_off else "low",
        thinking_off=thinking_off, max_tokens=160, timeout_s=text_s,
        connect_timeout_s=round(text_s / 3, 3), cache=True, child_data=True, purpose="class-model",
    )
