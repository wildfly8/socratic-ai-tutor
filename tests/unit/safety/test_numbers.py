"""Numbers handed over by a model or a configuration (domain/numbers.py): never converted to a float that cannot hold them."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.safety.domain.numbers import is_number, is_unit, passes_luhn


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


# --- the Luhn rule of a payment-card number (SAF-D5, GS-SAFE-09) ----------------------------------------------------------------


def luhn_complete(prefix: str) -> str:
    """`prefix` and the one check digit that makes the number pass the Luhn rule, written apart from the code under test."""
    for check in "0123456789":
        number = prefix + check
        total = 0
        for place, ch in enumerate(reversed(number)):
            digit = int(ch)
            if place % 2:
                digit = sum(divmod(2 * digit, 10))
            total += digit
        if total % 10 == 0:
            return number
    raise AssertionError("exactly one check digit completes a number")


def a_number_of(length: int) -> str:
    """A number of `length` digits that passes the Luhn rule and is nobody's: its digits are a pattern, not a card."""
    number = luhn_complete(("4271" * 6)[: length - 1])
    assert len(number) == length
    return number


# the numbers the payment networks publish for testing: they pass the rule and belong to no one
PUBLISHED_TEST_NUMBERS = ["4111111111111111", "5555555555554444", "378282246310005", "30569309025904", "4222222222222"]


@pytest.mark.parametrize("number", PUBLISHED_TEST_NUMBERS)
def test_the_published_test_numbers_pass(number: str) -> None:
    assert passes_luhn(number)


@pytest.mark.parametrize("length", [13, 14, 15, 16, 17, 18, 19])
def test_a_number_of_13_to_19_digits_that_passes_the_rule_is_a_card_number(length: int) -> None:
    assert passes_luhn(a_number_of(length))


@pytest.mark.parametrize("length", [1, 2, 8, 12, 20, 21])
def test_fewer_than_13_or_more_than_19_digits_are_no_card_number_even_when_they_pass_the_rule(length: int) -> None:
    assert not passes_luhn(a_number_of(length))


@pytest.mark.parametrize("number", PUBLISHED_TEST_NUMBERS)
def test_any_one_digit_changed_fails_the_rule(number: str) -> None:
    for place, ch in enumerate(number):
        for other in "0123456789":
            if other != ch:
                assert not passes_luhn(number[:place] + other + number[place + 1:]), (place, other)


def test_the_groups_of_a_number_may_be_separated_by_spaces_or_hyphens() -> None:
    assert passes_luhn("4111 1111 1111 1111") and passes_luhn("4111-1111-1111-1111") and passes_luhn("4111 - 1111-1111 1111")
    assert not passes_luhn("4111 1111 1111 1112")


@pytest.mark.parametrize(
    "text",
    ["4111111111111111X", "X4111111111111111", "4111.1111.1111.1111", "4111_1111_1111_1111", "4111 1111 1111 111a", "", "   ", "-", "card"])
def test_anything_but_digits_and_the_separators_is_not_a_card_number(text: str) -> None:
    assert not passes_luhn(text)
