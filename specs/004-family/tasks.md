---
description: "Tasks of the family and consent context"
---

# Tasks: Family and consent

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-03 (FAM-2026-12-03 b: Phase 9, the redefinition for older learners in English; the open tasks re-scoped; the stale statements of T118 resolved)

**Tests**: required, written first and failing first (constitution III).

**Reading this file after the redefinition.** The code and its evidence still follow the earlier design (a learner of 4 to 6 with a guardian, Korean first) until the tasks of Phase 9 are done. Done tasks keep their text as history. Tasks marked `(owner)` are the owner's words and are not work for an agent. What the redefinition withdrew is listed at the end ("Withdrawn by the redefinition of 2026-12-03").

## Open tasks

### Phase 4: Scenarios

- [ ] T031 [US1] [US2] (re-scoped FAM-2026-12-03 b) The real guardian-verification adapter `src/socratic_ai_tutor/family/adapters/verification.py` for **a minor's guardian** (the method and the format of the evidence: FAM-Q1, FAM-Q6), and the consent screen's English text with the processors, countries, purposes, data categories and retention (FR-FAM-8, FR-FAM-9; the words are the owner's, FAM-Q18); blocked on FAM-Q1, FAM-Q3, FAM-Q6 and FAM-Q18; the flow, the offer, the notice-version check and the port with its fake are built (T031a). The Korean consent screen and AI notice and the signed-form method of the Korean pilot are withdrawn
- [ ] T036d (re-scoped FAM-2026-12-03 b) What the portal still needs from outside it (T036a to T036c are built, in Done): the real authentication of guardians and of learners behind `GuardianAuthenticator` and `LearnerAuthenticator` (FAM-Q9), the owner's wording of the texts in place of the drafts in `PortalTextCatalog` (FAM-Q18: until then a production profile refuses to start, FAM-D22), the retention of each processor entry on the consent screen (FR-FAM-8: the registry has no such field yet, FAM-D8, FAM-Q3), a learner's start of a session from the talk screen (`001`'s `SessionStarter` and the session credential, FAM-Q10), the service methods that `http_portal_services.py` holds as Protocols (FAM-D23) moved into `family.application` if the context's owner wants them there (`LessonStarter` is withdrawn from the portal), and a key for the CSRF tokens from the platform's secrets when the service runs in more than one process (FAM-D21). The native reader's review of the Korean screens (FAM-Q11) and the tablet's link to a lesson that a guardian started are withdrawn

### Phase 5: Beyond this environment

- [ ] T043 The notification channel behind `GuardianNotifier` (re-consent requests to the account holder, SAF-Q4) and the delivery of `005-safety`'s notices to the guardian of a minor; nothing here contacts anyone
- [ ] T048 The relay's and the audits' roles (FAM-Q8): ask `009-platform` whether the registry (`domain/roles.py`) gets a role for the outbox relay and one for the nightly audits, so that `family.outbox` can be scoped and T090's readers need no broader role · `009-platform`
- [ ] T049 Narrow what the notifier reads of `learners` (FAM-D18): `HouseholdService.contacts_for` loads the household through `HouseholdRows.get`, which reads the learners' profiles (nickname, age band, interests) that a guardian's contact needs none of, so the notifier's grant on `learners` is table-wide and it keeps one on `households`; a `HouseholdRows.guardians_of_learner` read (one join of `learners` to `guardians`) would let the grants be `learners (learner_id, household_id)` and `guardians`, and `households` go. The platform's `tests/integration/platform/test_learner_isolation.py` asserts that the notifier reads `family.households` and `family.learners`, so that test changes with it; application code, so the mutation run of `family` goes with it · `004-family`, with `009-platform` for that test

### Final phase

- [ ] T090 The nightly job: readers of the commit times of learner-data rows and of the gate's history in PostgreSQL feeding `audit_cutoff` (SC-FAM-1), `PurgeService.overdue` (SC-FAM-2) and `audit_registry` (FAM-P2); the audits themselves are built (T090a); the commit times come from `pg_xact_commit_timestamp` (`track_commit_timestamp = on`), which the platform sets
- [ ] T091 (re-scoped FAM-2026-12-03 b) (owner) The legal review record of each admitted jurisdiction (FAM-Q3), linked from this spec's History and named by the configuration of FAM-D34

## Done

- [x] T041 `001`'s `contracts/ports.md`: `LearnerGatePort.check_for_commit` takes the consent epoch the lesson started under (`GateGrant.consent_epoch`, kept by `001` as `epochAtStart`) (done: the file carries `consent_epoch_at_start`; moved from Phase 5 by FAM-2026-12-03 b, read, not run)
- [x] T044a The swaps of the other contexts' stand-ins for `family.contracts` types (the open T044 of Phase 5, renamed because T044 below is the in-memory reference): done for vision, progress and safety by INTEGRATION 1 (2026-11-29) and for voice (`voice/application/ports.py` imports `family.contracts`' `AudioGate`, `GateToken`, `ProcessorEntry` and `ProcessorPermit`; read 2026-12-03); the cross-context scenarios on the real gate are `tests/integration/cross`
- [x] T046 Swap the stand-ins of `006-voice`, `010-vision` and `002-learner-progress` for `family.contracts` (see T044a): done
- [x] T036a The parent portal's API (FAM-2026-11-29 b, FAM-D19 to FAM-D26): `adapters/http_portal.py` (`create_portal_app`, the
  configuration check that refuses a production profile), `http_portal_auth.py` (`GuardianAuthenticator` and its fake),
  `http_portal_models.py` (closed bodies, the nickname rules), `http_portal_routes.py` (learners, consent, limit, lesson, safety
  acknowledgement, deletion, progress), `http_portal_security.py` (the guards), `http_portal_services.py` (the three Protocols the
  services lack, and the plain states), `http_portal_texts.py` (the legal texts, every one a draft); tests first, 479 unit tests
  (`tests/unit/family/test_portal_*.py`) and 44 integration tests on memory and PostgreSQL (`tests/integration/family/test_portal_flows.py`)
