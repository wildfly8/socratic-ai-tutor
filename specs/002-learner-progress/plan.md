# Plan: Learner progress

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-27 (LRN-2026-11-27 b)

## Decisions in force

Domain decisions LRN-D1 to LRN-D4, LRN-D6 and LRN-D7 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| LRN-D5 | The consumer is a handler of `009-platform`'s in-process outbox relay for topic `tutoring.evidence`; each event is applied in one transaction: gate share lock (FAM-P1), `ApplyEvidence`, `processed_events` row | At-least-once delivery with an idempotent, gate-checked apply (LRN-P1); no broker (constitution IX) |

## How the code realises the spec

```text
src/arkacademy/progress/
├── domain/progress.py        # LearnerProgress: E, snapshot σ, F, ApplyEvidence, Purge
├── application/consumer.py   # outbox handler (LRN-D5)
├── application/queries.py    # due_reviews (FR-LRN-4), progress view
├── application/reports.py    # RenderReport: typed snapshot, fixed templates (LRN-D6); no model gateway import
├── adapters/pg_progress.py   # schema progress: evidence (unique learner_id, event_id), word_state, processed_events
└── contracts/                # DueReviews, ProgressView
```

The progress view is a screen of the parent portal in `web/`, served by a read-only API route.

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: PostgreSQL 16, schema `progress` · **Testing**: pytest, Hypothesis,
mutmut (≥ 90 % on `progress/domain`), PostgreSQL through testcontainers · **Constraints**: no performance scores shown to
guardians (FR-LRN-6)

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| LRN-I1 | `progress.py` (`ApplyEvidence`) | `F` of random evidence sets; new, duplicate, early, late records | `mu-1`…`mu-4` | unique index; rehydration | — |
| LRN-I2 | `F` (recall steps) | snapshots `F(E)`, one more record of each outcome (incl. unverified) | `mu-1`…`mu-4` | rehydration | — |
| LRN-I3 | `F` (box, schedule) | every box × outcome | `mu-1`…`mu-3` | due-review query | — |
| LRN-I4 | `reports.py`, intake | evidence sets with every outcome and lifecycle facts; render and recompute | `mu-1`…`mu-4` | report during evidence application; nightly re-render audit; guardian-only endpoint | — |
| LRN-P1 | `consumer.py`, gate lock, unique `processed_events` | outbox, delivered, processed, gate status | `mu-1`…`mu-3` | consumer crash; revoke race; redelivery after purge | SHOULD |

## Constitution check

- [x] Evidence applied only with active consent; purge on deletion (I)
- [x] Context created on the owner's request of 2026-11-27 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] No model in this context (IV)
- [x] State recomputable from evidence (V)
- [x] GS-LEARN-03 and GS-CONSENT-01 cover it (VI)
- [x] No new modality (VII); no learner data in telemetry (VIII); no new infrastructure (IX)
- [x] Reports state only what the evidence shows; unverified recall is not learned; no model in the report path (X)

## As built and measurements (newest first)

Nothing is built yet.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
