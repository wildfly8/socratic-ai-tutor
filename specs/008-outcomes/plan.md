# Plan: Outcomes and MVP acceptance

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-27 (OUT-2026-11-27 b)

## Decisions in force

Domain decisions OUT-D1 to OUT-D8 and OUT-D11 to OUT-D14 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| OUT-D9 | The analysis pipeline is a separate Python package `analysis/` (statsmodels for the mixed model, a seeded parametric bootstrap), built into a container pinned by digest and run on a snapshot exported as content-addressed Parquet files | OUT-I5: the decision is a reproducible function of fixed inputs |
| OUT-D10 | The assessment module and the surveys are screens of the web client and the parent portal, backed by this context's API routes; the assessment uses `006`'s voice channel for expressive items, with a separate scripted envelope (OUT-I2) | Children take assessments on the same tablet without a second app; the envelope keeps assessment free of tutoring moves |

## How the code realises the spec

```text
src/arkacademy/outcomes/
├── domain/        # protocol.py, enrollment.py, assessment.py (envelope, ACKS), decision.py
├── application/   # held_out.py (HeldOutPort), exposure.py (index consumer), window_job.py, metrics.py, snapshot.py
├── adapters/      # pg_outcomes.py, survey routes
analysis/          # pinned analysis package (OUT-D9)
web/               # assessment screens, surveys
```

**Metrics dashboard (descriptive, during the pilot)**: completion, resumption, return, independent use, latency, safety
counts, cost per active learner-month; the learning endpoint and the willingness-to-pay result are not computed before
the snapshot (no interim analysis, FR-OUT-9).

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: PostgreSQL 16, schema `outcomes`; Parquet snapshots in object storage ·
**Testing**: pytest, Hypothesis (schedules, cohorts, sessions), mutmut (≥ 90 % on `outcomes/domain`), the analysis run
twice for determinism · **Constraints**: no metric from telemetry (OUT-D7); research data only under the `research` scope

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| OUT-I1 | `protocol.py`, `enrollment.py` guard | protocols in every status | `mu-1`…`mu-2` | locked hash round trip | — |
| OUT-I2 | `assessment.py` | sessions at every cursor | `mu-1`…`mu-3` | web assessment records every item | — |
| OUT-I3 | `enrollment.py` | cohorts with withdrawals | `mu-1`…`mu-3` | concurrent enrollments | — |
| OUT-I4 | `assessment.py`, `exposure.py` | open, closed, concealing sessions | `mu-1`…`mu-3` | administration racing a lesson start | — |
| OUT-I5 | `decision.py`, `analysis/` | snapshots and later writes | `mu-1`…`mu-3` | analysis container twice | — |
| OUT-P1 | `held_out.py`, `window_job.py`, `001` assembler | schedules, open lessons, window transitions | `mu-1`…`mu-3` | simulated four-learner pilot | — |

## Constitution check

- [x] Research data only with the `research` scope and the child's assent, under Korean law; offers to families only on the owner's word (I)
- [x] Context created on the owner's request of 2026-11-27 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] The decision is a deterministic function; models play no part (IV)
- [x] Paused lessons are handled at window boundaries (V)
- [x] Layer 3 here, with layers 1–2 as inputs (VI)
- [x] The vision gate is defined, not built, and needs a capability benchmark first (VII); metrics from event logs and billing exports only (VIII); one analysis package (IX)
- [x] Willingness to pay measured by behaviour, existing revenue not counted, three kinds of evidence labelled (X)

## As built and measurements (newest first)

Nothing is built yet.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