- [x] T036b The parent portal's screens in `web/` (`portal.html`, `src/portal/`; a second Vite entry of the talk screen's package, React and
  plain CSS): sign-in, household, learner profile (create and edit), consent with the disclosure, the learner's assent and the draft markers,
  daily limit, start and stop, safety acknowledgement, deletion with a typed confirmation, progress (words met, recalled and mastered with
  their days, lessons, minutes); Korean first and English second from one typed message catalog, no string in a component; a phone first
  stylesheet; `tests/e2e/portal_server.py` serves it with synthetic data for trying it by hand
- [x] T036c The parent portal's evidence: the API tests (T036a: unit 479, integration 44 on memory and PostgreSQL), vitest 311
  (`web/tests/portal/`), the Playwright end-to-end test (`tests/e2e/test_portal.py`, 38 tests in about 10 s, skipped where node,
  `web/node_modules`, Playwright or Chromium is missing), and hand-made mutants of the web logic (99) and of the guards, the routes, the
  models, the configuration and the services (64), all killed, as plan.md's As built entry of 2026-11-29 says

- [x] T047 Row-level security on the ten learner-data tables the platform's lint listed as known gaps, and on `households`
  (FAM-D18, FAM-2026-11-29, completed by FAM-2026-11-29 c): the policies and grants in `0001_family.sql` (amended in place, twice: it had been
  applied to no database but throwaway ones), tests for what could be (`tests/integration/family/test_postgres_rls.py`: ten probes as a
  login that is no superuser (the lint, what each scope sees, a session that never served a scope, a setting that was reset, membership,
  writes, the gate's lock modes, every privilege and column grant against a written contract, the cross-learner roles, the owner under
  `FORCE`), twenty-one hand-written mutants of the migration and the migration under database defaults that open every table to PUBLIC;
  `test_postgres_rls_sweep.py` with `rls_sweep.py`: the 255 mutants that the migration's own text offers, all caught
  (`FAMILY_RLS_SWEEP=all`; one of each kind, 20, by default); `test_rls_services.py`: the services and repositories under
  the real role; `tests/unit/family/test_identity.py`: the scope and the role of every transaction), `application/identity.py`,
  `Database.begin(…, scope, role)`, reads inside the transaction, `has_learner`, `remove_learner`, `consent_of`, the re-consent scan and the
  purge split into a cross-learner read and per-learner writes, and the PostgreSQL integration suite run as the application's login; the
  ten entries of `rls.py`'s `KNOWN_GAPS` can be dropped

