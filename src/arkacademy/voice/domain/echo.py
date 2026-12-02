"""Echo arithmetic: intervals, the overlap of a segment with Lumi's echo windows, and the text match (006-voice VOX-I6, VOX-D26).

Pure functions over whole milliseconds. An interval is `(start, end)` with `start < end`; a window's `end` is ⊥ while its stream
still plays (it reaches to infinity).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

Interval = tuple[int, int]
Window = tuple[int, int | None]

_WORD = re.compile(r"[^\W_]+", re.UNICODE)


@dataclass(frozen=True)
class EchoScore:
    """The `EchoReference` score (0 = not Lumi's voice, 1 = Lumi's voice) of exactly the interval `[start, end)` (VOX-I6 S3)."""

    start: int
    end: int
    score: float

    def __post_init__(self) -> None:
        if isinstance(self.start, bool) or isinstance(self.end, bool) or not isinstance(self.start, int) or not isinstance(self.end, int):
            raise ValueError("an interval is whole milliseconds")
        if not 0 <= self.start < self.end:
            raise ValueError("an interval starts before it ends")
        if isinstance(self.score, bool) or not isinstance(self.score, (int, float)) or not 0.0 <= self.score <= 1.0:
            raise ValueError("a score lies in [0, 1]")


def overlap_with_windows(start: int, end: int, windows: tuple[Window, ...]) -> tuple[Interval, ...]:
    """The parts of `[start, end)` that lie inside a window, merged and in order."""
    parts = []
    for window_start, window_end in windows:
        lo = max(start, window_start)
        hi = end if window_end is None else min(end, window_end)
        if lo < hi:
            parts.append((lo, hi))
    merged: list[Interval] = []
    for lo, hi in sorted(parts):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return tuple(merged)


def words(text: str) -> frozenset[str]:
    return frozenset(w.casefold() for w in _WORD.findall(text))


def text_match(text: str, lumi_texts: tuple[str, ...]) -> float:
    """The largest share of the transcript's words that one of Lumi's recent lines contains (0 when there is none)."""
    heard = words(text)
    if not heard:
        return 0.0
    return max((len(heard & words(line)) / len(heard) for line in lumi_texts), default=0.0)
