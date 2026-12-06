"""Canonical serialization and content hashes (specs/008-outcomes invariants.md A2, OUT-I1, OUT-I5).

`hash` is SHA-256 over the canonical serialization: UTF-8 JSON with sorted keys and no spaces, in which

- a dataclass is an object of its fields, an enumeration is its value, a tuple or list is an array, a set is an array sorted by
  the canonical form of its members, a mapping is an object (its keys are text);
- an integer, a boolean, a text and null are themselves, a `Fraction` is its text (`"7/10"`, `"2"`), a date is ISO 8601 and a
  time is ISO 8601 in UTC (a time without a zone, or in another zone, is refused);
- a float is refused (the pilot's numbers are exact: integers and fractions), and so is anything else, learner data included.

The same content gives the same hash on every machine and in every process, which is what the protocol's lock and the snapshot's
content address stand on.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from enum import Enum
from fractions import Fraction
from typing import Any


def _text(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def to_jsonable(value: Any) -> Any:
    """`value` as plain JSON data in the canonical form; raises `TypeError` for what has no canonical form."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        raise TypeError("a float is not canonical: use an integer or a Fraction")
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, datetime):
        if value.utcoffset() != timedelta(0):
            raise TypeError("a time is canonical only in UTC")
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return to_jsonable(value.value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: to_jsonable(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("the keys of a mapping are text")
        return {key: to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted((to_jsonable(item) for item in value), key=_text)
    if isinstance(value, (tuple, list)):
        return [to_jsonable(item) for item in value]
    raise TypeError(f"{type(value).__name__} has no canonical form")


def canonical(value: Any) -> str:
    """The canonical JSON text of `value`."""
    return _text(to_jsonable(value))


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def digest(value: Any) -> str:
    """The hash of `value`: SHA-256 of its canonical JSON text, in lower-case hexadecimal."""
    return sha256_hex(canonical(value))
