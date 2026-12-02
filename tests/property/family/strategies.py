"""Generators for `ChildGate` evidence (004-family T011; FAM-I1, FAM-I2, FAM-I3).

`j1_gates`, `j2_gates` and `j3_gates` draw states that satisfy the strengthened invariant J of one invariant and nothing
else: every other field is arbitrary, reachable or not, which is what makes the `pt-step` checks inductiveness checks and
not a replay of reachable runs. The consent history of `j1_gates` is a random walk over the transition table of
invariants.md written out in `oracles.py`, not a run of `decide`. The oracles that decide whether a state satisfies J
live in `oracles.py`, written from the spec's text and independently of the implementation. Synthetic ids only.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

from hypothesis import strategies as st

from arkacademy.family.domain.child_gate import (
    AcknowledgeSafety,
    AcquireLease,
    ChildGate,
    ClassLimitSet,
    Consent,
    ConsentGranted,
    ConsentRevoked,
    ConsentUpdated,
    DailyLimitSet,
    DeletionRequested,
    GatePurged,
    GrantConsent,
    Lease,
    LeaseAcquired,
    LeaseKind,
    LeaseReleased,
    LedgerDay,
    PurgeGate,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SafetyAcknowledged,
    SafetyBlockSet,
    SetClassLimit,
    SetDailyLimit,
    SetSafetyBlock,
    UpdateConsent,
    handle,
)
from arkacademy.shared.result import Rejection
from arkacademy.shared.scope import GuardianScope
from tests.property.family.oracles import TRANSITIONS, class_remaining, remaining

CHILD = "child-synthetic-1"
OTHER_CHILD = "child-synthetic-2"
FIRST_DAY = date(2027, 1, 18)
DAYS = [FIRST_DAY + timedelta(days=n) for n in range(3)]
SESSIONS = ["session-synthetic-1", "session-synthetic-2", "session-synthetic-3"]
CAUSES = ["cause-synthetic-1", "cause-synthetic-2", "cause-synthetic-3"]
HASHES = [f"entry-hash-{n}" for n in range(1, 5)]
REFS = ["form-synthetic-1", "form-synthetic-2"]
SCOPE_NAMES = ["core", "audio", "research", "vision", "group_session"]
OWN_GUARDIAN = GuardianScope("guardian-synthetic-1", frozenset({CHILD}))
FOREIGN_GUARDIAN = GuardianScope("guardian-synthetic-2", frozenset({OTHER_CHILD}))

scope_sets = st.frozensets(st.sampled_from(SCOPE_NAMES))
scope_sets_with_core = st.frozensets(st.sampled_from(["audio", "research", "vision", "group_session"])).map(lambda s: s | {"core"})
scope_sets_without_group = scope_sets.map(lambda s: s - {"group_session"})  # what a gate that is not granted may hold (FAM-I1 (e))
lease_kinds = st.sampled_from(list(LeaseKind))
class_limits = st.sampled_from([900, 1800, 3600, 7200])
hash_sets = st.frozensets(st.sampled_from(HASHES))
days = st.sampled_from(DAYS)
sessions = st.sampled_from(SESSIONS)
causes = st.sampled_from(CAUSES)
guardians = st.sampled_from([OWN_GUARDIAN, OWN_GUARDIAN, FOREIGN_GUARDIAN])

# --- commands --------------------------------------------------------------------------------------------------------

consent_commands = st.one_of(
    st.builds(GrantConsent, scope_sets | scope_sets_with_core, st.sampled_from(REFS), hash_sets, hash_sets),
    st.builds(GrantConsent, scope_sets_with_core, st.sampled_from(REFS), hash_sets, st.just(frozenset())),
    st.builds(UpdateConsent, scope_sets | scope_sets_with_core, hash_sets, hash_sets),
    st.builds(UpdateConsent, scope_sets_with_core, hash_sets, st.just(frozenset())),
    st.just(RevokeConsent()),
    st.just(RequestDeletion()),
    st.just(PurgeGate()),
)
lease_commands = st.one_of(
    st.builds(AcquireLease, sessions, st.sampled_from([1, 60, 180, 600, 720, 1200, 4000]), days, lease_kinds),
    st.builds(ReleaseLease, sessions, st.sampled_from([0, 60, 600, 900, 1500, 5000])),
)
block_commands = st.one_of(
    st.builds(SetSafetyBlock, causes),
    st.builds(AcknowledgeSafety, guardians, causes),
    st.builds(SetDailyLimit, guardians, st.sampled_from([0, 599, 600, 1200, 3000, 3600, 3601]), days),
    st.builds(SetClassLimit, guardians, st.sampled_from([0, 899, 900, 1800, 3600, 7200, 7201]), days),
)
commands = st.one_of(consent_commands, lease_commands, lease_commands, block_commands)

def _covered_disclosures():
    """A disclosure and a `required` set that it covers."""
    return hash_sets.flatmap(lambda d: st.tuples(st.just(d), st.frozensets(st.sampled_from(sorted(d))) if d else st.just(frozenset())))


def accepting_commands(gate: ChildGate):
    """Commands that the guards of the model section accept in this state (the oracle's `remaining` finds the days a start
    can use), so that every accepting branch is exercised, not only the refusals."""
    options = []
    consent = gate.consent
    if consent in (Consent.NONE, Consent.REVOKED):
        options.append(st.tuples(scope_sets_with_core, st.sampled_from(REFS), _covered_disclosures()).map(
            lambda a: GrantConsent(a[0], a[1], a[2][0], a[2][1])))
    if consent is Consent.GRANTED:
        options.append(st.tuples(scope_sets_with_core, _covered_disclosures()).map(
            lambda a: UpdateConsent(a[0], a[1][0], a[1][1])))
        options.append(st.just(RevokeConsent()))
    if consent is not Consent.DELETED:
        options += [st.just(RequestDeletion()), st.builds(SetSafetyBlock, causes),
                    st.builds(SetDailyLimit, st.just(OWN_GUARDIAN), st.sampled_from([600, 900, 1200, 3600]), days)]
    else:
        options.append(st.just(PurgeGate()))
    if gate.lease is not None:
        options.append(st.builds(ReleaseLease, st.just(gate.lease.session_id), st.sampled_from([0, 60, 900, 1500, 5000])))
    if gate.blocks:
        options.append(st.builds(AcknowledgeSafety, st.just(OWN_GUARDIAN), st.sampled_from(sorted(gate.blocks))))
    if consent is not Consent.DELETED:
        options.append(st.builds(SetClassLimit, st.just(OWN_GUARDIAN), class_limits, days))
    if consent is Consent.GRANTED and "core" in gate.scopes and not gate.blocks and gate.lease is None:
        usable = [d for d in DAYS if remaining(gate, d) >= 180]
        if usable:
            options.append(st.builds(AcquireLease, sessions, st.sampled_from([1, 180, 720, 1200, 4000]),
                                     st.sampled_from(usable)))
        usable_class = [d for d in DAYS if class_remaining(gate, d) >= 180]
        if usable_class and "group_session" in gate.scopes:
            options.append(st.builds(AcquireLease, sessions, st.sampled_from([1, 180, 720, 1200, 4000]),
                                     st.sampled_from(usable_class), st.just(LeaseKind.CLASS)))
    return st.one_of(*options)


def faulty_commands(gate: ChildGate):
    """Commands that break exactly one guard that depends on the command's own arguments (no `core`, a disclosure that
    leaves a required entry out, a limit out of range, a stranger or an unknown cause, the wrong session), plus
    well-formed grants and updates whatever the state: so the state guards are exercised in isolation too."""
    without_core = st.frozensets(st.sampled_from(["audio", "research", "vision", "group_session"]))
    uncovered = hash_sets.map(lambda d: (d, d | {"entry-hash-9"}))
    valid = _covered_disclosures()
    options = [
        st.tuples(without_core, st.sampled_from(REFS), valid).map(lambda a: GrantConsent(a[0], a[1], a[2][0], a[2][1])),
        st.tuples(without_core, valid).map(lambda a: UpdateConsent(a[0], a[1][0], a[1][1])),
        st.tuples(scope_sets_with_core, st.sampled_from(REFS), uncovered).map(
            lambda a: GrantConsent(a[0], a[1], a[2][0], a[2][1])),
        st.tuples(scope_sets_with_core, uncovered).map(lambda a: UpdateConsent(a[0], a[1][0], a[1][1])),
        st.tuples(scope_sets_with_core, st.sampled_from(REFS), valid).map(
            lambda a: GrantConsent(a[0], a[1], a[2][0], a[2][1])),
        st.tuples(scope_sets_with_core, valid).map(lambda a: UpdateConsent(a[0], a[1][0], a[1][1])),
        st.builds(SetDailyLimit, st.just(OWN_GUARDIAN), st.sampled_from([0, 599, 3601, 100000]), days),
        st.builds(SetDailyLimit, st.just(FOREIGN_GUARDIAN), st.sampled_from([600, 1200, 3600]), days),
        st.builds(SetClassLimit, st.just(OWN_GUARDIAN), st.sampled_from([0, 899, 7201, 100000]), days),
        st.builds(SetClassLimit, st.just(FOREIGN_GUARDIAN), class_limits, days),
        st.builds(AcquireLease, sessions, st.just(720), days, st.just(LeaseKind.CLASS)),
        st.builds(AcknowledgeSafety, st.just(OWN_GUARDIAN), st.just("cause-synthetic-unknown")),
    ]
    if gate.blocks:
        options.append(st.builds(AcknowledgeSafety, st.just(FOREIGN_GUARDIAN), st.sampled_from(sorted(gate.blocks))))
    if gate.lease is not None:
        options.append(st.builds(ReleaseLease, st.just("session-synthetic-other"), st.sampled_from([0, 600, 5000])))
    return st.one_of(*options)


def commands_for(gate: ChildGate):
    """A command the state accepts (`accepting_commands`), one that breaks a single argument guard (`faulty_commands`), or
    anything (`commands`), so that every guard is exercised in both directions."""
    return st.one_of(accepting_commands(gate), faulty_commands(gate), commands)


def with_commands(states):
    """`(state, command)` pairs: a state from `states`, then a command for it (`commands_for`)."""
    return states.flatmap(lambda gate: st.tuples(st.just(gate), commands_for(gate)))


# --- events used as noise in a log ---------------------------------------------------------------------------------------

noise_events = st.one_of(
    st.builds(LeaseAcquired, sessions, days, st.integers(1, 1200), st.sampled_from([600, 1200, 3600]), st.integers(0, 6),
              lease_kinds),
    st.builds(LeaseReleased, sessions, days, st.integers(0, 1200), lease_kinds),
    st.builds(ClassLimitSet, class_limits, days, st.none() | st.just(3600)),
    st.builds(SafetyBlockSet, causes),
    st.builds(SafetyAcknowledged, st.just("guardian-synthetic-1"), causes),
    st.builds(DailyLimitSet, st.sampled_from([600, 1200, 3600]), days, st.none() | st.just(1200)),
    st.just(GatePurged()),
)

# --- pieces of a state -----------------------------------------------------------------------------------------------


@st.composite
def _leases(draw) -> Lease | None:
    if not draw(st.booleans()):
        return None
    return Lease(draw(sessions), draw(days), draw(st.integers(0, 1500)), draw(st.integers(0, 6)), draw(lease_kinds))


@st.composite
def _arbitrary_ledgers(draw) -> tuple[LedgerDay, ...]:
    chosen = draw(st.lists(days, unique=True, max_size=3))
    return tuple(LedgerDay(d, draw(st.none() | st.integers(0, 4000)), draw(st.integers(0, 4000)),
                           draw(st.none() | st.integers(0, 8000)), draw(st.integers(0, 8000))) for d in sorted(chosen))


@st.composite
def _pair(draw, present: bool) -> tuple[int | None, int]:
    """One pair of a ledger day that satisfies P and S1: its limit and the time used (no limit, no time used, when absent)."""
    if not present:
        return None, 0
    limit = draw(st.integers(0, 4000))
    return limit, draw(st.integers(0, limit))


@st.composite
def _ledger_and_lease_satisfying_j2(draw) -> tuple[tuple[LedgerDay, ...], Lease | None]:
    chosen = sorted(draw(st.lists(days, unique=True, max_size=3)))
    lease = None
    entries = []
    leased_day = draw(st.sampled_from(chosen)) if chosen and draw(st.booleans()) else None
    kind = draw(lease_kinds)
    for d in chosen:
        lesson_limit, lesson_used = draw(_pair(draw(st.booleans()) or (d == leased_day and kind is LeaseKind.LESSON)))
        class_limit, class_used = draw(_pair(draw(st.booleans()) or (d == leased_day and kind is LeaseKind.CLASS)))
        if d == leased_day:
            limit, used = (lesson_limit, lesson_used) if kind is LeaseKind.LESSON else (class_limit, class_used)
            assert limit is not None
            lease = Lease(draw(sessions), d, draw(st.integers(0, limit - used)), draw(st.integers(0, 6)), kind)
        entries.append(LedgerDay(d, lesson_limit, lesson_used, class_limit, class_used))
    return tuple(entries), lease


@st.composite
def _legal_consent_history(draw) -> dict:
    """A random walk over `TRANSITIONS`, with the fields it leaves behind, plus non-consent events as noise."""
    status, scopes, ref, disclosure = "none", frozenset(), None, frozenset()
    log: list = []
    for _ in range(draw(st.integers(0, 6))):
        options = sorted({name for (name, source) in TRANSITIONS if source == status})
        if not options:  # `Deleted` absorbs: no consent move leaves it
            break
        others = [name for name in options if name != "DeletionRequested"]
        event_name = draw(st.sampled_from(others if others and draw(st.integers(0, 9)) else options))  # deletion is rare
        status = TRANSITIONS[(event_name, status)]
        if event_name == "ConsentGranted":
            scopes, ref, disclosure = draw(scope_sets_with_core), draw(st.sampled_from(REFS)), draw(hash_sets)
            log.append(ConsentGranted(scopes, ref, disclosure))
        elif event_name == "ConsentUpdated":
            scopes, disclosure = draw(scope_sets_with_core), draw(hash_sets)
            log.append(ConsentUpdated(scopes, disclosure))
        elif event_name == "ConsentRevoked":
            scopes, ref, disclosure = frozenset(), None, frozenset()
            log.append(ConsentRevoked())
        else:
            scopes, ref, disclosure = frozenset(), None, frozenset()
            log.append(DeletionRequested())
    consent_events = len(log)
    for noise in draw(st.lists(noise_events, max_size=3)):
        log.insert(draw(st.integers(0, len(log))), noise)
    if status != "granted" and draw(st.booleans()):
        scopes, ref, disclosure = draw(scope_sets_without_group), draw(st.none() | st.sampled_from(REFS)), draw(hash_sets)  # leftovers: J says nothing but (e)
    return {"consent": Consent(status), "scopes": scopes, "vpc_ref": ref, "disclosure": disclosure,
            "epoch": consent_events, "log": tuple(log)}


@st.composite
def _arbitrary_consent_fields(draw) -> dict:
    """Consent fields with no constraint at all: the implementation must not trust them to be consistent."""
    return {
        "consent": draw(st.sampled_from(list(Consent))),
        "scopes": draw(scope_sets),
        "vpc_ref": draw(st.none() | st.sampled_from(REFS)),
        "disclosure": draw(hash_sets),
        "epoch": draw(st.integers(0, 8)),
        "log": tuple(draw(st.lists(noise_events, max_size=3))),
    }


@st.composite
def _arbitrary_lease_and_block_fields(draw) -> dict:
    return {"blocks": draw(st.frozensets(st.sampled_from(CAUSES))), "lease": draw(_leases())}


# --- states satisfying J1 (FAM-I1), J2 (FAM-I2) or J3 (FAM-I3) ---------------------------------------------------------


@st.composite
def j1_gates(draw) -> ChildGate:
    return ChildGate(CHILD, **draw(_legal_consent_history()), **draw(_arbitrary_lease_and_block_fields()),
                     ledger=draw(_arbitrary_ledgers()), limit_setting_s=draw(st.integers(0, 5000)),
                     class_limit_setting_s=draw(st.integers(0, 9000)))


@st.composite
def j2_gates(draw) -> ChildGate:
    ledger, lease = draw(_ledger_and_lease_satisfying_j2())
    return ChildGate(CHILD, **draw(_arbitrary_consent_fields()), blocks=draw(st.frozensets(st.sampled_from(CAUSES))),
                     lease=lease, ledger=ledger, limit_setting_s=draw(st.integers(0, 5000)),
                     class_limit_setting_s=draw(st.integers(0, 9000)))


@st.composite
def j3_gates(draw) -> ChildGate:
    """J3 constrains no field of a state (its properties are about transitions), so any gate is a J3 state; the
    consent fields lean towards `Granted` with `core`, where leases and blocks matter."""
    consent = draw(st.sampled_from([Consent.GRANTED, Consent.GRANTED, Consent.NONE, Consent.REVOKED, Consent.DELETED]))
    fields = draw(_arbitrary_consent_fields())
    fields.update(consent=consent, scopes=draw(scope_sets_with_core | scope_sets))
    return ChildGate(CHILD, **fields, **draw(_arbitrary_lease_and_block_fields()), ledger=draw(_arbitrary_ledgers()),
                     limit_setting_s=draw(st.sampled_from([600, 1200, 3600])),
                     class_limit_setting_s=draw(st.sampled_from([900, 3600, 7200])))


arbitrary_gates = st.one_of(j1_gates(), j2_gates(), j3_gates())


def apply(gate: ChildGate, command) -> tuple[ChildGate, tuple, Rejection | None]:
    """`handle`, shaped for the oracles: the new state, the events, and the rejection (None when accepted)."""
    outcome = handle(gate, command)
    if isinstance(outcome, Rejection):
        return gate, (), outcome
    return outcome[0], outcome[1], None


@st.composite
def j2_boundary_gates(draw) -> ChildGate:
    """J2 states whose remaining time sits on the edge of the start rule (0, 1, 179, 180, 181 seconds) or whose lease
    reserves everything that is left."""
    day = draw(days)
    limit = draw(st.sampled_from([600, 1200, 3600]))
    left = draw(st.sampled_from([0, 1, 179, 180, 181, 600]))
    left = min(left, limit)
    reserve = draw(st.booleans())
    kind = draw(lease_kinds)
    if reserve:
        lease = Lease(draw(sessions), day, draw(st.integers(0, left)), draw(st.integers(0, 6)), kind)
        used = limit - left
    else:
        lease, used = None, limit - left
    entry = LedgerDay(day, limit, used) if kind is LeaseKind.LESSON else LedgerDay(day, None, 0, limit, used)
    return ChildGate(CHILD, **draw(_arbitrary_consent_fields()), blocks=draw(st.frozensets(st.sampled_from(CAUSES))),
                     lease=lease, ledger=(entry,), limit_setting_s=draw(st.integers(0, 5000)),
                     class_limit_setting_s=draw(st.integers(0, 9000)))


@st.composite
def startable_gates(draw) -> ChildGate:
    """A gate that satisfies J1, J2 and J3 and that a start can pass: consent with `core`, no block, no lease, and a ledger
    with some days used (the oracle decides, per day, whether three minutes are left)."""
    scopes = draw(scope_sets_with_core)
    disclosure = draw(hash_sets)
    ledger, _ = draw(_ledger_and_lease_satisfying_j2())
    log = (ConsentGranted(scopes, "form-synthetic-1", disclosure), *draw(st.lists(noise_events, max_size=2)))
    return ChildGate(CHILD, Consent.GRANTED, scopes, "form-synthetic-1", disclosure, 1, frozenset(), None, ledger,
                     draw(st.sampled_from([600, 1200, 3600])), draw(st.sampled_from([900, 3600, 7200])), log)


def _set_pair(ledger: tuple[LedgerDay, ...], day, kind: LeaseKind, limit: int, used: int) -> tuple[LedgerDay, ...]:
    """The ledger with `day`'s pair of `kind` set to `(limit, used)`, the other pair of the day as it was."""
    base = next((e for e in ledger if e.day == day), LedgerDay(day, None, 0))
    entry = replace(base, limit_s=limit, used_s=used) if kind is LeaseKind.LESSON else \
        replace(base, class_limit_s=limit, class_used_s=used)
    return _insert_day(tuple(e for e in ledger if e.day != day), entry)


