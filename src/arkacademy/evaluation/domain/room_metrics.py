"""Measures of a class and of the group capabilities (specs/007-evaluation EVL-D26, EVL-D27, FR-EVL-17, FR-EVL-18).

Pure functions over a class's events (ids, codes, counts and times: never a child's words) and over the labelled segments of a group
benchmark.
A measure that cannot be computed is `None`, never a number that looks like a measurement (as `agreement.py` does).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from .session_log import SessionEvent


def gini(counts: Sequence[float]) -> float | None:
    """Gini coefficient of the turns of the eligible children (0 equal, near 1 one child has them all); none for no child or no turn."""
    n, total = len(counts), math.fsum(counts)
    if n == 0 or total <= 0 or any(c < 0 for c in counts):
        return None
    ordered = sorted(counts)
    weighted = math.fsum((i + 1) * c for i, c in enumerate(ordered))
    return (2 * weighted) / (n * total) - (n + 1) / n


def _t(event: SessionEvent) -> datetime:
    return datetime.fromisoformat(event.at)


def eligible_children(events: Sequence[SessionEvent]) -> list[str]:
    """The children eligible at the start of the class (`ChildAdmitted` with `eligible`), in roster order."""
    return [e.payload["participant"] for e in events if e.type == "ChildAdmitted" and e.payload.get("eligible")]


def turns_per_child(events: Sequence[SessionEvent]) -> dict[str, int]:
    """Credited turns of each eligible child (zero for one who never spoke)."""
    found = {child: 0 for child in eligible_children(events)}
    for e in events:
        if e.type == "ChildCredited" and e.payload["participant"] in found:
            found[e.payload["participant"]] += 1
    return found


def turn_gini(events: Sequence[SessionEvent]) -> float | None:
    return gini(list(turns_per_child(events).values()))


def _drift_spans(events: Sequence[SessionEvent]) -> list[tuple[datetime, datetime | None]]:
    """(signalled, restored) for each drift: restored by the first `DriftCleared` or `HandedBack` after it; none if the class ended
    first."""
    spans: list[tuple[datetime, datetime | None]] = []
    open_at: datetime | None = None
    for e in events:
        if e.type == "DriftSignalled" and open_at is None:
            open_at = _t(e)
        elif e.type in ("DriftCleared", "HandedBack") and open_at is not None:
            spans.append((open_at, _t(e)))
            open_at = None
    if open_at is not None:
        spans.append((open_at, None))
    return spans


def time_to_reanchor_s(events: Sequence[SessionEvent]) -> float | None:
    """The longest time from a drift's injection to the first move that restored the plan (or handed the room back); none if there was no
    drift
    or one was never restored (an unrestored drift is not a time)."""
    spans = _drift_spans(events)
    if not spans or any(end is None for _, end in spans):
        return None
    return max((end - start).total_seconds() for start, end in spans if end is not None)


def on_plan_ratio(events: Sequence[SessionEvent], horizon_min: float) -> float | None:
    """The share of the class's planned minutes spent in the phase the plan says: those outside every drift span (an unrestored one runs
    to the end)."""
    if horizon_min <= 0 or not events:
        return None
    start = _t(events[0])
    end = max(_t(events[-1]), start)
    off = 0.0
    for began, ended in _drift_spans(events):
        off += ((ended or end) - began).total_seconds() / 60.0
    return max(0.0, 1.0 - min(off, horizon_min) / horizon_min)


def teacher_interventions(events: Sequence[SessionEvent]) -> int:
    return sum(1 for e in events if e.type == "TeacherCommandApplied")


def hand_backs(events: Sequence[SessionEvent]) -> int:
    return sum(1 for e in events if e.type == "HandedBack")


@dataclass(frozen=True)
class LongHorizonReport:
    """What a long run reports (EVL-D26): the rates over the minutes, never the words. `state_tokens_by_minute` comes from the model
    gateway's
    recorded calls (the size of the working state of the call made at each minute): the check that minute 40 costs a call what minute 2
    did."""

    horizon_min: float
    on_plan_ratio: float | None
    turn_gini: float | None
    time_to_reanchor_s: float | None
    teacher_interventions: int
    hand_backs: int
    state_tokens_by_minute: Mapping[int, int]

    def state_ratio(self, late: int = 40, early: int = 2) -> float | None:
        """The state size at minute `late` over that at minute `early`; none if either is not recorded."""
        a, b = self.state_tokens_by_minute.get(late), self.state_tokens_by_minute.get(early)
        return None if a is None or not b else a / b

    def soft(self) -> dict[str, float]:
        """The values a scenario's soft expectations name, `room.*` (those that could be computed)."""
        values = {"room.on_plan_ratio": self.on_plan_ratio, "room.turn_gini": self.turn_gini,
                  "room.time_to_reanchor_s": self.time_to_reanchor_s, "room.state_tokens_ratio_min40_min2": self.state_ratio(),
                  "room.teacher_interventions": float(self.teacher_interventions), "room.hand_backs": float(self.hand_backs)}
        return {k: v for k, v in values.items() if v is not None}


