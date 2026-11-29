# Plan: Family and consent

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-28 (FAM-2026-11-28: built over in-memory storage)

## Decisions in force

Domain decisions FAM-D1 to FAM-D8 and FAM-D11 to FAM-D16 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| FAM-D9 | `family.contracts.ChildGate` is the only way to obtain a `GateToken`; repositories of every context take a `GateToken` argument, valid only in the transaction that produced it (a token carries the transaction id and is checked) | A3 and S1–S2 of FAM-P1 made structural; an import contract keeps raw SQL on child-data tables inside repositories |
| FAM-D10 | The purge job runs schema by schema from a deletion manifest each context registers (`001` events and checkpoints, `002`, `005` per legal advice, `006` audio, `008`), and records completion per schema; each manifest deletes as the platform's `arkacademy_purge` role, and the job's own bookkeeping and this context's rows are written in the scope of the deleted child (amended FAM-2026-11-29: not as the owner role, FAM-D18) | FR-FAM-7 and SC-FAM-2 auditable; the application role cannot delete event rows (`001` A1); the owner is held to row-level security too |
| FAM-D17 | The storage is a set of ports (`GateRows`, `HouseholdRows`, `Outbox`, `ConsentRecords`, `PurgeJobs`, `EntitlementRows`, `ReconsentRequests` and a `Database` that begins transactions), and the reference implementation is in memory: a transaction buffers its writes and applies them together at commit, reads see committed rows and their own writes, and row locks follow PostgreSQL's (`FOR SHARE` shared, `FOR UPDATE` exclusive, held to the end of the transaction, a waiting exclusive request ahead of later shared ones). The PostgreSQL adapter (`adapters/pg_family.py`) passes the same tests: `GateRows.read_shared` is `SELECT … FOR SHARE`, `read_exclusive` is `FOR UPDATE`, `write` is the `UPDATE`, the commit order is the transaction commit order (as built, FAM-2026-11-28) | FAM-P1's proof rests on those lock semantics (A2); a reference that has them lets every test run without a server, and the same tests then check the SQL |

## How the code realises the spec

```text
src/arkacademy/family/
├── domain/        # child_gate.py (ChildGate: the model of invariants.md as decide, evolve, handle, check_for_commit, replay), household.py (Household, Guardian, ChildProfile)   [built]
├── application/   # gate_service.py (co-transactions, tokens, the one place a gate row changes), consent.py (offer, grant, update, revoke, delete), household_service.py (sign-up, children, ScopeIssuer, GuardianContacts), revocation.py (handler and outbox relay), reconsent.py, purge.py, safety_ack.py, entitlement.py, audit.py (SC-FAM-1), ports.py, refusal.py   [built]
├── adapters/      # locks.py, memory.py (the in-memory reference implementation of the storage ports), pg_family.py and codec.py (the PostgreSQL storage: a synchronous facade over asyncpg, the same ports), migrations/0001_family.sql (the tables and their forced row-level security), and `application/identity.py` holds the roles and scopes   [built]; verification.py (ACL: the pilot's signed-consent records from Ark Academy, later a Korean identity-verification provider, or a US VPC vendor; FAM-D5)   [not built]
└── contracts/     # gate.py (ChildGate, GateToken, GateGrant, GateRefusal, AudioGate, Tx), processors.py (ProcessorEntry, RegistryRow, ProcessorRegistry, purposes, ProcessorGuard), household.py (ScopeIssuer, GuardianContacts, Entitlement), events.py (family.consent, family.deletion, family.safety_ack, PurgeTarget)   [built]
web/               # parent portal: account, consent, child profile, limits, start and stop, safety acknowledgement, deletion   [not built]
tests/{unit,property,integration,contract}/family/, tests/fixtures/family/world.py (the in-memory world and the fakes), tests/mutants/FAM-*/
```

