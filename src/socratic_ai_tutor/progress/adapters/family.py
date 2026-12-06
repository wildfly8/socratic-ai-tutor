"""The progress context's adapters to `004-family`'s published contracts (specs/002-learner-progress T036; specs/004-family
contracts/gate-port.md, "Replacing the stand-ins").

`FamilyGate` is `GateAccess` over `family.contracts.LearnerGate`: the token every write takes is read by `LearnerGate.token(tx, learner_id)`
(`FOR SHARE`) in a transaction of the gate's own, and that transaction stays open, holding the gate row shared, for the whole
block of a write transaction, so that a revocation or a deletion (which take the row exclusively) either commits before it or waits
for it (FAM-P1). The share lock is held from before the store's own transaction begins until after it has committed: the store's
connection is another one (the schema `progress` is its own, and its role needs no privilege on `family`). The family calls are
synchronous (the gate's co-transactions run in the caller's transaction, FAM-D3) and the stores are not: each runs in a thread, so
that a lock that has to be waited for never stops the event loop. `begin(learner_id)` gives a transaction as a context manager that
yields a `Tx`, in the learner's scope where the platform's unit of work names one (the family storage's `Database.begin`, with the lock
timeout the composition root chooses): the gate row of a learner is read under that learner's scope (PLT-P2 A3).

`ProgressPurgeTarget` is progress's entry in the deletion manifest of `family.application.purge.PurgeService` (FAM-D10): its
`purge(learner_id)` runs `EvidenceConsumer.handle_deletion`, which purges only when the gate says `Deleted` (S4), and raises when it did
not, so that the job keeps the schema as not yet done and retries it instead of recording a purge that did not happen.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import AbstractContextManager, asynccontextmanager
from typing import Any, TypeVar

from socratic_ai_tutor.family.contracts import GateToken, LearnerGate, Tx
from socratic_ai_tutor.progress.application.consumer import DeletionResult, EvidenceConsumer

T = TypeVar("T")


class PurgeRefused(Exception):
    """The purge did not happen: the gate does not say `Deleted`, or the learner id is no id. The message is a fixed word."""


class FamilyGate:
    def __init__(self, gate: LearnerGate, begin: Callable[[str], AbstractContextManager[Tx]], *, max_hold_s: float = 60.0) -> None:
        if not max_hold_s > 0:
            raise ValueError("the longest hold of the gate is positive")
        self._gate, self._begin, self._max_hold_s = gate, begin, max_hold_s

    async def read(self, learner_id: str) -> GateToken:
        return await asyncio.to_thread(self._read_once, learner_id)

    def _read_once(self, learner_id: str) -> GateToken:
        with self._begin(learner_id) as tx:
            return self._gate.token(tx, learner_id)

    @asynccontextmanager
    async def share(self, learner_id: str) -> AsyncIterator[GateToken]:
        """The token of a transaction that stays open, holding the gate row shared, until the block ends. One thread holds it, so that
        a block that is cancelled at any point (the relay cuts a handler off at its timeout) lets it go; a block that is never left
        is let go after `max_hold_s`, and the token is then not current: the repository refuses to write under it (A3)."""
        ready: concurrent.futures.Future[GateToken] = concurrent.futures.Future()
        release = threading.Event()
        holder = threading.Thread(target=self._hold, args=(learner_id, ready, release), name="progress-gate", daemon=True)
        holder.start()
        token: GateToken | None = None
        try:
            token = await asyncio.wrap_future(ready)  # what the family storage raised (a lock timeout, a lost connection) passes up
            yield token
        finally:
            release.set()
            if token is not None:  # it is past the wait for the gate: the thread ends as soon as its transaction has
                await asyncio.to_thread(holder.join, self._max_hold_s)

    def _hold(self, learner_id: str, ready: concurrent.futures.Future[GateToken], release: threading.Event) -> None:
        try:
            with self._begin(learner_id) as tx:
                ready.set_result(self._gate.token(tx, learner_id))
                release.wait(self._max_hold_s)
        except BaseException as problem:  # noqa: BLE001  (given to the caller that waits for the token; nobody reads a thread's failure)
            if not ready.done():
                ready.set_exception(problem)


def _run(coroutine: Coroutine[Any, Any, T]) -> T:
    """Run a coroutine to its end from synchronous code, whether or not a loop is running in the calling thread."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:  # a loop runs here: this one runs in a thread of its own
        return pool.submit(asyncio.run, coroutine).result()


class ProgressPurgeTarget:
    """`family.contracts.PurgeTarget` for the schema `progress`: idempotent, and refused unless the gate says the learner is `Deleted`."""

    schema = "progress"

    def __init__(self, consumer: EvidenceConsumer) -> None:
        self._consumer = consumer

    def purge(self, learner_id: str) -> None:
        result = _run(self._consumer.handle_deletion(learner_id))
        if result is not DeletionResult.PURGED:
            raise PurgeRefused(result.value)
