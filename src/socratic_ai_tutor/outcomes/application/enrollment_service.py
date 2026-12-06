"""The register's use cases: open it, enroll a learner, withdraw, complete (specs/008-outcomes FR-OUT-2, FR-OUT-3; invariants OUT-I1,
OUT-I3; T031, T101). The code still says `learner_id` where the learner's id is meant.

Enrollment is one transaction that holds the register lock (so two enrollments never share a number), the learner's lock, and the
gate's share lock (`LearnerGateReader`: the consent and the declared age band that are read are those that stand when the learner is
enrolled, FAM-P1). The owner's word is an argument; this service performs nothing on its own: no job, no message, no contact with
anyone.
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
    LearnerGateReader,
    OutcomesTransaction,
    OutcomesUnitOfWork,
    consent_from_token,
    protocol_stream,
    register_stream,
)

INVALID = Rejection("invalid_request", "the request is malformed")
NO_PROTOCOL = Rejection("no_such_protocol", "the protocol is not drafted")


class EnrollmentService:
    def __init__(self, uow: OutcomesUnitOfWork, gate: LearnerGateReader, ids: IdGenerator, clock: Clock, *,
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

    async def enroll(self, learner_id: str, *, placement_ok: bool, stratum: str, assent_at: datetime | None = None,
                     word: OwnerWord | None) -> E.Enrollment | Rejection:
        async with self._uow.begin() as tx:
            await tx.lock_register()
            protocol = await self._protocol(tx)
            if protocol is None:
                return NO_PROTOCOL
            try:
                await tx.lock_learner(learner_id, exclusive=True)
                consent = consent_from_token(await self._gate.token(learner_id))
                command = E.Enroll(learner_id, self._ids.new(), consent, assent_at, placement_ok, stratum, word, self._clock.now())
            except ValueError:
                return INVALID
            outcome = await self._run(tx, protocol, command)
            if isinstance(outcome, Rejection):
                return outcome
            return cast(E.Enrollment, outcome.of(learner_id))

    async def withdraw(self, learner_id: str, reason: str) -> E.Enrollment | Rejection:
        """A learner's stop (or a guardian's, for a minor), or a revoked consent: it needs no word, because a learner can always leave."""
        async with self._uow.begin() as tx:
            await tx.lock_register()
            protocol = await self._protocol(tx)
            if protocol is None:
                return NO_PROTOCOL
            try:
                command = E.Withdraw(learner_id, reason, self._clock.now())
            except ValueError:
                return INVALID
            outcome = await self._run(tx, protocol, command)
            return outcome if isinstance(outcome, Rejection) else cast(E.Enrollment, outcome.of(learner_id))

    async def complete(self, learner_id: str) -> E.Enrollment | Rejection:
        async with self._uow.begin() as tx:
            await tx.lock_register()
            protocol = await self._protocol(tx)
            if protocol is None:
                return NO_PROTOCOL
            try:
                command = E.Complete(learner_id, self._clock.now())
            except ValueError:
                return INVALID
            outcome = await self._run(tx, protocol, command)
            return outcome if isinstance(outcome, Rejection) else cast(E.Enrollment, outcome.of(learner_id))