@st.composite
def near_start_attempts(draw) -> tuple[ChildGate, AcquireLease]:
    """A gate and a start (a lesson's or a class's) that breaks at most one of the guards of the start gate (consent, the
    `core` scope, for a class the `group_session` scope, a safety block, a lease in use, three minutes left of the pair's
    limit), or sits exactly on the edge (180 or 181 seconds left) and is accepted. The states satisfy J2 and J3 (not J1: the
    consent fault leaves a log that no history explains)."""
    gate = draw(startable_gates())
    day = draw(days)
    kind = draw(lease_kinds)
    if kind is LeaseKind.CLASS:
        gate = replace(gate, scopes=gate.scopes | {"group_session"})
    fault = draw(st.sampled_from(["none", "consent", "scope", "group", "block", "lease", "lesson-lease", "minutes", "edge"]))
    if fault == "consent":
        gate = replace(gate, consent=draw(st.sampled_from([Consent.REVOKED, Consent.NONE, Consent.DELETED])))
    elif fault == "scope":
        gate = replace(gate, scopes=gate.scopes - {"core"})
    elif fault == "group":
        gate = replace(gate, scopes=gate.scopes - {"group_session"})
    elif fault == "block":
        gate = replace(gate, blocks=frozenset(draw(st.sets(st.sampled_from(CAUSES), min_size=1))))
    elif fault in ("lease", "lesson-lease"):  # a lease of either kind holds the one slot
        held_on, held_kind = draw(days), draw(lease_kinds)
        ledger = _set_pair(gate.ledger, held_on, held_kind, 1200, 0)
        gate = replace(gate, ledger=ledger, lease=Lease(draw(sessions), held_on, draw(st.integers(0, 1200)),
                                                        draw(st.integers(0, 6)), held_kind))
    elif fault in ("minutes", "edge"):
        limit = draw(st.sampled_from([600, 1200, 3600]))
        left = draw(st.sampled_from([0, 1, 179] if fault == "minutes" else [180, 181]))
        gate = replace(gate, ledger=_set_pair(gate.ledger, day, kind, limit, limit - left))
    return gate, AcquireLease(draw(sessions), draw(st.sampled_from([180, 720, 4000])), day, kind)