- [x] T042 The enforcement of FAM-P2 S3 (FAM-2026-11-28 b): an import contract cannot see a method's parameters, so the rule
  "learner-data types reach an adapter only through a method that takes a `GateToken`" stays a static scan of every context's
  adapters (`tests/integration/family/test_processor_disclosure.py`, part of the suite and so of the gate), which today
  reports `010-vision`'s `NuanceClient.post_frame(Frame)` as an expected failure; the swap that clears it is T044

- [x] T002 [P] Migration `src/socratic_ai_tutor/family/adapters/migrations/0001_family.sql`: the schema `family` (`households`,
  `guardians`, `learners`, `learner_gate`, `gate_ledger`, `gate_log`, `consent_records`, `outbox`, `purge_jobs`, `purge_done`,
  `entitlements`, `reconsent_requests`), additive and idempotent, with the cheap parts of FAM-I1 (b), FAM-I2 and FAM-I3 (a)
  as CHECK constraints and the two logs append-only; `tests/integration/family/test_postgres_schema.py` applies it twice to a
  throwaway PostgreSQL 16 (`tests/pg.py`), tries what the model never reaches, and checks the row-lock behaviour that
  assumption A2 rests on (skipped where PostgreSQL is not installed); its row-level security is T047
- [x] T040 The PostgreSQL storage `src/socratic_ai_tutor/family/adapters/pg_family.py` (`PgDatabase`, `PgTx`, the repositories of every
  port, `PgStorage`) with the codecs of `adapters/codec.py`: the gate row is read `FOR SHARE` or `FOR UPDATE` and written by
  the transaction that holds it `FOR UPDATE`, the gate, its ledger and its append-only log commit with the caller's own
  statements (the co-transactions of FAM-D3 against a stand-in event store), and the whole integration suite runs on the
  in-memory reference and on a throwaway PostgreSQL 16 (`tests/integration/family/conftest.py`, `make_world`); a differential
  property test compares the server's gate with the model's after any run of commands
  (`tests/integration/family/test_pg_storage.py`); the PostgreSQL variants are skipped where PostgreSQL is not installed and in
  mutation runs
- [x] T001 Package skeleton `src/socratic_ai_tutor/family/{domain,application,adapters,contracts}/__init__.py` (FAM-2026-11-28)
- [x] T010 `GateToken` bound to its transaction and the `LearnerGate` contract in `src/socratic_ai_tutor/family/contracts/` (FAM-D9):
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
- [x] T030 [US1] `Household`, `LearnerGate` in `src/socratic_ai_tutor/family/domain/` (FR-FAM-1, FR-FAM-2): `learner_gate.py`,
  `household.py`
- [x] T031a [US1] [US7] The consent flow over ports: `ConsentService.offer`, `grant` (with a `GuardianVerifier` port and a fake),
  `update`, `revoke`, `delete`, the AI notice version check, the scopes the deployment offers (`vision` only when its gate is
  open, FAM-D2) and the learner's assent for `research`; `src/socratic_ai_tutor/family/application/consent.py`
- [x] T037 [US8] Re-consent flow for a changed disclosure and `GateToken.permits` (FAM-D11): `ReconsentService`,
  `MemoryProcessorRegistry` (content-addressed entries, retirement), `GateToken.permits(entry, purpose)`
