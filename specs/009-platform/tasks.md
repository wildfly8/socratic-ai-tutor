---
description: "Tasks of the platform context"
---

# Tasks: Platform

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T001 `pyproject.toml` (uv, ruff, mypy strict for domain and application, pytest, Hypothesis profiles `ci` and `deep`,
  mutmut paths) and the `src/arkacademy/` layout (FR-PLT-1)
- [ ] T002 [P] `infra/compose.dev.yml`: PostgreSQL 16, collector, API, voice gateway
- [ ] T003 [P] `.github/workflows/change-gate.yml` (FR-PLT-2)
- [ ] T004 [P] `.github/workflows/nightly.yml` and `release.yml`
- [ ] T005 Import contracts in `pyproject.toml` (FR-PLT-4): domain purity, context independence, `tutoring-speech`, model
  SDK confinement, child-data repositories with `GateToken`
- [ ] T006 Migrator for per-context SQL in `src/arkacademy/platform/db/` (FR-PLT-9, PLT-D9)

### Phase 2: Foundational

- [ ] T010 Shared kernel `src/arkacademy/shared/`: ids, clock, event envelope, result types, child-data value types (the
  lexicon module with `003` T010)
- [ ] T011 Outbox relay in `src/arkacademy/platform/outbox/` with tests for at-least-once delivery, retries and the
  dead-letter table (FR-PLT-10)
- [ ] T012 Model gateway in `src/arkacademy/platform/model_gateway/` with record and replay (FR-PLT-5)
- [ ] T013 Telemetry in `src/arkacademy/platform/telemetry/` and the collector configuration in `infra/` (FR-PLT-6)

### Phase 3: Invariant evidence (tests first)

- [ ] T021 [P] PLT-P2 evidence: property suite over two households with siblings, mutants `mu-1`…`mu-4`, forced-RLS
  integration tests, the canary sweep and the migration lint in `tests/integration/platform/test_learner_isolation.py`
- [ ] T020 [P] PLT-P1 evidence: property suite with generated child-data values, mutants `mu-1`…`mu-4`, canary-audit
  integration test through a real collector in `tests/integration/platform/test_telemetry_redaction.py`

### Phase 4: Evidence tooling

- [ ] T030 `tools/mutation_gate.py`: per-package thresholds from `pyproject.toml`, the reviewed equivalent-mutant file
  (FR-PLT-3)
- [ ] T031 `tools/curated_mutants.py`: apply each `tests/mutants/<ID>/mu-n.patch` in a temporary worktree, run the tests
  marked with the invariant, require failure (FR-PLT-3)
- [ ] T032 `formal/<context>/run.sh`: Apalache (`--init=IndInv --inv=IndInv --length=1`, `--init=Init --inv=IndInv
  --length=0`) and TLC in containers; CI job when `formal/` changes (FR-PLT-3)
- [ ] T033 `tools/check_invariants.py --code`: every invariant has tests marked `pt-init`, `pt-step`, `pt-trace`, `unit`,
  `integration` and a patch per listed curated mutant (FR-PLT-3)

### Phase 5: Environments and deploy

- [ ] T040 Environments dev, staging, pilot (in a Korean region) and secrets per process; blocked on PLT-Q1 (the owner
  names AWS or Google Cloud, Seoul)
- [ ] T041 Deploy job with the release-gate check (EVL-P1) and the owner's approval step; the pilot accepts only the job's
  identity (FR-PLT-7)
- [ ] T042 Backups with point-in-time recovery and the monthly restore drill (FR-PLT-9, SC-PLT-3)
- [ ] T043 Web build with a licence check (constitution, Dependency Rules)

### Final phase

- [ ] T090 Cost exports per route, processor, lesson and active learner-month for `008` SC-OUT-9 (PLT-D14)
- [ ] T014 Scope types, RLS helpers and the migration lint in `src/arkacademy/platform/scope/` and `db/` (FR-PLT-11,
  PLT-D12)
- [ ] T015 The processor registry and the startup endpoint check in `src/arkacademy/platform/processors/` (FR-PLT-12,
  PLT-D13)
- [ ] T016 Inference geography per route in the model gateway (FR-PLT-5): `inference_geo: "us"` per PLT-D11 (decided
  2026-11-27)

## Done

- [x] 2026-11-27 T000 Spec Kit v1.4.5 installed with the Claude integration and bash scripts; constitution 1.0.0;
  templates for bounded contexts and invariants; `tools/check_invariants.py` (artifact mode) with its self-tests, passing
  on the nine contexts' specs

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Change gate green; mutmut ≥ 80 % on `platform/telemetry`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
