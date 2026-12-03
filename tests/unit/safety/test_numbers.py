"""Numbers handed over by a model or a configuration (domain/numbers.py): never converted to a float that cannot hold them."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.safety.domain.numbers import is_number, is_unit


@pytest.mark.parametrize("value", [0, 1, -3, 2.5, 0.0, -0.0, 10**400, -(10**400), float("1e308")])
def test_integers_and_finite_floats_are_numbers(value: object) -> None:
    assert is_number(value)


@pytest.mark.parametrize("value", [True, False, float("nan"), float("inf"), float("-inf"), "1", None, [1], (), b"1", 1j])
def test_nothing_else_is_a_number(value: object) -> None:
    assert not is_number(value)


@pytest.mark.parametrize("value", [0, 1, 0.0, 1.0, 0.5, 1e-300])
def test_the_unit_interval_is_closed(value: object) -> None:
    assert is_unit(value)


@pytest.mark.parametrize("value", [-1, 2, -0.0000001, 1.0000001, 10**400, -(10**400), True, False, float("nan"), float("inf"), "0.5", None])
def test_outside_the_unit_interval_or_not_a_number(value: object) -> None:
    assert not is_unit(value)
