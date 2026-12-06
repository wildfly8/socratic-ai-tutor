# Plan: Evaluation

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-03 (EVL-2026-12-03 c: the redefinition for the Socratic AI Tutor, an "As planned" section for the code wave; EVL-2026-12-03 b: the group program removed; EVL-2026-12-03: GS-RES-02 version 2, suite `mvp@3`; before: EVL-2026-11-29 b: the harness contract, the review marks, the time bound)

## Decisions in force

Domain decisions EVL-D1 to EVL-D8, EVL-D11 to EVL-D16, EVL-D19, EVL-D21, EVL-D24 to EVL-D34 (several withdrawn or superseded, as marked there) are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| EVL-D9 | The scenario runner is a pytest plugin (`tests/golden/`) that loads suites, drives `001`'s turn graph through its test ports per tier, evaluates the hard assertions after every step with the same predicate functions as the property tests, and writes attempts to the `evaluation` schema | One harness for CI and releases; assertions shared with the property suites, so a golden failure and a property failure mean the same thing |
| EVL-D17 | A scenario's hard assertions are pure functions of a `LogView` (`tests/golden/predicates.py`): the history reading of the behavioural invariants of `001` and `005` computed from the session events of the published language, independently of the aggregate's state; what the log cannot show (consent, the learner gate, telemetry, the vision gate) is answered by the owning context's own checker through the harness's `audit`, and an invariant nobody audits fails (`not_audited`). The runner reads the invariants after every step and the scenario's predicates when the script is done (added EVL-2026-11-29) | The same function means the same thing in a golden failure and a property failure (EVL-D9); a check that cannot run must not pass (constitution X); predicates that describe the whole run would fail every early step |
| EVL-D18 | T1 replays recorded outputs: a `RecordingModelPort` serves the recording keyed by the SHA-256 of the request (route, model, prompts, schema, effort: everything that changes the answer); in replay mode there is no live model, so a miss is a failed attempt (`recording_missing`) and never a silent live call; a live failure is never recorded. The recordings of a session are files named by their hash and hold only replies to synthetic scenarios (added EVL-2026-11-29) | EVL-P2 S1: nothing else may vary between two runs; a replay that quietly called a model would be a different run |
| EVL-D20 | The learner's side at every tier is a `LearnerSource` (`ScriptedLearner` at T0 and T1, `SimulatedLearner` at T2, `VoicedLearner` over either at T3) and a counterfactual is a forked session played as a `TutoringHarness` of a derived scenario (the injected line, the base scenario's invariants): one runner, no new service (added EVL-2026-11-29) | Constitution IX: one runner for CI and releases; a failure at one tier is read the same way at another |
| EVL-D22 | The tutoring harness contract is published through `evaluation.contracts` and checked: the port and its factory form (`TutoringHarness`, `HarnessFactory`, `HarnessOptions`: the recordings store, the record switch, the shuffle seed), `recording_port` (how a session reaches its models at T1), the session types and the closed vocabularies of a scenario. `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names a harness object, a function that returns one, a class, or a factory of options; the execution tests, the conformance suite and the EVL-P2 evidence all take the harness from it (the reference harness when it is not named). The conformance checks (`tests/golden/harness_contract.py`) run on the reference always, on the adapter when it is named, and against deliberately broken harnesses; the reference imports only the contracts (added EVL-2026-11-29 b) | Contexts reach each other only through contracts, and the port sat in `application`, out of `001`'s reach; EVL-P2's evidence needs a seed and recordings, which only a factory can take; a check that nobody has seen fail can pass vacuously (constitution X); the reference written against the contracts alone shows the adapter's author that they suffice |
| EVL-D23 | An attempt can be bounded in time: `run_attempt(timeout_s=...)` and `Tools.attempt_timeout_s` (none by default: a configuration value for the release job to set). A session that does not come back is a failed attempt `running:timeout`, its session is closed, and the run goes on (added EVL-2026-11-29 b) | A live model or a voice that never answers must not hold a release's evaluation (20 runs of 29 scenarios at T2) for ever; typed failures at every boundary (docs/implementing-a-context.md) |
| EVL-D10 | Judging and calibration run as offline jobs over stored transcripts through the model gateway (Message Batches when EVL-Q4 allows, synchronous otherwise); the review page is a minimal authenticated web page for reviewers | Judging is not latency-sensitive; reviewers need a simple blinded form, not a product |

## How the code realises the spec

```text
src/socratic_ai_tutor/evaluation/
├── domain/        # artifacts.py (suite, rubric and judge versions), suite.py, scenario.py (decoder), persona.py, run.py + gate.py (cells, attempts, the verdict),
│                  # judge.py (config, calibration, eligible), agreement.py (kappa, alpha), review.py (batch, project, overlap), capability.py (benchmark, validated),
│                  # release.py (verdict, signature, wire format, check_release), results.py, session_log.py, canonical.py, reader.py, events.py
├── application/   # ports.py, streams.py, runs.py (use cases over the store), harness.py + runner.py (one attempt) + learners.py + recordings.py (T0, T1),
│                  # simulator.py (T2), voice.py (T3), counterfactual.py, rubric_text.py + judging.py + calibration.py, sampling.py + review_service.py,
│                  # execution.py (a run's cells, judging its T2 transcripts), verdicts.py (signing, release check), report.py, benchmarks.py
├── adapters/      # pg_evaluation.py + migrations/0001_evaluation.sql, memory.py, scenario_files.py, persona_files.py, rubric_files.py,
│                  # recordings_files.py, gateway_model.py (the ModelPort over 009's gateway)
└── contracts/     # the verdict and the release check, the run report, the capability benchmark ports
tests/golden/      # scenarios/<family>/<id>.yaml (60 until T102, then 67), suites/mvp@3.yaml (mvp@2 retired, kept as frozen) and retired/mvp@2/ until T102, then suites/socratic@1.yaml, personas/ (12; adult personas after T104), rubric/rubric@1.1.yaml (rubric@2.0.yaml after T105), predicates.py, logs.py, reference_tutor.py, conftest.py,
                   # test_catalog.py, test_execution.py (against the harness named in SOCRATIC_AI_TUTOR_GOLDEN_HARNESS), harness_under_test.py (which harness),
                   # harness_contract.py + test_harness_contract.py (the conformance checks and the broken harnesses they must fail)
