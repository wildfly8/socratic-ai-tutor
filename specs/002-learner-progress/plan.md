# Plan: Learner progress

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Data model**: [data-model.md](./data-model.md) · **Last amended**: 2026-12-03 (LRN-2026-12-03 c: built, "As built" with the measurements; before: LRN-2026-12-03 b: the redefinition for the Socratic tutor, "As planned"; the stale statements of T050 corrected; before: LRN-2026-11-29)

## Decisions in force

Domain decisions LRN-D1 to LRN-D4, LRN-D6 to LRN-D9 and LRN-D11 to LRN-D16 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| LRN-D5 | The consumer is a handler of `009-platform`'s in-process outbox relay (`platform.application.relay`) for the topics `tutoring.evidence` and `tutoring.lifecycle`, whose events are `@v2` (`001` TUT-2026-12-03 b); each event is applied in one transaction: gate share lock (FAM-P1), the learner's row lock (A4), `ApplyEvidence` for every record of the event (A5) or `ApplySession`, `processed_events` row (restated 2026-12-03 b) | At-least-once delivery with an idempotent, gate-checked apply (LRN-P1); no broker (constitution IX) |
| LRN-D10 | The ports of the application layer are asynchronous (asyncpg is the only permitted PostgreSQL driver: Dependency Rule 4, `pyproject.toml`) and the domain is synchronous and pure; the in-memory store and the PostgreSQL store implement the same unit-of-work port, and the integration tests run the same consumer over both, a differential test comparing them | The relay and the repositories of `009` are asynchronous; the in-memory store is the fast oracle for the property and mutation tests, and the real database is checked against it, not the other way round |

## How the code realises the spec

The tree below was the **planned** one (LRN-2026-12-03 b) and is the one built (LRN-2026-12-03 c, "As built"); "kept" says a module survived in shape. `domain/word.py` and the Korean catalogue are deleted.

```text
src/socratic_ai_tutor/progress/
├── domain/evidence.py        # Evidence (concept, inquiry, claim, outcome), SessionFact, Outcome: the closed record that intake keeps (re-made)
├── domain/concept.py         # F: ConceptSnapshot σ, step, fold, confidence; the boxes and intervals (re-made; replaces word.py)
├── domain/progress.py        # LearnerProgress: E, Life, σ, version, ApplyEvidence, ApplySession, as_of, rehydrate, due, resolved_claims, Purge (re-made)
├── domain/report.py          # ProgressReport, ReportPeriod, build_report: the closed record of LRN-I4 (re-made)
├── application/ports.py      # ProgressUnitOfWork, ProgressTransaction, GateAccess, drop_reason (the gate's types are family.contracts'); a port for the learner's zone (kept, extended)
├── application/intake.py     # the anti-corruption layer for QuestionResolved@v2 and SessionClosed@v2 (re-made; LRN-D6, LRN-D14, S4.4)
├── application/consumer.py   # the outbox handler and the deletion handler; all records of an event in one transaction (kept, extended; LRN-D5, A5)
├── application/queries.py    # due_reviews as ConceptRefs, progress_view with the claims resolved per inquiry (re-made; FR-LRN-4)
├── application/reports.py    # the weekly job and the learner's and the guardian's view and text (re-made; LRN-D6, LRN-D16, FR-LRN-7)
├── application/templates.py  # the fixed English wording; the Korean catalogue is deleted (re-made; provisional, LRN-Q2)
├── application/audit.py      # the nightly outbox and report audits (kept; SC-LRN-2, SC-LRN-4)
├── adapters/memory.py        # the in-memory store (re-made for concepts)
├── adapters/pg_progress.py   # PgProgressStore on asyncpg, with the audit connection (re-made for concepts)
├── adapters/family.py        # FamilyGate (GateAccess over family.contracts.LearnerGate), ProgressPurgeTarget (kept; LRN-D11, LRN-D13)
├── adapters/migrations/0001_progress.sql   # schema progress, rewritten for concepts (nothing was deployed); checked against PostgreSQL 16
└── contracts/__init__.py     # ProgressPort, ProgressView (+ for_curriculum), ConceptProgress, ReportView, LearnerReports (re-made; contracts/progress-api.md)
```

The route that serves the progress view and the report is read-only and is called by `004`'s learner screen and guardian portal (FAM-D38); the screens are not this context's.

## Technical context

