---
description: "Tasks of the platform context"
---

# Tasks: Platform

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T002 [P] `infra/compose.dev.yml`: PostgreSQL 16, collector, API, voice gateway (not built: there is no Docker in the development
  sandbox; the integration tests use the throwaway server of `tests/pg.py`)
- [ ] T005 Import contracts of FR-PLT-4 (`.importlinter` is the coordinator's file, not the platform's). The contracts that exist: layers,
  independence of contexts through `contracts`, vendors only in adapters, no model on the report path, the vision client. What FR-PLT-4 names
  and is not there, as of 2026-11-30: `tutoring-speech` has no vendor module to forbid, and the speech vendor is an open decision (`006` VOX-Q17; the Azure speech adapter is withdrawn, 2026-12-03); the rule that
  the speech port accepts only `SpeakableUtterance` is a type, checked by mypy on `tutoring.application.ports`; the `GateToken` rule is the
  static scan of `004`'s T042 (`tests/integration/family/test_processor_disclosure.py`), because an import contract cannot see a
  parameter. The `protected` contract for a speech-adapter module is withdrawn with the adapter; FR-PLT-4's wording is amended to the above
- [ ] T013b The OpenTelemetry SDK exporter adapter and the collector's configuration as a file under `infra/` (FR-PLT-6, PLT-Q2). Both wait:
  the backend is the owner's (PLT-Q2); `SpanRecord` carries no trace, span or parent id, so a trace of a turn needs a small design (ids from a
  port, nesting by the emitter) before an SDK is the batching worker behind `Exporter` (`opentelemetry-api` is in the lock; the SDK and the OTLP
  exporter are to be added after Dependency Rule 4: Apache-2.0, BSD-3-Clause, MIT); and no collector could be run here (the session's egress
  policy refuses `github.com` release downloads). What is known: the rendered configuration's options were checked against the processors'
  package documentation on 2026-11-29 (`redaction`, `transform`, OTTL `set`, `IsString`, `IsMatch`, `memory_limiter`), never run; the documentation
  names no span events, links, resource or scope attributes (A7 in `invariants.md`)
