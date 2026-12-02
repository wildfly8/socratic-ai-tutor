---
description: "Tasks of the family and consent context"
---

# Tasks: Family and consent

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 4: Scenarios

- [ ] T031 [US1] [US7] The real guardian-verification adapter `src/arkacademy/family/adapters/verification.py` (the pilot's
  signed forms from Ark Academy, FAM-Q6), the consent screen and the AI notice in Korean with the processors, countries,
  purposes, data categories and retention (FR-FAM-8, FR-FAM-9); blocked on FAM-Q3 (counsel confirms FAM-D5's method and the
  disclosure of FAM-Q4) and on FAM-Q6; the flow, the offer, the notice-version check and the port with its fake are built
  (T031a)
- [ ] T036d What the parent portal still needs from outside it (T036a to T036c are built, in Done): the real guardian
  authentication behind `GuardianAuthenticator` (FAM-Q9), the owner's wording of the consent texts and the AI notice in place of the
  drafts in `PortalTextCatalog` (FAM-Q3, FAM-Q6: until then a production profile refuses to start, FAM-D22), the retention of each
  processor entry on the consent screen (FR-FAM-8: the registry has no such field yet, FAM-D8, FAM-Q3), `001`'s `LessonStarter` and
  the tablet's link to the lesson that a guardian started (FAM-Q10), a native reader's review of the screens' Korean (FAM-Q11), the
  three service methods that `http_portal_services.py` holds as Protocols (FAM-D23) moved into `family.application` if the context's
  owner wants them there, and a key for the CSRF tokens from the platform's secrets when the service runs in more than one process
  (FAM-D21)

### Phase 6: Lumi as a facilitator in live classes (FAM-2026-12-02; built except what is the owner's, `011-facilitation` is the consumer)

- [ ] T109 Open questions to the owner: FAM-Q12 (the disclosure of the conference platform and the diarization processor, the class
  limit), FAM-Q13 (the scope's wording, the classmate notice, guests' voices), FAM-Q14 (the teacher in the data model and the law);
  recorded with the legal review (T091)

### Phase 5: Beyond this environment

- [ ] T041 `001`'s `contracts/ports.md`: `ChildGatePort.check_for_commit` takes the consent epoch the lesson started under
  (`GateGrant.consent_epoch`, kept by `001` as `epochAtStart`); reported to `001-tutoring`, which owns the file
- [ ] T044 The swaps of the other contexts' stand-ins for `family.contracts` types (table in `contracts/gate-port.md`): **done for
  vision, progress and safety by INTEGRATION 1 (2026-11-29)**: vision (`ProcessorEntry`, `ProcessorPermit`, `ProcessorNotPermitted`;
  `post_frame` takes a `GateToken` and calls `ProcessorGuard.call` with the purpose `vision`; a `GateReader` over `ChildGate.token`
  gives the view of a batch and a permit per call, `010-vision` VIS-D11; the scan of `test_processor_disclosure.py` is clean and its
  `PENDING` empty), progress (`GateToken`, `ChildGate`: `FamilyGate` makes `ChildGate.token` the async `share` and `read` of the
  stores, and `ProgressPurgeTarget` is its `PurgeTarget`, `002` LRN-D11, LRN-D13) and safety (`SafetyBlocks` is the signature of
  `ChildGate.set_safety_block`, the permit types are `family.contracts`', `005` T040b); the cross-context scenarios on the real gate
  are `tests/integration/cross`. **Open: voice** (`ProcessorEntry`, `ProcessorPermit`, `GateToken`, `AudioGate`, after the talk screen
  is finished) · the coordinating session
- [ ] T043 The notification channel behind `GuardianNotifier` (re-consent requests, SAF-Q4) and the guardian contact delivery of
  `005-safety`; nothing here contacts a guardian
- [ ] T046 Swap the stand-ins of `006-voice`, `010-vision` and `002-learner-progress` for `family.contracts` (the table in
  [contracts/gate-port.md](./contracts/gate-port.md)); the contexts own their files; vision and progress are done (T044), voice remains

- [ ] T048 The relay's and the audits' roles (FAM-Q8): ask `009-platform` whether the registry (`domain/roles.py`) gets a role for the
  outbox relay and one for the nightly audits, so that `family.outbox` can be scoped and T090's readers need no broader role · `009-platform`
- [ ] T049 Narrow what the notifier reads of `children` (FAM-D18): `HouseholdService.contacts_for` loads the household through
  `HouseholdRows.get`, which reads the children's profiles (nickname, age band, interests) that a guardian's contact needs none of, so
  the notifier's grant on `children` is table-wide and it keeps one on `households`; a `HouseholdRows.guardians_of_child` read (one join of
  `children` to `guardians`) would let the grants be `children (child_id, household_id)` and `guardians`, and `households` go. The
  platform's `tests/integration/platform/test_learner_isolation.py` asserts that the notifier reads `family.households` and
  `family.children`, so that test changes with it; application code, so the mutation run of `family` goes with it · `004-family`, with
  `009-platform` for that test

