# Plan: Platform

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-27 (PLT-2026-11-27)

## Decisions in force

The decisions PLT-D1 to PLT-D10 are in [spec.md](./spec.md).

## How the code realises the spec

```text
pyproject.toml                 # uv; ruff; mypy; pytest; hypothesis profiles (ci, deep); mutmut paths; import-linter contracts
src/arkacademy/shared/         # ids, clock, events (envelope), result types, lexicon (semantics: 003), child-data value types
src/arkacademy/platform/
├── model_gateway/             # FR-PLT-5 (the only importer of the Anthropic SDK)
├── telemetry/                 # FR-PLT-6, PLT-P1
├── outbox/                    # FR-PLT-10
├── db/                        # connection pool, transaction helper, migrator (per-context SQL)
└── config/                    # settings, startup validation (PLT-P1 S4)
tools/                         # check_invariants.py, mutation_gate.py, curated_mutants.py
formal/<context>/              # TLA+ models and run.sh
infra/                         # Dockerfiles, compose for dev, deploy scripts, collector config
.github/workflows/             # change-gate.yml, nightly.yml, release.yml
```

**The change gate** (`change-gate.yml`): ruff → mypy → import-linter → `tools/check_invariants.py` → unit and property
tests (CI profile) → integration tests (PostgreSQL service container) → golden T0, T1 → mutmut on changed domain modules
→ `tools/mutation_gate.py` → `tools/curated_mutants.py` for the invariants whose modules changed → formal runs when
`formal/` changed.

**Hypothesis profiles**: `ci` (200 examples per property, stateful runs of 50 steps, derandomized with a printed seed on
failure) and `deep` (nightly: 5000 examples, 200 steps).

**Model gateway** (FR-PLT-5): per route a configuration (model, effort, timeout, output schema, cache breakpoints,
fallbacks); refusals and timeouts are typed results, never exceptions; record and replay keyed by a hash of the request;
cost per route recorded for `008` SC-OUT-9.

## Technical context

**Language/runtime**: Python 3.12 (uv); Node for the web build only · **Storage**: PostgreSQL 16 · **Testing**: pytest,
Hypothesis, mutmut, import-linter, Apalache and TLC for formal models · **Constraints**: change gate ≤ 15 minutes; no child
data in telemetry; US region

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| PLT-P1 | `telemetry/`, `shared` child-data types, collector config, startup validation | random emissions with child-data values | `mu-1`…`mu-4` | canary audit through a real collector | — |

## Constitution check

- [x] No child data in telemetry; zero-retention model terms; US region (I)
- [x] Context created on the owner's request of 2026-11-27 (II)
- [x] The evidence gate enforces principle III; PLT-P1 has its proof and evidence (III)
- [x] One model gateway with timeouts and typed failures (IV)
- [x] Outbox relay at least once with idempotent handlers (V)
- [x] CI runs golden T0/T1 on every change, T2/T3 before releases (VI)
- [x] No vision infrastructure (VII); OpenTelemetry with redaction (VIII); a monolith and one database (IX)

## As built and measurements (newest first)

### 2026-11-27 · PLT-2026-11-27

Spec Kit v1.4.5 (`specify init --here --integration claude --script sh`): Claude skills in `.claude/skills/speckit-*`,
bash scripts in `.specify/scripts/bash/`, templates rewritten for bounded contexts and invariants.
`tools/check_invariants.py` checks the artifacts (proof elements and evidence of every invariant, the registry, the
tasks, the golden ids, the mirrored relations); it passes on this commit's specs.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
