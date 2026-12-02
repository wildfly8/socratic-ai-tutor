"""The real-time room transport as `006-voice`, `011-facilitation` and `007-evaluation` use it (specs/009-platform FR-PLT-16, FR-PLT-17,
PLT-D28,
PLT-D29; contracts/room-transport.md): the port (`RoomTransport`, `RoomConnection`, `SpeakHandle`, `Speakable`), what it speaks of
(`RoomRef`, `DeviceGroup`,
the track events, `AudioFrame`), its typed failures (`RoomLost`, `TrackLost`, `SpeakFailed`), and the latency budget with its report
(`BUDGET`,
`LatencyBudget`, `LatencyReport`, `evaluate`). The reference implementation, `platform.adapters.fake_room.FakeRoomTransport`, is for
tests and is imported
by them; no source file of another context imports an adapter.
"""

from arkacademy.platform.application.room import RoomConnection, RoomTransport, Speakable, SpeakHandle
from arkacademy.platform.domain.room_transport import (
    BUDGET,
    FACILITATOR,
    ActiveSpeaker,
    AudioFrame,
    DeviceGroup,
    Finding,
    InvitationSample,
    LatencyBudget,
    LatencyReport,
    ParticipantJoined,
    ParticipantLeft,
    RoomLost,
    RoomRef,
    Segment,
    SpeakFailed,
    TrackEnded,
    TrackEvent,
    TrackKind,
    TrackLost,
    TrackPublished,
    Variant,
    YieldSample,
    admit,
    evaluate,
    is_late,
)

__all__ = [
    "BUDGET", "FACILITATOR", "ActiveSpeaker", "AudioFrame", "DeviceGroup", "Finding", "InvitationSample", "LatencyBudget", "LatencyReport",
    "ParticipantJoined", "ParticipantLeft", "RoomConnection", "RoomLost", "RoomRef", "RoomTransport", "Segment", "SpeakFailed",
    "SpeakHandle", "Speakable",
    "TrackEnded", "TrackEvent", "TrackKind", "TrackLost", "TrackPublished", "Variant", "YieldSample", "admit", "evaluate", "is_late",
]