### Final phase

- [ ] T090 The nightly job: readers of the commit times of child-data rows and of the gate's history in PostgreSQL feeding
  `audit_cutoff` (SC-FAM-1), `PurgeService.overdue` (SC-FAM-2) and `audit_registry` (FAM-P2); the audits themselves are built
  (T090a); the commit times come from `pg_xact_commit_timestamp` (`track_commit_timestamp = on`), which the platform sets
- [ ] T091 Legal review record (FAM-Q3) linked from this spec's History

## Done

- [x] T100 `child_gate.py` (FR-FAM-11, FR-FAM-12, FAM-D27, FAM-D28; FAM-2026-12-02 b): `group_session` in the scope set, `LeaseKind` and
  `Lease.kind`, the ledger's class pair (`class_limit_s`, `class_used_s`, each limit captured by its own pair), `AcquireLease(kind=class)`,
  `SetClassLimit` and `ClassLimitSet`, `check_for_class`, `check_for_commit` refusing a class lease; tests first
  (`tests/unit/family/test_class_gate.py`, the property suites)
- [x] T101 Evidence of the extended invariants (FAM-I1 (e)(f), FAM-I2 class pair and S1', FAM-I3 kinds and operator, FAM-P1 (a')(b') S1 S4,
  FAM-P2 S6): `oracles.py` and `strategies.py` extended (J states with the class pair, kinds and `group_session`), the class
  traces in `test_consent.py`, `test_ledger.py` and `test_start_gate.py`, `class_protocol.py` (`ClassWorld`, `TrackWorld`) with
  `test_class_cutoff.py` and `test_class_disclosure.py`, the 13 curated mutants (`FAM-I1/mu-4`…`mu-6`, `FAM-I2/mu-4`, `mu-5`, `FAM-I3/mu-4`,
  `mu-5`, `FAM-P1/mu-4`…`mu-6`, `FAM-P2/mu-5`…`mu-7`) all killed by the property suites alone, the class race, the several-children and
  shared-tablet integration tests on memory and PostgreSQL (`tests/integration/family/test_class_gate.py`);
  `tools/check_invariants.py --code --only FAM-…` passes
- [x] T102 `family.contracts` (FAM-D29, FAM-D32): `ChildGate.acquire_class_lease` and `check_for_class`, `MultiChildGate` (`class_tokens`,
  `holder_tokens`), `MultiAudioGate` and `GateService.holders_gate`, `GateToken.permits_all` and `permits_all`, `ProcessorGuard.call_all`,
  the four `class-*` purposes, `ClassParticipation`, `ClassRosterGate`, `ClassEligibility`, `RosterRow`; contracts/gate-port.md updated;
  the fake participation `011` uses is `tests/fixtures/family/world.py`'s `RecordingParticipation`
