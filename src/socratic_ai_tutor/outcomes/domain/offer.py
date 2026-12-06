"""The paid continuation offer: its record, its seven-day window and the acceptance import (specs/008-outcomes FR-OUT-12, OUT-D12, OUT-Q7;
T037). **Dormant since 2026-12-03 (T105)**: the willingness-to-pay measure (SC-OUT-11) is withdrawn with the earlier partner strategy, no
endpoint reads these records and nothing in the pilot makes an offer or states a price. The state machine, its guards and its stream stay
as a record that nothing performs, for a paid-continuation measure that the owner may define by a new amendment.

An offer, when the owner makes one, is a real one: made to a completing learner, through the product's own billing, on the owner's word,
with seven days to accept. This module is the *record* of that, as a state machine, and nothing that performs it: nothing here contacts
a learner, sends an offer or charges anything. `RecordOffer` says that the owner has had the offer made (the offer's wording and price
are the owner's, kept by `terms_ref`, a reference, not text); `ImportAcceptance` and `ImportDecline` carry what the billing recorded;
`Expire` closes a window that nobody accepted in. Each of the three that write a fact about a real learner needs the owner's word
(`owner.py`). An acceptance after the window closes is not an acceptance and is refused (the billing import reports a late one in its own
log).

The window is `made_at + 7 days`, inclusive. One offer per learner.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum

from socratic_ai_tutor.shared.ids import require_id
from socratic_ai_tutor.shared.result import Rejection

from .owner import OwnerAction, OwnerWord, reference_for

OFFER_WINDOW = timedelta(days=7)


class OfferStatus(Enum):
    OPEN = "open"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    EXPIRED = "expired"


@dataclass(frozen=True)
class Offer:
    learner_id: str
    terms_ref: str  # the owner-approved terms and wording, by reference
    made_at: datetime
    closes_at: datetime
    owner_ref: str
    status: OfferStatus = OfferStatus.OPEN
    resolved_at: datetime | None = None
    billing_ref: str | None = None  # the billing record of the acceptance


def _is_utc(value: object) -> bool:
    return isinstance(value, datetime) and value.utcoffset() == timedelta(0)


@dataclass(frozen=True)
class RecordOffer:
    learner_id: str
    terms_ref: str
    made_at: datetime
    word: OwnerWord | None

    def __post_init__(self) -> None:
        require_id(self.learner_id, "a learner id")
        require_id(self.terms_ref, "the reference of the offer's terms")
        if not _is_utc(self.made_at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class ImportAcceptance:
    billing_ref: str
    at: datetime
    word: OwnerWord | None

    def __post_init__(self) -> None:
        require_id(self.billing_ref, "the reference of the billing record")
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class ImportDecline:
    at: datetime
    word: OwnerWord | None

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


@dataclass(frozen=True)
class Expire:
    at: datetime

    def __post_init__(self) -> None:
        if not _is_utc(self.at):
            raise ValueError("a command is made at a UTC time")


Command = RecordOffer | ImportAcceptance | ImportDecline | Expire


@dataclass(frozen=True)
class OfferRecorded:
    learner_id: str
    terms_ref: str
    made_at: datetime
    closes_at: datetime
    owner_ref: str


@dataclass(frozen=True)
class AcceptanceImported:
    billing_ref: str
    at: datetime


@dataclass(frozen=True)
class DeclineImported:
    at: datetime


@dataclass(frozen=True)
class OfferExpired:
    at: datetime


Event = OfferRecorded | AcceptanceImported | DeclineImported | OfferExpired


class OfferLogError(ValueError):
    """A log that the offer's commands cannot have produced. It never quotes the log."""

    def __init__(self) -> None:
        super().__init__("the log is not one that the offer's commands produce")


def decide(state: Offer | None, command: Command) -> tuple[Event, ...] | Rejection:
    if isinstance(command, RecordOffer):
        reference = reference_for(command.word, OwnerAction.RECORD_OFFER)
        if reference is None:
            return Rejection("owner_word_required", "an offer to a learner runs only on the owner's word")
        if state is not None:
            same = (state.terms_ref, state.made_at) == (command.terms_ref, command.made_at)
            return () if same else Rejection("offer_exists", "one offer per learner")
        return (OfferRecorded(command.learner_id, command.terms_ref, command.made_at, command.made_at + OFFER_WINDOW, reference),)
    if isinstance(command, (ImportAcceptance, ImportDecline)) and reference_for(command.word, OwnerAction.IMPORT_ACCEPTANCE) is None:
        return Rejection("owner_word_required", "importing what the billing recorded runs only on the owner's word")
    if state is None:
        return Rejection("no_offer", "no offer was made to this learner")
    if isinstance(command, ImportAcceptance):
        if state.status is OfferStatus.ACCEPTED:
            return () if state.billing_ref == command.billing_ref else Rejection("already_resolved", "the offer is resolved")
        if state.status is not OfferStatus.OPEN:
            return Rejection("already_resolved", "the offer is resolved")
        if command.at < state.made_at:
            return Rejection("before_offer", "an acceptance cannot precede the offer")
        if command.at > state.closes_at:
            return Rejection("window_closed", "the offer's seven days are over")
        return (AcceptanceImported(command.billing_ref, command.at),)
    if isinstance(command, ImportDecline):
        if state.status is OfferStatus.DECLINED:
            return ()
        if state.status is not OfferStatus.OPEN:
            return Rejection("already_resolved", "the offer is resolved")
        return (DeclineImported(command.at),)
    if isinstance(command, Expire):
        if state.status is OfferStatus.EXPIRED:
            return ()
        if state.status is not OfferStatus.OPEN:
            return Rejection("already_resolved", "the offer is resolved")
        if command.at <= state.closes_at:
            return Rejection("window_open", "the offer's seven days are not over")
        return (OfferExpired(command.at),)
    raise TypeError("not an offer command")


def evolve(state: Offer | None, event: Event) -> Offer:
    if isinstance(event, OfferRecorded):
        if state is not None:
            raise OfferLogError()
        return Offer(event.learner_id, event.terms_ref, event.made_at, event.closes_at, event.owner_ref)
    if state is None or state.status is not OfferStatus.OPEN:
        raise OfferLogError()
    if isinstance(event, AcceptanceImported):
        return replace(state, status=OfferStatus.ACCEPTED, resolved_at=event.at, billing_ref=event.billing_ref)
    if isinstance(event, DeclineImported):
        return replace(state, status=OfferStatus.DECLINED, resolved_at=event.at)
    return replace(state, status=OfferStatus.EXPIRED, resolved_at=event.at)


def fold(log: Iterable[Event]) -> Offer | None:
    state: Offer | None = None
    for event in log:
        state = evolve(state, event)
    return state
