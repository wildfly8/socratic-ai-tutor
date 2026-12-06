"""The only language in which a visual observation may be expressed (010-vision VIS-I1, VIS-D3).

A partner's output is evidence about what the camera saw, never a conclusion about the learner: observable behaviours with a
calibrated confidence and a provenance. There is no affect, mental-state or trait label in `ObservationKind`, so none can
be published; `translate` is total and drops, and counts, whatever it cannot place in the taxonomy.

An object is shown only with a label of the closed list the session is given (`labels`). The list is empty until the owner answers
VIS-Q5 (what, if anything, a learner may show to the camera): with it empty every object detection is dropped and counted, like any
other detection the taxonomy does not admit, and no object observation, and so no object cue, ever exists.

The neutral payload `translate` reads is `{"partner": str, "model_version": str, "frame_time": number, "detections":
[{"name": str, "score": number, "object": str?}]}`. The Nuance Lab adapter maps the partner's own response into it (its real
shape waits for VIS-Q1); everything past this module is vendor-neutral.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

MAX_DETECTIONS = 64
_NAME_CHARS = 64
_LABEL = re.compile(r"[A-Za-z][A-Za-z' -]{0,39}")  # a short plain name: letters, apostrophes, spaces and hyphens


class ObservationKind(Enum):
    FACE_PRESENT = "face_present"
    GAZE_OFF_SCREEN = "gaze_off_screen"
    HAND_RAISED = "hand_raised"
    POINTING_AT_SCREEN = "pointing_at_screen"
    OBJECT_SHOWN = "object_shown"  # with a label of the closed list the session is given (empty until VIS-Q5)
    SPEAKING_VISIBLE = "speaking_visible"


# the partner's names for what it sees, mapped to the taxonomy; nothing else crosses
PARTNER_NAMES: Mapping[str, ObservationKind] = {
    "face": ObservationKind.FACE_PRESENT,
    "gaze_off_screen": ObservationKind.GAZE_OFF_SCREEN,
    "hand_raised": ObservationKind.HAND_RAISED,
    "pointing_at_screen": ObservationKind.POINTING_AT_SCREEN,
    "object": ObservationKind.OBJECT_SHOWN,
    "speaking": ObservationKind.SPEAKING_VISIBLE,
}


def finite_float(value: object) -> float | None:
    """The finite number a JSON or Python number stands for, as a float; None for anything else: a bool, text, nan, an
    infinity, or an integer too large for a float. Total: it never raises (`math.isfinite` of a huge integer would)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _is_number(value: object) -> bool:
    return finite_float(value) is not None


def _is_name(value: object) -> bool:
    return isinstance(value, str) and 0 < len(value) <= _NAME_CHARS


@dataclass(frozen=True)
class Provenance:
    partner: str
    model_version: str
    frame_time: float  # seconds on the capture clock

    def __post_init__(self) -> None:
        if not (_is_name(self.partner) and _is_name(self.model_version) and _is_number(self.frame_time) and self.frame_time >= 0):
            raise ValueError("a provenance names the partner, the model version and the frame time")


@dataclass(frozen=True)
class Observation:
    kind: ObservationKind
    confidence: float
    provenance: Provenance
    label: str | None = None  # the label of the object shown, for OBJECT_SHOWN only

    def __post_init__(self) -> None:
        if not isinstance(self.kind, ObservationKind):
            raise ValueError("an observation has a kind of the taxonomy")
        if not (_is_number(self.confidence) and 0.0 <= self.confidence <= 1.0):
            raise ValueError("an observation has a confidence in [0, 1]")
        if not isinstance(self.provenance, Provenance):
            raise ValueError("an observation has a provenance")
        shows_an_object = self.kind is ObservationKind.OBJECT_SHOWN
        if shows_an_object != (self.label is not None) or (shows_an_object and not _LABEL.fullmatch(self.label or "")):
            raise ValueError("an object observation names a label, and no other does")


@dataclass(frozen=True)
class Translation:
    observations: tuple[Observation, ...]
    dropped: int  # detections that could not be placed in the taxonomy, or were malformed


def translate(payload: object, *, labels: frozenset[str] = frozenset()) -> Translation:
    """Total over every input: observations of the taxonomy, and a count of what was dropped. An object detection is kept only
    with a label of `labels`, the closed list the session is given; the list is empty by default, so that nothing shows an
    object until the owner has answered VIS-Q5."""
    if not isinstance(payload, Mapping):
        return Translation((), 1)
    detections = payload.get("detections")
    if not isinstance(detections, list):
        return Translation((), 1)
    try:
        provenance = Provenance(payload.get("partner"), payload.get("model_version"), payload.get("frame_time"))  # type: ignore[arg-type]
    except ValueError:
        return Translation((), len(detections))
    kept: list[Observation] = []
    dropped = max(0, len(detections) - MAX_DETECTIONS)
    for detection in detections[:MAX_DETECTIONS]:
        observation = _observation(detection, provenance, labels)
        if observation is None:
            dropped += 1
        else:
            kept.append(observation)
    return Translation(tuple(kept), dropped)


def _observation(detection: Any, provenance: Provenance, labels: frozenset[str]) -> Observation | None:
    if not isinstance(detection, Mapping):
        return None
    name = detection.get("name")
    kind = PARTNER_NAMES.get(name) if isinstance(name, str) else None
    score = finite_float(detection.get("score"))
    if kind is None or score is None:
        return None
    label = None
    if kind is ObservationKind.OBJECT_SHOWN:
        label = detection.get("object")
        if not isinstance(label, str) or label not in labels:
            return None
    try:
        return Observation(kind, score, provenance, label)  # the range of the confidence is the observation's own to check
    except ValueError:
        return None