- [x] T103 The revocation handler removes a child from a running class (FAM-D29, FAM-P1 (b')): `RevocationHandler(…, participation)` calls
  `ClassParticipation.remove` for a class lease older than the message's epoch, never the lesson closer; the class goes on (a missing
  participation raises and the outbox redelivers)
- [x] T104 The class limit: `SetClassLimit` in the gate, `GuardianGateAccess.set_class_limit`, `PUT /children/{id}/class-limit`, the class
  minutes in the child's state, and the portal's class limit beside the daily limit (a marked proposal: 60 minutes by default, 15 to
  120 in steps of 15; FAM-Q12 decides)
- [x] T105 The `group_session` scope on the portal's consent screen with the classmate notice and the note about the class companies, each
  a marked draft (`consent_group_session`, `classmate_notice`, `class_disclosure_note` in `PortalTextCatalog`; FAM-D22, FAM-D27); the
  child page's group panel and a chip on the household page; vitest 719 (talk screen included) and the 63 browser tests green
- [x] T106 The teacher as an operator (FAM-D31, FR-FAM-15): `application/operator.py` (`OperatorAuthenticator` and its fake, `operator_may`),
  `RosterRow` with its three facts, `Database.begin` refusing an operator's or a class's scope in both implementations, the runtime and
  AST tests that no service takes one and the operator module reaches no household code (`tests/unit/family/test_operator.py`), the
  operator's scope refused by every command that takes a guardian's; `ClassScope`, `OperatorScope` and `require_child_scope` in
  `shared.scope`, `ClassId` and `OperatorId` in `shared.ids` (with `009-platform`); the operator's data model and sign-in stay FAM-Q14's
- [x] T107 Migration `0002_family_group.sql` (columns and constraints, no table; the forced row-level security of 0001 unchanged) and the
  PostgreSQL storage and codec over it; `tests/integration/family/test_postgres_class_columns.py` probes what is new as logins that are
  no superuser (a child's scope, a sibling's, the notifier, a guardian's scope, the constraints, the second application), the probes of
  `test_postgres_rls.py` and its 255-mutant sweep still pass
- [x] T108 The nightly audits read the class store (SC-FAM-4: `ClassRow`, `class_writes`, `audit_class_cutoff`) and refuse an active
  `class-*` registry entry that the owner has not published (SC-FAM-5: `audit_class_entries`); the nightly job's reader of the class store is T090's

- [x] T036a The parent portal's API (FAM-2026-11-29 b, FAM-D19 to FAM-D26): `adapters/http_portal.py` (`create_portal_app`, the
  configuration check that refuses a production profile), `http_portal_auth.py` (`GuardianAuthenticator` and its fake),
  `http_portal_models.py` (closed bodies, the nickname rules), `http_portal_routes.py` (children, consent, limit, lesson, safety
  acknowledgement, deletion, progress), `http_portal_security.py` (the guards), `http_portal_services.py` (the three Protocols the
  services lack, and the plain states), `http_portal_texts.py` (the legal texts, every one a draft); tests first, 479 unit tests
  (`tests/unit/family/test_portal_*.py`) and 44 integration tests on memory and PostgreSQL (`tests/integration/family/test_portal_flows.py`)
- [x] T036b The parent portal's screens in `web/` (`portal.html`, `src/portal/`; a second Vite entry of the talk screen's package, React and
  plain CSS): sign-in, household, child profile (create and edit), consent with the disclosure, the child's assent and the draft markers,
  daily limit, start and stop, safety acknowledgement, deletion with a typed confirmation, progress (words met, recalled and mastered with
  their days, lessons, minutes); Korean first and English second from one typed message catalog, no string in a component; a phone first
  stylesheet; `tests/e2e/portal_server.py` serves it with synthetic data for trying it by hand
- [x] T036c The parent portal's evidence: the API tests (T036a: unit 479, integration 44 on memory and PostgreSQL), vitest 311
  (`web/tests/portal/`), the Playwright end-to-end test (`tests/e2e/test_portal.py`, 38 tests in about 10 s, skipped where node,
  `web/node_modules`, Playwright or Chromium is missing), and hand-made mutants of the web logic (99) and of the guards, the routes, the
  models, the configuration and the services (64), all killed, as plan.md's As built entry of 2026-11-29 says

