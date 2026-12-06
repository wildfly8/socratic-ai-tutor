"""Canonical serialization and hashes of curriculum content (specs/003-curriculum invariants.md, assumption A2).

A hash is `sha256:` and the SHA-256 of one exact serialization: JSON with sorted keys, no insignificant space, text in Unicode NFC
(so the same words typed with composed or decomposed accents hash alike), non-ASCII text kept as itself, sets sorted by their own
serialization, a time as its ISO 8601 string. The same content gives the same hash whatever order it was built in, and a change to
any field gives another hash. Nothing here reads a clock or draws a number.

A *text hash* is another thing: the bare lower-case hexadecimal SHA-256 of a text's UTF-8 bytes, which is what `005-safety` binds a
verdict to (`sha256_hex`).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum

HASH_PREFIX = "sha256:"
_HASH = re.compile(r"sha256:[0-9a-f]{64}")


def _dump(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def canonical(value: object) -> object:
    """`value` as plain JSON data: dataclasses and mappings as objects, tuples as lists, sets as sorted lists, text in NFC."""
    if isinstance(value, Enum):
        return canonical(value.value)
    if isinstance(value, str):
        return _nfc(value)
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("a number is finite")
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: canonical(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, (tuple, list)):
        return [canonical(item) for item in value]
    if isinstance(value, (frozenset, set)):
        return sorted((canonical(item) for item in value), key=_dump)
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("a mapping key is a string")
        return {_nfc(key): canonical(item) for key, item in value.items()}
    raise TypeError(f"cannot hash a value of type {type(value).__name__}")


def canonical_json(value: object) -> str:
    return _dump(canonical(value))


def sha256_hex(text: str) -> str:
    """The text hash: lower-case hexadecimal SHA-256 of the UTF-8 text, as `005-safety` computes it. Total: a lone surrogate, which
    `str.encode` refuses, is hashed as it stands, so that no draft however malformed can make a hash raise."""
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def content_hash(value: object) -> str:
    """The hash of the canonical serialization of `value` (a unit's record, an inquiry's content): `sha256:` and 64 hex digits."""
    return HASH_PREFIX + sha256_hex(canonical_json(value))


def is_hash(value: object) -> bool:
    """Whether `value` has the form of `content_hash`'s result."""
    return isinstance(value, str) and _HASH.fullmatch(value) is not None
