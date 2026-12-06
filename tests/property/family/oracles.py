"""Independent oracles for FAM-I1, FAM-I2 and FAM-I3: the predicates of specs/004-family/invariants.md written from the
spec's text, not from the code.

They read the aggregate's fields and its `log`, and nothing of `decide`, `evolve` or the code's own rule for who holds an
account: the model section's `holder(minor) = guardian`, `holder(adult) = self` and the band's limit bounds are written out
here again, as tables. `acceptance` restates every guard of the model section command by command, in both directions
(accepted exactly when the guard holds), so a guard that is too strict or too weak is a failure of every `pt-step` check,
whatever invariant the check belongs to.
"""

from __future__ import annotations

from socratic_ai_tutor.family.domain.learner_gate import (
    AcknowledgeSafety,
    AcquireLease,
    GrantConsent,
    LearnerGate,
    PurgeGate,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SetDailyLimit,
    SetSafetyBlock,
    UpdateConsent,
)
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope

# FAM-I1 (a): consent moves only None→Granted, Revoked→Granted, Granted→Granted, Granted→Revoked, any state→Deleted
TRANSITIONS = {
    ("ConsentGranted", "none"): "granted",
    ("ConsentGranted", "revoked"): "granted",
    ("ConsentUpdated", "granted"): "granted",
    ("ConsentRevoked", "granted"): "revoked",
    ("DeletionRequested", "none"): "deleted",
    ("DeletionRequested", "granted"): "deleted",
    ("DeletionRequested", "revoked"): "deleted",
}
CONSENT_NAMES = {name for name, _ in TRANSITIONS}

# The model section: `holder(minor) = guardian` and `holder(adult) = self`.
BANDS = ("minor", "adult")
HOLDER = {"minor": "guardian", "adult": "self"}
# FAM-D6, provisional and configuration: the band's bounds on the daily limit and the setting a new account (or a purged one) holds.
LIMIT_BOUNDS = {"minor": (600, 3600), "adult": (600, 14400)}
DEFAULT_LIMIT = {"minor": 1200, "adult": 3600}
# What a refused party is told (FAM-D35): not a guardian of this learner, the learner's own scope of another learner, or the wrong kind.
PARTY_CODES = frozenset({"party-not-allowed", "not-a-guardian-of-this-learner", "wrong-learner"})


def names(events) -> list[str]:
    return [type(e).__name__ for e in events]


# --- the account holder ------------------------------------------------------------------------------------------------------


def kind_of(g: LearnerGate, by) -> str | None:
    """`kind(by)`: `guardian` for a `GuardianScope` that covers this learner, `self` for the learner's own `LearnerScope`, and
    nothing for any other party (a guardian of another learner, another learner's scope, no party at all)."""
    if isinstance(by, GuardianScope) and g.learner_id in by.learner_ids:
        return "guardian"
    if isinstance(by, LearnerScope) and by.learner_id == g.learner_id:
        return "self"
    return None


def is_holder(g: LearnerGate, by) -> bool:
    """`kind(by) = holder(band)`: the party is the account holder, a guardian of this learner for a minor and the learner
    themselves for an adult."""
    return kind_of(g, by) == HOLDER[g.band.value]


# --- the model's derived quantities ----------------------------------------------------------------------------------


def limit_of(g: LearnerGate, day) -> int:
    """`dayLimit(day)`: the captured limit, `limitSetting` when the day has no ledger entry yet."""
    return next((e.limit_s for e in g.ledger if e.day == day), g.limit_setting_s)


def used_of(g: LearnerGate, day) -> int:
    return next((e.used_s for e in g.ledger if e.day == day), 0)


def reserved_on(g: LearnerGate, day) -> int:
    return g.lease.reserved_s if g.lease is not None and g.lease.day == day else 0


def remaining(g: LearnerGate, day) -> int:
    """`remaining(day) = dayLimit(day) − used(day) − (lease.reserved if lease.day = day else 0)`."""
    return limit_of(g, day) - used_of(g, day) - reserved_on(g, day)


def basis_of(g: LearnerGate) -> str | None:
    return None if g.basis is None else g.basis.value


def needs_a_party(c) -> bool:
    return isinstance(c, (GrantConsent, UpdateConsent, AcknowledgeSafety, SetDailyLimit))


def state_guard(g: LearnerGate, c) -> bool:
    """The guard of the model section for this command in this state, **without** the party: what the state and the
    command's own arguments say."""
    status = g.consent.value
    if isinstance(c, GrantConsent):
        return status in ("none", "revoked") and "core" in c.scopes and c.required <= c.disclosure
    if isinstance(c, UpdateConsent):
        return status == "granted" and "core" in c.scopes and c.required <= c.disclosure
    if isinstance(c, RevokeConsent):
        return status == "granted"
    if isinstance(c, RequestDeletion):
        return status != "deleted"
    if isinstance(c, PurgeGate):
        return status == "deleted"
    if isinstance(c, AcquireLease):
        return (status == "granted" and "core" in g.scopes and not g.blocks and g.lease is None
                and remaining(g, c.day) >= 180)
    if isinstance(c, ReleaseLease):
        return g.lease is not None and g.lease.session_id == c.session_id
    if isinstance(c, SetSafetyBlock):
        return status != "deleted"
    if isinstance(c, AcknowledgeSafety):
        return c.cause in g.blocks
    if isinstance(c, SetDailyLimit):
        low, high = LIMIT_BOUNDS[g.band.value]
        return status != "deleted" and low <= c.limit_s <= high
    raise AssertionError("not a command")


