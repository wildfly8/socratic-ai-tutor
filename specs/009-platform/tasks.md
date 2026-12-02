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
  and is not there, as of 2026-11-30: `tutoring-speech` has no vendor module to forbid, because Azure's SDK is proprietary (Dependency Rule 4)
  and `voice.adapters.azure_speech` speaks REST over `httpx`, which `vendors-only-in-adapters` already confines to adapters; the rule that
  the speech port accepts only `SpeakableUtterance` is a type, checked by mypy on `tutoring.application.ports`; the `GateToken` rule is the
  static scan of `004`'s T042 (`tests/integration/family/test_processor_disclosure.py`), because an import contract cannot see a
  parameter. What is left is a decision: whether to add a `protected` contract that only `arkacademy.voice.adapters` imports
  `arkacademy.voice.adapters.azure_speech` (the vision client has one), and to amend FR-PLT-4's wording to the above
- [ ] T013b The OpenTelemetry SDK exporter adapter and the collector's configuration as a file under `infra/` (FR-PLT-6, PLT-Q2). Both wait:
  the backend is the owner's (PLT-Q2); `SpanRecord` carries no trace, span or parent id, so a trace of a turn needs a small design (ids from a
  port, nesting by the emitter) before an SDK is the batching worker behind `Exporter` (`opentelemetry-api` is in the lock; the SDK and the OTLP
  exporter are to be added after Dependency Rule 4: Apache-2.0, BSD-3-Clause, MIT); and no collector could be run here (the session's egress
  policy refuses `github.com` release downloads). What is known: the rendered configuration's options were checked against the processors'
  package documentation on 2026-11-29 (`redaction`, `transform`, OTTL `set`, `IsString`, `IsMatch`, `memory_limiter`), never run; the documentation
  names no span events, links, resource or scope attributes (A7 in `invariants.md`)
- [ ] T051 PLT-Q11: add `arkacademy_auditor` (cross-child, reads only) to `domain/roles.py` in the same change as to `APP_ROLES` of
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

### Phase 6: The platform of a facilitated class (PLT-2026-12-02; built 2026-12-02 except what is listed here; `011-facilitation` is the consumer)

- [ ] T067 The composition root (T053) starts the room gateway's process dependencies and registers the class jobs; the hosting of the real-time path in Seoul (PLT-Q15). What exists: `class_jobs(...)` returns the four jobs
  for the root to register (and the scheduler must be served with a poll interval of at most 5 s: `Scheduler.serve(stop, poll_interval_s=5)`); what waits: the root itself (T053), the room gateway's process (`006`'s) and PLT-Q15
