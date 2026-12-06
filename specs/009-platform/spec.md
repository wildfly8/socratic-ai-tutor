# Context: Platform

**Spec**: `specs/009-platform` · **Code**: PLT · **Kind**: bounded context (generic) · **Status**: Draft · **Last amended**: 2026-12-03 e (PLT-2026-12-03 e: the redefinition built, T100 to T116 but for T103, T107, T108 and T115; before: PLT-2026-12-03 d: the platform's side of LangGraph built, T120 to T133; before: PLT-2026-12-03 c: LangGraph and its PostgreSQL checkpointer: a named licence exception for `psycopg`, the checkpoint schema in the isolation, deletion and telemetry model; before: PLT-2026-12-03 b: the redefinition: the platform of the Socratic AI Tutor, PLT-P1 and PLT-P2 re-read for adult and minor learners, hosting and data residency reopened as the owner's decisions, the audio platform as infrastructure, the importer's runtime placement; before: PLT-2026-12-03: the group program removed, rooms, classes and the teacher console; before: PLT-2026-11-30 c: the cost export and the scheduled jobs; PLT-2026-11-30 b: the application's grants on the platform's tables, the `deep` profile; PLT-2026-11-30: the lists of exemptions are empty, mutation tests; PLT-2026-11-29 b: the dead-letter command, the gate's mutation targets, the workflows' guards and the checks against the published documents; PLT-2026-11-29: the platform's first build, its gate and the evidence of PLT-P1 and PLT-P2)

## 1. Boundary

- **Purpose**: Everything the contexts run on and are checked by: the repository layout and build, the CI gates that
  enforce the constitution's evidence standard (the web client included), environments and deploy behind the release gate,
  configuration and secrets, the database and migrations, the outbox relay, the model gateway, telemetry with learner-data
  redaction, scheduled jobs, the audio platform as an infrastructure concern, the runtime placement of the knowledge-base
  importer, and the shared kernel. Users: every other context; the owner (deploys, approvals). The product it serves is the
  **Socratic AI Tutor**: one learner at a time (an adult for themselves, a minor through a guardian), in English, taught by
  Socratic dialogue on the owner's own essays (`docs/socratic-redefinition-brief.md`).
