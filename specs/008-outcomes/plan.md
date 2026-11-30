# Plan: Outcomes and MVP acceptance

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-29 (OUT-2026-11-29 b: the build continued and measured; before it OUT-2026-11-29: built; before it OUT-2026-11-27 b)

## Decisions in force

Domain decisions OUT-D1 to OUT-D8, OUT-D11 to OUT-D14, OUT-D16 to OUT-D23, OUT-D28 and OUT-D29 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| OUT-D9 | The analysis pipeline is a separate Python package `analysis/`, pinned by a digest of its code, run on a snapshot exported as content-addressed files (amended OUT-2026-11-29 by OUT-D15: the statistics are in the standard library, the snapshot is canonical JSON, and the container image and the Parquet export are not built) | OUT-I5: the decision is a reproducible function of fixed inputs |
| OUT-D10 | The assessment module and the surveys are screens of the web client and the parent portal, backed by this context's API routes; the assessment uses `006`'s voice channel for expressive items, with a separate scripted envelope (OUT-I2). Built here: the backend (`assessment_service.py`, `surveys.py`); the screens are not | Children take assessments on the same tablet without a second app; the envelope keeps assessment free of tutoring moves |
| OUT-D15 | The pinned analysis uses the standard library only and computes the primary estimand of OUT-D4 as the mean over completers of each child's gain difference with a percentile interval from a **cluster bootstrap over children** (estimator id `cluster-bootstrap-v1`, the protocol's `analysis.estimator`): its own generator (SplitMix64, `below(n)` by rejection), `Fraction` arithmetic, the Wilson interval for SC-OUT-11 and the t interval through integer square roots, so that a result is a function of the snapshot, the plan and the seed on every machine and Python. The mixed-effects logistic model and multiple imputation of [pilot-protocol.md](./pilot-protocol.md) are not built; the sensitivity analyses are the paired t quantities, the estimate without children with outside exposure, by stratum, and with non-completers as no gain. The snapshot goes in as canonical JSON (the tables' `to_jsonable`), not Parquet; `digest()` is the SHA-256 of the package's source files (amends OUT-D9; OUT-Q9) | The repository carries no statistics library (a dependency to decide with `009`), and OUT-I5 needs bit-for-bit reproducibility, which `random` and floats do not promise across versions; the estimand is the same and the cluster bootstrap respects the within-child structure. Rejected: `random` and floats; adding `statsmodels` and `numpy` unpinned |
| OUT-D24 | Owner-only transitions take an `OwnerWord(action, reference, given_at)` as an argument, checked with `reference_for(word, action)`: the lock, an enrollment, the offer's record, the acceptance import (and the decline import) and the decision each refuse without the word for their own action (`owner_word_required`), and the event keeps the word's reference. **No production module constructs an `OwnerWord`**; `tests/unit/outcomes/test_owner_only.py` scans the package and `analysis/` for a construction, an entry point, a scheduler, a messaging or network client and `subprocess`, and checks that the draft of the pilot protocol cannot be locked by any word. The owner's console that will make the word is not in this repository | AGENTS.md: a pilot enrollment, the lock, contacting a guardian, an offer and an acceptance decision run only on the owner's word. A guard that anything can satisfy is not a guard; building the state machine and not the performer leaves nothing that could act on its own |
| OUT-D25 | Storage is one append-only event log per stream (`event_log`), whose events are folded by the aggregates, plus three projections and two lock tables: `enrollment_state` (the register's read model of one child, written in the transaction that appends the register's events), `ledger_session` (the exposure index) and `snapshot`; `register_lock` and `child_lock` are what the transactions lock, always the register first and then a child. Scopes (`cohort`, `ops`, `child`) follow from the stream and row-level security is forced. A deletion is `outcomes.purge_child` (OUT-D17). The in-memory store has the same promises (`tests/unit/outcomes/test_memory_store.py`) and the PostgreSQL store is run against the same service tests | The proofs' assumptions A1 to A3 are enforced by the database as well as by the code (a trigger refuses to change a log, an assignment or a snapshot), and the child-scoped read of the held-out set (PLT-P2) needs a table it may read without the register |
| OUT-D26 | Exact arithmetic and one canonical form: every share, threshold and estimate is a `Fraction` or an integer, a float and an unaware datetime have no canonical form and are refused, hashes are SHA-256 over canonical JSON (`domain/canonical.py`), and the codec reads a value only by its declared type and never quotes the data in an error | OUT-I1 and OUT-I5 stand on hashes that must be equal on every machine; a rounded threshold is a changed protocol |
| OUT-D27 | The neighbours that are not built (`001`'s session index and lesson control, `007`'s reports, `009`'s cost exports) are ports in `application/ports.py`, each with a fake in `tests/integration/outcomes/fakes.py` that is held to contract tests (`tests/contract/outcomes/`: the assembler's duties, the lifecycle rows) and listed in [contracts/ports.md](./contracts/ports.md) with what a real implementation must provide | The context can be built and measured now, and the real implementation has a checklist to pass |

## How the code realises the spec

```text
src/arkacademy/outcomes/
├── domain/        # pure: standard library and arkacademy.shared only
│   ├── canonical.py   # canonical JSON and SHA-256 content hashes (A2)      owner.py     # OwnerWord, OwnerAction, reference_for (OUT-D24)
│   ├── words.py       # WordRef, WordSets (T, U, set C)                      schedule.py  # the calendar in Korea, blackout days, windows
│   ├── protocol.py    # PilotProtocol: Draft, Edit, Lock, Amend, Close (OUT-I1)   draft_protocol.py  # pilot-protocol.md as content, never lockable
│   ├── enrollment.py  # the register: Enroll, Withdraw, OpenDelayWindow, Complete (OUT-I3, OUT-D16, OUT-D17)
│   ├── assessment.py  # the session: Prompt, Repeat, Response, Acknowledge, End, Withdraw; ACKS; scoring (OUT-I2, OUT-I4)
│   ├── exposure.py    # SessionFact, Exposure, ExposureLedger (OUT-I4)       held_out.py  # held_out_words, lessons_to_end (OUT-P1, OUT-D22)
│   ├── rows.py, snapshot.py  # the snapshot's rows and the content-addressed Snapshot (OUT-I5)
│   ├── metrics.py, cost.py   # the criteria of acceptance-criteria.md as pure functions; unit economics (OUT-D18)
│   ├── decision.py    # the rule (evaluate), AcceptanceDecisions, Issue, reproduces (OUT-I5, OUT-D19)
│   └── survey.py, offer.py   # surveys as data and scoring (OUT-D20); the offer's record and its seven days (OUT-D12)
├── application/   # use cases over ports; no vendor, no framework
│   ├── ports.py            # the unit of work, the neighbours' ports, the stream names
│   ├── protocol_service.py, enrollment_service.py   # draft, lock, amend, close; open the register, enroll, withdraw, complete
│   ├── held_out.py         # HeldOutService: the held-out set in the caller's transaction, nothing cached (OUT-P1 S1)
│   ├── window_job.py       # DelayWindowJob.run_for / run_all: end the lessons, then open the window (a function; OUT-P1 S3)
│   ├── exposure.py         # ExposureConsumer of tutoring.lifecycle (OUT-I4 A3)
│   ├── assessment_service.py  # items from 003's assets, the scripted session, the delayed item on the exposure index (OUT-I2, OUT-I4)
│   ├── snapshot.py, decision_service.py  # export and the dashboard; freeze, issue (on the owner's word), verify (OUT-I5)
│   └── offers.py, surveys.py, evidence_package.py   # the offer's records, surveys, the fundraising package (OUT-D14)
├── adapters/      # the only place a format or a store appears
│   ├── memory.py           # InMemoryOutcomesStore (transactions, locks) and InMemoryHeldOut, the synchronous HeldOutPort
│   ├── codec.py            # the typed JSON codec of events and snapshot tables (total decoder)
│   ├── pg_outcomes.py, migrations/0001_outcomes.sql   # the PostgreSQL store and schema `outcomes` (OUT-D25)
│   ├── family.py           # OutcomesPurgeTarget: this context's entry in 004's deletion manifest (purges only when the gate says Deleted)
│   ├── pinned_analysis.py  # AnalysisPort over analysis/
│   └── evaluation.py       # 007's RunReport, CapabilityRow and ReviewSummary as the verdict, capability report, review rows and critical failures
└── contracts/     # HeldOutPort (alias HeldOut), re-exports curriculum ItemRef
analysis/          # the pinned analysis (OUT-D15): prng.py (SplitMix64), intervals.py (bootstrap, Wilson, t), endpoints.py, run()
tests/{unit,property,integration,contract}/outcomes/, tests/fixtures/outcomes/lifecycle/ (12 rows from the document, 6 recorded with `001`'s encoder and 7 derived
                   # from them), tests/mutants/OUT-*/ (17 curated mutants)
web/               # the assessment and survey screens: NOT BUILT
```

**Metrics dashboard (descriptive, during the pilot)**: completion, resumption, return, independent use, latency, safety
counts, cost per active learner-month; the learning endpoint and the willingness-to-pay result are not computed before
the snapshot (no interim analysis, FR-OUT-9). `metrics.dashboard` takes no assessment, survey or offer row, so it cannot show them.

## Technical context

**Language/runtime**: Python 3.12 (built and run on 3.13) · **Storage**: PostgreSQL 16, schema `outcomes`; the snapshot is a
canonical JSON text in `outcomes.snapshot` (a Parquet export is not built, OUT-D15) · **Testing**: pytest, Hypothesis (schedules,
cohorts, sessions, snapshots), mutmut (≥ 90 % on `outcomes/domain`, ≥ 80 % on `outcomes/application`), the analysis run twice (and in
two processes with other hash seeds) for determinism · **Constraints**: no metric from telemetry (OUT-D7); research data only under
the `research` scope; no real child data anywhere (synthetic learners, cohorts and results only)

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| OUT-I1 | `protocol.py`, `enrollment.py` guard | protocols in every status, lockable and not (`test_protocol_lock.py`; the oracle `lockable` restates OUT-D28) | `mu-1`…`mu-2` | the locked hash survives the store and the analysis reads the locked content; PostgreSQL | — |
| OUT-I2 | `assessment.py`, `assessment_service.py` | sessions at every cursor (`test_assessment.py`) | `mu-1`…`mu-3` | a whole assessment through the service records every item; the same words to a child who is right, wrong or silent | — |
| OUT-I3 | `enrollment.py`, `enrollment_state` constraints | cohorts with withdrawals (`test_assignment.py`) | `mu-1`…`mu-3` | concurrent enrollments never share a number, in memory and on PostgreSQL; the register is locked before a child, in every use case (`test_lock_protocol.py`) | — |
| OUT-I4 | `exposure.py`, `assessment_service.py` | open, closed, concealing and unknown sessions (`test_spacing.py`) | `mu-1`…`mu-3` | a lesson the ledger does not know still postpones the item, and one that only the ledger knows does too; an administration and a lesson start do not interleave; an administration locks the child exclusively | — |
| OUT-I5 | `decision.py`, `decision_service.py`, `analysis/` | snapshots and later writes (`test_decision.py`) | `mu-1`…`mu-3` | the analysis twice, in and out of process; a pilot to a decision that recomputes | — |
| OUT-P1 | `held_out.py`, `window_job.py`, `001` assembler (the reference assembler stands in) | schedules, open lessons, window transitions (`test_held_out.py`) | `mu-1`…`mu-3` | a simulated four-learner pilot in memory and on PostgreSQL; the start-versus-window race in both orders; the assembler contract; a lesson's start locks the child shared and the job exclusively | — |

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

*(OUT-2026-11-29; the measurements are in the first entry below, which is written when the mutation run ends.)*

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| A hand-written random generator, bootstrap and interval arithmetic in `analysis/` (OUT-D15) | OUT-I5 needs the same numbers on every machine and Python, and the repository carries no statistics library | `random` and floats are not specified across versions; an unpinned `numpy` and `statsmodels` would put the decision in a dependency that can change |
