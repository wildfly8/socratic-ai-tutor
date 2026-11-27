---
description: "Tasks of the safety context"
---

# Tasks: Safety and guardrails

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T001 Package skeleton `src/arkacademy/safety/{domain,application,adapters,contracts}/__init__.py`
- [ ] T002 [P] Migration `src/arkacademy/safety/adapters/migrations/0001_safety.sql` (`policies`, `verdicts` without update
  grant, `incidents` with unique `source_event_id`, `notifications` with unique `(incident_id, channel)`)

### Phase 2: Foundational

- [ ] T010 Result types and generators (check outcomes, classifier `Ok`/`Err`, malformed outputs) in
  `tests/property/safety/strategies.py`

### Phase 3: Invariant evidence (tests first)

- [ ] T020 [P] SAF-I1 evidence: property suite, mutants `mu-1`…`mu-3`, grants integration test in
  `tests/property/safety/test_verdicts.py`
- [ ] T021 [P] SAF-I2 evidence: property suite with both classifiers, parser fuzzing, mutants `mu-1`…`mu-4`,
  fault-injection integration test in
  `tests/property/safety/test_fail_closed.py`
- [ ] T022 [P] SAF-I3 evidence: property suite, mutants `mu-1`…`mu-3` in `tests/property/safety/test_incident.py`
- [ ] T023 [P] SAF-P1 evidence: protocol property suite, mutants `mu-1`…`mu-3`, race and flaky-email integration tests in
  `tests/integration/safety/test_escalation.py`

### Phase 4: Scenarios

- [ ] T030 [US1] [US2] Input guard: floor, redaction, classifier in `src/arkacademy/safety/application/guards.py`
  (FR-SAF-1, FR-SAF-2)
- [ ] T031 [US4] [US5] Output guard: deterministic checks and classifier, fail closed (FR-SAF-3)
- [ ] T032 Pre-approval service for `003` and scripts (FR-SAF-5)
- [ ] T033 [US1] Incident consumer, notifier with retries and dead-letter, reviewer queue (FR-SAF-6, FR-SAF-7, SAF-D10)
- [ ] T034 Rule sets and safe-response scripts in `content/safety/`, reviewed (SAF-D9); blocked on SAF-Q3 for thresholds
- [ ] T035 [US7] [US8] Korean lexicons and redaction patterns in the floor, Korean safe-response scripts (SAF-D12,
  FR-SAF-8)
- [ ] T036 [US9] Grounding classifier and its calibration set (SAF-D11; SAF-Q5)
- [ ] T037 Korean notification adapter (business messaging or SMS) behind the anti-corruption layer (SAF-D7, SAF-D10;
  SAF-Q4)

### Final phase

- [ ] T090 Red-team corpus calibration report (SC-SAF-1) with `007-evaluation`

## Done

Nothing yet.

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `safety/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