def _insert_day(ledger: tuple[LedgerDay, ...], entry: LedgerDay) -> tuple[LedgerDay, ...]:
    return tuple(sorted((*ledger, entry), key=lambda e: e.day))


# --- FAM-P1 and FAM-P2 (protocol worlds, `protocol.py`) -----------------------------------------------------------------

WORLD_DAY = date(2027, 1, 18)  # the day of the protocol worlds' clock in Korea
SHOWN_HASHES = frozenset({"entry-hash-1", "entry-hash-2"})


@st.composite
def p1_gates(draw) -> ChildGate:
    """Any gate row for the protocol worlds: every consent status, scopes with `core` when granted, an epoch (a revoked or
    deleted child has had at least a grant and its end), and a lesson that started under a consent that was granted: the
    current epoch or an older one (the change that outdated it has announced itself)."""
    consent = draw(st.sampled_from([Consent.GRANTED] * 4 + [Consent.REVOKED, Consent.NONE, Consent.DELETED]))
    granted = consent is Consent.GRANTED
    epoch = {Consent.NONE: 0, Consent.GRANTED: draw(st.integers(1, 4))}.get(consent) or draw(st.integers(2, 5))
    lease, ledger = None, ()
    if consent is not Consent.NONE and draw(st.booleans()):
        lease = Lease(draw(sessions), WORLD_DAY, 720, draw(st.integers(1, epoch if granted else epoch - 1)))
        ledger = (LedgerDay(WORLD_DAY, 1200, 0),)
    return ChildGate(CHILD, consent, draw(scope_sets_with_core) if granted else frozenset(),
                     "vpc-synthetic-1" if granted else None, SHOWN_HASHES if granted else frozenset(), epoch,
                     frozenset(), lease, ledger, 1200, ())


