# Plan: Platform

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-02 b (PLT-2026-12-02: the class extension built; before: PLT-2026-11-30)

## Decisions in force

The decisions PLT-D1 to PLT-D31 are in [spec.md](./spec.md); PLT-D16 to PLT-D26 were added when the platform was built, PLT-D27 to PLT-D31 with the group facilitator (2026-12-02).

## How the code realises the spec

```text
pyproject.toml                 # uv; ruff; mypy (the flags of --strict on domain, application, contracts, shared, platform); pytest; mutmut paths;
                               # the change gate's strict paths and lint record; import contracts are in .importlinter
src/arkacademy/shared/         # ids, clock, events (envelope), result types, scopes, lexicon (semantics: 003), child-data value types
src/arkacademy/platform/       # layered like every context (PLT-D18)
├── domain/                    # pure: telemetry (allow-list by shape, error summaries), collector configuration, production checks,
│                              #   scoped (scope helpers, reference models), rls (the lint), roles, migrations (plan, destructive
│                              #   statements, role statements), outbox, model, routes, wire (the Messages API), recording, costs
│                              #   (hour buckets, local days, cost lines, dollars), schedule (slots of an interval, a day, a week);
│                              #   (PLT-2026-12-02) class_prompt (the group prompt's context), room_transport (the room's types and failures,
│                              #   the latency budget and its report), class_timers (a timer's states), console (the console's routes, errors, body)
├── application/               # Telemetry, the migrator, the outbox relay and its dead letters, the model gateway (Gateway, SyncGateway, Routes,
│                              #   ledger, record and replay), the processor registry check, scope transactions, costs (the recorder
│                              #   and the export), jobs (the scheduler); (PLT-2026-12-02) room (the port, `LatencyMeter`, the class route),
│                              #   class_timers (`ClassTimers`, `class_jobs` and their ports), console (`ConsoleHost`, the authenticator and backend ports)
├── adapters/                  # exporters; PostgreSQL: catalog, migration store and the `migrate` command, outbox store and the `outbox_admin`
│                              #   command for dead letters, registry, the cost stores and the `costs_admin` command, the job store
│                              #   and the `jobs_admin` command; the same stores in memory; the Messages API over httpx; fakes; recordings;
│                              #   migrations/0001_platform.sql, 0002_platform_grants.sql, 0003_platform_costs.sql, 0004_platform_jobs.sql,
│                              #   0005_platform_class_timers.sql; (PLT-2026-12-02) fake_room, room_harness, memory_class_timers, pg_class_timers,
│                              #   http_console, http_console_security, fake_console
├── contracts/                 # what contexts import: ModelPort, TelemetryPort, OutboxHandler, scope helpers, processors, CostExport, Job
│                              #   and the schedules (flat re-exports); (PLT-2026-12-02) `contracts.room`, `contracts.class_prompt`,
│                              #   `contracts.class_timers`, `contracts.console`
└── model_gateway/             # the façade: build_gateway, build_sync_gateway (refuses where a capturing integration is on)
tools/                         # check_invariants.py, run_mutants.py, run_mutmut.py, make_mutant.py, gate.py
formal/<context>/              # TLA+ models (the runner is not built: T032)
infra/                         # not built: Dockerfiles, compose for dev, collector configuration, deploy scripts (T002, T013b, T040)
.github/workflows/             # change-gate.yml, nightly.yml, release.yml
```

**The change gate** (`python3 tools/gate.py`, run as it is by `change-gate.yml`; PLT-D22): ruff → mypy → import-linter →
`tools/check_invariants.py` (artifact mode, then code mode for the changed contexts) → the tools' own tests → every test with the CI
profile and a PostgreSQL 16 (a run that skipped the integration tests for want of it, or whose server would not start, fails) →
`tools/run_mutants.py` for the invariants of the changed contexts. Mutmut is a second job (`--mutation`) that measures each package whose
own code or tests changed, the shared kernel included, one run per package; the nightly measures them all. The formal runs and the
golden scenarios are not wired. Lint debt of the contexts written before the gate is recorded per directory in `pyproject.toml` and may
only go down; the platform and the shared kernel allow none. A change to the shared kernel, the tools, the test support, `.importlinter`
or `pyproject.toml` counts as a change to every context's curated mutants (minutes), and to nobody's mutation score (hours).

