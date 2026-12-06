# Plan: Outcomes and MVP acceptance

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-03 (OUT-2026-12-03 c: the code wave built, T101 to T109, with the "As built" entry and the code tree as it is; OUT-2026-12-03 b: the redefinition for a pilot with volunteer adult learners, an "As planned" section for the code wave; OUT-2026-12-03: the class pilot removed; before: OUT-2026-11-29 b: the build continued and measured; before it OUT-2026-11-29: built; before it OUT-2026-11-27 b)

## Decisions in force

Domain decisions OUT-D1 to OUT-D8, OUT-D11 to OUT-D14, OUT-D16 to OUT-D23, OUT-D28, OUT-D29 and OUT-D33 (OUT-D30 to OUT-D32 are withdrawn) are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| OUT-D9 | The analysis pipeline is a separate Python package `analysis/`, pinned by a digest of its code, run on a snapshot exported as content-addressed files (amended OUT-2026-11-29 by OUT-D15: the statistics are in the standard library, the snapshot is canonical JSON, and the container image and the Parquet export are not built) | OUT-I5: the decision is a reproducible function of fixed inputs |
| OUT-D10 | The assessment module and the surveys are screens of the web client (and the learner settings screen of `004`; the guardian's portal only for a minor, if the owner includes minors), backed by this context's API routes; the assessment uses `006`'s voice channel, or typed answers (`006` VOX-D24), for explain questions and choices, with a separate scripted envelope (OUT-I2). Built here: the backend (`assessment_service.py`, `surveys.py`); the screens are not | Learners take assessments in the same client without a second app; the envelope keeps assessment free of tutoring moves |
| OUT-D15 | The pinned analysis uses the standard library only and computes the primary estimand of OUT-D4 as the mean over completers of each learner's gain difference with a percentile interval from a **cluster bootstrap over learners** (estimator id `cluster-bootstrap-v1`, the protocol's `analysis.estimator`): its own generator (SplitMix64, `below(n)` by rejection), `Fraction` arithmetic, the Wilson interval for SC-OUT-11 and the t interval through integer square roots, so that a result is a function of the snapshot, the plan and the seed on every machine and Python. The mixed-effects logistic model and multiple imputation of [pilot-protocol.md](./pilot-protocol.md) are not built; the sensitivity analyses are the paired t quantities, the estimate without learners with outside exposure, by stratum, and with non-completers as no gain. The snapshot goes in as canonical JSON (the tables' `to_jsonable`), not Parquet; `digest()` is the SHA-256 of the package's source files (amends OUT-D9; OUT-Q9) | The repository carries no statistics library (a dependency to decide with `009`), and OUT-I5 needs bit-for-bit reproducibility, which `random` and floats do not promise across versions; the estimand is the same and the cluster bootstrap respects the within-learner structure. Rejected: `random` and floats; adding `statsmodels` and `numpy` unpinned |
| OUT-D24 | Owner-only transitions take an `OwnerWord(action, reference, given_at)` as an argument, checked with `reference_for(word, action)`: the lock, an enrollment, the offer's record, the acceptance import (and the decline import) and the decision each refuse without the word for their own action (`owner_word_required`), and the event keeps the word's reference. **No production module constructs an `OwnerWord`**; `tests/unit/outcomes/test_owner_only.py` scans the package and `analysis/` for a construction, an entry point, a scheduler, a messaging or network client and `subprocess`, and checks that the draft of the pilot protocol cannot be locked by any word. The owner's console that will make the word is not in this repository | AGENTS.md: a pilot enrollment, the lock, contacting a learner or a guardian, an invitation, an offer (dormant) and an acceptance decision run only on the owner's word. A guard that anything can satisfy is not a guard; building the state machine and not the performer leaves nothing that could act on its own |
| OUT-D25 | Storage is one append-only event log per stream (`event_log`), whose events are folded by the aggregates, plus three projections and two lock tables: `enrollment_state` (the register's read model of one learner, written in the transaction that appends the register's events), `ledger_session` (the exposure index) and `snapshot`; `register_lock` and `learner_lock` are what the transactions lock, always the register first and then a learner. Scopes (`cohort`, `ops`, `learner`) follow from the stream and row-level security is forced. A deletion is `outcomes.purge_learner` (OUT-D17). The in-memory store has the same promises (`tests/unit/outcomes/test_memory_store.py`) and the PostgreSQL store is run against the same service tests | The proofs' assumptions A1 to A3 are enforced by the database as well as by the code (a trigger refuses to change a log, an assignment or a snapshot), and the learner-scoped read of the held-out set (PLT-P2) needs a table it may read without the register |
| OUT-D26 | Exact arithmetic and one canonical form: every share, threshold and estimate is a `Fraction` or an integer, a float and an unaware datetime have no canonical form and are refused, hashes are SHA-256 over canonical JSON (`domain/canonical.py`), and the codec reads a value only by its declared type and never quotes the data in an error | OUT-I1 and OUT-I5 stand on hashes that must be equal on every machine; a rounded threshold is a changed protocol |
| OUT-D27 | The neighbours that are not built (`001`'s session index and lesson control, `007`'s reports, `009`'s cost exports) are ports in `application/ports.py`, each with a fake in `tests/integration/outcomes/fakes.py` that is held to contract tests (`tests/contract/outcomes/`: the assembler's duties, the lifecycle rows) and listed in [contracts/ports.md](./contracts/ports.md) with what a real implementation must provide | The context can be built and measured now, and the real implementation has a checklist to pass |

## How the code realises the spec

```text
src/socratic_ai_tutor/outcomes/
├── domain/        # pure: standard library and socratic_ai_tutor.shared only
│   ├── canonical.py   # canonical JSON and SHA-256 content hashes (A2)      owner.py     # OwnerWord, OwnerAction, reference_for (OUT-D24)
│   ├── claims.py      # InquiryPin, ClaimPin, ClaimKey, ItemSets (A, B, C), QuestionsPerClaim   schedule.py  # the relative calendar (ScheduleRules), the owner's enrollment days and blackout days
│   ├── protocol.py    # PilotProtocol: Draft, Edit, Lock, Amend, Close (OUT-I1)   draft_protocol.py  # pilot-protocol.md as content, never lockable
│   ├── enrollment.py  # the register: Enroll, Withdraw, OpenDelayWindow, Complete (OUT-I3, OUT-D16, OUT-D17)
│   ├── assessment.py  # the session: Prompt, Repeat, Response, Acknowledge, End, Withdraw; ACKS; scoring (OUT-I2, OUT-I4)
│   ├── exposure.py    # SessionFact, Exposure, ExposureLedger (OUT-I4)       held_out.py  # held_out_claims, lessons_to_end (OUT-P1, OUT-D22)
│   ├── rows.py, snapshot.py  # the snapshot's rows and the content-addressed Snapshot (OUT-I5)
│   ├── metrics.py, cost.py   # the criteria of acceptance-criteria.md as pure functions; unit economics (OUT-D18)
│   ├── decision.py    # the rule (evaluate), AcceptanceDecisions, Issue, reproduces (OUT-I5, OUT-D19)
│   └── survey.py, offer.py   # surveys as data and scoring (OUT-D20); the offer's record and its seven days (OUT-D12: dormant after T105)
├── application/   # use cases over ports; no vendor, no framework
│   ├── ports.py            # the unit of work, the neighbours' ports, the stream names
│   ├── protocol_service.py, enrollment_service.py   # draft, lock, amend, close; open the register, enroll, withdraw, complete
│   ├── refs.py, rubric.py  # the domain's pins as `003`'s InquiryRef and ClaimRef and back; TermRubricMatcher, the default RubricMatcher (OUT-D33)
│   ├── held_out.py         # HeldOutService: the held-out set (ClaimRefs) in the caller's transaction, nothing cached (OUT-P1 S1)
│   ├── window_job.py       # DelayWindowJob.run_for / run_all: end the sessions, then open the window (a function; OUT-P1 S3)
│   ├── exposure.py         # ExposureConsumer of tutoring.lifecycle (OUT-I4 A3)
│   ├── assessment_service.py  # items from 003's assessment questions (build_items), the scripted session, the delayed item on the exposure index (OUT-I2, OUT-I4)
│   ├── snapshot.py, decision_service.py  # export and the dashboard; freeze, issue (on the owner's word), verify (OUT-I5)
│   └── offers.py, surveys.py, evidence_package.py   # the offer's records, surveys, the fundraising package (OUT-D14)
├── adapters/      # the only place a format or a store appears
│   ├── memory.py           # InMemoryOutcomesStore (transactions, locks) and InMemoryHeldOut, the synchronous HeldOutPort
│   ├── codec.py            # the typed JSON codec of events and snapshot tables (total decoder)
│   ├── pg_outcomes.py, migrations/0001_outcomes.sql   # the PostgreSQL store and schema `outcomes` (OUT-D25)
│   ├── family.py           # OutcomesPurgeTarget: this context's entry in 004's deletion manifest (purges only when the gate says Deleted)
│   ├── pinned_analysis.py  # AnalysisPort over analysis/
│   └── evaluation.py       # 007's RunReport, CapabilityRow and ReviewSummary as the verdict, capability report, review rows and critical failures
└── contracts/     # HeldOutPort (alias HeldOut), re-exports curriculum ClaimRef
analysis/          # the pinned analysis (OUT-D15): prng.py (SplitMix64), intervals.py (bootstrap, Wilson, t), endpoints.py, run()
tests/{unit,property,integration,contract}/outcomes/, tests/fixtures/outcomes/lifecycle/ (34 `@v2` rows, recorded with `001`'s encoder and derived from those
                   # recordings for the branches of the decoder), tests/mutants/OUT-*/ (17 curated mutants)
web/               # the assessment and survey screens: NOT BUILT
```

**Metrics dashboard (descriptive, during the pilot)**: completion, resumption, return, independent articulation (independent use as built), latency, safety
counts, cost per active learner-month; the learning endpoint is not computed before
the snapshot (no interim analysis, FR-OUT-9). `metrics.dashboard` takes no assessment, survey or offer row, so it cannot show them.

## Technical context

**Language/runtime**: Python 3.12 (built and run on 3.13) · **Storage**: PostgreSQL 16, schema `outcomes`; the snapshot is a
canonical JSON text in `outcomes.snapshot` (a Parquet export is not built, OUT-D15) · **Testing**: pytest, Hypothesis (schedules,
cohorts, sessions, snapshots), mutmut (≥ 90 % on `outcomes/domain`, ≥ 80 % on `outcomes/application`), the analysis run twice (and in
two processes with other hash seeds) for determinism · **Constraints**: no metric from telemetry (OUT-D7); research data only under
the `research` scope; no real learner data anywhere (synthetic learners, cohorts and results only)

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| OUT-I1 | `protocol.py`, `enrollment.py` guard | protocols in every status, lockable and not (`test_protocol_lock.py`; the oracle `lockable` restates OUT-D28) | `mu-1`…`mu-2` | the locked hash survives the store and the analysis reads the locked content; PostgreSQL | — |
| OUT-I2 | `assessment.py`, `assessment_service.py` | sessions at every cursor (`test_assessment.py`) | `mu-1`…`mu-3` | a whole assessment through the service records every item; the same words to a learner who is right, wrong or silent | — |
| OUT-I3 | `enrollment.py`, `enrollment_state` constraints | cohorts with withdrawals (`test_assignment.py`) | `mu-1`…`mu-3` | concurrent enrollments never share a number, in memory and on PostgreSQL; the register is locked before a learner, in every use case (`test_lock_protocol.py`) | — |
| OUT-I4 | `exposure.py`, `assessment_service.py` | open, closed, concealing and unknown sessions (`test_spacing.py`) | `mu-1`…`mu-3` | a session the ledger does not know still postpones the item, and one that only the ledger knows does too; an administration and a session start do not interleave; an administration locks the learner exclusively | — |
| OUT-I5 | `decision.py`, `decision_service.py`, `analysis/` | snapshots and later writes (`test_decision.py`) | `mu-1`…`mu-3` | the analysis twice, in and out of process; a pilot to a decision that recomputes | — |
| OUT-P1 | `held_out.py`, `window_job.py`, `001` assembler (the reference assembler stands in) | schedules, open sessions, window transitions (`test_held_out.py`) | `mu-1`…`mu-3` | a simulated four-learner pilot in memory and on PostgreSQL; the start-versus-window race in both orders; the assembler contract; a session's start locks the learner shared and the job exclusively | — |

## Constitution check

- [x] Research data only with the `research` scope and the learner's own consent, under the applicable law of the learner's jurisdiction; invitations, contact and offers only on the owner's word (I)
- [x] Context created on the owner's request of 2026-11-27, redefined on the owner's scope change of 2026-12-03 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] The decision is a deterministic function; models play no part (IV)
- [x] Paused sessions are handled at window boundaries (V)
- [x] Layer 3 here, with layers 1–2 as inputs (VI)
- [x] The vision gate is defined, not built, and needs a capability benchmark first (VII); metrics from event logs and billing exports only (VIII); one analysis package (IX)
- [x] Willingness to pay is not measured here (withdrawn, OUT-D12), other revenue not counted, three kinds of evidence labelled (X)