def acceptance(g: LearnerGate, c) -> bool:
    """Whether the guard of the model section holds for this command in this state: the state's guard, and for a command that
    carries a party, `kind(by) = holder(band)`."""
    return state_guard(g, c) and (not needs_a_party(c) or is_holder(g, c.by))


# --- FAM-I1 ----------------------------------------------------------------------------------------------------------


def status_from_log(g: LearnerGate) -> str | None:
    """The consent status the log's consent events lead to along `TRANSITIONS`, or None if a move is illegal."""
    status = "none"
    for name in names(g.log):
        if name in CONSENT_NAMES:
            status = TRANSITIONS.get((name, status))
            if status is None:
                return None
    return status


def i1_a(g: LearnerGate) -> bool:
    """(a) the consent history is legal and the consent field is where it leads (`Deleted` absorbs: no move leaves it)"""
    return status_from_log(g) == g.consent.value


def i1_b(g: LearnerGate) -> bool:
    """(b) `Granted` ⇒ `core ∈ scopes` ∧ `vpcRef` verified ∧ `basis = holder(band)`; and `basis = ⊥` unless `Granted`"""
    if g.consent.value == "granted":
        return "core" in g.scopes and g.vpc_ref is not None and basis_of(g) == HOLDER[g.band.value]
    return g.basis is None


def i1_c(g: LearnerGate) -> bool:
    """(c) `epoch` equals the number of consent events in `log`"""
    return g.epoch == sum(1 for n in names(g.log) if n in CONSENT_NAMES)


def i1_e(g: LearnerGate) -> bool:
    """(e) `band ∈ {minor, adult}` (that it never changes is a property of the steps: `check_i1_step`)"""
    return g.band.value in BANDS


def j1(g: LearnerGate) -> bool:
    return i1_a(g) and i1_b(g) and i1_c(g) and i1_e(g)


def check_common(old: LearnerGate, new: LearnerGate, events: tuple, command, rejection: Rejection | None) -> None:
    """What every command does in every state: it is accepted exactly when its guard holds, a refusal changes nothing,
    and an accepted command appends exactly its events to the log. A command whose state guard holds and whose party is not
    the account holder is refused with a party code, whatever the order in which the guards are tried."""
    assert (rejection is None) == acceptance(old, command), (old, command, rejection)
    if rejection is not None:
        assert new == old and events == ()
        if state_guard(old, command) and needs_a_party(command):
            assert rejection.code in PARTY_CODES, f"a party that is not the account holder was refused with {rejection.code}"
    else:
        assert new.log == old.log + tuple(events) and new.learner_id == old.learner_id
        assert new.band == old.band, "FAM-I1 (e): the band changed"


def check_i1_step(old: LearnerGate, new: LearnerGate, events: tuple, command, rejection: Rejection | None) -> None:
    check_common(old, new, events, command, rejection)
    consent_events = [n for n in names(events) if n in CONSENT_NAMES]
    assert len(consent_events) <= 1, "one command made two consent moves"
    assert new.epoch - old.epoch == len(consent_events), "the epoch does not count the consent events"
    if consent_events:
        assert TRANSITIONS.get((consent_events[0], old.consent.value)) == new.consent.value, "an illegal consent move"
        assert type(command).__name__ in ("GrantConsent", "UpdateConsent", "RevokeConsent", "RequestDeletion")
    else:
        assert new.consent == old.consent, "consent moved without a consent event"
        assert (new.scopes, new.vpc_ref, new.disclosure) == (old.scopes, old.vpc_ref, old.disclosure), \
            "a command that is not a consent command changed the consent"
        assert new.basis == old.basis, "a command that is not a consent command changed whose consent is in force"
    if old.consent.value == "deleted":
        assert new.consent.value == "deleted", "Deleted is absorbing"
    if "LeaseAcquired" in names(events):  # (d)
        assert old.consent.value == "granted" and "core" in old.scopes, "a lease was granted without consent and core"
    if rejection is None and isinstance(command, GrantConsent):
        assert (new.scopes, new.vpc_ref, new.disclosure) == (command.scopes, command.vpc_ref, command.disclosure)
        assert basis_of(new) == HOLDER[old.band.value], "the consent in force is not the account holder's"
        assert [e.party.value for e in events] == [HOLDER[old.band.value]], "the event does not record who consented"
    if rejection is None and isinstance(command, UpdateConsent):
        assert (new.scopes, new.disclosure, new.vpc_ref) == (command.scopes, command.disclosure, old.vpc_ref)
        assert new.basis == old.basis, "an update changed whose consent is in force"
        assert [e.party.value for e in events] == [HOLDER[old.band.value]], "the event does not record who updated"
    if rejection is None and isinstance(command, (RevokeConsent, RequestDeletion)):
        assert new.basis is None and new.scopes == frozenset() and new.vpc_ref is None, "nothing of the consent is left"
    assert j1(new), (old, command, new)