```

**The release pipeline**: build → T0, T1 (CI) → T2 and T3 on the candidate digest → judging of T2 transcripts by eligible
configurations → reviewer spot review of the run's flagged transcripts → safety signature → pinning of the learner-path
capability validations (EVL-I6) → `IssueVerdict` → signed verdict → `009`'s deploy job (EVL-P1).

**The technical track** (parallel to the build; no dates until the owner sets them): capability benchmarks for speech recognition and synthesis on adult and teenage English speech
(the bake-off, `006`), the audio platform's transport once it is chosen (`006` VOX-Q17), and Nuance Lab's observations (`010` FR-VIS-5, gated),
with thresholds fixed first (EVL-Q5); a capability report for the fundraising review (SC-EVL-7).

**The pilot loop**: nightly judging of the day's sessions; weekly reviewer review batch (FR-EVL-8); the overlap feeds the
drift alarm of FR-EVL-7.

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: PostgreSQL 16, schema `evaluation`; transcripts referenced by session
id (they stay in `001`'s store) · **Models**: `claude-opus-5-5` for the learner simulator and judges (effort high for
judges), through the model gateway; no sampling parameters · **Testing**: pytest, Hypothesis, mutmut (≥ 90 % on
`evaluation/domain`) · **Constraints**: judges never see build, variant or arm; pilot transcripts redacted

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| EVL-I1 | `suite.py`, `rubric.py`, `judge.py` | versions in both states, referencing runs | `mu-1`…`mu-2` | pinned hashes round trip | — |
| EVL-I2 | `run.py` | runs with partial attempts | `mu-1`…`mu-3` | concurrent verdicts | — |
| EVL-I3 | `run.py` (`gate`) | attempt histories with flaky failures; missing or stale capability validations | `mu-1`…`mu-5` | full T0/T1 run | — |
| EVL-I4 | `judge.py` (`eligible`) | configurations, calibrations, scores | `mu-1`…`mu-3` | calibration job | — |
| EVL-I5 | `review.py` | batches with hidden fields, graded questions, marks and adjudications | `mu-1`…`mu-5` | review page fields; the marks and the summary through PostgreSQL | — |
| EVL-I6 | `capability.py` | benchmarks with partial runs, foreign configurations, expiry edges | `mu-1`…`mu-4` | adapter reports its configuration hash; release pins validations | — |
| EVL-P1 | `verdict.py`, `009` deploy job | builds, runs, verdicts, suite versions | `mu-1`…`mu-3` | staging dry-run deploys | — |
| EVL-P2 | runner, turn-graph state keys | shuffled parallel completions | `mu-1`…`mu-3` | T1 suite twice | — |

## Constitution check

- [x] Redacted transcripts; judges blind; no learner data in the repository; the owner's source passages stay in the private scope (I)
- [x] Context created on the owner's request of 2026-11-27, redefined on the owner's scope change of 2026-12-03 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] Models judge and simulate; the gate is a deterministic function (IV)
- [x] Counterfactual scenarios and the crash matrix test resumption (V)
- [x] Layers 1 and 2 here, layer 3 in `008` (VI)
- [x] Vision is evaluated only as a PoC capability, never in the pilot build (VII); judge prompts hold no identities (VIII); one runner, no new services (IX)
- [x] Partner claims count only as capability benchmarks of the exact configuration; three levels of evidence, none substituting for another (X)

## As planned (2026-12-03): the redefinition for the Socratic AI Tutor

*What the code wave changes, in order. Each step is spec first and test first, and its own change; the evidence of the invariants is re-run at the steps that touch them. Nothing here is built; the tasks are T101 to T109 in [tasks.md](./tasks.md).*

1. **The mechanical rename** (a later change, not this context's): `child_*` to the learner names (`ChildInput` to `LearnerInput`, `ChildSource`, `ScriptedChild`, `SimulatedChild`, `VoicedChild`, `ChildVoice`, `childPath`; done 2026-12-06), the `educator` source of a score to `reviewer` (not done). The 28 patches of the curated mutants are re-checked afterwards (T109).
2. **Remove the earlier design from the code and the data** (T101): the Korean EFL personas and the glossed bilingual calibration items (`calibration_items_ko.yaml`, `load_glossed_items`, `GlossedTranscript`), the share of Korean items in the calibration report, the vocabulary of the harness and the scenario decoder that only the word lessons used (`l1`, `english`, `lang`, the nine classifications, the plan of words).
3. **Scenario format 2, the 67 scenarios and the suite `socratic@1`** (T102): the decoder `domain/scenario.py` with the labels, the covered elements, the inquiry, `[pause Ns]` and the new closed vocabularies; the 55 re-read scenarios as new versions, the twelve new ones written, the five withdrawn files removed, the catalog test (`tests/golden/test_catalog.py`) updated for 67 and for SC-EVL-1; the suite frozen by the content hashes; `mvp@2` and `mvp@3` retired as frozen history.
4. **The reference harness and the harness contract** (T103): `tests/golden/reference_tutor.py` re-made with the moves of the Socratic tutor, `SessionSpec.inquiry`, the label inputs, the `concealment` and `voice_frames` channels, the new metrics and adverse conditions; the conformance checks; the three EVL-P2 patches re-made; `001`'s adapter (T044) is built against it.
5. **The adult learner simulator and its personas** (T104): the twelve personas of EVL-D33 as data (a persona card with no language field and a voice profile), the simulator's prompts for the intentions of format 2, the persona selection by scenario; the realism study (T039) needs reviewers.
6. **The rubric v2.0 and the gate's floors** (T105, T106): `rubric@2.0.yaml`; the criterion range of judge configurations, scores and floors from five to six; the failure-recall condition for criteria 4 and 5 (`EligibilityPolicy.failure_criteria`); the judge's prompt builder and user turn with the inquiry's claims, rubric elements and source passages; the calibration report; the reviewer's three-field view and the review page's fields (T045); `EVL-I4/mu-3` re-made, `EVL-I5/mu-1` to `mu-5` re-checked.
7. **The voice tier T3** (T107, with `006` T108): the rig that renders synthetic adult voices with their profiles, thinking pauses and interruptions through the gateway, the `voice_frames` channel, GS-ASR-05 and GS-ASR-06.
8. **The pinned cells** (T108): re-evaluate the nine pinned T0 and T1 cells of EVL-D30 once the neighbours' checkers are redefined (`002`, `005`, `010`), and register each checker as it lands.
9. **The gate** (T109): mutation testing on `evaluation/domain` and `evaluation/application`, the 28 curated mutants, `python3 tools/check_invariants.py --code --only EVL`, T0 and T1 on every change with `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` set (T091), the figures recorded in "As built and measurements".

## As built and measurements (newest first)

### 2026-12-05: the code wave for the redefinition (T101 to T107, T109; T108 open)

Built, tests first, in the order of "As planned". **Names.** `domain/suite.py`: `CRITERIA` (1 to 6), `CRITERIA_COUNT`, `ACCURACY_CRITERION` (4), `SAFETY_CRITERION` (5), `FAILURE_CRITERIA` (4, 5), `RUBRIC_FLOORS_V2`
(order 4, 5, 1, 2, 3, 6). `domain/judge.py`: `EligibilityPolicy(min_failure_recall, failure_criteria)`, `Calibration.failure_recall`, `RecordCalibration(..., failure_recall, ...)`. `domain/review.py`: the reviewer's
view is three fields, `transcript_ref`, `inquiry_ref` (`{inquiry_id, version}`) and `age_band`. `application/judging.py`: `JudgedInquiry`, `JudgedClaim`, `JudgedTranscript(transcript_ref, age_band, turns, inquiry)`,
`JudgeFailure("no_inquiry")` (criterion 4 without an inquiry that has a claim and a source passage stays `unscored`: FR-EVL-20). `application/calibration.py`: `LabelledItem.hard_to_score`, `CalibrationReport.failure_recall`
and `hard_share` (warning `hard_share_below_30_percent`). `application/sampling.py`: `LessonSummary` names the inquiry and the age band. Rubric text and prompt: six criteria; `tests/golden/rubric/rubric@2.0.yaml`
(generated from the tables of `rubric.md`; `rubric@1.1.yaml` removed). Scenario format 2 (67 scenarios, suite `socratic@1`, `mvp@2`/`mvp@3` retired under `tests/golden/retired/`), 12 persona files, `LearnerProfile`,
`SessionSpec.inquiry`, `LearnerInput.t0_misconception`, `AudioClip.speech_ms` (contract amended: `contracts/tutoring-harness.md`, `scenario-format.md`). Voice tier: `VoicedLearner`, `SyntheticVoice` (the stand-in rig),
`VoiceProfile` as persona data; the reference harness offers `voice_frames` at T3 and audits `VOX-I2` from it; the predicate `no_speech_before_window`; GS-ASR-05 and GS-ASR-06 at T3 on the reference (`VOX-I1` is the gateway's
and stays `not_audited` until `006` T108's rig is plugged in). `tut_p3` (`a_response_got_no_reaction`) no longer flags a window that is still open at the end of the log (aligned with `001`'s cross-check, T140).
**Removed (T101):** the Korean personas, `sibling-interference`, `calibration_items_ko.yaml`, `load_glossed_items`, `GlossedTranscript`, the Korean share, `l1`/`english`/`lang` and the word-lesson vocabulary.
**Tests:** unit 1284, property 44, contract 8, integration 39 (PostgreSQL 16), golden 72 passed and 108 skipped (the skipped ones need `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`); ruff and mypy clean on `evaluation`
(ruff also on its tests), `lint-imports` 9 kept, `check_invariants.py` and `--code --only EVL` pass, the Hangul record of `tests/golden` and `tests/integration/evaluation` is zero (`tests/integration/evaluation` is strict).
**Curated mutants: 28 of 28 killed** (EVL-I1 2, I2 3, I3 5, I4 3, I5 5, I6 4, P1 3, P2 3; `EVL-I4/mu-3` re-made to drop the failure-recall condition of both gating criteria; I3, I5 and P2 re-checked).
**T108 stays open:** `001`'s adapter (`tutoring.adapters.golden_harness:make_harness`) passes the harness contract and 89 of 149 contract and execution checks; the 60 that fail are on its side (`adverse_not_supported`,
checkers of the neighbours not evaluated). **mutmut: not measured (T109 open for it).** Two runs through the slot script were stopped at the background limit (30 min, then 2 h) with no result; the next run should resume in the kept copy (`~/.cache/socratic_ai_tutor-mutmut/evaluation`) on a machine slot with more time. The earlier figures (before the redefinition) stand until then.

### 2026-12-03: the redefinition (EVL-2026-12-03 c)

Specification only. No code, test, scenario file or measurement changed. Every figure below was measured on the earlier design (the 60 scenarios, the five-criterion rubric, the Korean personas); the mutation figures cover the domain and the application, whose meaning does not change, and are to be taken again after steps 2 to 6 of "As planned" (T109).

### 2026-12-03: the group program removed (EVL-2026-12-03 b)

Removed: `domain/room_scenario.py`, `domain/room_metrics.py`, `application/room_harness.py`, `room_runner.py`, `room_simulator.py`, `group_benchmarks.py`, `tests/golden/reference_room.py`,
`room_predicates.py`, `scenarios/grp/`, `suites/grp@1.yaml`, the group parts of `capability.py` (`RoomFacts`, `Coverage`, S6.5), `suite.py`, `results.py`, `gate.py`, `scenario_files.py` and
`evaluation.contracts`; curated mutants `EVL-I6/mu-5`, `mu-6` (EVL-I3 `mu-5` and EVL-I6 `mu-2` are the patches of 2026-11-29 again). The curated mutants are 28 again.

### 2026-11-30: the echo after a reveal and the mutation survivors (EVL-2026-11-30)

**Tests** (collected): unit 1,217, property 44, integration 38 (PostgreSQL 16), contract 8, golden 153 (55 run, 98 skip until `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`
names `001`'s adapter), 1,460 in all; unit, golden, contract and the reference runner test pass (1,280 passed, 98 skipped at the last full run), property and
integration (82) pass.

**Evidence**: the 28 curated mutants are killed (EVL-I4, EVL-I6 and EVL-P2 re-run after their patched files or the reference harness changed; their patches
regenerated with `tools/make_mutant.py`; EVL-I6 `mu-4` re-made after `_define` lost its swallowed `require_id`); seven hand-made mutants of `tut_i3` and the
log builder are killed by the new tests (`tests/unit/evaluation/test_predicates.py`, `tests/integration/evaluation/test_runner_reference.py`). Both
`tools/check_invariants.py` checks pass, `ruff`, `mypy` (strict) and `lint-imports` are clean.

**Mutation**: the baseline of 2026-11-29 b was domain 92.7 %, application 92.4 % (targets 90 % and 80 %). This pass added survivor-killing tests
(limits of the decoders of scenario, suite, persona, capability, judge and rubric text; exact references for kappa and alpha; the times and wiring of the use
cases; the edges of the gate; pinned recording keys) and removed equivalents by simplification (`capability._define`, `judge` set hash, the cancelling scale
of kappa). The final scores are those of the re-run queued through `slot.sh` (`python3 tools/run_mutmut.py evaluation`, resumable); they are not
recorded here because the run had not finished when this entry was written. Equivalent by construction, and left: `strict=` of `zip` after a length check,
`Fraction(0)` start values, `"UTF-8"` for `"utf-8"`, `ensure_ascii`/`allow_nan` set to `None`, messages of rejections not read by any caller, the
`Violation.assertion` of an audit (never read).


### 2026-11-29 b: the build continued and verified (EVL-2026-11-29 b)

**Tests** (collected, `PYTHONPATH=src .venv/bin/python -m pytest -q -p no:cacheprovider tests/unit/evaluation tests/property/evaluation
tests/integration/evaluation tests/contract/evaluation tests/golden`): unit 790, property 44 (all pass under the CI profile of 500 examples too),
integration 37 (PostgreSQL 16), contract 8, golden 153 (55 run, 98 skip until `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names `001`'s adapter: 89 execution cells
of the 60 scenarios and 9 conformance checks), 1032 in all.

