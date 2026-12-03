# Plan: Learner progress

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-29 (LRN-2026-11-29)

## Decisions in force

Domain decisions LRN-D1 to LRN-D4, LRN-D6 to LRN-D9 and LRN-D11 to LRN-D13 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| LRN-D5 | The consumer is a handler of `009-platform`'s in-process outbox relay for the topics `tutoring.evidence` and `tutoring.lifecycle`; each event is applied in one transaction: gate share lock (FAM-P1), the learner's row lock (A4), `ApplyEvidence` or `ApplyLesson`, `processed_events` row | At-least-once delivery with an idempotent, gate-checked apply (LRN-P1); no broker (constitution IX) |
| LRN-D10 | The ports of the application layer are asynchronous (asyncpg is the only permitted PostgreSQL driver: Dependency Rule 4, `pyproject.toml`) and the domain is synchronous and pure; the in-memory store and the PostgreSQL store implement the same unit-of-work port, and the integration tests run the same consumer over both, a differential test comparing them | The relay and the repositories of `009` are asynchronous; the in-memory store is the fast oracle for the property and mutation tests, and the real database is checked against it, not the other way round |

## How the code realises the spec

```text
src/socratic_ai_tutor/progress/
├── domain/evidence.py        # Evidence, LessonFact, Kind, Outcome: the closed record that intake keeps (built)
├── domain/word.py            # F: WordSnapshot σ, step, fold; the boxes and intervals (built)
├── domain/progress.py        # LearnerProgress: E, Life, σ, version, ApplyEvidence, ApplyLesson, as_of, rehydrate, due, Purge (built)
├── domain/report.py          # GuardianReport, ReportPeriod, build_report: the closed record of LRN-I4 (built)
├── application/ports.py      # ProgressUnitOfWork, ProgressTransaction, GateAccess, drop_reason (the gate's types are family.contracts') (built)
├── application/intake.py     # the anti-corruption layer for QuestionResolved and SessionClosed (built; LRN-D6, S4.4)
├── application/consumer.py   # the outbox handler and the deletion handler (built; LRN-D5)
├── application/queries.py    # due_reviews (FR-LRN-4), progress_view (built)
├── application/reports.py    # the weekly job and the guardian's view and text (built; LRN-D6, FR-LRN-7)
├── application/templates.py  # the fixed Korean and English wording (built; provisional, LRN-Q2)
├── application/audit.py      # the nightly outbox and report audits (built; SC-LRN-2, SC-LRN-4)
├── adapters/memory.py        # the in-memory store (built)
├── adapters/pg_progress.py   # PgProgressStore on asyncpg, with the audit connection (built)
├── adapters/family.py        # FamilyGate (GateAccess over family.contracts.ChildGate), ProgressPurgeTarget (built; LRN-D11, LRN-D13)
├── adapters/migrations/0001_progress.sql   # schema progress (built; checked against PostgreSQL 16)
└── contracts/__init__.py     # ProgressPort, ProgressView (+ for_curriculum), ItemRef (curriculum's), GuardianReports, GuardianReportView (built)
```

The progress view is a screen of the parent portal in `web/`, served by a read-only API route.

## Technical context

**Language/runtime**: Python 3.12 or later (run here on 3.13) · **Storage**: PostgreSQL 16, schema `progress`, through asyncpg ·
**Testing**: pytest, Hypothesis, mutmut (≥ 90 % on `progress/domain`, ≥ 80 % on `progress/application`), the throwaway PostgreSQL 16
of `tests/pg.py` (a real server on a Unix socket; the tests skip where it is not installed) · **Constraints**: no performance scores
shown to guardians (FR-LRN-6); the domain is pure and synchronous, the application's ports are asynchronous (LRN-D10)

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| LRN-I1 | `domain/progress.py` (`apply_evidence`), `domain/word.py` | `F` of random evidence sets built by the oracles; new, duplicate, early, late records | `mu-1`…`mu-4` | unique index; rehydration; in-memory against PostgreSQL | — |
| LRN-I2 | `domain/word.py` (recall steps) | snapshots `F(E)`, one more record of each outcome (incl. unverified); the converse of P | `mu-1`…`mu-4` | rehydration; mastery through the consumer in every delivery order | — |
| LRN-I3 | `domain/word.py` (box, schedule) | snapshots with every box and state, every outcome | `mu-1`…`mu-3` | due-review query in memory and against PostgreSQL | — |
| LRN-I4 | `domain/report.py`, `application/reports.py`, `templates.py`, intake | stores whose reports the oracle built; render at any cut-off and recompute | `mu-1`…`mu-4` | report during evidence application; nightly re-render audit; guardian's scope (the endpoint is T041, built in `004`'s parent portal: FAM-2026-11-29 b) | — |
| LRN-P1 | `application/consumer.py`, gate lock, unique `processed_events` | stores built through the port: any applied subset, any gate status, a purge done or pending | `mu-1`…`mu-3` | consumer crash; revoke race; redelivery after purge, in memory and against PostgreSQL | SHOULD |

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