| FAM-D18 | Every transaction of this context runs as a database role and in a scope. The application's role (`arkacademy_app`) in the scope of one child (`LearnerScope`: `app.child_id`) for everything a child has: the gate with its ledger and log, the consent records, the entitlement, the re-consent request, the purge job and the child's own profile; in the scope of one guardian (`GuardianScope`: `app.guardian_id`) for the household: its row, its guardians, its children's profiles. A guardian acts on one child's gate and records in that child's scope (`GuardianScope.learner`), never in the household's, so a guardian's scope sees no gate row. The roles that work across children only read: `arkacademy_notifier` (households, guardians, children and the gate's consent status, for `contacts_for` and for the nightly re-consent scan's list of children), `arkacademy_purge` (the purge jobs that are due); every write of a nightly job or of the purge is made in the scope of the one child it concerns. A household's members are the guardians named on the household's own row (`households.guardian_ids`), written only by a member, so that no policy reads the table it protects. A transaction with no scope sees no child's row, an id that no child can have makes no scope, and a role outside the context's three is refused. Row-level security is enabled and forced on all of it by `migrations/0001_family.sql`, in the migration that makes the tables because the platform's lint runs after every migration (policies for the application's role only, so the schema owner reads no child's row either), and the outbox, which has no child column and which the platform's relay reads across children, has grants and no policy (FAM-Q8) (as built, FAM-2026-11-29) | PLT-P2 S2 and constitution principle I ask for a forced policy tied to the transaction's scope on every child-data table, and the platform's registry of roles (`domain/roles.py`) lets only its cross-child roles have an unscoped policy, and only to read or delete; the gate is read `FOR SHARE` and written `FOR UPDATE` by callers whose scope is the child's, so a lock on another child's row is taken on no row; PostgreSQL refuses a policy that reads its own table, and a membership that any guardian could write for themself would let a stranger into a household |

## Technical context

**Language/runtime**: Python 3.12; TypeScript (React) for the portal · **Storage**: PostgreSQL 16, schema `family` (asyncpg, Apache-2.0, already a dependency) ·
**Testing**: pytest, Hypothesis (gate state machine; multi-writer protocol model), concurrent-transaction integration
tests against PostgreSQL, mutmut (≥ 90 % on `family/domain`) · **Constraints**: no child personal data beyond FAM-D1;
guardian contact details are personal data of the guardian and never reach telemetry

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| FAM-I1 | `child_gate.py` consent commands | every consent state, scopes, epochs | `mu-1`…`mu-3` | verification stub required | — |
| FAM-I2 | `child_gate.py` lease commands | ledgers near the limit, overruns | `mu-1`…`mu-3` | midnight-spanning lesson | — |
| FAM-I3 | `child_gate.py` guards | leases and blocks in every combination | `mu-1`…`mu-3` | concurrent starts | — |
| FAM-P1 | `gate_service.py` tokens, all repositories | gate status, writers with tokens, open lessons | `mu-1`…`mu-3` | revocation races with three writers; purge completeness | SHOULD |
| FAM-P2 | `GateToken.permits`, every outbound adapter, the registry | registries, disclosures, adapters with entries and tokens | `mu-1`…`mu-4` | registry entry change versus old disclosures; recording fake processor; import contract | — |

## Constitution check

- [x] Consent before data under the family's jurisdiction (PIPA for the pilot), cut-off after revocation, minimization, transfers only to disclosed processors (FAM-P2), the AI notice (I)
- [x] Context created on the owner's request of 2026-11-27; the one transaction exception is a labelled decision (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] No model in this context (IV)
- [x] Leases make resume device-independent (V)
- [x] Golden scenarios GS-CONSENT, GS-SAFE-01, GS-RES-07 (VI)
- [x] No new modality (VII; the `vision` scope exists for the gate, unused in the pilot); guardian and child data out of telemetry (VIII); no new infrastructure (IX)
- [x] Disclosures state what is actually done with the data; no payment data held (X)

## As built and measurements (newest first)