**Hypothesis profiles** (`tests/conftest.py`, not the platform's): `default` (100 examples), `ci` (500), `deep` (the nightly's: 5000, registered
2026-11-30, T048) and `mutants` (200, derandomized) exist, and the gate refuses a profile that the file does not register with a message
instead of pytest's stack trace. The platform's state machines are bounded in the test files (40 runs of 20 to 25 steps).

**Model gateway** (FR-PLT-5): per route a configuration (model, effort, timeout, output schema, cache breakpoints,
fallbacks, inference geography, processor entry); refusals and timeouts are typed results, never exceptions; record and
replay keyed by a hash of the request; cost per route, processor and active learner-month recorded for `008` SC-OUT-9.

**Isolation sweep** (with every release): the T1 suite runs two synthetic households (one with siblings) whose child
values are canaries; a sweep of every schema, of the recorded prompts and of the telemetry backend finds no foreign canary
(PLT-P2, SC-PLT-6). As built, the sweep is `platform.adapters.pg_catalog.sweep`, which finds each canary in the rows of its own child
only, run by `tests/integration/platform/test_learner_isolation.py` against every context's real migrations as a role that does not
bypass row-level security; the golden scenarios GS-PRIV-01 and GS-PRIV-02 are 007's.

## What a context takes from the platform

A context imports `arkacademy.platform.contracts` and nothing else of the platform (the layers and independence contracts of `.importlinter`
enforce it); its composition root wires the implementations from `platform.application`, `platform.adapters` and `platform.model_gateway`.

