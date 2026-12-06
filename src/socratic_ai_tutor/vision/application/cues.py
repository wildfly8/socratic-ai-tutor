"""The cue function (010-vision FR-VIS-6, VIS-D5): from observations to the two cues `001` may receive after the gate opens.

Pure: the same observations, time and configuration give the same cues, in the same order. It reads only the kind, the
label, the confidence and the frame time of an observation, so a cue can say no more than the observations did, and none names
a mind. The thresholds are not defaults. They come from the capability benchmark of the exact partner configuration (EVL-I6)
and are required, so that nothing uncalibrated acts by accident.

An *attention cue* needs a look-away that is current and held: the latest frame shows `gaze_off_screen` at or above
`min_confidence`, and walking back, every earlier frame does too, no two frames more than `max_gap_s` apart (a lost frame is
not evidence), until the run has lasted `hold_s`. A frame with other observations and no qualifying look-away breaks the run:
the learner is looking back, or the partner is not sure. The cue keeps being offered while the look-away lasts, with the same
`since`, so a consumer acts once per `since`. An *object cue* needs an `object_shown` observation at or above `min_confidence`
no older than `max_gap_s`; each label gives its latest and strongest.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..contracts import AttentionCheckSuggested, Cue, ObjectShown
from ..domain.observation import Observation, ObservationKind, finite_float


@dataclass(frozen=True, kw_only=True)
class CueConfig:
    """What a cue needs, all from the capability benchmark: there is no default for any of it."""

    min_confidence: float  # an observation below it is not evidence for a cue
    hold_s: float  # how long a look-away must be observed before a check-in may be suggested
    max_gap_s: float  # the longest silence between two frames that still counts as the same look-away, and as "just now"

    def __post_init__(self) -> None:
        minimum, hold, gap = finite_float(self.min_confidence), finite_float(self.hold_s), finite_float(self.max_gap_s)
        if minimum is None or not 0.0 <= minimum <= 1.0:
            raise ValueError("min_confidence is a number in [0, 1]")
        if hold is None or not hold > 0:
            raise ValueError("hold_s is a positive number of seconds")
        if gap is None or not gap > 0:
            raise ValueError("max_gap_s is a positive number of seconds")


Sighting = tuple[float, list[Observation]]  # the time of a camera frame and what the partner saw in it (no pixels here)


def cues(observations: Sequence[Observation], *, now: float, config: CueConfig) -> tuple[Cue, ...]:
    """The cues the observations justify at `now`: the attention cue first, then one object cue per label, by label."""
    seconds = finite_float(now)
    if seconds is None:
        raise ValueError("now is a finite number of seconds")
    frames = _frames(observations, seconds)
    found: list[Cue] = []
    attention = _attention(frames, seconds, config)
    if attention is not None:
        found.append(attention)
    found.extend(_objects(frames, seconds, config))
    return tuple(found)


def _frames(observations: Sequence[Observation], now: float) -> list[Sighting]:
    """The observations grouped by the frame they came from, oldest first; a frame that has not happened yet is not seen."""
    by_time: dict[float, list[Observation]] = {}
    for observation in observations:
        if observation.provenance.frame_time <= now:
            by_time.setdefault(observation.provenance.frame_time, []).append(observation)
    return [(time, by_time[time]) for time in sorted(by_time)]


def _gaze(frame: Sighting, config: CueConfig) -> float | None:
    """The best confidence with which this frame shows the gaze off screen, if it does so confidently enough."""
    confidences = [
        o.confidence for o in frame[1] if o.kind is ObservationKind.GAZE_OFF_SCREEN and o.confidence >= config.min_confidence
    ]
    return max(confidences) if confidences else None


def _attention(frames: list[Sighting], now: float, config: CueConfig) -> AttentionCheckSuggested | None:
    if not frames or now - frames[-1][0] > config.max_gap_s:
        return None
    confidence = _gaze(frames[-1], config)
    if confidence is None:
        return None
    last = since = frames[-1][0]
    for frame in reversed(frames[:-1]):
        gaze = _gaze(frame, config)
        if gaze is None or since - frame[0] > config.max_gap_s:
            break
        since, confidence = frame[0], min(confidence, gaze)
    if last - since < config.hold_s:
        return None
    return AttentionCheckSuggested(confidence=confidence, since=since, held_s=last - since)


def _objects(frames: list[Sighting], now: float, config: CueConfig) -> list[Cue]:
    best: dict[str, tuple[float, float]] = {}  # label -> (time, confidence) of its latest, strongest observation
    for time, frame in frames:
        if now - time > config.max_gap_s:
            continue
        for observation in frame:
            label = observation.label  # an object observation always names a label
            if observation.kind is ObservationKind.OBJECT_SHOWN and label is not None and observation.confidence >= config.min_confidence:
                candidate = (time, observation.confidence)
                best[label] = max(candidate, best.get(label, candidate))
    return [ObjectShown(label, confidence, time) for label, (time, confidence) in sorted(best.items())]