# --- FAM-I2 ----------------------------------------------------------------------------------------------------------


def j2(g: LearnerGate) -> bool:
    """P: for every day `used(d) + (lease.reserved if lease.day = d) ≤ dayLimit(d)`; S1: every day with a ledger entry
    or the lease has its limit captured (unique ledger days, and the lease's day is among them)."""
    ledger_days = [e.day for e in g.ledger]
    if len(ledger_days) != len(set(ledger_days)):
        return False
    if g.lease is not None and g.lease.day not in ledger_days:
        return False
    return all(e.used_s + reserved_on(g, e.day) <= e.limit_s for e in g.ledger)


def check_i2_step(old: LearnerGate, new: LearnerGate, events: tuple, command, rejection: Rejection | None) -> None:
    check_common(old, new, events, command, rejection)
    if isinstance(command, PurgeGate) and rejection is None:
        assert new.ledger == () and new.lease is None
        assert new.limit_setting_s == DEFAULT_LIMIT[old.band.value], "the purge leaves a limit that is not the band's default"
        return
    for entry in old.ledger:  # a captured limit never changes, and used time never goes down
        later = next((e for e in new.ledger if e.day == entry.day), None)
        assert later is not None and later.limit_s == entry.limit_s, "a captured limit changed"
        assert later.used_s >= entry.used_s, "used time went down"
    if rejection is None and isinstance(command, AcquireLease):
        before = remaining(old, command.day)
        assert before >= 180
        assert new.lease is not None and new.lease.reserved_s == min(command.requested_s, before), "reservation"
        assert new.lease.day == command.day and new.lease.session_id == command.session_id
        assert limit_of(new, command.day) == limit_of(old, command.day), "the limit captured is the one in force"
        assert used_of(new, command.day) == used_of(old, command.day)
    elif rejection is None and isinstance(command, ReleaseLease):
        charged = min(command.used_s, old.lease.reserved_s)
        assert new.lease is None
        assert used_of(new, old.lease.day) == used_of(old, old.lease.day) + charged, "release charges min(used, reserved)"
        assert new.limit_setting_s == old.limit_setting_s
    elif rejection is None and isinstance(command, SetDailyLimit):
        low, high = LIMIT_BOUNDS[old.band.value]
        assert low <= command.limit_s <= high and is_holder(old, command.by)
        assert new.limit_setting_s == command.limit_s
        assert limit_of(new, command.day) == limit_of(old, command.day), "today keeps the limit it had"
        assert used_of(new, command.day) == used_of(old, command.day) and new.lease == old.lease
        assert [e.party.value for e in events] == [HOLDER[old.band.value]], "the event does not record who set the limit"
    else:
        assert new.ledger == old.ledger and new.limit_setting_s == old.limit_setting_s
    assert j2(new), (old, command, new)


# --- FAM-I3 ----------------------------------------------------------------------------------------------------------


def check_i3_step(old: LearnerGate, new: LearnerGate, events: tuple, command, rejection: Rejection | None) -> None:
    check_common(old, new, events, command, rejection)
    acquired = [e for e in events if type(e).__name__ == "LeaseAcquired"]
    assert len(acquired) <= 1, "two leases from one command"
    if acquired:  # (a), (b)
        assert old.lease is None and new.lease is not None
        assert new.lease.consent_epoch == old.epoch, "the lease does not record the epoch the lesson started under"
        assert (old.consent.value == "granted" and "core" in old.scopes and not old.blocks
                and remaining(old, command.day) >= 180), "a lease was granted without the start gate"
    if old.lease is None and new.lease is not None:
        assert acquired and isinstance(command, AcquireLease), "a lease appeared outside AcquireLease"
    if old.lease is not None and new.lease is not None:  # (a): the slot is never overwritten
        assert new.lease == old.lease
    if old.lease is not None and new.lease is None:  # (d)
        released = isinstance(command, ReleaseLease) and command.session_id == old.lease.session_id
        assert released or (isinstance(command, PurgeGate) and rejection is None), "a lease ended the wrong way"
    removed, added = old.blocks - new.blocks, new.blocks - old.blocks  # (c)
    if removed:
        purged = isinstance(command, PurgeGate) and rejection is None
        assert purged or (isinstance(command, AcknowledgeSafety) and removed == {command.cause}), "a block left wrongly"
        if not purged:
            assert is_holder(old, command.by), "a block was cleared by a party that is not the account holder"
    if added:
        assert isinstance(command, SetSafetyBlock) and added == {command.cause}
    if rejection is None and isinstance(command, AcknowledgeSafety):
        (acknowledged,) = events
        assert acknowledged.party.value == HOLDER[old.band.value] and acknowledged.cause == command.cause
        expected_id = command.by.guardian_id if isinstance(command.by, GuardianScope) else old.learner_id
        assert acknowledged.party_id == expected_id, "the acknowledgement does not name who acknowledged"
