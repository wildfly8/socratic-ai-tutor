"""Learner data that refuses to become text by accident (`009-platform` PLT-P1 S2, `004-family` section 7: what is personal data).

What a learner said or typed, a nickname, an account's contact, a declared jurisdiction or time zone, a camera frame never
reaches a log line, a span attribute or an exception message through `str()`, an f-string or a `%s`: those raise `LearnerDataError`,
`repr` shows only a size, and pickling is refused. Reading the value is one explicit call, `reveal()`, which a reviewer can grep for.
The module and its names (`learnerdata`, `LearnerValue`, `LearnerDataError`, `GuardianContact`) are the earlier product's; the mechanical
rename (009 T103) takes them to the learner's.
"""

from __future__ import annotations

from typing import Any, NoReturn


class LearnerDataError(Exception):
    """Learner data was about to become text."""


class LearnerValue:
    """A value that is personal data of a learner. A subclass defines `_check` (and `_size` where `len` is not what a log may say) and
    declares `__slots__`; `004` derives a learner's jurisdiction and time zone from it. A subclass defines none of the methods that would
    let the value out (its own `__str__`, `__repr__`, pickling, iteration, a conversion): `tests/architecture/test_learner_data_types.py`
    finds every subclass in the source and holds it to that (PLT-P1 S2)."""

    __slots__ = ("_value",)
    _value: Any
    _what = "learner data"

    def __init__(self, value: Any) -> None:
        self._check(value)
        object.__setattr__(self, "_value", value)

    def _check(self, value: Any) -> None:  # overridden
        raise NotImplementedError

    def _size(self) -> str:
        return f"size={len(self._value)}"

    def reveal(self) -> Any:
        return self._value

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("learner data is immutable")

    def __str__(self) -> str:
        raise LearnerDataError(f"{type(self).__name__} cannot be turned into text; reveal() it where it is needed")

    def __format__(self, spec: str) -> str:
        raise LearnerDataError(f"{type(self).__name__} cannot be formatted; reveal() it where it is needed")

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self._size()}>"

    def __reduce__(self) -> NoReturn:
        raise TypeError(f"{type(self).__name__} is not serializable")

    def __eq__(self, other: object) -> bool:
        return type(other) is type(self) and bool(other._value == self._value)

    def __hash__(self) -> int:
        return hash((type(self).__name__, self._value))


class _Text(LearnerValue):
    __slots__ = ()
    _max = 2000

    def _check(self, value: Any) -> None:
        if not isinstance(value, str) or not value.strip() or len(value) > self._max:
            raise ValueError(f"{self._what} is a non-empty text of at most {self._max} characters")


class Transcript(_Text):
    """What the learner said, as recognized, or typed, as received."""

    __slots__ = ()
    _what = "a transcript"


class RedactedText(_Text):
    """Text from which personal information has been removed; still the learner's words."""

    __slots__ = ()
    _what = "redacted text"


class Nickname(_Text):
    """The name a learner is called by in the product; `004` holds the further rules of its form (FAM-D25)."""

    __slots__ = ()
    _what = "a nickname"
    _max = 40


class GuardianContact(_Text):
    """An account's notice address (`004` `Contact`): a guardian's, on a minor's account, or an adult learner's own. The name is the earlier
    product's; the rename (009 T103) takes it to the account's."""

    __slots__ = ()
    _what = "an account's contact"
    _max = 254


class Interests(LearnerValue):
    """Leaving: `004` keeps no interests (FR-FAM-1, FAM-D1), and the type goes, with its entries in the tests, when the last importer does
    (009 T112)."""

    __slots__ = ()
    _what = "interests"

    def _check(self, value: Any) -> None:
        if not isinstance(value, tuple) or len(value) > 20 or not all(isinstance(i, str) and i.strip() for i in value):
            raise ValueError("interests are at most twenty non-empty strings, in a tuple")

    def _size(self) -> str:
        return f"count={len(self._value)}"


class Frame(LearnerValue):
    """One downscaled camera image (`010-vision` VIS-I2): never stored, never logged."""

    __slots__ = ()
    _what = "a frame"

    def _check(self, value: Any) -> None:
        if not isinstance(value, (bytes, bytearray)) or not value:
            raise ValueError("a frame is non-empty bytes")

    def _size(self) -> str:
        return f"bytes={len(self._value)}"
