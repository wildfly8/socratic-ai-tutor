"""Independent oracles for FAM-I1, FAM-I2 and FAM-I3: the predicates of specs/004-family/invariants.md written from the
spec's text, not from the code.

They read the aggregate's fields and its `log`, and nothing of `decide` or `evolve`. `acceptance` restates every guard of
the model section command by command, in both directions (accepted exactly when the guard holds), so a guard that is too
strict or too weak is a failure of every `pt-step` check, whatever invariant the check belongs to.
"""

from __future__ import annotations

from arkacademy.family.domain.child_gate import (
    AcknowledgeSafety,
    AcquireLease,
    ChildGate,
    GrantConsent,
    LeaseKind,
    PurgeGate,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SetClassLimit,
    SetDailyLimit,
    SetSafetyBlock,
    UpdateConsent,
)
from arkacademy.shared.result import Rejection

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
    """`dayLimit(day)`: the captured limit, `limitSetting` when the day has no captured lesson limit yet."""
    return next((e.limit_s for e in g.ledger if e.day == day and e.limit_s is not None), g.limit_setting_s)


def used_of(g: ChildGate, day) -> int:
    return next((e.used_s for e in g.ledger if e.day == day), 0)


def class_limit_of(g: ChildGate, day) -> int:
    """`classLimit(day)`: the captured class limit, `classLimitSetting` when the day has none yet (FAM-2026-12-02)."""
    return next((e.class_limit_s for e in g.ledger if e.day == day and e.class_limit_s is not None), g.class_limit_setting_s)


def class_used_of(g: ChildGate, day) -> int:
    return next((e.class_used_s for e in g.ledger if e.day == day), 0)


def reserved_on(g: ChildGate, day, kind: LeaseKind = LeaseKind.LESSON) -> int:
    """The lease's reservation on `day`, counted only for the pair of its own kind (a class never charges a lesson's minutes)."""
    lease = g.lease
    return lease.reserved_s if lease is not None and lease.day == day and lease.kind is kind else 0


def remaining(g: ChildGate, day) -> int:
    """`remaining(day) = dayLimit(day) − used(day) − (lease.reserved if lease.kind = lesson ∧ lease.day = day else 0)`."""
    return limit_of(g, day) - used_of(g, day) - reserved_on(g, day)


def class_remaining(g: ChildGate, day) -> int:
    """`classRemaining(day) = classLimit(day) − classUsed(day) − (lease.reserved if lease.kind = class ∧ lease.day = day else 0)`."""
    return class_limit_of(g, day) - class_used_of(g, day) - reserved_on(g, day, LeaseKind.CLASS)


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
    if isinstance(c, AcquireLease) and c.kind is LeaseKind.CLASS:
        return (status == "granted" and "core" in g.scopes and "group_session" in g.scopes and not g.blocks
                and g.lease is None and class_remaining(g, c.day) >= 180)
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
    if isinstance(c, SetClassLimit):
        return c.scope.covers(g.child_id) and status != "deleted" and 900 <= c.limit_s <= 7200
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


def i1_e(g: ChildGate) -> bool:
    """(e) (FAM-2026-12-02) `group_session ∈ scopes ⇒ Granted ∧ core ∈ scopes`"""
    return "group_session" not in g.scopes or (g.consent.value == "granted" and "core" in g.scopes)


def j1(g: ChildGate) -> bool:
    return i1_a(g) and i1_b(g) and i1_c(g) and i1_e(g)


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
        if command.kind is LeaseKind.CLASS:  # (f)
            assert "group_session" in old.scopes, "a class lease was granted without the group_session scope"
    if rejection is None and isinstance(command, GrantConsent):
        assert (new.scopes, new.vpc_ref, new.disclosure) == (command.scopes, command.vpc_ref, command.disclosure)
    if rejection is None and isinstance(command, UpdateConsent):
        assert (new.scopes, new.disclosure, new.vpc_ref) == (command.scopes, command.disclosure, old.vpc_ref)
    if consent_events and new.consent.value == "granted":  # (e): the scope set is exactly the guardian's argument
        assert ("group_session" in new.scopes) == ("group_session" in command.scopes), "group_session implied or kept"
    assert j1(new), (old, command, new)


# --- FAM-I2 ----------------------------------------------------------------------------------------------------------


def j2(g: ChildGate) -> bool:
    """P for both pairs: for every day `used + reserved(of the lease's kind) ≤ limit`; S1 and S1': a pair that has used time or
    holds the lease's reservation has its limit captured (unique ledger days, and the lease's day is among them)."""
    ledger_days = [e.day for e in g.ledger]
    if len(ledger_days) != len(set(ledger_days)):
        return False
    lease = g.lease
    if lease is not None:
        entry = next((e for e in g.ledger if e.day == lease.day), None)
        if entry is None or (entry.limit_s if lease.kind is LeaseKind.LESSON else entry.class_limit_s) is None:
            return False
    for e in g.ledger:
        if (e.used_s > 0 or reserved_on(g, e.day) > 0) and e.limit_s is None:
            return False
        if (e.class_used_s > 0 or reserved_on(g, e.day, LeaseKind.CLASS) > 0) and e.class_limit_s is None:
            return False
        if e.limit_s is not None and e.used_s + reserved_on(g, e.day) > e.limit_s:
            return False
        if e.class_limit_s is not None and e.class_used_s + reserved_on(g, e.day, LeaseKind.CLASS) > e.class_limit_s:
            return False
    return True


