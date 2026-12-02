"""Typed identifiers and their generators (`009-platform` owns the shared kernel, specs/README.md).

Domain code never draws an id: it receives one from the application layer (a deterministic command id derived from the
inputs, or a UUIDv7 from `IdGenerator`), so that a state machine stays a function of its inputs.
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
from collections.abc import Callable
from typing import NewType, Protocol

ChildId = NewType("ChildId", str)
GuardianId = NewType("GuardianId", str)
HouseholdId = NewType("HouseholdId", str)
SessionId = NewType("SessionId", str)
EventId = NewType("EventId", str)
ClassId = NewType("ClassId", str)
OperatorId = NewType("OperatorId", str)

_ID = re.compile(r"[A-Za-z0-9_.:-]{1,100}")


def is_valid_id(value: object) -> bool:
    """The rule every id obeys on the wire and in storage: one to a hundred of letters, digits and `_ . : -`."""
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def require_id(value: object, what: str = "an id") -> str:
    if not is_valid_id(value):
        raise ValueError(f"{what} is a short identifier")
    return value  # type: ignore[return-value]


class IdGenerator(Protocol):
    def new(self) -> str: ...


class Uuid7Generator:
    """UUIDv7 (RFC 9562): 48 bits of Unix time in milliseconds, then randomness; strictly increasing in one process.

    Within one millisecond the 12 bits after the version count up, so two ids never compare the wrong way round; if
    they run out, the timestamp moves on by a millisecond.
    """

    def __init__(
        self,
        now_ms: Callable[[], int] = lambda: time.time_ns() // 1_000_000,
        random_bytes: Callable[[int], bytes] = os.urandom,
    ) -> None:
        self._now_ms, self._random = now_ms, random_bytes
        self._last_ms = -1
        self._counter = 0
        self._lock = threading.Lock()

    def new(self) -> str:
        with self._lock:
            ms = max(self._now_ms(), self._last_ms)
            if ms == self._last_ms:
                self._counter += 1
                if self._counter > 0xFFF:
                    ms += 1
                    self._counter = 0
            else:
                self._counter = int.from_bytes(self._random(2), "big") & 0x7FF  # leave room to count up
            self._last_ms = ms
            counter = self._counter
        tail = int.from_bytes(self._random(8), "big") & ((1 << 62) - 1)
        value = (ms & ((1 << 48) - 1)) << 80 | 0x7 << 76 | counter << 64 | 0b10 << 62 | tail
        return str(uuid.UUID(int=value))


class SequentialIds:
    """Deterministic ids for tests and replays: `<prefix>-1`, `<prefix>-2`, ..."""

    def __init__(self, prefix: str = "id") -> None:
        self._prefix = require_id(prefix, "a prefix")
        self._next = 1

    def new(self) -> str:
        value = f"{self._prefix}-{self._next}"
        self._next += 1
        return value
