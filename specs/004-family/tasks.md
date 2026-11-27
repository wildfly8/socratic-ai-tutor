---
description: "Tasks of the family and consent context"
---

# Tasks: Family and consent

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T001 Package skeleton `src/arkacademy/family/{domain,application,adapters,contracts}/__init__.py`
- [ ] T002 [P] Migration `src/arkacademy/family/adapters/migrations/0001_family.sql` (`households`, `guardians`,
  `children`, `consent_records`, `child_gate`)

### Phase 2: Foundational

- [ ] T010 `GateToken` bound to its transaction and the `ChildGate` contract in `src/arkacademy/family/contracts/`
  (FAM-D9); import contract for child-data repositories (`009-platform` T005)
- [ ] T011 Gate state generators and a multi-writer protocol model in `tests/property/family/strategies.py`

### Phase 3: Invariant evidence (tests first)

- [ ] T020 [P] FAM-I1 evidence: property suite, mutants `mu-1`…`mu-3`, verification-stub integration test in
  `tests/property/family/test_consent.py`
- [ ] T021 [P] FAM-I2 evidence: property suite, mutants `mu-1`…`mu-3`, midnight integration test in
  `tests/property/family/test_ledger.py`
- [ ] T022 [P] FAM-I3 evidence: property suite, mutants `mu-1`…`mu-3`, concurrent-start integration test in
  `tests/property/family/test_start_gate.py`
- [ ] T024 [P] FAM-P2 evidence: protocol property suite with registry changes and re-consents, mutants `mu-1`…`mu-4`,
  integration tests with a recording fake processor and the import contract in
  `tests/integration/family/test_processor_disclosure.py`
- [ ] T023 [P] FAM-P1 evidence: protocol property suite, mutants `mu-1`…`mu-3`, revocation-race and purge integration tests
  in `tests/integration/family/test_consent_cutoff.py`

### Phase 4: Scenarios

- [ ] T030 [US1] `Household`, `ChildGate` in `src/arkacademy/family/domain/` (FR-FAM-1, FR-FAM-2)
- [ ] T031 [US1] [US7] Consent flow in Korean with the verification adapter `src/arkacademy/family/adapters/verification.py`,
  the disclosure list and the AI notice (FR-FAM-2, FR-FAM-8, FR-FAM-9); blocked on FAM-Q3 (counsel confirms FAM-D5's
  method and the disclosure of FAM-Q4)
- [ ] T037 [US8] Re-consent flow for a changed disclosure and `GateToken.permits` (FAM-D11)
- [ ] T038 Entitlement record from enrolment and from Ark Academy's billing (FR-FAM-10, FAM-D13)
- [ ] T032 [US3] [US4] Gate service: co-transactions for start, unsafe response and close (FR-FAM-4, FAM-D3)
- [ ] T033 [US2] Revocation handler closing open lessons (FAM-P1 liveness)
- [ ] T034 [US5] Safety acknowledgement screen and command (FR-FAM-6)
- [ ] T035 [US6] Deletion and the purge job with per-context manifests (FR-FAM-7, FAM-D10)
- [ ] T036 Parent-portal screens in `web/` (account, consent, child profile, limits, start and stop)

### Final phase

- [ ] T090 Nightly audit: commit times of child-data rows against gate history (SC-FAM-1); purge completion (SC-FAM-2)
- [ ] T091 Legal review record (FAM-Q3) linked from this spec's History

## Done

Nothing yet.

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `family/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
