"""The paid continuation offer's records (specs/008-outcomes FR-OUT-12, OUT-D12; T037). **Dormant since 2026-12-03 (T105)**: no endpoint
reads these records (SC-OUT-11 is withdrawn) and nothing in the pilot makes an offer or states a price; the service stays as a record that
nothing performs.

This service only keeps records. It does not make, send or charge an offer: the product's own billing would do that, on the owner's
word, and what it recorded comes back through `import_acceptance` and `import_decline`, each with the owner's word as an argument
(nothing in this package makes one). An offer is recorded only for a learner that completed the pilot. `expire_due` is a function
that closes the windows nobody accepted in; nothing here runs it on its own.
"""

from __future__ import annotations

from datetime import datetime
from typing import cast

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import offer as O
from socratic_ai_tutor.outcomes.domain.owner import OwnerWord
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.result import Rejection

from .ports import OutcomesTransaction, OutcomesUnitOfWork, offer_stream

INVALID = Rejection("invalid_request", "the request is malformed")


class OfferService:
    def __init__(self, uow: OutcomesUnitOfWork, clock: Clock) -> None:
        self._uow, self._clock = uow, clock

    async def _run(self, tx: OutcomesTransaction, child_id: str, command: O.Command) -> O.Offer | Rejection:
        stream = offer_stream(child_id)
        log = list(await tx.read(stream))
        outcome = O.decide(O.fold(log), command)
        if isinstance(outcome, Rejection):
            return outcome
        await tx.append(stream, outcome, child_id=child_id)
        return cast(O.Offer, O.fold([*log, *outcome]))

    async def record_offer(self, child_id: str, terms_ref: str, word: OwnerWord | None) -> O.Offer | Rejection:
        async with self._uow.begin() as tx:
            try:
                await tx.lock_child(child_id, exclusive=True)
                command = O.RecordOffer(child_id, terms_ref, self._clock.now(), word)
            except ValueError:
                return INVALID
            enrollment = await tx.enrollment_of(child_id)
            if enrollment is None or enrollment.status is not E.EnrollmentStatus.COMPLETED:
                return Rejection("not_a_completing_learner", "the offer goes to a learner that completed the pilot")
            return await self._run(tx, child_id, command)

    async def import_acceptance(self, child_id: str, billing_ref: str, at: datetime, word: OwnerWord | None) -> O.Offer | Rejection:
        async with self._uow.begin() as tx:
            try:
                await tx.lock_child(child_id, exclusive=True)
                command = O.ImportAcceptance(billing_ref, at, word)
            except ValueError:
                return INVALID
            return await self._run(tx, child_id, command)

    async def import_decline(self, child_id: str, at: datetime, word: OwnerWord | None) -> O.Offer | Rejection:
        async with self._uow.begin() as tx:
            try:
                await tx.lock_child(child_id, exclusive=True)
                command = O.ImportDecline(at, word)
            except ValueError:
                return INVALID
            return await self._run(tx, child_id, command)

    async def expire_due(self) -> tuple[str, ...]:
        """Close every open offer whose seven days are over; returns the learners whose offer expired in this call."""
        expired: list[str] = []
        async with self._uow.begin() as tx:
            now = self._clock.now()
            for stream in await tx.streams("offer:"):
                child_id = stream.removeprefix("offer:")
                await tx.lock_child(child_id, exclusive=True)
                outcome = O.decide(O.fold(await tx.read(stream)), O.Expire(now))
                if not isinstance(outcome, Rejection) and outcome:  # a window still open is refused, one already closed has nothing to add
                    await tx.append(stream, outcome, child_id=child_id)
                    expired.append(child_id)
        return tuple(expired)

    async def offer_of(self, child_id: str) -> O.Offer | None:
        async with self._uow.begin() as tx:
            return O.fold(await tx.read(offer_stream(child_id)))
