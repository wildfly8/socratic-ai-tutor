"""Room audio retention (006-voice VOX-I3, room extension; VOX-D28): in a file of its own so that the 1:1 store stays as built."""

from __future__ import annotations

from ..application.ports import AudioNotPermitted, ObjectStore, RoomAudioSink
from ..application.room_ports import ClassAudioGate
from ..domain.audio import AUDIO_SCOPE, RETENTION_DAYS, RoomAudioSegment
from .audio_store import ChildObjectStore

# --- room audio (VOX-I3, room extension; VOX-D28) -----------------------------------------------------------------------------


class RoomAudioStore:
    """Writes a room segment only with the `audio` scope of every child whose voice it may carry: one token per holder, taken in one
    transaction of the class gate (the holders' gate rows share-locked in ascending id order, `004` FAM-D29, FAM-D32), and the write is
    made inside it. One scope that is not granted, or one holder whose token is missing, refuses the whole write. Each holder gets its
    own copy under its own prefix, so that deleting one child removes that child's part of every mixed segment (FAM-D10)."""

    def __init__(self, gate: ClassAudioGate, objects: ObjectStore) -> None:
        self._gate = gate
        self._objects = objects

    def write(self, segment: RoomAudioSegment) -> None:
        with self._gate.transaction(segment.holders) as tokens:
            if len(tokens) != len(segment.holders) or not all(t.consent_granted and AUDIO_SCOPE in t.scopes for t in tokens):
                raise AudioNotPermitted("the audio scope is not granted for every child the segment may carry")
            key = f"audio/room/{segment.class_id}/{segment.room_connection_id}/{segment.track_id}/{segment.index}"
            for holder in segment.holders:
                ChildObjectStore(self._objects, holder).put(key, segment.pcm16, expires_in_days=RETENTION_DAYS)


class NullRoomAudioStore:
    """Writes nothing, ever: what a room gets unless the owner has allowed retention (VOX-D28, VOX-Q14)."""

    def write(self, segment: RoomAudioSegment) -> None:
        return None


def room_audio_store_for(gate: ClassAudioGate, objects: ObjectStore, *, retention_allowed: bool) -> RoomAudioSink:
    """The January build calls this with `retention_allowed=False` for every room (VOX-D28)."""
    return RoomAudioStore(gate, objects) if retention_allowed else NullRoomAudioStore()
