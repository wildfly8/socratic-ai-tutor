"""Canonical serialization and hashes of curriculum content (specs/003-curriculum invariants.md, assumption A2).

A content hash is SHA-256 over one exact serialization: JSON with sorted keys, no spaces, Korean kept as itself, sets
sorted by their own serialization. The same content gives the same hash whatever order it was built in, and a change to any
field gives another hash. Nothing here reads a clock or draws a number.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import fields, is_dataclass
from enum import Enum


def _dump(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def canonical(value: object) -> object:
    """`value` as plain JSON data: dataclasses and mappings as objects, tuples as lists, sets as sorted lists."""
    if isinstance(value, Enum):
        return canonical(value.value)
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("a number is finite")
        return value
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: canonical(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, (tuple, list)):
        return [canonical(item) for item in value]
    if isinstance(value, (frozenset, set)):
        return sorted((canonical(item) for item in value), key=_dump)
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("a mapping key is a string")
        return {key: canonical(item) for key, item in value.items()}
    raise TypeError(f"cannot hash a value of type {type(value).__name__}")


def canonical_json(value: object) -> str:
    return _dump(canonical(value))


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content_hash(value: object) -> str:
    """The hash of the canonical serialization of `value` (an asset, a plan's content, an item's lexical data)."""
    return sha256_hex(canonical_json(value))