| Need | Take | Do |
|---|---|---|
| Announce an event | `outbox_ddl(schema)`, `OutboxSource` | Put the standard outbox table in the context's first migration and insert a row in the transaction of the change it announces |
| Consume events | `OutboxHandler`, `OutboxRow`, `RetryLater`, `GiveUp` | A handler's `handle(row)` is idempotent (a row comes at least once, `row.attempt` above 1 is a redelivery); the composition root calls `Relay.register(source, topic, name, handler)` with a stable name and runs `Relay.run_forever` in the API process, as the application's role (the platform's tables are granted to it by 0002, PLT-D24; the context's migration adds `outbox_grants(schema)` after `outbox_ddl(schema)`); an operator looks at the dead letters with `python -m arkacademy.platform.adapters.outbox_admin dead` and puts one back with `requeue` |
| Call a model | `ModelPort`, `SyncModelPort`, `ModelRequest`, `ModelReply`, `ModelFailure`, `FailureKind`, `Permit` | Name a route, pass the child gate's `GateToken` as `permit` on a route that carries a child's data, branch on the typed failure and fall back to the domain's script (TUT-P3); tests use `ScriptedModel` (and `ScriptedTransport` for the real `Gateway`); routes are configured in `Routes` by the composition root, each tied to a registry entry |
| Run work on a schedule | `Job`, `Every`, `Daily`, `Weekly`, `GiveUp`, `RetryLater` | Hand the composition root `Job("progress.weekly_report", Weekly(6, time(18, 0), "Asia/Seoul"), service.render_due)`: an **idempotent** async body that does what is due *now*; the root registers it with `Scheduler`, whose `serve` runs every job once per slot across the processes that serve it, tries a failure again, and keeps the history (`python -m arkacademy.platform.adapters.jobs_admin runs`); work every process must do (flushing the ledger) is not a job |
| Read what the model cost | `CostExport`, `CostLine` | `lines(start, end)` gives the lines of the local days (Korea's by default) in micro-dollars by route, processor and category; map a `CostLine` to your own row (`008`: `CostRow`); `unpriced_calls` counts the replies that have no line |
| Emit telemetry | `TelemetryPort`, `TelemetryAttributes`, `NullTelemetry` | Attributes are ids, names, enum labels, counts, numbers, flags and durations under the keys of `domain.telemetry.KEYS`; a new key, span, metric or event is a reviewed addition there, in the same change as the code that emits it |
| Keep a child's data apart | `LearnerScope`, `GuardianScope`, `scoped_transaction`, `bind_row`, `ScopedValue`, `require_scope`, `ScopedCache`, `assert_rls_enforced` | Every child-data repository method takes a scope and runs in `scoped_transaction`; the child of a written row is the scope's (`bind_row`); `assert_rls_enforced` at startup |
| Disclose a processor | `ProcessorDeclaration`, `StartupCheckFailed` | An outbound adapter declares the registry entry it was built for, the hosts it calls and its region; the composition root calls `ensure_startup`; an entry is added by a reviewed migration (`registry_insert_sql`), which is the owner's (AGENTS.md) |
| Own tables | `src/arkacademy/<context>/adapters/migrations/NNNN_name.sql` | Applied by `python -m arkacademy.platform.adapters.migrate`: additive, a destructive statement needs `-- destructive-approved: <LABEL>`, no role statement (roles are the platform's), every table with a `child_id`, `learner_id` or `guardian_id` column forced row-level security and a policy tied to `app.child_id` or `app.guardian_id` |

## What the other contexts wait for from the platform (2026-11-30)

| Context and task | Waits for | The platform's part | State |
|---|---|---|---|
| `002` T036 | `EvidenceConsumer.handle` on the relay for `tutoring.evidence` and `tutoring.lifecycle`; grants on `progress`; a role for the nightly audits | `Relay.register`; the platform's tables are granted to the application's role (PLT-D24); the grants on `progress` are `002`'s migration (PLT-Q8); the audits' role is PLT-Q11 | relay built; the role waits for the coordinator's word (T051) |
| `002` T037, `003` T091, `004` T090, `008` T043 | the platform's scheduler | `Job`, the schedules, `Scheduler`, `jobs_admin` (PLT-D26) | built; the composition root registers the contexts' jobs (T053) |
| `004` T048 (FAM-Q8) | a role for the relay and one for the audits | none for the relay: the outbox names no child and the application's role has the three grants of `outbox_grants` (PLT-D24); the audits' is PLT-Q11 | answered |
| `004` T090 | the commit times of rows (`pg_xact_commit_timestamp`) | `track_commit_timestamp = on` is a server setting of the database the deployment creates (T040, T002) | open: infrastructure |
| `005` T040, `008` T041, `006` T047 | a unit of work for synchronous adapters and `Tx` handles | `scoped_transaction` is the async primitive; `family.adapters.pg_family.PgTx` is the synchronous handle that exists (role, scope, lock timeout); a shared synchronous unit of work is not built | open decision (T054) |
| `005` T041, `007` | the model gateway behind their ports | `ModelPort` and `Gateway.complete(request, permit)`; each context maps its own port in its own adapter; `005`'s `CLAUDE_ENTRY` names the endpoint `platform.model_gateway`, which is not the registry entry's `api.anthropic.com`: until the two are one entry, classifiers fail closed | built; the mapping and the entry are theirs and the owner's (PLT-Q5) |
| `006` T037, `010` T002 | registry rows for Azure, Claude and Nuance | `registry_insert_sql`; adding an entry is a reviewed migration and the owner's (AGENTS.md, PLT-Q5) | owner |
| `006` T001, T047 | an entry point and container for the gateway; the object store's `put` and `delete_prefix` | none yet: the hosting and the store's provider are the owner's (PLT-Q1, VOX-Q10) | blocked on the owner |
| `008` T042 | `CostExports` | `CostExport.lines`, `CostLine` (PLT-D25) | built; `008` maps a `CostLine` to its `CostRow` |
| `008` T036b | an image that pins the analysis by digest; a statistics dependency | infrastructure (T040) and a decision with `009` | open |

**How a process starts** (what the composition root, which belongs to no context yet, calls, in this order): `require_safe_environment(os.environ)`
(no payload-capturing integration in production); the migrator runs once per deploy, as the owner (`python -m arkacademy.platform.adapters.migrate`);
connect as the application's login and `await assert_rls_enforced(connection)`; `registry = await load_registry(connection)` and
`ensure_startup(registry, routes.declarations())`; `UsageLedger()` and `build_gateway(routes, ledger=ledger, telemetry=telemetry)`; then four
tasks that end when one `asyncio.Event` is set: `UsageRecorder(ledger, PgUsageStore(connect)).run_forever(stop)` (it flushes once more as it stops),
`Relay(PgRelayStore(connect), clock).run_forever(stop)` with every consumer registered, `Scheduler(PgJobStore(connect), clock).serve(stop)` with
every context's jobs registered, and the contexts' own servers. The voice gateway is another process and does the first four steps for itself.

## Technical context

**Language/runtime**: Python 3.12 (uv); Node for the web build only · **Storage**: PostgreSQL 16 · **Testing**: pytest,
Hypothesis, mutmut, import-linter, Apalache and TLC for formal models · **Constraints**: change gate ≤ 15 minutes; no child
data in telemetry; a region in Korea for storage and services; model inference per PLT-D11

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| PLT-P1 | `platform/domain/telemetry.py` (allow-list by shape, summaries), `shared/childdata.py`, `domain/collector.py`, `domain/production.py`, `adapters/exporters.py` | random emissions with child-data values, a vendor's own spans and logs, any environment, a gateway call, a relay delivery | `mu-1`…`mu-4` | canary audit on the real migrator, registry, gateway and relay on PostgreSQL with a simulated collector (the real collector is T020b) | — |
| PLT-P2 | `platform/domain/{scoped,rls,roles}.py`, `application/scope.py`, `adapters/pg_catalog.py`, the contexts' repositories and policies, `LearnerContext` (001), caches, the migration lint | two households with siblings sharing two tablets, sessions, caches, the repository's reference model, the realizer's context, reports, migrations | `mu-1`…`mu-4`; (PLT-2026-12-02) `mu-5`…`mu-7`: group prompts, the room cache, a child repository taking a `ClassScope` | forced RLS as a role that does not bypass it, the canary sweep of every schema, of prompts and of telemetry, the real SQL without the lint; (PLT-2026-12-02) class tables under `app.class_id` and the class store in the sweep | — |

## Built: PLT-2026-12-02

Tasks T060 to T066 and T068 are done, T067 and T069 to T072 are open (tasks.md); decisions PLT-D27 to PLT-D31 in spec.md; contracts in `contracts/`. Where it landed: `shared/scope.py` (`ClassScope`, `OperatorScope`, `require_child_scope`:
the `004` session's, read and used here), `platform/domain/{class_prompt, room_transport, class_timers, console}.py` and the class parts of `domain/{scoped, rls}.py`, `platform/application/{room, class_timers, console}.py`,
`platform/adapters/{fake_room, room_harness, memory_class_timers, pg_class_timers, http_console, http_console_security, fake_console}.py` and `0005_platform_class_timers.sql`, and `platform/contracts/{room, class_prompt, class_timers,
console}.py`. No new dependency: server-sent events are plain ASGI streaming over Starlette, which the portal already uses; a WebRTC or conference client library is adopted only with the real adapter (PLT-Q13) and after the
licence check of the dependency rules. Constitution check: I (isolation of a room, no video ingestion by construction), II, III (PLT-P2 extended with proof and evidence), VIII (spans carry ids, enums and milliseconds only), IX
(no new infrastructure: the scheduler and the database carry the timers), X (the budget's numbers are proposals).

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

### 2026-12-02 · PLT-2026-12-02 b (the platform of a facilitated class)

**New tests**: 274 (217 unit: `test_class_scope`, `test_class_rls`, `test_room_transport`, `test_room_meter`, `test_class_timers`, `test_console_domain`, `test_console_host`, `test_console_http`, `test_group_contracts`; 15
contract, `tests/contract/platform/test_room_transport.py`; 17 property, `test_group_isolation.py`; 25 integration on PostgreSQL 16, `test_class_timers_pg.py` and `test_class_isolation_pg.py`). The platform, kernel, architecture and
infra suites passed together (2,220 passed, 1 skipped) before these last additions, with three failures that are other contexts' work in flight and not the platform's: `test_gate`'s list of the gate's contexts and
`test_workflows`' nightly matrix lack `facilitation`, and the domain-imports architecture test finds `curriculum/domain` importing its own `contracts`.

**Curated mutants** (`python3 tools/run_mutants.py --only PLT-P1 --only PLT-P2`): 11 of 11 killed, each by its own invariant's tests (PLT-P2 `mu-5` to `mu-7` are new, `mu-2` and `mu-4` were re-made because the code they patch changed).

**Mutation** (`python3 tools/run_mutmut.py platform`, `shared`, `--max-children 2`): platform application 98.2 % (2,128 of 2,166), platform domain 98.2 % (3,282 of 3,343) (97.7 % application on the first complete run with the extension, before the tests below); the shared kernel
98.3 % (586 of 596). The survivors of the new code were the default lease and batch of `class_jobs`, the validation's boundary at 1 and the arguments of one warning log: a test pins each, and the confirming run is the figure above. The earlier survivors are the reviewed equivalents of 2026-11-30. A first run measured 70 % because a test read `specs/` from the copy that the mutation run works in, where there is none:
the test skips there now, and the lesson is that a test of this package reads no file outside `src` and `tests`.

**What the evidence is**: PLT-P2's group extension has proof elements S6 to S8 and a world (`group_world.py`) of a class of three children from two households, a guest and a second class, with every record, nickname and spoken line a
canary; `pt-step` runs from every world satisfying J, with the extension's counterexamples as `@example`s and as negative controls (a room cache keyed by the class, a prompt that accepts values read under another scope, a
child-record repository that accepts a class scope, a class table the lint would have to refuse, a record in the class store or an operator view, a nickname or another class's words in the wrong place), and the PostgreSQL
integration shows the same on real policies, as the application's role, through the migrator, with the sweep. The latency budget is measured on the fake room's virtual clock: nothing real was timed, so **no figure of the budget
is a measurement of a real conference** (PLT-Q13, PLT-Q14).

**Not built**: the real conference adapter, the Seoul hosting, the composition root (T053, T067), the operator's sign-in and the console's screen (T072), the retention of `job_runs` (T070), the hoisting of the guards (T071), the
reconciliation of the timers with `011`'s outbox rows (T069).

### 2026-11-30 · PLT-2026-11-30

**Tests of the platform and the shared kernel**: 1,912, of which 1,522 unit (`tests/unit/platform`), 229 unit of the kernel (`tests/unit/shared`),
20 property, 110 integration on PostgreSQL 16 and 31 contract (one live test, skipped without `ANTHROPIC_LIVE=1`). The integration tests need
PostgreSQL 16 (`tests/pg.py`'s throwaway server) and skip without it; the gate fails a run that skips them. The whole suite of the repository
passed on the tree committed as 12c3fa2 (8,752 passed, 102 skipped, none failed); the run of the tree with PLT-D24 to PLT-D26 is in the report.

**Curated mutants** (`python3 tools/run_mutants.py --only PLT-P1 --only PLT-P2`): 8 of 8 killed, each by its own invariant's tests (PLT-P1
`mu-1` to `mu-4`, PLT-P2 `mu-1` to `mu-4`; four were regenerated with `tools/make_mutant.py` after the edits to `telemetry.py` and `scoped.py`). PLT-P1 `mu-4` (a forbidden tracing switch taken out of the list) was killed only by luck of a derandomized sample once the registry grew two names: a unit test that writes the lists out literally kills it on purpose now.

**Mutation** (`python3 tools/run_mutmut.py platform` and `shared`, two runs on 2026-11-30, domain >= 90 %, application >= 80 %): platform
application 1,565 of 1,584 mutants detected (98.8 %) and domain 2,450 of 2,478 (98.9 %), the cost export, the scheduler and their schedules included; shared kernel domain 561 of 571 (98.2 %). The first run
of the build measured 92.9 %, 84.7 % and 77.1 %: the survivors then were error messages nobody pinned, the exact bytes of forms the platform fixes
and the lexical rules of the migration reader, which `test_golden_forms`, `test_guards_pinned`, `test_telemetry_pinned`, `test_sql_lexing`,
`test_small_pins`, `test_application_pins` and `tests/unit/shared/test_kernel_pinned` pin now. The survivors of that run (23 + 15 + 14) were
read one by one (FR-PLT-3: a survivor is killed or explained here): none is a behaviour that a test could tell apart, except the seven that
tests written afterwards kill (a second outage of the relay's store after a recovery, two deliveries put back by someone else in one requeue,
the frames that an odd exception type or a bad node name must not cost a summary, a base URL that ends in `X`, a rejection code of separators
alone, an envelope whose data was changed to hold NaN). *Equivalent by construction*: an argument that is the default (`ensure_ascii=True` of `json.dumps`, the `byteorder` of `int.from_bytes`,
`MetricRecord`'s `is_count=True`, `datetime`'s minute 0); a falsy value in the place of `False` (`ensure_ascii=None`, `allow_nan=None`); a
value that is replaced before it is read (the start times of a span scope, the id generator's first counter and last millisecond); a default
that another check makes unreachable (`environ.get(name, "")` against a name that no set tested contains, the environment that
`validate_environment` derives itself, `strict=` of a `zip` over two tuples of one length, a requested delay of 0 that `max` ignores, the
registrations of a topic, which the store never claims without); a boundary that cannot be reached (the index `str.find` gives after an opening
mark is never 0, a scan that stops one step past the end of the text, the newest version of a context starts at 1 because a gap is refused, a
problem without a version is never tied with one that has it); and the ledger's key for a failed call (`""` against another model name,
never read back). Nothing is excluded from the score.

**Lint and types**: ruff reports nothing on `src/arkacademy/{platform,shared}` and on the platform's and the kernel's tests, and mypy
(`--strict` flags) nothing on `platform` and `shared`. The contexts written before the gate carry 420 ruff findings in 24 directories (231 of
them the formal models of `tutoring`) and 108 mypy findings in 5 directories, recorded in `pyproject.toml`; the gate lets them only go down.
The records allow exactly what `004-family`'s committed test files carry (43 ruff findings in four directories: `tests/integration/family` 21, of
which `test_consent_flow.py` 14 and `test_pg_storage.py` 5; `tests/unit/family` 15, of which `test_gate_service.py` 8; `tests/property/family` 5;
`tests/fixtures/family` 2), 4 in `src/arkacademy/family` and 15 of mypy: none is over, and the parent portal's own files add none. `formal/tutoring` is
over its record on 2026-11-30 (241 findings, the record allows 231): the tutoring agent's edits of that day added ten, the gate fails on ruff until
they are fixed, and no record was raised for them.

**Found in the other contexts and the shared tree, to be decided by their owners** (none changed here): `008-outcomes` opens rows by
`app.role = 'ops'` (PLT-Q9); `progress` and `outcomes` grant the application role nothing (PLT-Q8); `.importlinter` has no `tutoring-speech`
or `GateToken` contract (T005); `tests/integration/family/test_postgres_rls.py` imports `KNOWN_GAPS` (the name stays, empty). Fixed since the
first build by their owners and re-checked here: the roles of `005-safety`'s migration (T045), the ten tables of `004-family` (T046), `tests/pg.py`'s
cleanup of its databases (the platform's own override is gone).

**Not built**: see section 3 of `spec.md` (the real collector, the OpenTelemetry SDK exporter, infra, environments and deploy, the formal
runner, the golden scenarios of the gate and the nightly).

### 2026-11-29 · PLT-2026-11-29

**Built** (see `tasks.md`): the evidence of PLT-P1 and PLT-P2, `tools/gate.py`, the three workflows, the lint's policy shapes and the
roles bootstrap, the notice for policies opened by another setting.

**Tests of the platform and the shared kernel**: counted at the end of the build, in the entry of 2026-11-30 above.

**Curated mutants**: eight, in the entry above.

**Mutation**: measured on 2026-11-30, in the entry above.

**Lint and types**: ruff and mypy report nothing on `platform` and `shared`; the debt of the older contexts is recorded in `pyproject.toml`.

**Defects the evidence and the real migrations found** (each amended in the spec, none weakening an invariant): the lint counted a policy
`USING (true)` as protection; the destructive-statement check refused `008-outcomes` 0001 for a trigger that forbids truncation and for
a stored function's body (only what applying a migration runs counts now); the property tests found that a vendor's trace or metric had
been given a log body by the generator (a defect of the test's model, fixed there); the migrator's own PostgreSQL test of the real
migrations caught the roles `005-safety` creates (PLT-D16).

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
