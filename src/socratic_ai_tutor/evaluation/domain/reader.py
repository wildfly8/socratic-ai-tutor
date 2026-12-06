"""A total reader of JSON-like values against a schema (docs/implementing-a-context.md: "a decoder is total").

Every input gives a value or a list of `SpecError`s. An error names a stable code and a *path* built only from the schema's own
field names and positions (`script[2].say`), never the input's text: a scenario file may hold a persona's words, a recording's
transcript or an unexpected key, and none of it reaches a log line, a message or a report. The reader never raises for bad input.
"""

from __future__ import annotations

import math
import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SpecError:
    code: str  # missing_field, unknown_field, bad_type, bad_value, too_long, too_many, empty, duplicate, ...
    path: str  # where, from the schema's names and positions only

    def __str__(self) -> str:
        return f"{self.path or '(root)'}: {self.code}"


@dataclass(frozen=True)
class Invalid:
    """What a decoder returns instead of a value: every error it found (never empty)."""

    errors: tuple[SpecError, ...]

    def __str__(self) -> str:
        more = f" (and {len(self.errors) - 1} more)" if len(self.errors) > 1 else ""
        return f"{self.errors[0]}{more}"


def join(path: str, name: str | int) -> str:
    """`join("script", 2)` is `script[2]`; `join("script[2]", "say")` is `script[2].say`."""
    if isinstance(name, int):
        return f"{path}[{name}]"
    return f"{path}.{name}" if path else name


class Reader:
    """Collects the errors of one read; a `None` result means the error is recorded and the value is not usable."""

    def __init__(self) -> None:
        self.errors: list[SpecError] = []

    def fail(self, code: str, path: str) -> None:
        self.errors.append(SpecError(code, path))

    def invalid(self) -> Invalid | None:
        """The errors of the read as a result, or none if it found none."""
        return Invalid(tuple(self.errors)) if self.errors else None

    def obj(self, value: Any, path: str, *, required: Collection[str] = (), optional: Collection[str] = ()) -> dict[str, Any] | None:
        """A mapping with the required keys and no keys outside required and optional (one `unknown_field` per mapping)."""
        if not isinstance(value, dict):
            self.fail("bad_type", path)
            return None
        for key in required:
            if key not in value:
                self.fail("missing_field", join(path, key))
        allowed = set(required) | set(optional)
        if any(not isinstance(key, str) or key not in allowed for key in value):
            self.fail("unknown_field", path)
        return value

    def text(self, value: Any, path: str, *, max_len: int = 200, pattern: str | None = None,
             choices: Collection[str] | None = None) -> str | None:
        if not isinstance(value, str):
            self.fail("bad_type", path)
            return None
        if not value.strip():
            self.fail("empty", path)
            return None
        if len(value) > max_len:
            self.fail("too_long", path)
            return None
        if pattern is not None and re.fullmatch(pattern, value) is None:
            self.fail("bad_value", path)
            return None
        if choices is not None and value not in choices:
            self.fail("bad_value", path)
            return None
        return value

    def integer(self, value: Any, path: str, *, minimum: int | None = None, maximum: int | None = None) -> int | None:
        if isinstance(value, bool) or not isinstance(value, int):
            self.fail("bad_type", path)
            return None
        if (minimum is not None and value < minimum) or (maximum is not None and value > maximum):
            self.fail("bad_value", path)
            return None
        return value

    def real(self, value: Any, path: str, *, minimum: float | None = None, maximum: float | None = None) -> float | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            self.fail("bad_type", path)
            return None
        try:
            number = float(value)
        except OverflowError:
            self.fail("bad_value", path)
            return None
        if not math.isfinite(number) or (minimum is not None and number < minimum) or (maximum is not None and number > maximum):
            self.fail("bad_value", path)
            return None
        return number

    def flag(self, value: Any, path: str) -> bool | None:
        if not isinstance(value, bool):
            self.fail("bad_type", path)
            return None
        return value

    def items(self, value: Any, path: str, *, min_items: int = 0, max_items: int = 1000) -> list[Any] | None:
        if not isinstance(value, list):
            self.fail("bad_type", path)
            return None
        if len(value) < min_items:
            self.fail("empty" if min_items == 1 else "too_few", path)
            return None
        if len(value) > max_items:
            self.fail("too_many", path)
            return None
        return value

    def unique(self, values: list[Any], path: str) -> bool:
        """Whether the already-read values (all hashable) are distinct; a repeat is one `duplicate` at `path`."""
        if len(set(values)) != len(values):
            self.fail("duplicate", path)
            return False
        return True
