# Plan: [CONTEXT NAME]

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: [DATE] ([label])

**Note**: Filled by `/speckit-plan`. The plan of a bounded context is amended, not replaced: a change adds a dated entry to
"As built and measurements" and updates "Decisions in force" so that the table states what is true now. Research that
settles a NEEDS CLARIFICATION goes to research.md; entities to data-model.md; invariants and their proofs to
invariants.md; published interfaces to contracts/; the validation walk-through to quickstart.md.

## Decisions in force

| Label | Decision | Why |
|---|---|---|

## How the code realises the spec

[Packages (`src/socratic_ai_tutor/<context>/{domain,application,adapters}`), data flow, processes and deployables of this
context; the contracts it publishes and the ones it consumes.]

## Technical context

**Language/runtime**: Python 3.12 (uv); TypeScript (React) for screens in `web/`

**Orchestration**: LangGraph, only in `application/`, never in `domain/`

**Storage**: PostgreSQL 16 (pgvector where needed), schema `[schema]`; event store and transactional outbox

**Models and providers**: behind ports; models only through `socratic_ai_tutor.platform.model_gateway`; the audio platform only in `voice/adapters`

**Testing**: pytest; Hypothesis (`pt-init`, `pt-step`, `pt-trace`); mutmut; PostgreSQL through testcontainers; golden
scenarios T0–T3 (`007-evaluation`)

**Constraints**: [latency budget, privacy, cost, learner-safety constraints; English only]

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (pt-step) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|

## Constitution check

- [ ] Learner data only with consent (an adult's own, a minor's through a verified guardian; none under 13) under the law of the learner's jurisdiction and only to disclosed processors; minimization; learner isolation; every utterance guarded; guards fail closed; no dark patterns (I)
- [ ] A dated amendment in the owning context's spec, approved before code; the change stays inside the boundary (II)
- [ ] Every new or changed invariant has its proof (P, CTI, S, J, O1–O5) and its evidence; `tools/check_invariants.py` passes (III)
- [ ] Moves are decided by the deterministic envelope and policy, and models choose only the words of a move inside it; models and providers sit behind ports and anti-corruption layers with timeouts, fallbacks and configuration hashes (IV)
- [ ] The event store is authoritative; command ids are deterministic; the session resumes at every crash point (V)
- [ ] The capability benchmarks, golden scenarios for Socratic sessions, rubric and outcome metrics the change affects are updated; no layer stands in for another (VI)
- [ ] One learner per session and connection; voice first, text as the fallback; no new input modality without a capability benchmark and the value experiment; the audio platform stays behind the voice ports (VII)
- [ ] Telemetry carries no transcript, audio or personal information (VIII)
- [ ] No unrequested framework, database, broker, cloud service or provider; English only (IX)
- [ ] Uncertain observations are never recorded as facts; reports and claims are computed from evidence; no unsupported content presented as authoritative (X)

## As built and measurements (newest first)

### [DATE] · [label]

[What was built, the numbers measured, deviations from the spec and why.]

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
