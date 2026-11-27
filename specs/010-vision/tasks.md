---
description: "Tasks of the vision context (gated)"
---

# Tasks: Vision

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III). Nothing here is in the pilot build; the PoC
tasks belong to the parallel technical track.

## Open tasks

### Phase 1: Setup (technical PoC track)

- [ ] T001 Package skeleton `src/arkacademy/vision/{domain,application,adapters}/__init__.py`; the closed `ObservationKind`
  enumeration (VIS-D3)
- [ ] T002 [P] Processor entry for Nuance Lab in the registry (`009-platform`); a data processing agreement before any
  recording is sent (VIS-Q1)

### Phase 2: Foundational

- [ ] T010 Partner payload generators and the `VisionSession` state machine in `tests/property/vision/strategies.py`

### Phase 3: Invariant evidence (tests first)

- [ ] T020 [P] VIS-I1 evidence: property suite over partner payloads, mutants `mu-1`…`mu-3`, recorded-shape integration
  test and import contract in `tests/property/vision/test_observation_language.py`
- [ ] T021 [P] VIS-I2 evidence: property suite with outages, mutants `mu-1`…`mu-3`, canary-image container audit in
  `tests/integration/vision/test_ephemeral_frames.py`
- [ ] T022 [P] VIS-P1 evidence: protocol property suite with revocations, scope changes, fences and gate changes, mutants
  `mu-1`…`mu-3`, revocation-race integration test in `tests/integration/vision/test_capture_guard.py`

### Phase 4: The PoC (technical track, December–January)

- [ ] T030 [US1] The anti-corruption layer `src/arkacademy/vision/adapters/nuance.py` (VIS-I1); blocked on VIS-Q1
- [ ] T031 [US1] The offline harness and the capability-benchmark definitions with `007` (FR-VIS-5, VIS-D7, EVL-I6);
  recordings blocked on VIS-Q2 (adult actors first)
- [ ] T032 [P] The alternative provider or on-device model in the same harness (VIS-D2; VIS-Q3)
- [ ] T033 Capability report with go or no-go for `008`'s experiment (SC-VIS-1)

### Later (only if `008`'s experiment admits vision)

- [ ] T040 [US4] [US5] The vision route in the voice gateway, the client camera with its indicator and one-tap off, cues
  to `001` (FR-VIS-4, FR-VIS-6, VIS-D8); an amendment of `001` adds its signal non-interference invariant (`001` T095)

## Done

Nothing yet.

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `vision/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets, no real child data and no images committed
