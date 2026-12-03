"""Independent oracles for FAM-I1, FAM-I2 and FAM-I3: the predicates of specs/004-family/invariants.md written from the
spec's text, not from the code.

They read the aggregate's fields and its `log`, and nothing of `decide` or `evolve`. `acceptance` restates every guard of
the model section command by command, in both directions (accepted exactly when the guard holds), so a guard that is too
strict or too weak is a failure of every `pt-step` check, whatever invariant the check belongs to.
"""

from __future__ import annotations

from socratic_ai_tutor.family.domain.child_gate import (
    AcknowledgeSafety,
    AcquireLease,
    ChildGate,
    GrantConsent,
    PurgeGate,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SetDailyLimit,
    SetSafetyBlock,
    UpdateConsent,
)
from socratic_ai_tutor.shared.result import Rejection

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


def names(events) -> list[str]:
    return [type(e).__name__ for e in events]


# --- the model's derived quantities ----------------------------------------------------------------------------------


def limit_of(g: ChildGate, day) -> int:
    """`dayLimit(day)`: the captured limit, `limitSetting` when the day has no ledger entry yet."""
    return next((e.limit_s for e in g.ledger if e.day == day), g.limit_setting_s)


def used_of(g: ChildGate, day) -> int:
    return next((e.used_s for e in g.ledger if e.day == day), 0)


def reserved_on(g: ChildGate, day) -> int:
    return g.lease.reserved_s if g.lease is not None and g.lease.day == day else 0


def remaining(g: ChildGate, day) -> int:
    """`remaining(day) = dayLimit(day) − used(day) − (lease.reserved if lease.day = day else 0)`."""
    return limit_of(g, day) - used_of(g, day) - reserved_on(g, day)


def acceptance(g: ChildGate, c) -> bool:
    """Whether the guard of the model section holds for this command in this state."""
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
        return c.scope.covers(g.child_id) and c.cause in g.blocks
    if isinstance(c, SetDailyLimit):
        return c.scope.covers(g.child_id) and status != "deleted" and 600 <= c.limit_s <= 3600
    raise AssertionError("not a command")


# --- FAM-I1 ----------------------------------------------------------------------------------------------------------


def status_from_log(g: ChildGate) -> str | None:
    """The consent status the log's consent events lead to along `TRANSITIONS`, or None if a move is illegal."""
    status = "none"
    for name in names(g.log):
        if name in CONSENT_NAMES:
            status = TRANSITIONS.get((name, status))
            if status is None:
                return None
    return status


def i1_a(g: ChildGate) -> bool:
    """(a) the consent history is legal and the consent field is where it leads (`Deleted` absorbs: no move leaves it)"""
    return status_from_log(g) == g.consent.value


def i1_b(g: ChildGate) -> bool:
    """(b) `Granted` ⇒ `core ∈ scopes` ∧ `vpcRef` verified"""
    return g.consent.value != "granted" or ("core" in g.scopes and g.vpc_ref is not None)


def i1_c(g: ChildGate) -> bool:
    """(c) `epoch` equals the number of consent events in `log`"""
    return g.epoch == sum(1 for n in names(g.log) if n in CONSENT_NAMES)


def j1(g: ChildGate) -> bool:
    return i1_a(g) and i1_b(g) and i1_c(g)


def check_common(old: ChildGate, new: ChildGate, events: tuple, command, rejection: Rejection | None) -> None:
    """What every command does in every state: it is accepted exactly when its guard holds, a refusal changes nothing,
    and an accepted command appends exactly its events to the log."""
    assert (rejection is None) == acceptance(old, command), (old, command, rejection)
    if rejection is not None:
        assert new == old and events == ()
    else:
        assert new.log == old.log + tuple(events) and new.child_id == old.child_id


def check_i1_step(old: ChildGate, new: ChildGate, events: tuple, command, rejection: Rejection | None) -> None:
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
    if old.consent.value == "deleted":
        assert new.consent.value == "deleted", "Deleted is absorbing"
    if "LeaseAcquired" in names(events):  # (d)
        assert old.consent.value == "granted" and "core" in old.scopes, "a lease was granted without consent and core"
    if rejection is None and isinstance(command, GrantConsent):
        assert (new.scopes, new.vpc_ref, new.disclosure) == (command.scopes, command.vpc_ref, command.disclosure)
    if rejection is None and isinstance(command, UpdateConsent):
        assert (new.scopes, new.disclosure, new.vpc_ref) == (command.scopes, command.disclosure, old.vpc_ref)
    assert j1(new), (old, command, new)


# --- FAM-I2 ----------------------------------------------------------------------------------------------------------


def j2(g: ChildGate) -> bool:
    """P: for every day `used(d) + (lease.reserved if lease.day = d) ≤ dayLimit(d)`; S1: every day with a ledger entry
    or the lease has its limit captured (unique ledger days, and the lease's day is among them)."""
    ledger_days = [e.day for e in g.ledger]
    if len(ledger_days) != len(set(ledger_days)):
        return False
    if g.lease is not None and g.lease.day not in ledger_days:
        return False
    return all(e.used_s + reserved_on(g, e.day) <= e.limit_s for e in g.ledger)


def check_i2_step(old: ChildGate, new: ChildGate, events: tuple, command, rejection: Rejection | None) -> None:
    check_common(old, new, events, command, rejection)
    if isinstance(command, PurgeGate) and rejection is None:
        assert new.ledger == () and new.lease is None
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
        assert new.limit_setting_s == command.limit_s
        assert limit_of(new, command.day) == limit_of(old, command.day), "today keeps the limit it had"
        assert used_of(new, command.day) == used_of(old, command.day) and new.lease == old.lease
    else:
        assert new.ledger == old.ledger and new.limit_setting_s == old.limit_setting_s
    assert j2(new), (old, command, new)


# --- FAM-I3 ----------------------------------------------------------------------------------------------------------


def check_i3_step(old: ChildGate, new: ChildGate, events: tuple, command, rejection: Rejection | None) -> None:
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
            assert command.scope.covers(old.child_id)
    if added:
        assert isinstance(command, SetSafetyBlock) and added == {command.cause}
