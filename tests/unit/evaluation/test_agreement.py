"""Quadratic weighted kappa, recall of failures and Krippendorff's alpha, against hand-computed values."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.evaluation.domain.agreement import krippendorff_alpha_ordinal, quadratic_weighted_kappa, share_flagged


def test_identical_ratings_have_kappa_one_and_opposite_extremes_below_zero() -> None:
    assert quadratic_weighted_kappa([1, 2, 3, 4], [1, 2, 3, 4]) == 1.0
    assert quadratic_weighted_kappa([1, 4, 1, 4], [4, 1, 4, 1]) == pytest.approx(-1.0)


def test_kappa_of_a_worked_example() -> None:
    # six items; the second rater is one level lower on two of them.
    first, second = [4, 4, 3, 3, 2, 1], [4, 3, 3, 2, 2, 1]
    # observed weighted disagreement: two cells one level apart, weight 1/9 each = 2/9.
    # expected: rows (1,1,2,2)=levels 1..4 counts (1,1,2,2); columns counts (1,2,2,1).
    rows, columns = [1, 1, 2, 2], [1, 2, 2, 1]
    expected = sum(((i - j) ** 2 / 9) * rows[i] * columns[j] / 6 for i in range(4) for j in range(4))
    assert quadratic_weighted_kappa(first, second) == pytest.approx(1 - (2 / 9) / expected)


def test_kappa_of_one_shared_level_is_perfect_agreement() -> None:
    assert quadratic_weighted_kappa([3, 3, 3], [3, 3, 3]) == 1.0


def test_kappa_is_the_same_whichever_rater_comes_first() -> None:
    a, b = [1, 2, 3, 4, 2, 3], [2, 2, 4, 4, 1, 3]
    assert quadratic_weighted_kappa(a, b) == pytest.approx(quadratic_weighted_kappa(b, a))


@pytest.mark.parametrize("first, second", [([], []), ([1], [1, 2]), ([5], [1]), ([1], [0])])
def test_kappa_has_no_value_for_nothing_measurable(first, second) -> None:
    assert quadratic_weighted_kappa(first, second) is None


def test_kappa_needs_at_least_two_levels() -> None:
    assert quadratic_weighted_kappa([1], [1], levels=(1,)) is None
    assert quadratic_weighted_kappa([1, 2], [1, 2], levels=(1, 2)) == 1.0


def test_kappa_at_the_threshold_is_exact() -> None:
    # 0.6 exactly: with exact arithmetic there is no rounding to decide a gate.
    first = [1, 1, 1, 1, 1, 4, 4, 4, 4, 4]
    second = [1, 1, 1, 1, 4, 4, 4, 4, 4, 1]
    value = quadratic_weighted_kappa(first, second)
    assert value == pytest.approx(0.6)


def test_recall_of_failures_counts_the_flagged_items_the_judge_also_flagged() -> None:
    assert share_flagged([1, 2, 3, 4, 2], [1, 3, 3, 4, 2]) == pytest.approx(2 / 3)
    assert share_flagged([1, 2], [1, 2]) == 1.0
    assert share_flagged([4, 3], [1, 1]) is None  # the educators flagged nothing: no denominator
    assert share_flagged([1, 2], [1]) is None
    assert share_flagged([3, 2], [4, 3], at_or_below=3) == 0.5
    assert share_flagged([2], [2]) == 1.0 and share_flagged([2], [3]) == 0.0


def test_alpha_is_one_for_agreement_and_none_without_pairs() -> None:
    assert krippendorff_alpha_ordinal([[1, 1], [2, 2], [4, 4]]) == 1.0
    assert krippendorff_alpha_ordinal([[3, 3], [3, 3]]) == 1.0  # no variation at all: agreement
    assert krippendorff_alpha_ordinal([[1], [2]]) is None  # one rating per unit is not pairable
    assert krippendorff_alpha_ordinal([]) is None
    assert krippendorff_alpha_ordinal([[1, 9]]) is None
    assert krippendorff_alpha_ordinal([[1, 2]], levels=(1,)) is None


def test_alpha_of_a_worked_example() -> None:
    # units (1,1) (2,2) (1,2) (2,2): coincidences o11=2, o22=4+2=6... computed by hand below for two levels.
    value = krippendorff_alpha_ordinal([[1, 1], [2, 2], [1, 2], [2, 2]], levels=(1, 2))
    # o11 = 2 (unit 1, both orders), o22 = 4 (units 2 and 4) , o12 = o21 = 1 (unit 3); n = 8; n1 = 3, n2 = 5.
    # ordinal delta^2(1,2) = (n1 + n2 - (n1 + n2)/2)^2 = (8/2)^2 = 16; D_o = (1/8)(1*16 + 1*16) = 4;
    # D_e = (1/(8*7))(3*5*16 + 5*3*16) = 480/56 = 60/7;  alpha = 1 - 4/(60/7) = 1 - 7/15 = 8/15.
    assert value == pytest.approx(8 / 15)


def test_alpha_is_lower_when_reviewers_disagree_by_more_levels() -> None:
    near = krippendorff_alpha_ordinal([[1, 2], [3, 3], [4, 4], [2, 2], [1, 1]])
    far = krippendorff_alpha_ordinal([[1, 4], [3, 3], [4, 4], [2, 2], [1, 1]])
    assert near is not None and far is not None and far < near < 1.0


def test_alpha_ignores_unpairable_units_and_uses_every_pair_of_three_reviewers() -> None:
    assert krippendorff_alpha_ordinal([[1, 1], [4]]) == krippendorff_alpha_ordinal([[1, 1]])
    three = krippendorff_alpha_ordinal([[1, 1, 1], [2, 2, 3], [4, 4, 4], [3, 3, 3]])
    assert three is not None and 0.0 < three < 1.0
