---
description: "Tasks of the outcomes context"
---

# Tasks: Outcomes and MVP acceptance

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T001 Package skeleton `src/arkacademy/outcomes/{domain,application,adapters}/__init__.py` and `analysis/`
- [ ] T002 [P] Migration `src/arkacademy/outcomes/adapters/migrations/0001_outcomes.sql`

### Phase 2: Foundational

- [ ] T010 Generators for protocols, cohorts, schedules and sessions in `tests/property/outcomes/strategies.py`

### Phase 3: Invariant evidence (tests first)

- [ ] T020 [P] OUT-I1 evidence: property suite, mutants `mu-1`…`mu-2` in `tests/property/outcomes/test_protocol_lock.py`
- [ ] T021 [P] OUT-I2 evidence: property suite, mutants `mu-1`…`mu-3`, web-assessment integration test in
  `tests/property/outcomes/test_assessment.py`
- [ ] T022 [P] OUT-I3 evidence: property suite, mutants `mu-1`…`mu-3`, concurrent-enrollment integration test in
  `tests/property/outcomes/test_assignment.py`
- [ ] T023 [P] OUT-I4 evidence: property suite, mutants `mu-1`…`mu-3`, race integration test in
  `tests/property/outcomes/test_spacing.py`
- [ ] T024 [P] OUT-I5 evidence: property suite, mutants `mu-1`…`mu-3`, analysis-twice integration test in
  `tests/integration/outcomes/test_decision.py`
- [ ] T025 [P] OUT-P1 evidence: protocol property suite, mutants `mu-1`…`mu-3`, simulated-pilot integration test in
  `tests/integration/outcomes/test_held_out.py`

### Phase 4: Scenarios

- [ ] T030 [US1] `PilotProtocol` and the lock; the protocol content from [pilot-protocol.md](./pilot-protocol.md)
  (FR-OUT-1); blocked on OUT-Q3 (thresholds); the dates are decided (OUT-Q5)
- [ ] T031 [US2] Enrollment with consent, assent and the locked list (FR-OUT-2, FR-OUT-3)
- [ ] T032 [US3] Assessment module (receptive and expressive, scripted envelope) in `web/` and
  `src/arkacademy/outcomes/domain/assessment.py` (FR-OUT-4, OUT-D10)
- [ ] T033 [US4] `HeldOutPort`, exposure index and the delay-window job (FR-OUT-5, OUT-P1)
- [ ] T034 [US3] Surveys and the interview guide (FR-OUT-6)
- [ ] T035 [US5] Metrics of [acceptance-criteria.md](./acceptance-criteria.md) and the descriptive dashboard (FR-OUT-7)
- [ ] T036 [US5] Snapshot export and the pinned analysis package (FR-OUT-8, OUT-D9)
- [ ] T037 [US7] Willingness-to-pay test with Ark Academy: the offer's record, its 7-day window, the acceptance import from
  Ark Academy's billing (FR-OUT-12, OUT-D12); the offer at $1,500 a year (OUT-D12), its wording and price in won
  approved by the owner and sent only on the owner's word (OUT-Q7)
- [ ] T038 Cost per active learner-month from the platform's cost exports (FR-OUT-13, OUT-D13)
- [ ] T039 Class-exposure exclusion with Ark Academy's curriculum team; teacher briefing; the survey's exposure question
  (FR-OUT-11, OUT-D11)
- [ ] T040 [US8] Evidence package for the fundraising review (FR-OUT-14, OUT-D14; OUT-Q6)

### Final phase

- [ ] T090 Protocol pre-registration document finalized and locked (Korean and English versions); recruitment through Ark
  Academy (OUT-Q1); ethics review if publishing
  (OUT-Q2)
- [ ] T091 Vision-gate experiment protocol for after the MVP (OUT-D6), as a separate amendment

## Done

*Interim record (OUT-2026-11-29, updated as the build proceeds; the final entry replaces this block).*

- [x] T001 skeleton verified; `analysis/` built with T036.
- [x] Domain `src/arkacademy/outcomes/domain/{canonical,owner,words,schedule,protocol,draft_protocol,enrollment,exposure,held_out,assessment,rows,snapshot,
  metrics,decision,cost,survey,offer}.py` (T030, T031, T032 domain, T033 domain, T034, T035, T037, T038 as pure state machines and functions).
- [x] Application `application/{ports,protocol_service,enrollment_service,exposure,held_out,window_job,assessment_service,snapshot,decision_service,offers,
  surveys,evidence_package}.py`, adapters `adapters/{memory,codec,pg_outcomes,pinned_analysis}.py`, migration `adapters/migrations/0001_outcomes.sql` (T002),
  public contract `contracts/__init__.py` (`HeldOutPort`), pinned package `analysis/` (T036, T040).
- [x] Evidence: OUT-I1 to OUT-I5 and OUT-P1 each have pt-init, pt-step, pt-trace, unit and integration tests and their curated mutants (17, all killed by
  their own invariant's tests with `tools/run_mutants.py`); the migration on PostgreSQL (`test_migration.py`).
- [ ] Still to do in this change: the PostgreSQL store tests, unit tests of the remaining modules, mutmut, final bookkeeping.

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `outcomes/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
