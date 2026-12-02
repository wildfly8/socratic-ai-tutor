"""`Attribution`: who a final utterance of a room is credited to, and why not (006-voice VOX-I4, VOX-D23).

`Known(participant, source, confidence)` or `Unattributed(reason)`. The shape is pinned against `011-facilitation`'s own value
of the same name by a contract test (FAC-I6); the meaning, and the only rule that produces one, is `RoomConnection.finalize`.
The diarizer's output is here too: anonymous clusters with confidences, never a voiceprint (VOX-D24).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum


class Source(Enum):
    TRACK = "Track"  # the participant is the owner of the track the audio came from
    DIARIZATION = "Diarization"  # the participant is the binding of the segment's cluster


class Reason(Enum):
    LOW_CONFIDENCE = "LowConfidence"
    OVERLAP = "Overlap"
    UNKNOWN_SPEAKER = "UnknownSpeaker"
    MIXED_TRACK_UNBOUND = "MixedTrackUnbound"


def is_unit_interval(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0.0 <= value <= 1.0


@dataclass(frozen=True)
class Known:
    participant: str
    source: Source
    confidence: float

    def __post_init__(self) -> None:
        if not isinstance(self.participant, str) or not self.participant.strip():
            raise ValueError("a participant is a non-empty string")
        if not isinstance(self.source, Source):
            raise ValueError("source is a Source")
        if not is_unit_interval(self.confidence):
            raise ValueError("confidence lies in [0, 1]")


@dataclass(frozen=True)
class Unattributed:
    reason: Reason

    def __post_init__(self) -> None:
        if not isinstance(self.reason, Reason):
            raise ValueError("reason is a Reason")


Attribution = Known | Unattributed


@dataclass(frozen=True)
class Cluster:
    """One anonymous speaker a diarizer separated on a shared track. `cluster_id` is ⊥ for a voice it could not cluster."""

    cluster_id: str | None
    confidence: float

    def __post_init__(self) -> None:
        if self.cluster_id is not None and (not isinstance(self.cluster_id, str) or not self.cluster_id.strip()):
            raise ValueError("a cluster id is a non-empty string or nothing")
        if not is_unit_interval(self.confidence):
            raise ValueError("confidence lies in [0, 1]")


@dataclass(frozen=True)
class Diarization:
    """What a `Diarizer` said about one segment: its clusters, and whether it saw speakers overlap."""

    clusters: tuple[Cluster, ...]
    overlap: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.overlap, bool):
            raise ValueError("overlap is a boolean")
        if not all(isinstance(c, Cluster) for c in self.clusters):
            raise ValueError("clusters are Cluster values")