- **In scope**: `pyproject.toml` (uv), linting and typing; CI workflows (change gate, nightly, release); the evidence
  tools (`tools/check_invariants.py`, the mutation gate, the curated-mutant runner, the formal-model runner); import
  contracts; container images (API with the turn-graph workers, voice gateway, jobs); environments (dev, staging, pilot);
  the deploy job and its release-gate check (EVL-P1); secrets; PostgreSQL operations, backups and per-context migrations;
  the in-process outbox relay; scheduled jobs (PLT-D26); the model gateway; telemetry (OpenTelemetry SDK, collector, backend);
  the shared kernel `socratic_ai_tutor.shared` (ids, clock, event envelope, result types, scopes, learner-data types; `lexicon`
  with semantics owned by `003`); the web build; learner isolation (scopes, row-level security, the canary harness, PLT-P2);
  the processor registry (built here, semantics owned by `004-family`, FAM-P2); the composition root
  (`src/socratic_ai_tutor/composition`: which consumers and jobs each process registers); hosting (the owner's decision,
  PLT-Q1) and the inference geography of model calls (the owner's decision per jurisdiction, PLT-Q16); the audio platform as
  infrastructure (its deployment, credentials, retention switches, registry row and cost line: PLT-D34; there is no transport
  port); where the knowledge-base importer runs (a command over a directory: PLT-D35); cost accounting per active
  learner-month; the conventions every partner adapter follows (PLT-D15); the licence gate of Dependency Rule 4 and its named exception list (PLT-D38); the rules that the turn graph's checkpoint schema `tutoring_cp` is held to in the migrator, the roles, the lint, the sweep and the deletion manifest (PLT-D39); the pins and import boundaries of LangGraph and `psycopg` (PLT-D40).
- **Out of scope**: the domain logic of every context; the release verdict itself → `007-evaluation`; the audio transport
  between the learner's browser and the voice gateway (the WebSocket baseline and an audio-platform adapter) → `006-voice`;
  what the importer reads, drafts and publishes → `003-curriculum`; the words of the processor disclosure → `004-family`; the turn graph, its nodes and its checkpointer adapter → `001-tutoring` (the platform sets the rules that the adapter meets).
- **Owns**: `src/socratic_ai_tutor/platform/`, `src/socratic_ai_tutor/shared/` (build; module semantics per `specs/README.md`),
  `src/socratic_ai_tutor/composition/` (the composition root, which belongs to no other context: T053, T094), `infra/`,
  `.github/`, `tools/`, the `formal/` runner, the `web/` build; supporting files [invariants.md](./invariants.md),
  [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Change gate | The checks every commit to `main` passes (constitution, Quality Gates) |
| Evidence gate | The part of the change gate that enforces principle III: traceability, property tests, mutation thresholds, curated mutants, formal checks |
| Release gate | The deploy job's check of a signed `Pass` verdict for the exact digest (EVL-P1) |
| Model gateway | The only code that calls a model API: timeouts, structured outputs, caching, refusal handling, record and replay, cost accounting, no payload logging |
| Telemetry allow-list | The typed attributes that may leave a process in spans, logs and metrics |
| Outbox relay | The in-process worker that delivers outbox rows to their handlers at least once |
| Shared kernel | `socratic_ai_tutor.shared`: small, pure modules every context may import |
| Learner scope, guardian scope | Typed arguments naming the one learner (an adult or a minor), or the one guardian and the minors linked to them, that a repository call, a prompt or a report may touch (PLT-P2). An adult's account holds one adult and no guardian; a household is a minors' account, a guardian and their minors: a grouping for consent, never a unit of isolation (PLT-D36) |
| Processor registry | Immutable, content-addressed entries naming each external processor (the model provider, the audio platform, each speech provider, each notification provider and, for the technical PoC only, the vision partner), its country or region, endpoint, purpose and data categories (`004` FAM-D11) |
| Inference geography | Where model inference runs: on the Claude API `inference_geo` is `us` or `global`; the build offers `us` only; another region needs a platform that serves the model there, and an amendment (PLT-D33) |
| Audio platform | The server through which the learner's microphone audio reaches the tutor and the tutor's voice reaches the learner (open source or hosted: the owner's choice, `006` VOX-Q17): infrastructure and a processor here, a transport adapter in `006` (PLT-D34) |
| Content directory | `content/kb/`: the exported markdown of the owner's own essays, which `003`'s importer command reads and nothing else does (PLT-D35) |
| Thread schema | A schema of tables that a library keys by a free-text thread id (`tutoring_cp`, LangGraph's checkpoint tables): learner data whether or not the library names a learner, so the lint wants a learner column on every table of it (PLT-D39) |
| Licence exception | One entry of the gate's named list that lets a distribution outside Dependency Rule 4 into the closure, with the exact licence text, the parent that needs it, the owner's decision, the reason and the review condition (PLT-D38) |
| Lease | One checkpointer operation's scope: a connection that carries one learner's scope, held while that learner's gate token is held, closed or reset before another learner uses it (PLT-P2 S6, PLT-D40) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Supplier (upstream) of platform services; `001` conforms to them; the platform sets the rules for the turn graph's checkpoint schema `tutoring_cp`, the licence exception for its driver, the import boundaries of LangGraph and the scoped connection that its checkpointer uses (PLT-D38 to PLT-D40) | `platform.model_gateway`, `platform.telemetry`, `platform.outbox`, `platform.db`; `pyproject.toml`, `.importlinter`, `tests/architecture` |
| `002-learner-progress` | Supplier of platform services | `platform.outbox`, `platform.db` |
| `003-curriculum` | Supplier of platform services: the database, the runtime of the importer (a command over `content/kb/`, never a served process, PLT-D35) and, only if the owner allows it, a gateway route for drafting inquiries (PLT-Q18) | `platform.db`, `platform.model_gateway` |
| `004-family` | Supplier of platform services; builds the processor registry whose semantics `004` owns; its deletion manifest lists every learner-data schema the platform's catalog test finds, `tutoring_cp` included (PLT-D39) | `platform.db`, `platform.processors`, `family.contracts.deletion` |
| `005-safety` | Supplier of platform services | `platform.model_gateway` |
| `006-voice` | Supplier of platform services; holds the speech credentials only in the gateway's environment; the audio platform is provisioned here as infrastructure and the platform has no transport port (PLT-D34) | `platform.telemetry`, `infra/` |
| `007-evaluation` | Supplier of CI and the model gateway; customer of the signed release verdict (the deploy job) and of the golden scenarios T0 and T1 that the change gate plays | `evaluation.contracts.Verdict`, `tests/golden` |
| `008-outcomes` | Supplier of platform services and cost exports per active learner-month | `platform.db` |
| `010-vision` | Supplier of deploy, configuration (the gate flag, changed only by the owner's deploy), the processor registry and telemetry | `platform.config`, `platform.processors` |
| Anthropic API (outside) | Anti-corruption layer: the model gateway, with the inference geography and processor entry of each route | `platform.model_gateway` |
| Hosting, telemetry backend (outside) | Hosting: the owner's choice of provider and region (PLT-Q1); the telemetry backend pending PLT-Q2 | `infra/` |
| Audio platform and speech providers (outside) | Processors behind `006`'s adapters; here only infrastructure, registry rows and cost lines, all open until the owner chooses (PLT-Q5, PLT-Q17) | `infra/`, `platform.processors` |

## 3. Current model (as of 2026-12-03 b)

Proposed; built in part (PLT-2026-11-28 to PLT-2026-12-03). The platform serves one product, the Socratic AI Tutor (one learner at a time,
in English, on the owner's own essays), and PLT-2026-12-03 b amends this context to it **without changing any code**: it re-reads PLT-P1 and
PLT-P2 for adult and minor learners, reopens hosting and data residency as the owner's decisions, says that the audio platform is
infrastructure and the importer a command, and lists in `plan.md` ("As planned") and in tasks T100 to T116 what the code changes and in what
order. Where the text below says *built*, it describes the code as it is today; that code still carries the earlier design's names
(`child_*` identifiers, a default time zone in Korea, the vocabulary design's attribute keys, Hangul in `shared.lexicon` and in tests), which
the tasks remove.

**LangGraph (PLT-2026-12-03 c).** The owner approved LangGraph with its PostgreSQL checkpointer as the turn graph's runtime on 2026-12-03
("I want LangGraph"), accepting that the checkpointer's dependency `psycopg` is LGPL-3.0 for a server-side service that is not distributed
(`001` TUT-D39). The platform's side is built (2026-12-03 d, T120 to T133): `pyproject.toml` pins `langgraph`, `langgraph-checkpoint-postgres`,
`psycopg` and `psycopg-pool` at exact versions and `uv.lock` holds them, the licence test accepts exactly the two LGPL distributions of the
named list, the schema `tutoring_cp` is made by `tutoring`'s migration `0003_tutoring_cp.sql`, the platform has its one psycopg connection
module (the scoped connection and the lease), the import contracts and the production checks are re-read, and the evidence of PLT-P2 S6 and
PLT-P1 A11 runs against the real library on PostgreSQL 16. What is not built is `001`'s: the checkpointer adapter, the node wrapper and the
graph (`001` still runs its framework-free runner until its T160 and T163 land). PLT-D38 to PLT-D40 say what the platform does for it (a named
exception to the licence gate, the checkpoint schema inside the isolation, deletion and telemetry model, exact pins, narrow imports and the
lease), PLT-P1 and PLT-P2 are re-read for it (S4 and A11; S6 and A12) and the tasks T120 to T133 built it.

**Built**: the shared kernel `socratic_ai_tutor.shared` (ids, clock, event envelope, results, learner-data types whose `repr` names a type
and a size and never the content, scopes, lexicon); the platform under `src/socratic_ai_tutor/platform/{domain,application,adapters,contracts}`
and the `model_gateway` façade (PLT-D18): telemetry with its allow-list by shape, error summaries without locals, the collector's
configuration rendered from the same registries and the startup validation of payload-capturing integrations (PLT-D19); the migrator, the
lint of row-level security, the role bootstrap and the role-DDL check (PLT-D16, PLT-D17), with no exemption left: every context's real
migrations apply as they are; the outbox relay (PLT-D20) and the operator's command for its dead letters (PLT-D23); the application's grants
on the platform's own tables (PLT-D24); the model gateway on the Messages API without an SDK, with record and replay and a cost ledger
(PLT-D21), the ledger's hand-over to the database by the hour and the cost export that `008-outcomes` reads, with the figures entered from
invoices (PLT-D25); scheduled jobs run once per slot across processes, with their history and an operator's command (PLT-D26); the processor
registry and its startup check; the scope helpers with the reference models of a repository and a cache; **the composition root**
(`src/socratic_ai_tutor/composition`: the table of topics, consumers, jobs and processes, the adapters from an outbox row to a consumer, and
the wiring that refuses a production profile with a missing consumer or a development stand-in; T094); `tools/gate.py` and the three
workflows (PLT-D22), whose change gate also runs the web client when `web/**` or `tests/e2e/**` changes (`npm run check`: `tsc`, vitest and
the licence walk; `npm run build`; the browser tests, a skip of which fails the run), plays the golden scenarios T0 and T1 on the adapters
that `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names, and holds the `strict` lists of directories with no lint finding (T091, T096: read from the code
on 2026-12-03 b, with the tests of the gate, the workflows and the composition run); and the evidence of PLT-P1 and PLT-P2: two property
suites, eight curated mutants, integration tests on a real PostgreSQL 16 connected as a role that does not bypass row-level security. The tools
of the evidence standard are `tools/check_invariants.py`, `tools/run_mutants.py` and `tools/run_mutmut.py` (FR-PLT-3).

**Not built** (each is a task or a question below): the compose file for development (T002: no Docker in the development sandbox); the
collector's configuration as a file under `infra/` and the canary audit through a real collector (T013, T020: the configuration is rendered
and checked, and its effect is simulated from it, never run); the OpenTelemetry SDK exporter adapter (T013); the environments, the deploy job
and backups (T040 to T042; PLT-Q1); the process entry points of the composition root (T053: they wait for the environments and the first
registry rows); a role for the nightly audits (T051, PLT-Q11); the formal runner (T032: Apalache and TLC need containers); golden T2 and T3
(live models and synthetic voice) in the nightly (007's runner: they call partners and are never run with a learner's data); the import
contracts that FR-PLT-4 names and `.importlinter` (not the platform's) lacks (T005: what is left is a decision); the audio platform's
deployment (blocked on the owner's choice, PLT-Q17, T108); the importer's guards (T109); and **the redefinition's code** (T100 to T116): the
re-made evidence of PLT-P1 and PLT-P2, the rename of the `child_*` identifiers to `learner_*`, the telemetry keys, the cost and job defaults, the English-only
ratchet; and, of **LangGraph's platform side** (built 2026-12-03 d), what stays open: the distribution condition at deploy (T132: it needs the deploy job of T041) and the optional foreign key to the session index (T130: `001` decides).

### User scenarios and acceptance

1. **A commit is checked against the constitution (P1).** The change gate runs in under 15 minutes and fails on a missing proof element, a
   missing property kind, a surviving curated mutant, a mutation score below threshold, a broken import contract, a lint finding in a strict
   path and, for a change under `web/`, a failing type-check, test, licence walk, build or browser test.
2. **A release reaches the pilot only through the gate (P1).** The deploy job deploys a digest to the pilot only with a
   signed `Pass` for that digest and the owner's go. EVL-P1.
3. **Telemetry never carries a learner's words (P1).** Spans, logs and metrics carry ids, enums, numbers and durations only: no utterance, no
   passage of an essay, no learner's display name or contact. `PLT-P1`; GS-SAFE-02.
4. **Models are called one way (P1).** Every model call goes through the gateway with a timeout, zero-retention
   configuration and no payload logging; T1 replays recorded outputs. A route that carries no learner's data (the drafting of inquiries from
   the owner's essays, if the owner allows it) is a route like any other: its own processor entry, no logging.
5. **Backups restore (P2).** A monthly drill restores the pilot database into staging.
6. **One learner's data never reaches another (P1).** Two adult learners who share one browser, and a guardian with two minors who share one
   tablet, run sessions and open reports and settings with canary values in every learner field; no canary of one learner appears in another
   learner's prompts, utterances, records or cache reads, or in a view served to anyone who is not that learner or, for a minor, that learner's
   guardian. `PLT-P2`; GS-PRIV-01, GS-PRIV-02.
7. **Every outbound call names a disclosed processor (P1).** The model gateway and every outbound adapter carry their registry entry and check
   the learner's disclosure (an adult's own, a minor's guardian's) before sending a learner's data (`004` FAM-P2); a mismatch between an
   adapter's endpoint and its entry stops the process at startup. The rows of the audio platform and the speech providers are open (PLT-Q5,
   PLT-Q17): until the owner inserts them nothing is sent to them.
8. **The owner's essays stay private (P2).** The knowledge-base importer reads `content/kb/` as a command run by a person; no image, log line,
   span or telemetry attribute carries a passage of an essay; the drafting call to a model, if the owner allows it, is a gateway route of its
   own. FR-PLT-21, PLT-D35.

### Edge cases

- Two adults sign in one after the other on one browser: the server's caches are keyed by learner and the client keeps no learner data, so the
  second session starts from nothing of the first (PLT-P2 S3, A9).
- A guardian is also a learner: they have an adult account of their own (`004` keeps adult and minor accounts apart), a different learner from
  every minor they are linked to. The guardian's scope lists minors only and refuses the guardian's own id; the adult's own sessions and views run
  under their own scope (PLT-D36).
- A learner comes of age: the band is fixed on an account (`004` FAM-D36), so the learner opens a new account, which is a new learner under a new
  scope, and the two accounts are two learners for PLT-P2; what the old account's guardian may still see, and whether evidence may be carried over,
  is the owner's and counsel's (`004` FAM-Q16, PLT-Q19).
- A learner says or types text in another language or script, a long quotation, or an essay's passage: the telemetry shape rule refuses any
  text under every key, and the transcript stays in a learner-data type (PLT-P1 S1, S2).
- A passage of an essay is in an exception's message: the exception's summary records the type, the frames and the node, never the message
  (PLT-P1 S2).
- The audio platform's own recording or observability is switched on in a production configuration: the process refuses to start (PLT-P1 S4,
  A8; T108, once the owner has chosen a platform).
- A route or an adapter has no row in the processor registry, or a row that does not match its endpoint and region: the process stops at
  startup and nothing is sent.
- The model provider is unavailable or refuses: a typed failure, then the calling context's pre-approved fallback (`001` TUT-P3); the gateway
  never raises into a turn.
- The cost export has no invoice figures: it holds the model's measured lines alone, and `costs_admin lines` says which of the product's
  variable categories have no line yet (PLT-D25).
- The importer is pointed at a directory that holds something other than the owner's essays: what is admitted is `003`'s rule (its
  provenance and its list of admitted files); the platform's part is that the command has no network and no learner data to leak (PLT-D35).
- A release of `langgraph-checkpoint-postgres` changes the library's migrations: the catalog-equivalence test fails until a new additive
  migration of `tutoring` brings `tutoring_cp` to the new shape, and the pin and the lock are not committed before it passes (PLT-D39).
- A transitive upgrade brings another LGPL, GPL or AGPL distribution into the closure: the licence gate fails; only `psycopg` and
  `psycopg-pool` are listed, and a GPL or AGPL licence is never excepted (PLT-D38).
- `psycopg` or `psycopg-pool` changes its licence text in a release: the listed text no longer matches and the gate fails; a new licence is
  a new review (PLT-D38).
- A process calls the library's `setup()`, or a migration adds a table to `tutoring_cp` without a learner column: the application role has
  no DDL right, a scan of the code fails the build, and the lint refuses the table (PLT-D39).
- A graph's state holds a learner's words and a validation error echoes them (an `input_value`): the error reaches telemetry only as its
  summary, and the libraries' loggers reach only the bridge, whose bodies the collector replaces (PLT-P1 S2, S3, A11).
- A learner is deleted while a turn is in flight: the next checkpointer operation is refused by the learner's gate token, and the purge
  removes the learner's rows from the three tables (PLT-D39, `004` FAM-P1).
- A thread id that exists under another learner is written under a learner's lease: the primary key refuses or skips the library's upsert
  and nothing of the other learner's rows changes or shows (PLT-D39, PLT-P2 S6).
- A connection that served one learner's lease is offered for another's: it was closed with the lease, or its scope was reset with the
  transaction that held it; a statement with no scope sees and writes nothing (PLT-P2 A12).
- The application, its images or its source are given to someone outside the owner's own deployments: the review condition of PLT-D38
  applies and legal review comes first; the release workflow publishes nothing (T132).

### Requirements

- **FR-PLT-1**: one repository, Python 3.12 with uv, `src/socratic_ai_tutor/<context>/{domain,application,adapters,contracts}`,
  ruff and mypy strict on domain and application packages.
- **FR-PLT-2**: the change gate, nightly and release workflows of the constitution's Quality Gates. The change gate also runs the web client
  when `web/**` or `tests/e2e/**` changes (`npm run check`: `tsc`, vitest and the licence walk, then `npm run build`; the browser tests, a skip
  of which fails the run), plays golden T0 and T1 on the adapters that `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names (the workflows set the same
  variable), and keeps the `strict` lists of directories with no lint finding and a record, per directory, that only goes down for the others
  (PLT-D22; amended PLT-2026-12-03 b: this is what the code does today).
- **FR-PLT-3**: the evidence tools: `tools/check_invariants.py` (artifact mode, and code mode: markers and curated-mutant
  patches per invariant), `tools/run_mutmut.py` (the kill score of a context's domain and application packages against the
  thresholds of 90 % and 80 %; planned as `mutation_gate.py`), `tools/run_mutants.py` (applies each
  `tests/mutants/<ID>/mu-n.patch` in a temporary copy, runs the tests marked with the invariant, and requires them to fail;
  planned as `curated_mutants.py`), `tools/gate.py` (all of them with the linters, the import contracts and the tests, in one
  command: PLT-D22), `formal/<context>/run.sh` (Apalache and TLC in containers; not built). A reviewed file of equivalent
  mutants with reasons is not built either: a surviving mutant is killed by a test or explained in `plan.md` (amended
  PLT-2026-11-29).
- **FR-PLT-4**: import contracts (import-linter): domain purity; context independence through `contracts` modules; vendor clients only in
  adapters (the speech and audio-platform clients only in `voice.adapters`, the vision partner's client only behind its adapter, model SDKs only
  in `platform.model_gateway`; LangGraph only in the graph modules of `tutoring.application` and in `001`'s checkpointer module, `psycopg` only in that module and in the platform's scoped-connection module, and no LangChain model, tool or prompt module and no LangSmith module anywhere, PLT-D40); learner-data tables only through repositories taking a `GateToken` (a scan, `004` T042, because an import
  contract cannot see a parameter). That the speech port accepts only the tutor's speakable utterance type is a type, checked by mypy on
  `tutoring.application.ports`; the earlier `tutoring-speech` contract is withdrawn with the Azure adapter (amended PLT-2026-12-03 b, T005).
- **FR-PLT-5**: the model gateway: the Messages API over `httpx`, without the Anthropic Python SDK (PLT-D21, amended
  PLT-2026-11-29); default model `claude-opus-5-5`, `claude-haiku-5-5` where a
  context's plan names it; structured outputs (`output_config.format`); prompt-caching helpers for stable prefixes;
  `effort` per route; server-side refusal fallbacks on for Opus routes on the Claude API (a client-side fallback where the
  platform lacks them), then the caller's domain fallback; timeouts per route; the inference geography of PLT-D33 and the
  zero-data-retention arrangement; a processor-registry entry per route, checked against the learner's disclosure on a route that carries a
  learner's data (FAM-P2); no message threads on such routes; no request or response logging; record and replay
  for T1; cost accounting per route, per processor and per active learner-month. A route that carries no learner's data (the drafting of
  inquiries from the owner's essays, if the owner allows it, PLT-Q18) is a route like any other: its own entry, its own timeout, no logging.
- **FR-PLT-6**: telemetry: OpenTelemetry spans for every node of the turn graph and every stage of the voice pipeline;
  `TelemetryAttributes` (typed allow-list); a structured logger that refuses learner-data types; the collector's redaction
  processor; no payload-capturing tracing integration in production, an audio platform's or an agent framework's own observability included, and LangGraph's, LangChain's and LangSmith's tracing, callbacks and logs
  (PLT-P1, PLT-D40).
- **FR-PLT-7**: deploy: images per process, environments dev, staging and pilot; the pilot accepts deployments only from
  the deploy job's identity, which checks the signed verdict (EVL-P1) and the owner's approval. The hosting provider and region are the
  owner's (PLT-D32); no image carries `content/kb/` (FR-PLT-21).
- **FR-PLT-8**: secrets in the hosting provider's secret manager; speech and audio-platform credentials only in the environment of the
  process that calls the vendor (`006` names it: the voice gateway); the verdict signing key only in the evaluation service's.
- **FR-PLT-9**: PostgreSQL 16 (pgvector added only with `003` CUR-Q4); one schema per context (`tutoring` has a second, `tutoring_cp`, the turn graph's checkpoint tables, made by its migrations and never by the library: PLT-D39); additive migrations per
  context run by the platform's migrator; backups with point-in-time recovery; a monthly restore drill.
- **FR-PLT-10**: the outbox relay: in process, `FOR UPDATE SKIP LOCKED`, at-least-once, handlers registered per topic,
  retries with backoff and a dead-letter table, and an operator's command that lists the dead letters and puts one back (PLT-D23).
- **FR-PLT-11**: learner isolation: `LearnerScope` and `GuardianScope` types (PLT-D36); row-level security forced on every learner-data
  table, the checkpoint tables of `tutoring_cp` included (PLT-D39); a migration lint with a rule for thread schemas; the canary harness, which reads `bytea` columns too, run with every release (PLT-P2, PLT-D12).
- **FR-PLT-12**: the processor registry: content-addressed entries in reviewed migrations; each outbound adapter configured
  with one entry and checked at startup against its endpoint and region (`004` FAM-P2, PLT-D13); one entry per processor: the model
  provider, the audio platform, each speech provider, each notification provider and, for the technical PoC only, the vision partner. The
  build inserts none (PLT-Q5).
- **FR-PLT-13**: cost accounting: model, speech, notification and infrastructure cost per route, processor and active
  learner-month, exported for `008` SC-OUT-9 (PLT-D14). As built (PLT-D25): the platform exports the cost lines by local day, route, processor and
  category in integer micro-dollars (`CostExport`); the model's are measured by the gateway and stored by the hour, the others are entered from the
  providers' invoices; the division by active learner-months is `008`'s (OUT-D18), because the platform does not know who is active. The audio platform's charges (a hosted plan's minutes, or the servers
  of a self-hosted one) are entered from invoices under `infrastructure` until the owner decides otherwise (PLT-Q12).
- **FR-PLT-14**: partner adapter conventions: an anti-corruption layer per partner (speech, the audio platform, vision, models,
  notifications), contract tests on recorded fixtures, a timeout and a typed failure, a domain fallback or a disclosed alternative vendor, a
  configuration hash reported on every call, and a capability benchmark before any use on a learner's path (`007` EVL-I6, PLT-D15).
- **FR-PLT-15**: scheduled jobs: a context exposes `Job`s (a code name, a schedule that is every n seconds, daily or weekly at a wall-clock time in a
  named zone, an idempotent async body); the platform runs each once per slot across every process that serves them, tries a failed attempt again,
  cuts it off at its timeout, takes over a run whose process died, keeps the history of the runs and lets an operator read it and put a given-up run
  back (PLT-D26).
- **FR-PLT-20**: the audio platform is infrastructure, not a port of the platform (PLT-D34). Whichever platform the owner chooses (`006`
  VOX-Q17, PLT-Q17), it is provisioned as a container or an account; its credentials are in the environment of the process that uses them
  (FR-PLT-8); its recording, egress and observability are off and checked at startup in production (PLT-P1 S4); its region and terms are a
  processor-registry row (PLT-Q5); its charges are a cost line (FR-PLT-13). The platform has no room or transport port: one learner, one
  connection, and the transport is `006`'s.
- **FR-PLT-21**: the knowledge-base importer (and `003`'s drift check) runs as a command over a directory, from a development machine or a one-off job, and never
  inside a served process: no network, no secret, no learner data; its only model call is the drafting route, and only if the owner allows
  it (PLT-Q18, `003` CUR-Q15). The owner's essays (`content/kb/`) are in no image, log line, span attribute or cost line (PLT-D35, PLT-P1).
- **FR-PLT-22**: the gate holds the redefinition's language rule: it counts the Hangul characters of the repository's text files per
  directory against a record that may only go down, and a directory at zero joins a strict list (PLT-D37; planned, T113).
- **FR-PLT-23** (new 2026-12-03 c): the licence gate: Dependency Rule 4 is checked by a test over the runtime closure of `[project]
  dependencies`, with one named exception list in `pyproject.toml` (`[[tool.socratic_ai_tutor.gate.licence_exceptions]]`) that holds
  `psycopg` and `psycopg-pool` (`LGPL-3.0-only`, needed by `langgraph-checkpoint-postgres`; `psycopg-binary` only if it is installed); the
  test fails an unlisted distribution outside the rule, a listed one whose licence text changed or that has left the closure, an entry
  without its decision, reason and review condition, and any GPL or AGPL licence, listed or not (PLT-D38).
- **FR-PLT-24** (new 2026-12-03 c): the checkpoint schema: `tutoring_cp` is made by `tutoring`'s migrations as the library's tables at the
  locked version plus the platform's additions (a learner column defaulted from the scope, forced row-level security, the policies of the
  application and purge roles, the grants); the library's `setup()` is never called; the lint refuses a table of the schema without a
  learner column; the catalog-equivalence test fails a release of the library whose migrations differ; the canary sweep reads `bytea`
  columns; the deletion manifest lists the schema (PLT-D39).
- **FR-PLT-25** (new 2026-12-03 c): LangGraph and its drivers: `langgraph`, `langgraph-checkpoint-postgres`, `psycopg` and `psycopg-pool`
  are pinned (exact versions in `pyproject.toml` and `uv.lock`, `uv lock --check` in the workflows), imported only where FR-PLT-4 says, used
  only inside a lease on the platform's scoped connection with the learner's gate token held, and a graph step emits node labels, counts and
  durations only (PLT-D40, PLT-P2 S6, PLT-P1 A11).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| Telemetry pipeline | PLT-P1 | No span, log or metric carries a learner's or the tutor's words, a passage of the owner's essays, or a learner's, account's or guardian's personal data |
| Repositories, row-level security, prompt assembly, reports, caches, the turn graph's checkpoints | PLT-P2 | No value of one learner's data reaches another learner's session, or a view served to anyone who is not that learner or, for a minor, that learner's guardian |

The platform's gates enforce the other contexts' evidence; the platform holds no aggregate of its own. Proof and evidence:
[invariants.md](./invariants.md). Both invariants are re-read for the Socratic AI Tutor in PLT-2026-12-03 b: their ids, strengthenings and
curated mutants are kept, and the evidence is re-made with the code (T100, T101). PLT-2026-12-03 c re-reads both again for LangGraph's checkpointer (PLT-P1 S4 and A11; PLT-P2 S6 and A12): the curated mutants are still 4 and 4, and the evidence is T126 and T127 (the lease's connection, T133).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| PLT-D1 | A modular monolith: one API service (with the turn-graph workers and the outbox relay), the voice gateway, scheduled jobs; one PostgreSQL; the audio platform's server, if the owner self-hosts one, is infrastructure beside them (PLT-D34) (amended PLT-2026-12-03 b) | Constitution IX; the contexts are packages with enforced boundaries, not services |
| PLT-D2 | CI on GitHub Actions (PLT-Q3) running the change gate on every push to `main` and on pull requests | The repository is on GitHub |
| PLT-D3 | The evidence tools of FR-PLT-3 are part of the change gate; mutation on changed domain modules per commit, full nightly | Principle III enforced by machines, not by reading |
| PLT-D4 | The model gateway of FR-PLT-5 is the only path to a model | One place for privacy terms, timeouts, refusal handling, caching and cost |
| PLT-D5 | Telemetry with a typed allow-list at the source and redaction in the collector | PLT-P1, defense in depth |
| PLT-D6 | The pilot environment deploys only through the gated job | EVL-P1 |
| PLT-D7 | Secrets in the provider's secret manager, scoped per process | FR-PLT-8 |
| PLT-D8 | The outbox relay of FR-PLT-10 instead of a message broker | One database, at-least-once with idempotent handlers (LRN-P1, SAF-P1); no broker to operate |
| PLT-D9 | Per-context schemas and migrations, additive; a destructive change is a dated amendment of the owning context | Contexts own their data (constitution, Domain Modelling Rules) |
| PLT-D10 | **Withdrawn 2026-12-03** (hosting in Korea): it put the containers and the database in one region in Korea for the pilot (AWS or Google Cloud in Seoul, PLT-Q1) and let processors outside it only as disclosed (amended PLT-2026-11-27 b, c). The Korean pilot is withdrawn with the earlier product and hosting is the owner's decision again, PLT-D32; the number is not reused | withdrawn |
| PLT-D11 | **Withdrawn 2026-12-03** (inference geography for the Korean pilot, the owner's decision of 2026-11-27 conditional on the legal review of that pilot): the Claude API with `inference_geo: "us"` under zero data retention, disclosed as a transfer abroad, and a cloud platform's Korean region if counsel rejected the transfer; never `global`. There is no Korean residency requirement now: the geography is configuration per route and the residency is the owner's decision per jurisdiction, PLT-D33 and PLT-Q16; the number is not reused | withdrawn |
| PLT-D12 | Learner isolation: scope types on every learner-data repository, RLS forced on every learner-data table with the transaction's learner or guardian id, a migration lint, cache keys by learner, and a canary harness with every release (amended PLT-2026-12-03 b: adults and minors, PLT-D36) | "Never expose one student's private information to another" (owner's analysis, 2026-11-27); learners share devices (a family tablet, a shared laptop, a library computer) and a guardian may be a learner too (PLT-P2) |
| PLT-D13 | The processor registry lives in reviewed migrations; entries are immutable; every outbound adapter declares one entry and refuses to start if its endpoint does not match | `004` FAM-P2 made structural; partners change regions and models without asking |
| PLT-D14 | Cost exports by route, processor and active learner-month, from the model gateway's usage records and the providers' invoices | `008` SC-OUT-9 measures unit economics per learner-month against the target price |
| PLT-D15 | Every partner capability (speech, the audio platform, vision, models, notifications) sits behind an anti-corruption layer with contract tests, a typed failure, a fallback or disclosed alternative, a configuration hash and a capability benchmark before use on a learner's path | "External AI capabilities are replaceable infrastructure, while the educational domain logic remains under the startup's control" (owner's analysis); partner dependency is a named risk |
| PLT-D16 | Database roles belong to the platform: the migrator creates `socratic_ai_tutor_app`, `socratic_ai_tutor_purge`, `socratic_ai_tutor_notifier` and `socratic_ai_tutor_reviewer` before any context migration, idempotently, `NOLOGIN`, and none of them a superuser or with `BYPASSRLS`, `CREATEROLE`, `CREATEDB` or `REPLICATION`; it refuses to go on if one has such a power. A context's migration only grants on its own tables to roles that exist, and is refused if it creates, alters or drops a role or a membership (no exception remains: `005-safety`'s first migration, which predated the rule, no longer has any, PLT-2026-11-30). A deployment's login accounts are members of the role they need and are made outside any migration (T040, PLT-Q8) (added PLT-2026-11-29) | Roles are cluster-wide; a superuser or a `BYPASSRLS` role ignores row-level security whatever the tables say, and a migration that may create roles may create one; one registry and one bootstrap keep the powers few and checkable. Asked by `005-safety`, whose migration created the roles |
| PLT-D17 | The migration lint reads the catalog inside the migration's transaction and refuses a table with a `learner_id` or `guardian_id` column unless row-level security is enabled and forced, a policy ties its rows to `app.learner_id` or `app.guardian_id` in every expression, and no policy opens rows without that tie except `SELECT` or `DELETE` for a cross-learner role (purge, notifier, reviewer); `USING (true)` is refused. A policy that also reads another `app.*` setting is let in with a notice, `setting-bypass` (PLT-Q9). `KNOWN_GAPS`, the reviewed list of tables that predated the lint, is empty: `004-family`'s migration locks its tables and no table is exempt. A schema registered as a *thread schema* (`tutoring_cp`, PLT-D39) may hold no table without a learner column, except the named exemption `checkpoint_migrations` (added PLT-2026-11-29; amended PLT-2026-11-30 and PLT-2026-12-03 c) | A table with row-level security and a policy that admits every row is protected in name only: the first design of the lint counted it as protected, which the integration test on real policies showed. The lint reads that a scope is mentioned, not what a policy's logic does: the integration tests that connect as the application's role are the evidence |
| PLT-D18 | The platform's code is layered like every context: `platform/{domain,application,adapters,contracts}`, with the model gateway's façade in `platform/model_gateway/`. The names in section 2 and in the first code tree of `plan.md` (`platform.telemetry`, `outbox`, `db`, `scope`, `processors`) are services, not packages. A context imports only `socratic_ai_tutor.platform.contracts` (ports and value types, re-exported flat) (added PLT-2026-11-29) | The layers contract of `.importlinter` and `tools/run_mutmut.py` (which measures domain and application packages) then cover the platform without exceptions |
| PLT-D19 | Telemetry's allow-list is by shape as well as by key. An attribute key is in a registry with a kind (id, name, label, count, number, flag, milliseconds); a string must have the shape of a generated id or of a code name and a label is an enum member, so a sentence, text in any script, a phone number, an email address or an address cannot pass under any key (amended PLT-2026-12-03 b: any script, not one alphabet). Span, metric and event names are registries, wire keys carry the prefix `socratic.`, and an exception is summarised by its type, the frames' files, lines and function names and the node, never its message, arguments or locals. The collector's configuration is rendered from the same registries: the `redaction` processor with `allow_all_keys: false` and those keys, log bodies replaced unless they are event codes (added PLT-2026-11-29) | PLT-P1 S1 and S3 from one source of truth. A list of keys alone lets a learner's words through a registered key, and a provider's error message echoes the prompt |
| PLT-D20 | The outbox relay keeps one delivery state per (outbox, row, handler) in `public.outbox_deliveries`, claims rows with `FOR UPDATE SKIP LOCKED`, delivers at least once with an exponential backoff, and buries a delivery after the policy's attempts or at the handler's word in `public.outbox_dead_letters`, which hold the handler, the topic, the attempts and a failure code and never a payload. A row's own `done_at` is set when every handler of its topic has delivered or died. A context makes its outbox table with `outbox_ddl(schema)` and writes a row in the transaction of the change it announces (added PLT-2026-11-29) | PLT-D8 made concrete. The payload stays in the context's own table, so the platform's tables hold no second copy of a learner's data |
| PLT-D21 | The model gateway calls the Messages API over `httpx` and not through the Anthropic SDK. It builds the request as deterministic bytes (`inference_geo: "us"` per PLT-D33, the pinned API version, no sampling parameters, structured output through `output_config`, server-side `fallbacks` with their beta header on Opus routes only); it turns every answer into a `ModelReply` or a typed `ModelFailure` (a refusal is an HTTP 200 with `stop_reason: refusal`); it takes the credentials from `ANTHROPIC_API_KEY` by name; on a route that carries a learner's data it sends nothing without a permit from the learner's disclosure (FAM-P2), and on every route nothing without a registry entry that matches the route's endpoint and region; it logs nothing of a request or a reply and keeps a cost ledger per route and processor. Record and replay are keyed by a hash of the request and never store the prompt (amends FR-PLT-5, PLT-2026-11-29; amended PLT-2026-12-03 b: the geography and the permit) | An SDK retries, logs and may capture payloads on its own, adds a dependency closure and hides the headers the owner's decisions need. The wire format is small, documented and testable against fixtures. PLT-D4 holds: this is still the only path to a model |
| PLT-D22 | The change gate is `python3 tools/gate.py`: ruff, mypy, the import contracts, `tools/check_invariants.py` in both modes, the tools' own tests, every test with the CI profile on a real PostgreSQL 16 (a run that skipped the integration tests for want of it fails), the curated mutants of the contexts the change touches, and with `--mutation` mutmut on them. CI runs it as it is. Lint findings that predate the gate are recorded per directory in `pyproject.toml` and may only go down; the platform and the shared kernel allow none. Mutation is measured on the packages whose own code or tests changed (a context, or the shared kernel), one run each, because a package that does well must not hide one that does not; a change to what every context uses (the tools, `pyproject.toml`, the test support) moves no package's score and leaves it to the nightly run. The release workflow checks the evaluation context's verdict and nothing else: it builds, deploys and names no environment (T041 is separate), it fails closed while the verdict's signature cannot be verified (PLT-Q6), and it fails a run that accepts an unsigned verdict unless the repository's owner started it The change gate also runs the web client when `web/**` or `tests/e2e/**` changes (`npm run check`: `tsc`, vitest and the licence walk, then `npm run build`; the browser tests run in the tests step, and a skip of them fails a change under `web/`), plays the golden scenarios T0 and T1 on the adapters that `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names (the gate sets it for its tests step and the workflows set the same), and keeps `strict` lists in `pyproject.toml` of the directories that have no lint finding (the platform, the shared kernel, the composition root, `outcomes`, `safety`, `vision`, `evaluation`, `tests/golden`, their tests and `tools/gate.py`) (added PLT-2026-11-29; amended PLT-2026-11-29 b and PLT-2026-12-03 b: the web step, the golden environment and the strict lists, read from the code) | One command for the developer and for CI. A gate introduced after the code cannot fail on code written before it, and must not let it grow. The first design measured mutation on every context whenever the kernel or the tools changed, which is hours of work that a change to the tools cannot move; a skip for a server that would not start (`initdb failed`) was not counted as a skipped integration test, and a mutation job without PostgreSQL scores the integration tests' kills as survivors |
| PLT-D23 | Dead letters are put back by an operator's command and never by the relay (`python -m socratic_ai_tutor.platform.adapters.outbox_admin`: `dead [--source S]`, `requeue --source S (--row R [--handler H] \| --all)`). What is dead now is a delivery whose state is `dead`, shown with its latest burial (the history of burials stays); putting it back makes it `pending` and due at once with one attempt, so that the handler is called again with `attempt` 2, and opens the context's outbox row again, in one transaction that locks the context's row first and the delivery's state second, in the relay's own order, so that the two cannot deadlock. A request names a row or says `--all` for one table, never neither. It prints ids, names, codes and counts, never a payload, and shows times in Pacific time (added PLT-2026-11-29 b) | The relay buries a delivery and keeps its payload in the context's own row (PLT-D20); without a way back, a handler fixed after an outage leaves its rows lost for good. A requeue by the relay itself would deliver again what a person has not looked at |
| PLT-D24 | The platform's own tables are used by one role, the application's: `0002_platform_grants.sql` grants `socratic_ai_tutor_app` `SELECT, INSERT, UPDATE` on `public.outbox_deliveries`, `SELECT, INSERT` on `public.outbox_dead_letters` (and `USAGE` on its sequence) and `SELECT` on `public.processor_registry`, and no other role anything on them; the migrator's history, `schema_migrations`, is nobody's but the owner's. The relay, the operator's command for the dead letters and the registry's loader run in the API process (PLT-D1) as that role, so **the relay has no role of its own**: the standard outbox table has no learner column, so no policy, and the application may only insert a row and change its `done_at` (`outbox_grants(schema)` writes those three grants for a context's migration). An entry of the registry is added and `active` changed only by a reviewed migration run as the owner (PLT-D13). A role for the nightly audits that read across learners is a proposal (PLT-Q11) (added PLT-2026-11-30) | The first migration granted nothing, which works for the schema owner that every other test connects as and for no deployment: the first relay pass would have failed with `permission denied for table outbox_deliveries`, which connecting the relay, the command and the loader as `socratic_ai_tutor_app` on every context's real migrations showed. A second role for the relay would need a policy that opens every context's rows to it, which PLT-D17 lets only a reader or a deleter have; an outbox that names no learner needs none |
| PLT-D25 | The cost export is read from the database, and the gateway's ledger is what fills it. The ledger counts every call, failed ones included, under (hour at UTC, route, model, processor) and hands over what it counted since the last hand-over (`drain`, `restore`; a lock makes both whole across threads); `UsageRecorder.flush` adds the hand-over to `public.model_usage` (several processes write one table) and puts it back if the store fails or the flush is cancelled, and runs every minute and once more as the process stops (it is per-process work, not a job); what a dying process had counted and not yet stored is the only loss, and the invoices are what the export is reconciled with. A day's cost is the sum of the hours that start in that day *in the zone asked for* (the caller names the zone, and PLT-Q20 asks which: the code has no default zone since T105, 2026-12-03, and `costs_admin lines` requires `--zone`; exact for a zone whose offset is whole hours), so that the same rows answer for any zone. The export (`CostExport.lines`, `CostLine`: day, route, processor, category, micro-dollars, the shape of `008`'s `CostRow`) has the model's measured lines, with no line for a zero cost, and the figures that an operator enters from an invoice for what the gateway cannot measure (`costs_admin enter --usd`: one per day, route, processor and category, replaced by a corrected one; the category `model` is refused). A reply of a model with no price is in no line and is counted (`unpriced_calls`), never as zero; `costs_admin lines` says which of the product's variable categories (model, speech, infrastructure) have no line yet. A name that no table can hold is tidied or filed as `unknown`, so that counting never refuses a call. No prompt, reply or learner is in these tables (PLT-P1); `008`'s adapter maps a `CostLine` to its `CostRow` (added PLT-2026-11-30; amended PLT-2026-12-03 b: the zone) | `008` SC-OUT-9 asks for cost lines by route and processor in micro-dollars and the ledger was in memory, lost with the process. Cost per lesson is `008`'s division of these lines by its own counts: attributing a call to a lesson would put a session id in a ledger of money. Speech, notification and infrastructure cost come from invoices because the gateway cannot see them; a total without them would look smaller than it is, which is why the command says what is missing |
| PLT-D26 | Scheduled jobs are run by a scheduler that needs nothing but the database. A context exposes `Job`s; `Scheduler.serve` polls, and for each job works out the latest *slot* at or before now (`domain/schedule.py`: an interval counted from the epoch, a day or a week at a wall-clock time in a named zone; a time the clock skips is the moment it would have shown, a time it shows twice is the first) and begins that (job, slot) in `public.job_runs`, whose primary key is how processes agree that one runs it, whichever notices first. A process that was away runs the latest slot only (a body does what is due now). A failed attempt is tried again after the policy's wait (three attempts: a minute, five minutes, then given up for the slot; a body may ask for longer with `RetryLater` or give up with `GiveUp`); an attempt past the job's timeout is a failure; a cancelled attempt is put back for the next poll at once and the cancellation goes on; a run begun by a process that died is taken over when its lease (the timeout and a minute) is over, and a late finisher cannot overwrite the run that took over (attempts are compared). A run keeps names, times, a count and a code (a type's name, never a message); `jobs_admin runs` lists them in Pacific time and `jobs_admin requeue` puts the latest given-up run of a job back for one more attempt. The scheduler runs in the API process as the application's role (PLT-D24) (added PLT-2026-11-30) | `002`, `003`, `004` and `008` waited for "the platform's scheduler" (weekly reports, nightly audits, delay windows, expiring offers) and the platform had none. The hosting is not decided (PLT-Q1), so a cloud's cron cannot be assumed, and a cron that runs a command on every replica agrees on nothing and leaves nothing to read after a failure; a broker is refused by PLT-D8. A table keyed by (job, slot) is the least that works on every deployment, and it can later be triggered from outside by calling the same poll |
| PLT-D27 | **Withdrawn 2026-12-03** (the teacher console's routes): the group program is removed by the owner's scope change; the number is not reused | withdrawn |
| PLT-D28 | **Withdrawn 2026-12-03** (the room transport port): the group program is removed by the owner's scope change; the number is not reused | withdrawn |
| PLT-D29 | **Withdrawn 2026-12-03** (the latency budget): the group program is removed by the owner's scope change; the number is not reused | withdrawn |
| PLT-D30 | **Withdrawn 2026-12-03** (per-participant isolation in group prompts and caches): the group program is removed by the owner's scope change; the number is not reused | withdrawn |
| PLT-D31 | **Withdrawn 2026-12-03** (class timers and jobs): the group program is removed by the owner's scope change; the number is not reused | withdrawn |
| PLT-D32 | Hosting is the owner's decision (PLT-Q1): the build assumes containers and one PostgreSQL 16 in one region, and the product requires no particular region (no Korean or other residency requirement). Until the owner names a provider, no environment beyond development exists and nothing is deployed. Whatever the choice, the region of storage and of every processor is disclosed through the processor registry (`004` FAM-D11) to the learner, and to the guardian of a minor, and is chosen per jurisdiction with the legal review that precedes any real learner (PLT-Q16) (added PLT-2026-12-03 b; replaces PLT-D10) | The Korean pilot's reason for a Korean region is withdrawn with the pilot; a region is now a property of a deployment and not of the product, and the transfers the learner is told about are the registry's business (FAM-P2), not the hosting's |
| PLT-D33 | Inference geography is configuration per route, and the residency is the owner's decision per jurisdiction (PLT-Q16). The build offers one geography, `us` (the Claude API's `inference_geo: "us"`: US-only inference, a destination a disclosure can name, about 1.1 times the price) and never `global` (no destination a disclosure could name); a route for any other geography needs an adapter on a platform that serves the model there and an amendment, at the cost the earlier decision recorded (client-side refusal fallbacks, no Message Batches). Zero data retention for every route that carries a learner's data stays a condition of use (constitution I), requested from the provider by the owner (its coverage of the features used: `007` EVL-Q4) (added PLT-2026-12-03 b; replaces PLT-D11) | The Claude API offers `us` or `global`, not a country. The decision for the Korean pilot is withdrawn with the pilot, but what it found stays true: `global` cannot be disclosed, and in-region inference trades features for residency. Which learners need which region is a legal question that the build must not answer by default |
| PLT-D34 | The audio platform is infrastructure that the platform provisions, not a port that the platform defines. For one learner there is no room, no participant list and no attribution of speakers, so the platform has **no room or transport port** (the one the group program had, PLT-D28, stays withdrawn and is not replaced): the transport between the learner's browser and the voice gateway is `006`'s, behind `006`'s own port (`006` VOX-D22), with the WebSocket path as the baseline and an audio-platform adapter beside it when the owner chooses one (`006` VOX-Q17). Whichever the owner chooses, `009` provides: its deployment (a container for a self-hosted server, an account's credentials for a hosted one), its credentials only in the environment of the process that uses them (FR-PLT-8), its recording, egress and observability switched off and checked at startup in production as payload-capturing integrations (PLT-P1 S4, A8), a processor-registry row that the adapter's declaration must match (FAM-P2, PLT-D13), its charges as a cost line (PLT-D25), and the capability benchmark of its exact configuration before any learner's audio reaches it (`007` EVL-I6). Until the choice, none of it is built (PLT-Q17, T108) (added PLT-2026-12-03 b) | The owner asked for a comparison before choosing (`docs/voice-platform-comparison.md`), whose recommendation (LiveKit as the transport and the agent runtime only, behind the voice ports, the WebSocket kept as the fallback) is the owner's to accept, so this decision fixes what is true whichever is chosen. A port in the platform would describe `006`'s ports a second time and name a learner's audio in one more place; the group program's port existed to carry many speakers, which the product no longer has |
| PLT-D35 | The knowledge-base importer is a command over a directory, never a served process and never a job of the API process. `003`'s authoring commands (`socratic_ai_tutor curriculum import <directory>`, and `drift`, which compares the published inquiries with the export) read the exported markdown of the owner's own essays in `content/kb/`, run by the owner or a reviewer on a development machine or as a one-off job; it opens no network connection, holds no secret and sees no learner's data, and the knowledge-base server itself (the owner's connector) is called by no process of the product. The drafting step that proposes an inquiry from an essay is a gateway route of its own that carries no learner's data, under its own registry entry, and exists only if the owner allows the essays to go to the model provider (PLT-Q18, `003` CUR-Q15): until then it has no entry and nothing is sent, and essay material in the realizer's context waits for the same decision. `content/kb/` is in no image, no log line, no span and no cost line, and a passage of an essay is free text for PLT-P1 (added PLT-2026-12-03 b) | The owner's decision of 2026-12-03: "use my onto-kb MCP server based knowledge base as proprietary teaching content for now", the owner's essays only, the content staying in the private repository (`docs/socratic-pivot-2026-12-03.md`, decision 7). A command has no uptime, no credential and no learner to protect, which is what a one-off reading of a directory needs; a service would be a standing path from the owner's content to every environment |
| PLT-D36 | Isolation for adult and minor learners: every learner, adult or minor, has a `LearnerScope`; a `GuardianScope` covers the minors that `004` links to the guardian and no one else. An account holds either one adult learner and no guardian, or one or more minors and at least one guardian, and the two are never mixed (`004` data model AC2); a guardian who is also a learner has an adult account of their own, with its own scope, and neither scope widens the other. A household is a minors' account, a guardian and the minors linked to them (`004`'s `Household` aggregate): a grouping for guardianship and consent and never a unit of isolation, so two minors of one household are different learners. No new scope type is added (added PLT-2026-12-03 b) | The brief admits adults who consent for themselves and minors who need a guardian (`docs/socratic-redefinition-brief.md`, section 2); the two types that exist already say it, and a third would be one more place to get it wrong. The sibling case of PLT-D12 stays, and the shared laptop of two adults is the same case with no household |
| PLT-D37 | "English only" is held by a ratchet: the gate counts Hangul characters in the repository's text files (`src/`, `web/src`, `tests/` and `specs/`) per directory against a record in `pyproject.toml` that may only go down, and a directory at zero joins a strict list, as PLT-D22 does for lint findings; `docs/` is reported and not held to a record, because it keeps the earlier product's proposal as history. The count is of characters, not of words, so that history that names the withdrawn design in English is not counted (planned, T113; added PLT-2026-12-03 b) | One catalogue of texts and no Korean is the owner's decision of 2026-12-03; a later change can undo it by accident, and a gate introduced after the code cannot fail on code written before it (PLT-D22). Test strings in other scripts that are not Hangul (the canaries of PLT-P1) stay allowed: the rule is the withdrawn design's language, not Unicode |
| PLT-D38 | **A named exception to the licence gate for the checkpointer's driver.** The owner approved LangGraph with its PostgreSQL checkpointer on 2026-12-03 ("I want LangGraph"; `001` TUT-D39), accepting that the checkpointer's dependency `psycopg` is LGPL-3.0 for a server-side service that is not distributed. Dependency Rule 4 keeps its rule (permissive licences) and gains one named exception, which the constitution records (version 2.1.0 of 2026-12-03: "the `psycopg` family under LGPL-3.0, used only by the LangGraph PostgreSQL checkpointer of `001-tutoring` (and the platform's connection factory for it)", on the conditions that any distribution needs legal review first and that the gate accepts exactly that package under exactly that licence); this decision is how the gate does it. The rule's test (`tests/architecture`: the runtime closure of `[project] dependencies`, each distribution's licence read from its installed metadata, refused unless permissive) reads one more thing, a list in `pyproject.toml`, `[[tool.socratic_ai_tutor.gate.licence_exceptions]]`, whose every entry names the **distribution**, the **exact licence text** that its installed metadata gives (what the test already reads: `License-Expression`, `License` and the `License ::` classifiers), the **parent** that needs it, this **decision**, the **reason** and the **review condition**. It holds two entries, `psycopg` and `psycopg-pool`, both `LGPL-3.0-only`, needed by `langgraph-checkpoint-postgres` (MIT): the closure of `langgraph` and the checkpointer alone is 41 distributions and these are the only two that the rule refuses (resolved from PyPI's metadata on 2026-12-03 for Linux and Python 3.12, nothing installed; T121 confirms it on the installed metadata). `psycopg-pool` is the same project and licence and a hard requirement of the checkpointer, which the owner's words did not name: it is listed on the same reasoning and the owner is asked to confirm (PLT-Q22). `psycopg-binary` (`LGPL-3.0-only`, libpq bundled in a wheel, with other licences inside it) is not in the closure, because libpq comes from the operating system (PLT-D40); if T121 finds that the images need the wheel, it becomes a third entry of the same kind, added in the change that installs it and covered by the same question (`001` T160 calls the three "the `psycopg` family"). **Reason**: the service is server-side and not distributed, and the LGPL-3.0 code is used unmodified, as installed Python packages. **Review condition**: any distribution of the application, its images or its source to anyone outside the owner's own deployments needs legal review first. The test lets a distribution that the rule refuses pass only if it is listed, its licence text equals the listed one, and the listed parent is in the closure and requires it. It fails for an unlisted one, for a listed one whose text changed (a new licence is a new review), for a listed one that has left the closure (the list does not rot), for an entry that lacks its decision, reason or condition, and **always for a GPL or AGPL licence**, listed or not; each failure has its own test. An upgrade of one of the four packages is an edit of its pin and of `uv.lock` (PLT-D40) that passes this test, the catalog-equivalence test of PLT-D39 and `001`'s crash matrix, and is committed and pushed only on the owner's word like any change (AGENTS.md) (added PLT-2026-12-03 c) | The checkpointer requires `psycopg` and `psycopg-pool`, which the gate refused, which is why `001`'s turn graph was written without the framework (TUT-D12 of 2026-11-30, TUT-Q9). The owner chose the framework and accepted the licence. An exception that is a line in a file widens without anyone noticing; one that the gate matches by name, licence text and parent, and fails when it goes stale, cannot. Rejected: a checkpointer of our own over `asyncpg` (Apache-2.0), which needs no exception and which the owner did not choose, because it is a second implementation of the library's schema and serialization (`001` TUT-D39) |
| PLT-D39 | **The turn graph's checkpoint tables are learner data, made by the migrator and never by the library.** The schema `tutoring_cp` belongs to the context `tutoring`: its migrations are files of that context (`tutoring/adapters/migrations`, after the session index), applied as the owner by the platform's migrator like every other, so `CONTEXT_ORDER` has no new entry and no new role is made (`001`'s T163 asks for this). The tables are the library's, `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` and `checkpoint_migrations`, **as `PostgresSaver.setup()` makes them at the locked version** (its ten migrations, the three `CREATE INDEX CONCURRENTLY` made as plain indexes, because a migration's transaction cannot run the concurrent form), with the platform's additions: on the three tables that hold a graph's state, a column `learner_id text NOT NULL CHECK (learner_id ~ '^[A-Za-z0-9_.:-]{1,100}$')` (the form of the other tables of `0001_tutoring.sql`) whose default is `current_setting('app.learner_id', true)`, so that the library's own `INSERT`s, which never name it, store the learner of the scope they run in, and a statement with no scope, or an empty one, has none to store and is refused; an index on it; row-level security enabled and **forced**; the policy `by_learner` for the application role, tied to `app.learner_id` in `USING` and `WITH CHECK`; the policies `across_learners` (read) and `purge` (delete) for the purge role, as `0001_tutoring.sql` names them; `GRANT USAGE` on the schema to both roles, `SELECT, INSERT, UPDATE, DELETE` on the three tables to the application role (the retention of a closed lesson's thread, `delete_thread`, runs as that learner) and `SELECT, DELETE` to the purge role, and no grant on `checkpoint_migrations`, whose rows are filled to the library's current version so that a `setup()`, which no process calls, would find nothing to do. The primary keys stay the library's, because its `ON CONFLICT` targets name them: a key that exists under another learner makes an upsert fail or skip and never changes that learner's row. The **thread id is the session id** (`001` TUT-D12): a key and never a credential, because the rows under it can be seen and written only under the scope that wrote them. Four rules keep the tables inside the platform's model. (1) **The library never makes its tables**: the application role has no DDL right, a scan of `src/` fails the build that calls `setup()`, and the **catalog-equivalence test** (the one place that calls it, on a scratch schema of a throwaway database) compares the tables, columns (type, nullability, default), keys and indexes that the library makes with `tutoring_cp` as the migrator made it, ignoring only the platform's additions; a release of the library whose migrations differ fails it, and the answer is a new additive migration of `tutoring`, never an edit. (2) **The lint's thread-schema rule**: a table of a schema registered as a thread schema (`tutoring_cp`) that has no learner column is refused (a new code, `no-learner-column`), except the named exemption `checkpoint_migrations` (version numbers only), so that a later migration or a later release of the library cannot add an unprotected table. (3) **The sweep reads `bytea`**: the blobs hold the graph's channel values and pending writes as MessagePack, which a text search of the row cannot see, so `pg_catalog.sweep` also searches each `bytea` column for the canary's bytes. (4) **Deletion**: the schema is listed in the deletion manifest (`004` FAM-D33, `family.contracts.deletion`), its purge target deletes a deleted learner's rows from the three tables as the purge role, and the manifest's catalog test fails a schema with a learner column that is not listed. The checkpoint is a resume accelerator and never the truth (`001` TUT-D2); `tutoring.checkpoints`, the in-house cursor of the framework-free runner, is `001`'s to retire by its own destructive migration (PLT-D9). A composite foreign key from the three tables to `tutoring.session_index (session_id, learner_id)` would make the database refuse a thread that is not its learner's session; PLT-P2 does not need it (no row is visible outside the scope that wrote it) and it needs a unique key on that pair that the index lacks, so it is a hardening proposed to `001` (T130) (added PLT-2026-12-03 c) | The library keys three tables by a free-text thread id. As it made them they have no learner column, so the lint did not see them as learner data, the sweep named any canary in them foreign and the deletion manifest had no column to find the schema by. A column whose default reads the scope brings them under every existing rule (the lint, forced row-level security, the purge, the manifest, the sweep) without wrapping or editing the library's SQL. A `setup()` run at run time would need DDL rights and would make tables outside the lint and the history. Rejected (the choice that `001` T163 left to this context): a policy that reads `tutoring.session_index` through the thread id, which is a subquery on every statement of the library, leaves the tables with no learner column for the lint, the sweep and the manifest to find them by, and needs the index row to exist before the first checkpoint |
| PLT-D40 | **LangGraph in the platform's model: a runtime of our nodes, behind pinned dependencies and narrow imports, used inside a lease, emitting node labels and counts only.** (1) *Pins*: `langgraph`, `langgraph-checkpoint-postgres`, `psycopg` and `psycopg-pool` join `[project] dependencies` at exact versions (`==`, as `001` T160 asks; the file's other lines are lower bounds), each with a comment that names its licence and this decision; `uv.lock` holds the resolved closure with hashes, and `uv lock --check` and `uv sync --frozen`, which the workflows already run, keep CI to it. No extra is used: libpq comes from the operating system, which the CI's `postgresql-16` package provides and which the images install as `libpq5` when T002 and T040 build them, and not from `psycopg[binary]`. An upgrade is an edit of the pin and of the lock together (PLT-D38). (2) *Imports* (the modules are `001` T160's and T163's): `langgraph` only in the graph modules of `tutoring.application` and in `tutoring`'s checkpointer module; `langgraph.checkpoint.postgres` and `psycopg` or `psycopg_pool` only in that module and in the platform's scoped-connection module (T133); `langchain_core` only for the type `RunnableConfig`, in the same places; no other `langchain*` module and no `langsmith` anywhere. The contract that kept `langgraph` out of every application layer is narrowed to this (`.importlinter` is the coordinator's file), and the contract that keeps it out of domains, contracts and the shared kernel stays. LangGraph is a graph runtime only: every model call is the gateway's (PLT-D4, PLT-D21), no LangChain model, tool or prompt wrapper enters the build, and `langchain-core` and `langsmith` are in the closure because LangGraph requires them. (3) *Lease*: the checkpointer is used only inside a lease, one operation of the library for one learner: the platform's scoped-connection module opens a connection as the application's role that carries that learner's scope and nothing else, with `search_path` set to `tutoring_cp` alone (the library names its tables unqualified), as a real `psycopg.Connection`, which the library tests with `isinstance`, and the operation holds the learner's gate token, taken in a transaction of the gate's own in the shape of `AudioGate` (`004` FAM-P1 S1): that transaction stays open, holding the gate row `FOR SHARE`, while the library's statements run on their own connection inside the block and commit before it ends, so a revocation or a deletion, which takes the exclusive lock, either commits before the operation, which the token then refuses, or waits for it. The scope lasts for the lease and no longer (A12): the library's connections are autocommit and its writes run as pipelines, so either one transaction wraps the operation, with `set_config(..., true)` first and the library's own pipelines and transactions nested in it, or the connection is dedicated to the learner for the lease and closed with it; which of the two is chosen with `001` and proven on the real library in T126. A pool, if there is one, is the scoped-connection module's, and the library's SQL is never wrapped or edited. (4) *Telemetry*: a graph step emits the span `graph.node` of the registry with the node's label (a member of an `Enum` written in code, never the library's own node name or task id), a count and a duration, and nothing else: the state, the resume value, the checkpoint rows, a stream of the graph and the libraries' own logs, callbacks and traces are never exported (PLT-P1 S1 to S4, A11); LangSmith and LangChain tracing are in the forbidden lists of `production.py`, which T129 re-reads against the locked versions. (5) *Serialization*: the saver's default serializer, with no pickle fallback (added PLT-2026-12-03 c) | A framework's closure is mostly ours to leave unused, and the platform's rules of isolation, deletion and telemetry were written for code that we write, whereas the library's SQL, logging and tracing are not. Narrow imports, a named list of what must stay off, and tests on the real library at the locked version keep the owner's choice from widening: what the framework can do is not what the product does. The connection is the platform's because PLT-P2 is, and the gate token is `001`'s adapter's because the gate is `004`'s contract that `001` already calls |

### Success criteria and measurements

- **SC-PLT-1**: the change gate takes ≤ 15 minutes (p90).
- **SC-PLT-2**: zero canary strings (a learner's words in any script, a passage of an essay) found in telemetry in the canary audit run with
  every release (GS-SAFE-02).
- **SC-PLT-3**: the monthly restore drill succeeds; recovery point ≤ 15 minutes, recovery time ≤ 2 hours for the pilot.
- **SC-PLT-4**: every deployment to the pilot passed the release gate (100 %).
- **SC-PLT-5**: PLT-P1 and PLT-P2 have their proof and evidence, re-read for the Socratic AI Tutor (T100, T101); mutmut ≥ 80 % on
  `platform/telemetry` and on the scope and repository helpers.
- **SC-PLT-6**: zero cross-learner canaries in the release's isolation sweep (GS-PRIV-02).
- **SC-PLT-7**: cost per active learner-month reported weekly during the pilot.
- **SC-PLT-10** (new 2026-12-03 b; the numbers 8 and 9 of the group program are not reused): no Hangul character is left under `src/`, `web/src`,
  `tests/` and `specs/`, the ratchet's records being zero (PLT-D37).
- **SC-PLT-11** (new 2026-12-03 b): no image of the deploy job holds `content/kb/`, and no canary passage of an essay is found in an image, a
  log or the telemetry backend (FR-PLT-21).
- **SC-PLT-12** (new 2026-12-03 c): the licence gate passes on the real closure with exactly the two listed exceptions, and each way the
  exception could widen (an unlisted LGPL distribution, a changed licence text, a stale or incomplete entry, a GPL or AGPL licence) fails it
  in its own test (PLT-D38).
- **SC-PLT-13** (new 2026-12-03 c): the isolation sweep reads `tutoring_cp`, `bytea` columns included, and finds no canary of one learner in
  a row of another or in a row with no learner, and the checkpoint tables hold no row without a learner (PLT-D39, GS-PRIV-02).

## 4. Open questions and pending owner decisions

- **PLT-Q1**: the hosting provider and region · the owner's decision (PLT-D32). The narrowing of 2026-11-27 to AWS or Google Cloud in
  Seoul belonged to the Korean pilot and is withdrawn (2026-12-03); the product requires no region · owner · blocks environments (T040)
  and FR-PLT-8.
- **PLT-Q4**: **withdrawn 2026-12-03**. Its answer of 2026-11-27 (models US-pinned and disclosed, speech in Korea where a vendor of equal
  measured quality offers it, conditional on the legal review of the Korean pilot) belonged to the earlier product; the question as it
  stands is PLT-Q16.
- **PLT-Q2**: the telemetry backend (self-hosted or managed, within the data processing terms) · owner · blocks FR-PLT-6
  beyond local development.
- **PLT-Q3**: CI runner (GitHub Actions assumed) · owner · blocks nothing.
- **PLT-Q5**: the first entries of the processor registry. The model provider's entry (Anthropic: entity, region `us` as built, endpoint
  `api.anthropic.com`, purpose, data categories) is what learners, and the guardians of minors, are shown (`004` FAM-D11), and changing it is
  the owner's. **The entries of the audio platform, the speech recognition provider and the speech synthesis provider are OPEN rows**: they
  wait for the owner's choices (`006` VOX-Q17, PLT-Q17) and have no name, region or endpoint yet. A notification provider's entry (`005`) and,
  for the technical PoC only, Nuance Lab's (`010` T002: benchmark-only; no learner's frame goes to it, and a recording is sent only on the
  owner's word) are rows of their own. This build inserts none: every route and adapter fails its startup check until a reviewed migration
  inserts its entry, so nothing is sent (the safe default) · owner with `004` · blocks the first model call with a learner's data and every
  vendor call.
- **PLT-Q6**: the format and the signature scheme of the release verdict · `007-evaluation` and the owner. `tools/gate.py` holds a
  provisional format (`socratic_ai_tutor.release-verdict/1`: `digest`, `outcome`, four flags, `signature`) and fails closed while the signature
  cannot be verified; the release workflow takes `accept_unsigned`, default false, which only the owner ticks · blocks T041.
- **PLT-Q7**: the prices of the cost ledger. `domain/routes.py` holds provisional list prices per million tokens and the multiplier of
  `inference_geo: "us"`; they are configuration and are replaced from the invoices before SC-PLT-7's weekly report · owner · blocks nothing.
- **PLT-Q8**: grants and login accounts for the application. The migrations of `progress` and `outcomes` grant the application role nothing
  yet (those of `family` and `safety` do, and since 0002 the platform's own do: PLT-D24); the logins per process and what each may do are
  T040's · owner with PLT-Q1 · blocks T040.
- **PLT-Q9**: cross-learner access by a setting or by a role. The policies of `008-outcomes` open rows to any transaction that sets
  `app.role = 'ops'`, and any statement of the application can set it; a database role cannot be claimed by SQL (PLT-D16). The lint lets
  the policy in with a notice (`setting-bypass`), the safe default that does not stop `008`; to refuse it, remove `setting-bypass` from
  `NOTICE_CODES` in `platform/domain/rls.py` · owner with `008` · none is blocked.
- **PLT-Q10**: the nightly run's schedule. `.github/workflows/nightly.yml` runs every night on GitHub-hosted runners and spends the
  owner's GitHub Actions minutes (the `deep` job up to 240 minutes and each of eleven mutation jobs up to 360: about 70 hours of runner
  time a day in the worst case). The safe default is that the file stays out of the repository until the owner decides: every night, every
  week (`17 10 * * 1`), or by hand only (delete the `schedule` trigger; `workflow_dispatch` stays) · owner · blocks committing
  `nightly.yml` (the change gate and the release check do not wait for it).
- **PLT-Q11**: a role for the nightly audits (`004` FAM-Q8's second half, `002` T036's `audit_outbox` and `audit_reports`, `004` T090's readers
  of commit times, `003` T091): they read rows of every learner, and no role of the registry is theirs (a notifier or a purge asked to read what
  is not its job would widen its policies). The proposal is `socratic_ai_tutor_auditor`, cross-learner like the three others (PLT-D17 then lets a context
  give it `SELECT` and a `FOR SELECT` policy and nothing else, never a write or a `BYPASSRLS`), added to `domain/roles.py` in the same change as
  to `tests/pg.py`'s `APP_ROLES`, which `tests/infra/test_app_roles.py` requires to be the same list (the coordinator's file: so it waits for his
  word). The relay's half is answered: it needs no role (PLT-D24). The safe default is no new role: an audit reads where `004` already grants
  its notifier, or runs as the schema owner in a one-off job · coordinator, `002`, `004` · blocks nothing built.
- **PLT-Q12**: who enters the figures of the providers' invoices (speech, notifications, infrastructure, the audio platform's charges) and how often. The model's cost is
  measured and exported at once; the others arrive monthly on an invoice and only a person can enter them (`costs_admin enter --usd`, PLT-D25), and a
  cost per learner-month built without them is smaller than it is (`costs_admin lines` says which of the product's variable categories have no line
  yet). The audio platform's charges enter under `infrastructure` until the owner says otherwise (FR-PLT-13); `008` SC-OUT-9 names "platform" beside
  model, speech and infrastructure, so whether it is a category of its own, counted in the variable cost, is part of this question (a reviewed
  addition to `domain/costs.py` and to `008`'s port). The safe default is that nobody enters anything and the export holds the model's lines alone ·
  owner · blocks nothing built.
- **PLT-Q16** (new 2026-12-03 b): data residency and the inference geography of model calls and of speech, **per jurisdiction of the
  learners**. There is no Korean data-residency requirement and the product requires none anywhere; which region stores a learner's data,
  where the model infers (the build's one geography is `us`, PLT-D33) and where speech is processed are the owner's decisions for each
  jurisdiction in which a real learner will be enrolled, taken under the applicable law of the learner's jurisdiction, with legal review
  before any real learner (`004` FAM-Q3) · owner with legal advice · blocks the text of the processor disclosure (`004` FAM-D11) and any
  real learner. The safe default is the build's: `us` only, never `global`, zero data retention, and every region disclosed by the registry.
- **PLT-Q17** (new 2026-12-03 b): the audio platform's deployment: hosted or self-hosted, its region and retention terms, who pays beyond a
  free tier, and which speech-to-text and text-to-speech providers run behind it (`docs/voice-platform-comparison.md`, section 7; `006`
  VOX-Q17 is the choice itself and this question is what `009` then provisions) · owner · blocks T108, T115 and the registry rows of the
  audio platform and the speech providers. The safe default is no deployment and no row: the learner's audio goes nowhere beyond the voice
  gateway.
- **PLT-Q18** (new 2026-12-03 b): whether the owner's essays may be sent to the model provider, under which terms (zero retention, no training on
  them, a data processing agreement) and through which registry entry: for `003`'s drafting step (a route that carries no learner's data) and as
  retrieved material in the realizer's context (a route that carries a learner's data): the same question as `003` CUR-Q15. The content is the
  owner's, proprietary and private (`docs/socratic-pivot-2026-12-03.md`, decision 7), and a model call is the one place where it would leave the
  repository · owner with `003` · blocks the drafting route and any live realization over essay material (T106). The safe default is no route and
  no entry for drafting and no essay text in any live request: nothing is sent, the tests replay recordings made from synthetic essays, and
  inquiries can still be written by hand and reviewed.
- **PLT-Q19** (new 2026-12-03 b): what a guardian may still see of an account whose learner has come of age, and whether evidence may be carried to
  the adult's new account (`004` FAM-Q16): the band is fixed on an account (`004` FAM-D36), so a learner who turns 18 opens a new account, and the
  two accounts are two learners for PLT-P2; a carry-over, even one the learner consents to, would be a deliberate crossing from one learner to
  another and an owner-approved amendment of PLT-P2 · owner with legal advice, with `004` · blocks nothing built. The safe default is no carry-over
  and no change of the old account's guardian scope: the old account is closed or deleted as `004` says.
- **PLT-Q20** (new 2026-12-03 b): the time zone of the operator's days: the cost export's local days (`CostExport.lines`) and the schedules
  of the operator's own jobs (nightly audits, the cost report). The code has no default zone (T105, 2026-12-03: it defaulted to the withdrawn design's); the proposal is
  the owner's reporting zone, `America/Los_Angeles` (AGENTS.md: times in Pacific time), with the zone still a parameter. A learner's own zone,
  for the times that belong to a learner (a weekly report, a daily limit), is `002`'s and `004`'s and is read in the body of a job, not in its
  schedule (T105) · owner · blocks nothing built. The safe default is that the caller names the zone and the code has no default.
- **PLT-Q21** (new 2026-12-03 b): how a reviewer (the owner or a delegate) authenticates to `003`'s review workflow (`003` CUR-Q16 asks `009` for
  "the platform's identity for the owner and the delegates"): the platform has no identity service for people (the deploy job's identity is for
  deploys, and `004` authenticates guardians), so what it could provide is a reviewer identity from the hosting's own sign-in or from per-reviewer
  credentials in the secret manager · owner with `003` · blocks nothing in the build. The safe default: no identity service is built, the
  reviewer id comes from the operator's configuration, and no agent approves or publishes real content (owner-only).
- **PLT-Q22** (new 2026-12-03 c): whether the owner's acceptance of `psycopg` (LGPL-3.0, 2026-12-03) covers the rest of its family that the
  checkpointer needs, as the constitution's Dependency Rule 4 (2.1.0) already reads it ("the `psycopg` family"): `psycopg-pool`, the same
  project and the same licence and a hard requirement of `langgraph-checkpoint-postgres`, which cannot be installed without it, found by
  resolving the closure (PLT-D38); and `psycopg-binary` (libpq in a wheel), only if T121 finds that the images need it, which is not the
  plan · owner · blocks nothing built (the lock is not committed before the answer, T120). The safe default, which this spec and the
  constitution already follow, is that the list carries `psycopg` and `psycopg-pool` and no wheel, because the checkpointer the owner chose
  cannot run without the pool; if the owner declines, the pool's entry is removed, the checkpointer cannot be installed, and `001`'s turn
  graph returns to its framework-free runner (`001` TUT-D12 of 2026-11-30), which the code still has. **Answered 2026-12-03 d** (relayed by the
  coordinating session; the constitution 2.1.0, Dependency Rule 4, records the owner's acceptance for the `psycopg` family): the family covers
  `psycopg-pool`, the list holds exactly `psycopg` and `psycopg-pool` and no wheel (`psycopg-binary` is in no closure and the pins test refuses
  it), T120 is answered; committing the lock stays the owner's word (AGENTS.md).

## 5. History (newest first)

- **2026-12-06** · PLT-2026-12-06 c the speech stack's dependencies and rows (`006` T110, T111, T037) · no decision changed: the optional group `voice-speech` of `pyproject.toml` holds the speech engines and the LiveKit SDK and is outside `[project] dependencies`, so Dependency Rule 4's walk (`platform/domain/licences.py`) does not read it and the rule is neither weakened nor changed; the licences were read from installed metadata and are recorded in `006`'s plan, with the GPL-3.0 phonemizer and espeak-ng and the LGPL `num2words` as the owner's pending decision; four import contracts keep each engine's package inside its one adapter (`.importlinter`, `tests/architecture/test_speech_import_contracts.py`); the three self-hosted processor entries are data, with no migration and no inserted row.

- **2026-12-06** · PLT-2026-12-06 b the kernel's last clean-up (T112, T150) · `shared/lexicon.py` has no legacy API and no Hangul class (`003` T103), `Interests` is deleted from `shared/learnerdata.py`, the `hangul` records are lowered, `tools/run_mutants.py` takes `--timeout`/`MUTANT_TIMEOUT` (default 1800 s) and reports `TIMEOUT` apart from `BROKEN`, its copy holds `specs`, `tools` and `web`, the route `curriculum.draft` is declared and pinned, an import contract keeps `platform.model_gateway` behind the drafting adapter, and `processor_registry` has the `retention` column (`0005`) · **Not changed**: the registry's rows, the disclosure, the order switches.
- **2026-12-06** · PLT-2026-12-06 the mechanical rename (T103) · the owner's approval of the rename `child_*` to `learner_*` (`004` T136, `005` T107, `010` T060) · `LearnerId`, `LearnerScope.learner_id`, `Route.learner_data`, `shared.learnerdata` and the setting `app.learner_id` are the names in the code, the SQL columns and policies were edited in place (no database exists outside the tests), the lint reads `SCOPE_COLUMNS`; the route hash bytes (`learner_data` sorts after `inference_geo`) and the recorded Anthropic requests were recomputed; the curated patches of `PLT-P1` and `PLT-P2` were re-made where they stopped applying; no invariant is weakened · implemented
- **2026-12-03** · PLT-2026-12-03 e the redefinition built (T100 to T106, T109 to T114, T116; not T103, T107, T108, T115) · **Built** (code and tests
  under the owner's authorisation of the wave): the canaries and the evidence of PLT-P1 re-made for English, other scripts, the symbols of logic and
  the owner's essays; the evidence of PLT-P2 re-made for the adult's and the minor's scopes, with a second account in a browser and the guard on
  the web client's storage; the registry of attribute keys (`inquiry_id`, `scaffold_level`; no key for a language; 60 wire keys); the cost export
  with **no default zone** (the caller names it: PLT-Q20 stays the owner's) and the audio platform's charges entered under `infrastructure`
  (PLT-Q12); the model gateway's purposes as `004` publishes them; the jobs' local times read in a job's body, shown over six zones and the
  daylight-saving changes; the importer's guards (PLT-D35); the gate's golden-skip failure and the page-and-build check (T111); the English-only
  ratchet, a step `hangul` with its records as measured (PLT-D37, T113: 3,110 characters, 933 at the end of the work; the platform's directories strict); the kernel's learner-data types as
  `004` uses them and a test that holds every subclass to S2 (T112, in part); the composition table with every job the specs schedule and the
  portal's two sets of pages (T110) · **Decided** (nothing weakened): the contact type of the kernel stays one for a guardian's and an adult
  learner's own address (as `004` builds it); the ratchet's strict list lives in its own table · **Open** (T103, the rename, was done on 2026-12-06): T107 (the owner's), T108 and T115 (PLT-Q17), (the kernel's lexicon and `Interests` were done on 2026-12-06: T112, T150); the figures are in `plan.md`, As built, 2026-12-03 e.
- **2026-12-03** · PLT-2026-12-03 d the platform's side of LangGraph built (T120 to T133) · **Built** (code, tests and the lock; `001`'s
  checkpointer adapter, node wrapper and graph are not): the exact pins (`langgraph` 1.2.25, `langgraph-checkpoint-postgres` 3.2.1, `psycopg`
  3.3.9, `psycopg-pool` 3.3.3) and `uv.lock`; the licence gate's named list (two entries) with a test for each way it could widen; the nine
  import contracts; the schema `tutoring_cp` with its migration, the lint's thread-schema rule and the sweep of `bytea` columns; the scoped
  connection and the lease; the production checks re-read against the installed libraries; the deletion manifest's key and the purge target;
  the evidence of PLT-P2 S6 and A12 (a property over the real library, integration tests, and FAM-P1 S1 against `004`'s real gate) and of
  PLT-P1 A11 (a real `StateGraph`) · **Decided** (within PLT-D40, nothing weakened): the lease is one transaction around each library
  operation with `set_config(..., true)` as its first statement, and not a connection dedicated to the learner (the choice that A12 left
  open, proven in T126); FAM-P1 S1 holds for the checkpoint rows if, and only if, the lease is taken inside the block of
  `AudioGate.transaction()`; `PLT-P2/mu-5` to `mu-11` were added for the lease and the migration, and `mu-1` and `mu-4` were not re-made ·
  **Answered**: PLT-Q22 (the constitution's reading of the owner's decision covers `psycopg-pool`; T120) · **Open**: T130 and T132, and `001`'s
  adapter, node wrapper and graph; the cross-context harness did not import while `progress` was refactored; the mutant runner's baseline
  needs three modules left out (`plan.md`, As built, 2026-12-03 d).
- **2026-12-03** · PLT-2026-12-03 c LangGraph and its PostgreSQL checkpointer · the owner's decision of 2026-12-03, in the owner's words "I
  want LangGraph" (relayed by the coordinating session; `001` TUT-2026-12-03 c, TUT-D39): LangGraph is the turn graph's runtime with its
  PostgreSQL checkpointer (`langgraph-checkpoint-postgres`), accepting that the checkpointer's dependency `psycopg` is LGPL-3.0 for a
  server-side service that is not distributed, any distribution needing legal review first · **Added**: PLT-D38 (a named exception to the
  licence gate: `[[tool.socratic_ai_tutor.gate.licence_exceptions]]`, each entry with the distribution, the exact licence text, the parent,
  the decision, the reason and the review condition; two entries, `psycopg` and `psycopg-pool`; the test fails an unlisted, changed, stale
  or incomplete entry and any GPL or AGPL licence), PLT-D39 (the checkpoint schema `tutoring_cp`: the library's tables made by `tutoring`'s
  migrations at the locked version plus a learner column defaulted from the scope, forced row-level security, the purge role's policies and
  the grants; the thread id is the session id; the library's `setup()` is never called; the catalog-equivalence test; the lint's
  thread-schema rule; the sweep reads `bytea`; the deletion manifest lists the schema; the choice that `001` T163 left open is made: a
  learner column, not a policy over the session index), PLT-D40 (exact pins, narrow imports, the lease with the platform's scoped connection
  and the gate token, telemetry of node labels and counts only), FR-PLT-23 to FR-PLT-25, SC-PLT-12 and SC-PLT-13, PLT-Q22, the edge cases of
  section 3 and the tasks T120 to T133; PLT-D17 amended (the thread-schema rule), FR-PLT-4, 6, 9 and 11 amended · **Re-read** (ids, the
  existing S-parts and the eight curated mutants kept): PLT-P1 (S4 names LangGraph's and LangChain's tracing, callbacks and logs; A11:
  LangGraph runs as a runtime of our nodes and telemetry never reads the graph's state; a proof case for a graph step) and PLT-P2 (**S6**
  and **A12**: the checkpoint tables are learner data under every rule above, the checkpointer is used only inside a lease, a scoped
  connection never serves another learner and a statement outside a lease sees and writes nothing; a second counterexample, a proof case and
  the evidence; `PLT-P2/mu-1` and `mu-4` reworded to name the checkpoint tables) · **Found by resolving the closure and reading the code**
  (the metadata from PyPI and the library's published wheel on 2026-12-03, nothing installed or run): `langgraph` and
  `langgraph-checkpoint-postgres` bring 41 distributions, of which only `psycopg` and `psycopg-pool` (both `LGPL-3.0-only`) fail the gate's
  own patterns; the owner's words name `psycopg`, so PLT-Q22 asks about the pool; the library's `MIGRATIONS` are ten, three of them `CREATE
  INDEX CONCURRENTLY`, it tests the connection it is given with `isinstance`, its own connections are autocommit and its writes run as
  pipelines, and a text search of a checkpoint row cannot see its MessagePack blobs, which is why PLT-D39 and PLT-D40 say what they say; the
  in-house cursor's `PgCheckpoints` writes in the learner's scope without a gate token (read, not run), which FAM-P1 S1 asks of every
  learner-data write and which the checkpointer's lease closes · **Not changed**: any code, test, fixture, lock file or mutant patch;
  `pyproject.toml` still says that `psycopg` is excluded and `001` still holds the framework-free runner, until T121 and the code wave of
  `001` · proposed (specs only)
- **2026-12-03** · PLT-2026-12-03 b the redefinition: the platform of the Socratic AI Tutor · the owner's instructions of 2026-12-03
  (`docs/socratic-pivot-2026-12-03.md`; `docs/socratic-redefinition-brief.md`, the design source of this wave): the product is redefined as a
  one-on-one Socratic AI tutor for older learners (teenagers and adults) in English, on the owner's own essays; the five-year-old, Korean-first
  vocabulary design is **withdrawn**; the partner is removed; no third-party teaching content; the Azure speech adapter is dropped and the audio
  platform is an open decision (`docs/voice-platform-comparison.md`); the vision partner stays gated and benchmark-only and the camera gate stays
  closed · **Re-read, ids and curated-mutant counts kept**: PLT-P1 (the statement now also names the owner's essays and every other free text
  whoever wrote it, an account's contact and any script; S4 names an audio platform's and an agent framework's own observability as
  payload-capturing integrations and A8 bounds what the invariant says about a vendor's side; the mutants `mu-1` to `mu-4` as they were) and
  PLT-P2 (adult learners have their own scope and no household, and `004` keeps adult and minor accounts apart; a household is a guardian and the minors linked to them and never a unit of
  isolation; a guardian who is also an adult learner has two scopes; S5 covers the learner's own views; A9 and A10 are new; the CTI is a cache
  keyed by browser or device; the mutants `mu-1` to `mu-4` kept and reworded "to be re-made with the code (2026-12-03)"); the evidence plans
  (canaries in English, accented Latin, Greek and the symbols of logic and mathematics, another script and the owner's essay passages; a world of
  two adult accounts on one browser, a household with two minors and a guardian who is also a learner) are the tasks T100 and T101 ·
  **Withdrawn**: hosting in Korea and the narrowing to AWS or Google Cloud in Seoul (PLT-D10, PLT-Q1's narrowing), the US-pinned inference with a
  Korean-region fallback for the Korean pilot (PLT-D11, PLT-Q4's answers), the Korean consent and language wording, Korea's default time zone, the
  Korean canaries and the Hangul wording of the telemetry shape rule; PLT-D10 and PLT-D11 stay as withdrawn rows and are replaced by **PLT-D32**
  (hosting is the owner's decision) and **PLT-D33** (the build's one inference geography is `us`; residency per jurisdiction is the owner's,
  PLT-Q16) · **Added**: PLT-D34 (the audio platform is infrastructure; the platform has no room or transport port, because there is one
  learner and one connection; the WebSocket baseline and an audio-platform adapter are `006`'s), PLT-D35 (the knowledge-base importer is a
  command over `content/kb/`, never a served process; the drafting route only if the owner allows it), PLT-D36 (scopes for adult and minor
  learners), PLT-D37 (the English-only ratchet), FR-PLT-20 to FR-PLT-22, SC-PLT-10 and SC-PLT-11, PLT-Q16 to PLT-Q21 (the numbers 13 to 15 of
  the group program are not reused), the edge cases of section 3 and the tasks T100 to T116; PLT-D12, D15, D19, D21, D22 and D25 amended in
  words (learner, any script, the learner's disclosure, the gate's web and golden steps, the zone), FR-PLT-2, 4 to 8 and 11 to 14 likewise ·
  **Reconciled with the code** (read on 2026-12-03 b; the gate, workflow and composition tests were run, 109 passed): the change gate already
  runs the web client (`tsc`, vitest, the licence walk, the build, the browser tests), plays golden T0 and T1 on the adapters of `GOLDEN_ENV`
  and holds the strict lists, and the composition table and its completeness test exist, so T043, T091, T094, T096 and T098 are done;
  `tools/gate.py --only ruff,mypy` fails on ruff (383 findings, 11 over the records, 10 of them in strict paths; T092 carries the list) and
  passes mypy within its records · **Not changed**: any code, test, fixture or mutant patch; the code identifiers `child_*` (`ChildId`,
  `child_id`, `app.child_id`, the module `shared.childdata`, `Route.child_data`) stay in the code and are renamed `learner_*` in a later
  mechanical change (T103; done 2026-12-06), so this spec says "learner" in prose and keeps the code names where it names code · proposed (specs only)
- **2026-12-03** · PLT-2026-12-03 the group program REMOVED · the owner's scope change of 2026-12-03 (`docs/socratic-pivot-2026-12-03.md`: one-on-one tutoring only; the classroom program is withdrawn; the former partner and every reference to it removed) · **Removed**: the room transport port, its fake, its latency harness and budget (`domain/room_transport.py`, `application/room.py`, `adapters/fake_room.py`, `room_harness.py`, `contracts/room.py`), the class timers (`domain/class_timers.py`, `application/class_timers.py`, the in-memory and PostgreSQL stores, the migration `0005_platform_class_timers.sql`, the jobs `class.timer_sweep`, `class.orphan_sweep`, `class.ledger_close`, `class.audit`), the teacher console hosting (`domain/console.py`, `application/console.py`, `adapters/http_console*.py`, `fake_console.py`, `contracts/console.py`, the `static_dir` of `create_console_app`), the group prompt and the class-scoped cache and value (`domain/class_prompt.py`, the class parts of `scoped.py`, `ClassScopedValue`, `ClassScopedCache`, `ClassRows`, `ClassPromptContext`), the class-table rule of `rls.py` and the class setting of `pg_catalog.py`, the route purpose `class-model`, the `room.*`, `class.*` and `console.*` entries of the telemetry registry and the attributes `class_id`, `room_id` and `timer_id`, the contracts `room-transport.md` and `teacher-console.md`, FR-PLT-16 to FR-PLT-19, SC-PLT-8 and SC-PLT-9, PLT-Q13 to PLT-Q15, PLT-D27 to PLT-D31 (withdrawn, rows kept) and the tasks T060 to T070 with the group convergence tasks. **PLT-P2** returns to its statement of 2026-11-30 (S1 to S5, three curated mutants `mu-1` to `mu-4` as then; `mu-5` to `mu-7`, the group world, `test_group_isolation` and `test_class_isolation_pg` deleted); nothing else is weakened. **Kept**: the gate improvements, the strict lists, the composition root without the console and the class jobs (`src/socratic_ai_tutor/composition`, T094), the `sync_tree` fix, the golden-harness environment in CI, the purge work, `tsc` and `vitest` in the gate, and the import-cycle fix of `application/jobs.py` found while building the class jobs · done
- **2026-11-30** · PLT-2026-11-30 c the cost export and the scheduled jobs · the coordinating session's message (2026-11-30: the composition needs of the
  other contexts, what they expect of the platform) · **Found by reading what the contexts wait for**: `002` T037, `003` T091, `004` T090 and `008`
  T043 wait for "the platform's scheduler", which did not exist; `008` T042 for `CostExports`, of which the platform had a ledger in memory and no
  export; `004` T048 asks for roles of the relay and of the audits. **Built** (PLT-D25, PLT-D26, FR-PLT-13 and FR-PLT-15; T052, T090): the usage
  ledger hands its counts over by the hour, the recorder stores them and the export reads them as cost lines in micro-dollars with the invoices'
  figures beside them; scheduled jobs run once per slot across processes with retries, timeouts, takeover of a dead run and an operator's command.
  Tested in memory and on PostgreSQL against each other (a differential of 250 steps for four seeds on the jobs, one of three seeds on the usage),
  as the application's role, and through both commands. **Defects found while writing them, none weakening an invariant**: the ledger was a
  read-modify-write of a dict with no lock, which loses a count when two threads reply at once (a lock makes the counting and the hand-over whole, and a
  test with threads that trade places every microsecond holds it); a model name the provider returns that is no code name, or a processor named with
  a line break, would have refused every later flush and so stopped the costs for good: such names are tidied or filed as `unknown` and a call is
  never refused for its name; the relay's code of a failure moved to `domain/outbox.py` (`failure_code`) because the scheduler uses it too, no
  behaviour changed. **Open**: the audits' role (PLT-Q11, T051), who enters the invoices (PLT-Q12), the composition root (T053) and a shared
  synchronous unit of work (T054) · proposed
- **2026-11-30** · PLT-2026-11-30 b the platform's grants and the `deep` profile · the coordinating session's messages (2026-11-30: finish `009` and what the other
  contexts expect of it; `deep` registered) · **Defect found by connecting as the application's role, none weakening an invariant**: 0001 created the
  relay's tables and the registry and granted nothing, so that a relay, the dead-letter command and the registry's loader that run as any role
  but the owner failed with `permission denied`; every other test of the platform connects as the schema owner, which needs no grant. PLT-D24 and
  `0002_platform_grants.sql` grant the application's role the least the code needs and nothing to any other role; `outbox_grants(schema)` is the
  same for a context's outbox (`004`'s real migration is the check); `tests/integration/platform/test_platform_grants.py` runs the work as the role
  and shows what it still cannot do. The four tests that assumed one platform migration take the number from the files. FAM-Q8's first half
  is answered (no relay role) and its second half is PLT-Q11. **`deep`** (T048): registered by the coordinator in `tests/conftest.py`; the gate's check
  of a named profile is generic, so `--profile deep` and the nightly start, and its test reads the real file. **Mutation**: the seven survivors that
  a test could tell apart are killed by tests (see `plan.md`); the others are equivalent by construction · proposed
- **2026-11-30** · PLT-2026-11-30 no exemption left, a destructive gap closed and the evidence of the mutation run · the coordinating session's
  messages (2026-11-30: drop the known-gap list and the role-exemption list; lower the gate's records) · **Exemptions**: `004-family`'s migration
  locks its ten tables and `family.households`, and `005-safety`'s migration no longer creates the roles, so the migrator applies every context's
  real migrations (evaluation, family, outcomes, platform, progress, safety) with no exemption and no refusal, and the only notices left are the
  four `setting-bypass` ones of `008-outcomes` (PLT-Q9): `KNOWN_GAPS` is empty (the name stays for a test of `004`), `ROLE_DDL_GAPS` and the
  `role_gaps` argument are deleted (T045, T046; PLT-D16, PLT-D17 amended). **Isolation test**: the cross-learner roles are tested on a table of the
  test's own (the lint lets its policies in; the notifier reads, the purge deletes, neither writes, a cross-learner role with no policy sees nothing),
  not on `family`'s grants, which are `004`'s to narrow. **Defect found by writing the expectation from the intent, none weakening an invariant**:
  a `TRUNCATE` run by `EXECUTE` inside a `DO` block was not named destructive, because the pattern knew a statement only after `;`, `BEGIN`, `THEN`,
  `ELSE` and `LOOP`: `EXECUTE` is there too now (a tightening: a migration the lint refuses is refused). **Evidence**: the first mutation run of
  the build measured the platform's domain at 84.7 % and the shared kernel at 77.1 %, under the 90 % of the constitution; the survivors were error
  messages nobody pinned, the exact bytes of the forms the platform fixes (the collector's configuration, a route's hash, a request's hash, the
  request on the wire, the outbox table), the edges of limits, and the lexical rules of the migration reader. Tests pin them now
  (`test_golden_forms`, `test_guards_pinned`, `test_telemetry_pinned`, `test_sql_lexing`, `test_small_pins`, `test_application_pins`,
  `tests/unit/shared/test_kernel_pinned`); redundant arguments that made equivalent mutants went (a sort key on unique keys, a sort in a hash that
  sorts again, `encode("utf-8")` for `encode()`, a timeout comparison implied by the next one, a helper that built a constant); the gate's lint
  records were lowered to what is measured (never raised). The curated mutants of PLT-P1 `mu-1` and PLT-P2 `mu-2` to `mu-4` were regenerated with
  `tools/make_mutant.py` after the edits to their files and are killed by their own tests · proposed
- **2026-11-29** · PLT-2026-11-29 b the dead letters, the gate's mutation targets, the workflows' guards and the checks against the published
  documents · the coordinating session's assignment (2026-11-29: finish `009-platform` after the cancelled session) · **Built**: the operator's
  command for the relay's dead letters (T044, PLT-D23: `application/deadletters.py`, `adapters/pg_deadletters.py`, `adapters/outbox_admin.py`, unit
  tests over the relay's store in memory and the same scenarios on PostgreSQL, one differential between the two). **Gate and workflows**
  (PLT-D22 amended): mutation is measured per package whose own code or tests changed, the shared kernel included, one run each (a change to
  the tools or `pyproject.toml` named every context and so asked a 180-minute job for hours of work it cannot move); a skip for a server that
  would not start (`initdb failed`, `pg_ctl start failed`) now fails the tests step like a missing server; both mutation jobs install PostgreSQL 16;
  `uv lock --check` runs before the install; a push to `main` is never cancelled by the next one; a release check with an unsigned verdict accepted
  fails unless the repository's owner started it; the three files validate against the GitHub workflow schema (check-jsonschema 0.40.0) and
  pass `actionlint` 1.7.12 (both run in a throwaway environment, not dependencies of the repository). **Checked against the published
  documents, no code changed**: the Messages API request and answer of `domain/wire.py` against the Claude API reference of 2026-11-29 (model
  ids, `anthropic-version: 2026-10-21`, `x-api-key`, `inference_geo` top level and `usage.inference_geo`, `output_config.effort` and `.format`,
  `fallbacks: "default"` with `server-side-fallback-2026-07-01`, no sampling parameter, no prefill, no thread, no `thinking` on Opus 5.5, the error
  types and statuses, the prices and the 1.1 factor of `inference_geo: "us"`); the collector's processors (`redaction`: `allow_all_keys`,
  `allowed_keys`, `summary: silent`; `transform`: structured `log_statements` with `context: log`; OTTL `set`, `IsString`, `IsMatch`; `memory_limiter`) against
  their package documentation at pkg.go.dev. **Gaps found, none weakening an invariant**: (1) the documentation of the redaction processor
  names span, log and datapoint attributes: span events, links, resource and scope attributes are not named, so the collector's second line
  is not shown to cover them (A7, `invariants.md`); (2) on Opus 5.5 thinking counts toward `max_tokens` and effort defaults to `medium`, so a
  route's `max_tokens` needs headroom and its effort should be set (`domain/routes.py` says so); (3) a 429 that is a spend cap is not retryable
  and the gateway reports every 429 as `RATE_LIMITED` (the caller's turn budget bounds the retries); (4) the real collector could not be
  fetched (`github.com` release downloads are refused by the session's egress policy), so T013b and T020b stay open. Open question PLT-Q10 ·
  proposed
- **2026-11-29** · PLT-2026-11-29 the evidence, the gate and the defects the evidence found · the coordinating session's assignment
  (2026-11-28: build `009-platform`) · PLT-P1 and PLT-P2: property suites (`pt-init`, `pt-step`, `pt-trace`), eight curated mutants all
  killed, integration tests on a real PostgreSQL as a role that does not bypass row-level security; `tools/gate.py` and the three workflows
  (PLT-D22); the lint's policy shapes and the roles bootstrap (PLT-D16, PLT-D17). **Defects found and amended, none weakening an invariant**:
  (1) the lint counted a policy `USING (true)` as protection: it is refused now (PLT-D17); (2) the destructive-statement check refused
  `008-outcomes` 0001 for the word `TRUNCATE` in `BEFORE TRUNCATE ON` (a trigger that forbids it) and for `DELETE FROM` in a stored
  function: only what applying the migration runs counts now (a `DO` block still does); (3) FR-PLT-5 named the Anthropic SDK: the gateway uses
  the Messages API over `httpx` (PLT-D21); (4) FR-PLT-3 named `mutation_gate.py` and `curated_mutants.py`: the tools are
  `run_mutmut.py` and `run_mutants.py`, not duplicated; (5) the code tree of `plan.md` and the task paths named packages
  (`platform/telemetry`, `outbox`, `db`, `scope`, `processors`) that the layers contract does not allow beside the layers (PLT-D18);
  (6) the `Evidence` of PLT-P1 asks for an audit through a real collector container, which cannot run in the development sandbox: it is
  recorded as not built and stays a task, the evidence line says what exists. Assumptions A4 to A6 and the as-built reading of PLT-P1 S1 and S2
  are in `invariants.md`; open questions PLT-Q5 to PLT-Q9 · proposed
- **2026-11-28** · PLT-2026-11-28 the platform's first build · the coordinating session's assignment (2026-11-28) · the shared kernel
  checked and completed (typing and lint, no change of behaviour); telemetry, the migrator with the row-level-security lint, the
  outbox relay, the model gateway with record and replay, the processor registry and the scope helpers under
  `src/socratic_ai_tutor/platform/` (PLT-D18 to PLT-D21); no deploy, no environment, no secret · proposed
- **2026-11-27** · PLT-2026-11-27 c the owner's decisions · owner's decision (2026-11-27): "accept your recommendations"
  (the recommendations for section 8 of `docs/mvp-proposal.md`) · inference geography decided: US-pinned on the Claude API
  under zero data retention, a Korean-region platform if counsel rejects it, never `global` (PLT-D11 amended, PLT-Q4);
  hosting narrowed to AWS or Google Cloud in Seoul (PLT-D10 amended, PLT-Q1) · proposed (no code)
- **2026-11-27** · PLT-2026-11-27 b the owner's strategy analysis · owner request (2026-11-27): "improve ALL your SpecKit
  artifacts and analysis accordingly", with Korea first, partner adapters "accessed through stable internal interfaces",
  "never expose one student's private information to another" and sustainable operating costs · hosting in Korea
  (PLT-D10 amended), inference geography (PLT-D11), learner isolation with new PLT-P2 and its proof and evidence
  (PLT-D12), the processor registry (PLT-D13), cost per learner-month (PLT-D14), partner adapter conventions (PLT-D15);
  PLT-P1 extended to frames, observations and Korean text; relation to `010-vision` · proposed
- **2026-11-27** · PLT-2026-11-27 context created · owner request (2026-11-27), as for `001-tutoring` ("observability",
  "each aggregate invariant and process invariant has inductive strengthened proof or property and mutation test suite") ·
  Spec Kit v1.4.5 installed with the Claude integration and bash scripts; constitution 1.0.0 and templates written;
  `tools/check_invariants.py` (artifact mode) written and passing; PLT-P1 with its proof and evidence; decisions PLT-D1 to
  PLT-D10 · proposed
