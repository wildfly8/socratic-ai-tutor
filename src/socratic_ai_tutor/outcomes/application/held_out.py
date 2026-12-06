"""`HeldOutPort`: the claims an enrolled learner's sessions must not teach or state (specs/008-outcomes OUT-P1 S1, FR-OUT-5; T033, T103).

`001`'s session assembler calls it in the session's *start transaction*: `held_out_in` takes the learner's lock (shared) in that
transaction, so that the delay-window job, which takes it exclusively before it opens the window, either commits before the session
reads the set or waits for the session to commit and then ends it (S1, S3). Nothing is cached: the set is read from the enrollment every
time (a cached set is the counterexample to induction of OUT-P1). A learner who is not enrolled has no held-out claims (empty, not an
error), and neither does one who has withdrawn or completed the delayed test (OUT-D16). The set is `ClaimRef`s of `003`, converted from
the protocol's pins (`refs.py`).
"""

from __future__ import annotations

from socratic_ai_tutor.curriculum.contracts import ClaimRef
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.enrollment import Enrollment
from socratic_ai_tutor.outcomes.domain.held_out import held_out_claims

from .ports import PILOT_PROTOCOL_ID, OutcomesTransaction, OutcomesUnitOfWork, protocol_stream
from .refs import claim_ref


def held_out_refs(protocol: P.ProtocolState | None, enrollment: Enrollment | None) -> frozenset[ClaimRef]:
    """The held-out set of a learner as `ClaimRef`s: empty unless the protocol is locked and the learner is an active enrollment."""
    if protocol is None or protocol.status is not P.Status.LOCKED:
        return frozenset()
    return frozenset(claim_ref(pin) for pin in held_out_claims(protocol.content, enrollment))


class HeldOutService:
    def __init__(self, uow: OutcomesUnitOfWork, protocol_id: str = PILOT_PROTOCOL_ID) -> None:
        self._uow, self._protocol_id = uow, protocol_id

    async def held_out_in(self, tx: OutcomesTransaction, learner_id: str) -> frozenset[ClaimRef]:
        """The held-out set as seen in the caller's transaction, with the learner's lock taken shared (the caller commits or rolls back)."""
        await tx.lock_learner(learner_id, exclusive=False)
        protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
        return held_out_refs(protocol, await tx.enrollment_of(learner_id))

    async def held_out(self, learner_id: str) -> frozenset[ClaimRef]:
        """The same, in a transaction of its own."""
        async with self._uow.begin() as tx:
            return await self.held_out_in(tx, learner_id)