## As planned (2026-12-03): the redefinition for a pilot with volunteer adult learners

*What the code wave changes, in order. Each step is spec first and test first, and its own change; the evidence of the invariants is re-run at the steps that touch them. **All of it is built (T101 to T109, "As built and measurements" below) and nothing here contacts anyone**: every transition that reaches a learner stays a record and a guard that only the owner's word performs (OUT-D24). The tasks are T101 to T109 in [tasks.md](./tasks.md).*

1. **The mechanical rename** (a later change, not this context's): `child_*` to the learner names (`child_id`, `ChildGateReader`, `purge_child`, `lock_child`, `EndKind.CHILD_STOPPED`; done 2026-12-06). The 17 patches of the curated mutants are re-checked afterwards (T108).
2. **The domain vocabulary** (T101): `WordRef` and the word sets become `ClaimRef` and the item sets of claims (`item_sets`, `questions_per_claim`); the protocol content takes the declared age band in place of the age in months, the relative schedule in place of the Korean calendar and `blackout_days` of Seollal, no price endpoint and no assent for an adult; the draft protocol (`draft_protocol.py`) is a draft that cannot be locked (no price, no dates, empty sets); the lock's problem codes follow OUT-D28; `enrollment.py` reads the band and the learner's own consent.
3. **The assessment** (T102): `choice` and `explain` items in `assessment.py` in place of receptive pictures and expressive descriptions, `Response.score`, the leak check of the stems (`stem_leaks`), `assessment_service.py` over `AssessmentPort.assessment_questions(refs)` of `003` (OUT-Q13, OUT-D29) with its refusals; the evidence of OUT-I2 re-run.
4. **Exposure and confinement of claims** (T103): `exposure.py`, `held_out.py`, `window_job.py`, the lifecycle consumer reading `SessionStarted@v2` and `SessionClosed@v2` and its fixtures recorded again with `001`'s encoder for inquiry sessions, `HeldOutPort` and `PgHeldOut` over `ClaimRef`s, the assembler contract tests; the evidence of OUT-I4 and OUT-P1 re-run.
5. **The metrics and the criteria** (T104): the snapshot rows (`assessments`, `lessons`, `surveys`), `metrics.py` (SC-OUT-10 independent articulation; SC-OUT-5b, SC-OUT-11 and SC-OUT-11b removed), `RULE_ENDPOINTS` with seven primary shares, the dashboard, the decision rule's tests, the draft's endpoints typed again from [acceptance-criteria.md](./acceptance-criteria.md).
6. **Surveys and the offer** (T105): the price questions removed from the instruments, the interview guide for learners, `offer.py` and `offers.py` dormant (kept, nothing reads them), the evidence package's labels; the owner-only scan still passes.
7. **The pinned analysis** (T106): item scores as exact fractions in [0, 1], the per-learner gain difference on choice items as the primary estimand and on explain items as the secondary; the digest of `analysis/` changes, and a decision names the digest it was computed with (OUT-I5; the evidence re-run).
8. **The neighbours' ports** (T107): `AssessmentPort.assessment_questions(refs)` and `CurriculumPort.inquiries` and `claim_terms` of `003`, the shared term matcher (`shared.lexicon`) with `001`'s reading of the band, the learner gate reader of `004`, the lifecycle ports (`@v2`, the reason `LearnerStopped`), the fakes and the contract tests.
9. **The curated mutants** (T108): the nine patches of OUT-I2, OUT-I4 and OUT-P1 re-made against the re-made code and killed; the other eight re-checked with `git apply --check`.
10. **The gate** (T109): mutation testing on `outcomes/domain` and `outcomes/application`, `python3 tools/check_invariants.py --code --only OUT`, and the figures recorded in "As built and measurements".

## As built and measurements (newest first)

- **2026-12-03** (OUT-2026-12-03 c), the code wave built (T101 to T109), measured. *Tests:* **753** in `tests/{unit,property,integration,contract}/outcomes` (449 unit, 43 property, 137 integration, 124 contract), 192 marked as evidence (OUT-I1 22, OUT-I2 40, OUT-I3 28, OUT-I4 25, OUT-I5 37, OUT-P1 40); all pass at the CI profile; branch coverage by the 710 non-property tests: 3,285 statements and 872 branches, 100 %. *Curated mutants:* all 17 KILLED by their own invariant's tests (OUT-P1 run on a copy of the tree without `001`'s stale `tests/unit/tutoring/test_app_assembler.py`, which imports the removed `ItemRef`). *Mutation testing* (`tools/run_mutmut.py outcomes --max-children 2`): **domain 3,242 of 3,255 detected, 99.6 %**, **application 1,913 of 1,962 detected, 97.5 %** (targets 90 % and 80 %); the 62 survivors (13 domain, 49 application) are listed in the run's log and have not been classified one by one. `ruff` and `mypy` clean, `lint-imports` 9 kept, `tests/architecture` 240 passed and 1 failed (`tests/unit/platform/test_gate.py`, not this context), `tools/check_invariants.py` (with `--code --only OUT`) OK. Nothing in the package imports `LeakSpec` or `leaks`.

