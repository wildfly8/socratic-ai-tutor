"""The latency harness: the budget of `contracts/room-transport.md` measured on the fake room (specs/009-platform FR-PLT-17, SC-PLT-8;
T063).

`run_group_floor` plays invitations and floor yields on a `FakeRoomTransport` whose clock is virtual, through `LatencyMeter`: each
segment of an
invitation takes the time the script says (the floor decision, the invitation text, the output guard, the first chunk of synthesis), the
transport's
segment is what the fake's `speak` takes to reach a listener, and a floor yield is the time from a teacher's voice onset to the fake's
silence. The report is
what `007`'s `group-floor` benchmark reads; a real adapter is measured the same way with real durations (the segments' durations come
from the spans of
the real pipeline). The harness waits for nothing: it moves the virtual clock.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..application.room import LatencyMeter
from ..domain.room_transport import LatencyReport, RoomLost, RoomRef, Segment, SpeakFailed, Variant
from .fake_room import FakeRoomTransport

__all__ = ["Durations", "FakeUtterance", "run_group_floor"]


@dataclass(frozen=True)
class FakeUtterance:
    """A committed utterance as the port needs it: a hash. The text is never held."""

    text_hash: str


@dataclass(frozen=True)
class Durations:
    """How long the segments of one invitation take, in milliseconds."""

    floor_decision_ms: float = 5.0
    text_ms: float = 40.0
    output_guard_ms: float = 60.0
    synthesis_ms: float = 250.0


def run_group_floor(
    transport: FakeRoomTransport,
    meter: LatencyMeter,
    room: RoomRef,
    invitations: Sequence[tuple[Variant, Durations]],
    *,
    yields: int = 0,
) -> LatencyReport:
    """Join, play `invitations` (each speech runs to its end before the next), then `yields` floor yields (a speech that a teacher cuts),
    leave, and
    report. A room that cannot be joined or an utterance that cannot be spoken is a failure of the harness's script, not a measurement:
    it raises."""
    connection = transport.join(room, "facilitator")
    if isinstance(connection, RoomLost):
        raise RuntimeError("the harness could not join the room")
    clock = transport.clock
    try:
        for number, (variant, durations) in enumerate(invitations):
            with meter.invitation(room.class_id, room.room_id, variant=variant) as invitation:
                for segment, ms in (
                    (Segment.FLOOR_DECISION, durations.floor_decision_ms),
                    (Segment.INVITATION_TEXT, durations.text_ms),
                    (Segment.OUTPUT_GUARD, durations.output_guard_ms),
                    (Segment.SYNTHESIS, durations.synthesis_ms),
                ):
                    with invitation.segment(segment):
                        clock.advance(ms / 1000.0)
                with invitation.segment(Segment.TRANSPORT):
                    handle = connection.speak(FakeUtterance(f"{number:064x}"), room.room_id)
                    if isinstance(handle, SpeakFailed):
                        raise RuntimeError("the harness could not speak")
                    clock.advance(max(0.0, handle.first_audio_ms - clock.monotonic() * 1000.0) / 1000.0)
            clock.advance(max(0.0, handle.ends_ms - clock.monotonic() * 1000.0) / 1000.0)
        for number in range(yields):
            handle = connection.speak(FakeUtterance(f"{number + len(invitations):064x}"), room.room_id)
            if isinstance(handle, SpeakFailed):
                raise RuntimeError("the harness could not speak")
            clock.advance(0.5)  # a teacher starts to speak half a second into Lumi's sentence
            with meter.floor_yield(room.class_id, room.room_id):
                connection.yield_floor(room.room_id)
                clock.advance(max(0.0, handle.silent_at_ms - clock.monotonic() * 1000.0) / 1000.0)
    finally:
        connection.leave()
    return meter.report()
