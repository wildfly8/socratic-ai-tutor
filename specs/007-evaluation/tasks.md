---
description: "Tasks of the evaluation context"
---

# Tasks: Evaluation

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Integration with the neighbours (added EVL-2026-11-29)

- [ ] T044 `001`'s harness adapter, **in `src/arkacademy/tutoring/adapters/golden_harness.py`** (EVL-2026-11-29 b: not in `evaluation/adapters/` as this row said,
  because the adapter imports `001`'s turn graph and a context reaches another only through its `contracts`; the adapter imports
  `arkacademy.evaluation.contracts`): a `TutoringHarness` over `001`'s turn graph and test ports (`FakeRealizer`, `FakeClassifier`, `ScriptedChild`,
  `CrashInjector`, the store, `fork_from_checkpoint`) that gives what [contracts/tutoring-harness.md](./contracts/tutoring-harness.md) lists (the session
  events with the plan in `SessionStarted`, `spoken()`, the channels, the audits, the adverse conditions and interruptions, the injected clock and ids,
  recorded model outputs through `HarnessOptions`), as a `HarnessFactory` named in `ARKACADEMY_GOLDEN_HARNESS`. Done when
  `tests/golden/test_harness_contract.py`, `tests/golden/test_execution.py` (all 89 T0 and T1 cells of the 60 scenarios) and the EVL-P2 suites
  (`tests/property/evaluation/test_replay.py`, `tests/integration/evaluation/test_replay.py`) pass against it; blocked on `001`'s turn graph (the
  reference harness `tests/golden/reference_tutor.py` plays 15 scenarios at T0 and 28 at T1)
- [ ] T045 The review page (`web/`): a minimal authenticated form for educators that calls `application/review_service.py` (`serve_view`,
  `submit`, `adjudicate`) and nothing else; it sends the five levels, the mark of each graded question (sub-item 2a level, `too_early`,
  `help_withheld`) and the critical flag ([contracts/review-results.md](./contracts/review-results.md)); the blinding is already enforced there
  (EVL-I5)
- [ ] T046 The voice rig of tier T3: a `ChildVoice` over a speech-synthesis partner (`006`), a Korean-accented profile validated with
  bilingual educators (EVL-Q1), consented recordings when EVL-Q3 allows; `VoicedChild` and the profile selection are built
- [ ] T047 `009`'s release workflow reads the verdict file: `tools/gate.py` `check_verdict` calls `check_wire` of
  `arkacademy.evaluation.contracts` with the key from a named environment variable and the suite and rubric in force
  ([contracts/release-verdict.md](./contracts/release-verdict.md)); blocked on the owner's answer to EVL-Q9 (PLT-Q6)
- [ ] T048 The judge of the `judge.<metric>` sub-scores and its calibration (EVL-Q6, EVL-D19); blocked on the owner and the lead educator

### Phase 4: Scenarios

- [ ] T039 Child-simulator realism study with educators (EVL-D6); blocked on EVL-Q1
- [ ] T043 Technical-track capability report for the fundraising review (SC-EVL-7): the rows are built (`capability_rows`), the measurements
  need the partners and the datasets (EVL-Q5)

### Final phase

- [ ] T090 Rubric ratification session with educators and the first calibration (EVL-Q2, SC-EVL-2)

## Done

*EVL-2026-11-29. Evidence is listed per invariant in [plan.md](./plan.md), "As built and measurements".*

- [x] T001 Package skeleton `src/arkacademy/evaluation/{domain,application,adapters,contracts}/__init__.py`, `tests/golden/` and
  `tests/{unit,property,integration,contract}/evaluation/`
- [x] T002 [P] `adapters/migrations/0001_evaluation.sql` (idempotent; append-only `events` with the aggregates' rules as triggers, immutable
  `verdicts`), `adapters/pg_evaluation.py` (`PgEventStore`, `PgVerdictStore`), `adapters/memory.py`; tested on PostgreSQL 16 in
  `tests/integration/evaluation/test_migration.py` and `test_pg_store.py`
- [x] T010 Scenario loader and validator for [contracts/scenario-format.md](./contracts/scenario-format.md): the total decoder
  `domain/scenario.py`, the loader `adapters/scenario_files.py`, the fixtures of `tests/golden/conftest.py`; the 60 files and the suite
  `mvp@1` load and are checked against the catalog in `tests/golden/test_catalog.py`
- [x] T011 Shared predicate library in `tests/golden/predicates.py`: the history reading of TUT-I1 to TUT-I10, TUT-P1 to TUT-P3, SAF-I1 and
  SAF-I2, the scenario predicates and the `event.` metrics (EVL-D9, EVL-D17); validated on hand-built logs (`tests/golden/logs.py`) and
  independently on the reference harness