- **2026-12-03** (OUT-2026-12-03 b), the redefinition: specification only. No code, test or measurement changed. Every figure below was measured on the earlier design (the word-vocabulary pilot, its Korean calendar and its offer); the mutation figures cover the domain and the application, whose guards do not change, and are to be taken again after steps 2 to 7 of "As planned" (T109).

- **2026-12-03** (OUT-2026-12-03), the class pilot removed. *Removed*: `domain/class_protocol.py`, `draft_class_protocol.py`, `class_register.py`, `class_held_out.py`, `class_exposure.py`, `class_metrics.py`; `application/class_pilot_service.py`, `class_exposure.py`, `HeldOutService.held_out_for_class(_in)` and `joiner_admitted_in`, the ports `ClassSessions` and `ClassSummaries`; `adapters/facilitation.py`, `InMemoryHeldOut.held_out_for_class`, the codec's class entries, `OwnerAction.LOCK_CLASS_PROTOCOL` and `ENROLL_CLASS`, `analysis/` `two_stage_bootstrap_means`, `class_estimate` and `run_class`; the class tests and the curated mutants `OUT-P1/mu-4` to `mu-6` (the curated mutants of the context are 17 again). The mutation figures taken with the class modules (97.7 % on both layers) are void and are to be measured again over what remains. `PgHeldOut` keeps only the learner's own query.
- **2026-11-29** (OUT-2026-11-29 b), the build continued, completed and measured. *Code added to what the first build (next entry) had:* the stream scans that read a session
  only for the learner it names (`sessions_of`) and the refusal of a session id with a colon; the pinned version's entries of `003` in `build_items` (OUT-D29); the lock's completeness
  (`RULE_ENDPOINTS`, `eligibility_invalid`, `assessment_invalid`, `price_invalid`, `rule_invalid`, `teaching_window_length`: OUT-D28); `EndKind.of_lifecycle`; the lifecycle decoder
  reading a step's `objective`; one `scope_of` and `check_scope` in `application/ports.py` that both stores obey (a learner's stream names its learner, as the migration's CHECK demands); the
  adapters `adapters/evaluation.py` (`007`'s `RunReport`, `CapabilityRow` and `ReviewSummary` as this context's verdict, capability report, review rows and critical failures) and
  `adapters/family.py` (`OutcomesPurgeTarget`, this context's entry in `004`'s deletion manifest, refusing unless the gate says `Deleted`); simplifications that remove dead branches
  (the delay-window job asks for the open lessons and nothing older and no longer asks twice whether there is a register, the guards ask for the locked hash and not also for the
  draft status, the cost per completed lesson always exists, the decision's numbers are sorted by their unique names and no key). *Tests:* **627 tests** in
  `tests/{unit,property,integration,contract}/outcomes` (366 unit, 41 property, 121 integration, 99 contract; 453 before), 164 of them marked as evidence
  (OUT-I1 22, OUT-I2 30, OUT-I3 25, OUT-I4 23, OUT-I5 32, OUT-P1 32); the property tests pass at the CI profile (500 examples); 30 of the integration tests run against
  a real PostgreSQL 16 server (the migration, the stores, the races of an enrollment and an administration against a lesson start and the window job); the lifecycle fixtures are 30
  (12 written from `001`'s document, 6 recorded with `001`'s real encoder and 12 derived from them); branch coverage of `src/socratic_ai_tutor/outcomes` and `analysis/` by the tests that
  are not property tests: 3,049 statements and 836 branches, every one covered (100 %), 586 tests in 35 seconds. *Curated mutants* (`tools/run_mutants.py --only <ID>` for each of the six invariants): all 17 are KILLED by their own invariant's tests (`OUT-P1/mu-3` was written again after the
  window job was simplified). *Mutation testing* (`tools/run_mutmut.py outcomes --max-children 2`, 5,103 mutants): **domain 3,332 of 3,336 mutants detected, 99.9 %**, **application 1,735 of 1,767 detected, 98.2 %** (targets 90 % and 80 %);
  the 36 survivors (4 in the domain, 32 in the application) are all equivalent mutants, each with its reason: 20 replace the type that `typing.cast` is given, which it ignores at run time; 6 pass no protocol to `decide` for `Withdraw` and `Complete`, which never read it (a family can always leave, and a delayed test that has ended always completes); 2 are `optional=None` for `optional=False` in `_ref_ids` (both false); 2 are the encoding of the files that `decision_service._code_digest` reads, `None` (UTF-8 on this machine) and `"UTF-8"` (an alias); `exposure = ""` where only the delayed test reads the exposure; `completed = None` where `if completed` reads it; in the domain, `ensure_ascii=None` and `allow_nan=None` for the `False` of the canonical text (both false), `"UTF-8"` for `"utf-8"`, and the explicit `False` of an `Amendment`'s flag, which is the field's default. Every other survivor of the runs before was killed by a test or by removing the code it mutated (a
  branch that could not be reached, a guard that said what another said); the tests that mutation testing asked for are listed in the History entry of the same date, item (10).
  *Defects found against the neighbours' real code and by review, each with a test*: History of the same date (the colon in a learner id, the version of an assessed word, the lock's
  completeness, the step of `001`'s plan, the missing manifest entry of the deletion, the two sets that `003` does not publish, the pause that no context specifies). *Not built*: as
  in spec.md section 3 and tasks.md (the `web/` screens, `HeldOutPort` over PostgreSQL for `001`, the real `LessonIndex`, `LessonControl`, `ExpressiveMatcher`, `LearnerGateReader`,
  `ExternalFacts` and `CostExports`, the container image and the Parquet export, the mixed model, the blind-review workflow, the scheduler, the owner's console, the pause, T039, T090,
  T091). `analysis/` is measured by its tests and its coverage, not by `mutmut`, which `tools/run_mutmut.py` runs on `src/socratic_ai_tutor/<context>` only. Measured on a shared machine; the property tests ran at the CI profile and the mutation runs use the `mutants`
  profile (200 examples, derandomized). To repeat: `HYPOTHESIS_PROFILE=ci PYTHONPATH=src .venv/bin/python -m pytest -q tests/{unit,property,integration,contract}/outcomes`,
  `python3 tools/run_mutants.py --python .venv/bin/python --only OUT-I1` (and `OUT-I2` to `OUT-I5`, `OUT-P1`), `python3 tools/run_mutmut.py outcomes --python .venv/bin/python --max-children 2 --show`.