def _pair(entry, kind: LeaseKind) -> tuple[int | None, int]:
    return (entry.limit_s, entry.used_s) if kind is LeaseKind.LESSON else (entry.class_limit_s, entry.class_used_s)


def check_i2_step(old: ChildGate, new: ChildGate, events: tuple, command, rejection: Rejection | None) -> None:
    check_common(old, new, events, command, rejection)
    if isinstance(command, PurgeGate) and rejection is None:
        assert new.ledger == () and new.lease is None
        return
    for entry in old.ledger:  # a captured limit never changes, and used time never goes down, in either pair
        later = next((e for e in new.ledger if e.day == entry.day), None)
        assert later is not None
        for kind in LeaseKind:
            limit, used = _pair(entry, kind)
            new_limit, new_used = _pair(later, kind)
            assert limit is None or new_limit == limit, "a captured limit changed"
            assert new_used >= used, "used time went down"
    if rejection is None and isinstance(command, AcquireLease):
        kind = command.kind
        other = LeaseKind.CLASS if kind is LeaseKind.LESSON else LeaseKind.LESSON
        before = remaining(old, command.day) if kind is LeaseKind.LESSON else class_remaining(old, command.day)
        assert before >= 180
        assert new.lease is not None and new.lease.reserved_s == min(command.requested_s, before), "reservation"
        assert new.lease.day == command.day and new.lease.session_id == command.session_id and new.lease.kind is kind
        in_force = limit_of if kind is LeaseKind.LESSON else class_limit_of
        used = used_of if kind is LeaseKind.LESSON else class_used_of
        assert in_force(new, command.day) == in_force(old, command.day), "the limit captured is the one in force"
        assert used(new, command.day) == used(old, command.day)
        for entry in new.ledger:  # the other pair is untouched: a class never charges a lesson's minutes, nor the reverse
            earlier = next((e for e in old.ledger if e.day == entry.day), None)
            assert _pair(entry, other) == (_pair(earlier, other) if earlier is not None else (None, 0)), "the other pair moved"
    elif rejection is None and isinstance(command, ReleaseLease):
        kind = old.lease.kind
        other = LeaseKind.CLASS if kind is LeaseKind.LESSON else LeaseKind.LESSON
        charged = min(command.used_s, old.lease.reserved_s)
        used = used_of if kind is LeaseKind.LESSON else class_used_of
        assert new.lease is None
        assert used(new, old.lease.day) == used(old, old.lease.day) + charged, "release charges min(used, reserved) to its pair"
        other_used = class_used_of if kind is LeaseKind.LESSON else used_of
        assert other_used(new, old.lease.day) == other_used(old, old.lease.day), "release charged the other pair"
        assert (new.limit_setting_s, new.class_limit_setting_s) == (old.limit_setting_s, old.class_limit_setting_s)
    elif rejection is None and isinstance(command, (SetDailyLimit, SetClassLimit)):
        lesson = isinstance(command, SetDailyLimit)
        in_force = limit_of if lesson else class_limit_of
        used = used_of if lesson else class_used_of
        assert (new.limit_setting_s if lesson else new.class_limit_setting_s) == command.limit_s
        assert (new.class_limit_setting_s if lesson else new.limit_setting_s) == (
            old.class_limit_setting_s if lesson else old.limit_setting_s), "the other setting moved"
        assert in_force(new, command.day) == in_force(old, command.day), "today keeps the limit it had"
        assert used(new, command.day) == used(old, command.day) and new.lease == old.lease
    else:
        assert new.ledger == old.ledger
        assert (new.limit_setting_s, new.class_limit_setting_s) == (old.limit_setting_s, old.class_limit_setting_s)
    assert j2(new), (old, command, new)


# --- FAM-I3 ----------------------------------------------------------------------------------------------------------


def check_i3_step(old: ChildGate, new: ChildGate, events: tuple, command, rejection: Rejection | None) -> None:
    check_common(old, new, events, command, rejection)
    acquired = [e for e in events if type(e).__name__ == "LeaseAcquired"]
    assert len(acquired) <= 1, "two leases from one command"
    if acquired:  # (a), (b)
        assert old.lease is None and new.lease is not None, "a second lease: of either kind, a child holds one slot"
        assert new.lease.consent_epoch == old.epoch, "the lease does not record the epoch the lesson started under"
        assert new.lease.kind is command.kind
        left = remaining(old, command.day) if command.kind is LeaseKind.LESSON else class_remaining(old, command.day)
        assert (old.consent.value == "granted" and "core" in old.scopes and not old.blocks and left >= 180), \
            "a lease was granted without the start gate"
        if command.kind is LeaseKind.CLASS:
            assert "group_session" in old.scopes, "a class lease without the group_session scope"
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
