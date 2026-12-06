"""Audio kept for quality review under the `audio` scope (006-voice FR-VOX-7, VOX-D6, VOX-I3)."""

from __future__ import annotations

import math
from dataclasses import dataclass

AUDIO_SCOPE = "audio"
RETENTION_DAYS = 30
SAMPLE_RATE = 16_000  # the tablet streams 16 kHz mono PCM (FR-VOX-1)
MAX_UTTERANCE_SECONDS = 60  # a longer utterance is cut: learners answer in seconds, and vendors cap request length


@dataclass(frozen=True)
class AudioSegment:
    """One utterance of the learner's speech: 16 kHz, 16-bit mono PCM. Never logged, never put in telemetry."""

    session_id: str
    connection_id: str
    index: int
    pcm16: bytes
    captured_at: float

    def __post_init__(self) -> None:
        if not (self.session_id and self.connection_id):
            raise ValueError("a segment belongs to a session and a connection")
        if isinstance(self.index, bool) or not isinstance(self.index, int) or self.index < 0:
            raise ValueError("index is a non-negative integer")
        if not self.pcm16 or len(self.pcm16) % 2:
            raise ValueError("16-bit PCM has a positive, even number of bytes")
        if not (isinstance(self.captured_at, (int, float)) and math.isfinite(self.captured_at)):
            raise ValueError("captured_at is a finite time")

    def __repr__(self) -> str:  # the audio itself stays out of every log line
        return f"AudioSegment(session={self.session_id!r}, connection={self.connection_id!r}, index={self.index}, bytes={len(self.pcm16)})"
