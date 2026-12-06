"""The cues `001-tutoring` may receive from the vision context after the gate opens (010-vision FR-VIS-6, VIS-D5; 001 TUT-D22).

Two cues and no other. A cue is a reason to ask a question, never a fact about the learner: it carries a confidence and the times
it rests on, and no word that names a mind. `001` may let a cue make its policy prefer a short check-in question; it never
changes the scaffold ladder, the explanation, the evidence of understanding or reports (TUT-D22). Standard library only: this
module is what other contexts import.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


def _finite(value: object) -> float | None:
    """The finite number `value` stands for, or None (a bool, text, nan, an infinity, an integer too large for a float)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _check_confidence(value: object) -> None:
    number = _finite(value)
    if number is None or not 0.0 <= number <= 1.0:
        raise ValueError("a cue has a confidence in [0, 1]")


def _check_times(*values: object) -> None:
    numbers = [_finite(v) for v in values]
    if any(n is None or n < 0 for n in numbers):
        raise ValueError("a cue has times that are finite numbers of seconds, none before zero")


@dataclass(frozen=True)
class AttentionCheckSuggested:
    """The learner's gaze has been off the screen, observed without a break, for at least the configured time: a check-in
    question ("Are you still with me?") may be asked. `confidence` is the weakest the look-away rests on, `since` when the
    gaze first went off screen and `held_s` how long the observations show it held (the capture clock)."""

    confidence: float
    since: float
    held_s: float

    def __post_init__(self) -> None:
        _check_confidence(self.confidence)
        _check_times(self.since, self.held_s)


@dataclass(frozen=True)
class ObjectShown:
    """An object with a label of the closed list the session was given was shown to the camera, at `at` on the capture clock, with
    this confidence. The list is empty until the owner answers VIS-Q5, so no such cue exists until then."""

    label: str
    confidence: float
    at: float

    def __post_init__(self) -> None:
        if not (isinstance(self.label, str) and self.label):
            raise ValueError("a cue names a label")
        _check_confidence(self.confidence)
        _check_times(self.at)


Cue = AttentionCheckSuggested | ObjectShown
