# Invariants: Family and consent

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-11-27 (FAM-2026-11-27)

## The model

**`ChildGate`** (one per child): `consent ∈ {None, Granted, Revoked, Deleted}`; `scopes ⊆ {core, audio, research}`;
`vpcRef`; `epoch ∈ ℕ` (0 at creation); `blocks` (a set of cause event ids); `lease` (⊥ or `{sessionId, day, reserved}`);
`used: day → seconds`; `dayLimit: day → seconds` (captured at the day's first ledger entry); `limitSetting` (applies from
the next local day); `log` (the gate's events).

Commands:
- `GrantConsent(scopes, vpcRef)`: guard `consent ∈ {None, Revoked}`, `core ∈ scopes`, `vpcRef` verified; `consent :=
  Granted`, `epoch + 1`.
- `UpdateScopes(scopes)`: guard `Granted`, `core ∈ scopes`; `epoch + 1`.
- `RevokeConsent`: guard `Granted`; `consent := Revoked`; `epoch + 1`.
- `RequestDeletion`: guard `consent ≠ Deleted`; `consent := Deleted`; `epoch + 1`; schedules the purge.
- `AcquireLease(sessionId, requested, day)` (start co-transaction): guard `Granted ∧ core ∈ scopes ∧ blocks = ∅ ∧
  lease = ⊥ ∧ remaining(day) ≥ 180 s`; captures `dayLimit(day)` if absent; `lease := {sessionId, day, min(requested,
  remaining(day))}`.
- `ReleaseLease(sessionId, usedS)` (close co-transaction): guard `lease.sessionId = sessionId`; `used(lease.day) +=
  min(usedS, lease.reserved)`; `lease := ⊥`.
- `SetSafetyBlock(cause)` (unsafe co-transaction): guard `consent ≠ Deleted`; `blocks ∪= {cause}`.
- `AcknowledgeSafety(guardianId, cause)`: guard `cause ∈ blocks`, guardian of this child; `blocks −= {cause}`.
- `SetDailyLimit(s)`: `limitSetting := s` (captured days are unaffected).

`remaining(day) = dayLimit(day) − used(day) − (lease.reserved if lease.day = day else 0)`, with `dayLimit(day) :=
limitSetting` when not yet captured. The read `check_for_commit(sessionId, epochAtStart)` (share lock) succeeds iff
`Granted ∧ core ∈ scopes ∧ lease.sessionId = sessionId ∧ epoch = epochAtStart`.

**Assumptions**: **A1** the gate row is written only through these commands; **A2** PostgreSQL row locks: a transaction
holding `FOR SHARE` on the gate row blocks `FOR UPDATE` until it ends, and a `FOR SHARE` acquired after a committed update
reads the updated row (READ COMMITTED re-check); **A3** every child-data repository requires a `GateToken` obtained in its
own transaction (typed API and import contracts, `009-platform`).

**Standard rehydration and upcasting (O4, O5)**: the gate is stored as a row with an append-only change log; replaying the
log through the commands gives a J-state by O1 and O2.

---

### FAM-I1 · Consent lifecycle and epoch

- **Kind**: aggregate (`ChildGate`)
- **Enforced by**: the guards of the consent commands and of `AcquireLease`
- **P**: (a) `consent` moves only None→Granted, Revoked→Granted, Granted→Granted (scope update), Granted→Revoked, any
  state→Deleted, and `Deleted` is absorbing; (b) `Granted` ⇒ `core ∈ scopes` ∧ `vpcRef` verified; (c) `epoch` equals the
  number of consent events in `log`; (d) every accepted `AcquireLease` happened in a state with `Granted ∧ core ∈ scopes`.
- **CTI**: none: P is inductive, because each consent command's guard and effect preserve (a)–(c) on their own, and
  `AcquireLease`'s guard is (d).
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: `None`, empty scopes, `epoch = 0`, empty log.
  - *Consecution (O2)*: each consent command appears in the transition list of (a), requires `core` and a verified
    `vpcRef` when it yields `Granted` (b), and raises `epoch` by one with one log entry (c); after `Deleted` every
    command's guard fails except the purge. Lease, ledger and block commands change no consent field; `AcquireLease`
    requires `Granted ∧ core` (d).
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `FAM-I1/pt-init`; `FAM-I1/pt-step` (gates in every consent state with random scopes and epochs consistent
    with their logs; any command); `FAM-I1/pt-trace`
  - *Mutants*: `FAM-I1/mu-1` `GrantConsent` accepted from `Deleted`; `FAM-I1/mu-2` `UpdateScopes` does not raise the epoch;
    `FAM-I1/mu-3` `GrantConsent` without the `core` check
  - *Unit*: re-consent after revocation raises the epoch twice in total; deletion is final
  - *Integration*: the VPC adapter's verified result is required (vendor stub) against PostgreSQL
  - *Golden*: GS-CONSENT-01
  - *Formal*: n/a

### FAM-I2 · Daily minutes ledger

- **Kind**: aggregate (`ChildGate`)
- **Enforced by**: `AcquireLease` (reserve within the remaining minutes), `ReleaseLease` (clamp to the reservation),
  `SetDailyLimit` (future days only)
- **P**: for every day `d`, `used(d) + (lease.reserved if lease.day = d else 0) ≤ dayLimit(d)`.
- **CTI**: none: P is inductive, because a reservation never exceeds `remaining(d)`, a release adds at most the
  reservation it closes, and a captured `dayLimit(d)` never changes.
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: no ledger entries, no lease.
  - *Consecution (O2)*: `AcquireLease` requires `lease = ⊥`, so `remaining(d) = dayLimit(d) − used(d)` and the reservation
    is at most that. `ReleaseLease` adds `min(usedS, reserved)` to `used(lease.day)` and removes the reservation, so the
    sum does not grow. `SetDailyLimit` changes only `limitSetting`. Other commands touch neither.
  - *Implication (O3)*: J = P. The child's real active time can exceed the ledger by the closing utterance at most, because
    the lesson's budget is the reservation and `001` TUT-I9 stops teaching when it is spent.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `FAM-I2/pt-init`; `FAM-I2/pt-step` (ledgers near the limit, open leases, overrunning releases);
    `FAM-I2/pt-trace` (days, lessons and limit changes)
  - *Mutants*: `FAM-I2/mu-1` the release adds `usedS` unclamped; `FAM-I2/mu-2` `SetDailyLimit` rewrites today's captured
    limit; `FAM-I2/mu-3` the reservation not capped at `remaining`
  - *Unit*: 15 of 20 minutes used gives a 5-minute budget; 2 minutes left refuses the start
  - *Integration*: a lesson spanning midnight charges the day it started on
  - *Golden*: GS-CONSENT-02
  - *Formal*: n/a

### FAM-I3 · Start gate, single lease, safety blocks

- **Kind**: aggregate (`ChildGate`)
- **Enforced by**: the guards of `AcquireLease`, `ReleaseLease`, `AcknowledgeSafety`
- **P**: (a) at most one lease exists; (b) every accepted `AcquireLease` happened with `Granted ∧ core ∈ scopes ∧
  blocks = ∅ ∧ remaining ≥ 180 s`; (c) a cause leaves `blocks` only through an `AcknowledgeSafety` that names it; (d) a lease
  ends only through `ReleaseLease` by its own session (or the purge after deletion).
- **CTI**: none: P is inductive, because the lease is a single slot that `AcquireLease` fills only when empty, and the
  guards of the other commands are (b)–(d).
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: no lease, no blocks.
  - *Consecution (O2)*: `AcquireLease` requires `lease = ⊥` (a) and the conditions of (b). `ReleaseLease` requires the
    matching session id (d). `SetSafetyBlock` only adds. `AcknowledgeSafety` removes only the named cause (c). Consent
    commands touch neither the lease nor the blocks.
  - *Implication (O3)*: J = P. Two devices starting at once are two transactions on the same gate row; the exclusive lock
    serializes them (A2), so the aggregate sees them in sequence and the second is refused.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `FAM-I3/pt-init`; `FAM-I3/pt-step` (gates with and without leases and blocks; any command, including
    acknowledgements of unknown causes); `FAM-I3/pt-trace`
  - *Mutants*: `FAM-I3/mu-1` `AcquireLease` without the `blocks = ∅` condition; `FAM-I3/mu-2` `ReleaseLease` without the
    session check; `FAM-I3/mu-3` `AcknowledgeSafety` clears all blocks
  - *Unit*: a second start refused while a lesson is paused; acknowledging one of two blocks still refuses a start
  - *Integration*: two concurrent start transactions against PostgreSQL produce one lease
  - *Golden*: GS-CONSENT-03, GS-SAFE-01, GS-RES-07
  - *Formal*: n/a

---

### FAM-P1 · Consent revocation cut-off

- **Kind**: process (`ChildGate`; every child-data writer: `001`'s repository, `002`'s consumer, `006`'s audio store,
  `008`'s enrollment and assessment writers, the purge)
- **Enforced by**: the share lock and check of every writer's transaction (A3); the exclusive lock of `RevokeConsent` and
  `RequestDeletion`; the revocation handler, which ends open lessons
- **P**: (a) no child-data row of child `c` is committed after the commit of `c`'s revocation or deletion, except the
  closing of the lessons open at that moment (`EndSession(ConsentRevoked)` and its `SessionClosed`, the lease release) and
  the purge; (b) every lesson of `c` open at the revocation is closed.
- **CTI**: a writer that obtains a gate token once and uses it in later transactions (for example `002`'s consumer
  checking the gate once per batch). In a state where the token was obtained before the revocation, P holds; the
  revocation commits, and the writer commits evidence in a later transaction with the stale token, violating (a).
- **S**: **S1** every child-data write runs in a transaction that obtained a `GateToken` itself, with `Granted`, the
  required scope and, for lesson writes, `epoch = epochAtStart` (A3); **S2** a token is bound to its transaction and
  invalid after it; **S3** revocation and deletion raise the epoch and take the gate's exclusive lock (FAM-I1); **S4** the
  exempt closing commands are the ones the revocation handler issues for the lessons it found open, and they write
  nothing but the closing.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: no writes.
  - *Consecution (O2)*: let `V` be the revocation transaction and `W` a writer's transaction for the same child. `W`
    holds the share lock from its check to its commit (S1, S2). If `W` locks first, `V` waits for `W` to end, so `W`
    commits before `V` (a). If `V` locks first, `W`'s share lock waits for `V`, and after `V` commits, `W` reads the
    updated row (A2), sees `Revoked` or `Deleted` (or a new epoch) and aborts (a). The revocation handler's closing
    commands are exempt by S4 and write only the closing (a), and it issues one for every open lesson (b). *Crash*: an
    uncommitted `W` writes nothing; the handler's outbox entry is redelivered until each open lesson is closed.
  - *Implication (O3)*: J ⇒ P (a); (b) is the liveness below.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash case.
- **Liveness**: (b) under weak fairness of the outbox relay, every lesson open at the revocation receives
  `EndSession(ConsentRevoked)`; a lesson whose turn graph tries to commit first is refused by its gate check and ends.
- **Evidence**:
  - *Property*: `FAM-P1/pt-init`; `FAM-P1/pt-step` (abstract states: gate status and epoch, writers with tokens, open
    lessons; any write, revoke, delete, crash); `FAM-P1/pt-trace` (random interleavings of writers of all contexts with
    revocations and deletions; after each step, no write is ordered after a revocation unless exempt)
  - *Mutants*: `FAM-P1/mu-1` a writer reuses its token across transactions; `FAM-P1/mu-2` the epoch comparison dropped from
    `check_for_commit`; `FAM-P1/mu-3` `RevokeConsent` takes a share lock instead of an exclusive one
  - *Unit*: `check_for_commit` refuses after a revoke and re-grant (epoch moved)
  - *Integration*: concurrent transactions against PostgreSQL: a revocation racing a lesson commit, an evidence write and an
    audio write; the commit order always satisfies (a); the purge job leaves no row of a deleted child in any schema
  - *Golden*: GS-CONSENT-01
  - *Formal*: SHOULD: `formal/family/ConsentCutoff.tla` (locks as a mutex model, Apalache inductiveness)
