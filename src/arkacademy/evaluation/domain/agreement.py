"""Agreement statistics of the calibration and the review (specs/007-evaluation FR-EVL-7, FR-EVL-8, rubric.md).

Exact arithmetic (`Fraction`) inside, a float out: a threshold such as "kappa at least 0.6" must not be decided by the rounding
of the last digit. Every function is total: input it cannot measure gives `None`, never a number that looks like a measurement.
"""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction

LEVELS = (1, 2, 3, 4)


def quadratic_weighted_kappa(first: Sequence[int], second: Sequence[int], levels: Sequence[int] = LEVELS) -> float | None:
    """Cohen's kappa with quadratic weights between two raters' levels of the same items (a judge and the educators' consensus).

    `None` when there is nothing to measure: no items, different counts, a level outside `levels`, fewer than two levels. If
    both raters use one level for every item they agree perfectly and the answer is 1.0.
    """
    count, size = len(first), len(levels)
    if count == 0 or count != len(second) or size < 2:
        return None
    index = {level: position for position, level in enumerate(levels)}
    if any(level not in index for level in first) or any(level not in index for level in second):
        return None
    observed = [[0] * size for _ in range(size)]
    for a, b in zip(first, second, strict=True):
        observed[index[a]][index[b]] += 1
    rows = [sum(row) for row in observed]
    columns = [sum(observed[i][j] for i in range(size)) for j in range(size)]
    # the weight of a pair of levels is the squared distance over the largest squared distance; the largest cancels in the ratio
    disagreement = Fraction(sum((i - j) ** 2 * observed[i][j] for i in range(size) for j in range(size)))
    expected = Fraction(sum((i - j) ** 2 * rows[i] * columns[j] for i in range(size) for j in range(size)), count)
    if expected == 0:
        return 1.0
    return float(1 - disagreement / expected)


def share_flagged(consensus: Sequence[int], judged: Sequence[int], at_or_below: int = 2) -> float | None:
    """Recall of failures: of the items the educators' consensus scored at or below `at_or_below`, the share the judge also
    scored at or below it (rubric.md, calibration step 3). `None` when the educators flagged nothing: a recall with no
    denominator is not a measurement."""
    if len(consensus) != len(judged):
        return None
    flagged = [j for c, j in zip(consensus, judged, strict=True) if c <= at_or_below]
    if not flagged:
        return None
    return float(Fraction(sum(1 for j in flagged if j <= at_or_below), len(flagged)))


def krippendorff_alpha_ordinal(units: Sequence[Sequence[int]], levels: Sequence[int] = LEVELS) -> float | None:
    """Krippendorff's alpha with the ordinal metric over units rated by two or more reviewers (a unit with one rating is not
    pairable and is ignored). `None` when no unit is pairable or a rating is outside `levels`; 1.0 when every pairable
    rating is the same level."""
    size = len(levels)
    index = {level: position for position, level in enumerate(levels)}
    if size < 2 or any(rating not in index for unit in units for rating in unit):
        return None
    coincidence = [[Fraction(0)] * size for _ in range(size)]
    for unit in units:
        ratings = [index[rating] for rating in unit]
        if len(ratings) < 2:
            continue
        for a in range(len(ratings)):
            for b in range(len(ratings)):
                if a != b:
                    coincidence[ratings[a]][ratings[b]] += Fraction(1, len(ratings) - 1)
    marginal: list[Fraction] = [sum(row, Fraction(0)) for row in coincidence]
    total: Fraction = sum(marginal, Fraction(0))
    if total == 0:
        return None

    def delta2(c: int, k: int) -> Fraction:
        low, high = min(c, k), max(c, k)
        spread = sum(marginal[low:high + 1], Fraction(0)) - (marginal[low] + marginal[high]) / 2
        return spread * spread

    observed = sum((coincidence[c][k] * delta2(c, k) for c in range(size) for k in range(size)), Fraction(0)) / total
    pairs = (marginal[c] * marginal[k] * delta2(c, k) for c in range(size) for k in range(size))
    expected = sum(pairs, Fraction(0)) / (total * (total - 1))
    if expected == 0:
        return 1.0
    return float(1 - observed / expected)
