"""`EnrollmentRegister`: the pilot's learners, their sequence numbers and their set assignments (specs/008-outcomes FR-OUT-2,
FR-OUT-3; invariant OUT-I3, with the guard of OUT-I1). The code still says `learner_id` where the learner's id is meant (a mechanical
rename is made at the end of the redefinition).

A learner enters the pilot only on the owner's word, under a *locked* protocol, with verified consent that includes the `core` and
`research` scopes (the learner's own for a declared adult; a minor's needs the guardian's and the minor's assent, and only if the
owner admits minors, OUT-Q10) and the eligibility of FR-OUT-2: a declared age band the protocol admits and an English check passed.
The register takes the next sequence number, which is never reused (a withdrawn learner keeps theirs), and the learner's arm is the
protocol's randomization list at that number: a function of the number alone, which never changes. The delay window of a learner is
opened by the delay-window job only once no open session of theirs could state a taught claim (OUT-P1 S3), and the enrollment
completes with the delayed post-test.

Event-sourced like the protocol: `decide(register, command, protocol)` takes the protocol as it was read in the same transaction.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.result import Rejection

from .owner import OwnerAction, OwnerWord, reference_for
from .protocol import BAND_ADULT, ProtocolState, Status

CORE_SCOPE = "core"
RESEARCH_SCOPE = "research"
STRATA = ("typical", "speech_language_difference")  # learners with speech or language differences are reported separately


class EnrollmentStatus(Enum):
    ACTIVE = "Active"
    WITHDRAWN = "Withdrawn"
    COMPLETED = "Completed"


@dataclass(frozen=True)
class ConsentFacts:
    """What `004-family`'s gate said when the enrollment was decided: consent granted, the scopes, the consent epoch and the learner's
    declared age band (`adult`, `minor`, or empty when the gate does not know it, which is read as a minor)."""

    granted: bool
    scopes: frozenset[str]
    epoch: int
    band: str = ""

    def covers_research(self) -> bool:
        return self.granted and CORE_SCOPE in self.scopes and RESEARCH_SCOPE in self.scopes

    @property
    def adult(self) -> bool:
        return self.band == BAND_ADULT


@dataclass(frozen=True)
class Enrollment:
    seq: int
    learner_id: str
    participant_key: str  # the pseudonym that snapshots carry instead of the learner id (OUT-I5, OUT-Q8)
    arm: str  # the set taught: `list[seq]` of the locked list; never changes
    stratum: str
    consent_epoch: int
    assent_at: datetime | None  # a minor's assent; an adult learner gives their own consent and has none
    enrolled_at: datetime
    status: EnrollmentStatus = EnrollmentStatus.ACTIVE
    window_opened_at: datetime | None = None
    ended_at: datetime | None = None  # withdrawn or completed
    withdrawn_reason: str | None = None


@dataclass(frozen=True)
class EnrollmentRegister:
    register_id: str
    protocol_hash: str  # the locked protocol this register belongs to (OUT-I3 S2)
    enrollments: tuple[Enrollment, ...] = ()  # in sequence order; a withdrawn learner stays
    next_seq: int = 1  # OUT-I3 S1: 1 + the largest sequence number allocated
    version: int = 1

    def of(self, learner_id: str) -> Enrollment | None:
        return next((e for e in self.enrollments if e.learner_id == learner_id), None)


# --- commands ------------------------------------------------------------------------------------------------------------


def _is_utc(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


@dataclass(frozen=True)
class OpenRegister:
    register_id: str

    def __post_init__(self) -> None:
        require_id(self.register_id, "a register id")


@dataclass(frozen=True)
class Enroll:
    learner_id: str
    participant_key: str
    consent: ConsentFacts
    assent_at: datetime | None
    placement_ok: bool  # the learner follows a conversation in English (self-declared, checked at enrollment)
    stratum: str
    word: OwnerWord | None
    at: datetime

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        require_id(self.participant_key, "a participant key")
        if not _is_utc(self.at) or not (self.assent_at is None or _is_utc(self.assent_at)):
            raise ValueError("a command is made at a UTC time")
        if self.stratum not in STRATA:
            raise ValueError("the stratum is typical or speech_language_difference")


@dataclass(frozen=True)
class Withdraw:
    learner_id: str
    reason: str  # a short code: learner_stopped, consent_revoked, deleted ...
    at: datetime

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        require_id(self.reason, "a withdrawal reason")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class OpenDelayWindow:
    """The delay-window job's command: `still_open` are the open sessions of the learner that could state a claim of the taught set, as
    read in the job's transaction after it ended the ones it could end; the window opens only if there are none (OUT-P1 S3)."""

    learner_id: str
    still_open: tuple[str, ...]
    at: datetime

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class Complete:
    learner_id: str
    at: datetime

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


