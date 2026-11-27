---
description: "Tasks of the learner progress context"
---

# Tasks: Learner progress

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T001 Package skeleton `src/arkacademy/progress/{domain,application,adapters,contracts}/__init__.py`
- [ ] T002 [P] Migration `src/arkacademy/progress/adapters/migrations/0001_progress.sql`: `evidence` (unique
  `(learner_id, event_id)`), `word_state`, `processed_events` (unique `event_id`)

### Phase 2: Foundational

- [ ] T010 Hypothesis strategies for evidence records and evidence sets in `tests/property/progress/strategies.py`

### Phase 3: Invariant evidence (tests first)

- [ ] T020 [P] LRN-I1 evidence: `pt-init`, `pt-step`, `pt-trace` (permutation and duplication), mutants `mu-1`…`mu-4`,
  unit and integration tests in `tests/property/progress/test_fold.py`, `tests/integration/progress/test_evidence_store.py`
- [ ] T021 [P] LRN-I2 evidence: property suite, mutants `mu-1`…`mu-3`, unit tests in `tests/property/progress/test_mastery.py`
- [ ] T022 [P] LRN-I3 evidence: property suite, mutants `mu-1`…`mu-3`, due-query integration test in
  `tests/property/progress/test_schedule.py`
- [ ] T023 [P] LRN-P1 evidence: protocol property suite with duplicated and reordered deliveries, crashes, revocations and
  deletions; mutants `mu-1`…`mu-3`; integration tests (consumer kill, revoke race, redelivery after purge) in
  `tests/integration/progress/test_evidence_delivery.py`

### Phase 4: Scenarios

- [ ] T030 [US1] `LearnerProgress`, `F`, `ApplyEvidence`, `Purge` in `src/arkacademy/progress/domain/progress.py`
  (FR-LRN-2, FR-LRN-3)
- [ ] T031 [US3] Consumer with gate lock in `src/arkacademy/progress/application/consumer.py` (FR-LRN-1, LRN-D5)
- [ ] T032 [US4] `due_reviews` in `src/arkacademy/progress/application/queries.py` (FR-LRN-4)
- [ ] T033 [US5] Progress view route and screen in `web/` (FR-LRN-6)
- [ ] T034 Purge on `family.deletion` (FR-LRN-5)

### Final phase

- [ ] T090 Nightly outbox-versus-processed audit (SC-LRN-2)

## Done

Nothing yet.

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `progress/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
