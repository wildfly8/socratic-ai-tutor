"""The class pilot's use cases: draft, edit, lock and close the class protocol, open the class register, enter and withdraw a class
(specs/008-outcomes
OUT-D30, OUT-D32, FR-OUT-17; T060).

The same shape as `protocol_service.py` and `enrollment_service.py`: each use case is one transaction that reads the log, `decide`s
and appends. The owner's word is an argument; nothing here makes one, and nothing here contacts a school, a teacher, a family or a
child: entering a class is a record of a class id and its arm.
"""

from __future__ import annotations

from typing import cast

from arkacademy.outcomes.domain import class_protocol as CP
from arkacademy.outcomes.domain import class_register as CR
from arkacademy.outcomes.domain.owner import OwnerWord
from arkacademy.shared.clock import Clock
from arkacademy.shared.ids import is_valid_id
from arkacademy.shared.result import Rejection

from .ports import (
    CLASS_PROTOCOL_ID,
    CLASS_REGISTER_ID,
    OutcomesUnitOfWork,
    class_protocol_stream,
    class_register_stream,
)

INVALID = Rejection("invalid_request", "the request is malformed")
NO_PROTOCOL = Rejection("no_such_protocol", "the class protocol is not drafted")


class ClassProtocolService:
    def __init__(self, uow: OutcomesUnitOfWork, clock: Clock, protocol_id: str = CLASS_PROTOCOL_ID) -> None:
        self._uow, self._clock, self._id = uow, clock, protocol_id

    async def current(self) -> CP.ClassProtocolState | None:
        async with self._uow.begin() as tx:
            return CP.fold(await tx.read(class_protocol_stream(self._id)))

    async def _run(self, command: CP.Command) -> CP.ClassProtocolState | Rejection:
        async with self._uow.begin() as tx:
            stream = class_protocol_stream(self._id)
            log = list(await tx.read(stream))
            outcome = CP.decide(CP.fold(log), command)
            if isinstance(outcome, Rejection):
                return outcome
            await tx.append(stream, outcome)
            return cast(CP.ClassProtocolState, CP.fold([*log, *outcome]))

    async def draft(self, content: CP.ClassProtocolContent) -> CP.ClassProtocolState | Rejection:
        return await self._run(CP.Draft(self._id, content))

    async def edit(self, content: CP.ClassProtocolContent) -> CP.ClassProtocolState | Rejection:
        return await self._run(CP.Edit(content))

    async def lock(self, word: OwnerWord | None) -> CP.ClassProtocolState | Rejection:
        return await self._run(CP.Lock(word, self._clock.now()))

    async def close(self) -> CP.ClassProtocolState | Rejection:
        return await self._run(CP.Close(self._clock.now()))


class ClassRegisterService:
    def __init__(self, uow: OutcomesUnitOfWork, clock: Clock, *, protocol_id: str = CLASS_PROTOCOL_ID,
                 register_id: str = CLASS_REGISTER_ID) -> None:
        self._uow, self._clock = uow, clock
        self._protocol_id, self._register_id = protocol_id, register_id

    async def register(self) -> CR.ClassRegister | None:
        async with self._uow.begin() as tx:
            return CR.fold(await tx.read(class_register_stream(self._register_id)))

    async def _run(self, command: CR.Command) -> CR.ClassRegister | Rejection:
        async with self._uow.begin() as tx:
            protocol = CP.fold(await tx.read(class_protocol_stream(self._protocol_id)))
            if protocol is None:
                return NO_PROTOCOL
            await tx.lock_register()  # two entries never share a number
            stream = class_register_stream(self._register_id)
            log = list(await tx.read(stream))
            outcome = CR.decide(CR.fold(log), command, protocol)
            if isinstance(outcome, Rejection):
                return outcome
            await tx.append(stream, outcome)
            return cast(CR.ClassRegister, CR.fold([*log, *outcome]))

    async def open_register(self) -> CR.ClassRegister | Rejection:
        return await self._run(CR.OpenClassRegister(self._register_id))

    async def enroll_class(self, class_id: str, word: OwnerWord | None) -> CR.ClassRegister | Rejection:
        if not is_valid_id(class_id):
            return INVALID
        return await self._run(CR.EnrollClass(class_id, word, self._clock.now()))

    async def withdraw_class(self, class_id: str, reason: str) -> CR.ClassRegister | Rejection:
        if not (is_valid_id(class_id) and is_valid_id(reason)):
            return INVALID
        return await self._run(CR.WithdrawClass(class_id, reason, self._clock.now()))
