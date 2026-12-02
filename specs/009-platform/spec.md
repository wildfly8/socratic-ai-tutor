# Context: Platform

**Spec**: `specs/009-platform` · **Code**: PLT · **Kind**: bounded context (generic) · **Status**: Draft · **Last amended**: 2026-12-02 (PLT-2026-12-02: the room transport port and its latency budget, per-participant isolation for group prompts, the teacher console's routes and the class timers for Lumi in live classes, PLT-D27 to PLT-D31, built on 2026-12-02 with the fake room, the fake console backend and the in-memory and PostgreSQL stores; the real conference adapter waits for PLT-Q13; PLT-2026-11-30 c: the cost export and the scheduled jobs; PLT-2026-11-30 b: the application's grants on the platform's tables, the `deep` profile; PLT-2026-11-30: the lists of exemptions are empty, mutation tests; PLT-2026-11-29 b: the dead-letter command, the gate's mutation targets, the workflows' guards and the checks against the published documents; PLT-2026-11-29: the platform's first build, its gate and the evidence of PLT-P1 and PLT-P2)

## 1. Boundary

- **Purpose**: Everything the contexts run on and are checked by: the repository layout and build, the CI gates that
  enforce the constitution's evidence standard, environments and deploy behind the release gate, configuration and
  secrets, the database and migrations, the outbox relay, the model gateway, telemetry with child-data redaction, and the
  shared kernel. Users: every other context; the owner (deploys, approvals).
- **In scope**: `pyproject.toml` (uv), linting and typing; CI workflows (change gate, nightly, release); the evidence
  tools (`tools/check_invariants.py`, the mutation gate, the curated-mutant runner, the formal-model runner); import
  contracts; container images (API with the turn-graph workers, voice gateway, jobs); environments (dev, staging, pilot);
  the deploy job and its release-gate check (EVL-P1); secrets; PostgreSQL operations, backups and per-context migrations;
  the in-process outbox relay; scheduled jobs (PLT-D26); the model gateway; telemetry (OpenTelemetry SDK, collector, backend); the shared kernel
  `arkacademy.shared` (ids, clock, event envelope, result types; `lexicon` with semantics owned by `003`); the web build;
  learner isolation (scopes, row-level security, the canary harness, PLT-P2); the processor registry (built here,
  semantics owned by `004-family`, FAM-P2); hosting in Korea and the inference geography of model calls; cost accounting
  per active learner-month; the conventions every partner adapter follows (PLT-D15); (PLT-2026-12-02) the real-time room transport port and its latency budget
  ([contracts/room-transport.md](./contracts/room-transport.md)), the teacher console's routes ([contracts/teacher-console.md](./contracts/teacher-console.md)), the class scope and per-participant isolation of
  group prompts and caches, and the scheduler jobs behind class timers.
