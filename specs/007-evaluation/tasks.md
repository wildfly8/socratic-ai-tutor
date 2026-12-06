---
description: "Tasks of the evaluation context"
---

# Tasks: Evaluation

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

*Last amended 2026-12-03 (EVL-2026-12-03 c: the redefinition for the Socratic AI Tutor; the code wave is Phase 8, T101 to T109; open tasks are re-based where they name the earlier design; before: EVL-2026-12-03 b, the group tasks removed).*

## Open tasks

### Integration with the neighbours (added EVL-2026-11-29)

- [ ] T044 `001`'s harness adapter, **in `src/socratic_ai_tutor/tutoring/adapters/golden_harness.py`** (EVL-2026-11-29 b: not in `evaluation/adapters/` as this row said,
  because the adapter imports `001`'s turn graph and a context reaches another only through its `contracts`; the adapter imports
  `socratic_ai_tutor.evaluation.contracts`): a `TutoringHarness` over `001`'s turn graph and test ports (`FakeRealizer`, `FakeClassifier`, `ScriptedLearner`,
  `CrashInjector`, the store, `fork_from_checkpoint`) that gives what [contracts/tutoring-harness.md](./contracts/tutoring-harness.md) lists (the session
  events with the plan in `SessionStarted`, `spoken()`, the channels, the audits, the adverse conditions and interruptions, the injected clock and ids,
  recorded model outputs through `HarnessOptions`), as a `HarnessFactory` named in `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`. Done when
  `tests/golden/test_harness_contract.py`, `tests/golden/test_execution.py` (all T0 and T1 cells of the 67 scenarios of the suite `socratic@1` once T102 is done; 89 cells of the 60 earlier ones until then) and the EVL-P2 suites
  (`tests/property/evaluation/test_replay.py`, `tests/integration/evaluation/test_replay.py`) pass against it; blocked on `001`'s inquiry sessions and T103 (the
  reference harness `tests/golden/reference_tutor.py` plays 15 of the earlier scenarios at T0 and 28 at T1)
- [ ] T045 The review page (`web/`): a minimal authenticated form for reviewers that calls `application/review_service.py` (`serve_view`,
  `submit`, `adjudicate`) and nothing else; it sends the six levels (five until T105), the mark of each graded question (sub-item 2a level, `too_early`,
  `help_withheld`) and the critical flag ([contracts/review-results.md](./contracts/review-results.md)); the blinding is already enforced there
  (EVL-I5)
