# Plan: Platform

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-29 (PLT-2026-11-29)

## Decisions in force

The decisions PLT-D1 to PLT-D22 are in [spec.md](./spec.md); PLT-D16 to PLT-D22 were added when the platform was built.

## How the code realises the spec

```text
pyproject.toml                 # uv; ruff; mypy (the flags of --strict on domain, application, contracts, shared, platform); pytest; mutmut paths;
                               # the change gate's strict paths and lint record; import contracts are in .importlinter
src/arkacademy/shared/         # ids, clock, events (envelope), result types, scopes, lexicon (semantics: 003), child-data value types
src/arkacademy/platform/       # layered like every context (PLT-D18)
├── domain/                    # pure: telemetry (allow-list by shape, error summaries), collector configuration, production checks,
│                              #   scoped (scope helpers, reference models), rls (the lint), roles, migrations (plan, destructive
│                              #   statements, role statements), outbox, model, routes, wire (the Messages API), recording
├── application/               # Telemetry, the migrator, the outbox relay, the model gateway (Gateway, SyncGateway, Routes, ledger, record
│                              #   and replay), the processor registry check, scope transactions
├── adapters/                  # exporters; PostgreSQL: catalog, migration store and the `migrate` command, outbox store, registry;
│                              #   the Messages API over httpx; fakes; recordings; migrations/0001_platform.sql
├── contracts/                 # what contexts import: ModelPort, TelemetryPort, OutboxHandler, scope helpers, processors (flat re-exports)
└── model_gateway/             # the façade: build_gateway, build_sync_gateway (refuses where a capturing integration is on)
tools/                         # check_invariants.py, run_mutants.py, run_mutmut.py, make_mutant.py, gate.py
formal/<context>/              # TLA+ models (the runner is not built: T032)
infra/                         # not built: Dockerfiles, compose for dev, collector configuration, deploy scripts (T002, T013b, T040)
.github/workflows/             # change-gate.yml, nightly.yml, release.yml
```

**The change gate** (`python3 tools/gate.py`, run as it is by `change-gate.yml`; PLT-D22): ruff → mypy → import-linter →
`tools/check_invariants.py` (artifact mode, then code mode for the changed contexts) → the tools' own tests → every test with the CI
profile and a PostgreSQL 16 (a run that skipped the integration tests for want of it fails) → `tools/run_mutants.py` for the invariants
of the changed contexts; mutmut on the changed contexts is a second job (`--mutation`); the formal runs and the golden scenarios are not
wired. Lint debt of the contexts written before the gate is recorded per directory in `pyproject.toml` and may only go down; the platform
and the shared kernel allow none. A change to the shared kernel, the tools, the test support, `.importlinter` or `pyproject.toml`
counts as a change to every context.

