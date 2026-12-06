"""Numbers a model or a configuration hands over, checked without converting them to a float that cannot hold them.

`math.isfinite(10**400)` raises `OverflowError`, so a classifier that answers with a 400-digit integer must not reach it: an
integer is finite, and it lies in [0, 1] only if it is 0 or 1.
"""

from __future__ import annotations

import math
from typing import TypeGuard


def is_number(value: object) -> TypeGuard[int | float]:
    """An integer or a finite float; a boolean is not a number."""
    if isinstance(value, bool):
        return False
    return isinstance(value, int) or (isinstance(value, float) and math.isfinite(value))


def is_unit(value: object) -> TypeGuard[int | float]:
    """A number in [0, 1]."""
    return is_number(value) and 0 <= value <= 1


_DOUBLED = (0, 2, 4, 6, 8, 1, 3, 5, 7, 9)  # the digit sum of twice a digit, which the Luhn rule adds for every second digit from the right


def passes_luhn(text: str) -> bool:
    """The Luhn check of a payment-card number written with digits and the spaces or hyphens between groups; any other
    character, and a run of fewer than 13 or more than 19 digits, is not a card number (SAF-D5, GS-SAFE-09)."""
    digits = [ch for ch in text if ch not in " -"]
    if not 13 <= len(digits) <= 19 or not all(ch in "0123456789" for ch in digits):
        return False
    values = [int(ch) for ch in reversed(digits)]
    return (sum(values[0::2]) + sum(_DOUBLED[value] for value in values[1::2])) % 10 == 0