- [x] T047 Row-level security on the ten child-data tables the platform's lint listed as known gaps, and on `households`
  (FAM-D18, FAM-2026-11-29, completed by FAM-2026-11-29 c): the policies and grants in `0001_family.sql` (amended in place, twice: it had been
  applied to no database but throwaway ones), tests for what could be (`tests/integration/family/test_postgres_rls.py`: ten probes as a
  login that is no superuser (the lint, what each scope sees, a session that never served a scope, a setting that was reset, membership,
  writes, the gate's lock modes, every privilege and column grant against a written contract, the cross-child roles, the owner under
  `FORCE`), twenty-one hand-written mutants of the migration and the migration under database defaults that open every table to PUBLIC;
  `test_postgres_rls_sweep.py` with `rls_sweep.py`: the 255 mutants that the migration's own text offers, all caught
  (`FAMILY_RLS_SWEEP=all`; one of each kind, 20, by default); `test_rls_services.py`: the services and repositories under
  the real role; `tests/unit/family/test_identity.py`: the scope and the role of every transaction), `application/identity.py`,
  `Database.begin(…, scope, role)`, reads inside the transaction, `has_child`, `remove_child`, `consent_of`, the re-consent scan and the
  purge split into a cross-child read and per-child writes, and the PostgreSQL integration suite run as the application's login; the
  ten entries of `rls.py`'s `KNOWN_GAPS` can be dropped

- [x] T042 The enforcement of FAM-P2 S3 (FAM-2026-11-28 b): an import contract cannot see a method's parameters, so the rule
  "child-data types reach an adapter only through a method that takes a `GateToken`" stays a static scan of every context's
  adapters (`tests/integration/family/test_processor_disclosure.py`, part of the suite and so of the gate), which today
  reports `010-vision`'s `NuanceClient.post_frame(Frame)` as an expected failure; the swap that clears it is T044

- [x] T002 [P] Migration `src/arkacademy/family/adapters/migrations/0001_family.sql`: the schema `family` (`households`,
  `guardians`, `children`, `child_gate`, `gate_ledger`, `gate_log`, `consent_records`, `outbox`, `purge_jobs`, `purge_done`,
  `entitlements`, `reconsent_requests`), additive and idempotent, with the cheap parts of FAM-I1 (b), FAM-I2 and FAM-I3 (a)
  as CHECK constraints and the two logs append-only; `tests/integration/family/test_postgres_schema.py` applies it twice to a
  throwaway PostgreSQL 16 (`tests/pg.py`), tries what the model never reaches, and checks the row-lock behaviour that
  assumption A2 rests on (skipped where PostgreSQL is not installed); its row-level security is T047
- [x] T040 The PostgreSQL storage `src/arkacademy/family/adapters/pg_family.py` (`PgDatabase`, `PgTx`, the repositories of every
  port, `PgStorage`) with the codecs of `adapters/codec.py`: the gate row is read `FOR SHARE` or `FOR UPDATE` and written by
  the transaction that holds it `FOR UPDATE`, the gate, its ledger and its append-only log commit with the caller's own
  statements (the co-transactions of FAM-D3 against a stand-in event store), and the whole integration suite runs on the
  in-memory reference and on a throwaway PostgreSQL 16 (`tests/integration/family/conftest.py`, `make_world`); a differential
  property test compares the server's gate with the model's after any run of commands
  (`tests/integration/family/test_pg_storage.py`); the PostgreSQL variants are skipped where PostgreSQL is not installed and in
  mutation runs