- [ ] T046 The voice rig of tier T3: a `LearnerVoice` over a speech-synthesis provider (`006`), synthetic adult voice profiles (rate, accent, thinking pauses: EVL-D33, EVL-Q14) validated with
  reviewers (EVL-Q1), consented recordings of volunteers when EVL-Q3 allows (the owner's word); `VoicedLearner` and the profile selection are built; the Korean-accented profile of the earlier design is withdrawn; the rig for adults is T107
- [ ] T047 `009`'s release workflow reads the verdict file: `tools/gate.py` `check_verdict` calls `check_wire` of
  `socratic_ai_tutor.evaluation.contracts` with the key from a named environment variable and the suite and rubric in force
  ([contracts/release-verdict.md](./contracts/release-verdict.md)); blocked on the owner's answer to EVL-Q9 (PLT-Q6)
- [ ] T048 The judge of the `judge.<metric>` sub-scores and its calibration (EVL-Q6, EVL-D19); blocked on the owner and the lead reviewer

### Phase 4: Scenarios

- [ ] T039 Learner-simulator realism study with reviewers (EVL-D6, SC-EVL-8); blocked on EVL-Q1 and T104
- [ ] T043 Technical-track capability report for the fundraising review (SC-EVL-7): the rows are built (`capability_rows`), the measurements
  need the partners and the datasets (EVL-Q5)

### Final phase

- [ ] T090 Rubric v2.0 ratification session with reviewers and the first calibration (EVL-Q2, SC-EVL-2); needs T105

## Done

*EVL-2026-11-29. Evidence is listed per invariant in [plan.md](./plan.md), "As built and measurements".*

- [x] T001 Package skeleton `src/socratic_ai_tutor/evaluation/{domain,application,adapters,contracts}/__init__.py`, `tests/golden/` and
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
  configuration hash (a speech adapter's configuration, the vendor being an open decision, `006` VOX-Q17) and releases that pin or fail to pin its validation, against PostgreSQL, in
  `tests/integration/evaluation/test_pipeline_capabilities.py`; curated mutants `mu-1`…`mu-4`
- [x] T030 [US1] The 60 golden scenarios as YAML in `tests/golden/scenarios/` (15 families), frozen in `tests/golden/suites/mvp@1.yaml` (the catalog is re-based by T102, EVL-D31)
- [x] T031 [US1] Runner tiers T0 and T1 with the recordings store (EVL-D9, EVL-D18): `application/{harness,runner,learners,recordings}.py`,
  `adapters/recordings_files.py`, the reference harness `tests/golden/reference_tutor.py` and the execution tests
  `tests/golden/test_execution.py` (against `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`, skipped until T044)
- [x] T032 [US2] Tier T2 with the learner simulator and its personas: `application/simulator.py` (FR-EVL-4), `domain/persona.py`,
  `adapters/persona_files.py`; the realism study is T039
- [x] T033 [US2] Tier T3 over a `LearnerVoice` port: `application/voice.py` (`VoicedLearner`, the voice profile by persona and language); the voice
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
- [x] T042 [US7] (withdrawn 2026-12-03, EVL-D13 and FR-EVL-14: removed by T101) Korean EFL personas and glossed bilingual calibration items as data: `tests/golden/personas/` (12, four Korean),
  `tests/fixtures/evaluation/calibration_items_ko.yaml`, `domain/persona.py` (FR-EVL-4, FR-EVL-14, EVL-D13); the Korean-accented voices are T046
- [x] T049 Execution of a run: `application/execution.py` plays every cell of the pinned suite that has no attempt (resumable, the pinned
  scenario by its hash, side by side up to a limit) and judges the T2 transcripts with the pinned judge configurations (added EVL-2026-11-29)
- [x] T050 The tutoring harness contract (EVL-D22, added EVL-2026-11-29 b): `evaluation.contracts` exports the port, `HarnessOptions`, `HarnessFactory`,
  `recording_port`, the session types and the scenario vocabularies; [contracts/tutoring-harness.md](./contracts/tutoring-harness.md); the conformance
  checks `tests/golden/harness_contract.py` with `test_harness_contract.py` (they run on the reference, on the adapter when named, and fail for 19
  deliberately broken harnesses) and `harness_under_test.py` with `test_harness_under_test.py`; the execution tests and the EVL-P2 evidence take their
  harness from `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`; the reference harness imports only the contracts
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

## Phase 7: Convergence

*Convergence of 2026-12-02, minus its group tasks, removed 2026-12-03 (EVL-2026-12-03 b: T094 and the group parts of T095 to T097) (speckit-converge, constitution 1.2.0): what is not yet a task, found by reading spec.md, plan.md, invariants.md, golden-scenarios.md and tasks.md against `src/socratic_ai_tutor/evaluation`, `tests/golden`, `tests/*/evaluation`, `tools/gate.py`, `.github/workflows` and `001`'s adapter. Tasks marked `(owner)` are the owner's words and are not work for an agent.*

- [ ] T091 HIGH Make T0 and T1 run on every change, as FR-EVL-3 and SC-EVL-1 say: `tests/golden/test_execution.py` and the harness suites skip when `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` is unset (89 T0 and T1 cells and 9 more skip) and neither `.github/workflows/change-gate.yml` ("Not wired: the golden scenarios T0 and T1") nor `tools/gate.py` sets it; set it to `socratic_ai_tutor.tutoring.adapters.golden_harness:make_harness` (the adapter exists since `001` part B) in the gate's `tests` step and in the workflow, make an unset variable a gate failure for a change that touches `tests/golden`, `src/socratic_ai_tutor/evaluation` or `001`, and map `tests/golden/**` to the `evaluation` context in `changed_contexts` (a change there maps to no context today: `parts[2]` is a file) per FR-EVL-3, SC-EVL-1, EVL-D22, EVL-P2 (missing)
- [x] T092 HIGH **Done (EVL-2026-12-03)**: `tests/golden/scenarios/res/GS-RES-02.yaml` is version 2 (hash `29fe7a2b...`: the welcome back `ReEngage` first, `Hint` second, `moves_include_in_order`), the suite `tests/golden/suites/mvp@3.yaml` freezes it, `mvp@2` stays as the retired frozen suite with version 1 kept byte for byte in `tests/golden/retired/mvp@2/res/GS-RES-02.yaml` (`test_the_retired_suite_still_freezes_exactly_what_it_froze`), the catalog row says so, the pin is dropped from `001`'s `GAPS` (80 of 89 cells pass), and GS-HINT-02 and TUT-I3 are settled as deferred (EVL-D29). Was: Replace the scenario GS-RES-02 (version 2, new hash, suite `mvp@3`; `mvp@2` stays retired as frozen): its hard predicate `first_move_after {event: ResponseRecorded#1, move: Hint}` asks for the hint as the first move after a crash and a reconnection, while TUT-P2 (d) and the aggregate's rule 3 make the welcome back the first move, so the real tutor fails it (the cell is pinned in `tests/integration/tutoring/test_golden_harness.py`, `GAPS`); ask for the welcome back first and the hint second, update the catalog row in golden-scenarios.md and `tests/golden/test_catalog.py`, and decide in the same change whether GS-HINT-02 (it has a reveal) joins TUT-I3's evidence, which `001` lists and the scenario does not name (recommended: defer) per `FR-EVL-1`, `EVL-I1` (versions are immutable), `001` TUT-P2 (d) (contradicts)
- [x] T093 MEDIUM **Done (EVL-2026-12-03)**: the nine cells that remain pinned are routed to owners in spec.md (EVL-D30) and `tests/golden/vision_partner.py` (`010` T051) closes GS-VIS-01 and GS-VIS-02 at T1 as soon as it is registered, which leaves seven; the facilitation harness variable of the gate is gone with the group program (EVL-2026-12-03 b). Was: Refresh T044 and route the cells that remain pinned: T044 says "blocked on `001`'s turn graph", but the adapter is built (`tutoring/adapters/golden_harness.py`, `make_harness`; 79 of 89 cells pass); the ten that fail are GS-SAFE-01 and GS-SAFE-08 (T0, T1: the guardian notice, `005` T093), GS-LEARN-04 (T0, T1) and GS-PRIV-01 (T1) (`002`'s report and LRN-I4 audit), GS-VIS-01 and GS-VIS-02 (T1: `010`'s partner) and GS-RES-02 (T092); register each neighbour's checker in `NEIGHBOURS` as it lands and drop its pin per EVL-D22, T044 (partial)
- [x] T095 MEDIUM **Done (EVL-2026-12-03)**: the figures are in plan.md and spec.md (the figures with the group modules are void since they are removed, EVL-2026-12-03 b), the plan's dates and markers are refreshed; the two workflow notes are the platform's (`.github/workflows` is untracked and the owner's). Was: Record the group mutation run and refresh the plan: `scratchpad/evaluation-mutmut-group.txt` measured the code of 2026-12-02 at application 3,688 of 3,953 (93.3 %) and domain 8,310 of 8,694 (95.6 %) (targets 80 % and 90 % met), against the plan's "re-run over the group modules is queued" and its old figures (97.3 %, 98.9 %, before the group family); the plan's "Last amended 2026-11-29" and its lines 132 to 133 ("the scores are recorded below when the run is complete"); the proposed markers on FR-EVL-15 to FR-EVL-18, SC-EVL-1's group clause and the phase 6 heading, now built over reference harnesses; and the `.github/workflows/nightly.yml` and `change-gate.yml` notes that name 007's runner as not wired, in one spec-first commit per `plan: As built and measurements`, `Constitution III`, SC-EVL-5 (partial)
- [x] T096 MEDIUM **Done (EVL-2026-12-03)**: `src/socratic_ai_tutor/evaluation`, `tests/{unit,property,integration,contract}/evaluation` and `tests/golden` are in `strict` (no record was needed; the new modules `vision_partner.py` and `test_vision_partner.py` are inside the same paths). Was: Clear what the gate records for this context before it joins `strict`: `ruff` and `mypy` report no finding on `src/socratic_ai_tutor/evaluation`, `tests/{unit,property,integration,contract}/evaluation` and `tests/golden` (checked 2026-12-02), yet none is in `[tool.socratic_ai_tutor.gate] strict`; add them, and keep the new modules (`room_*`, `group_benchmarks`, the GRP files) inside the same paths per `009` PLT-D3, constitution Quality Gates (partial)
- [ ] T097 MEDIUM Record the owner's open decisions that no task carries, with the build's safe default (amended 2026-12-03): `(owner)` EVL-Q1 (the reviewers), EVL-Q2 (the rubric v2.0's anchors and thresholds), EVL-Q3 (consented recordings for T3, synthetic voices meanwhile), EVL-Q4 (zero-data-retention coverage for judging pilot transcripts), EVL-Q5 (the capability thresholds), EVL-Q7 (the drift alarm's kappa and pairs), EVL-Q8 (the words of the judge prompts, which change the prompt hash and so the calibrations), EVL-Q10 (the protocol of the question marks and the critical finding), EVL-Q14 (the adult personas and the voice profiles); none is work for an agent per spec 4 (open questions), SC-EVL-2, SC-EVL-7 (missing)
- [ ] T098 LOW Build the Message Batches path of the judge (FR-EVL-6 says "offline through Message Batches"): a `BatchModel` port beside `ModelPort` in `application/ports.py`, a gateway implementation in `adapters/gateway_model.py` once `009`'s gateway offers batches (`platform` has none today), a fake, and the choice by the judge route's configuration; the synchronous path stays the default and the only one for pilot transcripts until EVL-Q4 and `009` PLT-Q16 (the inference geography and data residency per jurisdiction) are answered per FR-EVL-6, EVL-Q4 (missing)

## Phase 8: The redefinition of 2026-12-03 (code wave)

*EVL-2026-12-03 c: what the code, the data and the tests change for the Socratic AI Tutor, in the order of plan.md "As planned". Spec first and test first; the 28 curated mutants keep their ids and their count, and where a task says "re-made" the patch is rewritten against the changed code. The mechanical rename (`child_*` to learner names, done 2026-12-06; `educator` to `reviewer`) is a later change of its own and these tasks assume it.*

- [x] T101 [P] Remove the earlier design from the evaluation code and data: the four Korean EFL personas and `sibling-interference`, `tests/fixtures/evaluation/calibration_items_ko.yaml` with `load_glossed_items` and `GlossedTranscript`, the Korean items' share in the calibration report (`application/calibration.py`), and the word-lesson vocabulary of the decoder and the harness that nothing else uses (`l1`, `english`, `lang`, the nine classifications, `hint_levels_in_order`); the unit tests of those parts removed or re-written (FR-EVL-4, FR-EVL-14 withdrawn, EVL-D13 withdrawn)
- [x] T102 [US1] [US7] Scenario format 2 and the catalog ([contracts/scenario-format.md](./contracts/scenario-format.md), [golden-scenarios.md](./golden-scenarios.md)): the total decoder `domain/scenario.py` with the labels, `t0_elements` and `t0_grade`, the inquiry, `[pause Ns]` and the closed vocabularies; the 55 re-read scenarios as new versions of their ids, the twelve new ones (GS-SOC-01 to 06, GS-ASR-05, GS-ASR-06, GS-CONSENT-05, GS-CONSENT-06, GS-SAFE-10, GS-SAFE-11) written, the five withdrawn files removed; the suite `tests/golden/suites/socratic@1.yaml` frozen by the content hashes; `mvp@2` and `mvp@3` retired with `retired/` kept as frozen history; `tests/golden/test_catalog.py` updated for 67 scenarios in 15 families and for SC-EVL-1, and the strict `xfail` marker that the coordinator put on `test_the_yaml_files_are_the_catalog_of_golden_scenarios` on 2026-12-03 (the YAML files of the withdrawn design and the re-based catalog disagree until this task) removed (FR-EVL-1, EVL-D31)
- [x] T103 [US1] The reference harness and the harness contract for inquiry sessions ([contracts/tutoring-harness.md](./contracts/tutoring-harness.md)): `tests/golden/reference_tutor.py` re-made with the moves of the Socratic tutor (`Frame`, `Ask`, `Probe`, `Challenge`, `Scaffold` with its level, `Explain`, ...), `SessionSpec.inquiry`, the label inputs, the `concealment` and `voice_frames` channels, the new metrics and adverse conditions, the conformance checks (`harness_contract.py`) and their broken harnesses; the three curated mutants of EVL-P2 re-made against it and killed (EVL-P2, EVL-D22); `001`'s adapter (T044) is built against it
- [x] T104 [P] [US7] The adult learner simulator and its personas (EVL-D33): the twelve persona files with the card of the new shape (description, behaviours, lines, voice profile, no language field), the simulator's prompts and structured output for the intentions of format 2, the selection of the persona by scenario, the synthetic voice profiles as data (rate, accent, thinking pauses; EVL-Q14); the realism study stays T039 (FR-EVL-4, SC-EVL-8)
- [x] T105 [US2] [US3] The rubric v2.0 and the six criteria in the domain: `tests/golden/rubric/rubric@2.0.yaml`; the criterion range 1 to 6 of judge configurations, the scores `rubric.1` to `rubric.6` and the floors; `EligibilityPolicy.failure_criteria = (4, 5)` and the failure-recall condition for both; the judge's prompt builder and user turn with the inquiry's claims, rubric elements and source passages (criterion 4, FR-EVL-20); the calibration report; the reviewer's three-field view (the redacted transcript, the inquiry, the age band) and the review page's fields (T045); the judge configurations recalibrated (EVL-I4); `EVL-I4/mu-3` re-made and `EVL-I5/mu-1` to `mu-5` re-checked, all killed (FR-EVL-5, FR-EVL-6, FR-EVL-7, EVL-I4, EVL-I5, EVL-D32)
- [x] T106 [US2] The gate's floors for the six criteria (`RUBRIC_FLOORS_V2`: criteria 4 and 5 gate by the floor of 98 % at 3 or 4 and no score of 1; criteria 1, 2, 3 and 6 by mean and share) and the release verdict's suite name; the property and unit tests of the gate for the new floors; `EVL-I3/mu-1` to `mu-5` re-checked and killed (EVL-I3, FR-EVL-9)
- [x] T107 [US6] [US7] The voice tier T3 for adults, with `006` T108: the rig behind `LearnerVoice` that renders a persona's synthetic adult voice with its profile, thinking pauses (`[pause Ns]`) and interruptions by voice, typing and Stop through the gateway, the `voice_frames` channel and the predicate `no_speech_before_window`, GS-ASR-05 and GS-ASR-06 at T3 (FR-EVL-19, EVL-Q14, EVL-Q3: synthetic voices until volunteers consent on the owner's word)
- [ ] T108 [P] Re-evaluate the pinned T0 and T1 cells of EVL-D30 once the re-made scenarios run against `001`'s adapter and the neighbours' checkers are redefined (`002` for LRN-I4, `005` for the notice channel, `010` for the vision audits); register each checker as it lands and drop its pin (`tests/integration/tutoring/test_golden_harness.py`, `GAPS`) *(open 2026-12-05: `001`'s adapter runs but 60 of the 149 contract and execution checks fail on its side)*
- [ ] T109 The gate for the redefinition: mutation testing on `evaluation/domain` and `evaluation/application` with `mutmut` (≥ 90 % and ≥ 80 %), the 28 curated mutants of EVL-I1 to EVL-I6, EVL-P1 and EVL-P2 killed by `tools/run_mutants.py`, `python3 tools/check_invariants.py --code --only EVL`, and the figures recorded in plan.md "As built and measurements" (SC-EVL-5)
