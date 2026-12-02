"""The learning endpoints and their sensitivity analyses, from a snapshot's tables (specs/008-outcomes pilot-protocol.md, Analysis).

The primary estimand is the difference in gains: for each child who completed the pilot, (accuracy at the test minus accuracy at the
pre-test) on the taught words, minus the same on the held-out words, in percentage points, averaged over children; its 95 % interval
is a seeded bootstrap over children. SC-OUT-4 is the delayed receptive test, SC-OUT-4b the delayed expressive test, SC-OUT-4c the
immediate post-test. A child missing a cell (no items of a condition at a test) has no gain difference and is counted as excluded.
Sensitivity analyses are reported, never decisive: the paired t interval, without the children whose guardians report outside
exposure to an assessed word, by stratum, and with the non-completers counted as no gain.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any

from .intervals import bootstrap_means, paired_t, percentile_interval, two_stage_bootstrap_means

Row = Mapping[str, Any]
HUNDRED = Fraction(100)


def accuracy(rows: Sequence[Row], key: str, test: str, condition: str, item_type: str) -> Fraction | None:
    mine = [r for r in rows
            if r["participant_key"] == key and r["test"] == test and r["condition"] == condition and r["item_type"] == item_type]
    return Fraction(sum(1 for r in mine if r["correct"]), len(mine)) if mine else None


def gain_difference(rows: Sequence[Row], key: str, test: str, item_type: str) -> Fraction | None:
    """(test - pre) on taught words minus (test - pre) on held-out words, as a fraction of one, or none if a cell is missing."""
    taught_pre, taught_test = accuracy(rows, key, "pre", "taught", item_type), accuracy(rows, key, test, "taught", item_type)
    held_pre, held_test = accuracy(rows, key, "pre", "held_out", item_type), accuracy(rows, key, test, "held_out", item_type)
    if taught_pre is None or taught_test is None or held_pre is None or held_test is None:
        return None
    return (taught_test - taught_pre) - (held_test - held_pre)


def estimate(values: list[Fraction], draws: int, percent: int, seed: int) -> dict[str, Any]:
    """The mean of per-child values in percentage points and its bootstrap interval."""
    if not values:
        return {"value": None, "lower": None, "upper": None, "n": 0}
    mean = HUNDRED * sum(values, Fraction(0)) / len(values)
    means = bootstrap_means(values, draws, seed)
    low, high = percentile_interval(means, percent) if means else (None, None)
    return {"value": mean, "lower": None if low is None else HUNDRED * low, "upper": None if high is None else HUNDRED * high,
            "n": len(values)}


def class_estimate(clusters: Sequence[Sequence[Fraction]], draws: int, percent: int, seed: int) -> dict[str, Any]:
    """The class pilot's child-level gain difference in percentage points: the pooled mean of the children's values (`clusters`
    holds one list for
    each class) and its two-stage cluster bootstrap interval, so that the interval accounts for the class (OUT-D30)."""
    pooled = [value for cluster in clusters for value in cluster]
    if not pooled:
        return {"value": None, "lower": None, "upper": None, "n": 0, "classes": 0}
    means = two_stage_bootstrap_means([list(cluster) for cluster in clusters], draws, seed)
    low, high = percentile_interval(means, percent) if means else (None, None)
    return {"value": HUNDRED * sum(pooled, Fraction(0)) / len(pooled), "lower": None if low is None else HUNDRED * low,
            "upper": None if high is None else HUNDRED * high, "n": len(pooled), "classes": sum(1 for cluster in clusters if cluster)}


def completers(enrollments: Sequence[Row]) -> list[str]:
    return sorted(e["participant_key"] for e in enrollments if e["status"] == "completed")


def learning(tables: Mapping[str, Any], draws: int, percent: int, seed: int) -> dict[str, dict[str, Any]]:
    """SC-OUT-4, SC-OUT-4b and SC-OUT-4c for the completers, and how many children each excluded."""
    rows, keys = tables["assessments"], completers(tables["enrollments"])
    out = {}
    for endpoint_id, test, item_type in (
            ("SC-OUT-4", "delayed", "receptive"), ("SC-OUT-4b", "delayed", "expressive"), ("SC-OUT-4c", "post", "receptive")):
        values = [d for d in (gain_difference(rows, key, test, item_type) for key in keys) if d is not None]
        out[endpoint_id] = {**estimate(values, draws, percent, seed), "excluded": len(keys) - len(values)}
    return out


def sensitivity(tables: Mapping[str, Any], draws: int, percent: int, seed: int) -> dict[str, Any]:
    """The pre-registered sensitivity analyses of the primary endpoint (reported, not decisive)."""
    rows, enrollments = tables["assessments"], tables["enrollments"]
    gains: dict[str, Fraction] = {}
    for key in completers(enrollments):
        found = gain_difference(rows, key, "delayed", "receptive")
        if found is not None:
            gains[key] = found
    exposed = {s["participant_key"] for s in tables["surveys"] if s["instrument_id"] == "end" and s["outside_exposure"]}
    strata = {}
    for stratum in sorted({e["stratum"] for e in enrollments}):
        members = {e["participant_key"] for e in enrollments if e["stratum"] == stratum}
        strata[stratum] = estimate([gain for key, gain in gains.items() if key in members], draws, percent, seed)
    enrolled = len(enrollments)
    return {
        "paired_t": paired_t(list(gains.values())),
        "without_outside_exposure": estimate([gain for key, gain in gains.items() if key not in exposed], draws, percent, seed),
        "by_stratum": strata,
        "non_completers_as_no_gain": {"value": HUNDRED * sum(gains.values(), Fraction(0)) / enrolled if enrolled else None, "n": enrolled},
    }
