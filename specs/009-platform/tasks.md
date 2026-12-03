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
- [ ] T051 PLT-Q11: add `socratic_ai_tutor_auditor` (cross-child, reads only) to `domain/roles.py` in the same change as to `APP_ROLES` of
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

- [ ] T040 Environments dev, staging, pilot (in a Korean region) and secrets per process; blocked on PLT-Q1 (the owner
  names AWS or Google Cloud, Seoul); with the application's login accounts and the grants of `progress` and `outcomes` (PLT-Q8)
- [ ] T041 Deploy job with the release-gate check (EVL-P1) and the owner's approval step; the pilot accepts only the job's
  identity (FR-PLT-7); the check itself is `tools/gate.py --check-verdict`, run by `release.yml` (PLT-Q6)
- [ ] T042 Backups with point-in-time recovery and the monthly restore drill (FR-PLT-9, SC-PLT-3)
- [ ] T043 Web build with a licence check (constitution, Dependency Rules)

### Final phase

- [ ] T053 The composition root that starts what the platform provides in the API process (the usage recorder, the relay with every consumer
  registered, the scheduler with every context's jobs, in the order of `plan.md`'s "How a process starts"): it belongs to no context yet and the
  platform's parts are built; the voice gateway is another process and does the same for itself (`006` T001)
- [ ] T054 Decide with `005`, `006` and `008` whether the platform provides a shared synchronous unit of work (a `Tx` with a role, a scope and a lock
  timeout over an asyncpg pool) or the contexts keep `family`'s `PgTx` pattern; `scoped_transaction` is the async primitive that exists

## Done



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
  elsewhere is a `geo_mismatch` failure (PLT-D11)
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
- [ ] No secrets and no real child data committed

## Phase 7: Convergence

*Convergence of 2026-12-02, minus its group tasks, removed 2026-12-03 (PLT-2026-12-03: T093 and T095, the group parts of T091, T094, T096 to T098) (speckit-converge, constitution 1.2.0): what is not yet a task, found by reading spec.md, plan.md, invariants.md and tasks.md against `src/socratic_ai_tutor/platform`, `src/socratic_ai_tutor/shared`, `tools/gate.py`, `.github/workflows`, `pyproject.toml`, `web/` and `tests/*/platform`. Not repeated here because another context's convergence carries it: golden T0 and T1 on every change and the `tests/golden` mapping in `changed_contexts` (`007` T091), the endpoint of `005`'s `CLAUDE_ENTRY` (`005` T092), the voice gateway's static handler (`006` T095). Tasks marked `(owner)` are the owner's words and are not work for an agent.*

- [ ] T091 HIGH Make the change gate run the web client: add steps to `tools/gate.py` and `change-gate.yml` that run `npm run typecheck`, `npm test` (vitest, about 930 tests), `npm run licences` and `npm run build` in `web/` when `web/**` changes, and the browser tests (`tests/e2e/test_talk_screen.py`, `test_portal.py`: about 140 tests that skip silently when `playwright` cannot be required from node or Chromium is missing); declare `playwright` as a pinned devDependency of `web/package.json` (its licence checked by `check-licences.mjs`), install Chromium in the workflow, and count a skip of those tests as a gate failure for a change under `web/`, as the PostgreSQL skips are. Today neither `tools/gate.py` nor any workflow runs `tsc` or `vitest` (the workflow only does `npm ci --ignore-scripts`), and the only web check that runs is the licence walk of `tests/architecture/test_web_licences.py`. Closes `006` T045 per Constitution Quality Gates (unit and property tests on every change; TypeScript is a primary language), FR-PLT-2, PLT-D22 (partial)
- [ ] T092 HIGH Bring `.venv/bin/python tools/gate.py --only ruff,mypy` back to green without raising any record (PLT-D22: records only go down): ruff is over its record in `formal/tutoring` (241 against 231), `tests/property/curriculum` (22 against 20) and `tests/unit/curriculum` (8 against 7), and has no record for `tests/property/safety` (3) and `tests/unit/safety` (8; `005` T095); mypy has none for `src/socratic_ai_tutor/tutoring` (3 errors, `testing/world.py:82-84`, the fakes against `ChildGate` and `HeldOutPort`); each owner clears its own, and this task checks the run and lowers the records that have fallen as `--print-baseline` prints them (measured 2026-12-02: `src/socratic_ai_tutor/curriculum` 10 to 7, `src/socratic_ai_tutor/family` 4 to 2, `src/socratic_ai_tutor/progress` 2 to 1, `tests/property/family` 5 to 3, mypy `src/socratic_ai_tutor/family` 15 to 9) per PLT-D22, FR-PLT-1, Constitution Quality Gates (partial)
- [ ] T094 HIGH Write the composition table and its completeness test for the root that T053 names: for each process (the API process with the portal, the relay, the scheduler and the usage recorder; the voice gateway) list the servers mounted, the relay consumers registered and the jobs registered, and add `tests/integration/platform/test_composition.py` that fails when a topic a context publishes (`tutoring.evidence`, `tutoring.lifecycle`, the outboxes of `family` and `safety`) has no registered consumer and no recorded decision that it has none, when a job a spec names (`progress.weekly_report`, `004` T090, `008` T043) is not registered, and when a production profile starts with a development fake (the portal's development authenticator, a draft text). No module under `src/socratic_ai_tutor` starts a server or registers a consumer today: the only `__main__` modules are the admin commands and `curriculum/adapters/cli.py` per T053, FR-PLT-10, FR-PLT-15, plan.md "How a process starts" (partial)
- [ ] T096 MEDIUM Add the paths that are already clean to `[tool.socratic_ai_tutor.gate] strict` so that they cannot regress: `src/socratic_ai_tutor/outcomes`, `src/socratic_ai_tutor/safety`, and the unit, property, integration and contract test directories of `outcomes` (ruff and mypy print nothing for them in `--print-baseline` on 2026-12-02; the evaluation paths are `007` T096) per PLT-D22, Constitution Quality Gates (missing)
- [ ] T097 MEDIUM (owner) Record the owner's open decisions of the platform that no task carries, with the build's safe default: PLT-Q5 (the first registry rows: Anthropic, the voice platform once chosen, and Nuance Lab; none is inserted, so every route fails its startup check and nothing is sent), PLT-Q7 (the providers' prices), PLT-Q10 (the nightly's schedule; `nightly.yml` stays out of the repository until then), PLT-Q12 (who enters the invoices' figures), none is work for an agent per section 4 (open questions) (missing)
- [ ] T098 LOW Refresh the statements that the 2026-12-02 b build made stale (spec-first, one commit): plan.md's tree says `formal/<context>/ # TLA+ models` while `formal/tutoring` holds Python models and no `.tla` file exists anywhere; T043 asks for a web licence check that exists (`web/tools/check-licences.mjs`, `tests/architecture/test_web_licences.py`) and should name only the build; `web/package.json` is still named `socratic_ai_tutor-talk-screen` ("The tablet talk screen") while the package builds three pages, and its lockfile carries the name per Constitution II (stale)
