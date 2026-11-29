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