- [ ] T051 PLT-Q11: add `socratic_ai_tutor_auditor` (cross-learner, reads only) to `domain/roles.py` in the same change as to `APP_ROLES` of
  `tests/pg.py` (the coordinator's file), a case for it in `tests/integration/platform/test_learner_isolation.py`, and `domain/roles.py`'s tests;
  waits for the coordinator's word, because the two lists must be equal (`tests/infra/test_app_roles.py`)
- [ ] T047 Decide PLT-Q9 with `008-outcomes`: a policy opened by `app.role = 'ops'` is a notice (`setting-bypass`); a role would be
  refused by nothing, and the lint can refuse the setting by one constant

### Phase 3: Invariant evidence (tests first)

- [ ] T020b PLT-P1 integration: the canary audit through a real collector (the OpenTelemetry Collector with its `redaction`
  processor in a container; SC-PLT-2's own wording), once T002 and T013b exist

### Phase 4: Evidence tooling

- [ ] T030b A reviewed file of equivalent mutants with their reasons for `tools/run_mutmut.py` (FR-PLT-3, amended PLT-2026-11-29)
- [ ] T032 `formal/<context>/run.sh`: Apalache (`--init=IndInv --inv=IndInv --length=1`, `--init=Init --inv=IndInv
  --length=0`) and TLC in containers; CI job when `formal/` changes (FR-PLT-3; not built: no containers in the development sandbox)

### Phase 5: Environments and deploy

- [ ] T040 Environments dev, staging, pilot (in the region the owner names, PLT-D32) and secrets per process; blocked on PLT-Q1 (the owner
  names the provider and the region); with the application's login accounts and the grants of `progress` and `outcomes` (PLT-Q8)
- [ ] T041 Deploy job with the release-gate check (EVL-P1) and the owner's approval step; the pilot accepts only the job's
  identity (FR-PLT-7); the check itself is `tools/gate.py --check-verdict`, run by `release.yml` (PLT-Q6)
- [ ] T042 Backups with point-in-time recovery and the monthly restore drill (FR-PLT-9, SC-PLT-3)

### Final phase

- [ ] T053 The process entry points of the composition root: its library part (the table, the handlers, `wire_relay`, `wire_scheduler`,
  `profile_problems`, `run_api`) is built (T094); what is missing is one entry point per process (`api`, `voice-gateway`) that reads its
  environment (`require_safe_environment`), connects as the application's login, checks the registry (`ensure_startup`), registers the
  consumers and the jobs in the order of `plan.md`'s "How a process starts" and runs the loops until a stop event; it waits for the
  environments (T040) and the first registry rows (PLT-Q5), and the voice gateway does the same for itself (`006` T001)
- [ ] T054 Decide with `005`, `006` and `008` whether the platform provides a shared synchronous unit of work (a `Tx` with a role, a scope and a lock
  timeout over an asyncpg pool) or the contexts keep `family`'s `PgTx` pattern; `scoped_transaction` is the async primitive that exists

## Done



- [x] 2026-12-03 T043 (reconciled, PLT-2026-12-03 b: read from the gate and `web/package.json`, the gate's tests run) Web build with a licence check: `npm run build` (`tsc --noEmit && vite build`) and the licence walk `web/tools/check-licences.mjs` (`npm run licences`, part of `npm run check`) are steps of the change gate when `web/**` changes (T091), and `tests/architecture/test_web_licences.py` runs it on the real install and on invented packages that it must refuse; what is left of the web is images and serving (T002, T040)
- [x] 2026-11-30 T052 Scheduled jobs (FR-PLT-15, PLT-D26): `domain/schedule.py` (`Every`, `Daily`, `Weekly`, `latest_slot`, `next_slot`, DST gaps and folds),
  `application/jobs.py` (`Job`, `Scheduler.run_due` and `serve`, retries by the relay's policy, timeouts, cancellation, takeover of a dead run by lease),
  `adapters/{memory_jobs,pg_jobs,jobs_admin}.py` and `0004_platform_jobs.sql` (`public.job_runs`, keyed by job and slot), `contracts/jobs.py`; tested
  in memory and on PostgreSQL, with a 250-step differential between the two for four seeds and a race of two schedulers on separate connections
  that the table settles; the span `job.run` and the metric `job.runs` join the telemetry registries
- [x] 2026-11-30 T090 Cost exports (FR-PLT-13, PLT-D25), narrowed: the cost lines of the local days by route, processor and category in micro-dollars
  for `008`'s `CostExports` (`domain/costs.py`, `application/costs.py`, `adapters/{memory_costs,pg_costs,costs_admin}.py`, `0003_platform_costs.sql`,
  `contracts/costs.py`): the ledger hands its counts over by the hour and `UsageRecorder` stores them (and flushes every minute and as it stops);
  the model's lines are measured, the other categories are entered from invoices (`costs_admin enter --usd`); unpriced replies are counted apart;
  tested in memory and on PostgreSQL against each other, as the application's role, and through the command. *Not built, by design*: a cost per lesson
  (the division by `008`'s own counts) and per active learner-month (`008`'s, OUT-D18); an automatic import of invoices

- [x] 2026-11-30 T050 The application's grants on the platform's own tables (PLT-D24): `0002_platform_grants.sql`; `outbox_grants(schema)` for a
  context's standard outbox (`contracts.outbox`; `004`'s real migration is its check); `tests/integration/platform/test_platform_grants.py` runs the
  relay, the dead-letter command and the registry's loader as `socratic_ai_tutor_app` on every context's real migrations (it failed with `permission
  denied for table outbox_deliveries` before the migration existed) and shows that no other role, and the application for nothing but what 0002 grants,
  touches the tables; the four tests that assumed one platform migration read the number from the files
- [x] 2026-11-30 T048 The Hypothesis profile `deep` (5000 examples, no deadline, `too_slow` suppressed) is registered in `tests/conftest.py` by the
  coordinator, whose file it is. The gate's check of a named profile is the same for every profile (`profile_registered` reads the file), so
  `python3 tools/gate.py --profile deep` and the nightly's `deep` job start instead of stopping with a message, and the message stays for a
  profile that nothing registers (a typo); `tests/unit/platform/test_gate.py` reads the real file for `default`, `ci`, `deep` and `mutants` and
  runs the gate's tests step with `--profile deep` on a fake runner, and its synthetic-file case no longer uses `deep` as its example
- [x] 2026-11-30 T045 The role-exemption list is deleted: `005-safety`'s migration has no role statement any more (its `CREATE ROLE` block went
  with the integration agent's step 3b) and `role_statements` finds none in any migration the repository holds; `migrate` has no `role_gaps`
  argument and refuses any role statement of a context's migration (PLT-D16); a unit test scans every real migration
- [x] 2026-11-30 T046 The known-gap list is empty: `004-family`'s `0001_family.sql` locks its ten tables and `family.households` (forced
  row-level security, scoped policies) and the migrator accepted every context's real migrations with no exemption (run by the integration
  agent, by the family follow-up and here); `KNOWN_GAPS` stays as an empty mapping only because `tests/integration/family/test_postgres_rls.py`
  imports it (delete the name with that import); `family.outbox` has no policy by design (`004` FAM-Q8, T048: it names no child). The notifier's
  and the purge's cross-child behaviour is tested on a table of the platform test's own, so that no context's grants are assumed
  (`004`'s T049 may narrow the notifier without touching this test)
- [x] 2026-11-30 T049 `tests/pg.py`'s ruff finding (SIM105) was fixed by the coordinator: no record for `tests` was ever added to the gate
- [x] 2026-11-29 T044 The dead letters' command (`platform/application/deadletters.py`, `adapters/pg_deadletters.py`, `adapters/outbox_admin.py`:
  `dead`, `requeue`): what is dead now with its latest burial, a delivery put back as pending and due with one attempt and its row opened
  again under the relay's lock order, a request that names a row or says `--all`, no payload, times in Pacific time; tested in memory and on
  PostgreSQL, with a differential between the two (PLT-D23)
- [x] 2026-11-29 T003 and T004 finished (PLT-D22 amended): the gate measures mutation per package whose own code or tests changed, the shared kernel
  included; a server that would not start fails the tests step; PostgreSQL 16 in both mutation jobs; `uv lock --check` before the install; a push
  to `main` is not cancelled; the release check fails an unsigned verdict unless the owner started the run; the nightly's header says the schedule
  is the owner's decision (PLT-Q10); the three files pass the GitHub workflow schema and `actionlint`
- [x] 2026-11-29 T001 `pyproject.toml`: ruff (rules E, F, W, I, B, UP, SIM, RUF, BLE; line length 140, which tests may exceed), mypy with
  the flags of `--strict` on `*.domain`, `*.application`, `*.contracts`, `socratic_ai_tutor.shared` and `socratic_ai_tutor.platform`, the record of
  lint debt and the strict paths of the gate (`[tool.socratic_ai_tutor.gate]`), the dependencies `asyncpg` (Apache-2.0) and `pyyaml` (MIT);
  Hypothesis profiles `default`, `ci` (500 examples), `deep` (5000; T048) and `mutants` are in `tests/conftest.py`; the mutmut
  paths and the `src/socratic_ai_tutor/` layout existed. `uv lock` was run once