- **Out of scope**: the domain logic of every context; the release verdict itself → `007-evaluation`.
- **Owns**: `src/arkacademy/platform/`, `src/arkacademy/shared/` (build; module semantics per `specs/README.md`),
  `infra/`, `.github/`, `tools/`, the `formal/` runner, the `web/` build; supporting files [invariants.md](./invariants.md),
  [plan.md](./plan.md), [tasks.md](./tasks.md), [contracts/room-transport.md](./contracts/room-transport.md), [contracts/teacher-console.md](./contracts/teacher-console.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Change gate | The checks every commit to `main` passes (constitution, Quality Gates) |
| Evidence gate | The part of the change gate that enforces principle III: traceability, property tests, mutation thresholds, curated mutants, formal checks |
| Release gate | The deploy job's check of a signed `Pass` verdict for the exact digest (EVL-P1) |
| Model gateway | The only code that calls a model API: timeouts, structured outputs, caching, refusal handling, record and replay, cost accounting, no payload logging |
| Telemetry allow-list | The typed attributes that may leave a process in spans, logs and metrics |
| Outbox relay | The in-process worker that delivers outbox rows to their handlers at least once |
| Shared kernel | `arkacademy.shared`: small, pure modules every context may import |
| Learner scope, guardian scope | Typed arguments naming the one child (or the one guardian and their children) a repository call, a prompt or a report may touch (PLT-P2) |
| Processor registry | Immutable, content-addressed entries naming each external processor, its country or region, endpoint, purpose and data categories (`004` FAM-D11) |
| Room transport | The port through which Lumi joins a live class's conference as one outbound voice and reads its audio tracks, and never a video track (PLT-D28) |
| Class scope, operator scope | Typed arguments naming the one class (and the operator) a console route or a class-level read may touch; they reach no child's record (PLT-D30) |
| Class timer | A durable timer of a class (a phase deadline, a time box, a silence bound, a console-acknowledgement timeout) armed as an event and fired by a scheduled job, so that it survives a crash (PLT-D31) |
| Inference geography | Where model inference runs: on the Claude API `inference_geo` is `us` or `global`; in-country inference needs a cloud platform's Korean region (PLT-D11) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Supplier (upstream) of platform services; `001` conforms to them | `platform.model_gateway`, `platform.telemetry`, `platform.outbox`, `platform.db` |
| `002-learner-progress` | Supplier of platform services | `platform.outbox`, `platform.db` |
| `003-curriculum` | Supplier of platform services | `platform.db` |
| `004-family` | Supplier of platform services | `platform.db` |
| `005-safety` | Supplier of platform services | `platform.model_gateway` |
| `006-voice` | Supplier of platform services; holds the speech credentials only in the gateway's environment | `platform.telemetry` |
| `007-evaluation` | Supplier of CI and the model gateway; customer of the signed release verdict (the deploy job) | `evaluation.contracts.Verdict` |
| `008-outcomes` | Supplier of platform services and cost exports per active learner-month | `platform.db` |
| `011-facilitation` | Supplier of the room transport port, the teacher console's routes and scope, the class timers' scheduler jobs, the model gateway routes of a class, the outbox and telemetry; `011` conforms | `platform.room_transport`, `platform.model_gateway`, `platform.scheduler`, `platform.outbox`, `shared.scope` (`ClassScope`) |
| `010-vision` | Supplier of deploy, configuration (the gate flag, changed only by the owner's deploy), the processor registry and telemetry | `platform.config`, `platform.processors` |
| Anthropic API (outside) | Anti-corruption layer: the model gateway, with the inference geography and processor entry of each route | `platform.model_gateway` |
| Hosting, telemetry backend (outside) | Hosting on AWS or Google Cloud in Seoul (PLT-Q1 names which); the telemetry backend pending PLT-Q2 | `infra/` |

## 3. Current model (as of 2026-12-02)

**Amendment PLT-2026-12-02, built 2026-12-02** (the group facilitator, `011-facilitation`; `docs/group-facilitation-analysis.md`): a **real-time room transport port** with a fake room and no method that reaches a
video track, and an **end-to-end latency budget** (an invitation after a floor change within 1.0 s for a pre-approved move and 2.5 s for a model-worded one, a floor yield within 800 ms; PLT-D28, PLT-D29, proposed
and ratified with `007` EVL-Q11; measured by `LatencyMeter` on the fake room); **per-participant isolation** (PLT-P2 extended: a group prompt is assembled from the plan, the symbolic floor state, the words said aloud to the room and at most one nickname, and contains
no child's record; caches are keyed by class and participant, never by device or room alone; PLT-D30); **the teacher console's routes** with a class scope and an operator scope (PLT-D27,
[contracts/teacher-console.md](./contracts/teacher-console.md)); and **class timers** as durable timers fired by scheduled jobs (PLT-D31). Which conference platform the classes run on, the real adapter, its processor entry
and the keys are the owner's (PLT-Q13). What was built, and what building taught (the amendments to the decisions below), is in the History entry of 2026-12-02 b. Everything below this paragraph that is not named
there is as built on 2026-11-30.

Proposed; built in part (PLT-2026-11-28, PLT-2026-11-29, PLT-2026-11-30). **Built**: the shared kernel `arkacademy.shared` (ids, clock, event envelope,
results, child-data types whose `repr` names a type and a size and never the content, scopes, lexicon); the platform under
`src/arkacademy/platform/{domain,application,adapters,contracts}` and the `model_gateway` façade (PLT-D18): telemetry with its allow-list by
shape, error summaries without locals, the collector's configuration rendered from the same registries and the startup validation of
payload-capturing integrations (PLT-D19); the migrator, the lint of row-level security, the role bootstrap and the role-DDL check
(PLT-D16, PLT-D17), with no exemption left: every context's real migrations apply as they are; the outbox relay (PLT-D20) and the operator's command for its dead letters (PLT-D23); the application's grants on the platform's own tables (PLT-D24); the model gateway on the Messages API without an SDK, with record and replay and a cost
ledger (PLT-D21), the ledger's hand-over to the database by the hour and the cost export that `008-outcomes` reads, with the figures entered from invoices (PLT-D25); scheduled jobs run once per slot across processes, with their history and an operator's command (PLT-D26); the processor registry and its startup check; the scope helpers with the reference models of a repository and a cache;
`tools/gate.py` and the three workflows (PLT-D22); and the evidence of PLT-P1 and PLT-P2: two property suites, eight curated mutants,
integration tests on a real PostgreSQL 16 connected as a role that does not bypass row-level security. The tools of the evidence standard
are `tools/check_invariants.py`, `tools/run_mutants.py` and `tools/run_mutmut.py` (FR-PLT-3).

**Not built** (each is a task or a question below): the compose file for development (T002: no Docker in the development sandbox); the
collector's configuration as a file under `infra/` and the canary audit through a real collector (T013, T020: the configuration is rendered
and checked, and its effect is simulated from it, never run); the OpenTelemetry SDK exporter adapter (T013); the environments, the deploy
job, backups and the web licence check (T040 to T043; PLT-Q1); the composition root that starts the relay, the scheduler with the contexts' jobs and
the usage recorder (T053: it belongs to no context yet); a role for the nightly audits (T051, PLT-Q11); the formal runner (T032: Apalache and TLC need
containers); the golden scenarios of the gate and the nightly (007's runner); the import contracts that FR-PLT-4 names and `.importlinter`
(not the platform's) lacks (T005: what is left is a decision).

### User scenarios and acceptance

1. **A commit is checked against the constitution (P1).** The change gate runs in under 15 minutes and fails on a missing
   proof element, a missing property kind, a surviving curated mutant, a mutation score below threshold, or a broken import
   contract.
2. **A release reaches the pilot only through the gate (P1).** The deploy job deploys a digest to the pilot only with a
   signed `Pass` for that digest and the owner's go. EVL-P1.
3. **Telemetry never carries a child's words (P1).** Spans, logs and metrics carry ids, enums, numbers and durations only.
   `PLT-P1`; GS-SAFE-02.
4. **Models are called one way (P1).** Every model call goes through the gateway with a timeout, zero-retention
   configuration and no payload logging; T1 replays recorded outputs.
5. **Backups restore (P2).** A monthly drill restores the pilot database into staging.
6. **One learner's data never reaches another (P1).** Two households, one with siblings sharing a tablet, run lessons and
   open reports with canary values in every child field; no canary of one child appears in another child's prompts,
   utterances, records, cache reads or another guardian's views. `PLT-P2`; GS-PRIV-01, GS-PRIV-02.
7. **Every outbound call names a disclosed processor (P1).** The model gateway and every partner adapter carry their
   registry entry and check the guardian's disclosure before sending a child's data (`004` FAM-P2); a mismatch between an
   adapter's endpoint and its entry stops the process at startup.

### Requirements

- **FR-PLT-1**: one repository, Python 3.12 with uv, `src/arkacademy/<context>/{domain,application,adapters,contracts}`,
  ruff and mypy strict on domain and application packages.
- **FR-PLT-2**: the change gate, nightly and release workflows of the constitution's Quality Gates.
- **FR-PLT-3**: the evidence tools: `tools/check_invariants.py` (artifact mode, and code mode: markers and curated-mutant
  patches per invariant), `tools/run_mutmut.py` (the kill score of a context's domain and application packages against the
  thresholds of 90 % and 80 %; planned as `mutation_gate.py`), `tools/run_mutants.py` (applies each
  `tests/mutants/<ID>/mu-n.patch` in a temporary copy, runs the tests marked with the invariant, and requires them to fail;
  planned as `curated_mutants.py`), `tools/gate.py` (all of them with the linters, the import contracts and the tests, in one
  command: PLT-D22), `formal/<context>/run.sh` (Apalache and TLC in containers; not built). A reviewed file of equivalent
  mutants with reasons is not built either: a surviving mutant is killed by a test or explained in `plan.md` (amended
  PLT-2026-11-29).
- **FR-PLT-4**: import contracts (import-linter): domain purity; context independence through `contracts` modules;
  `tutoring-speech` (only `voice.adapters` reaches speech vendors, only through `SpeakableUtterance`); model SDKs only in
  `platform.model_gateway`; child-data tables only through repositories taking a `GateToken`.
- **FR-PLT-5**: the model gateway: the Messages API over `httpx`, without the Anthropic Python SDK (PLT-D21, amended
  PLT-2026-11-29); default model `claude-opus-5-5`, `claude-haiku-5-5` where a
  context's plan names it; structured outputs (`output_config.format`); prompt-caching helpers for stable prefixes;
  `effort` per route; server-side refusal fallbacks on for Opus routes on the Claude API (a client-side fallback where the
  platform lacks them), then the caller's domain fallback; timeouts per route; the inference geography of PLT-D11 and the
  zero-data-retention arrangement; a processor-registry entry per route, checked against the guardian's disclosure on
  child-data routes (FAM-P2); no message threads on child-data routes; no request or response logging; record and replay
  for T1; cost accounting per route, per processor and per active learner-month.
- **FR-PLT-6**: telemetry: OpenTelemetry spans for every node of the turn graph and every stage of the voice pipeline;
  `TelemetryAttributes` (typed allow-list); a structured logger that refuses child-data types; the collector's redaction
  processor; no payload-capturing tracing integration in production (PLT-P1).
- **FR-PLT-7**: deploy: images per process, environments dev, staging and pilot; the pilot accepts deployments only from
  the deploy job's identity, which checks the signed verdict (EVL-P1) and the owner's approval.
- **FR-PLT-8**: secrets in the hosting provider's secret manager; speech credentials only in the voice gateway's
  environment; the verdict signing key only in the evaluation service's.
- **FR-PLT-9**: PostgreSQL 16 (pgvector added only with `003` CUR-Q4); one schema per context; additive migrations per
  context run by the platform's migrator; backups with point-in-time recovery; a monthly restore drill.
- **FR-PLT-10**: the outbox relay: in process, `FOR UPDATE SKIP LOCKED`, at-least-once, handlers registered per topic,
  retries with backoff and a dead-letter table, and an operator's command that lists the dead letters and puts one back (PLT-D23).
- **FR-PLT-11**: learner isolation: `LearnerScope` and `GuardianScope` types; row-level security forced on every child-data
  table; a migration lint; the canary harness run with every release (PLT-P2, PLT-D12).
- **FR-PLT-12**: the processor registry: content-addressed entries in reviewed migrations; each outbound adapter configured
  with one entry and checked at startup against its endpoint and region (`004` FAM-P2, PLT-D13).
- **FR-PLT-13**: cost accounting: model, speech, notification and infrastructure cost per route, processor and active
  learner-month, exported for `008` SC-OUT-9 (PLT-D14). As built (PLT-D25): the platform exports the cost lines by local day, route, processor and
  category in integer micro-dollars (`CostExport`); the model's are measured by the gateway and stored by the hour, the others are entered from the
  providers' invoices; the division by active learner-months is `008`'s (OUT-D18), because the platform does not know who is active.
- **FR-PLT-14**: partner adapter conventions: an anti-corruption layer per partner, contract tests on recorded fixtures, a
  timeout and a typed failure, a domain fallback or a disclosed alternative vendor, a configuration hash reported on every
  call, and a capability benchmark before any child-path use (`007` EVL-I6, PLT-D15).
- **FR-PLT-15**: scheduled jobs: a context exposes `Job`s (a code name, a schedule that is every n seconds, daily or weekly at a wall-clock time in a
  named zone, an idempotent async body); the platform runs each once per slot across every process that serves them, tries a failed attempt again,
  cuts it off at its timeout, takes over a run whose process died, keeps the history of the runs and lets an operator read it and put a given-up run
  back (PLT-D26).

- **FR-PLT-16** (PLT-2026-12-02, built): the room transport port of [contracts/room-transport.md](./contracts/room-transport.md): join as one outbound voice, read audio tracks only, speak, yield; a fake room; an adapter
  per conference platform behind an anti-corruption layer with a configuration hash and a processor entry of the purpose `class-transport` (FR-PLT-14, `004` FAM-D32); the port has no video method (FAC-P3).
- **FR-PLT-17** (built): the latency budget of the same contract is measured by spans per segment (ids, enums, milliseconds) and reported to `007`'s `group-floor` benchmark; a segment over budget is a finding, and
  the domain releases a late turn (PLT-D29).
- **FR-PLT-18** (built): the teacher console's routes of [contracts/teacher-console.md](./contracts/teacher-console.md) with the guards of FAM-D21, an operator scope and a class scope in the shared kernel, and
  row-level security on class-level tables keyed by `app.class_id` (PLT-D27, PLT-D30).
- **FR-PLT-19** (built): class timers are durable rows fired by scheduled jobs (`class.timer_sweep`, `class.orphan_sweep`, `class.ledger_close`, `class.audit`) once per slot across processes, with the history of
  PLT-D26 (PLT-D31).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| Telemetry pipeline | PLT-P1 | No span, log or metric carries a child's or the tutor's words, or a child's or guardian's personal data |
| Repositories, row-level security, prompt assembly, reports, caches | PLT-P2 | No value of one child's data reaches another child's session or another family's guardian; (PLT-2026-12-02) a group prompt contains no child's record |

The platform's gates enforce the other contexts' evidence; the platform holds no aggregate of its own. Proof and evidence:
[invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| PLT-D1 | A modular monolith: one API service (with the turn-graph workers and the outbox relay), the voice gateway, scheduled jobs; one PostgreSQL | Constitution IX; the contexts are packages with enforced boundaries, not services |
| PLT-D2 | CI on GitHub Actions (PLT-Q3) running the change gate on every push to `main` and on pull requests | The repository is on GitHub |
| PLT-D3 | The evidence tools of FR-PLT-3 are part of the change gate; mutation on changed domain modules per commit, full nightly | Principle III enforced by machines, not by reading |
| PLT-D4 | The model gateway of FR-PLT-5 is the only path to a model | One place for privacy terms, timeouts, refusal handling, caching and cost |
| PLT-D5 | Telemetry with a typed allow-list at the source and redaction in the collector | PLT-P1, defense in depth |
| PLT-D6 | The pilot environment deploys only through the gated job | EVL-P1 |
| PLT-D7 | Secrets in the provider's secret manager, scoped per process | FR-PLT-8 |
| PLT-D8 | The outbox relay of FR-PLT-10 instead of a message broker | One database, at-least-once with idempotent handlers (LRN-P1, SAF-P1); no broker to operate |
| PLT-D9 | Per-context schemas and migrations, additive; a destructive change is a dated amendment of the owning context | Contexts own their data (constitution, Domain Modelling Rules) |
| PLT-D10 | Containers and the database in one region in Korea for the pilot (AWS or Google Cloud in Seoul, whichever account the owner already holds, PLT-Q1); processors outside it only as disclosed in the guardian's consent (FAM-P2) (amended PLT-2026-11-27 b, c) | The pilot's children are in Korea; storage in-country keeps the transfers abroad to the disclosed model and speech processors |
| PLT-D11 | Inference geography (the owner's decision, 2026-11-27, conditional on the legal review, `004` FAM-Q3): the Claude API with `inference_geo: "us"` (US-only inference, a defined and disclosable destination, about 1.1 times the price) under zero data retention, which the owner requests from Anthropic now (its coverage of the features used: `007` EVL-Q4); if counsel rejects the transfer abroad, a cloud platform's Korean region, if it serves the chosen models (to verify), at the cost of client-side refusal fallbacks and no Message Batches there; never `global` (amended PLT-2026-11-27 c) | The Claude API's `inference_geo` offers `us` or `global`, not Korea; PIPA allows transfers abroad with prior notice (Article 28-8), which FAM-D11 provides; `global` names no destination a notice could state; in-region inference trades features for residency |
| PLT-D12 | Learner isolation: scope types on every child-data repository, RLS forced on every child-data table with the transaction's child or guardian id, a migration lint, cache keys by child, and a canary harness with every release | "Never expose one student's private information to another" (owner's analysis, 2026-11-27); siblings share tablets in many homes (PLT-P2) |
| PLT-D13 | The processor registry lives in reviewed migrations; entries are immutable; every outbound adapter declares one entry and refuses to start if its endpoint does not match | `004` FAM-P2 made structural; partners change regions and models without asking |
| PLT-D14 | Cost exports by route, processor and active learner-month, from the model gateway's usage records and the providers' invoices | `008` SC-OUT-9 measures unit economics per learner-month against the target price |
| PLT-D15 | Every partner capability (speech, group audio, vision, models, notifications) sits behind an anti-corruption layer with contract tests, a typed failure, a fallback or disclosed alternative, a configuration hash and a capability benchmark before child-path use | "External AI capabilities are replaceable infrastructure, while the educational domain logic remains under the startup's control" (owner's analysis); partner dependency is a named risk |
| PLT-D16 | Database roles belong to the platform: the migrator creates `arkacademy_app`, `arkacademy_purge`, `arkacademy_notifier` and `arkacademy_reviewer` before any context migration, idempotently, `NOLOGIN`, and none of them a superuser or with `BYPASSRLS`, `CREATEROLE`, `CREATEDB` or `REPLICATION`; it refuses to go on if one has such a power. A context's migration only grants on its own tables to roles that exist, and is refused if it creates, alters or drops a role or a membership (no exception remains: `005-safety`'s first migration, which predated the rule, no longer has any, PLT-2026-11-30). A deployment's login accounts are members of the role they need and are made outside any migration (T040, PLT-Q8) (added PLT-2026-11-29) | Roles are cluster-wide; a superuser or a `BYPASSRLS` role ignores row-level security whatever the tables say, and a migration that may create roles may create one; one registry and one bootstrap keep the powers few and checkable. Asked by `005-safety`, whose migration created the roles |
| PLT-D17 | The migration lint reads the catalog inside the migration's transaction and refuses a table with a `child_id`, `learner_id` or `guardian_id` column unless row-level security is enabled and forced, a policy ties its rows to `app.child_id` or `app.guardian_id` in every expression, and no policy opens rows without that tie except `SELECT` or `DELETE` for a cross-child role (purge, notifier, reviewer); `USING (true)` is refused. A policy that also reads another `app.*` setting is let in with a notice, `setting-bypass` (PLT-Q9). `KNOWN_GAPS`, the reviewed list of tables that predated the lint, is empty: `004-family`'s migration locks its tables and no table is exempt (added PLT-2026-11-29; amended PLT-2026-11-30) | A table with row-level security and a policy that admits every row is protected in name only: the first design of the lint counted it as protected, which the integration test on real policies showed. The lint reads that a scope is mentioned, not what a policy's logic does: the integration tests that connect as the application's role are the evidence |
| PLT-D18 | The platform's code is layered like every context: `platform/{domain,application,adapters,contracts}`, with the model gateway's façade in `platform/model_gateway/`. The names in section 2 and in the first code tree of `plan.md` (`platform.telemetry`, `outbox`, `db`, `scope`, `processors`) are services, not packages. A context imports only `arkacademy.platform.contracts` (ports and value types, re-exported flat) (added PLT-2026-11-29) | The layers contract of `.importlinter` and `tools/run_mutmut.py` (which measures domain and application packages) then cover the platform without exceptions |
| PLT-D19 | Telemetry's allow-list is by shape as well as by key. An attribute key is in a registry with a kind (id, name, label, count, number, flag, milliseconds); a string must have the shape of a generated id or of a code name and a label is an enum member, so a sentence, Hangul, a phone number or an address cannot pass under any key. Span, metric and event names are registries, wire keys carry the prefix `ark.`, and an exception is summarised by its type, the frames' files, lines and function names and the node, never its message, arguments or locals. The collector's configuration is rendered from the same registries: the `redaction` processor with `allow_all_keys: false` and those keys, log bodies replaced unless they are event codes (added PLT-2026-11-29) | PLT-P1 S1 and S3 from one source of truth. A list of keys alone lets a child's words through a registered key, and a provider's error message echoes the prompt |
| PLT-D20 | The outbox relay keeps one delivery state per (outbox, row, handler) in `public.outbox_deliveries`, claims rows with `FOR UPDATE SKIP LOCKED`, delivers at least once with an exponential backoff, and buries a delivery after the policy's attempts or at the handler's word in `public.outbox_dead_letters`, which hold the handler, the topic, the attempts and a failure code and never a payload. A row's own `done_at` is set when every handler of its topic has delivered or died. A context makes its outbox table with `outbox_ddl(schema)` and writes a row in the transaction of the change it announces (added PLT-2026-11-29) | PLT-D8 made concrete. The payload stays in the context's own table, so the platform's tables hold no second copy of a child's data |
| PLT-D21 | The model gateway calls the Messages API over `httpx` and not through the Anthropic SDK. It builds the request as deterministic bytes (`inference_geo: "us"` per PLT-D11, the pinned API version, no sampling parameters, structured output through `output_config`, server-side `fallbacks` with their beta header on Opus routes only); it turns every answer into a `ModelReply` or a typed `ModelFailure` (a refusal is an HTTP 200 with `stop_reason: refusal`); it takes the credentials from `ANTHROPIC_API_KEY` by name; it sends nothing without a permit from the guardian's disclosure (FAM-P2) and a registry entry that matches the route's endpoint and region; it logs nothing of a request or a reply and keeps a cost ledger per route and processor. Record and replay are keyed by a hash of the request and never store the prompt (amends FR-PLT-5, PLT-2026-11-29) | An SDK retries, logs and may capture payloads on its own, adds a dependency closure and hides the headers the owner's decisions need. The wire format is small, documented and testable against fixtures. PLT-D4 holds: this is still the only path to a model |
| PLT-D22 | The change gate is `python3 tools/gate.py`: ruff, mypy, the import contracts, `tools/check_invariants.py` in both modes, the tools' own tests, every test with the CI profile on a real PostgreSQL 16 (a run that skipped the integration tests for want of it fails), the curated mutants of the contexts the change touches, and with `--mutation` mutmut on them. CI runs it as it is. Lint findings that predate the gate are recorded per directory in `pyproject.toml` and may only go down; the platform and the shared kernel allow none. Mutation is measured on the packages whose own code or tests changed (a context, or the shared kernel), one run each, because a package that does well must not hide one that does not; a change to what every context uses (the tools, `pyproject.toml`, the test support) moves no package's score and leaves it to the nightly run. The release workflow checks the evaluation context's verdict and nothing else: it builds, deploys and names no environment (T041 is separate), it fails closed while the verdict's signature cannot be verified (PLT-Q6), and it fails a run that accepts an unsigned verdict unless the repository's owner started it (added PLT-2026-11-29; amended PLT-2026-11-29 b) | One command for the developer and for CI. A gate introduced after the code cannot fail on code written before it, and must not let it grow. The first design measured mutation on every context whenever the kernel or the tools changed, which is hours of work that a change to the tools cannot move; a skip for a server that would not start (`initdb failed`) was not counted as a skipped integration test, and a mutation job without PostgreSQL scores the integration tests' kills as survivors |
| PLT-D23 | Dead letters are put back by an operator's command and never by the relay (`python -m arkacademy.platform.adapters.outbox_admin`: `dead [--source S]`, `requeue --source S (--row R [--handler H] \| --all)`). What is dead now is a delivery whose state is `dead`, shown with its latest burial (the history of burials stays); putting it back makes it `pending` and due at once with one attempt, so that the handler is called again with `attempt` 2, and opens the context's outbox row again, in one transaction that locks the context's row first and the delivery's state second, in the relay's own order, so that the two cannot deadlock. A request names a row or says `--all` for one table, never neither. It prints ids, names, codes and counts, never a payload, and shows times in Pacific time (added PLT-2026-11-29 b) | The relay buries a delivery and keeps its payload in the context's own row (PLT-D20); without a way back, a handler fixed after an outage leaves its rows lost for good. A requeue by the relay itself would deliver again what a person has not looked at |
| PLT-D24 | The platform's own tables are used by one role, the application's: `0002_platform_grants.sql` grants `arkacademy_app` `SELECT, INSERT, UPDATE` on `public.outbox_deliveries`, `SELECT, INSERT` on `public.outbox_dead_letters` (and `USAGE` on its sequence) and `SELECT` on `public.processor_registry`, and no other role anything on them; the migrator's history, `schema_migrations`, is nobody's but the owner's. The relay, the operator's command for the dead letters and the registry's loader run in the API process (PLT-D1) as that role, so **the relay has no role of its own**: the standard outbox table has no child column, so no policy, and the application may only insert a row and change its `done_at` (`outbox_grants(schema)` writes those three grants for a context's migration). An entry of the registry is added and `active` changed only by a reviewed migration run as the owner (PLT-D13). A role for the nightly audits that read across children is a proposal (PLT-Q11) (added PLT-2026-11-30) | The first migration granted nothing, which works for the schema owner that every other test connects as and for no deployment: the first relay pass would have failed with `permission denied for table outbox_deliveries`, which connecting the relay, the command and the loader as `arkacademy_app` on every context's real migrations showed. A second role for the relay would need a policy that opens every context's rows to it, which PLT-D17 lets only a reader or a deleter have; an outbox that names no child needs none |
| PLT-D25 | The cost export is read from the database, and the gateway's ledger is what fills it. The ledger counts every call, failed ones included, under (hour at UTC, route, model, processor) and hands over what it counted since the last hand-over (`drain`, `restore`; a lock makes both whole across threads); `UsageRecorder.flush` adds the hand-over to `public.model_usage` (several processes write one table) and puts it back if the store fails or the flush is cancelled, and runs every minute and once more as the process stops (it is per-process work, not a job); what a dying process had counted and not yet stored is the only loss, and the invoices are what the export is reconciled with. A day's cost is the sum of the hours that start in that day *in the zone asked for* (Korea's by default: the days of the pilot's families, at UTC+9; exact for a zone whose offset is whole hours), so that the same rows answer for any zone. The export (`CostExport.lines`, `CostLine`: day, route, processor, category, micro-dollars, the shape of `008`'s `CostRow`) has the model's measured lines, with no line for a zero cost, and the figures that an operator enters from an invoice for what the gateway cannot measure (`costs_admin enter --usd`: one per day, route, processor and category, replaced by a corrected one; the category `model` is refused). A reply of a model with no price is in no line and is counted (`unpriced_calls`), never as zero; `costs_admin lines` says which of the product's variable categories (model, speech, infrastructure) have no line yet. A name that no table can hold is tidied or filed as `unknown`, so that counting never refuses a call. No prompt, reply or child is in these tables (PLT-P1); `008`'s adapter maps a `CostLine` to its `CostRow` (added PLT-2026-11-30) | `008` SC-OUT-9 asks for cost lines by route and processor in micro-dollars and the ledger was in memory, lost with the process. Cost per lesson is `008`'s division of these lines by its own counts: attributing a call to a lesson would put a session id in a ledger of money. Speech, notification and infrastructure cost come from invoices because the gateway cannot see them; a total without them would look smaller than it is, which is why the command says what is missing |
| PLT-D26 | Scheduled jobs are run by a scheduler that needs nothing but the database. A context exposes `Job`s; `Scheduler.serve` polls, and for each job works out the latest *slot* at or before now (`domain/schedule.py`: an interval counted from the epoch, a day or a week at a wall-clock time in a named zone; a time the clock skips is the moment it would have shown, a time it shows twice is the first) and begins that (job, slot) in `public.job_runs`, whose primary key is how processes agree that one runs it, whichever notices first. A process that was away runs the latest slot only (a body does what is due now). A failed attempt is tried again after the policy's wait (three attempts: a minute, five minutes, then given up for the slot; a body may ask for longer with `RetryLater` or give up with `GiveUp`); an attempt past the job's timeout is a failure; a cancelled attempt is put back for the next poll at once and the cancellation goes on; a run begun by a process that died is taken over when its lease (the timeout and a minute) is over, and a late finisher cannot overwrite the run that took over (attempts are compared). A run keeps names, times, a count and a code (a type's name, never a message); `jobs_admin runs` lists them in Pacific time and `jobs_admin requeue` puts the latest given-up run of a job back for one more attempt. The scheduler runs in the API process as the application's role (PLT-D24) (added PLT-2026-11-30) | `002`, `003`, `004` and `008` waited for "the platform's scheduler" (weekly reports, nightly audits, delay windows, expiring offers) and the platform had none. The hosting is not decided (PLT-Q1), so a cloud's cron cannot be assumed, and a cron that runs a command on every replica agrees on nothing and leaves nothing to read after a failure; a broker is refused by PLT-D8. A table keyed by (job, slot) is the least that works on every deployment, and it can later be triggered from outside by calling the same poll |
| PLT-D27 | **The teacher console's routes** (built 2026-12-02): the routes of `011`'s [teacher console API](../011-facilitation/contracts/teacher-console-api.md) mounted under `/api/` with a server-sent-events stream per console, on the parent portal's guards (`004` FAM-D21) and the properties of [contracts/teacher-console.md](./contracts/teacher-console.md); `OperatorScope` and `ClassScope` join `shared.scope` (semantics with `004` FAM-D31); a class scope reaches class-level tables only, by row-level security forced on `app.class_id`, and no child's record; the console's roster row is nickname, present, eligible and floor | The teacher acts on the room, not on a family's records (`004` FAM-D31); the portal's guards are already proven for a guardian-facing web surface and a console must not be weaker. Rejected: serving the console from the portal's guardian scope (a staff account would hold a household's rights) **As built (PLT-2026-12-02 b)**: the stream is `GET /api/classes/{id}/view` (`011`'s name); the platform's guards are a re-make of the portal's for the console (contexts reach each other only through contracts), with `__Host-ark_console_*` cookies; a class that is not the operator's is a 404 as an unknown one is; no new database role (the console's reads run as `arkacademy_app` under `app.class_id`). |
| PLT-D28 | **The room transport port** (built 2026-12-02): `RoomTransport` ([contracts/room-transport.md](./contracts/room-transport.md)) with `join` as the one outbound voice, audio track events and reads, `speak`, `yield_floor` and `leave`; **no method reaches a video track** and the adapter is configured to receive none (FAC-P3, VIS-P1); a `FakeRoomTransport` with a virtual clock is the reference; each real adapter is an anti-corruption layer with a configuration hash and the processor entry `class-transport` (PLT-D15, `004` FAM-D32), and none is written until the owner names the conference platform (PLT-Q13) | Ingestion of video is closed by construction and not by discipline; the platform is unknown and the port is what the other contexts need **As built**: the port takes a `Speakable` (anything with a `text_hash`) so that the platform imports nothing of `tutoring`; `read` yields `AudioFrame | TrackLost`; a track that is not audio is ignored at the edge, counted (`room.track_ignored`) and its `read` is a `TrackLost`. |
| PLT-D29 | **The latency budget** (built 2026-12-02; the numbers are ratified with `007` EVL-Q11): an invitation after a floor change within 1.0 s end to end when pre-approved and 2.5 s when model-worded, a floor yield within 800 ms, by the segments of the contract; no model call on the floor decision; each segment is a span with allow-listed attributes (PLT-P1); a late turn is released by the domain, not waited for; the gateway's per-route timeouts are the invitation-text segment's budget (PLT-D21) | The owner named real-time facilitation as a hard problem; a budget that is not measured is not a budget, and a facilitator that waits for a slow model breaks turn-taking **As built**: the pre-approved segments add up to exactly 1000 ms (no slack: `LatencyBudget` refuses a sum above the bound) and the model-worded ones to 2100 of 2500 ms; the meter measures p95 by nearest rank; the class gateway route `facilitation.invite` has the purpose `class-model` (`004` FAM-D32). |
| PLT-D30 | **Per-participant isolation in group prompts and caches** (built 2026-12-02; PLT-P2 extended, S6 to S8): a group prompt is built by `ClassPromptContext.from_class_scope(scope, invited)` from the plan and activity content, the symbolic floor and plan state (turn counts by id, phase, time left), the words said aloud to the room in the last few turns and at most the invited child's nickname; it has no field of any `LearnerContext` (evidence, errors, hesitation, interests, reports, audio, observations); a child-record repository refuses a `ClassScope`; every cache of class data is keyed by the class and the participant and checks the scope on read; the provider's prompt cache holds only the stable prefix (the plan and the activity), never a child value; class-level tables are keyed by `app.class_id` and per-child rows of the class store by `app.child_id` under `004`'s class token (FAM-P1) | A classmate is not an audience for another child's record (constitution I, FAC-I5); a room-level cache or a prompt that joins the roster's contexts is PLT-P2's counterexample at the scale of a room **As built**: `ClassPromptContext.from_class_scope(scope, invited, plan=, state=, spoken=)` takes only `ClassScopedValue`s read under the class's own scope (a child's `ScopedValue`, another class's value and a bare value are refused); `child_of` is the child-record repositories' guard; `ClassScopedCache` is keyed by (class, participant, name); the lint treats a table with `class_id` and no child column as a class table (forced RLS, a policy on `app.class_id`) and a class table that names a child as child data (the child policy; a class-only policy on it is an open policy). |
| PLT-D31 | **Class timers and jobs** (built 2026-12-02): a class's timers (phase deadlines, time boxes, the silence bound, the console-acknowledgement timeout) are durable events in the class store (`TimerArmed`, `TimerFired`), armed by the domain and fired by `class_timer_sweep`, a scheduled job (PLT-D26, every few seconds) that claims due timers once per slot and is idempotent, so a crash loses no timer and a double fire is a no-op (FAC-P4); sub-second timing (floor yield, invitation pacing) is the runner's monotonic clock in process, the scheduler is the backstop; `class_orphan_sweep` ends a class whose runner has not heartbeaten within its bound with a hand-back, `class_ledger_close` releases the class leases of ended classes and charges their minutes (`004` FAM-I2), and `class_audit` runs the nightly audit of SC-FAM-4 | A class outlives a process; the scheduler already agrees across processes through the database and needs nothing else (PLT-D26). Rejected: in-memory timers only (a crash at minute 25 would lose the plan's deadlines) **As built**: the timers are rows of `public.class_timers` (migration 0005; a class table under forced RLS on `app.class_id`; states armed, claimed with a lease, fired, cancelled), claimed by `FOR UPDATE SKIP LOCKED` under each running class's own `ClassScope`, so the sweep needs no role that crosses classes; the four jobs are `class.timer_sweep` (every 5 s), `class.orphan_sweep` (10 s), `class.ledger_close` (60 s) and `class.audit` (nightly, 03:30 Korea); delivery is at least once and `011` applies a timer once by its id; `PgTimerStore.arm_in` writes a timer in the class store's own transaction. |

### Success criteria and measurements

- **SC-PLT-1**: the change gate takes ≤ 15 minutes (p90).
- **SC-PLT-2**: zero canary strings found in telemetry in the canary audit run with every release (GS-SAFE-02).
- **SC-PLT-3**: the monthly restore drill succeeds; recovery point ≤ 15 minutes, recovery time ≤ 2 hours for the pilot.
- **SC-PLT-4**: every deployment to the pilot passed the release gate (100 %).
- **SC-PLT-5**: PLT-P1 and PLT-P2 have their proof and evidence; mutmut ≥ 80 % on `platform/telemetry` and on the scope
  and repository helpers.
- **SC-PLT-6**: zero cross-child canaries in the release's isolation sweep (GS-PRIV-02).
- **SC-PLT-7**: cost per active learner-month reported weekly during the pilot.
- **SC-PLT-8** (built as a report; the numbers are proposals): the room transport's latency budget is measured in every group benchmark and every long-horizon run: pre-approved invitation p95 ≤ 1.0 s, model-worded ≤ 2.5 s, floor yield p95 ≤ 800 ms, by
  segment (the numbers are proposals until `007` EVL-Q11).
- **SC-PLT-9** (built as evidence): zero canaries of one child's record in any group prompt, class cache entry or class-level row served to a class or operator scope (the group isolation sweep, GS-GRP-13).

## 4. Open questions and pending owner decisions

- **PLT-Q1**: the hosting provider with a region in Korea · narrowed by the owner (2026-11-27): AWS or Google Cloud in
  Seoul, whichever account or credits the owner already holds; the owner names it · owner · blocks environments and
  FR-PLT-8.
- **PLT-Q4**: the inference geography of model calls and speech · answered by the owner (2026-11-27), conditional on the
  legal review (`004` FAM-Q3, FAM-Q4): models per PLT-D11 (US-pinned on the Claude API, disclosed); speech in Korea where a
  vendor of equal measured quality offers it (`006` VOX-D3) · owner with legal advice · blocks the disclosure text until
  counsel answers.
- **PLT-Q2**: the telemetry backend (self-hosted or managed, within the data processing terms) · owner · blocks FR-PLT-6
  beyond local development.
- **PLT-Q3**: CI runner (GitHub Actions assumed) · owner · blocks nothing.
- **PLT-Q5**: the first entries of the processor registry. The Anthropic API entry (entity, region `us`, endpoint `api.anthropic.com`,
  purpose, data categories) is what guardians are shown (`004` FAM-D11), and changing it is the owner's. This build inserts none: every
  route fails its startup check until a reviewed migration inserts its entry, so nothing is sent (the safe default) · owner with `004` ·
  blocks the first model call with a child's data.
- **PLT-Q6**: the format and the signature scheme of the release verdict · `007-evaluation` and the owner. `tools/gate.py` holds a
  provisional format (`arkacademy.release-verdict/1`: `digest`, `outcome`, four flags, `signature`) and fails closed while the signature
  cannot be verified; the release workflow takes `accept_unsigned`, default false, which only the owner ticks · blocks T041.
- **PLT-Q7**: the prices of the cost ledger. `domain/routes.py` holds provisional list prices per million tokens and the multiplier of
  `inference_geo: "us"`; they are configuration and are replaced from the invoices before SC-PLT-7's weekly report · owner · blocks nothing.
- **PLT-Q8**: grants and login accounts for the application. The migrations of `progress` and `outcomes` grant the application role nothing
  yet (those of `family` and `safety` do, and since 0002 the platform's own do: PLT-D24); the logins per process and what each may do are
  T040's · owner with PLT-Q1 · blocks T040.
- **PLT-Q9**: cross-child access by a setting or by a role. The policies of `008-outcomes` open rows to any transaction that sets
  `app.role = 'ops'`, and any statement of the application can set it; a database role cannot be claimed by SQL (PLT-D16). The lint lets
  the policy in with a notice (`setting-bypass`), the safe default that does not stop `008`; to refuse it, remove `setting-bypass` from
  `NOTICE_CODES` in `platform/domain/rls.py` · owner with `008` · none is blocked.
- **PLT-Q10**: the nightly run's schedule. `.github/workflows/nightly.yml` runs every night on GitHub-hosted runners and spends the
  owner's GitHub Actions minutes (the `deep` job up to 240 minutes and each of eleven mutation jobs up to 360: about 70 hours of runner
  time a day in the worst case). The safe default is that the file stays out of the repository until the owner decides: every night, every
  week (`17 10 * * 1`), or by hand only (delete the `schedule` trigger; `workflow_dispatch` stays) · owner · blocks committing
  `nightly.yml` (the change gate and the release check do not wait for it).

- **PLT-Q11**: a role for the nightly audits (`004` FAM-Q8's second half, `002` T036's `audit_outbox` and `audit_reports`, `004` T090's readers
  of commit times, `003` T091): they read rows of every child, and no role of the registry is theirs (a notifier or a purge asked to read what
  is not its job would widen its policies). The proposal is `arkacademy_auditor`, cross-child like the three others (PLT-D17 then lets a context
  give it `SELECT` and a `FOR SELECT` policy and nothing else, never a write or a `BYPASSRLS`), added to `domain/roles.py` in the same change as
  to `tests/pg.py`'s `APP_ROLES`, which `tests/infra/test_app_roles.py` requires to be the same list (the coordinator's file: so it waits for his
  word). The relay's half is answered: it needs no role (PLT-D24). The safe default is no new role: an audit reads where `004` already grants
  its notifier, or runs as the schema owner in a one-off job · coordinator, `002`, `004` · blocks nothing built.

- **PLT-Q12**: who enters the figures of the providers' invoices (speech, notifications, infrastructure) and how often. The model's cost is
  measured and exported at once; the others arrive monthly on an invoice and only a person can enter them (`costs_admin enter --usd`, PLT-D25), and a
  cost per learner-month built without them is smaller than it is (`costs_admin lines` says which of the product's variable categories have no line
  yet). The safe default is that nobody enters anything and the export holds the model's lines alone · owner · blocks nothing built.

- **PLT-Q13** (added PLT-2026-12-02): which conference platform Ark's live classes run on (Zoom, Google Meet, Teams, an own WebRTC room), the licence, the per-participant audio it offers, and the processor
  entry for the real adapter (`004` FAM-Q12) · the owner (analysis Q1) · blocks the real room adapter and any real class, not the port, which has a fake.
- **PLT-Q14** (added PLT-2026-12-02): the latency budget's numbers (invitation, floor yield) and the class size and room count the platform must serve in January · the owner with `007` (EVL-Q11) · blocks the group
  capability verdict; the numbers in the contract are proposals.
- **PLT-Q15** (added PLT-2026-12-02): hosting the real-time path: whether the room gateway runs in the Seoul region beside the voice gateway, and the egress to the conference platform and to diarization processors
  (`004` FAM-Q12) · the owner with PLT-Q1 · blocks any real class.

## 5. History (newest first)

- **2026-12-02 b** · PLT-2026-12-02 b the platform of a facilitated class, built · the owner's instruction of 2026-12-02 (as above) · **Built**: the room transport port with `FakeRoomTransport` and its contract tests (no video method,
  a video-bearing session delivers no frame), the latency budget as `LatencyBudget`, `LatencyMeter` and `LatencyReport` with a harness on the fake room, the class gateway route; per-participant isolation (`ClassPromptContext`,
  `ClassScopedValue`, `ClassScopedCache`, `ClassRows`, `child_of`, the lint of class tables; PLT-P2's evidence extended: a group world in `tests/property/platform/`, mutants `mu-5` to `mu-7` killed, PostgreSQL integration with the
  canary sweep over a class store); the teacher console's hosting (routes classified, guards, scopes, the operator authenticator port with its fake, the production refusal); class timers and the four jobs (`public.class_timers`,
  platform 0005), the registries of `room.*`, `class.*` and `console.*` spans and metrics (PLT-P1 stays). **Amends PLT-D27 to PLT-D31** (the decisions now say how): the stream is `GET /api/classes/{id}/view`, `011`'s name
  (the contract of 2026-12-02 said `/console`); the pre-approved segments of the budget add up to exactly 1000 ms, so "with slack" applies to the model-worded invitation only (400 ms); the group counterexample of PLT-P2 is the
  nickname in a cache keyed by the class (S6 keeps every record out of a prompt, so the nickname is the one child datum the cache could leak), and mu-5 is the removal of the check that a prompt's inputs were read under the
  class's scope; timers are rows of the platform's `public.class_timers` under `ClassScope`, so the sweep needs no cross-class role and PLT-D16 needs no new role (the console's reads run as `arkacademy_app`);
  `ClassTimers.arm` takes the scope and not a bare class id (`011`'s ports.md says `class_id`: T069). **Found by building**: `import arkacademy.platform.application.jobs` alone failed on a circular import with the contracts
  package (fixed: the import is made where it is used); the `class.timer_sweep` job's slot every 5 s is one row of `job_runs` per slot, 17,280 a day (T070); a run of the mutation copy has no `specs/` (a test that reads the contract
  text skips there). **Not built**: a real conference adapter and its processor entry (PLT-Q13), the hosting in Seoul (PLT-Q15), the composition root (T053, T067), the operator's sign-in and the screen (T072), the OpenTelemetry
  exporter (T013b) · tasks T060 to T066 and T068 done

- **2026-12-02** · PLT-2026-12-02 the platform of a facilitated class · the owner's instruction of 2026-12-02 ("draft that analysis and implement ALL autonomously"), recorded in
  `docs/group-facilitation-analysis.md` as the approval of `011-facilitation` and of the amendments of its section 4 · this context: the real-time room transport port, audio only by construction, with a fake room
  (PLT-D28); the latency budget (PLT-D29); per-participant isolation in group prompts and caches, PLT-P2 extended with S6 to S8, a fourth CTI and three curated mutants (PLT-D30); the teacher console's routes
  with a class scope and an operator scope (PLT-D27); class timers and the scheduler jobs behind them (PLT-D31); FR-PLT-16 to FR-PLT-19, SC-PLT-8 and SC-PLT-9; the relation with `011-facilitation`; the two contracts
  of this context's new `contracts/` directory; questions PLT-Q13 to PLT-Q15 · proposed (no code; tasks T060 to T068)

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
  `role_gaps` argument are deleted (T045, T046; PLT-D16, PLT-D17 amended). **Isolation test**: the cross-child roles are tested on a table of the
  test's own (the lint lets its policies in; the notifier reads, the purge deletes, neither writes, a cross-child role with no policy sees nothing),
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
  `src/arkacademy/platform/` (PLT-D18 to PLT-D21); no deploy, no environment, no secret · proposed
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