writer_kinds = st.sampled_from(["lesson", "evidence", "audio", "enrollment"])
stale_kinds = st.sampled_from(["evidence", "audio", "enrollment"])
slots = st.integers(0, 2)
admin_changes = st.sampled_from(["revoke", "delete", "grant", "grant-audio", "update", "update-core"])
begin_writer_ops = st.tuples(st.just("begin_writer"), slots, writer_kinds)
cutoff_operations = st.one_of(
    begin_writer_ops,
    st.tuples(st.just("write"), slots),
    st.tuples(st.just("commit_writer"), slots),
    st.tuples(st.just("crash_writer"), slots),
    st.tuples(st.just("stale_write"), stale_kinds),
    st.tuples(st.just("begin_admin"), admin_changes),
    st.tuples(st.just("commit_admin")),
    st.tuples(st.just("rollback_admin")),
    st.tuples(st.just("start_lesson"), sessions),
    st.tuples(st.just("pump")),
)


@st.composite
def p2_gates(draw) -> ChildGate:
    """Any gate row for the processor world: consent that is granted most of the time, scopes, and a disclosure that is any
    set of the entries that the world knows (the guardian accepted some of them, or none)."""
    from tests.fixtures.family.world import CLAUDE, VISION
    from tests.property.family.protocol import VENDOR_REGIONS, speech_entry

    known = [speech_entry(r).hash for r in VENDOR_REGIONS] + [CLAUDE.hash, VISION.hash]
    consent = draw(st.sampled_from([Consent.GRANTED] * 5 + [Consent.REVOKED, Consent.NONE]))
    granted = consent is Consent.GRANTED
    scopes = draw(st.frozensets(st.sampled_from(["audio", "research", "vision"])).map(lambda s: s | {"core"})) if granted \
        else frozenset()
    return ChildGate(CHILD, consent, scopes, "vpc-synthetic-1" if granted else None,
                     draw(st.frozensets(st.sampled_from(known))) if granted else frozenset(),
                     draw(st.integers(1, 3)) if consent is not Consent.NONE else 0)


