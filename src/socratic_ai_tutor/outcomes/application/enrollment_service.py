"""The register's use cases: open it, enroll a child, withdraw, complete (specs/008-outcomes FR-OUT-2, FR-OUT-3; invariants OUT-I1,
OUT-I3; T031).

Enrollment is one transaction that holds the register lock (so two enrollments never share a number), the child's lock, and the child
gate's share lock (`ChildGateReader`: the consent that is read is the consent that stands when the child is enrolled, FAM-P1). The
owner's word is an argument; this service performs nothing on its own: no job, no message, no contact with a family.
"""

from __future__ import annotations

from datetime import datetime
from typing import cast

from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.owner import OwnerWord
from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import IdGenerator
from socratic_ai_tutor.shared.result import Rejection

from .ports import (
    PILOT_PROTOCOL_ID,
    PILOT_REGISTER_ID,
    ChildGateReader,
    OutcomesTransaction,
    OutcomesUnitOfWork,
    consent_from_token,
    protocol_stream,
    register_stream,
)

INVALID = Rejection("invalid_request", "the request is malformed")
NO_PROTOCOL = Rejection("no_such_protocol", "the protocol is not drafted")


class EnrollmentService:
    def __init__(self, uow: OutcomesUnitOfWork, gate: ChildGateReader, ids: IdGenerator, clock: Clock, *,
                 protocol_id: str = PILOT_PROTOCOL_ID, register_id: str = PILOT_REGISTER_ID) -> None:
        self._uow, self._gate, self._ids, self._clock = uow, gate, ids, clock
        self._protocol_id, self._register_id = protocol_id, register_id

    async def _protocol(self, tx: OutcomesTransaction) -> P.ProtocolState | None:
        return P.fold(await tx.read(protocol_stream(self._protocol_id)))

    async def register(self) -> E.EnrollmentRegister | None:
        async with self._uow.begin() as tx:
            return E.fold(await tx.read(register_stream(self._register_id)))

    async def _run(self, tx: OutcomesTransaction, protocol: P.ProtocolState, command: E.Command) -> E.EnrollmentRegister | Rejection:
        stream = register_stream(self._register_id)
        log = list(await tx.read(stream))
        outcome = E.decide(E.fold(log), command, protocol)
        if isinstance(outcome, Rejection):
            return outcome
        await tx.append(stream, outcome)
        return cast(E.EnrollmentRegister, E.fold([*log, *outcome]))

    async def open_register(self) -> E.EnrollmentRegister | Rejection:
        async with self._uow.begin() as tx:
            await tx.lock_register()
            protocol = await self._protocol(tx)
            if protocol is None:
                return NO_PROTOCOL
            return await self._run(tx, protocol, E.OpenRegister(self._register_id))

    async def enroll(self, child_id: str, *, age_months: int, placement_ok: bool, stratum: str, assent_at: datetime | None,
                     word: OwnerWord | None) -> E.Enrollment | Rejection:
        async with self._uow.begin() as tx:
            await tx.lock_register()
            protocol = await self._protocol(tx)
            if protocol is None:
                return NO_PROTOCOL
            try:
                await tx.lock_child(child_id, exclusive=True)
                consent = consent_from_token(await self._gate.token(child_id))
                command = E.Enroll(child_id, self._ids.new(), consent, assent_at, age_months, placement_ok, stratum, word,
                                   self._clock.now())
            except ValueError:
                return INVALID
            outcome = await self._run(tx, protocol, command)
            if isinstance(outcome, Rejection):
                return outcome
            return cast(E.Enrollment, outcome.of(child_id))

    async def withdraw(self, child_id: str, reason: str) -> E.Enrollment | Rejection:
        """A guardian's or a child's stop, or a revoked consent: it needs no word, because a family can always leave."""
        async with self._uow.begin() as tx:
            await tx.lock_register()
            protocol = await self._protocol(tx)
            if protocol is None:
                return NO_PROTOCOL
            try:
                command = E.Withdraw(child_id, reason, self._clock.now())
            except ValueError:
                return INVALID
            outcome = await self._run(tx, protocol, command)
            return outcome if isinstance(outcome, Rejection) else cast(E.Enrollment, outcome.of(child_id))

    async def complete(self, child_id: str) -> E.Enrollment | Rejection:
        async with self._uow.begin() as tx:
            await tx.lock_register()
            protocol = await self._protocol(tx)
            if protocol is None:
                return NO_PROTOCOL
            try:
                command = E.Complete(child_id, self._clock.now())
            except ValueError:
                return INVALID
            outcome = await self._run(tx, protocol, command)
            return outcome if isinstance(outcome, Rejection) else cast(E.Enrollment, outcome.of(child_id))
