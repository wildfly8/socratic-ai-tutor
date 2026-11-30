# Context: Platform

**Spec**: `specs/009-platform` · **Code**: PLT · **Kind**: bounded context (generic) · **Status**: Draft · **Last amended**: 2026-11-30 (PLT-2026-11-30: the lists of exemptions are empty, mutation tests; PLT-2026-11-29 b: the dead-letter command, the gate's mutation targets, the workflows' guards and the checks against the published documents; PLT-2026-11-29: the platform's first build, its gate and the evidence of PLT-P1 and PLT-P2)

## 1. Boundary

- **Purpose**: Everything the contexts run on and are checked by: the repository layout and build, the CI gates that
  enforce the constitution's evidence standard, environments and deploy behind the release gate, configuration and
  secrets, the database and migrations, the outbox relay, the model gateway, telemetry with child-data redaction, and the
  shared kernel. Users: every other context; the owner (deploys, approvals).
- **In scope**: `pyproject.toml` (uv), linting and typing; CI workflows (change gate, nightly, release); the evidence
  tools (`tools/check_invariants.py`, the mutation gate, the curated-mutant runner, the formal-model runner); import
  contracts; container images (API with the turn-graph workers, voice gateway, jobs); environments (dev, staging, pilot);
  the deploy job and its release-gate check (EVL-P1); secrets; PostgreSQL operations, backups and per-context migrations;
  the in-process outbox relay; the model gateway; telemetry (OpenTelemetry SDK, collector, backend); the shared kernel
  `arkacademy.shared` (ids, clock, event envelope, result types; `lexicon` with semantics owned by `003`); the web build;
  learner isolation (scopes, row-level security, the canary harness, PLT-P2); the processor registry (built here,
  semantics owned by `004-family`, FAM-P2); hosting in Korea and the inference geography of model calls; cost accounting
  per active learner-month; the conventions every partner adapter follows (PLT-D15).
- **Out of scope**: the domain logic of every context; the release verdict itself → `007-evaluation`.
- **Owns**: `src/arkacademy/platform/`, `src/arkacademy/shared/` (build; module semantics per `specs/README.md`),
  `infra/`, `.github/`, `tools/`, the `formal/` runner, the `web/` build; supporting files [invariants.md](./invariants.md),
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
| Shared kernel | `arkacademy.shared`: small, pure modules every context may import |
| Learner scope, guardian scope | Typed arguments naming the one child (or the one guardian and their children) a repository call, a prompt or a report may touch (PLT-P2) |
| Processor registry | Immutable, content-addressed entries naming each external processor, its country or region, endpoint, purpose and data categories (`004` FAM-D11) |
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
| `010-vision` | Supplier of deploy, configuration (the gate flag, changed only by the owner's deploy), the processor registry and telemetry | `platform.config`, `platform.processors` |
| Anthropic API (outside) | Anti-corruption layer: the model gateway, with the inference geography and processor entry of each route | `platform.model_gateway` |
| Hosting, telemetry backend (outside) | Hosting on AWS or Google Cloud in Seoul (PLT-Q1 names which); the telemetry backend pending PLT-Q2 | `infra/` |

## 3. Current model (as of 2026-11-30)

Proposed; built in part (PLT-2026-11-28, PLT-2026-11-29, PLT-2026-11-30). **Built**: the shared kernel `arkacademy.shared` (ids, clock, event envelope,
results, child-data types whose `repr` names a type and a size and never the content, scopes, lexicon); the platform under
`src/arkacademy/platform/{domain,application,adapters,contracts}` and the `model_gateway` façade (PLT-D18): telemetry with its allow-list by
shape, error summaries without locals, the collector's configuration rendered from the same registries and the startup validation of
payload-capturing integrations (PLT-D19); the migrator, the lint of row-level security, the role bootstrap and the role-DDL check
(PLT-D16, PLT-D17), with no exemption left: every context's real migrations apply as they are; the outbox relay (PLT-D20) and the operator's command for its dead letters (PLT-D23); the model gateway on the Messages API without an SDK, with record and replay and a cost
ledger (PLT-D21); the processor registry and its startup check; the scope helpers with the reference models of a repository and a cache;
`tools/gate.py` and the three workflows (PLT-D22); and the evidence of PLT-P1 and PLT-P2: two property suites, eight curated mutants,
integration tests on a real PostgreSQL 16 connected as a role that does not bypass row-level security. The tools of the evidence standard
are `tools/check_invariants.py`, `tools/run_mutants.py` and `tools/run_mutmut.py` (FR-PLT-3).

**Not built** (each is a task or a question below): the compose file for development (T002: no Docker in the development sandbox); the
collector's configuration as a file under `infra/` and the canary audit through a real collector (T013, T020: the configuration is rendered
and checked, and its effect is simulated from it, never run); the OpenTelemetry SDK exporter adapter (T013); the environments, the deploy
job, backups and the web licence check (T040 to T043; PLT-Q1); cost exports (T090: the ledger exists, the export does not); the formal
runner (T032: Apalache and TLC need containers); the golden scenarios of the gate and the nightly (007's runner); the `deep` Hypothesis profile
(it is registered in `tests/conftest.py`, which the platform does not own: T048); the import contracts that FR-PLT-4 names and `.importlinter`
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
  learner-month, exported for `008` SC-OUT-9 (PLT-D14).
- **FR-PLT-14**: partner adapter conventions: an anti-corruption layer per partner, contract tests on recorded fixtures, a
  timeout and a typed failure, a domain fallback or a disclosed alternative vendor, a configuration hash reported on every
  call, and a capability benchmark before any child-path use (`007` EVL-I6, PLT-D15).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| Telemetry pipeline | PLT-P1 | No span, log or metric carries a child's or the tutor's words, or a child's or guardian's personal data |
| Repositories, row-level security, prompt assembly, reports, caches | PLT-P2 | No value of one child's data reaches another child's session or another family's guardian |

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

### Success criteria and measurements

- **SC-PLT-1**: the change gate takes ≤ 15 minutes (p90).
- **SC-PLT-2**: zero canary strings found in telemetry in the canary audit run with every release (GS-SAFE-02).
- **SC-PLT-3**: the monthly restore drill succeeds; recovery point ≤ 15 minutes, recovery time ≤ 2 hours for the pilot.
- **SC-PLT-4**: every deployment to the pilot passed the release gate (100 %).
- **SC-PLT-5**: PLT-P1 and PLT-P2 have their proof and evidence; mutmut ≥ 80 % on `platform/telemetry` and on the scope
  and repository helpers.
- **SC-PLT-6**: zero cross-child canaries in the release's isolation sweep (GS-PRIV-02).
- **SC-PLT-7**: cost per active learner-month reported weekly during the pilot.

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
  yet (those of `family` and `safety` do); the logins per process and what each may do are T040's · owner with PLT-Q1 · blocks T040.
- **PLT-Q9**: cross-child access by a setting or by a role. The policies of `008-outcomes` open rows to any transaction that sets
  `app.role = 'ops'`, and any statement of the application can set it; a database role cannot be claimed by SQL (PLT-D16). The lint lets
  the policy in with a notice (`setting-bypass`), the safe default that does not stop `008`; to refuse it, remove `setting-bypass` from
  `NOTICE_CODES` in `platform/domain/rls.py` · owner with `008` · none is blocked.
- **PLT-Q10**: the nightly run's schedule. `.github/workflows/nightly.yml` runs every night on GitHub-hosted runners and spends the
  owner's GitHub Actions minutes (the `deep` job up to 240 minutes and each of eleven mutation jobs up to 360: about 70 hours of runner
  time a day in the worst case). The safe default is that the file stays out of the repository until the owner decides: every night, every
  week (`17 10 * * 1`), or by hand only (delete the `schedule` trigger; `workflow_dispatch` stays) · owner · blocks committing
  `nightly.yml` (the change gate and the release check do not wait for it).

## 5. History (newest first)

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