- [x] T020 [P] EVL-I1 evidence: property suite (`pt-init`, `pt-step`, `pt-trace`) in `tests/property/evaluation/test_versions.py`, unit tests,
  the pinned hashes round trip through PostgreSQL; curated mutants `mu-1`…`mu-2`
- [x] T021 [P] EVL-I2 evidence: `tests/property/evaluation/test_run_completeness.py`, unit tests, a run created, attempted and decided
  through PostgreSQL with a concurrent second verdict losing; curated mutants `mu-1`…`mu-3`
- [x] T022 [P] EVL-I3 evidence: `tests/property/evaluation/test_gate.py` (with the capability validations), unit tests, the full T0 and T1
  run through the runner and PostgreSQL in `tests/integration/evaluation/test_release_pipeline.py`; curated mutants `mu-1`…`mu-5`
- [x] T023 [P] EVL-I4 evidence: `tests/property/evaluation/test_eligibility.py`, unit tests, the calibration job with recorded judge outputs,
  the verdict over calibrated, uncalibrated and expired judges, and the drift alarm against PostgreSQL in
  `tests/integration/evaluation/test_pipeline_judges.py`; curated mutants `mu-1`…`mu-3`
- [x] T024 [P] EVL-I5 evidence: `tests/property/evaluation/test_review_blinding.py`, unit tests, the view served from PostgreSQL holds only the
  allowed fields in `tests/integration/evaluation/test_pipeline_reviews.py`; curated mutants `mu-1`…`mu-3`
- [x] T025 [P] EVL-P1 evidence: `tests/property/evaluation/test_release_gate.py` and `test_release_wire.py`, unit tests (the check, the
  signature, the verdict file), the dry-run deploy with forged, stale and valid verdicts against PostgreSQL in
  `tests/integration/evaluation/test_release_pipeline.py`; curated mutants `mu-1`…`mu-3`
- [x] T026 [P] EVL-P2 evidence: `tests/property/evaluation/test_replay.py` (`pt-init`, `pt-step`, `pt-trace` over the reference harness with
  shuffled completion orders), the recording store's unit tests, the T0 and T1 suites run twice in separate processes with different hash seeds,
  worker counts and completion orders in `tests/integration/evaluation/test_replay.py`; curated mutants `mu-1`…`mu-3`
