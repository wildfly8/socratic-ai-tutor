"""Generators for `LearnerGate` evidence (004-family T011, T123 to T126; FAM-I1, FAM-I2, FAM-I3).

`j1_gates`, `j2_gates` and `j3_gates` draw states that satisfy the strengthened invariant J of one invariant and nothing
else, **in both bands** (the minor's, whose account holder is a guardian, and the adult's, whose account holder is the learner):
every other field is arbitrary, reachable or not, which is what makes the `pt-step` checks inductiveness checks and not a
replay of reachable runs. The consent history of `j1_gates` is a random walk over the transition table of invariants.md
written out in `oracles.py`, not a run of `decide`, and the `basis` it leaves behind is the account holder's kind, as (b)
says. The commands carry a party of either kind (the learner's own scope, a guardian that covers the learner, a guardian of
another learner, another learner's scope, and for a consent command no party at all), so that the rule of who may act is
exercised from every state. The oracles that decide whether a state satisfies J live in `oracles.py`, written from the spec's
text and independently of the implementation. Synthetic ids only.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

from hypothesis import strategies as st

from socratic_ai_tutor.family.domain.band import AgeBand, PartyKind
from socratic_ai_tutor.family.domain.learner_gate import (
    AcknowledgeSafety,
    AcquireLease,
    Consent,
    ConsentGranted,
    ConsentRevoked,
    ConsentUpdated,
    DailyLimitSet,
    DeletionRequested,
    GatePurged,
    GrantConsent,
    LearnerGate,
    Lease,
    LeaseAcquired,
    LeaseReleased,
    LedgerDay,
    PurgeGate,
    ReleaseLease,
    RequestDeletion,
    RevokeConsent,
    SafetyAcknowledged,
    SafetyBlockSet,
    SetDailyLimit,
    SetSafetyBlock,
    UpdateConsent,
    handle,
)
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.shared.scope import GuardianScope, LearnerScope
from tests.property.family.oracles import HOLDER, TRANSITIONS, remaining

LEARNER = "learner-synthetic-1"
OTHER_LEARNER_ID = "learner-synthetic-2"
FIRST_DAY = date(2027, 1, 18)
DAYS = [FIRST_DAY + timedelta(days=n) for n in range(3)]
SESSIONS = ["session-synthetic-1", "session-synthetic-2", "session-synthetic-3"]
CAUSES = ["cause-synthetic-1", "cause-synthetic-2", "cause-synthetic-3"]
HASHES = [f"entry-hash-{n}" for n in range(1, 5)]
REFS = ["form-synthetic-1", "form-synthetic-2"]
SCOPE_NAMES = ["core", "audio", "research", "vision"]
OWN_GUARDIAN = GuardianScope("guardian-synthetic-1", frozenset({LEARNER}))
FOREIGN_GUARDIAN = GuardianScope("guardian-synthetic-2", frozenset({OTHER_LEARNER_ID}))
OWN_LEARNER = LearnerScope(LEARNER)
OTHER_LEARNER = LearnerScope(OTHER_LEARNER_ID)
HOLDER_PARTY = {AgeBand.MINOR: OWN_GUARDIAN, AgeBand.ADULT: OWN_LEARNER}  # the account holder of a gate, by its band
WRONG_KIND_PARTY = {AgeBand.MINOR: OWN_LEARNER, AgeBand.ADULT: OWN_GUARDIAN}  # a party of this learner that is not the account holder
LIMITS_IN_RANGE = {AgeBand.MINOR: [600, 900, 1200, 3600], AgeBand.ADULT: [600, 1200, 3600, 7200, 14400]}

bands = st.sampled_from(list(AgeBand))
party_kinds = st.sampled_from(list(PartyKind))


def holder_kind(band: AgeBand) -> PartyKind:
    """The kind of party that holds the account of a gate of this band, by the oracle's table (the spec's model section)."""
    return PartyKind(HOLDER[band.value])


scope_sets = st.frozensets(st.sampled_from(SCOPE_NAMES))
scope_sets_with_core = st.frozensets(st.sampled_from(["audio", "research", "vision"])).map(lambda s: s | {"core"})
hash_sets = st.frozensets(st.sampled_from(HASHES))
days = st.sampled_from(DAYS)
sessions = st.sampled_from(SESSIONS)
causes = st.sampled_from(CAUSES)
# A party of either kind, related to this learner or not: a third of the draws are the account holder of one band or the other.
parties = st.sampled_from([OWN_GUARDIAN, OWN_GUARDIAN, OWN_LEARNER, OWN_LEARNER, FOREIGN_GUARDIAN, OTHER_LEARNER])
maybe_parties = st.one_of(parties, parties, parties, st.none())  # a consent command that names nobody is refused too
limits = st.sampled_from([0, 599, 600, 1200, 3000, 3600, 3601, 7200, 14400, 14401])

# --- commands --------------------------------------------------------------------------------------------------------

consent_commands = st.one_of(
    st.builds(GrantConsent, scope_sets | scope_sets_with_core, st.sampled_from(REFS), hash_sets, hash_sets, maybe_parties),
    st.builds(GrantConsent, scope_sets_with_core, st.sampled_from(REFS), hash_sets, st.just(frozenset()), parties),
    st.builds(UpdateConsent, scope_sets | scope_sets_with_core, hash_sets, hash_sets, maybe_parties),
    st.builds(UpdateConsent, scope_sets_with_core, hash_sets, st.just(frozenset()), parties),
    st.just(RevokeConsent()),
    st.just(RequestDeletion()),
    st.just(PurgeGate()),
)
lease_commands = st.one_of(
    st.builds(AcquireLease, sessions, st.sampled_from([1, 60, 180, 600, 720, 1200, 4000]), days),
    st.builds(ReleaseLease, sessions, st.sampled_from([0, 60, 600, 900, 1500, 5000])),
)
block_commands = st.one_of(
    st.builds(SetSafetyBlock, causes),
    st.builds(AcknowledgeSafety, parties, causes),
    st.builds(SetDailyLimit, parties, limits, days),
)
commands = st.one_of(consent_commands, lease_commands, lease_commands, block_commands)


def _covered_disclosures():
    """A disclosure and a `required` set that it covers."""
    return hash_sets.flatmap(lambda d: st.tuples(st.just(d), st.frozensets(st.sampled_from(sorted(d))) if d else st.just(frozenset())))


def accepting_commands(gate: LearnerGate):
    """Commands that the guards of the model section accept in this state (the account holder of the gate's band acts, and
    the oracle's `remaining` finds the days a start can use), so that every accepting branch is exercised, not only the
    refusals."""
    options = []
    consent = gate.consent
    holder = HOLDER_PARTY[gate.band]
    if consent in (Consent.NONE, Consent.REVOKED):
        options.append(st.tuples(scope_sets_with_core, st.sampled_from(REFS), _covered_disclosures()).map(
            lambda a: GrantConsent(a[0], a[1], a[2][0], a[2][1], holder)))
    if consent is Consent.GRANTED:
        options.append(st.tuples(scope_sets_with_core, _covered_disclosures()).map(
            lambda a: UpdateConsent(a[0], a[1][0], a[1][1], holder)))
        options.append(st.just(RevokeConsent()))
    if consent is not Consent.DELETED:
        options += [st.just(RequestDeletion()), st.builds(SetSafetyBlock, causes),
                    st.builds(SetDailyLimit, st.just(holder), st.sampled_from(LIMITS_IN_RANGE[gate.band]), days)]
    else:
        options.append(st.just(PurgeGate()))
    if gate.lease is not None:
        options.append(st.builds(ReleaseLease, st.just(gate.lease.session_id), st.sampled_from([0, 60, 900, 1500, 5000])))
    if gate.blocks:
        options.append(st.builds(AcknowledgeSafety, st.just(holder), st.sampled_from(sorted(gate.blocks))))
    if consent is Consent.GRANTED and "core" in gate.scopes and not gate.blocks and gate.lease is None:
        usable = [d for d in DAYS if remaining(gate, d) >= 180]
        if usable:
            options.append(st.builds(AcquireLease, sessions, st.sampled_from([1, 180, 720, 1200, 4000]),
                                     st.sampled_from(usable)))
    return st.one_of(*options)


def faulty_commands(gate: LearnerGate):
    """Commands that break exactly one guard that depends on the command's own arguments (no `core`, a disclosure that
    leaves a required entry out, a limit outside the band's bounds, a party that is not the account holder or an unknown
    cause, the wrong session), plus well-formed grants and updates whatever the state: so the state guards are exercised in
    isolation too, and the rule of who may act is exercised by the other kind of party, by a stranger and by nobody."""
    without_core = st.frozensets(st.sampled_from(["audio", "research", "vision"]))
    uncovered = hash_sets.map(lambda d: (d, d | {"entry-hash-9"}))
    valid = _covered_disclosures()
    holder, wrong_kind = HOLDER_PARTY[gate.band], WRONG_KIND_PARTY[gate.band]
    strangers = st.sampled_from([FOREIGN_GUARDIAN, OTHER_LEARNER])
    not_holders = st.one_of(st.just(wrong_kind), strangers, st.none())
    options = [
        st.tuples(without_core, st.sampled_from(REFS), valid).map(lambda a: GrantConsent(a[0], a[1], a[2][0], a[2][1], holder)),
        st.tuples(without_core, valid).map(lambda a: UpdateConsent(a[0], a[1][0], a[1][1], holder)),
        st.tuples(scope_sets_with_core, st.sampled_from(REFS), uncovered).map(
            lambda a: GrantConsent(a[0], a[1], a[2][0], a[2][1], holder)),
        st.tuples(scope_sets_with_core, uncovered).map(lambda a: UpdateConsent(a[0], a[1][0], a[1][1], holder)),
        st.tuples(scope_sets_with_core, st.sampled_from(REFS), valid).map(
            lambda a: GrantConsent(a[0], a[1], a[2][0], a[2][1], holder)),
        st.tuples(scope_sets_with_core, valid).map(lambda a: UpdateConsent(a[0], a[1][0], a[1][1], holder)),
        # the party is the only fault: a well-formed grant or update that anybody but the account holder makes
        st.tuples(scope_sets_with_core, st.sampled_from(REFS), valid, not_holders).map(
            lambda a: GrantConsent(a[0], a[1], a[2][0], a[2][1], a[3])),
        st.tuples(scope_sets_with_core, valid, not_holders).map(lambda a: UpdateConsent(a[0], a[1][0], a[1][1], a[2])),
        st.builds(SetDailyLimit, st.just(holder), st.sampled_from([0, 599, 3601, 14401, 100000]), days),
        st.builds(SetDailyLimit, st.just(holder), st.sampled_from([3601, 7200, 14400]), days),  # the other band's room
        st.builds(SetDailyLimit, st.one_of(st.just(wrong_kind), strangers), st.sampled_from([600, 1200, 3600]), days),
        st.builds(AcknowledgeSafety, st.just(holder), st.just("cause-synthetic-unknown")),
    ]
    if gate.blocks:
        options.append(st.builds(AcknowledgeSafety, st.one_of(st.just(wrong_kind), strangers),
                                 st.sampled_from(sorted(gate.blocks))))
    if gate.lease is not None:
        options.append(st.builds(ReleaseLease, st.just("session-synthetic-other"), st.sampled_from([0, 600, 5000])))
    return st.one_of(*options)


def commands_for(gate: LearnerGate):
    """A command the state accepts (`accepting_commands`), one that breaks a single argument guard (`faulty_commands`), or
    anything (`commands`), so that every guard is exercised in both directions."""
    return st.one_of(accepting_commands(gate), faulty_commands(gate), commands)


def with_commands(states):
    """`(state, command)` pairs: a state from `states`, then a command for it (`commands_for`)."""
    return states.flatmap(lambda gate: st.tuples(st.just(gate), commands_for(gate)))


# --- events used as noise in a log ---------------------------------------------------------------------------------------

noise_events = st.one_of(
    st.builds(LeaseAcquired, sessions, days, st.integers(1, 1200), st.sampled_from([600, 1200, 3600]), st.integers(0, 6)),
    st.builds(LeaseReleased, sessions, days, st.integers(0, 1200)),
    st.builds(SafetyBlockSet, causes),
    st.builds(SafetyAcknowledged, party_kinds, st.sampled_from(["guardian-synthetic-1", LEARNER]), causes),
    st.builds(DailyLimitSet, party_kinds, st.sampled_from([600, 1200, 3600, 7200]), days, st.none() | st.just(1200)),
    st.builds(GatePurged, st.sampled_from([1200, 3600])),
)

# --- pieces of a state -----------------------------------------------------------------------------------------------

wide_limits = st.one_of(st.integers(0, 4000), st.sampled_from([3600, 3601, 14400, 14401]))  # the adult's room, and the edges of both


@st.composite
def _leases(draw) -> Lease | None:
    if not draw(st.booleans()):
        return None
    return Lease(draw(sessions), draw(days), draw(st.integers(0, 1500)), draw(st.integers(0, 6)))


@st.composite
def _arbitrary_ledgers(draw) -> tuple[LedgerDay, ...]:
    chosen = draw(st.lists(days, unique=True, max_size=3))
    return tuple(LedgerDay(d, draw(wide_limits), draw(wide_limits)) for d in sorted(chosen))


@st.composite
def _ledger_and_lease_satisfying_j2(draw) -> tuple[tuple[LedgerDay, ...], Lease | None]:
    chosen = sorted(draw(st.lists(days, unique=True, max_size=3)))
    lease = None
    entries = []
    leased_day = draw(st.sampled_from(chosen)) if chosen and draw(st.booleans()) else None
    for d in chosen:
        limit = draw(wide_limits)
        used = draw(st.integers(0, limit))
        if d == leased_day:
            lease = Lease(draw(sessions), d, draw(st.integers(0, limit - used)), draw(st.integers(0, 6)))
        entries.append(LedgerDay(d, limit, used))
    return tuple(entries), lease


@st.composite
def _legal_consent_history(draw, band: AgeBand) -> dict:
    """A random walk over `TRANSITIONS`, with the fields it leaves behind (the account holder's kind as the `basis` while
    `Granted`: (b) of FAM-I1), plus non-consent events as noise."""
    holder = holder_kind(band)
    status, scopes, ref, disclosure, basis = "none", frozenset(), None, frozenset(), None
    log: list = []
    for _ in range(draw(st.integers(0, 6))):
        options = sorted({name for (name, source) in TRANSITIONS if source == status})
        if not options:  # `Deleted` absorbs: no consent move leaves it
            break
        others = [name for name in options if name != "DeletionRequested"]
        event_name = draw(st.sampled_from(others if others and draw(st.integers(0, 9)) else options))  # deletion is rare
        status = TRANSITIONS[(event_name, status)]
        if event_name == "ConsentGranted":
            scopes, ref, disclosure, basis = draw(scope_sets_with_core), draw(st.sampled_from(REFS)), draw(hash_sets), holder
            log.append(ConsentGranted(scopes, ref, disclosure, holder))
        elif event_name == "ConsentUpdated":
            scopes, disclosure = draw(scope_sets_with_core), draw(hash_sets)
            log.append(ConsentUpdated(scopes, disclosure, holder))
        elif event_name == "ConsentRevoked":
            scopes, ref, disclosure, basis = frozenset(), None, frozenset(), None
            log.append(ConsentRevoked())
        else:
            scopes, ref, disclosure, basis = frozenset(), None, frozenset(), None
            log.append(DeletionRequested())
    consent_events = len(log)
    for noise in draw(st.lists(noise_events, max_size=3)):
        log.insert(draw(st.integers(0, len(log))), noise)
    if status != "granted" and draw(st.booleans()):
        scopes, ref, disclosure = draw(scope_sets), draw(st.none() | st.sampled_from(REFS)), draw(hash_sets)  # leftovers: J says nothing
    return {"consent": Consent(status), "scopes": scopes, "vpc_ref": ref, "disclosure": disclosure, "basis": basis,
            "epoch": consent_events, "log": tuple(log)}


@st.composite
def _arbitrary_consent_fields(draw) -> dict:
    """Consent fields with no constraint at all: the implementation must not trust them to be consistent."""
    return {
        "consent": draw(st.sampled_from(list(Consent))),
        "scopes": draw(scope_sets),
        "vpc_ref": draw(st.none() | st.sampled_from(REFS)),
        "disclosure": draw(hash_sets),
        "basis": draw(st.none() | party_kinds),
        "epoch": draw(st.integers(0, 8)),
        "log": tuple(draw(st.lists(noise_events, max_size=3))),
    }


@st.composite
def _arbitrary_lease_and_block_fields(draw) -> dict:
    return {"blocks": draw(st.frozensets(st.sampled_from(CAUSES))), "lease": draw(_leases())}


# --- states satisfying J1 (FAM-I1), J2 (FAM-I2) or J3 (FAM-I3) ---------------------------------------------------------

settings_s = st.one_of(st.integers(0, 5000), st.sampled_from([3600, 14400, 14401]))  # an arbitrary `limitSetting`, edges of both bands


@st.composite
def j1_gates(draw) -> LearnerGate:
    band = draw(bands)
    return LearnerGate(LEARNER, band, **draw(_legal_consent_history(band)), **draw(_arbitrary_lease_and_block_fields()),
                     ledger=draw(_arbitrary_ledgers()), limit_setting_s=draw(settings_s))


@st.composite
def j2_gates(draw) -> LearnerGate:
    ledger, lease = draw(_ledger_and_lease_satisfying_j2())
    return LearnerGate(LEARNER, draw(bands), **draw(_arbitrary_consent_fields()), blocks=draw(st.frozensets(st.sampled_from(CAUSES))),
                     lease=lease, ledger=ledger, limit_setting_s=draw(settings_s))


@st.composite
def j3_gates(draw) -> LearnerGate:
    """J3 constrains no field of a state (its properties are about transitions), so any gate is a J3 state; the
    consent fields lean towards `Granted` with `core`, where leases and blocks matter."""
    consent = draw(st.sampled_from([Consent.GRANTED, Consent.GRANTED, Consent.NONE, Consent.REVOKED, Consent.DELETED]))
    fields = draw(_arbitrary_consent_fields())
    fields.update(consent=consent, scopes=draw(scope_sets_with_core | scope_sets))
    return LearnerGate(LEARNER, draw(bands), **fields, **draw(_arbitrary_lease_and_block_fields()), ledger=draw(_arbitrary_ledgers()),
                     limit_setting_s=draw(st.sampled_from([600, 1200, 3600, 7200, 14400])))


arbitrary_gates = st.one_of(j1_gates(), j2_gates(), j3_gates())


def apply(gate: LearnerGate, command) -> tuple[LearnerGate, tuple, Rejection | None]:
    """`handle`, shaped for the oracles: the new state, the events, and the rejection (None when accepted)."""
    outcome = handle(gate, command)
    if isinstance(outcome, Rejection):
        return gate, (), outcome
    return outcome[0], outcome[1], None


@st.composite
def j2_boundary_gates(draw) -> LearnerGate:
    """J2 states whose remaining time sits on the edge of the start rule (0, 1, 179, 180, 181 seconds) or whose lease
    reserves everything that is left."""
    day = draw(days)
    limit = draw(st.sampled_from([600, 1200, 3600, 7200, 14400]))
    left = draw(st.sampled_from([0, 1, 179, 180, 181, 600]))
    left = min(left, limit)
    reserve = draw(st.booleans())
    if reserve:
        lease = Lease(draw(sessions), day, draw(st.integers(0, left)), draw(st.integers(0, 6)))
        used = limit - left
    else:
        lease, used = None, limit - left
    return LearnerGate(LEARNER, draw(bands), **draw(_arbitrary_consent_fields()), blocks=draw(st.frozensets(st.sampled_from(CAUSES))),
                     lease=lease, ledger=(LedgerDay(day, limit, used),), limit_setting_s=draw(settings_s))


@st.composite
def startable_gates(draw) -> LearnerGate:
    """A gate that satisfies J1, J2 and J3 and that a start can pass: consent of the account holder with `core`, no block, no
    lease, and a ledger with some days used (the oracle decides, per day, whether three minutes are left)."""
    band = draw(bands)
    holder = holder_kind(band)
    scopes = draw(scope_sets_with_core)
    disclosure = draw(hash_sets)
    ledger, _ = draw(_ledger_and_lease_satisfying_j2())
    log = (ConsentGranted(scopes, "form-synthetic-1", disclosure, holder), *draw(st.lists(noise_events, max_size=2)))
    return LearnerGate(LEARNER, band, Consent.GRANTED, scopes, "form-synthetic-1", disclosure, 1, frozenset(), None, ledger,
                     draw(st.sampled_from([600, 1200, 3600, 14400])), holder, log)


@st.composite
def near_start_attempts(draw) -> tuple[LearnerGate, AcquireLease]:
    """A gate and a start that breaks at most one of the five guards of the start gate (consent, the `core` scope, a safety
    block, a lease in use, three minutes left), or sits exactly on the edge (180 or 181 seconds left) and is accepted. The
    states satisfy J2 and J3 (not J1: the consent fault leaves a log that no history explains)."""
    gate = draw(startable_gates())
    day = draw(days)
    fault = draw(st.sampled_from(["none", "consent", "scope", "block", "lease", "minutes", "edge"]))
    if fault == "consent":
        gate = replace(gate, consent=draw(st.sampled_from([Consent.REVOKED, Consent.NONE, Consent.DELETED])))
    elif fault == "scope":
        gate = replace(gate, scopes=gate.scopes - {"core"})
    elif fault == "block":
        gate = replace(gate, blocks=frozenset(draw(st.sets(st.sampled_from(CAUSES), min_size=1))))
    elif fault == "lease":
        held_on = draw(days)
        ledger = gate.ledger if gate.entry(held_on) else _insert_day(gate.ledger, LedgerDay(held_on, 1200, 0))
        entry = next(e for e in ledger if e.day == held_on)
        gate = replace(gate, ledger=ledger, lease=Lease(draw(sessions), held_on, draw(st.integers(0, entry.limit_s - entry.used_s)),
                                                        draw(st.integers(0, 6))))
    elif fault in ("minutes", "edge"):
        limit = draw(st.sampled_from([600, 1200, 3600, 14400]))
        left = draw(st.sampled_from([0, 1, 179] if fault == "minutes" else [180, 181]))
        others = tuple(e for e in gate.ledger if e.day != day)
        gate = replace(gate, ledger=_insert_day(others, LedgerDay(day, limit, limit - left)))
    return gate, AcquireLease(draw(sessions), draw(st.sampled_from([180, 720, 4000])), day)


def _insert_day(ledger: tuple[LedgerDay, ...], entry: LedgerDay) -> tuple[LedgerDay, ...]:
    return tuple(sorted((*ledger, entry), key=lambda e: e.day))


# --- FAM-P1 and FAM-P2 (protocol worlds, `protocol.py`) -----------------------------------------------------------------

WORLD_DAY = date(2027, 1, 18)  # the day of the protocol worlds' clock (UTC, the day of a learner with no profile)
SHOWN_HASHES = frozenset({"entry-hash-1", "entry-hash-2"})


@st.composite
def p1_gates(draw) -> LearnerGate:
    """Any gate row for the protocol worlds: every consent status, scopes with `core` when granted, an epoch (a revoked or
    deleted learner has had at least a grant and its end), and a lesson that started under a consent that was granted: the
    current epoch or an older one (the change that outdated it has announced itself)."""
    band = draw(bands)
    consent = draw(st.sampled_from([Consent.GRANTED] * 4 + [Consent.REVOKED, Consent.NONE, Consent.DELETED]))
    granted = consent is Consent.GRANTED
    epoch = {Consent.NONE: 0, Consent.GRANTED: draw(st.integers(1, 4))}.get(consent) or draw(st.integers(2, 5))
    lease, ledger = None, ()
    if consent is not Consent.NONE and draw(st.booleans()):
        lease = Lease(draw(sessions), WORLD_DAY, 720, draw(st.integers(1, epoch if granted else epoch - 1)))
        ledger = (LedgerDay(WORLD_DAY, 1200, 0),)
    return LearnerGate(LEARNER, band, consent, draw(scope_sets_with_core) if granted else frozenset(),
                     "vpc-synthetic-1" if granted else None, SHOWN_HASHES if granted else frozenset(), epoch,
                     frozenset(), lease, ledger, 1200, holder_kind(band) if granted else None, ())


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
def p2_gates(draw) -> LearnerGate:
    """Any gate row for the processor world: consent that is granted most of the time, scopes, and a disclosure that is any
    set of the entries that the world knows (the guardian accepted some of them, or none)."""
    from tests.fixtures.family.world import MODEL, NOTIFICATION, TRANSPORT, VISION
    from tests.property.family.protocol import VENDOR_REGIONS, speech_entry

    known = [speech_entry(r).hash for r in VENDOR_REGIONS] + [MODEL.hash, TRANSPORT.hash, NOTIFICATION.hash, VISION.hash]
    band = draw(bands)
    consent = draw(st.sampled_from([Consent.GRANTED] * 5 + [Consent.REVOKED, Consent.NONE]))
    granted = consent is Consent.GRANTED
    scopes = draw(st.frozensets(st.sampled_from(["audio", "research", "vision"])).map(lambda s: s | {"core"})) if granted \
        else frozenset()
    return LearnerGate(LEARNER, band, consent, scopes, "vpc-synthetic-1" if granted else None,
                     draw(st.frozensets(st.sampled_from(known))) if granted else frozenset(),
                     draw(st.integers(1, 3)) if consent is not Consent.NONE else 0,
                     basis=holder_kind(band) if granted else None)


def _processor_operations():
    from socratic_ai_tutor.family.contracts import AUDIO_REVIEW, LESSON, RESEARCH, SAFETY_NOTICE, VISION
    from tests.property.family.protocol import VENDOR_REGIONS

    adapters = st.sampled_from(["speech", "model", "transport", "notice", "vision", "speech-region-b", "speech-region-c",
                                "speech-region-a", "rogue", "nobody"])
    purposes = st.sampled_from([LESSON, SAFETY_NOTICE, AUDIO_REVIEW, RESEARCH, VISION, "marketing"])
    return st.one_of(
        st.tuples(st.just("transfer"), adapters, purposes),
        st.tuples(st.just("transfer"), st.sampled_from(["speech", "model", "transport"]), st.just(LESSON)),
        st.tuples(st.just("transfer"), st.just("notice"), st.just(SAFETY_NOTICE)),
        st.tuples(st.just("vendor_moves"), st.sampled_from(VENDOR_REGIONS)),
        st.tuples(st.just("retire_old")),
        st.tuples(st.just("reconsent"), st.booleans()),
        st.tuples(st.just("misconfigured"), st.sampled_from(["speech", "model", "transport", "notice", "vision", "nobody"])),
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
