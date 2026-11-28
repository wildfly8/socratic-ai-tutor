"""Audio retention under the `audio` scope (006-voice FR-VOX-7, VOX-D6, invariant VOX-I3).

Every write opens its own gate transaction and reads the scope there; the answer is never cached, because a guardian can
take the scope away in the middle of a lesson. A connection whose scope was not granted at connect gets the null store,
which cannot write at all (an optimization: the transaction check alone carries the invariant).
"""

from __future__ import annotations

from ..application.ports import AudioGate, AudioNotPermitted, AudioSink, ObjectStore
from ..domain.audio import AUDIO_SCOPE, RETENTION_DAYS, AudioSegment


class AudioStore:
    def __init__(self, gate: AudioGate, objects: ObjectStore) -> None:
        self._gate = gate
        self._objects = objects

    def write(self, segment: AudioSegment) -> None:
        with self._gate.transaction() as token:
            if not (token.consent_granted and AUDIO_SCOPE in token.scopes):
                raise AudioNotPermitted("the audio scope is not granted")
            key = f"audio/{segment.session_id}/{segment.connection_id}/{segment.index}"
            self._objects.put(key, segment.pcm16, expires_in_days=RETENTION_DAYS)


class NullAudioStore:
    """Writes nothing, ever."""

    def write(self, segment: AudioSegment) -> None:
        return None


def audio_store_for(gate: AudioGate, objects: ObjectStore, *, granted_at_connect: bool) -> AudioSink:
    return AudioStore(gate, objects) if granted_at_connect else NullAudioStore()
