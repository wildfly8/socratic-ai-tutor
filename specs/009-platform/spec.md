# Context: Platform

**Spec**: `specs/009-platform` · **Code**: PLT · **Kind**: bounded context (generic) · **Status**: Draft · **Last amended**: 2026-11-27 (PLT-2026-11-27 c: the owner's decisions: inference geography, hosting narrowed to two providers)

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

## 3. Current model (as of 2026-11-27)

Proposed. Built so far: Spec Kit v1.4.5 with the Claude skills, the constitution, the templates, the specs of the nine
contexts, and `tools/check_invariants.py` (artifact mode). No product code.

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
- **FR-PLT-3**: the evidence tools: `tools/check_invariants.py` (artifact mode now; code mode once `tests/` exists: markers
  and curated-mutant patches per invariant), `tools/mutation_gate.py` (per-package thresholds, a reviewed file of
  equivalent mutants with reasons), `tools/curated_mutants.py` (applies each `tests/mutants/<ID>/mu-n.patch` in a temporary
  worktree, runs the tests marked with the invariant, and requires them to fail), `formal/<context>/run.sh` (Apalache and
  TLC in containers).
- **FR-PLT-4**: import contracts (import-linter): domain purity; context independence through `contracts` modules;
  `tutoring-speech` (only `voice.adapters` reaches speech vendors, only through `SpeakableUtterance`); model SDKs only in
  `platform.model_gateway`; child-data tables only through repositories taking a `GateToken`.
- **FR-PLT-5**: the model gateway: the Anthropic Python SDK; default model `claude-opus-5-5`, `claude-haiku-5-5` where a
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
  retries with backoff and a dead-letter table.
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

## 5. History (newest first)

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
