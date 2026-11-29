"""Canonical JSON and the SHA-256 over it (specs/007-evaluation invariants.md, assumption A2).

Every hash of this context (a frozen version's `frozenHash`, a scenario's content hash, a judge configuration's hash, a
benchmark's dataset hash) is `sha256(canonical_json(value))`: keys sorted, no whitespace, UTF-8, no NaN. A value that is
not plain JSON (a set, a datetime, a custom object) has no canonical form and is refused, so two equal contents can never
hash differently and a hash can never depend on an iteration order (EVL-P2 S3).
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

_MAX_DEPTH = 40


def is_json(value: Any, depth: int = 0) -> bool:
    """Whether `value` is plain JSON: None, bool, int, a finite float, text, a list or tuple, a dict with text keys."""
    if depth > _MAX_DEPTH:
        return False
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, (list, tuple)):
        return all(is_json(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and is_json(item, depth + 1) for key, item in value.items())
    return False


def canonical_json(value: Any) -> str:
    """The one text a JSON value is hashed and compared as. Raises `ValueError` (never quoting the value) for non-JSON."""
    if not is_json(value):
        raise ValueError("a value is plain JSON: text, numbers, booleans, null, lists and objects with text keys")
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def sha256_hex(text: str) -> str:
    try:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
    except UnicodeEncodeError:
        raise ValueError("a text to hash is Unicode") from None


def content_hash(value: Any) -> str:
    """The hash of a JSON value's canonical form."""
    return sha256_hex(canonical_json(value))
