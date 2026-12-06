"""The learning endpoints and their sensitivity analyses, from a snapshot's tables (specs/008-outcomes pilot-protocol.md, Analysis; T106).

The primary estimand is the difference in gains: for each learner who completed the pilot, (score at the test minus score at the pre-test)
on the taught claims, minus the same on the held-out claims, in percentage points, averaged over learners; its 95 % interval is a seeded
bootstrap over learners. A question scores a number in [0, 1]: 0 or 1 for a `choice` question (the option that holds was chosen, no grader),
the share of the claim's rubric elements found for an `explain` question. A learner's score at a test, for a condition, is the mean
of their questions' scores. SC-OUT-4 is the delayed test on `choice` questions (primary), SC-OUT-4b the delayed test on `explain`
questions, SC-OUT-4c the immediate post-test on both formats. A learner missing a cell (no questions of a condition at a test) has no
gain difference and is counted as excluded. Sensitivity analyses of SC-OUT-4 are reported, never decisive: the paired t interval,
without the learners who report outside exposure to an assessed topic, by stratum, and with the non-completers counted as no gain.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any

from .intervals import bootstrap_means, paired_t, percentile_interval

Row = Mapping[str, Any]
HUNDRED = Fraction(100)


def mean_score(rows: Sequence[Row], key: str, test: str, condition: str, fmt: str | None) -> Fraction | None:
    """The mean score of one learner's questions of a condition at a test, in one format or in both (`fmt` none), or none if no question."""
    mine = [Fraction(r["score"]) for r in rows
            if r["participant_key"] == key and r["test"] == test and r["condition"] == condition and (fmt is None or r["format"] == fmt)]
    return sum(mine, Fraction(0)) / len(mine) if mine else None


def gain_difference(rows: Sequence[Row], key: str, test: str, fmt: str | None) -> Fraction | None:
    """(test - pre) on taught claims minus (test - pre) on held-out claims, as a fraction of one, or none if a cell is missing."""
    taught_pre, taught_test = mean_score(rows, key, "pre", "taught", fmt), mean_score(rows, key, test, "taught", fmt)
    held_pre, held_test = mean_score(rows, key, "pre", "held_out", fmt), mean_score(rows, key, test, "held_out", fmt)
    if taught_pre is None or taught_test is None or held_pre is None or held_test is None:
        return None
    return (taught_test - taught_pre) - (held_test - held_pre)


def estimate(values: list[Fraction], draws: int, percent: int, seed: int) -> dict[str, Any]:
    """The mean of per-learner values in percentage points and its bootstrap interval."""
    if not values:
        return {"value": None, "lower": None, "upper": None, "n": 0}
    mean = HUNDRED * sum(values, Fraction(0)) / len(values)
    means = bootstrap_means(values, draws, seed)
    low, high = percentile_interval(means, percent) if means else (None, None)
    return {"value": mean, "lower": None if low is None else HUNDRED * low, "upper": None if high is None else HUNDRED * high,
            "n": len(values)}


def completers(enrollments: Sequence[Row]) -> list[str]:
    return sorted(e["participant_key"] for e in enrollments if e["status"] == "completed")


ENDPOINTS = (("SC-OUT-4", "delayed", "choice"), ("SC-OUT-4b", "delayed", "explain"), ("SC-OUT-4c", "post", None))


def learning(tables: Mapping[str, Any], draws: int, percent: int, seed: int) -> dict[str, dict[str, Any]]:
    """SC-OUT-4, SC-OUT-4b and SC-OUT-4c for the completers, and how many learners each excluded."""
    rows, keys = tables["assessments"], completers(tables["enrollments"])
    out = {}
    for endpoint_id, test, fmt in ENDPOINTS:
        values = [d for d in (gain_difference(rows, key, test, fmt) for key in keys) if d is not None]
        out[endpoint_id] = {**estimate(values, draws, percent, seed), "excluded": len(keys) - len(values)}
    return out


def sensitivity(tables: Mapping[str, Any], draws: int, percent: int, seed: int) -> dict[str, Any]:
    """The pre-registered sensitivity analyses of the primary endpoint (reported, not decisive)."""
    rows, enrollments = tables["assessments"], tables["enrollments"]
    gains: dict[str, Fraction] = {}
    for key in completers(enrollments):
        found = gain_difference(rows, key, "delayed", "choice")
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
