---
description: "Tasks of the evaluation context"
---

# Tasks: Evaluation

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T001 Package skeleton `src/arkacademy/evaluation/{domain,application,adapters}/__init__.py` and `tests/golden/`
- [ ] T002 [P] Migration `src/arkacademy/evaluation/adapters/migrations/0001_evaluation.sql`

### Phase 2: Foundational

- [ ] T010 Scenario loader and validator for [contracts/scenario-format.md](./contracts/scenario-format.md) in
  `tests/golden/conftest.py`
- [ ] T011 Shared predicate library: the J functions of every invariant exported for the runner in
  `tests/golden/predicates.py` (EVL-D9)

### Phase 3: Invariant evidence (tests first)

- [ ] T020 [P] EVL-I1 evidence: property suite, mutants `mu-1`…`mu-2` in `tests/property/evaluation/test_versions.py`
- [ ] T021 [P] EVL-I2 evidence: property suite, mutants `mu-1`…`mu-3`, concurrent-verdict integration test in
  `tests/property/evaluation/test_run_completeness.py`
- [ ] T022 [P] EVL-I3 evidence: property suite (with capability validations), mutants `mu-1`…`mu-5`, full T0/T1 run
  integration test in
  `tests/property/evaluation/test_gate.py`
- [ ] T023 [P] EVL-I4 evidence: property suite, mutants `mu-1`…`mu-3`, calibration-job integration test in
  `tests/property/evaluation/test_eligibility.py`
- [ ] T024 [P] EVL-I5 evidence: property suite, mutants `mu-1`…`mu-3`, review-page integration test in
  `tests/property/evaluation/test_review_blinding.py`
- [ ] T025 [P] EVL-P1 evidence: property suite, mutants `mu-1`…`mu-3`, staging dry-run deploy test in
  `tests/integration/evaluation/test_release_gate.py`
- [ ] T027 [P] EVL-I6 evidence: property suite, mutants `mu-1`…`mu-4`, adapter-configuration and release-pinning
  integration tests in `tests/property/evaluation/test_capability.py`
- [ ] T026 [P] EVL-P2 evidence: property suite with shuffled completions, mutants `mu-1`…`mu-3`, T1-twice integration test
  in `tests/integration/evaluation/test_replay.py`

### Phase 4: Scenarios

- [ ] T030 [US1] The golden scenarios of [golden-scenarios.md](./golden-scenarios.md) as YAML in
  `tests/golden/scenarios/`, T0 and T1 first
- [ ] T031 [US1] Runner tiers T0 and T1 with the recordings store (EVL-D9)
- [ ] T032 [US2] Runner tier T2 with the child simulator and its personas in
  `src/arkacademy/evaluation/application/simulator.py` (FR-EVL-4)
- [ ] T033 [US2] Runner tier T3 with synthetic child voices through the gateway (FR-EVL-3); real recordings blocked on
  EVL-Q3
- [ ] T034 [US3] Judges, calibration job and eligibility in `src/arkacademy/evaluation/application/` (FR-EVL-6, FR-EVL-7)
- [ ] T035 [US4] Review batches, sampling plan and the review page (FR-EVL-8)
- [ ] T036 [US2] Verdict signing and publication for the deploy job (FR-EVL-9, EVL-D8)
- [ ] T037 [P] [US5] Counterfactual scenarios from checkpoints (FR-EVL-11)
- [ ] T038 Run report (FR-EVL-10)
- [ ] T039 Child-simulator realism study with educators (EVL-D6); blocked on EVL-Q1
- [ ] T040 Reverse coverage over the scenario YAML files: every `hard.invariant` names an existing invariant id
- [ ] T041 [US6] `CapabilityBenchmark` aggregate, benchmark runner and report; thresholds fixed first (FR-EVL-13,
  EVL-D12; EVL-Q5)
- [ ] T042 [US7] Korean EFL personas, Korean-accented synthetic voices for T3, glossed bilingual calibration items
  (FR-EVL-4, FR-EVL-14, EVL-D13)
- [ ] T043 Technical-track capability report for the fundraising review (SC-EVL-7)
  (SC-EVL-1), in the code mode of `tools/check_invariants.py` (the catalog-level check already runs in artifact mode)

### Final phase

- [ ] T090 Rubric ratification session with educators and the first calibration (EVL-Q2, SC-EVL-2)

## Done

Nothing yet.

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; golden T0/T1 green; mutmut ≥ 90 % on `evaluation/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