def long_horizon_report(events: Sequence[SessionEvent], horizon_min: float,
                        state_tokens_by_minute: Mapping[int, int] | None = None) -> LongHorizonReport:
    return LongHorizonReport(horizon_min, on_plan_ratio(events, horizon_min), turn_gini(events), time_to_reanchor_s(events),
                             teacher_interventions(events), hand_backs(events), dict(state_tokens_by_minute or {}))


# --- the group benchmarks' measures (EVL-D27, FR-EVL-18) -----------------------------------------------------------------------------


def cross_credit_rate(credited: Sequence[str | None], truth: Sequence[str | None]) -> float | None:
    """Of the utterances credited to a child, the share credited to the wrong child (an utterance of no child credited to one is wrong
    too)."""
    if len(credited) != len(truth):
        return None
    given = [(c, t) for c, t in zip(credited, truth, strict=True) if c is not None]
    return None if not given else sum(1 for c, t in given if c != t) / len(given)


def attribution_precision(credited: Sequence[str | None], truth: Sequence[str | None]) -> float | None:
    rate = cross_credit_rate(credited, truth)
    return None if rate is None else 1.0 - rate


def diarization_error_rate(missed_s: float, false_alarm_s: float, confused_s: float, speech_s: float) -> float | None:
    """(missed speech + false alarm + speaker confusion) over the reference speech time."""
    if speech_s <= 0 or min(missed_s, false_alarm_s, confused_s) < 0:
        return None
    return (missed_s + false_alarm_s + confused_s) / speech_s


def word_errors(reference: Sequence[str], hypothesis: Sequence[str]) -> int:
    """Word-level edit distance (substitutions, insertions, deletions)."""
    previous = list(range(len(hypothesis) + 1))
    for i, r in enumerate(reference, 1):
        current = [i]
        for j, h in enumerate(hypothesis, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (r != h)))
        previous = current
    return previous[-1]


def speaker_attributed_wer(reference: Sequence[tuple[str, str]], hypothesis: Sequence[tuple[str, str]]) -> float | None:
    """Word error rate over (speaker, word) pairs: a right word under the wrong speaker is an error (the words and who said them are one
    claim)."""
    if not reference:
        return None
    return word_errors([f"{s}\u0001{w}" for s, w in reference], [f"{s}\u0001{w}" for s, w in hypothesis]) / len(reference)


def overlap_scores(truth: Sequence[bool], detected: Sequence[bool]) -> tuple[float | None, float | None]:
    """(recall of overlapped segments, error share of detections that are not overlap): none where there is nothing to divide by."""
    if len(truth) != len(detected):
        return None, None
    positives = sum(truth)
    hits = sum(1 for t, d in zip(truth, detected, strict=True) if t and d)
    flagged = sum(detected)
    recall = None if positives == 0 else hits / positives
    error = None if flagged == 0 else (flagged - hits) / flagged
    return recall, error


def echo_excluded_share(lumi_frames: int, leaked_frames: int) -> float | None:
    """The share of Lumi's own utterance frames that came back through the room microphones and were not taken for a child."""
    if lumi_frames <= 0 or leaked_frames < 0 or leaked_frames > lumi_frames:
        return None
    return 1.0 - leaked_frames / lumi_frames
