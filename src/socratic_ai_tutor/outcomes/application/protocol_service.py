"""The protocol's use cases: draft, edit, lock, amend and close (specs/008-outcomes FR-OUT-1, OUT-I1; T030).

Each is one transaction: read the protocol's log, `decide`, append the events. Locking is the owner's word (`owner.py`): this service
takes the word as an argument and nothing in this package makes one. A command that is malformed is a typed `Rejection`, never an exception.
"""

from __future__ import annotations

from datetime import date
from typing import cast

from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.owner import OwnerWord
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.result import Rejection

from .ports import PILOT_PROTOCOL_ID, OutcomesUnitOfWork, protocol_stream

INVALID = Rejection("invalid_request", "the request is malformed")


class ProtocolService:
    def __init__(self, uow: OutcomesUnitOfWork, clock: Clock, protocol_id: str = PILOT_PROTOCOL_ID) -> None:
        self._uow, self._clock, self._id = uow, clock, protocol_id

    async def current(self) -> P.ProtocolState | None:
        async with self._uow.begin() as tx:
            return P.fold(await tx.read(protocol_stream(self._id)))

    async def _run(self, command: P.Command) -> P.ProtocolState | Rejection:
        async with self._uow.begin() as tx:
            stream = protocol_stream(self._id)
            log = list(await tx.read(stream))
            outcome = P.decide(P.fold(log), command)
            if isinstance(outcome, Rejection):
                return outcome
            await tx.append(stream, outcome)
            return cast(P.ProtocolState, P.fold([*log, *outcome]))

    async def draft(self, content: P.ProtocolContent) -> P.ProtocolState | Rejection:
        return await self._run(P.Draft(self._id, content))

    async def edit(self, content: P.ProtocolContent) -> P.ProtocolState | Rejection:
        return await self._run(P.Edit(content))

    async def lock(self, word: OwnerWord | None) -> P.ProtocolState | Rejection:
        return await self._run(P.Lock(word, self._clock.now()))

    async def amend(self, on: date, reason: str, *, affects_primary: bool = False) -> P.ProtocolState | Rejection:
        try:
            command = P.Amend(on, reason, affects_primary)
        except ValueError:
            return INVALID
        return await self._run(command)

    async def close(self) -> P.ProtocolState | Rejection:
        return await self._run(P.Close(self._clock.now()))