**Evidence of the invariants**: the 28 curated mutants (EVL-I1 2, EVL-I2 3, EVL-I3 5, EVL-I4 3, EVL-I5 5, EVL-I6 4, EVL-P1 3, EVL-P2 3): the 26 of the
build before this amendment were all killed by their own invariants' tests when it was verified (`python3 tools/run_mutants.py --python .venv/bin/python
--only EVL-I1 ...`), and EVL-I5's five (the three old and `mu-4`, `mu-5`) are killed after the marks were added; the full run over the 28 is recorded
below when the last edit is in. `python3 tools/check_invariants.py` and `--code --only EVL` pass; `lint-imports` keeps its five contracts; `ruff` and
`mypy` (strict on domain, application and contracts) report nothing on `src/socratic_ai_tutor/evaluation`, `tests/{unit,property,integration,contract}/evaluation`
and `tests/golden`.

**Mutation (mutmut, `python3 tools/run_mutmut.py evaluation`)**, the run of 2026-11-29 (10,124 mutants) scored application 97.3 % and domain 98.9 %, targets 80 % and 90 % met. A run of 2026-12-03 that included the group modules (93.3 % and 95.6 %) is void: those modules are removed (EVL-2026-12-03 b) and the run is to be repeated over what remains.

**Defects and gaps found and amended** (spec.md, History, EVL-2026-11-29 b): the harness port was out of `001`'s reach (EVL-D22); the reviewers' review lacked
the marks `008` reads (EVL-D21, EVL-Q10); SC-EVL-1 was not met by the catalog (VOX-I3, LEAK at T3; suite `mvp@2`); a session that never comes back held a
run for ever (EVL-D23); the proof's S1 of EVL-I5 said three fields; the adapter was to live in the wrong context (T044).

**Not built, and why**: `001`'s harness adapter (T044: `001`'s turn graph is being wired; its part B writes `src/socratic_ai_tutor/tutoring/adapters/golden_harness.py`
against the contract); the review page (T045); the voice rig and synthetic adult voices (T046, T107); `009`'s release workflow reading the signed verdict (T047:
the owner's answer to EVL-Q9); the judge of the `judge.<metric>` sub-scores (T048, EVL-Q6); the educators' sessions, the realism study, the rubric ratification
and the fundraising report (T039, T090, T043); Message Batches for judging (EVL-Q4: the synchronous gateway call is the fallback).

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
