"""The `PermitSource` of the voice gateway over `004-family`'s gate (specs/006-voice VOX-D20; specs/004-family contracts/gate-port.md,
"Replacing the stand-ins"; the same arrangement as `010-vision` VIS-D11).

A call to a speech vendor takes its permit from the learner's gate, for the length of that call. The permit is the gate's own
`GateToken`, read under the gate row's share lock by `AudioGate.transaction()`, the gate of one learner that opens a transaction of its own
(`GateService.audio_gate(learner_id)`, in the learner's scope); it is bound to that transaction and permits nothing once it has ended
(FAM-P1 S2). So the transaction stays open, and holds the row shared, until the block that took the permit ends: a revocation, which
takes the row exclusively, is ordered after the call, and the call that follows sees it. A permit is never kept from one call to the
next, and never for a connection.

The family calls are synchronous (the gate's co-transactions run in the caller's transaction, FAM-D3) and the gateway is not: one
thread enters the gate's block, hands the token over and waits to be told that the call is over, so that a lock that has to be waited
for never stops the event loop and a block that is cancelled at any point (the tutor is stopped in the middle of a sentence, the
tablet goes) lets the row go. A permit that is not given within `acquire_timeout_s` is `GateUnavailable` (nothing is sent), and the
thread that goes on waiting for the row lets it go the moment it gets it; a permit that is never given back is let go after
`max_hold_s`, and the token is then not current: it permits nothing.

The end of a block waits at most `release_wait_s` for the gate's transaction to end: the tutor is stopped through this block (a barge-in
cancels the stream while the connection's lock is held), and a database that is slow to commit must not hold the learner's voice on; the
transaction ends by itself in its thread, and the row is held until it has, whatever this waits for.

A gate that cannot be read is `GateUnavailable`, with nothing said of why: no token, no call."""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from socratic_ai_tutor.family.contracts import AudioGate, GateToken

from ..application.ports import GateUnavailable

UNAVAILABLE = "the learner gate could not be read"


class GatePermits:
    def __init__(
        self, gate: AudioGate, *, max_hold_s: float = 15.0, acquire_timeout_s: float = 5.0, release_wait_s: float = 1.0
    ) -> None:
        if not max_hold_s > 0:
            raise ValueError("the longest hold of a permit is positive")
        if not acquire_timeout_s > 0:
            raise ValueError("the longest wait for a permit is positive")
        if not release_wait_s > 0:
            raise ValueError("the longest wait for a permit's transaction to end is positive")
        self._gate, self._max_hold_s, self._acquire_timeout_s, self._release_wait_s = gate, max_hold_s, acquire_timeout_s, release_wait_s

    @asynccontextmanager
    async def permit(self) -> AsyncIterator[GateToken]:
        ready: concurrent.futures.Future[GateToken] = concurrent.futures.Future()
        release = threading.Event()
        holder = threading.Thread(target=self._hold, args=(ready, release), name="voice-permit", daemon=True)
        holder.start()
        token: GateToken | None = None
        try:
            try:
                token = await asyncio.wait_for(asyncio.wrap_future(ready), self._acquire_timeout_s)
            except Exception as problem:  # a cancellation is not an Exception and passes through
                raise GateUnavailable(UNAVAILABLE) from problem
            yield token
        finally:
            release.set()
            if token is not None:  # it is past the wait for the gate: the thread ends as soon as its transaction has
                await asyncio.to_thread(holder.join, self._release_wait_s)

    def _hold(self, ready: concurrent.futures.Future[GateToken], release: threading.Event) -> None:
        try:
            with self._gate.transaction() as token:
                if ready.cancelled():  # the wait was given up while this thread waited for the row: let it go at once
                    return
                ready.set_result(token)
                release.wait(self._max_hold_s)
        except BaseException as problem:  # noqa: BLE001  (given to the caller that waits for the token; nobody reads a thread's failure)
            if not ready.done():
                ready.set_exception(problem)