**Language/runtime**: Python 3.12 or later (run here on 3.13) · **Storage**: PostgreSQL 16, schema `progress`, through asyncpg · **Testing**: pytest, Hypothesis, mutmut (≥ 90 % on `progress/domain`, ≥ 80 % on `progress/application`), the throwaway PostgreSQL 16 of
`tests/pg.py` (a real server on a Unix socket; the tests skip where it is not installed) · **Constraints**: no scores, rankings, comparisons or feelings in any report (FR-LRN-6); no model on the report path; the domain is pure and synchronous, the application's ports are asynchronous
(LRN-D10); no learner words and no grade are kept (S4.4)

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| LRN-I1 | `domain/progress.py` (`apply_evidence`), `domain/concept.py` | `F` of random evidence sets built by the oracles; new, duplicate, early, late records; records of one event | `mu-1`…`mu-4` (re-made) | unique index; rehydration; in-memory against PostgreSQL | — |
| LRN-I2 | `domain/concept.py` (the outcome steps) | snapshots `F(E)`, one more record of each outcome (unverified included); the confidence; the converse of P | `mu-1`…`mu-4` (re-made) | rehydration; understanding through the consumer in every delivery order | — |
| LRN-I3 | `domain/concept.py` (box, schedule) | snapshots with every box and state, every outcome | `mu-1`…`mu-3` (re-made) | due-review query in memory and against PostgreSQL | — |
| LRN-I4 | `domain/report.py`, `application/reports.py`, `templates.py`, intake | stores whose reports the oracle built; render at any cut-off and recompute; both audiences | `mu-1`…`mu-4` (re-made) | report during evidence application; nightly re-render audit; the learner's and the guardian's scope (the route is `004`'s) | — |
| LRN-P1 | `application/consumer.py`, gate lock, unique `processed_events` | stores built through the port: any applied subset, any gate status, a purge done or pending, events of several records | `mu-1`…`mu-6` (re-made) | consumer crash, between the records of one event too; revoke race; redelivery after purge, in memory and against PostgreSQL | SHOULD |

## Constitution check

- [x] Evidence applied only with active consent; purge on deletion; no learner words kept (I)
- [ ] A dated amendment in the owning context's spec before code (II): LRN-2026-12-03 b is written and LRN-2026-12-03 c records the build; the owner's confirmation of the proposed decisions LRN-D14 to LRN-D16 (T051) is still open (the code wave ran under the owner's authorisation of 2026-12-03, "finish all above E2E autonomously", and the decisions are built as proposed)
- [x] Every invariant has its proof and evidence plan (III)
- [x] No model in this context (IV)
- [x] State recomputable from evidence (V)
- [x] GS-LEARN-01 to GS-LEARN-04, GS-ASR-04, GS-PRIV-01 and GS-CONSENT-01 cover it (VI)
- [x] No new modality (VII); no learner data in telemetry (VIII); no new infrastructure (IX)
- [x] Reports state only what the evidence shows; an unverified articulation is not understanding; no model in the report path (X)

## As planned (2026-12-03 b): what code changes, and in what order

The redefinition was **specification only** in LRN-2026-12-03 b (built in LRN-2026-12-03 c: see "As built"). The code followed in the order below, test first, one step per working-tree-green stopping point; each step is a task of phase 2 of [tasks.md](./tasks.md). The owner's confirmation of the proposed decisions
(LRN-D14 to LRN-D16) comes before step 1.

0. **Preconditions across contexts.** `001` publishes `QuestionResolved@v2` and `SessionClosed@v2` as specified (its code wave); `003` publishes `ConceptRef`, `ConceptLabels` and the `ProgressView` of `next_inquiry` (CUR-D37); `004` publishes the learner's declared time
   zone to this consumer (LRN-Q4; until then one configured zone, UTC by default) and its report routes follow `ReportView` (FAM-D38). The mechanical rename (`child_*` to `learner_*`, `word_*` to `concept_*`) was a separate change after the behaviour (`child_*` to `learner_*` done 2026-12-06, 004 T136).
1. **Evidence first** (T052): strategies and independent oracles for concepts (the oracles read LRN-I2's P and LRN-I4's P (a) to (d) from the evidence alone), contract tests of intake against rows written from `001`'s `@v2` language.
2. **The domain** (T053): `evidence.py` (the four outcomes, the concept, the inquiry and the claim), `concept.py` (the fold, the confidence), `progress.py` (`ApplyEvidence` keyed by `(event, concept)`, `ApplySession`, the claims resolved), `report.py` (`ProgressReport`); `word.py` is deleted.
3. **The five invariants' evidence** (T054 to T058): `pt-init`, `pt-step`, `pt-trace`, unit and integration tests re-made for concepts, with the 21 curated mutants re-made against the new code (ids and counts unchanged).
4. **Intake and the consumer** (T059, T060): the total decoder for `@v2`, one record for each concept of a question's claim, the zone port; all the records of an event in one transaction, with a crash test between two of them (A5).
5. **Queries, reports and contracts** (T061 to T063): `due_reviews` as `ConceptRef`s, `progress_view` with `resolved_claims` and `for_curriculum()`, both audiences of the report and the English catalogue, `progress.contracts` replaced and contract-tested.
6. **Adapters** (T064): `0001_progress.sql` rewritten for concepts (the tables of data-model §5; nothing was deployed, so the earlier tables are replaced and not migrated: the migration policy of `009` for undeployed migrations is to be confirmed), the in-memory and PostgreSQL stores, the family adapter, the integration tests on `004`'s real gate.
7. **Wiring** (T036, T037, T038): registration with the relay, the deletion manifest, the grants and the audit role, the weekly job and its notice, `001`'s emitting code; the relay and the scheduler exist (`platform.application.relay`, `platform.contracts.jobs`, PLT-D26), the open points are the roles (PLT-Q11) and the channel (LRN-Q6).
8. **Measure and close** (T065, T066): mutation (`tools/run_mutmut.py progress`: ≥ 90 % on the domain), `python3 tools/check_invariants.py --code --only LRN`, the figures into "As built", the earlier tests and fixtures deleted in the commits that replace them.

**Kept**: the consumer's structure and the gate integration (LRN-D11), the purge target (LRN-D13), the audits, the report's cut-off (LRN-D8), the two-store differential test. **Deleted**: `word.py` and `WordSnapshot`, the introduction and recall kinds, the Korean templates and the
`ko` language, the lesson-fact name, `WordLabels` and `ItemRef` (replaced by the concept types), the default zone of the earlier pilot, the caller-named completed plans, and the tests, fixtures and golden Korean texts that covered them (the 21 patches are re-made, not deleted: their ids stay).
**Not decided here**: the intervals (LRN-Q1), the wording (LRN-Q2), the zone's source (LRN-Q4), the notice channels (LRN-Q6).

## As built and measurements (newest first)

*The first entry is the build of the redefinition (understanding evidence per concept, LRN-2026-12-03 c). The entries below it describe the build of progress per word (2026-11-28 and 2026-11-29): the code, the 545 tests, the 21 curated mutants and the measurements are those of that design, which the first entry re-made; they are kept as the record.*

- **2026-12-03** (LRN-2026-12-03 c), the redefinition built: phase 2 of [tasks.md](./tasks.md), T052 to T066, in the order of "As planned", the tests
  of each step before its code. `progress/domain` (`evidence.py`, `concept.py`, `progress.py`, `report.py`; `word.py` is deleted), `progress/application` (`ports.py`,
  `intake.py`, `consumer.py`, `queries.py`, `reports.py`, `templates.py`, `audit.py`), `progress/contracts`, `progress/adapters` (`memory.py`, `pg_progress.py`, `family.py`,
  `migrations/0001_progress.sql`): **1181 lines in the domain and the application** (1043 before), 1875 in the package. **720 tests** in
  `tests/{unit,property,integration,contract}/progress` (396, 78, 150 and 96; 545 before), all passing in 194 s on the `ci` profile (500 examples a property) with a
  real PostgreSQL 16, 49 of them against the database (they skip under the `mutants` profile): unit (the fold, the intake, the consumer, the templates, the contracts),
  property (`pt-init` and `pt-step` over states built from J by independent oracles that read LRN-I2's P and LRN-I4's P from the evidence alone, and `pt-trace` state machines
  with ghost records for the fold, the delivery and the reports), integration (the consumer, the store, the gate, the reports and the audits in memory and, for the store, against
  PostgreSQL: the migration, the unique keys, the table constraints that encode LRN-I2 and LRN-I3, the rollback at each of the twelve statements of a two-concept event, the
  share lock a revocation waits for, forced row-level security, a differential test of the two stores) and contract (the intake against 27 rows written from `001`'s `@v2`
  language, and the conformity of `progress.contracts` with `003`'s types and with the removal of the earlier names); the tests marked as evidence: LRN-I1 29, LRN-I2 27,
  LRN-I3 32, LRN-I4 58, LRN-P1 119. `tools/run_mutants.py`: **the 21 curated mutants, re-made with the same ids and counts (LRN-I1 4, LRN-I2 4, LRN-I3 3, LRN-I4 4, LRN-P1 6), are
  all KILLED**, on a copy of the tree without `tests/integration/cross/test_progress_curriculum.py`, which cannot yet be imported (T067); 20 of the 21 are killed by the property
  and unit tests alone, and `LRN-P1/mu-5` (the family adapter letting go of the gate's lock early) by the integration tests on the in-memory family gate; the patches apply
  to the final source without offset. `mutmut` (`tools/run_mutmut.py progress`, a fresh run): **domain 507 of 508 detected (99.8 %), application 619 of 630 (98.3 %)**. Of the 12 survivors,
  three are equivalent or unreachable (`>=` for `>` in `apply_evidence`: an equal key is a record already applied, which the duplicate check decided first; the default `read_only` of a
  method of a `Protocol`, a stub never run; the result of the second ignore check of `consumer._process`, which the topic check of `handle` and `is_ignored` make unreachable) and nine were
  not: the guard of `concept_progress` against a snapshot with evidence but no inquiry or no schedule (no reachable state is one), and the order of the intake's id checks before its "no
  concepts" check. Two tests were added for those nine (`test_a_snapshot_with_no_inquiry_or_no_schedule_…` in `tests/integration/progress/test_queries.py` and
  `test_one_bad_id_makes_a_row_without_concepts_malformed_…` in `tests/unit/progress/test_intake.py`) and each of the nine was checked by hand to be killed by them on a scratch copy; `mutmut`
  was not run again, so the figures above are those of the run before the two tests. ruff (the package and its tests) and mypy (the package, strict) are clean, and the progress paths are in the `strict` list of the
  gate (`pyproject.toml`; the progress baseline records are deleted); `lint-imports` keeps 9 contracts, the one that keeps the model gateway out of this context (LRN-I4 S4.3) among them;
  `tools/check_invariants.py` passes in both modes (`--code --only LRN`; 53 invariants and 203 curated mutants in the repository).
  **Deviations from "As planned"**: the port of the learner's zone is `LearnerZones` in `ports.py` and its configured implementation `ConfiguredZone` is in `intake.py` (UTC until `004` publishes
  the zone: LRN-Q4); `adapters/family.py` keeps its name and the `learner_id` of `004`'s gate (everything new says `learner`); `ConceptRef` is `003`'s own class (`progress.ConceptRef` is
  `curriculum.ConceptRef`, checked by the conformity test), so this context defines no fallback type. *Found while building* (no invariant weakened; data-model.md and the contract say what the
  code does): the five items of the History entry of this date. *Not built*, as before: T036 (the registration with the relay and the deletion manifest, the grants and the audit role:
  PLT-Q11), T037 (the weekly job and its notice: LRN-Q6), T038 (`001`'s code for `@v2`), T042 and T051 (the owner's), T045 (the test over `001`'s real outbox rows); and T067, the files of
  other contexts that still use the earlier names. *Not measured*: SC-LRN-1 (the delay from a session event to its application), SC-LRN-2 and SC-LRN-4 on a pilot's data (the audits are built and
  tested); the TLA+ model of the relay (a SHOULD).

- **2026-11-29** (LRN-2026-11-29), `004`'s real gate and `003`'s types (INTEGRATION 1, T036a, T040): the stand-ins of
  `application/ports.py` are gone (`GateToken`, `ConsentStatus`, `LearnerGate`, `WordLabels`; `ItemRef` of `contracts`): the tokens are
  `family.contracts.GateToken`s, `drop_reason(token)` reads their `consent_status`, `GateAccess` (`share`, `read`) is the port of the
  stores and `adapters/family.py` makes it of `LearnerGate.token` (`FamilyGate`) and adds `ProgressPurgeTarget`; `PgProgressStore` is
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
  by this swap and reported, not changed: with forced row-level security on the gate, a read without the learner's scope sees no row (a
  token that permits nothing: fail closed), so the transaction factory that `FamilyGate` is given (`begin(learner_id)`) must open the
  family storage's transaction in the learner's scope. Not built: T036 (the registration with `009`'s relay and the grants and roles
  of the deployment: the progress migration grants nothing to `socratic_ai_tutor_app` yet, and the platform's registry has no audit role,
  only cross-learner roles with their own `SELECT` policy), T037, T038, T042, as before. T041 (the progress screen and its read-only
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
