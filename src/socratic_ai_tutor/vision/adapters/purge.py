"""The vision context's entry in the deletion manifest (specs/010-vision VIS-I2, T056; specs/004-family FR-FAM-7, FAM-D10, T110).

`VisionSession` is ephemeral (VIS-I2): a frame is held in memory for at most two seconds and never written, logged or traced, and the only
thing published is a taxonomy observation that is never stored here. So the context holds no rows and the manifest's entry is a *proof*,
not a deletion: `VisionPurgeTarget.purge(learner_id)` (schema `vision`) refuses unless the learner's gate says `Deleted`, closes every live
route of the learner (the camera is told to stop, every held frame is forgotten, nothing arms the session again), and then checks what
could still hold their data: no route holds a frame or a buffered capture, and every probe of a store that a deployment might attach in
the context's name (`persisted`: a callable that counts what is held for a learner, none exist today) answers zero. If anything is held the
call raises `StillHeld` with a fixed word, so that the deletion job keeps the schema as not yet done instead of recording a purge that
proved nothing. `tests/unit/vision/test_purge_target.py` also scans the context's source for any way to persist (a file, a database, a
pickle, a log), so that the day one is added, this entry has to learn to purge it.

The route's close is asynchronous and the manifest's job is synchronous: it runs in a loop of its own, in a thread when a loop is already
running (as `progress`'s and `outcomes`'s targets do).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
from collections.abc import Callable, Coroutine, Sequence
from typing import Any, Protocol, TypeVar

from socratic_ai_tutor.family.contracts import DeletionGate, require_deleted
from socratic_ai_tutor.shared.ids import is_valid_id

T = TypeVar("T")
SCHEMA = "vision"


class StillHeld(Exception):
    """Something of the learner is still held after the purge. The message is a fixed word, never what is held."""


class LiveRoute(Protocol):
    """What the purge needs of a `VisionRoute`: close it, and say whether it still holds a frame."""

    @property
    def held_frames(self) -> int: ...

    async def close(self) -> None: ...


def _run(coroutine: Coroutine[Any, Any, T]) -> T:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:  # a loop runs here: this one runs in a thread of its own
        return pool.submit(asyncio.run, coroutine).result()


class VisionPurgeTarget:
    """`family.contracts.PurgeTarget` for the manifest key `vision`: idempotent, refused unless the gate says `Deleted`, and complete only
    when nothing of the learner is held."""

    schema = SCHEMA

    def __init__(self, gate: DeletionGate, routes_of: Callable[[str], Sequence[LiveRoute]] = lambda _learner: (),
                 persisted: Sequence[Callable[[str], int]] = ()) -> None:
        self._gate, self._routes_of, self._persisted = gate, routes_of, tuple(persisted)

    def purge(self, learner_id: str) -> None:
        require_deleted(self._gate, learner_id, valid=is_valid_id(learner_id))
        routes = tuple(self._routes_of(learner_id))
        for route in routes:
            _run(route.close())
        if any(route.held_frames for route in routes):
            raise StillHeld("frames")
        if any(held(learner_id) for held in self._persisted):
            raise StillHeld("stored")
