"""In-memory stand-ins of the class audio gate and the object store for room audio (006-voice VOX-I3, T054). Synthetic only.

`FakeClassGate` has the semantics `004` gives the class audio gate (FAM-D29, FAM-D32): one transaction holds the share lock of every
named child's gate row, taken in ascending id order, and yields one token per child; a change of consent takes a child's lock
exclusively. The real one is `004`'s, which does not exist yet: this fake stands in until it does.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass

from arkacademy.voice.application.ports import GateToken
from tests.fakes_voice import FakeGate


class FakeClassGate:
    def __init__(self, children: dict[str, FakeGate]) -> None:
        self.children = children
        self.transactions: list[tuple[str, ...]] = []
        self.in_transaction = False
        self._guard = threading.RLock()

    @contextmanager
    def transaction(self, child_ids: Sequence[str]):
        names = tuple(sorted(child_ids))
        with ExitStack() as stack:
            tokens = []
            for name in names:  # ascending order: no two transactions can wait for each other
                gate = self.children.get(name)
                if gate is None:
                    tokens.append(GateToken(False, frozenset(), 0))  # a child without a gate: a token that permits nothing
                    continue
                token = stack.enter_context(gate.transaction())
                tokens.append(token)
            with self._guard:
                self.transactions.append(names)
                self.in_transaction = True
            try:
                yield tuple(tokens)
            finally:
                with self._guard:
                    self.in_transaction = False

    def audio_granted_now(self, child_id: str) -> bool:
        gate = self.children.get(child_id)
        return gate is not None and gate.audio_granted_now()


@dataclass(frozen=True)
class RoomPut:
    key: str
    size: int
    in_transaction: bool  # the write happened inside the class gate's transaction (S1)
    granted_for_every_holder: bool  # at that very moment every holder's `audio` scope was granted (P)


class FakeRoomObjects:
    """Records, for every write, what every holder's gate said at that very moment."""

    def __init__(self, gate: FakeClassGate, holders: Sequence[str]) -> None:
        self.gate, self.holders = gate, tuple(holders)
        self.puts: list[RoomPut] = []

    def put(self, key: str, data: bytes, *, expires_in_days: int) -> None:
        everyone = all(self.gate.audio_granted_now(h) for h in self.holders)
        self.puts.append(RoomPut(key, len(data), self.gate.in_transaction, everyone))