- **2026-11-29** (OUT-2026-11-29), the first build, test first: the domain (`canonical`, `owner`, `words`, `schedule`, `protocol`, `draft_protocol`, `enrollment`, `assessment`,
  `exposure`, `held_out`, `survey`, `metrics`, `rows`, `snapshot`, `decision`, `offer`, `cost`: event-sourced aggregates with `decide`, `evolve` and `fold`, and pure functions), the
  application (the services of the protocol, the enrollment, the assessment, the surveys, the offers, the snapshot and the decision, `HeldOutService`, `ExposureConsumer`,
  `DelayWindowJob`, the evidence package, the ports), the adapters (the in-memory store, the PostgreSQL store over asyncpg with its codec and migration `0001_outcomes.sql`, the
  pinned analysis), `outcomes.contracts` (`HeldOutPort`) and `analysis/` (SplitMix64, the bootstrap and the endpoints, standard library only, exact arithmetic); 453 tests of the four
  kinds, the property tests with `pt-init`, `pt-step` and `pt-trace` for each invariant, and the 17 curated mutants of OUT-I1 to OUT-P1, all killed. That build did not record
  mutation scores: the entry above does.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| A hand-written random generator, bootstrap and interval arithmetic in `analysis/` (OUT-D15) | OUT-I5 needs the same numbers on every machine and Python, and the repository carries no statistics library | `random` and floats are not specified across versions; an unpinned `numpy` and `statsmodels` would put the decision in a dependency that can change |