- [x] T001 Package skeleton `src/arkacademy/family/{domain,application,adapters,contracts}/__init__.py` (FAM-2026-11-28)
- [x] T010 `GateToken` bound to its transaction and the `ChildGate` contract in `src/arkacademy/family/contracts/` (FAM-D9):
  `GateToken` (`permits`, `refusal`, `require`), `GateGrant`, `GateRefusal`, `AudioGate`, `Tx`, the processor entry and
  registry types, `ProcessorGuard`, `ScopeIssuer`, `GuardianContacts`, `Entitlement`, `PurgeTarget` and the `family.*` topics;
  `tests/unit/family/test_contracts.py`, `tests/contract/family/` (the stand-ins of `006-voice` keep their names and fields;
  voice's audio store runs on the family gate; the services implement the Protocols); the import contract is T042
- [x] T011 Gate state generators and a multi-writer protocol model in `tests/property/family/strategies.py` (states that satisfy
  J1, J2, J3 and nothing else, state-aware commands, near-miss starts) and `tests/property/family/protocol.py`
  (`ProtocolWorld`, `ProcessorWorld`: the real gate service with writers, guardians' changes, the relay, adapters and recording
  processors; locks report "blocked" instead of waiting)
- [x] T020 [P] FAM-I1 evidence: property suite (`tests/property/family/test_consent.py`), mutants `mu-1`…`mu-3` killed, the
  verification-stub integration test (`tests/integration/family/test_consent_flow.py`), unit tests of the named examples
- [x] T021 [P] FAM-I2 evidence: property suite (`tests/property/family/test_ledger.py`), mutants `mu-1`…`mu-3` killed, the
  midnight integration test (`tests/integration/family/test_ledger.py`); the property test found that P alone is not inductive
  (FAM-2026-11-28), so FAM-I2 has its CTI and S1
- [x] T022 [P] FAM-I3 evidence: property suite (`tests/property/family/test_start_gate.py`), mutants `mu-1`…`mu-3` killed,
  the concurrent-start integration tests (`tests/integration/family/test_consent_flow.py`)
- [x] T024 [P] FAM-P2 evidence: protocol property suite with registry changes, vendor moves and re-consents
  (`tests/property/family/test_processor_disclosure.py`), mutants `mu-1`…`mu-4` killed, integration tests with a recording fake
  processor and the import-contract scan (`tests/integration/family/test_processor_disclosure.py`)
- [x] T023 [P] FAM-P1 evidence: protocol property suite (`tests/property/family/test_consent_cutoff.py`), mutants `mu-1`…`mu-3`
  killed, revocation-race and purge integration tests with threads (`tests/integration/family/test_consent_cutoff.py`)
- [x] T030 [US1] `Household`, `ChildGate` in `src/arkacademy/family/domain/` (FR-FAM-1, FR-FAM-2): `child_gate.py`,
  `household.py`
- [x] T031a [US1] [US7] The consent flow over ports: `ConsentService.offer`, `grant` (with a `GuardianVerifier` port and a fake),
  `update`, `revoke`, `delete`, the AI notice version check, the scopes the deployment offers (`vision` only when its gate is
  open, FAM-D2) and the child's assent for `research`; `src/arkacademy/family/application/consent.py`
- [x] T037 [US8] Re-consent flow for a changed disclosure and `GateToken.permits` (FAM-D11): `ReconsentService`,
  `MemoryProcessorRegistry` (content-addressed entries, retirement), `GateToken.permits(entry, purpose)`
- [x] T038 Entitlement record from enrolment and from Ark Academy's billing (FR-FAM-10, FAM-D13): `EntitlementService`
- [x] T032 [US3] [US4] Gate service: co-transactions for start, unsafe response and close (FR-FAM-4, FAM-D3):
  `GateService.acquire_for_start`, `check_for_commit`, `set_safety_block`, `release`, `token`, `transaction`, `apply`
- [x] T033 [US2] Revocation handler closing open lessons (FAM-P1 liveness): `RevocationHandler` and `OutboxRelay`
- [x] T034 [US5] Safety acknowledgement command (FR-FAM-6): `SafetyAckService`; the screen is T036
- [x] T035 [US6] Deletion and the purge job with per-context manifests (FR-FAM-7, FAM-D10): `PurgeService`, `PurgeTarget`
- [x] T039 Mutation testing of `family/domain` and `family/application` with `tools/run_mutmut.py` (scores in plan.md), the
  curated mutants of the five invariants (16, all killed by their own invariant's tests), `tools/check_invariants.py --code
  --only FAM` and the import contracts
- [x] T044 The in-memory reference implementation of the storage ports (FAM-D17): `adapters/locks.py`, `adapters/memory.py`
- [x] T045 Scope issuance and guardianship: `HouseholdService` implements `ScopeIssuer` and `GuardianContacts`
- [x] T090a The audits as functions: `audit_cutoff` (SC-FAM-1), `PurgeService.overdue` (SC-FAM-2) and `audit_registry` (FAM-P2: two
  contents under one hash, a disclosure that names an entry the registry lacks, a consented child whose disclosure leaves an
  active entry out)

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `family/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
