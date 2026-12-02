"""`ClassRegister`: the class pilot's classes, their sequence numbers and their arms (specs/008-outcomes OUT-D30, OUT-I3 read with
the class as the unit).

A class enters the register only on the owner's word, under a locked class protocol, and takes the next sequence number, which is
never reused (a withdrawn class keeps its number); its arm is the locked list's entry at that number, a function of the number alone
that never changes (the set that Lumi facilitates in that class, the teacher teaches the other). The register holds class ids and
arms: no child, no roster, no teacher. Entering a class here is a record; nothing in this repository contacts a school, a teacher or
a family.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum

from arkacademy.shared.ids import require_id
from arkacademy.shared.result import Rejection

from .class_protocol import ClassProtocolState
from .owner import OwnerAction, OwnerWord, reference_for
from .protocol import Status


class ClassStatus(Enum):
    ACTIVE = "Active"
    WITHDRAWN = "Withdrawn"


@dataclass(frozen=True)
class ClassEnrollment:
    seq: int
    class_id: str
    arm: str  # the set Lumi facilitates in this class; never changes
    enrolled_at: datetime
    status: ClassStatus = ClassStatus.ACTIVE
    ended_at: datetime | None = None
    withdrawn_reason: str | None = None


@dataclass(frozen=True)
class ClassRegister:
    register_id: str
    protocol_hash: str  # the locked class protocol this register belongs to
    classes: tuple[ClassEnrollment, ...] = ()  # in sequence order; a withdrawn class stays
    next_seq: int = 1  # 1 + the largest sequence number allocated
    version: int = 1

    def of(self, class_id: str) -> ClassEnrollment | None:
        return next((c for c in self.classes if c.class_id == class_id), None)


def _is_utc(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


@dataclass(frozen=True)
class OpenClassRegister:
    register_id: str

    def __post_init__(self) -> None:
        require_id(self.register_id, "a class register id")


@dataclass(frozen=True)
class EnrollClass:
    class_id: str
    word: OwnerWord | None
    at: datetime

    def __post_init__(self) -> None:
        require_id(self.class_id, "a class id")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class WithdrawClass:
    class_id: str
    reason: str
    at: datetime

    def __post_init__(self) -> None:
        require_id(self.class_id, "a class id")
        require_id(self.reason, "a withdrawal reason")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


Command = OpenClassRegister | EnrollClass | WithdrawClass


@dataclass(frozen=True)
class ClassRegisterOpened:
    register_id: str
    protocol_hash: str


@dataclass(frozen=True)
class ClassEnrolled:
    seq: int
    class_id: str
    arm: str
    owner_ref: str
    at: datetime


@dataclass(frozen=True)
class ClassWithdrawn:
    class_id: str
    reason: str
    at: datetime


Event = ClassRegisterOpened | ClassEnrolled | ClassWithdrawn


class ClassRegisterLogError(ValueError):
    """A log that the class register's commands cannot have produced. It never quotes the log."""

    def __init__(self) -> None:
        super().__init__("the log is not one that the class register's commands produce")


def decide(register: ClassRegister | None, command: Command, protocol: ClassProtocolState) -> tuple[Event, ...] | Rejection:
    """The events a command causes, none for a repeat, or why it is refused. `protocol` is the class protocol as read in the same
    transaction."""
    if isinstance(command, OpenClassRegister):
        if register is not None:
            return ()
        if protocol.status is not Status.LOCKED or protocol.locked_hash is None:
            return Rejection("protocol_not_locked", "a class register opens under a locked class protocol")
        return (ClassRegisterOpened(command.register_id, protocol.locked_hash),)
    if register is None:
        return Rejection("no_register", "the class register is not open")
    if isinstance(command, WithdrawClass):
        enrolled = register.of(command.class_id)
        if enrolled is None:
            return Rejection("not_enrolled", "the class is not in the register")
        if enrolled.status is ClassStatus.WITHDRAWN:
            return ()
        return (ClassWithdrawn(command.class_id, command.reason, command.at),)
    reference = reference_for(command.word, OwnerAction.ENROLL_CLASS)
    if reference is None:
        return Rejection("owner_word_required", "entering a class runs only on the owner's word")
    if protocol.status is not Status.LOCKED:
        return Rejection("protocol_not_locked", "a class enters under the locked class protocol")
    if protocol.locked_hash != register.protocol_hash:
        return Rejection("protocol_mismatch", "the register belongs to another class protocol")
    if register.of(command.class_id) is not None:
        return Rejection("already_enrolled", "the class is already in the register")
    seq = register.next_seq
    if seq > len(protocol.content.randomization):
        return Rejection("randomization_list_exhausted", "the locked list has no entry for the next number")
    return (ClassEnrolled(seq, command.class_id, protocol.content.randomization[seq - 1], reference, command.at),)


def evolve(register: ClassRegister | None, event: Event) -> ClassRegister:
    """Apply one event. An event that `decide` could not have produced from this state is a corrupt log."""
    if isinstance(event, ClassRegisterOpened):
        if register is not None:
            raise ClassRegisterLogError()
        return ClassRegister(event.register_id, event.protocol_hash)
    if register is None:
        raise ClassRegisterLogError()
    step = register.version + 1
    if isinstance(event, ClassEnrolled):
        if event.seq != register.next_seq or register.of(event.class_id) is not None:
            raise ClassRegisterLogError()
        first = ClassEnrollment(event.seq, event.class_id, event.arm, event.at)
        return replace(register, classes=(*register.classes, first), next_seq=event.seq + 1, version=step)
    enrolled = register.of(event.class_id)
    if enrolled is None or enrolled.status is not ClassStatus.ACTIVE:
        raise ClassRegisterLogError()
    changed = replace(enrolled, status=ClassStatus.WITHDRAWN, ended_at=event.at, withdrawn_reason=event.reason)
    return replace(register, classes=tuple(changed if c.seq == changed.seq else c for c in register.classes), version=step)


def fold(log: Iterable[Event]) -> ClassRegister | None:
    register: ClassRegister | None = None
    for event in log:
        register = evolve(register, event)
    return register
