"""Audio retention under the `audio` scope (006-voice FR-VOX-7, VOX-D6, invariant VOX-I3), and its place in the deletion manifest
(FR-VOX-12, VOX-D21).

Every write opens its own gate transaction and reads the scope there; the answer is never cached, because a guardian can
take the scope away in the middle of a lesson. The gate is `004-family`'s own (`AudioGate`, `GateService.audio_gate(learner_id)`): the
token is bound to the transaction and the object is written inside it, so that a revocation, which takes the gate row exclusively,
waits for the write or finds it done. A connection whose scope was not granted at connect gets the null store,
which cannot write at all (an optimization: the transaction check alone carries the invariant).

A learner's audio lives under the learner's own prefix (`LearnerObjectStore`), so that the deletion manifest of `004`'s purge job can remove
a deleted learner's audio and nothing else (`AudioPurgeTarget`, the schema `audio`): idempotent, and refused unless the learner's gate
says `Deleted`, as `002-learner-progress` does.
"""

from __future__ import annotations

from collections.abc import Callable

from socratic_ai_tutor.family.contracts import AudioGate
from socratic_ai_tutor.shared.ids import require_id

from ..application.ports import AudioNotPermitted, AudioSink, ObjectDeleter, ObjectStore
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


# --- the deletion manifest (FR-VOX-12) ---------------------------------------------------------------------------------------


def learner_prefix(learner_id: str) -> str:
    """Where one learner's objects are. The id obeys the rule of every id (no `/`), and the prefix ends with one, so that no learner's
    prefix is the beginning of another's."""
    return f"learners/{require_id(learner_id, 'a learner id')}/"


class LearnerObjectStore:
    """The object store as one learner's audio sees it: every key is under the learner's own prefix."""

    def __init__(self, objects: ObjectStore, learner_id: str) -> None:
        self._objects, self._prefix = objects, learner_prefix(learner_id)

    def put(self, key: str, data: bytes, *, expires_in_days: int) -> None:
        self._objects.put(self._prefix + key, data, expires_in_days=expires_in_days)


class PurgeRefused(Exception):
    """The purge did not happen: the learner's gate does not say `Deleted`. The message is the consent status, a fixed word."""


class AudioPurgeTarget:
    """`family.contracts.PurgeTarget` for the audio of `006-voice` (FAM-D10): `purge(learner_id)` removes the learner's prefix from the
    object store, and may be called again after it has finished."""

    schema = "audio"

    def __init__(self, objects: ObjectDeleter, gate_for: Callable[[str], AudioGate]) -> None:
        self._objects, self._gate_for = objects, gate_for

    def purge(self, learner_id: str) -> None:
        prefix = learner_prefix(learner_id)
        with self._gate_for(learner_id).transaction() as token:  # the gate decides, and nobody can write while it is asked
            if token.consent_status != "deleted":
                raise PurgeRefused(token.consent_status)
            self._objects.delete_prefix(prefix)


def audio_store_for(gate: AudioGate, objects: ObjectStore, *, granted_at_connect: bool) -> AudioSink:
    return AudioStore(gate, objects) if granted_at_connect else NullAudioStore()