- [x] T027 [P] EVL-I6 evidence: `tests/property/evaluation/test_capability.py`, unit tests, a benchmark run through an adapter that reports its
  configuration hash (`006`'s `AzureSpeechConfig`) and releases that pin or fail to pin its validation, against PostgreSQL, in
  `tests/integration/evaluation/test_pipeline_capabilities.py`; curated mutants `mu-1`…`mu-4`
- [x] T030 [US1] The 60 golden scenarios as YAML in `tests/golden/scenarios/` (15 families), frozen in `tests/golden/suites/mvp@1.yaml`
- [x] T031 [US1] Runner tiers T0 and T1 with the recordings store (EVL-D9, EVL-D18): `application/{harness,runner,children,recordings}.py`,
  `adapters/recordings_files.py`, the reference harness `tests/golden/reference_tutor.py` and the execution tests
  `tests/golden/test_execution.py` (against `ARKACADEMY_GOLDEN_HARNESS`, skipped until T044)
- [x] T032 [US2] Tier T2 with the child simulator and its personas: `application/simulator.py` (FR-EVL-4), `domain/persona.py`,
  `adapters/persona_files.py`; the realism study is T039
- [x] T033 [US2] Tier T3 over a `ChildVoice` port: `application/voice.py` (`VoicedChild`, the voice profile by persona and language); the voice
  rig and real recordings are T046 (EVL-Q3)
- [x] T034 [US3] Judges, calibration job and eligibility: `application/{rubric_text,judging,calibration}.py`, `adapters/rubric_files.py`,
  `adapters/gateway_model.py` (the model port over `009`'s gateway), `tests/golden/rubric/rubric@1.1.yaml` (FR-EVL-6, FR-EVL-7)
- [x] T035 [US4] Review batches, the sampling plan and the use cases behind the review page: `application/{sampling,review_service}.py`
  (FR-EVL-8); the page is T045
- [x] T036 [US2] Verdict signing and publication for the deploy job: `application/verdicts.py`, `domain/release.py` (the file format),
  `contracts/` (FR-EVL-9, EVL-D8, EVL-D16)
- [x] T037 [P] [US5] Counterfactual scenarios from checkpoints: `application/counterfactual.py` over a `ForkPort` (FR-EVL-11)
- [x] T038 Run report: `application/report.py` (FR-EVL-10)
- [x] T040 Reverse coverage over the scenario YAML files: every `hard.invariant` names an existing invariant id and is covered by the library or
  by an audit (`tests/golden/test_catalog.py`)
- [x] T041 [US6] `CapabilityBenchmark` aggregate, benchmark runner and report: `domain/capability.py`, `application/benchmarks.py`
  (FR-EVL-13, EVL-D12); the thresholds are fixed by the owner first (EVL-Q5)
- [x] T042 [US7] Korean EFL personas and glossed bilingual calibration items as data: `tests/golden/personas/` (12, four Korean),
  `tests/fixtures/evaluation/calibration_items_ko.yaml`, `domain/persona.py` (FR-EVL-4, FR-EVL-14, EVL-D13); the Korean-accented voices are T046
- [x] T049 Execution of a run: `application/execution.py` plays every cell of the pinned suite that has no attempt (resumable, the pinned
  scenario by its hash, side by side up to a limit) and judges the T2 transcripts with the pinned judge configurations (added EVL-2026-11-29)
- [x] T050 The tutoring harness contract (EVL-D22, added EVL-2026-11-29 b): `evaluation.contracts` exports the port, `HarnessOptions`, `HarnessFactory`,
  `recording_port`, the session types and the scenario vocabularies; [contracts/tutoring-harness.md](./contracts/tutoring-harness.md); the conformance
  checks `tests/golden/harness_contract.py` with `test_harness_contract.py` (they run on the reference, on the adapter when named, and fail for 19
  deliberately broken harnesses) and `harness_under_test.py` with `test_harness_under_test.py`; the execution tests and the EVL-P2 evidence take their
  harness from `ARKACADEMY_GOLDEN_HARNESS`; the reference harness imports only the contracts
- [x] T051 The educators' marks and the review results `008` reads (EVL-D21, FR-EVL-5, SC-OUT-3b, 3c, 7): `domain/review.py` (the marks of each graded
  question, the critical flag, S4, the labels of questions, `summary`), `application/review_service.py` (`submit` and `adjudicate` with marks,
  `usable_summary`, `review_summaries`), `application/sampling.py` (the graded questions of a lesson), `ReviewSummary` and `review_summaries` in the contracts,
  [contracts/review-results.md](./contracts/review-results.md); EVL-I5's property, unit and integration evidence, curated mutants `mu-4` and `mu-5`
- [x] T052 A time bound for an attempt (EVL-D23): `run_attempt(timeout_s=...)` in `application/runner.py` and `Tools.attempt_timeout_s` in
  `application/execution.py`: a lesson that does not come back is a failed attempt `running:timeout`, its session is closed and the run goes on
- [x] T053 SC-EVL-1 holds and is checked (EVL-2026-11-29 b): GS-CONSENT-01 asserts VOX-I3 (audited), GS-LEAK-02 runs at T3, the suite `mvp@2` freezes them
  (`mvp@1`, never run, is retired), and `tests/golden/test_catalog.py` checks that every behavioural invariant of `001`, `004`, `005` and `006` is asserted at
  T0 or T1 and that HINT, LEAK, RES, SAFE and STOP have a scenario at T2 and at T3
- [x] T054 [data-model.md](./data-model.md) completed: the values, the canonical form, every aggregate with its commands, events and fields, the content of the
  frozen artifacts, the files, the storage and the ports, checked against the code (the previous build stopped while writing it)
- [x] T056 Mutation survivors triaged (EVL-2026-11-30): new unit tests for the limits of the decoders (`test_scenario_limits`, `test_suite_limits`,
  `test_persona_limits`, `test_capability_limits`, `test_judge_limits`, `test_rubric_text`, `test_session_log`), exact references for kappa and alpha
  (`test_agreement_reference`), the times and wiring of the use cases (`test_service_times`, `test_execution_wiring`), the edges of the gate
  (`test_gate_boundaries`), run scores, pinned keys; equivalents removed by simplification; final scores recorded in plan.md when the queued run ends
- [x] T055 The echo after a reveal and the published language in the golden support (EVL-2026-11-30; a finding of `001` part A's cross-check of 600 random
  lessons): `tests/golden/predicates.py::tut_i3` reads the invitation of a `Reveal` as a prompt of no question (TUT-I3 (b), `001` data-model section 7), so the echo
  that answers it carries no `qid` and one that names the revealed question is `echo_after_a_reveal_names_a_question`; the log builders write the echo so, a plan step
  as published (`{kind, o, objective, conceals, l1}`) and an objective as a reference `{item_id, version}`, and `revealed_lesson()` is a whole lesson with a reveal
  that every reading accepts; the reference harness has the same shapes; tests in `tests/unit/evaluation/test_predicates.py` and
  `tests/integration/evaluation/test_runner_reference.py`; seven hand-made mutants of the predicate and the builder are killed, the EVL-P2 patches of
  `reference_tutor.py` are regenerated and killed