- [x] 2026-11-29 T003 `.github/workflows/change-gate.yml`: `python3 tools/gate.py` on every push to `main` and every pull request, with
  PostgreSQL 16 and the web client's packages, and a second job for mutation on the changed contexts; read-only token, no environment, no
  secret (checked by `tests/unit/platform/test_workflows.py`); golden T0 and T1 are not wired (007's runner)
- [x] 2026-11-29 T004 `.github/workflows/nightly.yml` (the gate with the deep profile on every context; mutation of every context and of
  the shared kernel) and `release.yml` (started by hand: checks the evaluation verdict for a digest, fails closed while its signature
  cannot be verified: PLT-Q6; no deploy step, no environment, no secret); golden T2 and T3 are not wired
- [x] 2026-11-29 T006 The migrator: `platform/application/migrator.py` with the plan (`domain/migrations.py`: names, checksums, order,
  history, destructive statements, role statements), the PostgreSQL store (`adapters/pg_migrations.py`, one transaction per
  migration, an advisory lock) and the command (`python -m socratic_ai_tutor.platform.adapters.migrate`, `SOCRATIC_AI_TUTOR_DATABASE_URL`); PLT-D9,
  PLT-D12, PLT-D16, PLT-D17. Every context's real migrations apply on PostgreSQL 16
- [x] 2026-11-29 T010 Shared kernel `src/socratic_ai_tutor/shared/` verified and completed: ids, clock, event envelope, results, child-data
  types, scopes, lexicon (semantics: 003). What changed: typing and lint only, no behaviour (`childdata._value` annotated,
  `__reduce__` is `NoReturn`, `__eq__` returns a `bool`; the id generator's parameters typed; `datetime.UTC`); strict mypy and ruff pass.
  Found, not changed: `specs/README.md` lists `Observation` in `shared.childdata` and `010-vision` defines its own; `EventEnvelope` has no
  `cmd_id` and `001`'s contract has one
- [x] 2026-11-29 T011 Outbox relay (`platform/application/relay.py`, `domain/outbox.py`, `adapters/pg_outbox.py`, the contract in
  `platform/contracts/outbox.py`): at-least-once per handler, `FOR UPDATE SKIP LOCKED`, backoff, dead letters of codes only, two relays,
  crashes; tested in memory and on PostgreSQL against each other, and wired to `progress`'s real consumer (PLT-D20)
- [x] 2026-11-29 T012 Model gateway (`platform/domain/{model,routes,wire,recording}.py`, `application/model_gateway.py`,
  `adapters/{anthropic_http,fake_model,model_recordings}.py`, façade `platform/model_gateway/`): `ModelPort`, typed failures and timeouts,
  the Messages API over `httpx` on an injected transport, no SDK, record and replay, `ScriptedModel` and `ScriptedTransport` for the
  contexts' tests, a contract test on documented-shape fixtures and a live smoke test (`ANTHROPIC_LIVE=1`, synthetic text only) (PLT-D21)
- [x] 2026-11-29 T013 (the telemetry itself) `platform/domain/telemetry.py`, `application/telemetry.py`, `adapters/exporters.py`,
  `domain/collector.py`, `domain/production.py`: the allow-list by shape, summaries of errors, the bridge for libraries' loggers, JSON
  lines, the collector's configuration rendered and checked, startup validation (PLT-D19); the SDK exporter and the file under `infra/` are T013b
- [x] 2026-11-29 T014 Scope helpers (`platform/domain/scoped.py`, `application/scope.py`: `bind_row`, `ScopedValue`, `require_scope`,
  `ScopedCache`, `ScopedRows`, `scoped_transaction`, `assert_rls_enforced`), the row-level-security lint (`domain/rls.py`,
  `adapters/pg_catalog.py`), the roles (`domain/roles.py`) (PLT-D12, PLT-D16, PLT-D17)
- [x] 2026-11-29 T015 The processor registry and the startup endpoint check (`platform/application/processors.py`,
  `adapters/pg_registry.py`, `public.processor_registry` with its immutability trigger), content-addressed by `family.contracts.entry_hash`;
  no entry is inserted (PLT-Q5)
- [x] 2026-11-29 T016 Inference geography per route: `Route` accepts `us` only, the request carries `inference_geo: "us"`, a reply from
  elsewhere is a `geo_mismatch` failure (PLT-D11, withdrawn 2026-12-03 with the Korean pilot: the behaviour stays as the build's one geography under
  PLT-D33, and the residency is the owner's, PLT-Q16)
- [x] 2026-11-29 T020 PLT-P1 evidence: the property suite, mutants `mu-1` to `mu-4` (all killed), the canary audit on real components with a
  simulated collector (the real collector is T020b)
- [x] 2026-11-29 T021 PLT-P2 evidence: the property suite over two households with siblings, mutants `mu-1` to `mu-4` (all killed), the
  forced-RLS integration tests on PostgreSQL as a role that does not bypass it, the canary sweep and the migration lint
- [x] 2026-11-29 T030 (reconciled, `tools/run_mutmut.py` exists) The kill score per package, thresholds 90 % domain and 80 % application as
  arguments; `tools/mutation_gate.py` is not written (what is left, the reviewed equivalent mutants, is T030b)
- [x] 2026-11-29 T031 (reconciled, `tools/run_mutants.py` exists) Each `tests/mutants/<ID>/mu-n.patch` is applied in a temporary copy, the
  tests marked with the invariant run, and a mutant that survives fails the run; `tools/curated_mutants.py` is not written. `tools/gate.py`
  runs it for the contexts a change touches
- [x] 2026-11-29 T033 (reconciled, `tools/check_invariants.py --code` exists) Every invariant has tests marked `pt-init`, `pt-step`,
  `pt-trace`, `unit`, `integration` and a patch per listed curated mutant; `tools/gate.py` runs it for the changed contexts

- [x] 2026-11-27 T000 Spec Kit v1.4.5 installed with the Claude integration and bash scripts; constitution 1.0.0;
  templates for bounded contexts and invariants; `tools/check_invariants.py` (artifact mode) with its self-tests, passing
  on the nine contexts' specs

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Change gate green; mutmut ≥ 80 % on `platform/telemetry`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real learner data committed

## Phase 7: Convergence

*Convergence of 2026-12-02, minus its group tasks, removed 2026-12-03 (PLT-2026-12-03: T093 and T095, the group parts of T091, T094, T096 to T098) (speckit-converge, constitution 1.2.0): what is not yet a task, found by reading spec.md, plan.md, invariants.md and tasks.md against `src/socratic_ai_tutor/platform`, `src/socratic_ai_tutor/shared`, `tools/gate.py`, `.github/workflows`, `pyproject.toml`, `web/` and `tests/*/platform`. Not repeated here because another context's convergence carries it: golden T0 and T1 on every change and the `tests/golden` mapping in `changed_contexts` (`007` T091), the endpoint of `005`'s `CLAUDE_ENTRY` (`005` T092), the voice gateway's static handler (`006` T095). Tasks marked `(owner)` are the owner's words and are not work for an agent.*

*Reconciled 2026-12-03 b (PLT-2026-12-03 b), by reading the code and running the gate's, the workflows' and the composition's own tests (109 passed) and the gate's `ruff` and `mypy` steps: T091, T094, T096 and T098 are done; T092 is re-measured and open; T097 is amended. Phase 8 follows.*

- [x] T091 HIGH **Done (read from the code and the workflow on 2026-12-03 b)**: the `web` step of `tools/gate.py` runs `npm run check` (`tsc`, vitest, the licence walk) and `npm run build` when `web/**` or `tests/e2e/**` changes or git cannot say; the browser tests of the three pages run in the `tests` step and a skip of them (`BROWSER_SKIP`) fails such a change; `change-gate.yml` sets up node, runs `npm ci` and installs Chromium; `playwright` is a pinned devDependency of `web/package.json` (1.65.1) whose licence the walk checks. As written: Make the change gate run the web client: add steps to `tools/gate.py` and `change-gate.yml` that run `npm run typecheck`, `npm test` (vitest, about 930 tests), `npm run licences` and `npm run build` in `web/` when `web/**` changes, and the browser tests (`tests/e2e/test_talk_screen.py`, `test_portal.py`: about 140 tests that skip silently when `playwright` cannot be required from node or Chromium is missing); declare `playwright` as a pinned devDependency of `web/package.json` (its licence checked by `check-licences.mjs`), install Chromium in the workflow, and count a skip of those tests as a gate failure for a change under `web/`, as the PostgreSQL skips are. Today neither `tools/gate.py` nor any workflow runs `tsc` or `vitest` (the workflow only does `npm ci --ignore-scripts`), and the only web check that runs is the licence walk of `tests/architecture/test_web_licences.py`. Closes `006` T045 per Constitution Quality Gates (unit and property tests on every change; TypeScript is a primary language), FR-PLT-2, PLT-D22 (partial)
- [ ] T092 HIGH Bring `.venv/bin/python tools/gate.py --only ruff,mypy` back to green without raising any record (PLT-D22: records only go down). **Re-measured 2026-12-03 b** (that command, nothing else): ruff fails with 383 findings, 11 over the records. Ten findings lie in strict paths, all E501 or I001, and most are lines that the rename of the brand made longer than 140 characters: `src/socratic_ai_tutor/platform/adapters/costs_admin.py:13`, `platform/adapters/outbox_admin.py:7`, `platform/domain/telemetry.py:96`, `tools/gate.py` lines 25, 128 and 188, `evaluation/application/harness.py:23`, `evaluation/contracts/__init__.py` lines 26 and 48 and `tests/unit/evaluation/test_verdicts.py:3` (two are fixable with `--fix`); over their records: `src/socratic_ai_tutor/curriculum` 9 against 7, `src/socratic_ai_tutor/family` 4 against 2, `tests/contract/family` 1 against 0, `tests/integration/tutoring` 3 against 0. Records that can come down (the gate says so): `tests/integration/family` 21 to 15, `tests/property/curriculum` 22 to 20, `tests/property/family` 3 to 2, `tests/property/safety` 3 to 0, `tests/unit/curriculum` 8 to 7, `tests/unit/family` 15 to 3, `tests/unit/safety` 8 to 0. mypy passes within its records (100 findings). The platform's own three findings and `tools/gate.py`'s are this context's to clear (T116 names the comments, not these lines); each other owner clears its own, and this task checks the run and lowers the records that have fallen as `--print-baseline` prints them per PLT-D22, FR-PLT-1, Constitution Quality Gates (partial)
- [x] T094 HIGH **Done (read from the code, and `tests/integration/platform/test_composition.py` run, 2026-12-03 b)**: `src/socratic_ai_tutor/composition/{table,handlers,wiring}.py` hold the table of every topic, consumer, job and process and the wiring, and the test fails when a topic a context publishes has no consumer or recorded decision, when a job a spec names is missing, when a production profile starts with a development fake and when a table row says "waits" for a task that does not exist; the process entry points are T053 and the table is re-read for the redefinition in T110. As written: Write the composition table and its completeness test for the root that T053 names: for each process (the API process with the portal, the relay, the scheduler and the usage recorder; the voice gateway) list the servers mounted, the relay consumers registered and the jobs registered, and add `tests/integration/platform/test_composition.py` that fails when a topic a context publishes (`tutoring.evidence`, `tutoring.lifecycle`, the outboxes of `family` and `safety`) has no registered consumer and no recorded decision that it has none, when a job a spec names (`progress.weekly_report`, `004` T090, `008` T043) is not registered, and when a production profile starts with a development fake (the portal's development authenticator, a draft text). No module under `src/socratic_ai_tutor` starts a server or registers a consumer today: the only `__main__` modules are the admin commands and `curriculum/adapters/cli.py` per T053, FR-PLT-10, FR-PLT-15, plan.md "How a process starts" (partial)
- [x] T096 MEDIUM **Done (read from `pyproject.toml` on 2026-12-03 b)**: `strict` holds the platform, the shared kernel, the composition root, `outcomes`, `safety`, `vision`, `evaluation`, `tests/golden` and the unit, property, integration and contract test directories of the platform, `outcomes`, `vision` and `evaluation`, and `tools/gate.py`. As written: Add the paths that are already clean to `[tool.socratic_ai_tutor.gate] strict` so that they cannot regress: `src/socratic_ai_tutor/outcomes`, `src/socratic_ai_tutor/safety`, and the unit, property, integration and contract test directories of `outcomes` (ruff and mypy print nothing for them in `--print-baseline` on 2026-12-02; the evaluation paths are `007` T096) per PLT-D22, Constitution Quality Gates (missing)
- [ ] T097 MEDIUM (owner) Record the owner's open decisions of the platform that no task carries, with the build's safe default: PLT-Q5 (the first registry rows: the model provider; the audio platform and the two speech providers are OPEN rows; Nuance Lab for the PoC only; none is inserted, so every route and adapter fails its startup check and nothing is sent), PLT-Q7 (the providers' prices), PLT-Q10 (the nightly's schedule; `nightly.yml` stays out of the repository until then), PLT-Q12 (who enters the invoices' figures), none is work for an agent per section 4 (open questions) (missing)
- [x] T098 LOW **Done (PLT-2026-12-03 b)**: `plan.md`'s tree says what `formal/` holds (Python models, no `.tla` file) and what `web/` is; T043 is done; `web/package.json` is named `socratic-ai-tutor-web` and describes the talk screen and the portal. As written: Refresh the statements that the 2026-12-02 b build made stale (spec-first, one commit): plan.md's tree says `formal/<context>/ # TLA+ models` while `formal/tutoring` holds Python models and no `.tla` file exists anywhere; T043 asks for a web licence check that exists (`web/tools/check-licences.mjs`, `tests/architecture/test_web_licences.py`) and should name only the build; `web/package.json` is still named `socratic_ai_tutor-talk-screen` ("The tablet talk screen") while the package builds three pages, and its lockfile carries the name per Constitution II (stale)

## Phase 8: Redefinition for the Socratic AI Tutor (PLT-2026-12-03 b)

*Written 2026-12-03 b from `docs/socratic-pivot-2026-12-03.md` and `docs/socratic-redefinition-brief.md`. The order: the contexts' removals and the
mechanical rename of the `child_*` identifiers first (T103); then the platform's own tasks, in any order; the tasks that wait for the owner last
(T107, T108, T115). Every task is spec first and in the same commit as its code, its tests and, where an invariant is touched, its proof and
evidence (constitution II, III). Tasks marked `(owner)` are the owner's words and are not work for an agent.*

- [ ] T100 HIGH PLT-P1 re-read, tests first: re-make the evidence of `PLT-P1` for the Socratic AI Tutor (`invariants.md`, PLT-2026-12-03 b).
  In `tests/property/platform/{oracles,strategies,system}.py` and `test_telemetry_redaction.py` replace the earlier product's canaries by English,
  accented Latin, Greek letters and the symbols of logic and mathematics, a text in another script, an email address, a phone number and a street
  address, and by passages of an essay and of an inquiry in attributes, log fields, messages and exceptions; put importer runs and a gateway call
  on a route with no learner's data into `pt-trace`; re-do the integration audit (`tests/integration/platform/test_telemetry_redaction.py`) and the
  unit tests (an email address, a display name and text in any script are refused under every key; an essay passage in an exception's message is
  not in its summary); re-make `PLT-P1/mu-1` to `mu-4` with `tools/make_mutant.py` wherever a patch stops applying, each killed by its own
  invariant's tests (`python3 tools/run_mutants.py --only PLT-P1`). Not deleted before the new tests fail for the right reason (PLT-P1, PLT-D19,
  FR-PLT-6, SC-PLT-2)
- [ ] T101 HIGH PLT-P2 re-make: the world of `tests/property/platform/world.py` (two adult accounts on one browser, a household of a guardian and two
  minors on one device, a guardian who is also an adult learner), the oracles written from the restated `PLT-P2`, `pt-step` over a learner's own
  view, a guardian asking for an adult or for themself and a learner who comes of age and opens a new account; the integration tests as the application's role over the
  same three groups, and the canary sweep over every table, the concept-evidence tables of `002` included once they exist (the adult's own report and
  settings views are `004`'s and `002`'s to build and are tested here when they exist); re-make `PLT-P2/mu-1` to `mu-4` ("to be re-made with the code
  (2026-12-03)"), all four killed (`python3 tools/run_mutants.py --only PLT-P2`); GS-PRIV-01 and GS-PRIV-02 are `007`'s to re-read (PLT-P2, PLT-D36,
  SC-PLT-6)
- [ ] T102 MEDIUM PLT-P2 A9: a test (vitest or an architecture test over `web/src`) that fails on any use of `localStorage`, `sessionStorage`,
  IndexedDB or `document.cookie` for learner data, and a browser test (`tests/e2e`) that a second account on the same browser finds nothing of the first;
  `web/src` uses none of them today (read on 2026-12-03 b) (PLT-P2 A9)
- [ ] T103 HIGH The platform's part of the mechanical rename of `child_*` to `learner_*` (after the contexts' removals, the owner's order of work):
  `ChildId`, `child_id`, `LearnerScope.child_id`, `Route.child_data`, the module `shared.childdata`, the setting `app.child_id`, the `child_id` columns the
  lint reads (`domain/rls.py`, `scoped.py`, `pg_catalog.py`) and the platform's tests. Decide with the contexts, once: the migrations have never run
  outside the tests, so they may be edited in place and their checksums recomputed, or the SQL names stay as physical names behind the renamed code;
  the lint (PLT-D17) accepts exactly the names the decision keeps. Re-make the curated-mutant patches that stop applying
  (`python3 tools/check_invariants.py --code` says which); no behaviour changes (PLT-D12, PLT-D17, `PLT-P2/mu-4`)
- [ ] T104 MEDIUM Telemetry registries for the redefinition (`domain/telemetry.py`): `hint_level` to `scaffold_level` and `plan_id` to `inquiry_id`
  (the names follow `001` and `003`), `language` removed unless a context still emits it; the docstring ("so Hangul never passes") and the sentences of
  `routes.py`, `costs.py` and `schedule.py` that name Korea or Hangul; the collector's configuration is rendered from the registries and follows;
  `test_telemetry_pinned` and `test_golden_forms` pin the new bytes; a count for the importer only if one is wanted, never text (PLT-D19, FR-PLT-6)
- [ ] T105 MEDIUM Cost and jobs for learners in many zones: remove `DEFAULT_ZONE = "Asia/Seoul"` (`domain/costs.py`) so that the caller names the zone
  (PLT-Q20) and `costs_admin lines --zone` is given or takes the owner's answer; the example of `contracts/jobs.py` and the docstrings of
  `schedule.py` and `costs.py` without Korea; a test with an example job whose recipients live in zones with daylight-saving time and select what is
  due in the body; the audio platform's category (`infrastructure`) said in `costs.py` and in the hint of `costs_admin lines` (PLT-D25, FR-PLT-13,
  FR-PLT-15)
- [ ] T106 MEDIUM Routes and purposes (`domain/routes.py`): `_PURPOSES` follows the purposes that `family.contracts.PURPOSE_SCOPES` publishes after
  `004`'s amendment; the docstring says that another geography needs an adapter and an amendment without naming a Korean region; the learner-data flag
  follows the rename; the drafting route of inquiries (no learner's data, its own registry entry, a structured output, recorded fixtures for T1, and no
  live call with the owner's essays without the owner's word) is added only after PLT-Q18, and no essay text enters a live request before it; `005`'s Claude entry is the model provider's one row
  (PLT-Q5) (FR-PLT-5, PLT-D33, PLT-D35)
- [ ] T107 (owner) Record the owner's decisions of this amendment, none of which is work for an agent: PLT-Q1 (hosting provider and region), PLT-Q16
  (residency and inference geography per jurisdiction, with legal review), PLT-Q17 (the audio platform's deployment and terms), PLT-Q18 (whether the
  essays may go to the model provider, for drafting and as material in the realizer's context), PLT-Q19 (what a guardian may still see of an account whose learner has come of age, and any carry-over), PLT-Q20 (the operator's zone), PLT-Q21 (how a reviewer authenticates). The
  safe defaults are in section 4 and the build runs on them: nothing deployed, nothing sent, no row, no route
- [ ] T108 HIGH (blocked on PLT-Q17) The audio platform's infrastructure: a development container for the chosen server (`infra/compose.dev.yml`, T002)
  with no recording, egress or observability; its retention switches added to the forbidden lists of `domain/production.py` with a unit test each
  (PLT-P1 S4 and A8; `PLT-P1/mu-4` is the pattern); its credentials, by name, in the voice gateway's environment only (FR-PLT-8); a registry row
  (PLT-Q5) and the adapter's declaration (`006`); its cost line (PLT-D25); nothing of it is built before the owner's choice (PLT-D34, FR-PLT-20)
- [ ] T109 MEDIUM The importer's guards (PLT-D35, FR-PLT-21): an architecture test (`tests/architecture`) that fails when a module other than the
  importer command opens `content/kb/`, and, once images exist (T002, T040), when an image's build context holds it (`.dockerignore`); with `003`, a
  check that the command opens no network connection and holds no secret; an essay passage among the canaries of T100 (SC-PLT-11)
- [ ] T110 MEDIUM The composition root after the contexts' amendments: `composition/table.py` lists the topics, consumers, jobs and processes that the
  redefined contexts publish and serve (the consumers of `002` for concepts; the jobs of `002`, `004` and `008` that survive, `outcomes.offer_expiry`
  only if `008` keeps it); the `api` process mounts the guardian's portal for minors and the learner's account and settings pages for adults;
  `tests/integration/platform/test_composition.py` stays the completeness check; it reads the tasks that the table names in other contexts (today
  `002` T037, `004` T048 and T090, `008` T094), so it fails if their owners renumber or withdraw them: T110 follows their amendments (T094,
  FR-PLT-10, FR-PLT-15)
- [ ] T111 MEDIUM The gate for the redefinition: `changed_contexts` and the golden step follow `007`'s runner and its Socratic scenario families
  (`007` T091 and its successors) with `GOLDEN_ENV` as it is; the web step covers the redesigned talk screen and the learner's settings screen;
  `tests/unit/platform/test_gate.py` and `test_workflows.py` are extended for every step or variable added (FR-PLT-2, PLT-D22)
- [ ] T112 HIGH The shared kernel after `003`'s and `004`'s amendments: `shared/lexicon.py` is rebuilt for the concealed-term matcher that `003` specifies
  (no Hangul ranges, no transliterations; the semantics and the module's name are `003`'s), with `tests/unit/shared` re-made and the kernel's mutation
  score kept at 90 % or more; the learner-data types follow `004`'s account of what is personal data (an account's contact for an adult; `Nickname` as `004` keeps it;
  `Interests` leaves unless another context needs it, because `004` holds no interests, FR-FAM-1), and `Frame` and `Observation` stay with `010` (`python3 tools/run_mutmut.py shared`; PLT-P1 S2, PLT-D18)
- [ ] T113 MEDIUM The English-only ratchet (PLT-D37, FR-PLT-22, SC-PLT-10): `tools/gate.py` counts Hangul characters (the ranges of `shared/lexicon.py`
  today) per directory under `src/`, `web/src`, `tests/` and `specs/` (and reports `docs/`, which keeps the earlier product's proposal), fails a directory over its record in a
  `[tool.socratic_ai_tutor.gate.hangul]` table of `pyproject.toml`, says when a record can come down, and lets a directory at zero join a strict list;
  the records are set to what is measured and never raised (measured on 2026-12-03 b, before the contexts' amendments: `src/` about 2,900,
  `web/src` about 1,800, `tests/` about 3,700, `specs/` about 170 characters, `docs/` about 35 reported);
  tests in `tests/unit/platform/test_gate.py`
- [ ] T114 MEDIUM Re-measure after T100 to T112 and write the figures in `plan.md`: `python3 tools/run_mutants.py --only PLT-P1 --only PLT-P2` (8 of 8
  killed), `python3 tools/run_mutmut.py platform` and `shared` (domain 90 % or more, application 80 % or more), the whole suite and the gate (SC-PLT-5,
  SC-PLT-1)
- [ ] T115 LOW (blocked on PLT-Q17) Import contracts for the audio platform: its SDK, and its agent framework's, join the `vendors-only-in-adapters`
  contract of `.importlinter` (the coordinator's file) in the same change as `006`'s adapter, and a `protected` contract if one adapter module only may
  import it (FR-PLT-4, PLT-D34)
- [ ] T116 LOW Refresh the comments that name the withdrawn design: the header of `.github/workflows/change-gate.yml` ("the adapters of 001 and 011 (the
  two SOCRATIC_AI_TUTOR_GOLDEN_* variables)": `011` is gone and there is one variable), the ruff comments of `pyproject.toml` ("Korean lines", "Korean
  strings"), and any docstring of the platform that says Korea (T104 and T105 carry the code ones); `tests/unit/platform/test_workflows.py` reads the
  header, if it pins it (PLT-D22)

## Phase 9: LangGraph and its PostgreSQL checkpointer (PLT-2026-12-03 c)

*Written 2026-12-03 c from the owner's decision "I want LangGraph" (relayed by the coordinating session; `001` TUT-D39). The order: T120
(the owner's confirmation) may wait while T121 and T122 are built and tested, test first (the licence test fails on the lock until its list
holds the two entries); T128 and T133 come before `001` imports `langgraph` and `psycopg`; then T123 to T125, then the evidence T126, T127,
T129 and the manifest T131. `001`'s T160 and T163 name the same work from their side. Tasks marked `(owner)` are the owner's words and are
not work for an agent.*

- [ ] T120 (owner) HIGH Confirm that the owner's acceptance of `psycopg` (LGPL-3.0, 2026-12-03) covers `psycopg-pool` (PLT-Q22) and that the review
  condition of PLT-D38 stands (any distribution of the application, its images or its source outside the owner's own deployments needs legal
  review first); T121 and T122 can be built and tested without the answer, and the lock is not committed before it (the owner's word, AGENTS.md)
- [ ] T121 HIGH The pins and the lock (PLT-D40 (1), FR-PLT-25): add `langgraph`, `langgraph-checkpoint-postgres`, `psycopg` and `psycopg-pool` to
  `[project] dependencies` of `pyproject.toml` at exact versions (`==`, as `001` T160 asks) with a comment each that names the licence and PLT-D38
  (PyPI's reading of 2026-12-03: `langgraph` 1.2.25, `langgraph-checkpoint-postgres` 3.2.1, `psycopg` 3.3.9, `psycopg-pool` 3.3.3; `uv lock` resolves
  the truth, and the locked set is recorded in `plan.md`, As built, for `001` TUT-Q19); correct the comment on `asyncpg`, which says that `psycopg` is
  excluded; run `uv lock` once and keep `uv lock --check` and `uv sync --frozen`, which `change-gate.yml` and `nightly.yml` already run; confirm on the
  installed metadata that the closure is the 41 distributions of the reading and that only the two are outside the rule; no `psycopg[binary]`: libpq is
  the operating system's (the CI's `postgresql-16` package provides it, and the images install `libpq5`, T002, T040)
- [ ] T122 HIGH The licence gate's named exception list (PLT-D38, FR-PLT-23, SC-PLT-12), tests first: in `tests/architecture/test_import_contracts.py`
  (or a `test_licences.py` beside it) read `[[tool.socratic_ai_tutor.gate.licence_exceptions]]` (distribution, licence, parent, decision, reason,
  review_condition) and apply the rule of PLT-D38 to `_licence_of`'s text; the entries are `psycopg` and `psycopg-pool`, `LGPL-3.0-only`, parent
  `langgraph-checkpoint-postgres`, decision `PLT-D38`; each failure has its own test over invented metadata, as the file's negative control does for a
  proprietary SDK: an unlisted LGPL distribution, a listed one whose licence text changed, a listed one that is no longer in the closure or whose
  parent no longer requires it, an entry without its decision, reason or condition, and a GPL or AGPL licence that is listed; and a test in
  `tests/unit/platform/test_workflows.py` that no workflow publishes the package or an image to PyPI or a public registry (the part of the review
  condition that a machine can check)
- [ ] T123 HIGH The schema `tutoring_cp` (PLT-D39, FR-PLT-24; `001` T163): a migration of the context `tutoring`, after the session index, written
  with `001`: `CREATE SCHEMA`, the library's tables as `PostgresSaver.setup()` makes them at the locked version (its ten migrations, the three
  `CONCURRENTLY` indexes made as plain ones), the platform's additions on the three state tables (the learner column with its default and its check, an
  index on it, forced row-level security, `by_child`, `across_children` and `purge`, `GRANT USAGE` on the schema and the grants of PLT-D39) and the rows of
  `checkpoint_migrations`; the migrator applies it as the owner and its lint accepts it; the catalog-equivalence test against a scratch schema made by
  the library's own `setup()` in a throwaway database; a scan that no module of `src/` calls `setup()`; `001` retires `tutoring.checkpoints` by its own
  destructive migration (PLT-D9, T163 of `001`)
- [ ] T124 MEDIUM The lint's thread-schema rule (PLT-D39, PLT-D17): `domain/rls.py` gains the registry of thread schemas (`tutoring_cp`) and its one
  exemption (`checkpoint_migrations`), and `lint_tables` refuses a table of such a schema without a learner column with a new error code,
  `no-learner-column`, with unit tests over table facts and an integration test that the migrator refuses a migration that adds such a table
  (PLT-P2 S2, S6)
- [ ] T125 MEDIUM The sweep reads `bytea` (PLT-D39, SC-PLT-13): `adapters/pg_catalog.py`'s `sweep` also searches each `bytea` column of a table for the
  canary's UTF-8 bytes (MessagePack stores a string as its UTF-8 bytes, so a blob holds a canary as it was written), where today it searches the row's
  text, in which a `bytea` is hexadecimal; tests with a canary in a blob of its own learner (expected), in a blob of another (a finding) and in a table
  with no learner column (a finding) (PLT-P2)
- [ ] T126 HIGH PLT-P2 evidence for S6 and A12, tests first (PLT-P2, SC-PLT-13): the property world of T101 gains the reference model of the three
  checkpoint tables and operations under a lease for any learner on any thread, a lease that fails half way and a connection that serves two
  learners in turn; integration tests with the real library at the locked version on PostgreSQL 16, as the application's role, through the scoped
  connection of T133: two learners served in turn through one connection, an operation outside a lease (it sees and writes nothing), a failed
  operation that leaves no setting behind, a thread of another learner's session written under one's own lease with a fresh key and with a key that
  exists under the other (the rows are the lease's learner's, and none of the other's is visible or changed), the sweep over `tutoring_cp`; the choice
  between the transaction around the operation and the connection dedicated to the lease is proven here; `PLT-P2/mu-1` and `mu-4` re-made to name the
  checkpoint tables ("to be re-made with the code (2026-12-03)"), all four mutants killed (`python3 tools/run_mutants.py --only PLT-P2`)
- [ ] T127 MEDIUM PLT-P1 evidence for the graph (PLT-P1 S4, A11): a real LangGraph `StateGraph` of stub nodes whose state holds canaries
  (utterances and essay passages), with an `interrupt()` and its resume value, run through the node wrapper that emits `graph.node` only, the saver
  on PostgreSQL and the libraries' loggers at their defaults: no canary in the exporter, the backend, standard output or the platform's tables (the
  checkpoint tables hold the learner's own canaries and nothing foreign); a node that raises a validation error that echoes an input value reaches
  the exporter as its summary; the four curated mutants of PLT-P1 stay killed (`python3 tools/run_mutants.py --only PLT-P1`)
- [ ] T128 MEDIUM The import contracts (PLT-D40 (2), FR-PLT-4; `.importlinter` is the coordinator's file, with `001` T160): narrow
  `vendors-only-in-adapters` (`langgraph` leaves its list for the graph modules of `tutoring.application`), add `langgraph-only-in-tutoring` (every
  module outside those and `tutoring`'s checkpointer module), `psycopg-only-in-the-connection-modules` (every module but `001`'s checkpointer module and
  the platform's scoped-connection module, T133) and a contract that forbids `langchain*` (except `langchain_core.runnables`) and `langsmith`; each
  shown to fail on a planted import, as T050 of `010` did for the vision client; `tests/architecture/test_import_contracts.py` runs them
- [ ] T129 MEDIUM The production checks for the new closure (PLT-P1 S4, A11, PLT-D40): `domain/production.py`'s forbidden lists are re-read against
  the locked versions of `langgraph`, `langchain-core` and `langsmith`: every environment variable that they read to turn tracing, a callback
  handler, a hub or a remote endpoint on goes into the lists with a unit test each (`001` T160 adds the test that fails when `LANGSMITH_TRACING` or
  `LANGCHAIN_TRACING_V2` is set); `assert_rls_enforced` is written for asyncpg's connection, so the scoped connection of T133 runs the same check (the
  role is neither a superuser nor `BYPASSRLS`) through psycopg at startup
- [ ] T130 LOW (with `001`) Hardening that PLT-P2 does not need (PLT-D39): a foreign key from the three checkpoint tables to
  `tutoring.session_index (session_id, learner_id)` with `ON DELETE CASCADE`, which needs a unique key on `(session_id, learner_id)` there, so that
  the database refuses a thread that is not its learner's session; decided by `001`, with its migration
- [ ] T131 MEDIUM The deletion manifest and the purge (PLT-D39, `004` FAM-D33, FAM-P1): `tutoring_cp` joins `CHILD_DATA_SCHEMAS` (`004`'s file) with a
  target class under that key (`001`'s: its `TutoringPurgeTarget` extended, or a second class) that deletes a deleted learner's rows from the three
  tables as the purge role, in the same change as T123, because the manifest's catalog test fails any schema with a learner column that is not a key
  (`tests/integration/cross/test_deletion_manifest.py` stays green); the platform's test that the purge role removes them and that the application
  role cannot delete another learner's (the policies of T123)
- [ ] T132 LOW The distribution condition at deploy (PLT-D38; T041): the deploy job's owner-approval step states the review condition and refuses a
  public registry as a target; the release workflow publishes nothing (T122 checks it); the constitution (2.1.0) and
  `docs/implementing-a-context.md` already record the exception, and the comment on `asyncpg` in `pyproject.toml` is T121's
- [ ] T133 HIGH The platform's scoped connection for a thread schema (PLT-D40 (3), PLT-P2 S6 and A12; `001` T160 calls it "the platform's connection
  factory"; the only module of the platform that imports `psycopg`), tests first: a module of `platform/adapters/` opens a psycopg connection as the
  application's role (`autocommit`, `prepare_threshold=0` and `row_factory=dict_row`, as the library's own `from_conn_string` opens its connection, and
  `search_path` the registered thread schema alone) for one `LearnerScope` and hands it to a caller for one lease, as a real `psycopg.Connection` or a
  subclass of it, because the library tests the connection it is given with `isinstance`; the scope lasts for the lease and no
  longer (A12: one transaction around the operation with `set_config(..., true)`, or a connection dedicated to the learner and closed with the lease,
  chosen with `001` and proven in T126); a connection whose transaction did not end is closed; a connection is never handed to a second learner
  with a scope left on it; the startup check of T129; unit tests over a fake connection (the sequence of statements, the failure half way), integration
  tests on PostgreSQL 16 with the real driver; the gate token is `001`'s adapter's to take around each operation, in the shape of `AudioGate`
  (T163 of `001`; `004` confirms that its share lock held in the gate's own transaction while the library's statements run on this connection
  gives FAM-P1 S1 for these writes, which T126 and `004`'s race tests show)