- **2026-11-29** (LRN-2026-11-29), `004`'s real gate and `003`'s types (INTEGRATION 1, T036a, T040): the stand-ins of
  `application/ports.py` are gone (`GateToken`, `ConsentStatus`, `ChildGate`, `WordLabels`; `ItemRef` of `contracts`): the tokens are
  `family.contracts.GateToken`s, `drop_reason(token)` reads their `consent_status`, `GateAccess` (`share`, `read`) is the port of the
  stores and `adapters/family.py` makes it of `ChildGate.token` (`FamilyGate`) and adds `ProgressPurgeTarget`; `PgProgressStore` is
  built with the gate and an optional audit connection, and both stores ask the token again before they write; `ReportService` takes
  `curriculum.contracts.WordLabels`; `progress.contracts.ProgressView.for_curriculum` is the conversion (LRN-D12). **545 tests** in
  `tests/{unit,property,integration,contract}/progress` (324, 60, 119 and 42; 483 before) and 16 in `tests/integration/cross`
  (revocation, deletion, re-consent, the curriculum; 20 since the voice gateway joined them, VOX-2026-11-29), the PostgreSQL ones on
  `004`'s real gate and its forced row-level security (re-run on 2026-11-29 after the voice swap: the 21 curated mutants are still all KILLED);
  the tests marked as evidence: LRN-I1 16, LRN-I2 19, LRN-I3 27, LRN-I4 41, LRN-P1 98. `tools/run_mutants.py`: the 21 curated mutants
  (the 18 of before, `LRN-P1/mu-1` and `mu-2` rewritten for the new reading of the token, and `mu-4` to `mu-6` added) are all KILLED.
  `mutmut` on `progress/domain` and `progress/application` after the swap: **domain 480 of 481 (99.8 %), application 538 of 539
  (99.8 %)**; the two survivors are the equivalent mutants of 2026-11-28 (the default of a `Protocol` method's `read_only`, and
  `>=` for `>` in `apply_evidence`). *Defects found by the swap, fixed, each with a test*: see the History entry of the same date
  (a repository that wrote under any token, the read that the real gate does not have, the privilege that the first reading of T036
  needed, the audit that the application's connection cannot make, the two `ProgressView` types). Found in the family context's storage
  by this swap and reported, not changed: with forced row-level security on the gate, a read without the child's scope sees no row (a
  token that permits nothing: fail closed), so the transaction factory that `FamilyGate` is given (`begin(learner_id)`) must open the
  family storage's transaction in the learner's scope. Not built: T036 (the registration with `009`'s relay and the grants and roles
  of the deployment: the progress migration grants nothing to `socratic_ai_tutor_app` yet, and the platform's registry has no audit role,
  only cross-child roles with their own `SELECT` policy), T037, T038, T042, as before. T041 (the progress screen and its read-only
  route) was built afterwards, in `004`'s parent portal (FAM-2026-11-29 b).

- **2026-11-28** (LRN-2026-11-28), the first code: `progress/domain` (`evidence.py`, `word.py`, `progress.py`, `report.py`),
  `progress/application` (`ports.py`, `intake.py`, `consumer.py`, `queries.py`, `reports.py`, `templates.py`, `audit.py`),
  `progress/contracts`, `progress/adapters` (`memory.py`, `pg_progress.py`, `migrations/0001_progress.sql`): 1043 lines in the
  domain and the application. **483 tests** in 21 s without the database and 28 s with it: unit 314, property 60 (Hypothesis:
  `pt-init`, `pt-step` over states built from J by independent oracles, `pt-trace` state machines with ghost records), integration
  80 (the consumer, store, gate, reports and audits in memory; 21 of them against a real PostgreSQL 16: the migration, the unique
  keys, rollback of a killed transaction and of a dead connection, the share lock a revocation waits for, repeatable read,
  row-level security through the adapter, and a differential test of the two stores), contract 29 (the intake against rows
  written from `001`'s published language); 151 of them carry the invariant markers. `tools/check_invariants.py` passes in both
  modes (`--code --only LRN`); `lint-imports` keeps 3 contracts. `tools/run_mutants.py`: the 18 curated mutants of LRN-I1 to
  LRN-I4 and LRN-P1 are all killed by their own invariant's tests (four were reworded: see the History). `mutmut run` on
  `progress/domain` and `progress/application`: **domain 480 of 481 killed (99.8 %), application 536 of 537 (99.8 %)**; the first
  run killed 99.6 % and 93.7 %, and the tests added for its survivors are `tests/unit/progress/test_consumer.py` (the edges of
  the consumer: another topic, a row that names no one, malformed payloads, the counters), the machine's time zone in intake, the
  reports a rehydration keeps, the audit's read-only transaction. The two survivors are equivalent mutants: the default
  `read_only=False` of a method of a `Protocol` (a stub, never run), and `e.key >= word.last_key` in `apply_evidence` (a new
  record cannot have the last key: an equal key is an equal event id, which the duplicate check handled before). Defects found by
  the tests while building: a delivery dropped under a revocation and delivered again under a new consent left a `dropped` row for
  an applied event (the `pt-step` of LRN-P1 found it: one row per event, an applied row never replaced); a role is a server's, not a
  database's (the PostgreSQL tests use one role per test); `SELECT … FOR SHARE` needs the UPDATE privilege on `004`'s gate table
  (T036); `run_mutants.py` collects the whole `tests/` tree, so a collection error in another context's half-built test file stops it
  before it reaches ours: the 18 mutants were run, all killed, on a copy of the repository that holds only this context and the shared
  kernel (`--root`), and the three of LRN-P1 once on the real root; run them all on the real root again when the others' tests collect
  (`run_mutmut.py` selects only this context's test directories and is not affected).
  Not built: T036 to T042 of [tasks.md](./tasks.md): the registration with the relay and with `family.deletion`, the weekly job's
  schedule and channel, `001`'s code for its amended contract (LRN-Q3: until `001` emits the additive fields no lesson or minute is reported), the screen
  and route in `web/`, the owner's review of the wording (LRN-Q2), and `curriculum.contracts.ItemRef`. (The model-gateway import
  contract is in `.importlinter` since LRN-2026-11-28 b.) Not measured: SC-LRN-1 (the delay from a lesson event to its application) and SC-LRN-2 and
  SC-LRN-4 on a pilot's data; the TLA+ model of the relay (a SHOULD).

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
