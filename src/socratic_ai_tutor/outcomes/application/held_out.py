"""`HeldOutPort`: the words an enrolled child's lessons must not meet (specs/008-outcomes OUT-P1 S1, FR-OUT-5; T033).

`001`'s lesson assembler calls it in the lesson's *start transaction*: `held_out_in` takes the child's lock (shared) in that transaction, so
that the delay-window job, which takes it exclusively before it opens the window, either commits before the lesson reads the set or waits
for the lesson to commit and then ends it (S1, S3). Nothing is cached: the set is read from the enrollment every time (a cached set is the
counterexample to induction of OUT-P1). A child who is not enrolled has no held-out words (empty, not an error), and neither does one
who has withdrawn or completed the delayed test (OUT-D16).
"""

from __future__ import annotations

from socratic_ai_tutor.curriculum.contracts import ItemRef
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.enrollment import Enrollment
from socratic_ai_tutor.outcomes.domain.held_out import held_out_words

from .ports import PILOT_PROTOCOL_ID, OutcomesTransaction, OutcomesUnitOfWork, protocol_stream


def held_out_refs(protocol: P.ProtocolState | None, enrollment: Enrollment | None) -> frozenset[ItemRef]:
    """The held-out set of a child as `ItemRef`s: empty unless the protocol is locked and the child is an active enrollment."""
    if protocol is None or protocol.status is not P.Status.LOCKED:
        return frozenset()
    return frozenset(ItemRef(word.item_id, word.version) for word in held_out_words(protocol.content, enrollment))


class HeldOutService:
    def __init__(self, uow: OutcomesUnitOfWork, protocol_id: str = PILOT_PROTOCOL_ID) -> None:
        self._uow, self._protocol_id = uow, protocol_id

    async def held_out_in(self, tx: OutcomesTransaction, learner_id: str) -> frozenset[ItemRef]:
        """The held-out set as seen in the caller's transaction, with the child's lock taken shared (the caller commits or rolls back)."""
        await tx.lock_child(learner_id, exclusive=False)
        protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
        return held_out_refs(protocol, await tx.enrollment_of(learner_id))

    async def held_out(self, learner_id: str) -> frozenset[ItemRef]:
        """The same, in a transaction of its own."""
        async with self._uow.begin() as tx:
            return await self.held_out_in(tx, learner_id)