def _processor_operations():
    from arkacademy.family.contracts import AUDIO_REVIEW, GUARDIAN_NOTICE, LESSON, RESEARCH, VISION
    from tests.property.family.protocol import VENDOR_REGIONS

    adapters = st.sampled_from(["speech", "model", "vision", "speech-japaneast", "speech-westeurope", "speech-koreacentral",
                                "rogue", "nobody"])
    purposes = st.sampled_from([LESSON, GUARDIAN_NOTICE, AUDIO_REVIEW, RESEARCH, VISION, "marketing"])
    return st.one_of(
        st.tuples(st.just("transfer"), adapters, purposes),
        st.tuples(st.just("transfer"), st.sampled_from(["speech", "model"]), st.just(LESSON)),
        st.tuples(st.just("vendor_moves"), st.sampled_from(VENDOR_REGIONS)),
        st.tuples(st.just("retire_old")),
        st.tuples(st.just("reconsent"), st.booleans()),
        st.tuples(st.just("misconfigured"), st.sampled_from(["speech", "model", "vision", "nobody"])),
        st.tuples(st.just("begin_admin"), admin_changes),
        st.tuples(st.just("commit_admin")),
        st.tuples(st.just("rollback_admin")),
        begin_writer_ops,
        st.tuples(st.just("commit_writer"), slots),
    )