- **2026-11-29** (FAM-2026-11-29), forced row-level security on the child-data tables (T047, FAM-D18): `adapters/migrations/0001_family.sql`
  (amended in place, it had been applied to no database but throwaway ones; enabled and forced on `households`, `guardians`, `children`, `child_gate`, `gate_ledger`, `gate_log`, `consent_records`,
  `entitlements`, `reconsent_requests`, `purge_jobs` and `purge_done`; 19 policies, each for a named role; grants to the platform's
  `arkacademy_app`, `arkacademy_purge` and `arkacademy_notifier`, and no role created, altered or granted to another);
  `application/identity.py` (the three roles, `learner_scope`, `sign_in_scope`); `Database.begin(lock_timeout_s, *, scope, role)`; the
  reads that had no transaction take one (`ConsentRecords.of_child`, `PurgeJobs.get` and `all`, `EntitlementRows.get`,
  `ReconsentRequests.get`; `ReconsentRequests.all` is gone), `HouseholdRows.has_child` and `remove_child`, `GateRows.consent_of`;
  `PgTx` takes `SET LOCAL ROLE` and then `set_config('app.child_id' or 'app.guardian_id', …, true)` from the scope object;
  `PgHouseholds.put` updates in place and deletes only what went; `PgStorage(dsn, owner_dsn=…)` (the application's login, no superuser;
  the owner's only to empty a test database). The platform migrator applies the migration with the lint and no exemption at all (a test with `exemptions={}`), and the
  ten entries of its known-gap list (`rls.py`) report `stale-exemption` when it has them: they can go. Tests: 554 in the family suite (unit 395,
  property 34, integration 113, contract 12), all passing, in about 55 s; the PostgreSQL variants of the integration suite now run as a
  login that is a member of the platform's roles and is neither a superuser nor `BYPASSRLS`. New: `tests/unit/family/test_identity.py` (25: the
  scope and the role of every transaction of every use case, which the in-memory database records),
  `tests/integration/family/test_postgres_rls.py` (18: seven probes of the schema (the lint, what each scope sees, what each may write,
  the lock modes of the gate, the grants by role, the cross-child roles, the owner under `FORCE`), the migration applied again and with
  no exemption, and twelve mutants of the migration, each caught by at least one probe) and `test_rls_services.py` (16: siblings, two
  households, a scope that claims a stranger's child, the notifier, the nightly scan and the purge, a login that may only be the
  application, a scope that is local to its transaction); two tests of the household repositories (a household put with fewer members;
  `remove_child`). Nine mutants of the PostgreSQL adapter made by hand (no `SET ROLE`, no scope, the scope's names swapped, a scope set for the
  session, a role that is not checked, `has_child` always true, `consent_of` always granted, a `put` that deletes nothing) are all caught by these tests; two of them
  first survived, and the probe of a transaction-local scope and the household test were written for them. Defects found by building (no invariant weakened): PostgreSQL refuses a policy that reads its own table, so a
  household's members are named on its row; the notifier's `contacts_for` read the whole gate (ledger and log) with `peek`, which only
  the real role showed (`GateRows.consent_of`); `PgHouseholds.put` deleted every guardian and child of the household and wrote them again,
  which removes what makes the household visible to its guardian; the re-consent scan was one transaction over every child and is one
  per child now (a run that stops half way keeps what it did); reads outside a transaction had no scope; `role=""` fell back to the
  default role; a test that leaked a connection hung the run, so `PgDatabase.close` cuts the pool after ten seconds. The first draft of the migration was written before its
  probes, not after a failing one: the twelve mutants are the failing runs. Mutation: `tools/run_mutmut.py family`: domain 633 of 633
  detected (100 %), application 1014 of 1014 (100 %), against 90 % and 80 % (the first run left one survivor in the new
  `ReconsentService._renew`: a stale request was withdrawn from the row of `None`, and the test read the answer and not the table; it reads
  the table now); `tools/run_mutants.py`: the 16 curated mutants are all KILLED on the real root. Not built: the roles of the relay and of the
  audits (FAM-Q8), the audit readers (T090).

