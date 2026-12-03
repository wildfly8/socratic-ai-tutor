"""The outcomes context's adapter to `004-family`'s published contracts (specs/004-family FR-FAM-7, FAM-D10; specs/008-outcomes OUT-D17,
OUT-Q8, T042).

`OutcomesPurgeTarget` is this context's entry in the deletion manifest (`family.contracts.PurgeTarget`, schema `outcomes`):
`family.deletion` schedules a job for a deleted child, and the job calls each context's target until it has finished. `purge(child_id)`
runs `outcomes.purge_child`, which deletes the child's own rows (assessments, offer, surveys, exposure ledger, lock) and replaces the
child's id in the register with a tombstone, so that the pseudonymous enrollment (its number, arm and participant key) and the frozen
snapshots stay complete and nothing links them to the child any more (OUT-D17; whether counsel accepts this reading is OUT-Q8).

It is idempotent, and it refuses unless the child gate says the child is `Deleted`: a revocation ends the use of a child's data and
removes none of it, and a purge on any other word would destroy a pilot child's record (`progress`'s `ProgressPurgeTarget` has the same
rule, LRN S4). The manifest's job is synchronous and the store is not, so the purge runs in a loop of its own, in a thread when a loop
is already running.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
from collections.abc import Coroutine
from typing import Any, Protocol, TypeVar

from socratic_ai_tutor.outcomes.application.ports import ChildGateReader
from socratic_ai_tutor.shared.ids import is_valid_id

T = TypeVar("T")
DELETED = "deleted"  # `GateToken.consent_status` of a deleted child: absorbing (FAM-I1), and what a purge waits for


class PurgeRefused(Exception):
    """The purge did not happen: the child id is no id, or the gate does not say `Deleted`. The message is a fixed word."""


class PurgingStore(Protocol):
    async def purge_child(self, child_id: str) -> str:
        """Delete the child's own rows and leave the enrollment under a tombstone; the tombstone is the answer."""


def _run(coroutine: Coroutine[Any, Any, T]) -> T:
    """Run a coroutine to its end from synchronous code, whether or not a loop is running in the calling thread."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coroutine)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:  # a loop runs here: this one runs in a thread of its own
        return pool.submit(asyncio.run, coroutine).result()


class OutcomesPurgeTarget:
    """`family.contracts.PurgeTarget` for the schema `outcomes`."""

    schema = "outcomes"

    def __init__(self, store: PurgingStore, gate: ChildGateReader) -> None:
        self._store, self._gate = store, gate

    def purge(self, child_id: str) -> None:
        if not is_valid_id(child_id):
            raise PurgeRefused("invalid")
        if _run(self._gate.token(child_id)).consent_status != DELETED:
            raise PurgeRefused("not_deleted")
        _run(self._store.purge_child(child_id))