**Hypothesis profiles** (`tests/conftest.py`, not the platform's): `default` (100 examples), `ci` (500) and `mutants` (200, derandomized)
exist; `deep` (nightly: 5000 examples) is to be registered (T048), and the gate refuses an unregistered profile with a message. The
platform's state machines are bounded in the test files (40 runs of 20 to 25 steps).

**Model gateway** (FR-PLT-5): per route a configuration (model, effort, timeout, output schema, cache breakpoints,
fallbacks, inference geography, processor entry); refusals and timeouts are typed results, never exceptions; record and
replay keyed by a hash of the request; cost per route, processor and active learner-month recorded for `008` SC-OUT-9.

**Isolation sweep** (with every release): the T1 suite runs two synthetic households (one with siblings) whose child
values are canaries; a sweep of every schema, of the recorded prompts and of the telemetry backend finds no foreign canary
(PLT-P2, SC-PLT-6). As built, the sweep is `platform.adapters.pg_catalog.sweep`, which finds each canary in the rows of its own child
only, run by `tests/integration/platform/test_learner_isolation.py` against every context's real migrations as a role that does not
bypass row-level security; the golden scenarios GS-PRIV-01 and GS-PRIV-02 are 007's.

## Technical context

**Language/runtime**: Python 3.12 (uv); Node for the web build only · **Storage**: PostgreSQL 16 · **Testing**: pytest,
Hypothesis, mutmut, import-linter, Apalache and TLC for formal models · **Constraints**: change gate ≤ 15 minutes; no child
data in telemetry; a region in Korea for storage and services; model inference per PLT-D11

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| PLT-P1 | `platform/domain/telemetry.py` (allow-list by shape, summaries), `shared/childdata.py`, `domain/collector.py`, `domain/production.py`, `adapters/exporters.py` | random emissions with child-data values, a vendor's own spans and logs, any environment, a gateway call, a relay delivery | `mu-1`…`mu-4` | canary audit on the real migrator, registry, gateway and relay on PostgreSQL with a simulated collector (the real collector is T020b) | — |
| PLT-P2 | `platform/domain/{scoped,rls,roles}.py`, `application/scope.py`, `adapters/pg_catalog.py`, the contexts' repositories and policies, `LearnerContext` (001), caches, the migration lint | two households with siblings sharing two tablets, sessions, caches, the repository's reference model, the realizer's context, reports, migrations | `mu-1`…`mu-4` | forced RLS as a role that does not bypass it, the canary sweep of every schema, of prompts and of telemetry, the real SQL without the lint | — |

## Constitution check

- [x] No child data in telemetry; zero-retention model terms; storage in Korea, transfers abroad only as disclosed; learner isolation (I)
- [x] Context created on the owner's request of 2026-11-27 (II)
- [x] The evidence gate enforces principle III; PLT-P1 has its proof and evidence (III)
- [x] One model gateway with timeouts and typed failures (IV)
- [x] Outbox relay at least once with idempotent handlers (V)
- [x] CI runs golden T0/T1 on every change, T2/T3 before releases (VI)
- [x] No vision infrastructure in the pilot build, only the gate flag (VII); OpenTelemetry with redaction (VIII); a monolith and one database (IX)
- [x] Partner capabilities behind adapters with configuration hashes and benchmarks; costs measured per learner-month, not estimated (X)

## As built and measurements (newest first)

### 2026-11-29 · PLT-2026-11-29

**Built** (see `tasks.md`): the evidence of PLT-P1 and PLT-P2, `tools/gate.py`, the three workflows, the lint's policy shapes and the
roles bootstrap, the notice for policies opened by another setting.

**Tests of the platform and the shared kernel**: @@TESTS@@. The integration tests need PostgreSQL 16 (`tests/pg.py`'s throwaway server)
and skip without it; the gate fails a run that skipped them.

**Curated mutants** (`python3 tools/run_mutants.py --only PLT-P1 --only PLT-P2`): @@MUTANTS@@.

**Mutation** (`python3 tools/run_mutmut.py platform`, domain >= 90 %, application >= 80 %): @@MUTMUT@@

**Lint and types**: ruff reports nothing on `src/arkacademy/{platform,shared}` and on the platform's and the kernel's tests, and mypy
(`--strict` flags) nothing on `platform` and `shared`. The contexts written before the gate carry @@LINT@@ (recorded in
`pyproject.toml`; the gate lets them only go down).

**Defects the evidence and the real migrations found** (each amended in the spec, none weakening an invariant): the lint counted a policy
`USING (true)` as protection; the destructive-statement check refused `008-outcomes` 0001 for a trigger that forbids truncation and for
a stored function's body (only what applying a migration runs counts now); the property tests found that a vendor's trace or metric had
been given a log body by the generator (a defect of the test's model, fixed there); the migrator's own PostgreSQL test of the real
migrations caught the roles `005-safety` creates (PLT-D16).

**Found in the other contexts and the shared tree, to be decided by their owners** (none changed here): `008-outcomes` opens rows by
`app.role = 'ops'` (PLT-Q9); `progress` and `outcomes` grant the application role nothing (PLT-Q8); `005-safety` still creates the roles
(T045); every `KNOWN_GAPS` entry of `family` is stale (T046); `.importlinter` has no `tutoring-speech` or `GateToken` contract (T005);
`tests/pg.py`'s `pg_database` never drops its databases, so that the whole suite leaves about 1.3 GB in the throwaway server and
the session's cleanup takes minutes (the platform's integration tests override it in their own `conftest.py` and drop theirs), and a
runner that kills pytest leaves the server running.

**Not built**: see section 3 of `spec.md` (the real collector, the OpenTelemetry SDK exporter, infra, environments and deploy, cost
exports, the formal runner, the golden scenarios of the gate and the nightly, a dead-letter tool, the `deep` profile).

### 2026-11-28 · PLT-2026-11-28

The shared kernel was checked and completed; telemetry, the migrator, the outbox relay, the model gateway with record and replay, the
processor registry and the scope helpers were built with their unit tests, and the contexts' real migrations were applied by the
migrator on PostgreSQL 16.

### 2026-11-27 · PLT-2026-11-27 b

`tools/check_invariants.py` passes on the ten contexts' specs after the strategy amendment: 53 invariants (39 aggregate,
14 process), 183 curated mutants, 60 golden scenarios, every relation mirrored (`010-vision` included); its own 19 tests
pass. No product code yet.
### 2026-11-27 · PLT-2026-11-27

Spec Kit v1.4.5 (`specify init --here --integration claude --script sh`): Claude skills in `.claude/skills/speckit-*`,
bash scripts in `.specify/scripts/bash/`, templates rewritten for bounded contexts and invariants.
`tools/check_invariants.py` checks the artifacts (proof elements and evidence of every invariant, the registry, the
tasks, the golden ids, the mirrored relations); it passes on this commit's specs.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
