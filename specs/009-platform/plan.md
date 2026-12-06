# Plan: Platform

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-03 b (PLT-2026-12-03 c: LangGraph and its PostgreSQL checkpointer; before: PLT-2026-12-03 b: the redefinition for the Socratic AI Tutor; PLT-2026-12-03: the group program removed; PLT-2026-11-30)

## Decisions in force

The decisions PLT-D1 to PLT-D26 and PLT-D32 to PLT-D40 are in [spec.md](./spec.md): PLT-D16 to PLT-D26 were added when the platform was built and PLT-D32 to PLT-D37 by the redefinition of 2026-12-03 b and PLT-D38 to PLT-D40 by LangGraph's approval of 2026-12-03 c; PLT-D10 and PLT-D11 (hosting in Korea, inference geography for the Korean pilot) and PLT-D27 to PLT-D31 (the group program) are withdrawn rows, the first two replaced by PLT-D32 and PLT-D33.

## How the code realises the spec

```text
pyproject.toml                 # uv; ruff; mypy (the flags of --strict on domain, application, contracts, shared, platform, composition); pytest; mutmut paths;
                               # the change gate's strict paths and lint record; import contracts are in .importlinter
src/socratic_ai_tutor/shared/         # ids, clock, events (envelope), result types, scopes, lexicon (semantics: 003, rebuilt for concealed terms:
                                      #   T112), learner-data value types (`learnerdata`, renamed with the identifiers, T103)
src/socratic_ai_tutor/platform/       # layered like every context (PLT-D18)
├── domain/                    # pure: telemetry (allow-list by shape, error summaries), collector configuration, production checks,
│                              #   scoped (scope helpers, reference models), rls (the lint), roles, migrations (plan, destructive
│                              #   statements, role statements), outbox, model, routes, wire (the Messages API), recording, costs
│                              #   (hour buckets, local days, cost lines, dollars), schedule (slots of an interval, a day, a week)
├── application/               # Telemetry, the migrator, the outbox relay and its dead letters, the model gateway (Gateway, SyncGateway, Routes,
│                              #   ledger, record and replay), the processor registry check, scope transactions, costs (the recorder
│                              #   and the export), jobs (the scheduler)
├── adapters/                  # exporters; PostgreSQL: catalog, migration store and the `migrate` command, outbox store and the `outbox_admin`
│                              #   command for dead letters, registry, the cost stores and the `costs_admin` command, the job store
│                              #   and the `jobs_admin` command; the same stores in memory; the Messages API over httpx; fakes; recordings;
│                              #   migrations/0001_platform.sql, 0002_platform_grants.sql, 0003_platform_costs.sql, 0004_platform_jobs.sql
├── contracts/                 # what contexts import: ModelPort, TelemetryPort, OutboxHandler, scope helpers, processors, CostExport, Job
│                              #   and the schedules (flat re-exports)
└── model_gateway/             # the façade: build_gateway, build_sync_gateway (refuses where a capturing integration is on)
src/socratic_ai_tutor/composition/    # the composition root: table (topics, consumers, jobs, processes), handlers, wiring (T053, T094); it belongs to
                                      #   no context and only wires
content/kb/                    # not in the repository yet: the exported essays, private; read by `003`'s importer command only; in no image (PLT-D35)
tests/architecture/            # the import contracts and Dependency Rule 4's licence test, with its named exception list in `pyproject.toml` (PLT-D38)
src/socratic_ai_tutor/platform/adapters/   # also: `pg_scoped_connection.py`, the scoped psycopg connection for a thread schema, with
                                           #   `application/thread_lease.py` and `domain/thread_schema.py` (T133, built; with 001's checkpointer module,
                                           #   the only modules that import `psycopg`, PLT-D40)
src/socratic_ai_tutor/tutoring/adapters/   # 001's: the checkpointer module (LangGraph's PostgresSaver inside a lease, with the gate token around each
                                           #   operation; not built) and the migration of the schema `tutoring_cp` (`0003_tutoring_cp.sql`, built, PLT-D39,
                                           #   PLT-D40) with the purge target `thread_purge.py` (T131, built)
tools/                         # check_invariants.py, run_mutants.py, run_mutmut.py, make_mutant.py, gate.py
formal/<context>/              # the formal models: `formal/tutoring` holds Python models and their checker, and no `.tla` file exists;
                               #   the Apalache and TLC runner is not built (T032)
infra/                         # not built: Dockerfiles, compose for dev, the audio platform's dev server and configuration (T108), collector
                               #   configuration, deploy scripts (T002, T013b, T040)
.github/workflows/             # change-gate.yml, nightly.yml, release.yml
web/                           # built by the gate's `web` step (`npm run check`, `npm run build`); its pages belong to `006` and `004`
```

