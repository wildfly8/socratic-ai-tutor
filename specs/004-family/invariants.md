# Invariants: Family and consent

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-02 (FAM-2026-12-02 b: the class extension of FAM-I1, FAM-I2, FAM-I3, FAM-P1 and FAM-P2 built, its evidence and its 13 curated mutants written and killed, mutants `FAM-I3/mu-5`, `FAM-P1/mu-4` and `mu-5` worded as built; FAM-2026-12-02: the class extension of FAM-I1, FAM-I2, FAM-I3, FAM-P1 and FAM-P2; before: FAM-2026-11-28: built; FAM-I2 strengthened, clarifications in FAM-I1, FAM-I3, FAM-P1 and FAM-P2)

## The model

**`ChildGate`** (one per child): `consent ∈ {None, Granted, Revoked, Deleted}`; `scopes ⊆ {core, audio, research,
vision}`; `vpcRef` (the verification record: a COPPA verifiable parental consent in the US, a legal representative's
consent confirmed under PIPA Article 22-2 in Korea); `disclosure` (the set of processor-registry entry hashes the guardian
was shown and accepted, FAM-D11); `epoch ∈ ℕ` (0 at creation); `blocks` (a set of cause event ids); `lease` (⊥ or `{sessionId, day, reserved}`);
`used: day → seconds`; `dayLimit: day → seconds` (captured at the day's first ledger entry); `limitSetting` (applies from
the next local day); `log` (the gate's events).

Commands:
- `GrantConsent(scopes, vpcRef, disclosure)`: guard `consent ∈ {None, Revoked}`, `core ∈ scopes`, `vpcRef` verified,
  `disclosure` covers every entry the `core` scope needs; `consent := Granted`, `epoch + 1`.
- `UpdateConsent(scopes, disclosure)` (a scope change or a re-consent to a changed disclosure): guard `Granted`, `core ∈
  scopes`; `epoch + 1`.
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
`Granted ∧ core ∈ scopes ∧ lease.sessionId = sessionId ∧ epoch = epochAtStart`. A `GateToken` carries the gate's
`consent`, `scopes`, `disclosure` and `epoch` as read in its transaction; `token.permits(entry, purpose)` holds iff
`consent = Granted`, the purpose's scope is in `scopes` and `hash(entry) ∈ disclosure`.

**FAM-2026-12-02 additions (built, FAM-2026-12-02 b; every statement below is a refinement that adds conjuncts and steps, none weakens one)**:
`scopes ⊆ {core, audio, research, vision, group_session}` (FAM-D27). `lease` is `⊥` or `{kind ∈ {lesson, class}, sessionId, day,
reserved}`; for `kind = class`, `sessionId` is the class session's id (FAM-D28). Each ledger entry is `(day, limit, used, classLimit,
classUsed)`; `limitSetting` gains a sibling `classLimitSetting`; `classRemaining(day) = classLimit(day) − classUsed(day) −
(lease.reserved if lease.kind = class ∧ lease.day = day else 0)`, with `classLimit(day) := classLimitSetting` when not yet captured
(and `remaining(day)` counts a reservation only of `kind = lesson`). Commands:
- `AcquireLease(kind = class, classSessionId, requested, day)`: guard `Granted ∧ core ∈ scopes ∧ group_session ∈ scopes ∧ blocks = ∅ ∧
  lease = ⊥ ∧ classRemaining(day) ≥ 180 s`; captures `classLimit(day)` if absent; `lease := {class, classSessionId, day,
  min(requested, classRemaining(day))}`; records `epochAtStart` as for a lesson.
- `ReleaseLease(sessionId, usedS)`: unchanged guard; charges `min(usedS, lease.reserved)` to `used` or to `classUsed` by `lease.kind`.
- `SetClassLimit(s, day)`: as `SetDailyLimit` for `classLimitSetting`, capturing `day`'s class limit first.
- the read `check_for_class(classSessionId, epochAtJoin)` (share lock): succeeds iff `Granted ∧ core ∈ scopes ∧ group_session ∈ scopes ∧
  lease.kind = class ∧ lease.sessionId = classSessionId ∧ epoch = epochAtJoin`, and yields a `GateToken` (FAM-D29);
  `permits(entry, purpose)` maps the class purposes (`class-transport`, `class-speech`, `class-diarization`, `class-model`) to the scope
  `group_session` (FAM-D32). `permits_all(entry, purpose, tokens)` holds iff `tokens` is non-empty and every token permits.
`RevokeConsent` and `RequestDeletion` already clear `scopes`, so `group_session` leaves with them; `UpdateConsent(scopes, …)` sets
`scopes` to exactly its argument.

**As built (FAM-2026-12-02 b), refinements that leave every P unchanged**: `scopes` may hold `group_session` (`GROUP_SESSION`); `Lease` and the lease events carry a `kind` (`LeaseKind`); a `LedgerDay` is
`(day, limit_s, used_s, class_limit_s, class_used_s)` and each limit is `None` until its pair is first used or its setting first changed, so S1 and S1' are stated per pair (an
entry created by a class has no lesson limit, and `SetDailyLimit` captures the lesson limit of a day that only a class made); `AcquireLease` takes the `kind` and answers
`group-scope-missing` and `no-class-minutes-left` for a class; `check_for_commit` refuses a lease that is not a lesson's and `check_for_class(gate, classSessionId, epochAtJoin)`
one that is not a class's (`not-lease-holder`); `GateService.class_tokens` takes the tokens of every child a class row names in ascending child id order in one transaction,
moving it through each child's scope (forced row-level security shows one child at a time) and stopping at the first refusal, and `holder_tokens` does the same for the holders
of a room segment (`006-voice` VOX-I3); `ProcessorGuard.call_all` sends a class track only for a class purpose and only if `permits_all` holds; an operator's or a class's scope is
refused by `Database.begin` and by every command that takes a guardian's scope (FAM-D31).

**Processor registry** (built by `009-platform`, semantics owned here): immutable entries `{processor, legal entity,
country or region, endpoint, purpose, data categories}`, each identified by the hash of its content; a change is a new
entry. Outbound adapters (the model gateway, speech adapters, the vision adapter, notification adapters, partner benchmark
harnesses) are each configured with exactly one entry.

**As built (FAM-2026-11-28), refinements that leave every P unchanged** (the one strengthening, S1 of FAM-I2, is stated in
its entry): the aggregate is the pure `decide(gate, command) → events | Rejection`, `evolve(gate, event)` and `handle` of
`family/domain/child_gate.py`; the state keeps its own `log` (the history variable (c) of FAM-I1 is stated over) and
`state = fold(evolve, ChildGate.new(child), log)`. `ReleaseLease`'s guard is only the session match, so a lesson that a
revocation or a deletion found open can still close. After `Deleted` the consent commands, `AcquireLease`, `SetSafetyBlock`
and `SetDailyLimit` are refused, and `PurgeGate` (guard `Deleted`) clears the lease, the blocks, the ledger and the limit
setting and keeps the tombstone (the consent status, the epoch and the log). `RevokeConsent` and `RequestDeletion` also clear
`scopes`, `disclosure` and `vpcRef`, so that a token read afterwards carries nothing a consumer could mistake for consent.
`SetSafetyBlock` of a cause that is already blocked is accepted and changes nothing. `AcknowledgeSafety` and `SetDailyLimit`
carry the guardian's `GuardianScope`, which is what "a guardian of this child" means in their guards. `SetDailyLimit(s, day)`
also captures `day`'s own limit before the setting changes, so that a change made before the day's first lesson applies from
the next local day, as FR-FAM-5 says (the model above applied it the same day). `AcquireLease` records the consent epoch it
started under in the event and on the lease (`epochAtStart`); `check_for_commit(sessionId, consentEpochAtStart)` compares
it with the gate's epoch. The ledger is one entry `(day, limit, used)` per day, and the lease's day always has its entry
(S1 of FAM-I2). The local day is the calendar day at UTC+09:00 (the pilot is Korea only, FAM-Q2). The gate token is
`GateToken(consent_granted, scopes, consent_epoch, disclosure, child_id, tx, consent_status)`, bound to the transaction that read it
(`refusal(tx=…)` refuses a token that is unbound, ended or another transaction's); `permits(entry, purpose)` maps the purpose to
the scope it needs (`lesson` and `guardian-notice` need `core`, `audio-review` needs `audio`, `research` and `vision` their own)
and refuses a purpose it does not know. The row locks of A2 are `adapters/locks.py` for the in-memory reference implementation (`adapters/memory.py`; a waiting
`FOR UPDATE` goes ahead of later `FOR SHARE` requests, as PostgreSQL's queue does) and the server's own in `adapters/pg_family.py`
(`SELECT … FOR SHARE` to read, `FOR UPDATE` before the `UPDATE`, `NOWAIT` for a transaction that will not wait), which passes
the same integration tests, a differential property test against the reference, and `tests/integration/family/test_postgres_schema.py`
(A2 itself against the server: a share lock blocks an update lock, and a share lock taken after a committed update reads the
updated row). Under forced row-level security (FAM-D18) a `FOR SHARE` or a `FOR UPDATE` on the gate needs the UPDATE privilege and passes
the UPDATE policy as well as the SELECT policy, so it locks the row of the scope's own child and no other: a lock asked for on a sibling's
gate is taken on no row and the gate service answers `unknown-child` (`tests/integration/family/test_postgres_rls.py`, the lock probe, and
`test_rls_services.py`). The revocation handler ends every lesson whose lease records an older epoch than the change that it is
handling: a revocation, a deletion, and also an update, which a lesson that started before it cannot write under (FAM-P1).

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
  number of consent events in `log`; (d) every accepted `AcquireLease` happened in a state with `Granted ∧ core ∈ scopes`;
  **(e)** (FAM-2026-12-02) `group_session ∈ scopes ⇒ Granted ∧ core ∈ scopes`, and `group_session` enters `scopes` only through a
  `GrantConsent` or `UpdateConsent` whose argument names it: the scope set after a consent command equals the argument, so it is
  never implied by `core`, by a default or by another scope; **(f)** every accepted `AcquireLease(kind = class)` happened in a state
  with `Granted ∧ core ∈ scopes ∧ group_session ∈ scopes`.
- **CTI**: none: P is inductive, because each consent command's guard and effect preserve (a)–(c) and (e) on their own, and
  `AcquireLease`'s guard is (d) and (f).
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: `None`, empty scopes, `epoch = 0`, empty log.
  - *Consecution (O2)*: each consent command appears in the transition list of (a), requires `core` and a verified
    `vpcRef` when it yields `Granted` (b), and raises `epoch` by one with one log entry (c); after `Deleted` every
    consent command is refused (what is left is the purge, the closing of a lesson that was open, and acknowledgements).
    Lease, ledger and block commands change no consent field; `AcquireLease` requires `Granted ∧ core` (d), and for a class lease also
    `group_session` (f). (e): a command that yields `Granted` takes `scopes := argument` with `core` required (b), so `group_session`
    is in `scopes` only if the argument had it; `RevokeConsent` and `RequestDeletion` clear `scopes`, which satisfies the implication
    vacuously; a scope removal (`UpdateConsent` without it) raises the epoch (c), which is what removes the child from a running class
    (FAM-P1).
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `FAM-I1/pt-init`; `FAM-I1/pt-step` (gates in every consent state with random scopes and epochs consistent
    with their logs; any command); `FAM-I1/pt-trace`
  - *Mutants*: `FAM-I1/mu-1` `GrantConsent` accepted from `Deleted`; `FAM-I1/mu-2` `UpdateConsent` does not raise the epoch;
    `FAM-I1/mu-3` `GrantConsent` without the `core` check; `FAM-I1/mu-4` (FAM-2026-12-02) a grant of `core` that adds
    `group_session` by default (the scope implied); `FAM-I1/mu-5` `UpdateConsent` keeps the old scopes in union with its argument
    (a removed `group_session` stays); `FAM-I1/mu-6` `AcquireLease(kind = class)` without the `group_session` check (patches written, FAM-2026-12-02 b; each is
    killed by the property suite `tests/property/family/test_consent.py` and by the unit and integration tests)
  - *Unit*: re-consent after revocation raises the epoch twice in total; deletion is final; a grant of `core` alone yields no
    `group_session`; removing `group_session` by an update raises the epoch and refuses the class lease
  - *Integration*: the verification adapter's verified result is required (provider stub) against PostgreSQL (tests/integration/family, on the in-memory reference implementation and on a throwaway PostgreSQL 16 through `tests/pg.py`); a grant of `core` alone is no class consent through the consent flow, and the stored scopes are exactly the guardian's choice (`tests/integration/family/test_class_gate.py`)
  - *Golden*: GS-CONSENT-01, GS-GRP-06
  - *Formal*: n/a

### FAM-I2 · Daily minutes ledger

- **Kind**: aggregate (`ChildGate`)
- **Enforced by**: `AcquireLease` (reserve within the remaining minutes), `ReleaseLease` (clamp to the reservation),
  `SetDailyLimit` (future days only)
- **P**: for every day `d`, `used(d) + (lease.reserved if lease.day = d else 0) ≤ dayLimit(d)`; **and** (FAM-2026-12-02) for every
  day `d`, `classUsed(d) + (lease.reserved if lease.kind = class ∧ lease.day = d else 0) ≤ classLimit(d)`, where the first sum counts
  a reservation only of `kind = lesson` (a class never charges a lesson's minutes, nor the reverse).
- **CTI**: a lease on a day whose limit was never captured (found on 2026-11-28 by a Hypothesis search over states that satisfy
  P alone, and kept as a unit test). With `limitSetting = 1200`, no ledger entry for day `d` and `lease = {d, reserved 601}`, P
  holds, because `dayLimit(d)` reads `limitSetting` and `601 ≤ 1200`; `SetDailyLimit(600)` (for any day) changes `limitSetting`,
  so `dayLimit(d) = 600` and `601 > 600` violates P. The first version of this entry said P was inductive; it is not, because a
  state may hold a reservation or used time on a day that has no captured limit. The strengthening below is what the `pt-step`
  generators draw (`j2_gates`, `j2_boundary_gates`, `startable_gates`), and no state that violates it.
- **S**: **S1** every day that has used time or a reservation has its limit captured: the ledger has an entry `(d, limit,
  used)` for every day with `used(d) > 0` and for the lease's day, and only `AcquireLease` and `SetDailyLimit` create entries;
  **S1′** (FAM-2026-12-02) the same for the class pair: every day with `classUsed(d) > 0` and the day of a class lease has its
  `classLimit` captured, and only `AcquireLease(kind = class)` and `SetClassLimit` create it. The CTI above applies to the class pair
  unchanged (a class lease on an uncaptured day, then `SetClassLimit`), which is why S1′ joins J.
- **J**: P ∧ S1 ∧ S1′
- **Proof**:
  - *Init (O1)*: no ledger entries, no lease: P, S1 and S1′ hold.
  - *Consecution (O2)*: `AcquireLease` requires `lease = ⊥`, so `remaining(d) = dayLimit(d) − used(d)` and the reservation
    is at most that; it creates the entry of its day (capturing `limitSetting`) before the lease names it (S1).
    `ReleaseLease` adds `min(usedS, reserved)` to the entry of `lease.day` and removes the reservation, so the sum does not
    grow and S1 loses its lease. `SetDailyLimit(s, day)` captures `day`'s entry first (S1) and then changes only
    `limitSetting`, which no entry reads, so no captured limit changes. `PurgeGate` empties ledger and lease. Other commands
    touch neither. *Class pair (FAM-2026-12-02)*: the lease is the one slot, so at most one of the two reservations exists
    and the other pair is unchanged; `AcquireLease(kind = class)` reserves at most `classRemaining(d)` after capturing `classLimit(d)`
    (S1′), `ReleaseLease` adds `min(usedS, reserved)` to `classUsed` of `lease.day` by `lease.kind`, `SetClassLimit(s, day)` captures
    `day`'s class limit first and changes only `classLimitSetting`: the proof is the lesson pair's, with the pair selected by `kind`.
  - *Implication (O3)*: J ⇒ P. The child's real active time can exceed the ledger by the closing utterance at most, because
    the lesson's budget is the reservation and `001` TUT-I9 stops teaching when it is spent.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `FAM-I2/pt-init`; `FAM-I2/pt-step` (ledgers near the limit, open leases, overrunning releases, starts on the
    edge of three minutes: `tests/property/family/test_ledger.py`); `FAM-I2/pt-trace` (days, lessons and limit changes against
    a ghost ledger)
  - *Mutants*: `FAM-I2/mu-1` the release adds `usedS` unclamped; `FAM-I2/mu-2` `SetDailyLimit` rewrites today's captured
    limit; `FAM-I2/mu-3` the reservation not capped at `remaining`; `FAM-I2/mu-4` (FAM-2026-12-02) a class lease charged to the lesson
    pair (a 45-minute class exhausts the lesson limit); `FAM-I2/mu-5` `SetClassLimit` rewrites today's captured class limit (patches
    written, FAM-2026-12-02 b; killed by `tests/property/family/test_ledger.py`)
  - *Unit*: 15 of 20 minutes used gives a 5-minute budget; 2 minutes left refuses the start; a class lease reserves from the class
    pair and leaves the lesson pair untouched; 2 class minutes left refuse a class lease
  - *Integration*: a lesson spanning midnight charges the day it started on (tests/integration/family, on the in-memory reference implementation and on a throwaway PostgreSQL 16 through `tests/pg.py`)
  - *Golden*: GS-CONSENT-02
  - *Formal*: n/a

### FAM-I3 · Start gate, single lease, safety blocks

- **Kind**: aggregate (`ChildGate`)
- **Enforced by**: the guards of `AcquireLease`, `ReleaseLease`, `AcknowledgeSafety`
- **P**: (a) at most one lease exists (of either kind: a child is never in a lesson and a class at once, FAM-2026-12-02); (b) every
  accepted `AcquireLease` happened with `Granted ∧ core ∈ scopes ∧ blocks = ∅ ∧ remaining ≥ 180 s` (for `kind = class`: also
  `group_session ∈ scopes` and `classRemaining ≥ 180 s`); (c) a cause leaves `blocks` only through an `AcknowledgeSafety` that names it (or the purge after deletion);
  (d) a lease ends only through `ReleaseLease` by its own session (or the purge after deletion).
- **CTI**: none: P is inductive, because the lease is a single slot that `AcquireLease` fills only when empty, and the
  guards of the other commands are (b)–(d).
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: no lease, no blocks.
  - *Consecution (O2)*: `AcquireLease` requires `lease = ⊥` (a) and the conditions of (b). `ReleaseLease` requires the
    matching session id (d). `SetSafetyBlock` only adds. `AcknowledgeSafety` removes only the named cause (c). `PurgeGate`,
    which needs `Deleted`, clears both (the purge exception of (c) and (d)). Consent commands touch neither the lease nor
    the blocks.
  - *Implication (O3)*: J = P. Two devices starting at once are two transactions on the same gate row; the exclusive lock
    serializes them (A2), so the aggregate sees them in sequence and the second is refused.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `FAM-I3/pt-init`; `FAM-I3/pt-step` (gates with and without leases and blocks; any command, including
    acknowledgements of unknown causes); `FAM-I3/pt-trace`
  - *Mutants*: `FAM-I3/mu-1` `AcquireLease` without the `blocks = ∅` condition; `FAM-I3/mu-2` `ReleaseLease` without the
    session check; `FAM-I3/mu-3` `AcknowledgeSafety` clears all blocks; `FAM-I3/mu-4` (FAM-2026-12-02) a class lease granted while a lesson lease is
    held (the slot checked per kind); `FAM-I3/mu-5` a teacher's operator scope accepted by `AcknowledgeSafety` (as built: the guard that `AcknowledgeSafety` takes a guardian's scope is dropped; patches written and killed by `tests/property/family/test_start_gate.py`)
  - *Unit*: a second start refused while a lesson is paused; acknowledging one of two blocks still refuses a start; a class lease
    refused while a lesson is open and a lesson refused while a class lease is held; an operator scope cannot acknowledge a block
  - *Integration*: two concurrent start transactions against PostgreSQL produce one lease (tests/integration/family, on the in-memory reference implementation and on a throwaway PostgreSQL 16 through `tests/pg.py`)
  - *Golden*: GS-CONSENT-03, GS-SAFE-01, GS-RES-07, GS-GRP-05
  - *Formal*: n/a

---

### FAM-P1 · Consent revocation cut-off

- **Kind**: process (`ChildGate`; every child-data writer: `001`'s repository, `002`'s consumer, `006`'s audio store,
  `008`'s enrollment and assessment writers, `011`'s class store (FAM-2026-12-02), the purge)
- **Enforced by**: the share lock and check of every writer's transaction (A3); the exclusive lock of `RevokeConsent` and
  `RequestDeletion`; the revocation handler, which ends open lessons
- **P**: (a) no child-data row of child `c` is committed after the commit of `c`'s revocation or deletion, except the
  closing of the lessons open at that moment (`EndSession(ConsentRevoked)` and its `SessionClosed`, the lease release) and
  the purge; (b) every lesson of `c` open at the revocation is closed. **Class extension (FAM-2026-12-02)**: (a′) no row of the class
  store that names `c` is committed after the commit of `c`'s revocation, deletion or removal of `group_session`, except the removal
  of `c` from the class and its lease release; (b′) every class `c` is in at that moment removes `c` (the class itself goes on).
- **CTI**: a writer that obtains a gate token once and uses it in later transactions (for example `002`'s consumer
  checking the gate once per batch). In a state where the token was obtained before the revocation, P holds; the
  revocation commits, and the writer commits evidence in a later transaction with the stale token, violating (a).
- **S**: **S1** every child-data write runs in a transaction that obtained a `GateToken` itself, with `Granted`, the
  required scope and, for lesson writes, `epoch = epochAtStart` (A3); for a class-store row that names a child, the token is
  `check_for_class` for that child, `epoch = epochAtJoin`, and a row naming several children is written under the tokens of all
  of them, the share locks taken in ascending `ChildId` order (no deadlock between two such writers or with a revocation, which takes
  one exclusive lock); **S2** a token is bound to its transaction and
  invalid after it; **S3** revocation and deletion raise the epoch and take the gate's exclusive lock (FAM-I1); **S4** the
  exempt closing commands are the ones the revocation handler issues for the lessons it found open, and `ClassParticipation.remove`
  for the classes it found the child in, and they write nothing but the closing (for the class: the removal event and the lease
  release, naming only the child removed).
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
  `EndSession(ConsentRevoked)`; a lesson whose turn graph tries to commit first is refused by its gate check and ends. As
  built, the handler ends the lesson whose lease records an older consent epoch than the message's (a lesson that started
  after the change is left alone, so a stale redelivery cannot end a newer lesson), for a revocation, a deletion and an
  update alike; `FAM-P1/pt-trace` checks, once everything in flight has ended and the relay has run dry, that no lesson of a
  consent that ended is open.
- **Evidence**:
  - *Property*: `FAM-P1/pt-init`; `FAM-P1/pt-step` (abstract states: gate status and epoch, writers with tokens, open
    lessons; any write, revoke, delete, crash); `FAM-P1/pt-trace` (random interleavings of writers of all contexts with
    revocations and deletions; after each step, no write is ordered after a revocation unless exempt)
  - *Mutants*: `FAM-P1/mu-1` a writer reuses its token across transactions (as built: the token's binding to its transaction
    is not checked, so a token of an ended transaction is accepted); `FAM-P1/mu-2` the epoch comparison dropped from
    `check_for_commit`; `FAM-P1/mu-3` `RevokeConsent` takes a share lock instead of an exclusive one (as built: the gate
    service reads the row under `FOR SHARE` for that command, which the row write refuses and the race tests catch); `FAM-P1/mu-4` (FAM-2026-12-02) `011` checks the class gate once per class and not per write (as built: `class_tokens` reuses a child's token across
    transactions, so a stale token outlives a revocation); `FAM-P1/mu-5` the removal of a child after revocation ends the whole class (as built: the revocation handler treats a class
    lease as a lesson and ends the class's session through the lesson closer; the class world's closer raises when a class is ended); `FAM-P1/mu-6` a row naming two children
    written under the first child's token only (as built: `class_tokens` stops after the first child); patches written, FAM-2026-12-02 b, each killed by `tests/property/family/test_class_cutoff.py`
  - *Unit*: `check_for_commit` refuses after a revoke and re-grant (epoch moved); `check_for_class` refuses after `group_session` is removed (FAM-2026-12-02)
  - *Integration*: concurrent transactions against PostgreSQL: a revocation racing a lesson commit, an evidence write and an
    audio write; the commit order always satisfies (a); a `group_session` removal racing a class-store write for that child (the other children's writes unaffected; FAM-2026-12-02: `test_class_gate.py`, with writers that name one or two children, on memory and PostgreSQL, and several children's gates locked in one transaction under each child's own scope); the purge job leaves no row of a deleted child in any schema (tests/integration/family, on the in-memory reference implementation and on a throwaway PostgreSQL 16 through `tests/pg.py`)
  - *Golden*: GS-CONSENT-01, GS-GRP-06
  - *Formal*: SHOULD: `formal/family/ConsentCutoff.tla` (locks as a mutex model, Apalache inductiveness)

### FAM-P2 · Child data reaches only the processors the guardian was shown

- **Kind**: process (`ChildGate`; the processor registry; every outbound adapter that sends a child's data out of the
  service: the model gateway, the speech adapters, the vision adapter, the notification adapters, partner benchmark
  harnesses)
- **Enforced by**: `GateToken.permits(entry, purpose)` checked by each outbound adapter in the request's own transaction
  before sending; immutable, content-addressed registry entries; re-consent (`UpdateConsent`) for any changed disclosure;
  the adapters' startup check of their endpoint against their entry (FAM-D11)
- **P**: every transfer of a child's data to an external processor is made under a token whose consent was `Granted` at
  the transfer, whose scopes include the scope the purpose needs, and whose disclosure contains the exact registry entry
  of that processor (processor, legal entity, country or region, endpoint, purpose, data categories): no child's data goes
  to a processor, a country or a purpose the guardian was not shown and did not accept (PIPA Article 28-8 transfers abroad
  included). **Class extension (FAM-2026-12-02)**: a track of a class that may carry the voice of several children is a transfer of
  each of those children's data, so it is sent only under a token of every child it may carry, each permitting the entry and the
  class purpose (`class-transport`, `class-speech`, `class-diarization`, `class-model`, scope `group_session`); a track that may carry the voice
  of a person with no consent record is not sent.
- **CTI**: registry entries editable in place: an entry (speech vendor X, United States, recognition) that guardians
  accepted is edited to (vendor X, another country) when the vendor moves its processing. Before the edit P holds (every
  transfer matched an accepted entry); after it the next transfer goes to a country no guardian accepted, while the
  adapter still finds "its" entry in the disclosure, violating P.
- **S**: **S1** registry entries are immutable and identified by the hash of their content; a change is a new entry
  (registry rows are written only by reviewed platform migrations); **S2** `disclosure` is the set of entry hashes the
  guardian accepted, and changing it is a consent event (`UpdateConsent`, epoch + 1, FAM-I1 (c)); **S3** each outbound
  adapter is constructed with exactly one entry and has no method that sends child data without a token, and it calls
  `permits` with a token obtained in the same transaction or request (enforced by a static scan, not by an import contract: import-linter sees imports and not parameters; child-data types are
  accepted only by adapter methods that take a `GateToken`); **S4** tokens are not reused across transactions (FAM-P1 S2); **S5** at
  startup each adapter compares its configured endpoint and region with its entry, and a mismatch stops the process; **S6**
  (FAM-2026-12-02) an adapter of a class purpose is called with the set of tokens of the children the track may carry (the room
  device's roster assignment, confirmed by the teacher and kept by `011`/`006`), and sends only if `permits_all(entry, purpose, tokens)`;
  a track whose possible speakers include a person with no consent record, or for which no assignment exists, is not sent
  (FAM-D30, FAM-D32). Residual risk, stated and not hidden: a guest who is not on the assignment cannot be known to the system, so the
  assignment's confirmation by the teacher is the control, and counsel's view of it is FAM-Q13.
  *CTI for the class extension*: a mixed track of a shared tablet, sent under the token of the device's owner (a household's track
  taken for one child's), with a sibling's voice on it. Before the send, P holds (every transfer matched a token); the send carries
  the sibling's data under a consent that is not theirs, violating P. The strengthening is S6.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5 ∧ S6
- **Proof**:
  - *Init (O1)*: no transfer.
  - *Consecution (O2)*: *transfer by adapter `a`*: by S3 it happens only after `permits(entry(a), purpose)` held on a
    token from this transaction (S4), so the consent was `Granted`, the scope present and `hash(entry(a)) ∈ disclosure`;
    by S1 that hash names exactly the content the guardian accepted, and by S5 the adapter really sends to that entry's
    endpoint and region, so the transfer matches P. *Registry change*: creates a new entry (S1); an adapter reconfigured
    with it finds its hash in no existing disclosure and refuses until the guardian re-consents (S2). *Re-consent,
    revocation, scope removal*: change the gate under its exclusive lock; tokens obtained afterwards carry the new values
    (A2, FAM-P1). *Class track (S6)*: the adapter holds a token for every possible speaker, so a transfer matches P for each of
    them; a speaker added to the assignment mid-class is a new set, checked afresh; a revocation of one child raises that child's
    epoch, the next call finds that token refused (S4) and the track is no longer sent (`011` re-plans the room). *Crash*: an interrupted
    transfer is retried with a new token and re-checked. Lease, ledger and block
    commands change none of the values `permits` reads.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: the disclosure is part of the gate's consent log; replay by FAM-I1's standard
    argument; registry entries are never upcast in place (S1).
- **Evidence**:
  - *Property*: `FAM-P2/pt-init`; `FAM-P2/pt-step` (states: registry entries, gates with disclosures, adapters with entries
    and tokens; any transfer, registry change, re-consent, revocation, crash); `FAM-P2/pt-trace` (random interleavings with
    vendor region changes and scope removals; a recording fake processor checks that every transfer it receives was
    permitted when it was made)
  - *Mutants*: `FAM-P2/mu-1` the adapter checks the processor's name, not the entry hash (an in-place region change
    passes; as built: an entry's identity covers its processor's name only); `FAM-P2/mu-2` a token cached across a re-consent
    (as built: the gate service reuses the gate row it read in an earlier transaction); `FAM-P2/mu-3` a new adapter (the
    vision benchmark harness) sends child data without a token (as built: the adapters' guard skips the check for the
    `vision` purpose); `FAM-P2/mu-4` the startup endpoint check skipped; `FAM-P2/mu-5` (FAM-2026-12-02) `permits_all` checks only the first
    token (the device owner's); `FAM-P2/mu-6` `permits_all` of an empty set holds; `FAM-P2/mu-7` a class purpose mapped to `core`
    instead of `group_session` (patches written, FAM-2026-12-02 b; killed by `tests/property/family/test_class_disclosure.py`)
  - *Unit*: `permits` refuses an entry outside the disclosure and a purpose outside the scopes; a consent without the
    `vision` scope refuses the vision adapter; a class purpose needs `group_session` and `permits_all` of an empty set or with one
    refusing token is false (FAM-2026-12-02)
  - *Integration*: against PostgreSQL: consents with disclosure v1 and a registry entry v2 for the same vendor in another
    region: transfers refused until re-consent; the model gateway in record mode with a recording fake processor; a shared-tablet track with two roster children, one without `group_session`, sent to a recording fake processor under `class-speech`: nothing arrives (FAM-2026-12-02); the
    static scan (an AST test of every context's adapters) that child-data types reach adapters only with a token (tests/integration/family, on the in-memory reference implementation and on a throwaway PostgreSQL 16 through `tests/pg.py`)
  - *Golden*: GS-CONSENT-04, GS-GRP-09
  - *Formal*: n/a