processor_operations = _processor_operations()


def cutoff_ops_for(pw):
    """An operation for this protocol world: one that moves something forward (a free slot reads a token, a writer writes,
    commits or crashes, the change in flight commits or is abandoned, an old token is tried, a lesson starts, the relay
    runs), or any operation at all, so that refusals and idle steps are exercised too."""
    options = [cutoff_operations, st.tuples(st.just("begin_admin"), admin_changes) if pw.admin is None else
               st.tuples(st.just("commit_admin")), st.tuples(st.just("start_lesson"), sessions), st.tuples(st.just("pump"))]
    free = [slot for slot in range(3) if slot not in pw.writers]
    if free:
        options.append(st.tuples(st.just("begin_writer"), st.sampled_from(free), writer_kinds))
    unwritten = sorted(slot for slot, writer in pw.writers.items() if not writer.wrote)
    written = sorted(slot for slot, writer in pw.writers.items() if writer.wrote)
    if unwritten:  # a writer that has a token mostly writes next, and one that wrote mostly commits (some crash)
        options += [st.tuples(st.just("write"), st.sampled_from(unwritten))] * 3
        options.append(st.tuples(st.sampled_from(["commit_writer", "crash_writer"]), st.sampled_from(unwritten)))
    if written:
        options += [st.tuples(st.just("commit_writer"), st.sampled_from(written))] * 3
        options.append(st.tuples(st.just("crash_writer"), st.sampled_from(written)))
    if pw.admin is not None:
        options.append(st.tuples(st.sampled_from(["commit_admin", "rollback_admin"])))
    if pw.ended:
        options.append(st.tuples(st.just("stale_write"), stale_kinds))
    return st.one_of(*options)