- [ ] T069 Reconcile with `011` (FAC-D21, ports.md): `011` plans a timer as a row of its outbox delivered by `ClassTimers.arm(class_id, ...)`; the platform built the row as `public.class_timers` under `ClassScope`
  (`ClassTimers.arm(scope, timer_id, kind, at)`, and `PgTimerStore.arm_in(connection, timer)` inside the class store's own transaction, so that a deadline and its event commit together). One of the two specs follows the other
  (the coordinator's word); until then `011` arms through `arm_in` in its transaction and implements `TimerSink` (`011`'s `Tick(timer_id, now)`)
- [ ] T070 `job_runs` grows by one row per slot and `class.timer_sweep` has a slot every 5 s (17,280 rows a day, kept for ever): a retention rule for `public.job_runs` (a reviewed migration that deletes `ok` runs older than N days,
  or a sweep that does not need a slot per poll), decided with the owner of PLT-D26
- [ ] T071 The guards of the console and the portal are two copies of one idea (`http_console_security`, `family/adapters/http_portal_security`): hoist them to one platform module that both mount (touches `004`'s adapters:
  the coordinator's word)
- [ ] T072 The operator's sign-in (how a session token is issued; `004` FAM-Q14) and the console's screen (`011`); until then `FakeOperatorAuthenticator` and the production profile's refusal of it

### Final phase

- [ ] T053 The composition root that starts what the platform provides in the API process (the usage recorder, the relay with every consumer
  registered, the scheduler with every context's jobs, in the order of `plan.md`'s "How a process starts"): it belongs to no context yet and the
  platform's parts are built; the voice gateway is another process and does the same for itself (`006` T001)
- [ ] T054 Decide with `005`, `006` and `008` whether the platform provides a shared synchronous unit of work (a `Tx` with a role, a scope and a lock
  timeout over an asyncpg pool) or the contexts keep `family`'s `PgTx` pattern; `scoped_transaction` is the async primitive that exists

## Done

- [x] 2026-12-02 T060 `ClassScope` and `OperatorScope` are in `shared.scope` (added by the `004` session, with `require_child_scope`; read, not duplicated); the platform's side:
  `platform/domain/class_prompt.py` (`ClassPromptContext.from_class_scope`, the allow-list `FIELDS`, `PlanContent`, `FloorState`, `SpokenLine`, `InvitedChild`), `domain/scoped.py` (`child_of`, `class_of`, `class_setting`,
  `ClassScopedValue`, `require_class_scope`, `ClassScopedCache`, `ClassRows`; every child-record helper refuses a class or operator scope), `application/scope.scoped_transaction` accepts a `ClassScope` (`app.class_id`),
  `contracts/scope.py`; tests `tests/unit/platform/test_class_scope.py` (21)
- [x] 2026-12-02 T061 PLT-P2 evidence for the group extension: `tests/property/platform/group_world.py` and `test_group_isolation.py` (pt-init, pt-step, pt-trace and six negative controls; a class of three children from two
  households, a guest and a second class), curated mutants `PLT-P2/mu-5` to `mu-7` written as patches and killed (`mu-2` and `mu-4` re-made on the changed code), `tests/integration/platform/test_class_isolation_pg.py` (class tables
  under `app.class_id` as the application's role, through the migrator, the canary sweep over the class store with a planted leak); `check_invariants.py --code --only PLT` passes
- [x] 2026-12-02 T062 The room transport port (`application/room.py`, `domain/room_transport.py`), `adapters/fake_room.py` (`FakeRoomTransport`: scripted participants, a virtual clock, overlap, echo, a lost track, a lost room, a lost
  console) and its contract tests (`tests/contract/platform/test_room_transport.py`: no video method, a video-bearing session delivers no frame); no real adapter (PLT-Q13)
- [x] 2026-12-02 T063 The latency budget (`LatencyBudget`, `LatencyMeter`, `evaluate`, `LatencyReport`, the harness `adapters/room_harness.run_group_floor`), the spans and metrics of the room in the telemetry registries
  (`room.*`, `class.*`, `console.*`; keys `class_id`, `room_id`, `timer_id`), the gateway route of a model-worded invitation with its timeout from the budget (`class_invitation_route`, purpose `class-model`);
  tests `test_room_transport.py`, `test_room_meter.py` (PLT-P1 unit evidence for the new registries)
- [x] 2026-12-02 T064 The teacher console's hosting: `domain/console.py` (every route classified), `application/console.py` (`ConsoleHost`, `OperatorAuthenticator`, `ConsoleBackend`, `require_authenticator`),
  `adapters/{http_console, http_console_security, fake_console}.py`, `contracts/console.py`; tests `test_console_domain.py`, `test_console_host.py`, `test_console_http.py` (the route-classification test, every guard on every
  command, the stream, the access log); the operator's sign-in and the screen are T072
- [x] 2026-12-02 T065 Class timers and jobs: `domain/class_timers.py` (the states and transitions), `application/class_timers.py` (`ClassTimers`, `class_jobs`: `class.timer_sweep`, `class.orphan_sweep`, `class.ledger_close`,
  `class.audit`), `adapters/{memory_class_timers, pg_class_timers}.py`, `0005_platform_class_timers.sql`; tests `test_class_timers.py` (a crash loses no timer: the lease lapses; a double fire is a no-op; two processes, one
  slot) and `test_class_timers_pg.py` (the table held to the reference for three seeds, the application's role, two sweeps at one instant, the scheduler on PostgreSQL). Also fixed: `application/jobs` imported the
  contracts package while that package was loading (`import arkacademy.platform.application.jobs` alone failed)
- [x] 2026-12-02 T066 The migration lint for class tables (`domain/rls.py`: `is_class_data`, `policy_is_class_scoped`, `class_violations`; `adapters/pg_catalog.py` reads the class setting); no new database role: the console's reads
  and the timers run as `arkacademy_app` under `app.class_id` (PLT-D16 needs no addition, so `tests/pg.py`'s list and PLT-Q11 are untouched); tests `test_class_rls.py`
- [x] 2026-12-02 T068 Open questions to the owner PLT-Q13, PLT-Q14, PLT-Q15 are in the spec (section 4); nothing is built that they decide (no real adapter, no price, no hosting)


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
  relay, the dead-letter command and the registry's loader as `arkacademy_app` on every context's real migrations (it failed with `permission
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
  the flags of `--strict` on `*.domain`, `*.application`, `*.contracts`, `arkacademy.shared` and `arkacademy.platform`, the record of
  lint debt and the strict paths of the gate (`[tool.arkacademy.gate]`), the dependencies `asyncpg` (Apache-2.0) and `pyyaml` (MIT);
  Hypothesis profiles `default`, `ci` (500 examples), `deep` (5000; T048) and `mutants` are in `tests/conftest.py`; the mutmut
  paths and the `src/arkacademy/` layout existed. `uv lock` was run once
- [x] 2026-11-29 T003 `.github/workflows/change-gate.yml`: `python3 tools/gate.py` on every push to `main` and every pull request, with
  PostgreSQL 16 and the web client's packages, and a second job for mutation on the changed contexts; read-only token, no environment, no
  secret (checked by `tests/unit/platform/test_workflows.py`); golden T0 and T1 are not wired (007's runner)
- [x] 2026-11-29 T004 `.github/workflows/nightly.yml` (the gate with the deep profile on every context; mutation of every context and of
  the shared kernel) and `release.yml` (started by hand: checks the evaluation verdict for a digest, fails closed while its signature
  cannot be verified: PLT-Q6; no deploy step, no environment, no secret); golden T2 and T3 are not wired
- [x] 2026-11-29 T006 The migrator: `platform/application/migrator.py` with the plan (`domain/migrations.py`: names, checksums, order,
  history, destructive statements, role statements), the PostgreSQL store (`adapters/pg_migrations.py`, one transaction per
  migration, an advisory lock) and the command (`python -m arkacademy.platform.adapters.migrate`, `ARKACADEMY_DATABASE_URL`); PLT-D9,
  PLT-D12, PLT-D16, PLT-D17. Every context's real migrations apply on PostgreSQL 16
- [x] 2026-11-29 T010 Shared kernel `src/arkacademy/shared/` verified and completed: ids, clock, event envelope, results, child-data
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
