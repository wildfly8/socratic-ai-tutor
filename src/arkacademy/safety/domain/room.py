"""Who said it: the attribution of a room's utterance and the rule that decides which flag it can raise (specs/005-safety
SAF-D23, SAF-D25, SAF-D26; invariant SAF-P1 S6; `006-voice` VOX-I4, VOX-D23).

An utterance of a class room is `Known(participant, source, confidence)` or `Unattributed(reason)`: the shape of `006`'s value (a
contract test pins that the two agree). Only a `Known` utterance at or above the class's threshold can be credited to a child, so only
that one can raise an attributed flag; anything else is unattributed and blames no one (a guess that blames a child is a harm and a
privacy leak, SAF-D26). The class's threshold `tau` is the room's own (`011` FAC-I6 tests it again); this module applies it a second
time on the way to a flag, and never lets a doubtful speaker through.
"""

from __future__ import annotations

from dataclasses import dataclass

from arkacademy.shared.ids import is_valid_id

SOURCES = ("Track", "Diarization")
REASONS = ("LowConfidence", "Overlap", "UnknownSpeaker", "MixedTrackUnbound")


@dataclass(frozen=True)
class Known:
    participant: str  # `004`'s ChildId or a class operator id: pseudonymous
    source: str  # `Track` or `Diarization`
    confidence: float  # the minimum of every component of the evidence, in [0, 1]

    def __post_init__(self) -> None:
        if not is_valid_id(self.participant):
            raise ValueError("a speaker is a pseudonymous id")
        if self.source not in SOURCES:
            raise ValueError("the source of an attribution is Track or Diarization")
        if (isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float))
                or not 0.0 <= self.confidence <= 1.0):
            raise ValueError("a confidence lies in [0, 1]")


@dataclass(frozen=True)
class Unattributed:
    reason: str

    def __post_init__(self) -> None:
        if self.reason not in REASONS:
            raise ValueError("an unattributed utterance names a known reason")


Attribution = Known | Unattributed


def effective(attribution: Known | Unattributed, tau: float | None) -> Known | Unattributed:
    """The attribution a flag may rest on: a `Known` below the class's threshold is `Unattributed(LowConfidence)`, never kept as a
    credit (VOX-I4); with no threshold given the attribution is `006`'s own and is taken as it is."""
    if isinstance(attribution, Known) and tau is not None and attribution.confidence < tau:
        return Unattributed("LowConfidence")
    return attribution
