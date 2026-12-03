"""Vendor-neutral recognition results (006-voice FR-VOX-3, VOX-D10).

Confidences here are the vendor's own, in [0, 1], and not yet calibrated: calibration curves come from the speech
bake-off (VOX-D10) and are applied before `001-tutoring` grades an answer. A hypothesis without a confidence never
exists in this model, so nothing downstream can mistake an unknown confidence for a high one (constitution X).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum

MAX_KEYTERMS = 50
MAX_KEYTERM_CHARS = 100


class RecognitionStatus(Enum):
    RECOGNIZED = "recognized"  # at least one usable hypothesis
    NO_MATCH = "no_match"  # speech was heard, but nothing usable was recognized
    SILENCE = "silence"  # no speech at the start of the audio
    NOISE = "noise"  # noise or babble only


@dataclass(frozen=True)
class Hypothesis:
    lexical: str = field(repr=False)  # the words as recognized, without punctuation: what the matcher compares
    display: str = field(repr=False)  # the punctuated form: what a transcript shows after edge redaction
    vendor_confidence: float  # as reported by the vendor, in [0, 1]; not calibrated (VOX-D10)

    def __post_init__(self) -> None:
        if not self.lexical.strip():
            raise ValueError("a hypothesis has words")
        if not 0.0 <= self.vendor_confidence <= 1.0:  # NaN fails this comparison too
            raise ValueError("vendor_confidence lies in [0, 1]")


@dataclass(frozen=True)
class Recognition:
    status: RecognitionStatus
    hypotheses: tuple[Hypothesis, ...]  # best first; empty unless RECOGNIZED
    language: str  # the locale the audio was recognized in
    offset_ms: int | None = None
    duration_ms: int | None = None
    dropped: int = 0  # vendor alternatives dropped for lacking words or a valid confidence
    biased: bool = False  # the vendor applied the keyterms it was given; a capability it did not use is never claimed

    def __post_init__(self) -> None:
        if (self.status is RecognitionStatus.RECOGNIZED) != bool(self.hypotheses):
            raise ValueError("hypotheses exist exactly when the status is RECOGNIZED")
        confidences = [h.vendor_confidence for h in self.hypotheses]
        if confidences != sorted(confidences, reverse=True):
            raise ValueError("hypotheses are ordered best first")
        if len({h.lexical for h in self.hypotheses}) != len(self.hypotheses):
            raise ValueError("each recognized wording appears once")
        if self.dropped < 0:
            raise ValueError("dropped counts alternatives")

    @property
    def best(self) -> Hypothesis | None:
        return self.hypotheses[0] if self.hypotheses else None


def keyterms_of(terms: Iterable[str]) -> tuple[str, ...]:
    """The keyterms a vendor may be biased toward: trimmed, without repeats, in order, within the bounds of the protocol."""
    if isinstance(terms, (str, bytes)):
        raise ValueError("keyterms are a list of strings")
    kept: list[str] = []
    for term in terms:
        if not isinstance(term, str) or not term.strip() or len(term.strip()) > MAX_KEYTERM_CHARS:
            raise ValueError(f"a keyterm is a non-empty string of at most {MAX_KEYTERM_CHARS} characters")
        if term.strip() not in kept:
            kept.append(term.strip())
        if len(kept) > MAX_KEYTERMS:
            raise ValueError(f"at most {MAX_KEYTERMS} keyterms")
    return tuple(kept)
