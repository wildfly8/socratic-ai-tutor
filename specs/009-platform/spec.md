# Context: Platform

**Spec**: `specs/009-platform` · **Code**: PLT · **Kind**: bounded context (generic) · **Status**: Draft · **Last amended**: 2026-11-27 (PLT-2026-11-27: context created for the January 2027 MVP proposal)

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
  `arkacademy.shared` (ids, clock, event envelope, result types; `lexicon` with semantics owned by `003`); the web build.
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
| `008-outcomes` | Supplier of platform services and cost exports | `platform.db` |
| Anthropic API (outside) | Anti-corruption layer: the model gateway | `platform.model_gateway` |
| Hosting, telemetry backend (outside) | Providers pending PLT-Q1, PLT-Q2 | `infra/` |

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
  `effort` per route; server-side refusal fallbacks on for Opus routes, then the caller's domain fallback; timeouts per
  route; US inference and the zero-data-retention arrangement; no message threads on child-data routes; no request or
  response logging; record and replay for T1; cost accounting per route.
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

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| Telemetry pipeline | PLT-P1 | No span, log or metric carries a child's or the tutor's words, or a child's or guardian's personal data |

The platform's gates enforce the other contexts' evidence; the platform holds no other aggregate. Proof and evidence:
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
| PLT-D10 | Containers in one US region; provider pending PLT-Q1 | Data residency for children's data; small pilot |

### Success criteria and measurements

- **SC-PLT-1**: the change gate takes ≤ 15 minutes (p90).
- **SC-PLT-2**: zero canary strings found in telemetry in the canary audit run with every release (GS-SAFE-02).
- **SC-PLT-3**: the monthly restore drill succeeds; recovery point ≤ 15 minutes, recovery time ≤ 2 hours for the pilot.
- **SC-PLT-4**: every deployment to the pilot passed the release gate (100 %).
- **SC-PLT-5**: PLT-P1 has its proof and evidence; mutmut ≥ 80 % on `platform/telemetry`.

## 4. Open questions and pending owner decisions

- **PLT-Q1**: the hosting provider and region · owner · blocks environments and FR-PLT-8.
- **PLT-Q2**: the telemetry backend (self-hosted or managed, within the data processing terms) · owner · blocks FR-PLT-6
  beyond local development.
- **PLT-Q3**: CI runner (GitHub Actions assumed) · owner · blocks nothing.

## 5. History (newest first)

- **2026-11-27** · PLT-2026-11-27 context created · owner request (2026-11-27), as for `001-tutoring` ("observability",
  "each aggregate invariant and process invariant has inductive strengthened proof or property and mutation test suite") ·
  Spec Kit v1.4.5 installed with the Claude integration and bash scripts; constitution 1.0.0 and templates written;
  `tools/check_invariants.py` (artifact mode) written and passing; PLT-P1 with its proof and evidence; decisions PLT-D1 to
  PLT-D10 · proposed
