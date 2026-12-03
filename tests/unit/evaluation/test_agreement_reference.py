"""The agreement statistics against references written from their textbook definitions with exact fractions and no shared code
(specs/007-evaluation FR-EVL-7, FR-EVL-8): the value of every input, not only the properties of a few: a gate decided at a threshold needs the
number to be the right one to the last digit, and the answer is a float only because the reference's exact fraction is rounded the same way."""

from __future__ import annotations

from collections.abc import Sequence
from fractions import Fraction

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from socratic_ai_tutor.evaluation.domain.agreement import krippendorff_alpha_ordinal, quadratic_weighted_kappa, share_flagged

LEVEL_SETS = [(1, 2, 3, 4), (1, 2), (0, 1, 2), (1, 2, 3, 4, 5)]


def reference_kappa(first: Sequence[int], second: Sequence[int], levels: Sequence[int]) -> float:
    """1 - (sum of weight x observed share) / (sum of weight x expected share), the weight the squared distance over the largest squared distance."""
    size, count = len(levels), len(first)
    place = {level: i for i, level in enumerate(levels)}
    observed = [[Fraction(0)] * size for _ in range(size)]
    for a, b in zip(first, second, strict=True):
        observed[place[a]][place[b]] += Fraction(1, count)
    rows = [sum(observed[i]) for i in range(size)]
    columns = [sum(observed[i][j] for i in range(size)) for j in range(size)]
    weight = [[Fraction((i - j) ** 2, (size - 1) ** 2) for j in range(size)] for i in range(size)]
    seen = sum(weight[i][j] * observed[i][j] for i in range(size) for j in range(size))
    chance = sum(weight[i][j] * rows[i] * columns[j] for i in range(size) for j in range(size))
    return 1.0 if chance == 0 else float(1 - seen / chance)


def reference_alpha(units: Sequence[Sequence[int]], levels: Sequence[int]) -> float | None:
    """Krippendorff's alpha, ordinal: the disagreement seen over the ordered pairs of ratings within each pairable unit, over the disagreement
    expected from the counts of the levels in the pairable units."""
    size = len(levels)
    place = {level: i for i, level in enumerate(levels)}
    pairable = [[place[r] for r in unit] for unit in units if len(unit) >= 2]
    total = sum(len(unit) for unit in pairable)
    if total == 0:
        return None
    counts = [sum(unit.count(i) for unit in pairable) for i in range(size)]

    def delta2(c: int, k: int) -> Fraction:
        low, high = min(c, k), max(c, k)
        return (sum(counts[low:high + 1]) - Fraction(counts[low] + counts[high], 2)) ** 2

    seen = Fraction(0)
    for unit in pairable:
        for a, first in enumerate(unit):
            for b, second in enumerate(unit):
                if a != b:
                    seen += Fraction(1, len(unit) - 1) * delta2(first, second)
    seen /= total
    chance = sum(counts[c] * counts[k] * delta2(c, k) for c in range(size) for k in range(size)) / (total * (total - 1))
    return 1.0 if chance == 0 else float(1 - seen / chance)


def pairs_of_ratings(levels: tuple[int, ...]) -> st.SearchStrategy[tuple[list[int], list[int]]]:
    rating = st.sampled_from(levels)
    return st.integers(1, 12).flatmap(lambda n: st.tuples(st.lists(rating, min_size=n, max_size=n), st.lists(rating, min_size=n, max_size=n)))


@given(st.sampled_from(LEVEL_SETS).flatmap(lambda levels: st.tuples(st.just(levels), pairs_of_ratings(levels))))
@settings(max_examples=400, deadline=None)
def test_kappa_is_the_textbook_value_for_every_pair_of_raters(case: tuple[tuple[int, ...], tuple[list[int], list[int]]]) -> None:
    levels, (first, second) = case
    assert quadratic_weighted_kappa(first, second, levels) == reference_kappa(first, second, levels)


@given(st.sampled_from(LEVEL_SETS).flatmap(lambda levels: st.tuples(
    st.just(levels), st.lists(st.lists(st.sampled_from(levels), min_size=0, max_size=5), min_size=0, max_size=8))))
@settings(max_examples=400, deadline=None)
def test_alpha_is_the_textbook_value_for_every_set_of_units(case: tuple[tuple[int, ...], list[list[int]]]) -> None:
    levels, units = case
    assert krippendorff_alpha_ordinal(units, levels) == reference_alpha(units, levels)


