"""The `GateReader` of the vision route over `004-family`'s gate (specs/010-vision T043, VIS-D11; specs/004-family
contracts/gate-port.md, "Replacing the stand-ins").

`GateView` stays in the vision domain, which cannot import `family`: this adapter builds it from `LearnerGate.token` (consent,
scopes, the consent epoch), the deployment's flag and `001`'s lesson epoch, each asked at every read. The token is bound to the
transaction that read it and permits nothing after it ends (FAM-P1 S2), so it is not handed on with the view: the view is read in
a transaction of the gate's own that ends at once and leaves no lock, and a partner call gets its own token through `permit()`,
for the length of the call (the gate row is held shared meanwhile: a revocation, which takes it exclusively, waits for the call).

The family calls are synchronous (the gate's co-transactions run in the caller's transaction, FAM-D3) and the route is not: each runs
in a thread, so that a lock that has to be waited for never stops the loop. `begin(learner_id)` gives a transaction as a context
manager that yields a `Tx`, in the learner's scope where the platform's unit of work names one (the family storage's `Database.begin`,
with the lock timeout the composition root chooses); nothing here reads `family`'s tables.

A gate that cannot be read is `GateUnavailable`, with nothing said of why: the route closes the camera (no token, no camera)."""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractContextManager, asynccontextmanager

from socratic_ai_tutor.family.contracts import GateToken, LearnerGate, Tx

from ..application.ports import GateUnavailable
from ..domain.session import GateView

UNAVAILABLE = "the learner gate could not be read"


class FamilyGateReader:
    def __init__(
        self,
        gate: LearnerGate,
        begin: Callable[[str], AbstractContextManager[Tx]],
        learner_id: str,
        *,
        gate_open: Callable[[], bool],
        session_epoch: Callable[[], int],
        max_hold_s: float = 10.0,
    ) -> None:
        if not max_hold_s > 0:
            raise ValueError("the longest hold of a permit is positive")
        self._gate, self._begin, self._learner_id = gate, begin, learner_id
        self._gate_open, self._session_epoch, self._max_hold_s = gate_open, session_epoch, max_hold_s

    async def read(self) -> GateView:
        try:
            token = await asyncio.to_thread(self._read_once)
        except Exception as problem:  # whatever went wrong, the gate cannot be shown to hold: nothing is quoted
            raise GateUnavailable(UNAVAILABLE) from problem
        return GateView(
            gate_open=self._gate_open(),
            consent_granted=token.consent_granted,
            scopes=token.scopes,
            consent_epoch=token.consent_epoch,
            session_epoch=self._session_epoch(),
        )

    def _read_once(self) -> GateToken:
        with self._begin(self._learner_id) as tx:
            return self._gate.token(tx, self._learner_id)

    @asynccontextmanager
    async def permit(self) -> AsyncIterator[GateToken]:
        """A token whose transaction stays open, holding the gate row shared, until the block ends. One thread holds it, so that a
        block that is cancelled at any point, while waiting for the token or in the middle of the call, lets it go; a block that
        is never left (the route died) is let go after `max_hold_s`."""
        ready: concurrent.futures.Future[GateToken] = concurrent.futures.Future()
        release = threading.Event()
        holder = threading.Thread(target=self._hold, args=(ready, release), name="vision-permit", daemon=True)
        holder.start()
        token: GateToken | None = None
        try:
            try:
                token = await asyncio.wrap_future(ready)
            except Exception as problem:  # a cancellation is not an Exception and passes through
                raise GateUnavailable(UNAVAILABLE) from problem
            yield token
        finally:
            release.set()
            if token is not None:  # it is past the wait for the gate: the thread ends as soon as its transaction has
                await asyncio.to_thread(holder.join, self._max_hold_s)

    def _hold(self, ready: concurrent.futures.Future[GateToken], release: threading.Event) -> None:
        try:
            with self._begin(self._learner_id) as tx:
                ready.set_result(self._gate.token(tx, self._learner_id))
                release.wait(self._max_hold_s)
        except BaseException as problem:  # noqa: BLE001  (given to the caller that waits for the token; nobody reads a thread's failure)
            if not ready.done():
                ready.set_exception(problem)