Command = OpenRegister | Enroll | Withdraw | OpenDelayWindow | Complete


# --- events --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RegisterOpened:
    register_id: str
    protocol_hash: str


@dataclass(frozen=True)
class Enrolled:
    seq: int
    learner_id: str
    participant_key: str
    arm: str
    stratum: str
    consent_epoch: int
    assent_at: datetime | None
    owner_ref: str
    at: datetime


@dataclass(frozen=True)
class Withdrawn:
    learner_id: str
    reason: str
    at: datetime


@dataclass(frozen=True)
class DelayWindowOpened:
    learner_id: str
    at: datetime


@dataclass(frozen=True)
class EnrollmentCompleted:
    learner_id: str
    at: datetime


Event = RegisterOpened | Enrolled | Withdrawn | DelayWindowOpened | EnrollmentCompleted


class RegisterLogError(ValueError):
    """A log that the register's commands cannot have produced. It never quotes the log."""

    def __init__(self) -> None:
        super().__init__("the log is not one that the register's commands produce")


# --- decide and evolve -----------------------------------------------------------------------------------------------------


def decide(register: EnrollmentRegister | None, command: Command, protocol: ProtocolState) -> tuple[Event, ...] | Rejection:
    """The events a command causes, none for a repeat, or why it is refused. `protocol` is the protocol as read in the same
    transaction (OUT-I1: enrollment needs the lock)."""
    if isinstance(command, OpenRegister):
        if register is not None:
            return ()
        if protocol.status is not Status.LOCKED or protocol.locked_hash is None:
            return Rejection("protocol_not_locked", "a register opens under a locked protocol")
        return (RegisterOpened(command.register_id, protocol.locked_hash),)
    if register is None:
        return Rejection("no_register", "the register is not open")
    if isinstance(command, Enroll):
        return _enroll(register, command, protocol)
    if not isinstance(command, (Withdraw, OpenDelayWindow, Complete)):
        raise TypeError("not a register command")
    enrollment = register.of(command.learner_id)
    if enrollment is None:
        return Rejection("not_enrolled", "the learner is not enrolled")
    if isinstance(command, Withdraw):
        if enrollment.status is EnrollmentStatus.WITHDRAWN:
            return ()
        if enrollment.status is EnrollmentStatus.COMPLETED:
            return Rejection("already_completed", "the learner has completed the pilot")
        return (Withdrawn(command.learner_id, command.reason, command.at),)
    if isinstance(command, OpenDelayWindow):
        if enrollment.status is not EnrollmentStatus.ACTIVE:
            return Rejection("not_active", "the enrollment is not active")
        if enrollment.window_opened_at is not None:
            return ()
        if protocol.content.schedule.day_of(enrollment.enrolled_at, command.at) < protocol.content.schedule.delay_window_start:
            return Rejection("window_not_due", "the delay window opens on its day of the learner's schedule")
        if command.still_open:
            return Rejection("lessons_still_open", "an open session could still state a taught claim")
        return (DelayWindowOpened(command.learner_id, command.at),)
    if enrollment.status is EnrollmentStatus.COMPLETED:  # Complete
        return ()
    if enrollment.status is EnrollmentStatus.WITHDRAWN:
        return Rejection("withdrawn", "the learner withdrew")
    if enrollment.window_opened_at is None:
        return Rejection("window_not_open", "the delayed test is given in the delay window")
    return (EnrollmentCompleted(command.learner_id, command.at),)


