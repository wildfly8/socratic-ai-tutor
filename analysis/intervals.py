"""Exact interval arithmetic for the pilot's analysis: a seeded cluster bootstrap, the Wilson interval and a paired t interval.

Every number is a `Fraction`: a mean of per-child proportions is rational, and the bootstrap's draws are sums of integers over a common
denominator, so nothing depends on floating point. The two square roots are integer square roots at a fixed scale. The bootstrap resamples
*children* (the clusters) with replacement; the interval is the nearest-rank percentiles of the sorted resampled means.
"""

from __future__ import annotations

from fractions import Fraction
from math import isqrt, lcm

from .prng import SplitMix64

SCALE = 10 ** 9
Z95 = Fraction(1959964, 1_000_000)
T95 = {1: "12.706", 2: "4.303", 3: "3.182", 4: "2.776", 5: "2.571", 6: "2.447", 7: "2.365", 8: "2.306", 9: "2.262", 10: "2.228",
       11: "2.201", 12: "2.179", 13: "2.160", 14: "2.145", 15: "2.131", 16: "2.120", 17: "2.110", 18: "2.101", 19: "2.093", 20: "2.086",
       21: "2.080", 22: "2.074", 23: "2.069", 24: "2.064", 25: "2.060", 26: "2.056", 27: "2.052", 28: "2.048", 29: "2.045", 30: "2.042"}


def sqrt_fraction(value: Fraction) -> Fraction:
    """The square root of a non-negative fraction, rounded down to a nine-digit fraction."""
    return Fraction(isqrt(value.numerator * SCALE * SCALE // value.denominator), SCALE)


def bootstrap_means(values: list[Fraction], draws: int, seed: int) -> list[Fraction]:
    """The means of `draws` resamples of `values` (with replacement, as many as there are values), sorted."""
    if not values or draws < 1:
        return []
    denominator = lcm(*(value.denominator for value in values))
    scaled = [value.numerator * (denominator // value.denominator) for value in values]
    generator = SplitMix64(seed)
    count = len(scaled)
    sums = [sum(scaled[generator.below(count)] for _ in range(count)) for _ in range(draws)]
    return sorted(Fraction(total, denominator * count) for total in sums)


def two_stage_bootstrap_means(clusters: list[list[Fraction]], draws: int, seed: int) -> list[Fraction]:
    """The pooled means of `draws` two-stage resamples (the class pilot's cluster-aware interval, OUT-D30): classes are drawn with
    replacement, then, for
    each class drawn, as many of its children with replacement as it has; a class with no child is left out. Sorted."""
    clusters = [cluster for cluster in clusters if cluster]
    if not clusters or draws < 1:
        return []
    denominator = lcm(*(value.denominator for cluster in clusters for value in cluster))
    scaled = [[value.numerator * (denominator // value.denominator) for value in cluster] for cluster in clusters]
    generator = SplitMix64(seed)
    means = []
    for _ in range(draws):
        total = count = 0
        for _ in clusters:
            members = scaled[generator.below(len(scaled))]
            total += sum(members[generator.below(len(members))] for _ in members)
            count += len(members)
        means.append(Fraction(total, denominator * count))
    return sorted(means)


def percentile_interval(sorted_means: list[Fraction], percent: int) -> tuple[Fraction, Fraction]:
    """The nearest-rank interval holding `percent` of the draws: indexes `draws * (100 - percent) // 200` from each end."""
    low = len(sorted_means) * (100 - percent) // 200
    return sorted_means[low], sorted_means[len(sorted_means) - 1 - low]


def wilson(successes: int, total: int) -> tuple[Fraction, Fraction] | None:
    """The 95 % Wilson interval of a share, or none without a denominator."""
    if total < 1:
        return None
    n, p = Fraction(total), Fraction(successes, total)
    divisor = 1 + Z95 * Z95 / n
    centre = (p + Z95 * Z95 / (2 * n)) / divisor
    spread = Z95 * sqrt_fraction(p * (1 - p) / n + Z95 * Z95 / (4 * n * n)) / divisor
    return max(Fraction(0), centre - spread), min(Fraction(1), centre + spread)


def paired_t(values: list[Fraction]) -> dict[str, Fraction | int | None]:
    """Mean, standard deviation, the t statistic and the 95 % t interval of per-child values (a paired t-test's quantities)."""
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "t": None, "df": None, "lower": None, "upper": None}
    mean = sum(values, Fraction(0)) / n
    if n < 2:
        return {"n": n, "mean": mean, "sd": None, "t": None, "df": None, "lower": None, "upper": None}
    sd = sqrt_fraction(sum(((v - mean) ** 2 for v in values), Fraction(0)) / (n - 1))
    error = sd / sqrt_fraction(Fraction(n))
    critical = Fraction(T95.get(n - 1, T95[30]))  # beyond 30 degrees of freedom the table's last value is the conservative one
    return {"n": n, "mean": mean, "sd": sd, "t": mean / error if error else None, "df": n - 1, "lower": mean - critical * error,
            "upper": mean + critical * error}
