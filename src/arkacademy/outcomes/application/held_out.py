"""`HeldOutPort`: the words an enrolled child's lessons must not meet (specs/008-outcomes OUT-P1 S1, FR-OUT-5; T033).

`001`'s lesson assembler calls it in the lesson's *start transaction*: `held_out_in` takes the child's lock (shared) in that transaction, so
that the delay-window job, which takes it exclusively before it opens the window, either commits before the lesson reads the set or waits
for the lesson to commit and then ends it (S1, S3). Nothing is cached: the set is read from the enrollment every time (a cached set is the
counterexample to induction of OUT-P1). A child who is not enrolled has no held-out words (empty, not an error), and neither does one
who has withdrawn or completed the delayed test (OUT-D16).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from arkacademy.curriculum.contracts import ItemRef
from arkacademy.outcomes.domain import class_protocol as CP
from arkacademy.outcomes.domain import protocol as P
from arkacademy.outcomes.domain.class_held_out import class_held_out_words, joiner_admitted
from arkacademy.outcomes.domain.enrollment import Enrollment
from arkacademy.outcomes.domain.held_out import held_out_words
from arkacademy.outcomes.domain.words import WordRef

from .ports import (
    CLASS_PROTOCOL_ID,
    PILOT_PROTOCOL_ID,
    OutcomesTransaction,
    OutcomesUnitOfWork,
    class_protocol_stream,
    protocol_stream,
)


def held_out_refs(protocol: P.ProtocolState | None, enrollment: Enrollment | None) -> frozenset[ItemRef]:
    """The held-out set of a child as `ItemRef`s: empty unless the protocol is locked and the child is an active enrollment."""
    if protocol is None or protocol.status is not P.Status.LOCKED:
        return frozenset()
    return frozenset(ItemRef(word.item_id, word.version) for word in held_out_words(protocol.content, enrollment))


def class_held_out_refs(
    protocol: P.ProtocolState | None, enrollments: Sequence[Enrollment | None], class_protocol: CP.ClassProtocolState | None, arm:
    str | None
) -> frozenset[ItemRef]:
    """`H(K)` as `ItemRef`s (OUT-P1 S5): the union of the roster's held-out sets, and the other arm's words when the class has an
    arm and the class
    protocol is locked. A protocol that is not locked holds nobody out of anything (as `held_out_refs`)."""
    home = protocol.content if protocol is not None and protocol.status is P.Status.LOCKED else None
    sets = class_protocol.content.word_sets if class_protocol is not None and class_protocol.status is P.Status.LOCKED else None
    return frozenset(ItemRef(w.item_id, w.version) for w in class_held_out_words(home, enrollments, sets, arm))


class HeldOutService:
    def __init__(self, uow: OutcomesUnitOfWork, protocol_id: str = PILOT_PROTOCOL_ID, class_protocol_id: str = CLASS_PROTOCOL_ID) -> None:
        self._uow, self._protocol_id, self._class_protocol_id = uow, protocol_id, class_protocol_id

    async def held_out_in(self, tx: OutcomesTransaction, learner_id: str) -> frozenset[ItemRef]:
        """The held-out set as seen in the caller's transaction, with the child's lock taken shared (the caller commits or rolls back)."""
        await tx.lock_child(learner_id, exclusive=False)
        protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
        return held_out_refs(protocol, await tx.enrollment_of(learner_id))

    async def held_out(self, learner_id: str) -> frozenset[ItemRef]:
        """The same, in a transaction of its own."""
        async with self._uow.begin() as tx:
            return await self.held_out_in(tx, learner_id)

    async def held_out_for_class_in(self, tx: OutcomesTransaction, roster: Sequence[str], arm: str | None = None) -> frozenset[ItemRef]:
        """`H(K)` as seen in the class assembler's start transaction: the roster's children locked shared in ascending order (so
        two class starts and
        the delay-window job never wait on each other in a cycle), the enrollments read after the locks, nothing cached (OUT-P1 S5)."""
        learners = sorted(set(roster))
        for learner_id in learners:
            await tx.lock_child(learner_id, exclusive=False)
        protocol = P.fold(await tx.read(protocol_stream(self._protocol_id)))
        class_protocol = CP.fold(await tx.read(class_protocol_stream(self._class_protocol_id)))
        return class_held_out_refs(protocol, [await tx.enrollment_of(learner_id) for learner_id in learners], class_protocol, arm)

    async def held_out_for_class(self, roster: Sequence[str], arm: str | None = None) -> frozenset[ItemRef]:
        async with self._uow.begin() as tx:
            return await self.held_out_for_class_in(tx, roster, arm)

    async def joiner_admitted_in(self, tx: OutcomesTransaction, activity_words: Iterable[str], learner_id: str) -> bool:
        """A late joiner is offered the running activity only if none of their held-out words is one of its words (OUT-P1 S5)."""
        return joiner_admitted(activity_words, [WordRef(ref.item_id, ref.version) for ref in await self.held_out_in(tx, learner_id)])