def _enroll(register: EnrollmentRegister, command: Enroll, protocol: ProtocolState) -> tuple[Event, ...] | Rejection:
    reference = reference_for(command.word, OwnerAction.ENROLL)
    if reference is None:
        return Rejection("owner_word_required", "a pilot enrollment runs only on the owner's word")
    if protocol.status is not Status.LOCKED:
        return Rejection("protocol_not_locked", "enrollment needs the locked protocol")
    if protocol.locked_hash != register.protocol_hash:
        return Rejection("protocol_mismatch", "the register belongs to another protocol")
    if register.of(command.learner_id) is not None:
        return Rejection("already_enrolled", "the learner is already in the register")
    if any(e.participant_key == command.participant_key for e in register.enrollments):
        return Rejection("participant_key_taken", "a participant key names one learner")
    if not command.consent.covers_research():
        return Rejection("research_consent_missing", "consent with the core and research scopes is required")
    content = protocol.content
    if not command.consent.adult and (command.assent_at is None or command.assent_at > command.at):
        return Rejection("assent_missing", "a minor's assent is required")
    if not (content.eligibility.admits(command.consent.band) and command.placement_ok):
        return Rejection("not_eligible", "the learner does not meet the eligibility of the protocol")
    if not content.schedule.enrollment_open(command.at):
        return Rejection("outside_enrollment_window", "enrollment is open on the protocol's enrollment days")
    seq = register.next_seq
    if seq > len(content.randomization):
        return Rejection("randomization_list_exhausted", "the locked list has no entry for the next number")
    return (Enrolled(seq, command.learner_id, command.participant_key, content.randomization[seq - 1], command.stratum,
                     command.consent.epoch, command.assent_at, reference, command.at),)


def evolve(register: EnrollmentRegister | None, event: Event) -> EnrollmentRegister:
    """Apply one event. An event that `decide` could not have produced from this state is a corrupt log (O4)."""
    if isinstance(event, RegisterOpened):
        if register is not None:
            raise RegisterLogError()
        return EnrollmentRegister(event.register_id, event.protocol_hash)
    if register is None:
        raise RegisterLogError()
    step = register.version + 1
    if isinstance(event, Enrolled):
        if event.seq != register.next_seq or register.of(event.learner_id) is not None:
            raise RegisterLogError()
        first = Enrollment(event.seq, event.learner_id, event.participant_key, event.arm, event.stratum, event.consent_epoch,
                           event.assent_at, event.at)
        return replace(register, enrollments=(*register.enrollments, first), next_seq=event.seq + 1, version=step)
    enrollment = register.of(event.learner_id)
    if enrollment is None or enrollment.status is not EnrollmentStatus.ACTIVE:
        raise RegisterLogError()
    if isinstance(event, Withdrawn):
        changed = replace(enrollment, status=EnrollmentStatus.WITHDRAWN, ended_at=event.at, withdrawn_reason=event.reason)
    elif isinstance(event, DelayWindowOpened) and enrollment.window_opened_at is None:
        changed = replace(enrollment, window_opened_at=event.at)
    elif isinstance(event, EnrollmentCompleted) and enrollment.window_opened_at is not None:
        changed = replace(enrollment, status=EnrollmentStatus.COMPLETED, ended_at=event.at)
    else:
        raise RegisterLogError()
    return replace(register, enrollments=tuple(changed if e.seq == changed.seq else e for e in register.enrollments), version=step)


def fold(log: Iterable[Event]) -> EnrollmentRegister | None:
    register: EnrollmentRegister | None = None
    for event in log:
        register = evolve(register, event)
    return register