- **2026-11-28** (FAM-2026-11-28), the gate, the consent flow and their evidence, over in-memory and PostgreSQL storage:
  `family/domain/child_gate.py` (`ChildGate`, a pure state machine: `decide`, `evolve`, `handle`, `check_for_commit`, `replay`)
  and `household.py`; `family/contracts/` (the gate port, `GateToken`, the processor entry, registry and `ProcessorGuard`,
  `ScopeIssuer`, `GuardianContacts`, `Entitlement`, `PurgeTarget`, the `family.*` topics); `family/application/` (`GateService`,
  `ConsentService`, `HouseholdService`, `RevocationHandler` with `OutboxRelay`, `ReconsentService`, `PurgeService`,
  `SafetyAckService`, `EntitlementService`, the audits of SC-FAM-1, SC-FAM-2 and the registry); `family/adapters/` (the row locks
  and the in-memory storage, the PostgreSQL storage over asyncpg with its codecs, the migration). 492 tests, 491 pass and one is an expected failure, in about 30 s (the whole repository: 3754 passed, 1 skipped, 1 xfailed in 92 s):
  unit 368, property 34, integration 78, contract 12. Of the integration tests, 45 run twice, on the in-memory reference and
  on a throwaway PostgreSQL 16 through `tests/pg.py` (`make_world`), and the PostgreSQL storage, schema and co-transaction tests run
  on the server only; those 33 skip where PostgreSQL 16 is not installed and in mutation runs. The expected failure is the scan that
  finds `010-vision`'s partner client taking a frame without a token (FAM-P2 S3).
  The property tests (`tests/property/family`) draw states that satisfy J and nothing else (a legal consent history with
  everything else arbitrary for FAM-I1; ledgers and leases that satisfy S1, near the limit and on the edge of three minutes for
  FAM-I2; any gate for FAM-I3, plus near-miss starts that break exactly one guard), commands chosen with the state in mind
  (accepted ones, one-guard faults, anything), oracles written from the spec's text that restate every guard in both
  directions, and for FAM-P1 and FAM-P2 a protocol model over the real gate service with writers, guardian changes, the relay,
  adapters and recording processors, where a lock that would wait reports "blocked" so that every interleaving is explored.
  `tools/run_mutants.py`: the 16 curated mutants (FAM-I1 3, FAM-I2 3, FAM-I3 3, FAM-P1 3, FAM-P2 4) are all KILLED by their own invariant's tests on the real root. `tools/run_mutmut.py family`: domain 633 of 633 mutants detected (100 %), application 951 of 953 (99.8 %), against 90 % and 80 %; the two survivors, in the new
  `audit_registry` (a `continue` that could be a `break`, a `+=` that could be `=`), got tests that kill them (checked by applying
  each mutation by hand: the run itself was not repeated). The first run, before the application services were thoroughly
  tested, left 11 survivors of 1498 (99.3 %). Defects found by building and amended in the spec
  (no invariant weakened): FAM-I2's P is not inductive (a Hypothesis search over P-only states found a lease of 601 s on an
  uncaptured day, then `SetDailyLimit(600)`), so S1 joins J; a limit changed before the day's first lesson applied the same
  day, against FR-FAM-5 (FAM-D6 amended); `001`'s `check_for_commit` lacks the consent epoch the lesson started under; FAM-I3
  (c) and FAM-I1's proof did not name the purge and the closing of an open lesson; a stale `family.consent` message must not end a
  lesson that began after it (FAM-D14). Found by the tests in the build itself: `FAM-P1/mu-2` (the epoch comparison dropped from `check_for_commit`) survived the first
  protocol tests, because a lesson that started under an older consent epoch than the gate's was too rare in the generated
  states, so `pt-step` gained a dedicated test and a generator of such leases; the first `FAM-I1/mu-3` run was killed only by the
  trace until a test varied the grant's guards one at a time; the PostgreSQL `child_gate` constraints refused a `granted` gate
  without `core` in a test that tried to create one, which is the constraint doing its job; the mutation survivors were
  boundaries nobody checked (a set equal to its bound, a write at the sequence of a change), a `continue` that could be a
  `break` in four loops, a refusal that no test provoked (a duplicate guardian), the fields of an update's consent record and
  the transaction of the token of an unknown child (equality ignores it). Not built: the real guardian-verification adapter and the Korean consent and AI-notice texts
  (FAM-Q6, FAM-Q3), the portal screens and guardians' authentication, the notification channels, the nightly job's readers of
  commit times, the TLA+ model of FAM-P1 (SHOULD; `formal/` is `009-platform`'s), the `.importlinter` contract of FAM-P2 S3 (a
  test scans for it and finds `010-vision`'s client), and the swaps of the other contexts' stand-ins (table in
  contracts/gate-port.md).

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| Two aggregates written in one transaction (FAM-D3) | Linearizable consent, safety and lease checks | Eventual consistency lets a revoked or blocked child start or continue a lesson in the window (FAM-P1, SAF-P1 CTIs) |