**The change gate** (`python3 tools/gate.py`, run as it is by `change-gate.yml`; PLT-D22): ruff → mypy → import-linter →
`tools/check_invariants.py` (artifact mode, then code mode for the changed contexts) → the tools' own tests → `web` (when `web/**` or
`tests/e2e/**` changes, or git cannot say: `npm run check`, which is `tsc`, vitest and the licence walk, then `npm run build`) → every test with
the CI profile and a PostgreSQL 16 (a run that skipped the integration tests for want of it, or whose server would not start, fails; so does a run
of a change under `web/` whose browser tests skipped for want of node, Playwright or Chromium; the golden scenarios T0 and T1 are tests of this
run, played on the adapters that `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names, which the gate and the workflows set alike) →
`tools/run_mutants.py` for the invariants of the changed contexts. Mutmut is a second job (`--mutation`) that measures each package whose
own code or tests changed, the shared kernel included, one run per package; the nightly measures them all. The formal runs and the golden
scenarios T2 and T3 are not wired. The `strict` paths of `pyproject.toml` (the platform, the shared kernel, the composition root, `outcomes`,
`safety`, `vision`, `evaluation`, `tests/golden`, their tests and `tools/gate.py`) may have no lint finding; the lint debt of the contexts
written before the gate is recorded per directory and may only go down. A change to the shared kernel, the tools, the test support,
`.importlinter` or `pyproject.toml` counts as a change to every context's curated mutants (minutes), and to nobody's mutation score (hours).
The English-only ratchet of PLT-D37 (T113) is a further record of the same kind.

**Hypothesis profiles** (`tests/conftest.py`, not the platform's): `default` (100 examples), `ci` (500), `deep` (the nightly's: 5000, registered
2026-11-30, T048) and `mutants` (200, derandomized) exist, and the gate refuses a profile that the file does not register with a message
instead of pytest's stack trace. The platform's state machines are bounded in the test files (40 runs of 20 to 25 steps).

**Model gateway** (FR-PLT-5): per route a configuration (model, effort, timeout, output schema, cache breakpoints,
fallbacks, inference geography, processor entry, whether the route carries a learner's data); refusals and timeouts are typed results, never
exceptions; record and replay keyed by a hash of the request; cost per route, processor and active learner-month recorded for `008` SC-OUT-9.
The routes are the contexts' configuration (the realizer, the classifiers, the judges, the guards); the platform names none. The one route that
would carry the owner's essays, the drafting of inquiries (`003`), exists only if the owner allows it (PLT-Q18): it carries no learner's data,
has its own registry entry and is a route like any other.

**Isolation sweep** (with every release): the T1 suite runs synthetic learners whose values are canaries; a sweep of every schema, of the
recorded prompts and of the telemetry backend finds no foreign canary (PLT-P2, SC-PLT-6). As built, the sweep is
`platform.adapters.pg_catalog.sweep`, which finds each canary in the rows of its own learner only, run by
`tests/integration/platform/test_learner_isolation.py` against every context's real migrations as a role that does not bypass row-level
security, over two households, one with siblings; T101 widens the world to two adult accounts on one browser, a household with two minors and a
guardian who is also an adult learner. The golden scenarios GS-PRIV-01 and GS-PRIV-02 are 007's.

## What a context takes from the platform

A context imports `socratic_ai_tutor.platform.contracts` and nothing else of the platform (the layers and independence contracts of `.importlinter`
enforce it); its composition root wires the implementations from `platform.application`, `platform.adapters` and `platform.model_gateway`.

| Need | Take | Do |
|---|---|---|
| Announce an event | `outbox_ddl(schema)`, `OutboxSource` | Put the standard outbox table in the context's first migration and insert a row in the transaction of the change it announces |
| Consume events | `OutboxHandler`, `OutboxRow`, `RetryLater`, `GiveUp` | A handler's `handle(row)` is idempotent (a row comes at least once, `row.attempt` above 1 is a redelivery); the composition root calls `Relay.register(source, topic, name, handler)` with a stable name and runs `Relay.run_forever` in the API process, as the application's role (the platform's tables are granted to it by 0002, PLT-D24; the context's migration adds `outbox_grants(schema)` after `outbox_ddl(schema)`); an operator looks at the dead letters with `python -m socratic_ai_tutor.platform.adapters.outbox_admin dead` and puts one back with `requeue` |
| Call a model | `ModelPort`, `SyncModelPort`, `ModelRequest`, `ModelReply`, `ModelFailure`, `FailureKind`, `Permit` | Name a route, pass the learner gate's `GateToken` as `permit` on a route that carries a learner's data, branch on the typed failure and fall back to the domain's script (TUT-P3); tests use `ScriptedModel` (and `ScriptedTransport` for the real `Gateway`); routes are configured in `Routes` by the composition root, each tied to a registry entry |
| Run work on a schedule | `Job`, `Every`, `Daily`, `Weekly`, `GiveUp`, `RetryLater` | Hand the composition root `Job("progress.weekly_report", Every(3600), service.render_due)`: an **idempotent** async body that does what is due *now*, and that reads each recipient's own zone itself (learners live in many zones, with daylight-saving time: a `Daily` or `Weekly` in one named zone suits only the operator's own day, such as a nightly audit, PLT-Q20); the root registers it with `Scheduler`, whose `serve` runs every job once per slot across the processes that serve it, tries a failure again, and keeps the history (`python -m socratic_ai_tutor.platform.adapters.jobs_admin runs`); work every process must do (flushing the ledger) is not a job |
| Read what the model cost | `CostExport`, `CostLine` | `lines(start, end)` gives the lines of the local days (in the zone the caller names, PLT-Q20) in micro-dollars by route, processor and category; map a `CostLine` to your own row (`008`: `CostRow`); `unpriced_calls` counts the replies that have no line |
| Emit telemetry | `TelemetryPort`, `TelemetryAttributes`, `NullTelemetry` | Attributes are ids, names, enum labels, counts, numbers, flags and durations under the keys of `domain.telemetry.KEYS`; a new key, span, metric or event is a reviewed addition there, in the same change as the code that emits it |
| Keep a learner's data apart | `LearnerScope`, `GuardianScope`, `scoped_transaction`, `bind_row`, `ScopedValue`, `require_scope`, `ScopedCache`, `assert_rls_enforced` | Every learner-data repository method takes a scope and runs in `scoped_transaction`; the learner of a written row is the scope's (`bind_row`); `assert_rls_enforced` at startup |
| Disclose a processor | `ProcessorDeclaration`, `StartupCheckFailed` | An outbound adapter declares the registry entry it was built for, the hosts it calls and its region; the composition root calls `ensure_startup`; an entry is added by a reviewed migration (`registry_insert_sql`), which is the owner's (AGENTS.md) |
| Own tables | `src/socratic_ai_tutor/<context>/adapters/migrations/NNNN_name.sql` | Applied by `python -m socratic_ai_tutor.platform.adapters.migrate`: additive, a destructive statement needs `-- destructive-approved: <LABEL>`, no role statement (roles are the platform's), every table with a `learner_id` or `guardian_id` column forced row-level security and a policy tied to `app.learner_id` or `app.guardian_id` |
| Checkpoint a graph | the schema `tutoring_cp` of PLT-D39 and the lease of PLT-D40 | Make the library's tables, as its `setup()` makes them at the locked version, and the platform's additions in your own migration (never call `setup()`); take the connection from the platform's scoped-connection module for one learner and hold the learner's gate token around each operation (the shape of `AudioGate`); the thread id is the session id; list the schema in the deletion manifest; emit `graph.node` with a label and nothing else about the graph |

## What the other contexts wait for from the platform (2026-11-30, read again 2026-12-03 b)

| Context and task | Waits for | The platform's part | State |
|---|---|---|---|
| `002` T036 | `EvidenceConsumer.handle` on the relay for `tutoring.evidence` and `tutoring.lifecycle`; grants on `progress`; a role for the nightly audits | `Relay.register`; the platform's tables are granted to the application's role (PLT-D24); the grants on `progress` are `002`'s migration (PLT-Q8); the audits' role is PLT-Q11 | relay built; the role waits for the coordinator's word (T051) |
| `002` T037, `003` T091, `004` T090, `008` T043 | the platform's scheduler | `Job`, the schedules, `Scheduler`, `jobs_admin` (PLT-D26) | built; the composition table lists the jobs and the root registers them when their bodies exist (T094, T110); a time that belongs to a learner is read in the body of a job, not in its schedule (T105) |
| `004` T048 (FAM-Q8) | a role for the relay and one for the audits | none for the relay: the outbox names no learner and the application's role has the three grants of `outbox_grants` (PLT-D24); the audits' is PLT-Q11 | answered |
| `004` T090 | the commit times of rows (`pg_xact_commit_timestamp`) | `track_commit_timestamp = on` is a server setting of the database the deployment creates (T040, T002) | open: infrastructure |
| `005` T040, `008` T041, `006` T047 | a unit of work for synchronous adapters and `Tx` handles | `scoped_transaction` is the async primitive; `family.adapters.pg_family.PgTx` is the synchronous handle that exists (role, scope, lock timeout); a shared synchronous unit of work is not built | open decision (T054) |
| `005` T041, `007` | the model gateway behind their ports | `ModelPort` and `Gateway.complete(request, permit)`; each context maps its own port in its own adapter; `005`'s `CLAUDE_ENTRY` names the endpoint `platform.model_gateway`, which is not the registry entry's `api.anthropic.com`: until the two are one entry, classifiers fail closed | built; the mapping and the entry are theirs and the owner's (PLT-Q5) |
| `006` T037, `010` T002 | registry rows for the audio platform and the speech providers (the owner's choice, VOX-D26, 2026-12-05: the three self-hosted entries are **written as data** in `voice/adapters/speech_processors.py` on 2026-12-06 and are checked against `Registry`/`check_declarations` in a unit test, but **no row is inserted and no migration exists**; their `region` text says self-hosted because `ProcessorEntry` has no kind field), the model provider (PLT-Q5) and Nuance Lab (benchmark-only) | `registry_insert_sql`; adding an entry is a reviewed migration and the owner's (AGENTS.md, PLT-Q5) | owner |
| `006` T001, T047 | an entry point and container for the gateway, and the audio platform's server if it is self-hosted; the object store's `put` and `delete_prefix` | none yet: the hosting, the store's provider and the audio platform are the owner's (PLT-Q1, PLT-Q17, VOX-Q10); no transport port is built here (PLT-D34) | blocked on the owner |
| `008` T042 | `CostExports` | `CostExport.lines`, `CostLine` (PLT-D25) | built; `008` maps a `CostLine` to its `CostRow` |
| `008` T036b | an image that pins the analysis by digest; a statistics dependency | infrastructure (T040) and a decision with `009` | open |
| `003` (the importer) | a runtime for the importer command over `content/kb/`; a gateway route for drafting, only if the owner allows it | nothing to build for the command (PLT-D35, T109 guards it); the route waits for PLT-Q18 | owner |
| `001` T160, T163 (the turn graph on LangGraph) | the exact pins, the licence gate's named exception for the `psycopg` family, the import contracts for `langgraph` and `psycopg`, the scoped connection ("the platform's connection factory") and the schema `tutoring_cp` in the migrator with its grants and row-level security | PLT-D38 to PLT-D40; T121, T122, T123, T124, T128 and T133; the owner's confirmation about `psycopg-pool` first (PLT-Q22, T120) | built 2026-12-03 d (the confirmation is the constitution's, T120); `001`'s checkpointer adapter, node wrapper and graph are not |
| `004` (the deletion manifest) | `tutoring_cp` in `LEARNER_DATA_SCHEMAS` and its purge target | the purge role's policies and grants in the migration (T123); the manifest's catalog test (T131) | built 2026-12-03 d (the key, `ThreadsPurgeTarget`; the cross harness does not import while `progress` is refactored, so the manifest's test ran on a scratch copy) |

**How a process starts** (what the composition root of `src/socratic_ai_tutor/composition`, built as a library with its table, handlers and wiring, calls from each process's entry point, which is T053, in this order): `require_safe_environment(os.environ)`
(no payload-capturing integration in production); the migrator runs once per deploy, as the owner (`python -m socratic_ai_tutor.platform.adapters.migrate`);
connect as the application's login and `await assert_rls_enforced(connection)`; `registry = await load_registry(connection)` and
`ensure_startup(registry, routes.declarations())`; `UsageLedger()` and `build_gateway(routes, ledger=ledger, telemetry=telemetry)`; then four
tasks that end when one `asyncio.Event` is set: `UsageRecorder(ledger, PgUsageStore(connect)).run_forever(stop)` (it flushes once more as it stops),
`Relay(PgRelayStore(connect), clock).run_forever(stop)` with every consumer registered, `Scheduler(PgJobStore(connect), clock).serve(stop)` with
every context's jobs registered, and the contexts' own servers. The voice gateway is another process and does the first four steps for itself.

## Technical context

**Language/runtime**: Python 3.12 (uv); Node for the web build only · **Storage**: PostgreSQL 16 · **Testing**: pytest,
Hypothesis, mutmut, import-linter, Apalache and TLC for formal models · **Constraints**: change gate ≤ 15 minutes; no learner
data in telemetry; the region of storage and services is the owner's (PLT-D32); model inference per PLT-D33

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| PLT-P1 | `platform/domain/telemetry.py` (allow-list by shape, summaries), `shared/learnerdata.py`, `domain/collector.py`, `domain/production.py`, `adapters/exporters.py`; the audio platform's retention switches in `production.py` once it is chosen (T108) | random emissions with learner-data values and passages of an essay, a vendor's own spans and logs, any environment, a gateway call on a route with and without a learner's data, a relay delivery | `mu-1`…`mu-4` (meaning unchanged; re-made with the code if the rename stops a patch) | canary audit on the real migrator, registry, gateway and relay on PostgreSQL with a simulated collector (the real collector is T020b); canaries in English, accented Latin, Greek and logic symbols, another script (T100); a real LangGraph graph of stub nodes with canary state (T127) | — |
| PLT-P2 | `platform/domain/{scoped,rls,roles}.py`, `application/scope.py`, `adapters/pg_catalog.py`, the contexts' repositories and policies, `LearnerContext` (001), caches, the migration lint, the schema `tutoring_cp` and the checkpointer's lease (S6) | two adult accounts on one browser, a household of a guardian and two minors on one device, a guardian who is also an adult learner: sessions, caches, the repository's reference model, the realizer's context, a learner's own views, reports, migrations (T101), the checkpoint tables and leases (T126) | `mu-1`…`mu-11` (`mu-5` to `mu-11`, 2026-12-03 d: the lease and the migration) | forced RLS as a role that does not bypass it, the canary sweep of every schema (`bytea` included), of prompts and of telemetry, the real SQL without the lint; the web client's storage (T102); the real checkpointer at the locked version, through the scoped connection, two learners in turn (T126, T133), the purge (T131) and FAM-P1 S1 against the real gate | — |

## Constitution check

- [x] No learner data in telemetry; zero-retention model terms; transfers abroad only as disclosed, the region being the owner's decision per jurisdiction (PLT-D32, PLT-D33); learner isolation for adults and minors (I)
- [x] Context created on the owner's request of 2026-11-27 and amended on the owner's instructions of 2026-12-03 (II)
- [x] The evidence gate enforces principle III; PLT-P1 and PLT-P2 have their proof and evidence, re-read for the Socratic AI Tutor and re-made with the code (T100, T101) (III)
- [x] One model gateway with timeouts and typed failures; the audio platform is a processor behind `006`'s ports, with a registry row (IV)
- [x] Outbox relay at least once with idempotent handlers (V)
- [x] CI runs golden T0/T1 on every change (the adapters of `GOLDEN_ENV`), T2/T3 before releases (VI)
- [x] No vision infrastructure in any build, only the gate flag (VII); OpenTelemetry with redaction (VIII); a monolith and one database (IX); LangGraph is the one orchestration framework, with one named licence exception (IX, Dependency Rule 4, PLT-D38)
- [x] Partner capabilities behind adapters with configuration hashes and benchmarks; costs measured per learner-month, not estimated (X)

## As planned: the redefinition (2026-12-03 b)

No code, test, fixture or mutant patch changes with this amendment (specs only). What the code changes, and in what order; each step is spec
first, in the same commit as its code and tests, with the gate green:

1. **The contexts' removals and the mechanical rename come first** (the owner's order of work, `docs/socratic-pivot-2026-12-03.md`, section 3).
   The platform's part of the rename is T103 (done 2026-12-06): the identifiers `child_*` (`ChildId`, `child_id`, `LearnerScope.child_id`, `Route.child_data`, the
   module `shared.childdata`, the setting `app.child_id` and the `child_id` columns that the lint reads) became `learner_*`. No database exists
   outside the tests, so the migrations may be edited in place and their checksums recomputed, or the SQL names may stay as physical names behind
   the renamed code: T103 decided with the contexts to edit them in place, and the lint (PLT-D17) accepts exactly the names the decision keeps
   (`SCOPE_COLUMNS` = `LEARNER_COLUMNS` plus `guardian_id`). The curated-mutant patches
   of PLT-P1 and PLT-P2 are re-made with `tools/make_mutant.py` when they stop applying
   (`tools/check_invariants.py --code` says which).
2. **The platform's own redefinition**, independent tasks in any order: the evidence of PLT-P1 and PLT-P2 (T100, T101), the web client's storage
   (T102), the telemetry registries (T104), the cost and job defaults (T105), the routes (T106), the importer's guards (T109), the composition
   table after the contexts' own amendments (T110), the gate (T111, T113, T116), the shared kernel after `003`'s and `004`'s amendments (T112).
3. **What waits for the owner** (T107): hosting (PLT-Q1), residency per jurisdiction (PLT-Q16), the audio platform (PLT-Q17: T108 builds its
   infrastructure and T115 its import-contract entry), the drafting route and essay material in live requests (PLT-Q18: T106), the registry's first rows (PLT-Q5), the guardian's view at
   majority (PLT-Q19), the zone of the operator's days (PLT-Q20) and how a reviewer authenticates (PLT-Q21).

| Area | Today | Becomes | Task |
|---|---|---|---|
| Identifiers of the kernel and the platform | `child_*`, `shared.childdata`, `Route.child_data`, `app.child_id` | `learner_*` (the SQL names too, edited in place: no database exists outside the tests) | T103 (done 2026-12-06) |
| Evidence of PLT-P1 | canaries of the earlier product (Korean among them); a world of learners | canaries in English, accented Latin, Greek and logic symbols, another script, essay passages; the importer in the trace | T100 |
| Evidence of PLT-P2 | two households, siblings on two tablets | two adult accounts on one browser, a household of a guardian and two minors, a guardian who is also a learner | T101 |
| Browser storage | `web/src` uses none (read) | a test that fails on any use for learner data | T102 |
| Telemetry registries | `hint_level`, `plan_id`, `language`; docstrings that name Hangul | `scaffold_level`, `inquiry_id`, `language` only if a context still emits it; any-script wording; the rendered collector configuration follows | T104 |
| Cost export and jobs | `DEFAULT_ZONE = "Asia/Seoul"`, `costs_admin lines --zone` defaulting to it, a `Weekly(..., "Asia/Seoul")` example | no default zone (PLT-Q20); per-recipient times read in a job's body; the audio platform's charges under `infrastructure` | T105 |
| Routes | `_PURPOSES` of the earlier consent catalogue; a docstring that offers "a Korean region" | the purposes that `004` publishes; geography per PLT-D33; the drafting route only after PLT-Q18 | T106 |
| Shared kernel | `lexicon` with Hangul transliterations (24 Hangul characters in `src`); learner-data types of the earlier design | `003`'s concealed-term semantics without Hangul; `004`'s account of what is personal data (an account's contact) | T112 |
| Composition table | topics, consumers, jobs and processes of the earlier design | after each context's amendment; the portal's account and settings pages for adults | T110 |
| Gate | `change-gate.yml` header that names `011`; `pyproject.toml` comments about Korean lines; ruff over its records | golden scenarios of the Socratic families (007); the comments corrected; ruff green | T111, T116, T092 |
| English-only | no count | the Hangul ratchet of PLT-D37 | T113 |
| Audio platform | nothing | its infrastructure, retention switches in `production.py`, registry row, cost line, import-contract entry (after PLT-Q17) | T108, T115 |
| Importer | `curriculum/adapters/cli.py` only | guards: no process but the importer opens `content/kb/`; no image holds it | T109 |

### As planned: LangGraph and its PostgreSQL checkpointer (2026-12-03 c)

The owner approved LangGraph on 2026-12-03 ("I want LangGraph"; `001` TUT-D39), accepting the LGPL-3.0 licence of `psycopg` for a server-side
service that is not distributed. No code, test, lock file or patch changes with this amendment (specs only). What the platform does, in what
order (test first; each step spec first, in the same commit as its code, with the gate green; `001`'s T160 and T163 name the same work from
their side):

1. **The dependency and the licence gate first** (T121, T122; the owner's confirmation about `psycopg-pool`, T120, before the lock is
   committed): the exact pins and the lock, and the named exception list, so that the licence test passes with exactly two entries and fails each
   way the exception could widen.
2. **The import contracts and the scoped connection** (T128, T133), before `001` imports `langgraph` or `psycopg`.
3. **The schema** (T123 to T125, T131): the migration of `tutoring_cp` with `001`, the catalog-equivalence test, the lint's thread-schema rule,
   the sweep of `bytea` columns, the deletion manifest.
4. **The evidence** (T126, T127, T129): S6 and A12 of PLT-P2, the graph step of PLT-P1, the production checks.
5. **Hardening and the deploy condition** (T130, T132).

| Area | Today | Becomes | Task |
|---|---|---|---|
| Dependencies | `pyproject.toml` has `asyncpg` only and says that `psycopg` is excluded; `uv.lock` has none of the four | `langgraph`, `langgraph-checkpoint-postgres`, `psycopg`, `psycopg-pool` at exact versions with licence comments; one `uv lock`; no `psycopg[binary]` (libpq from the operating system; no Dockerfile exists yet) | T121 |
| Licence gate | `tests/architecture`: a permissive-only test of the closure, one negative control (a proprietary SDK) | the named exception list in `pyproject.toml` and a test for each way it could widen | T122 |
| Import contracts | `.importlinter` keeps `langgraph` and `psycopg` out of every domain, application, contracts package and the shared kernel | `langgraph` allowed in the graph modules of `tutoring.application` and in the checkpointer module, `psycopg*` only in the checkpointer module and the scoped-connection module, no `langchain*` (but `RunnableConfig`) and no `langsmith` | T128 |
| Scoped connection | the platform's connections are asyncpg's (`scoped_transaction`, `assert_rls_enforced`); none is psycopg's | a platform adapter that opens a psycopg connection for one learner's scope, for one lease, with the startup check | T133 |
| Schema | `tutoring.checkpoints`, the in-house cursor, locked by `0001_tutoring.sql` | `tutoring_cp`: the library's tables at the locked version plus the learner column, forced RLS, the purge role's policies and the grants; the catalog-equivalence test; no `setup()` | T123 |
| Lint | learner data is a table with a learner or guardian column | plus the thread-schema rule and its one exemption | T124 |
| Sweep | a text search of each row | plus `bytea` columns | T125 |
| Deletion | `LEARNER_DATA_SCHEMAS` lists `tutoring`; its catalog test finds schemas by a learner column | lists `tutoring_cp`; the purge target and the platform's test | T131 |
| Evidence | PLT-P1 and PLT-P2 re-made in T100 and T101 | S6, A11 and A12 added, with tests on the real library | T126, T127 |
| Production checks | forbidden lists written for the LangSmith and LangChain variables of 2026-11-29 | re-read against the locked versions | T129 |
| Hardening | none | an optional composite foreign key to the session index | T130 |
| Deploy | none | the distribution condition in the owner-approval step; nothing published | T132 |

**Choices that `001` T160 and T163 left to this context**: the library's tables are isolated by a learner column defaulted from the scope with forced
row-level security, not by a policy over the session index (PLT-D39); the connection is opened by the platform's scoped-connection module and the gate
token is taken by `001`'s adapter around each operation (PLT-D40 (3)); `psycopg` is imported by those two modules only; the pins are exact in
`pyproject.toml`, as `001` T160 asks, and the binary wheel is not used by default (PLT-D38, PLT-Q22).

## As built and measurements (newest first)

### 2026-12-03 e · PLT-2026-12-03 e: the redefinition built (T100 to T116)

Built and run on 2026-12-03 e under the owner's authorisation of the wave, in the shared tree while the other contexts were amended: what follows is
measured, except where it says that it is a read. Not built: T103 (the rename, the coordinator's, with a script at the end), T107 (the owner's),
T108 and T115 (PLT-Q17).

**Built, by task.** T100, T101: the evidence of PLT-P1 and PLT-P2 re-made (canaries in English, accented Latin, Greek, the symbols of logic,
other scripts, an email address, a phone number, a street address, passages of an essay; a world of three groups with the adult's and the minor's
scopes). T102: the guard on the web client's storage and the second-account browser test. T104 to T106: the registry (`inquiry_id`,
`scaffold_level`, no key for a language; 60 wire keys), the cost export with no default zone, the purposes `004` publishes. T109: the importer's
guards. T110: the composition table with the nine jobs the specs schedule (all waiting) and the portal's two sets of pages. T111: the golden-skip
failure and the page-and-build check. T112 (half): the kernel's learner-data types and a test that holds every subclass to S2. T113: the step
`hangul`. T116: the comments. Nothing of an invariant was weakened.

**Found by running.** A scan of classes keyed by name loses the kernel's `Transcript` to `voice`'s class of that name: it is keyed by path and
name. The working copies of `tools/run_mutants.py` and `tools/run_mutmut.py` hold `src`, `tests` and `pyproject.toml` only, so a test that reads
`tools/`, `web/` or `specs/` fails their baseline: `test_there_is_code_to_scan` tolerates a missing `tools/`; the three tree tests of
`test_web_storage.py` skip in a copy that has neither `web/` nor `tools/` (a checkout that lost `web/` alone still fails them); two tests of
`test_composition.py` skip without `specs/`. The working copy of `run_mutmut.py` that a kill leaves can hold mutants without their results, and
then reports a score of the modules that have some (47 of 47 for the kernel, `learnerdata` alone): the runs below are in fresh working copies.

**Measured on 2026-12-03 e.** Unit (platform 2,096, kernel 337), contract (31), property (43), integration on PostgreSQL 16 (182) and architecture
(241) tests: 2,929 passed, 1 skipped in 120 s; `check_invariants.py` and its `--code --only PLT` check pass (53 invariants, 210 curated mutants);
`lint-imports` keeps its 9 contracts; ruff is clean on every file of this work. New or re-made in this work: `test_gate.py` 119, `test_workflows.py`
26, `test_telemetry_attributes.py` 584, `test_golden_forms.py` 11, `test_job_zones.py` 10, `test_importer_guards.py` 64, `test_web_storage.py` 60,
`test_learner_data_types.py` 12, `test_composition.py` 15, property `test_learner_isolation.py` 21, integration `test_learner_isolation.py` 15 and
`test_second_account.py` 10 (a browser test, run against a stand-in for the portal, not the portal: `tests/e2e/portal_server.py` does not import while
`004` rewrites it). Curated mutants: PLT-P1 `mu-1` to `mu-4`, 4 of 4 killed; PLT-P2 `mu-1` to `mu-11`, 11 of 11 killed (15 in all, not the 8 of the
earlier figure). English-only ratchet: 933 Hangul characters (`src/` 104, `tests/` 829), from 3,110 at the first reading. Mutation (`tools/run_mutmut.py`, fresh working copies, 2026-12-03 e): platform application 1,613 of 1,632 mutants detected (98.8 %), platform domain 2,603 of 2,638 (98.7 %), shared kernel 649 of 659 (98.5 %); the thresholds are 80 %, 90 % and 90 %. The survivors are of the classes already explained above (defaults, `None` in the place of a default argument, values replaced before they are read, boundaries that cannot be reached); none is a behaviour a test could tell apart.

**Open.** (T103 and the re-making of the curated sets that name `learner_id`, `PLT-P2/mu-2` to `mu-4`, were done on 2026-12-06.) `Interests` left the kernel on 2026-12-06 (T112) and the lexicon lost its legacy API (`003` T103); T150 (2026-12-06) adds the route `curriculum.draft` (`drafter.py`'s options, pinned), the `.importlinter` contract that keeps `platform.model_gateway` behind the drafting adapter and `0005_platform_registry_retention.sql`; the real-portal browser run waits for `004`; T107, T108, T115.

### 2026-12-03 d · PLT-2026-12-03 d: LangGraph's platform side built (T120 to T133)

Built and then run on 2026-12-03 d, as the application's role on PostgreSQL 16 with the library at the locked versions, so what follows is
measured and not read. `001`'s checkpointer adapter, node wrapper and graph (T160, T163) are not built here.

**Locked versions** (for `001` TUT-Q19). `pyproject.toml` pins the four exactly and `uv.lock` was made by one `uv lock` (78 packages; `uv lock
--check --offline` passes); the shared virtual environment holds exactly the locked versions, which `tests/architecture/test_langgraph_pins.py`
checks: `langgraph` 1.2.25, `langgraph-checkpoint-postgres` 3.2.1, `psycopg` 3.3.9, `psycopg-pool` 3.3.3. Their closure on Linux is the **41
distributions** of the reading of 2026-12-03 c (the lock lists 43: `httpx2-jsfetch` and `tzdata` are for other platforms): annotated-types
0.8.0, anyio 4.16.0, certifi 2026.11.20, charset-normalizer 3.5.3, distro 1.9.0, h11 0.16.0, httpcore 1.0.9, httpcore2 2.17.0, httpx 0.29.0,
httpx2 2.17.0, idna 3.20, jsonpatch 1.48, jsonpointer 3.12, langchain-core 1.8.5, langchain-protocol 0.0.22, langgraph 1.2.25,
langgraph-checkpoint 4.3.2, langgraph-checkpoint-postgres 3.2.1, langgraph-prebuilt 1.1.3, langgraph-sdk 0.4.14, langsmith 0.16.6, orjson
3.13.0, ormsgpack 1.13.1, packaging 26.4, psycopg 3.3.9, psycopg-pool 3.3.3, pydantic 2.14.4, pydantic-core 2.50.5, pyyaml 6.0.4, requests
2.34.2, requests-toolbelt 1.0.0, sniffio 1.3.1, tenacity 9.2.1, truststore 0.10.5, typing-extensions 4.16.0, typing-inspection 0.4.5, urllib3
2.8.0, uuid-utils 0.20.0, websockets 17.4, xxhash 4.1.0, zstandard 0.25.0. Only `psycopg` and `psycopg-pool` (`LGPL-3.0-only`) are outside the
permissive rule and they are the two entries of the named list (PLT-D38); `langchain-core`, `langchain-protocol` and `langsmith` come with
`langgraph` and no other LangChain package does; `psycopg` is the pure-Python implementation over the operating system's libpq (no extra, no
binary wheel).

**Built, by task.** T121, T122: the pins, `uv.lock`, the `licence_exceptions` table and `platform/domain/licences.py`; T128: `.importlinter`
(nine contracts, four of them new); T123, T124: `tutoring/adapters/migrations/0003_tutoring_cp.sql` (the schema `tutoring_cp`: the library's four
tables at 3.2.1 and the platform's additions) and `domain/rls.py` (`THREAD_SCHEMAS`, `no-learner-column`); T125: `adapters/pg_catalog.py`'s
sweep reads `bytea`; T133: `platform/adapters/pg_scoped_connection.py`, `application/thread_lease.py`, `domain/thread_schema.py` and
`contracts/threads.py`; T129: `domain/production.py` and the scan of the libraries' source; T131: `tutoring/adapters/thread_purge.py` and the
one line in `family/contracts/deletion.py`; T126, T127: the evidence. T120 is answered by the constitution's reading of the owner's decision;
T130 is `001`'s and T132 waits for the deploy job (T041).

**Found by running the library at the locked versions** (the design depends on each): `PostgresSaver` tests the connection with `isinstance`
against `psycopg.Connection`, so the lease hands over the pool's own connection, never a wrapper; a lease is one transaction around the library's
operation whose first statement is `set_config('app.learner_id', <learner>, true)`, so that the setting ends with the transaction: after a lease
it reads `''`, which the form check of the column refuses, and on a connection that was never scoped it is `NULL`, which the policy refuses;
a `put` under a key that another learner's checkpoint holds raises `InsufficientPrivilege` (the `ON CONFLICT DO UPDATE` is refused by the policy)
and the blobs and pending writes under such a key are skipped by `DO NOTHING`, so a thread id that two learners share is two sets of rows and
the thread id is a key, never a credential; `prune(strategy="keep_latest")` starts its own transaction with a `SET TRANSACTION` and cannot run
in a lease, `delete_thread` and `prune(strategy="delete")` can; `interrupt()` is control flow (`GraphBubbleUp`), which a node wrapper must end as
a successful span and re-raise; pydantic's `ValidationError` echoes the input value (it shortens the middle of one longer than 50 characters),
which is why S2's summaries never carry a message; the library's own SQL names its tables unqualified, so the search path is the schema alone.

**What `001`'s adapter needs to use the saver.** One `open_thread_leases(dsn, schema="tutoring_cp")` for the process, as a login that is a member of
`socratic_ai_tutor_app` (the startup check runs when it opens and refuses a superuser, `BYPASSRLS`, a login without `USAGE` and another search
path); for each library operation, `with leases.lease(LearnerScope(learner_id)) as connection:` and a `PostgresSaver` on that connection (or a saver
that takes a lease per call, as `LeasedSaver` in `tests/integration/platform/test_graph_telemetry_pg.py`); **the lease is taken inside the block of
`AudioGate.transaction()`**, never after it (FAM-P1 S1; `test_checkpoint_gate_pg.py` shows the order and the counterexample); no `setup()` anywhere
(an AST scan fails it); a thread is removed by `delete_thread` or `prune(strategy="delete")`, never by `keep_latest`; the thread id is the session id, and unique per learner; the purge is
`ThreadsPurgeTarget` as the purge role `socratic_ai_tutor_purge`.

**Measured on 2026-12-03 d.** The platform's unit, property and integration directories, the three architecture files of this work
(`test_langgraph_pins.py`, `test_langgraph_contracts.py`, `test_import_contracts.py`) and `tests/unit/tutoring/test_thread_purge_target.py`:
2431 passed in 136 s (PostgreSQL 16 started by `tests/pg.py`; the four gate races of T133 take 4 s, the property of T126 7 s).
464 of them are new in this work: `test_langgraph_contracts.py` 78, `test_langgraph_pins.py` 12, `test_licences.py` 84, `test_workflows_publish.py`
36, `test_thread_lease.py` 21, `test_thread_schema.py` 15, `test_thread_schema_lint.py` 19, `test_checkpoint_schema.py` 13,
`test_production_libraries.py` 116, `test_thread_purge_target.py` 13, `test_checkpoint_isolation.py` 5 (property, 6.9 s), `test_checkpoint_lease_pg.py` 25,
`test_checkpoint_schema_pg.py` 10, `test_checkpoint_purge_pg.py` 10, `test_checkpoint_gate_pg.py` 4 and `test_graph_telemetry_pg.py` 3. Curated mutants:
PLT-P2 `mu-1` to `mu-11`, 11 of 11 killed, and PLT-P1 `mu-1` to `mu-4`, 4 of 4 killed (`tools/run_mutants.py`, through a wrapper that leaves out the
three modules named under Open); `check_invariants.py` and its `--code --only PLT` check pass, `lint-imports` keeps the nine contracts, ruff is clean on
every file of this work and `mypy` is clean on `src/socratic_ai_tutor/platform`, `thread_purge.py` and `deletion.py`.

**Open.** T130 (the optional composite foreign key to the session index) is `001`'s decision with its migration; T132 (the distribution condition
in the deploy job) needs T041; the cross-context harness (`tests/integration/cross`, the coordinator's) did not import while `progress` was refactored, so
the manifest's test ran on a scratch copy (6 passed) and is to be run in place; `tools/run_mutants.py` copies `src`, `tests` and `pyproject.toml` only,
so two modules of the PLT-P1 and PLT-P2 evidence that read `tools/` and `web/` (`tests/architecture/test_importer_guards.py::test_there_is_code_to_scan`,
`tests/architecture/test_web_storage.py`) fail its unmodified baseline, and `001`'s `tests/unit/tutoring/test_app_realization.py` did not collect while
`001` rewrote the learner context: the curated mutants were run with those three modules left out (`tools/` is not this context's to change).

### 2026-12-03 c · PLT-2026-12-03 c: LangGraph and its PostgreSQL checkpointer (specs only)

No code changed and nothing was installed or run. **Read on 2026-12-03 c** (published metadata and the library's published wheel, never
executed): PyPI's metadata of `langgraph` 1.2.25, `langgraph-checkpoint-postgres` 3.2.1, `psycopg` 3.3.9 and `psycopg-pool` 3.3.3 and of the
other distributions of their closure, for Linux and Python 3.12. The closure of `langgraph` and the checkpointer alone is **41
distributions**, and the repository's own licence patterns (`PERMISSIVE` and `FORBIDDEN` of `tests/architecture/test_import_contracts.py`)
classify **39 as permissive and two as not**, `psycopg` and `psycopg-pool`, both `LGPL-3.0-only` (`psycopg-binary` is `LGPL-3.0-only` too
and is in no closure unless the extra is asked for; the three give `License-Expression` only, no `License ::` classifier).
`langgraph-checkpoint-postgres` requires `psycopg>=3.2.0` and `psycopg-pool>=3.2.0`, imports `langchain_core.runnables.RunnableConfig`, and
tests the connection it is given with `isinstance` against `psycopg`'s connection and pool classes; its own connections are opened with
`autocommit=True`, `prepare_threshold=0` and `row_factory=dict_row`, its writes run as pipelines (or in a transaction where pipelines are
not supported), and its `MIGRATIONS` are ten (`checkpoint_migrations`, the three state tables, a `DROP NOT NULL`, a no-op, three `CREATE
INDEX CONCURRENTLY` and a `task_path` column); `setup()` runs them and records their versions, its upserts and deletes name the tables
unqualified, and it stores plain values in the `checkpoint` JSON and everything else in `bytea` blobs. **Read in the code**: the licence
test and its regular expressions (an LGPL text is not forbidden by the copyleft pattern and not permissive by the other, so it is reported
as an offence); `domain/rls.py` (learner data is a table with a learner or guardian column); `adapters/pg_catalog.py` (every schema
but the system's is read; the sweep searches each row's text, in which a `bytea` is hexadecimal); `application/scope.py`
(`scoped_transaction` and `assert_rls_enforced` work on asyncpg's connection); `.importlinter` (`langgraph` and `psycopg` are forbidden in
every application layer); `0001_tutoring.sql` (`tutoring.checkpoints` is locked by forced row-level security, `by_learner`, the purge role's
policies and a `DELETE` grant to the application role); `tutoring/adapters/pg_event_store.py` (`PgCheckpoints` writes in the learner's scope
and takes no gate token, which FAM-P1 S1 asks of every learner-data write; `001` and `004` to confirm); `family/contracts/gate.py`
(`AudioGate`, `GateToken`) and `deletion.py` (`LEARNER_DATA_SCHEMAS`). The constitution (2.1.0, Dependency Rule 4) and
`docs/implementing-a-context.md` already record the exception; `pyproject.toml`'s comment on `asyncpg` still says that `psycopg` is
excluded. The measurements of 2026-12-03 b and before stand as they were.

### 2026-12-03 b · PLT-2026-12-03 b: the redefinition (specs only)

No code changed. What was read and run on 2026-12-03 b, so that the spec says what the code does: `tools/gate.py` has the `web` step (`npm run
check`, `npm run build`, with the browser tests' skips counted as a failure for a change under `web/`) and `GOLDEN_ENV`; `pyproject.toml` lists
the strict paths (the platform, the shared kernel, the composition root, `outcomes`, `safety`, `vision`, `evaluation`, `tests/golden`, their tests,
`tools/gate.py`); the composition root has its table, handlers and wiring, and `tests/integration/platform/test_composition.py` its completeness
test. **Run**: `tests/integration/platform/test_composition.py`, `tests/unit/platform/test_gate.py` and `tests/unit/platform/test_workflows.py`,
109 passed in about a second; `python3 tools/gate.py --only ruff,mypy`: **ruff fails** (383 findings, 11 over the records; ten findings lie in
strict paths, all E501 or I001, and most are lines that the rename of the brand made longer than 140 characters: `platform/adapters/costs_admin.py:13`,
`platform/adapters/outbox_admin.py:7`, `platform/domain/telemetry.py:96`, `tools/gate.py` lines 25, 128 and 188,
`evaluation/application/harness.py:23`, `evaluation/contracts/__init__.py` lines 26 and 48 and `tests/unit/evaluation/test_verdicts.py:3`; over
their records: `curriculum` 9 against 7, `family` 4 against 2, `tests/contract/family` 1 against 0 and `tests/integration/tutoring` 3 against 0),
and mypy passes within its records (100 findings). Records that can come down: `tests/integration/family` 21 to 15, `tests/property/curriculum`
22 to 20, `tests/property/family` 3 to 2, `tests/property/safety` 3 to 0, `tests/unit/curriculum` 8 to 7, `tests/unit/family` 15 to 3 and
`tests/unit/safety` 8 to 0. Nothing else was run, so the figures of 2026-11-30 below (the tests, 8 of 8 curated mutants killed, the mutation
scores) are void for any module that the redefinition changes and stand for the others until the next run.

### 2026-12-03 · PLT-2026-12-03: the group program removed

The platform returns to what it was before the group amendment of 2026-12-02, plus what is not about groups: no room transport, no class timers or class jobs, no teacher console, no class scope, class prompt, class cache or class-table rule, no `class-model` route, no `room.*`, `class.*` or `console.*` registry entries, no migration `0005`; PLT-P2 has S1 to S5 and the curated mutants `mu-1` to `mu-4`. The composition root (`src/socratic_ai_tutor/composition`) wires the portal's process, the relay and the scheduler, without the console and without class jobs. The mutation figures taken over the group modules are void and are to be measured again.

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

**Lint and types**: ruff reports nothing on `src/socratic_ai_tutor/{platform,shared}` and on the platform's and the kernel's tests, and mypy
(`--strict` flags) nothing on `platform` and `shared`. The contexts written before the gate carry 420 ruff findings in 24 directories (231 of
them the formal models of `tutoring`) and 108 mypy findings in 5 directories, recorded in `pyproject.toml`; the gate lets them only go down.
The records allow exactly what `004-family`'s committed test files carry (43 ruff findings in four directories: `tests/integration/family` 21, of
which `test_consent_flow.py` 14 and `test_pg_storage.py` 5; `tests/unit/family` 15, of which `test_gate_service.py` 8; `tests/property/family` 5;
`tests/fixtures/family` 2), 4 in `src/socratic_ai_tutor/family` and 15 of mypy: none is over, and the parent portal's own files add none. `formal/tutoring` is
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
| A second PostgreSQL driver (`psycopg`, LGPL-3.0) beside `asyncpg`, and one named exception to Dependency Rule 4 | The owner's decision of 2026-12-03: LangGraph's own checkpointer needs it (PLT-D38; `001` TUT-D39) | A checkpointer of our own over `asyncpg` (Apache-2.0), which needs no exception: the owner chose the library |