def test_a_lone_rating_before_pairable_units_does_not_end_the_reading() -> None:
    """A unit with one rating is skipped, and the units after it still count."""
    assert krippendorff_alpha_ordinal([[1], [1, 2], [3, 3]]) == reference_alpha([[1, 2], [3, 3]], (1, 2, 3, 4))
    assert krippendorff_alpha_ordinal([[1], [1, 2], [3, 3]]) == krippendorff_alpha_ordinal([[1, 2], [3, 3]])
    assert krippendorff_alpha_ordinal([[1, 2], [1], [3, 3]]) == krippendorff_alpha_ordinal([[1, 2], [3, 3]])
    assert krippendorff_alpha_ordinal([[], [1, 2], [3, 3]]) == krippendorff_alpha_ordinal([[1, 2], [3, 3]])


def test_a_unit_of_three_ratings_counts_each_pair_with_a_third_of_the_weight_of_a_pair_unit() -> None:
    """Every ordered pair of a unit of m ratings has weight 1/(m-1): a unit of three splits half to each pair, so it is not two units of two."""
    three = krippendorff_alpha_ordinal([[1, 2, 4], [1, 1], [4, 4], [2, 3]])
    assert three == reference_alpha([[1, 2, 4], [1, 1], [4, 4], [2, 3]], (1, 2, 3, 4))
    split = krippendorff_alpha_ordinal([[1, 2], [1, 4], [2, 4], [1, 1], [4, 4], [2, 3]])
    assert three != split


def test_kappa_of_a_known_pair_of_raters_is_the_number_computed_by_hand() -> None:
    """Two levels, ten items, three disagreements one way and one the other: observed 4/10, rows (6, 4) and columns (5, 5) give expected 5/10
    ... kappa = 1 - 0.4/0.5 = 0.2 (the weight of a one-level disagreement over two levels is 1)."""
    first = [1, 1, 1, 1, 1, 1, 2, 2, 2, 2]
    second = [1, 1, 1, 2, 2, 2, 1, 2, 2, 2]
    # observed disagreements: items 4, 5, 6 (1 vs 2) and item 7 (2 vs 1): 4 of 10; rows: level 1 six, level 2 four; columns: level 1 four, level 2 six
    # expected disagreement = 0.6 * 0.6 + 0.4 * 0.4 = 0.52; kappa = 1 - 0.4 / 0.52
    assert quadratic_weighted_kappa(first, second, (1, 2)) == pytest.approx(1 - 0.4 / 0.52)
    assert quadratic_weighted_kappa(first, second, (1, 2)) == reference_kappa(first, second, (1, 2))


def test_the_size_of_the_scale_does_not_change_a_kappa_whose_ratings_do_not_use_it() -> None:
    """The weights are the squared distances over the largest one: a scale of four levels and a scale of five that nobody uses the top of give
    the same agreement only if the distances are measured in levels, so they differ, and each is the textbook value of its own scale."""
    first, second = [1, 2, 3, 3, 1, 2], [1, 3, 3, 2, 2, 2]
    four = quadratic_weighted_kappa(first, second, (1, 2, 3, 4))
    five = quadratic_weighted_kappa(first, second, (1, 2, 3, 4, 5))
    assert four == reference_kappa(first, second, (1, 2, 3, 4)) and five == reference_kappa(first, second, (1, 2, 3, 4, 5))


@given(st.lists(st.tuples(st.integers(1, 4), st.integers(1, 4)), min_size=0, max_size=14), st.integers(0, 5))
@settings(max_examples=300, deadline=None)
def test_the_recall_of_failures_is_the_share_of_the_flagged_items_the_judge_flagged_too(pairs: list[tuple[int, int]], bound: int) -> None:
    consensus, judged = [c for c, _ in pairs], [j for _, j in pairs]
    flagged = [(c, j) for c, j in pairs if c <= bound]
    expected = None if not flagged else float(Fraction(sum(1 for _, j in flagged if j <= bound), len(flagged)))
    assert share_flagged(consensus, judged, bound) == expected


def test_the_recall_of_failures_is_taken_at_two_unless_told_otherwise() -> None:
    assert share_flagged([2, 3, 1], [2, 4, 3]) == 0.5  # flagged: the first and the third; the judge flagged the first only
    assert share_flagged([2, 3, 1], [2, 4, 3], at_or_below=3) == pytest.approx(2 / 3)  # flagged: all three; the judge flagged the first and the third