- [x] T038 Entitlement record from enrolment and from billing (FR-FAM-10, FAM-D13): `EntitlementService`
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
  contents under one hash, a disclosure that names an entry the registry lacks, a consented learner whose disclosure leaves an
  active entry out)

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `family/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real learner data committed

## Phase 7: Convergence

- [ ] T110 CRITICAL: Make the deletion manifest complete: `PurgeService` finishes a job when every registered target succeeds and never asks whether a schema that holds learner data has no target; today targets exist for `progress`, `voice` audio and `outcomes` only, none for `tutoring` (`001` T097), `safety` or `vision`. Add an expected set (the platform's schema list, minus schemas declared learner-free) that `run` and `overdue` compare with the registered targets, a failing test when one is missing, and a cross-context case in `tests/integration/cross/test_deletion.py` per FR-FAM-7, SC-FAM-2, FAM-D10, Constitution I (code present: `LEARNER_DATA_SCHEMAS`, `PurgeService.missing`, the cross-context manifest test, defined as FAM-D33 by FAM-2026-12-03 b; read in the code on 2026-12-03 and not run: verify at the next converge, then tick)
- [ ] T111 HIGH: Correct `ProcessorPermit` in `family.contracts.processors`, which declares `permits(entry)` while `GateToken.permits(entry, purpose)` and `platform.contracts.model.ProcessorPermit` take the purpose, so a stand-in written to the declared contract is asked without the purpose and the purpose is not asked; declare `permits(entry, purpose)`, update the copy in `safety/contracts/permit.py` through `005`, and add a contract test that the token and every stand-in satisfy it per FAM-P2, FAM-D15, gate-port.md (code present: `ProcessorPermit.permits(entry, purpose)` in `family.contracts.processors` and `005`'s `safety/contracts/permit.py` re-exporting it; read in the code on 2026-12-03 and not run: verify at the next converge, then tick)
- [ ] T112 HIGH: Bring `family` to the change gate's standard: mypy strict on domain and application (15 recorded findings) and ruff (47 recorded in `src`, `tests/fixtures`, `tests/unit`, `tests/integration` and `tests/property`) to zero, then delete the records from `[tool.socratic_ai_tutor.gate]` and add the paths to `strict` per Constitution Quality Gates (partial)
- [ ] T113 Build the portal's production entry point (`family/adapters/portal_main.py`: configuration, the production profile that refuses drafts and the development authenticator, the CSRF key from the platform's secrets (FAM-D21), `portal.html` served with its CSP and its own copy of the assets, `/healthz`) with a test that the production profile refuses to start on a draft text or a fake authenticator; the composition root stays `009`'s and the real authenticator is FAM-Q9's per FAM-D19 to FAM-D22, FR-FAM-9 (missing)
- [ ] T114 Add the one-call listing of a household's learners with their gate states (a `HouseholdRows` and `GateService` read that takes one transaction and the guardian's scope) and use it in `GET /learners`, which now asks the gate once per learner per FAM-D23, T036a (partial)
- [ ] T116 Offer one helper in `family.contracts` for holding a token across an async or foreign call (`hold_token`), and replace the three private copies (`voice/adapters/family_gate.py`, `vision/adapters/family_gate.py`, `progress/adapters/family.py`) through their owners, with the helper's contract tests per FAM-D9, FAM-P1 (unrequested)
- [x] T118 (done by FAM-2026-12-03 b: T041, T044a and T046 are in Done, gate-port.md no longer lists voice as a stand-in, and the plan's "Not built" lists are replaced by "As planned") Amend the stale statements: T041 (done: `001` contracts/ports.md carries `consent_epoch_at_start`), T044 and T046 (voice imports `family.contracts` types in `voice/application/ports.py`, so no swap remains) are open in this file though done, and gate-port.md still lists voice as a stand-in; update them and the plan's "Not built" lists per Constitution II (contradicts)

## Phase 8: Removal of 2026-12-03

- [x] T119 Remove the group program from this context (owner's decision of 2026-12-03: one-on-one only; the classroom program withdrawn): the `group_session` scope, the class lease kind and class minutes of the ledger, the multi-learner audio gate, `permits_all` and `call_all`, the class purposes, `ClassScope`, `OperatorScope`, `ClassId` and `OperatorId` of the shared kernel, the operator authenticator, the class eligibility and roster, migration 0002, the portal's group scope, classmate notice and class limit with their draft texts, FAM-I1/I2/I3/P1/P2 restored to the statements of 2026-11-29 and their 13 group mutants deleted; T115 and T117 (class revocation, the TLA+ model for classes) removed (done)
- [x] T120 Remove every reference to the former partner (the signed-form route through its records, its billing and its educator) from the specification (done)

## Phase 9: Redefinition of 2026-12-03 (FAM-2026-12-03 b)

*Spec first, tests first; the order is plan.md "As planned" (domain, contracts, application, adapters, web, the rename, the evidence). Each task leaves the tree green. The curated mutants keep their ids; the patches are re-made with the code. Tasks marked `(owner)` are the owner's words.*

- [x] T121 The amendment itself (FAM-2026-12-03 b): spec.md (History, Current model, Decisions, requirements, questions), invariants.md (the five invariants re-read), plan.md ("As planned"), tasks.md (this phase), contracts/gate-port.md, data-model.md and quickstart.md, with `python3 tools/check_invariants.py` passing (done)
- [x] T122 [US1] [US2] [US3] Domain: the learner profile and the account (FR-FAM-1, FR-FAM-11, FR-FAM-14; FAM-D1, FAM-D34, FAM-D36). `AgeBand` (`MINOR`, `ADULT`) replaces `AGE_BANDS = {4, 5, 6}`; `LearnerProfile` holds a nickname, a band, a jurisdiction and a time zone and no interests; a minor's account has at least one guardian and an adult's none; the band and the jurisdiction never change; an age under 13 is refused. Unit and property tests first (`tests/unit/family/test_household.py` rewritten); `src/socratic_ai_tutor/family/domain/household.py`, `shared.learnerdata` (with `009`)
- [x] T123 [US1] [US2] FAM-I1 re-read evidence (FAM-D35): the gate takes its band at creation (a band outside the two creates none); `GrantConsent` and `UpdateConsent` take the party `by` and refuse a kind other than `holder(band)`; `basis` in the state, the events and the log's codec; `FAM-I1/pt-init`, `pt-step` (J-states of both bands and every basis that fits, any command with a party of either kind) and `pt-trace` extended in `tests/property/family/test_consent.py`; the curated mutants `FAM-I1/mu-1` to `mu-3` re-made (`mu-3` now the party's kind); unit tests (a minor's gate refuses the learner's own consent, an adult's a guardian's, under 13 creates no gate); the table's CHECK constraint; GS-CONSENT-01 with `007`
- [x] T124 [US5] FAM-I2 re-read evidence (FAM-D6, FAM-D37): `LimitPolicy` by band (configuration: the provisional values of FAM-D6), the party's kind and the band's bounds checked by `SetDailyLimit`, the learner's local day computed from the declared time zone and passed to the gate; `FAM-I2/pt-step` and `pt-trace` extended (`tests/property/family/test_ledger.py`); the curated mutants `FAM-I2/mu-1` to `mu-3` re-made where their patches break; a unit test for a session across midnight in a zone other than UTC; GS-CONSENT-02 with `007`
- [x] T125 [US7] FAM-I3 re-read evidence (FAM-D7): `AcknowledgeSafety` takes the party `by` and refuses a kind other than `holder(band)`; `FAM-I3/pt-step` and `pt-trace` extended (`tests/property/family/test_start_gate.py`); the curated mutants `FAM-I3/mu-1` to `mu-3` re-made (`mu-3` now the party's kind); unit tests (a minor's own acknowledgement refused, a guardian's acknowledgement of an adult's block refused); GS-SAFE-01 and GS-SAFE-08 (both bands) with `007`
- [x] T126 [US4] [US9] FAM-P1 and FAM-P2 re-read evidence: the protocol models (`tests/property/family/protocol.py`) gain both bands and the new commands; the purposes `lesson`, `safety-notice`, `audio-review`, `research` and `vision`; the registry fixtures with generic entries for the model provider, the transport platform, the speech providers and the notification provider; the curated mutants `FAM-P1/mu-1` to `mu-3` and `FAM-P2/mu-1` to `mu-4` re-made where their patches break; GS-CONSENT-01 and GS-CONSENT-04 with `007`
- [x] T127 Contracts (FAM-D9, FAM-D35): `GateGrant.band` and `GateToken.band`; `party-not-allowed` in `REFUSAL_CODES`; `LearnerProfiles` (nickname, band, jurisdiction, time zone, read under the learner's scope, for `001` and for `002`'s local day); `NoticeContacts` replaces `GuardianContacts` (a minor's guardians; empty for an adult until FAM-Q17); the purpose `safety-notice` replaces `guardian-notice`; contract tests in `tests/contract/family/`; `001`, `005`, `006` adopt them in their own tasks; [contracts/gate-port.md](./contracts/gate-port.md) is amended with this task
- [x] T128 [US3] [US10] Enrolment (FAM-D34, FR-FAM-11): `src/socratic_ai_tutor/family/application/enrolment.py`: the declarations of band, jurisdiction and time zone; `EnrolmentPolicy` (admitted bands and jurisdictions, closed by default, each jurisdiction naming its legal review); the refusal of an age under 13 and of a band or a jurisdiction that is not admitted, with nothing stored and no log line that names the person; creation of an adult's account and of a minor's account with its first guardian; a production profile refuses to start with an admitted jurisdiction that names no review (FAM-D22)
- [x] T129 [US1] [US2] The consent flows (FAM-D5, FR-FAM-2, FR-FAM-9): `ConsentService` for an adult (the learner's own consent: an authenticated-session record, the AI notice version, the disclosure, an evidence reference) and for a minor (the guardian through `GuardianVerifier`, and the minor's assent for `research`); `ConsentPolicy` per band; the offer lists the processors of the redefined product (FR-FAM-8); the re-consent scan addresses the account holder
- [x] T130 `LearnerAuthenticator` (FAM-D35, FR-FAM-12, FAM-D20): the port with a development fake (a signed cookie whose key is drawn at construction, as the guardian's), `LearnerScope` issuance from the account as it is now, the link of a minor's account to its guardian's (an invitation, with the real method open: FAM-Q9); a production profile refuses the fake
- [x] T131 [US7] [US11] The portal's API (FAM-D19, FAM-D38, FR-FAM-13): learner routes (enrolment, consent, scopes, limit, progress, safety acknowledgement, deletion with the typed confirmation of FAM-D26) under the learner's scope; guardian routes for a minor; no start of a session (the guardian's stop of a minor's session stays); closed bodies for the new fields (FAM-D25); the isolation tests extended (a learner reads only their own rows; an adult has no guardian route); `src/socratic_ai_tutor/family/adapters/http_portal*.py`
- [x] T132 [US1] [US2] The texts, English only (FAM-D22, FAM-D12): the AI notice, the adult's self-consent, the guardian's consent for a minor with the text of each scope, the minor's assent, the declarations of band and jurisdiction, the refusal of an age under 13, the safe-response notice with its resources, the withdrawal and deletion information, each a draft marked as one; the Korean texts removed; `http_portal_texts.py`. The owner replaces the words (T138)
- [x] T133 [US11] The web client (FAM-D24, FAM-D38): `web/portal.html` and `web/src/portal/` in English only (the Korean message catalogue and its tests removed), the adult's settings screen, a minor's own screen, the guardian's screens without the start screen (the stop stays); vitest and the end-to-end test (`tests/e2e/test_portal.py`) updated; the hygiene scan of the sources stays
- [x] T134 Migration and storage (FAM-D18): `0001_family.sql` amended in place (nothing is deployed): `age_band IN ('minor', 'adult')`, `jurisdiction`, `time_zone`, a nullable `channel` and `contact` (required for an adult), `band` and `basis` on the gate and the CHECK that the basis fits the band, the party's kind on `consent_records`, one policy for an adult's own profile, a guardian's scope seeing only minors' households; `memory.py`, `pg_family.py` and `codec.py` carry the fields; the row-level-security probes and the 255-mutant sweep re-run (`tests/integration/family/test_postgres_rls.py`, `rls_sweep.py`); the platform's lint passes with no exemption
- [x] T135 The registry fixtures and the disclosure for the redefined product (FAM-D11, FR-FAM-8) with `009` and `006`: entries for the model provider, the transport platform, the speech providers and the notification provider with their countries, purposes and data categories, and the retention column that the registry lacks (FAM-D8); the owner publishes the disclosure (T144)
  The registry's retention column was added on 2026-12-06 (`009` T150: `0005_platform_registry_retention.sql`, the loader and the INSERT of a reviewed migration); no row states a retention yet, which is the owner's.
- [x] T136 **Done (2026-12-06)**: The mechanical rename (plan.md step 6): `child_*` becomes `learner_*` in the code, tables, tests and import contracts of every context at once, with no change of behaviour; the registry's aggregate name `LearnerGate` and the registry's tables follow, in the same change · with `009-platform` and the coordinator
- [x] T137 The evidence run of the redefinition: `python3 tools/run_mutants.py --only FAM-I1 --only FAM-I2 --only FAM-I3 --only FAM-P1 --only FAM-P2` (every curated mutant KILLED), `python3 tools/run_mutmut.py family` (at least 90 % on the domain, 80 % on the application), `python3 tools/check_invariants.py --code --only FAM`, the integration suite on PostgreSQL 16, the golden scenarios of `007` on both bands, and the planned additional mutants of plan.md numbered and killed
- [ ] T138 (owner) The wording of every text: the AI notice, the adult's self-consent, the guardian's consent for a minor, the minor's assent, the declarations of age band and jurisdiction, the refusal of an age under 13, the safe-response notice, the information on withdrawal and deletion (FAM-Q18); counsel reviews them (FAM-Q3)
- [ ] T139 (owner) The guardian-verification method and provider for a minor's guardian, by jurisdiction, and how the evidence reaches the adapter (FAM-Q1, FAM-Q6); then the adapter is T031
- [x] T145 The family portal is English only in the code: remove the dead `Locale` and `pickLocale` (a Korean default) from the talk screen's catalog file with their test, and add the guard test in `web/tests/portal/hygiene.test.ts` (no Hangul, no locale type, no language picker in `web/src`) · done 2026-12-06 (FR-FAM-8's English-only rule; FAM-2026-12-06 b)
- [ ] T140 (owner) Real authentication for learners and guardians: the method, the vendor, the length of a session, lockout, how a minor's account is linked to a guardian's (FAM-Q9); then the real authenticators are built behind the ports of T130
- [ ] T141 (owner) The legal review of each jurisdiction to admit, and its record (FAM-Q3, T091); age assurance (FAM-Q15)
- [ ] T142 (owner) The age range of the first release and the admitted jurisdictions (FAM-Q12, FAM-Q2), as configuration (FAM-D34); the limit defaults and bounds of each band (FAM-Q13)
- [ ] T143 (owner) Who clears an adult's safety block, besides the learner themselves (FAM-Q14), and whether an adult may name a contact (FAM-Q17), with `005` SAF-Q11
- [ ] T144 (owner) Publishing or changing the processor disclosure shown to learners and guardians (FAM-D11, AGENTS.md); sharing any learner data with a partner; opening the vision gate (`010-vision`) for any deployment; any pilot enrolment of a real learner; any price

## Withdrawn by the redefinition of 2026-12-03

| Task | What is withdrawn | Why | Replaced by |
|---|---|---|---|
| T030 (part) | the age bands 4 to 6 and the interests of the learner profile | older learners; data minimization (FAM-D1) | T122 |
| T031 (part) | the consent screen and the AI notice in Korean; the signed-form method of the Korean pilot | English only; the Korean pilot is withdrawn | T031 (re-scoped), T132, T139 |
| T031a (part) | the Korean wording of the offer | English only | T129, T132 |
| T036a (part) | the portal's lesson start route and the Korean legal texts | a learner starts their own session (FAM-D38); English only | T131, T132 |
| T036b (part) | the Korean-first screens and their message catalogue, the start screen, the learner profile screen with interests | English only; older learners | T133 |
| T036c (part) | the Korean end-to-end cases and the vitest of the Korean catalogue | English only | T133, T137 |
| T036d (part) | the native reader's review of the Korean screens (FAM-Q11); the tablet's link to a lesson that a guardian started | withdrawn with the Korean screens and the guardian's start | T036d (re-scoped) |
