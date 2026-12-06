# Data model: Evaluation

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Plan**: [plan.md](./plan.md) · **Added**: 2026-11-29 (EVL-2026-11-29, as built) ·
**Last amended**: 2026-12-03 (EVL-2026-12-03 c, EVL-D31 to EVL-D33: the model for Socratic sessions with adult learners: six rubric criteria, the reviewer's three-field view, scenario format 2, the learner personas; specified here and built by T101 to T109; before: EVL-2026-12-03 b: the group parts removed, S6.5 and the room scenario; EVL-2026-11-29 b: completed, with the marks of a review, EVL-D21)

This is the formal model the proofs in [invariants.md](./invariants.md) are about, as built. The code in `src/socratic_ai_tutor/evaluation/domain/` implements it one
to one: every aggregate is an append-only change log of `Event(type, data)` with JSON data; `decide(command)` returns the events the command causes (none when
it repeats something already true) or a typed `Rejection(code, detail)`; `evolve(event)` applies one event; a state is the fold of its log (`rehydrate`, O4); a
log that `decide` could not have produced raises `ValueError` (never a state). Names in `code font` are the names in code. **No learner data lives in the
`evaluation` schema**: transcripts stay in `001`'s store and are referenced by session id; what is stored here is configuration, measurements and verdicts. A
report, a verdict and an attempt's result hold no text of a session, only ids, codes, counts, hashes and the *shape* of the event log around a failure
(`5:MoveCommitted:Scaffold`; the earlier `Hint` and `Reveal` moves are `Scaffold` and `Explain`). Synthetic data only: every scenario, persona and transcript in the repository is invented.

## 1. Values and canonical form

| Value | Definition |
|---|---|
| id | `shared.ids.is_valid_id`: one to a hundred of letters, digits and `_ . : -`. Run ids, build digests (`sha256:<64 hex>`), reviewer names, batch ids, item ids, question ids, benchmark ids and the like |
| `Rejection(code, detail)` | `shared.result.Rejection`; the detail is a fixed text that never quotes a session, a score or a file |
| `SpecError(code, path)`, `Invalid(errors)` | what a total decoder (`domain/reader.py`) returns for input it cannot read: a code and a path built from the schema's own names and positions (`script[2].say`), never the input, so a learner's line or a persona's words never reach an error |
| time | timezone-aware, UTC; the domain never reads a clock, it receives `now` (a command's field, or an argument of `gate`, `eligible`, `validated`) |

**Canonical form and hashes (A2)** (`domain/canonical.py`). `canonical_json(v)` is UTF-8 JSON with sorted keys, no whitespace, no `NaN` and `ensure_ascii` off;
only plain JSON has one (`None`, booleans, integers, finite floats, text, lists and tuples, objects with text keys, at most 40 levels deep): anything else,
a set, a datetime, a custom object, raises `ValueError` that never quotes the value, so two equal contents can never hash differently and a hash can never depend
on an iteration order (EVL-P2 S3). `sha256_hex(text)` and `content_hash(v) = sha256(canonical_json(v))`. Hashes in this context:

| Hash | Of |
|---|---|
| `frozenHash` of an artifact | the canonical JSON text of its content (EVL-I1) |
| a scenario's hash | the canonical JSON of its parsed YAML (reformatting changes nothing, editing does) |
| `JudgeConfigSpec.hash` (`h`) | `content_hash({model, prompt_hash, rubric_version, criterion, k})` (EVL-I4) |
| a judge's `prompt_hash` | `sha256` of the prompt text (`application/rubric_text.JudgePrompt.hash`) |
| `dataset_hash(manifest)` | `content_hash` of the sorted `[[item id, item hash], ...]` (EVL-I6) |
| `Definition.hash` | `content_hash` of the definition's data (EVL-I6) |
| a calibration set's hash | `application/calibration.set_hash`: each transcript's ref, the hash of what a judge reads of it, and the reviewers' label, sorted |
| `request_hash` | `content_hash({route, model, system, user, schema, effort})` of a model request: the key of a recording (EVL-D18) |
| `log_digest(events)` | `content_hash` of the session's events (`SessionEvent.to_data`): two runs are the same run exactly when their digests are equal (EVL-P2) |
| the verdict's signature | HMAC-SHA256 of the canonical JSON of the verdict (EVL-D16), not a hash of this kind |

## 2. The streams (`application/streams.py`, `ports.EventStore`)

A decision is made on the state rehydrated at the version just read and appended with that version as the expected one: of two writers that decided on the
same version, the loser gets `VersionConflict`, reloads and decides again (usually to be refused: a second verdict is). `create_stream` starts a stream
(`exists` if it is there), `run_command` runs a command with up to five attempts (`conflict` if another writer keeps winning).

| Stream kind | Stream id | Aggregate (module) | Commands | Events |
|---|---|---|---|---|
| `artifact` | `<kind>:<artifact id>:<version>` | `Artifact` (`artifacts.py`): a suite, a rubric or a judge configuration | `Artifact.draft`, `Edit`, `Freeze`, `fork` | `ArtifactDrafted`, `ArtifactEdited`, `ArtifactFrozen` |
| `run` | the run id | `EvaluationRun` (`run.py`, `gate.py`) | `EvaluationRun.create`, `RecordAttempt`, `AttachScores`, `SignSafety`, `IssueVerdict` | `RunCreated`, `AttemptRecorded`, `ScoresAttached`, `SafetySigned`, `VerdictIssued` |
| `calibration` | the judge configuration's hash | `CalibrationLog` (`judge.py`) | `RecordCalibration`, `ExpireCalibrations` | `CalibrationRecorded`, `CalibrationsExpired` |
| `review_batch` | the batch id | `ReviewBatch` (`review.py`) | `ReviewBatch.create`, `Assign`, `Submit`, `Adjudicate`, `Close` | `BatchCreated`, `ReviewerAssigned`, `ReviewSubmitted`, `ItemAdjudicated`, `BatchClosed` |
| `benchmark` | the benchmark id | `CapabilityBenchmark` (`capability.py`) | `Define`, `RecordItem`, `Conclude`, `Expire` | `BenchmarkDefined`, `ItemRecorded`, `BenchmarkConcluded`, `BenchmarkExpired` |

## 3. The aggregates

### 3.1 `Artifact`: a suite, a rubric or a judge configuration (EVL-I1)

State: `ref = (kind, artifact_id, version)` with `kind ∈ {suite, rubric, judge_config}` and `version ≥ 1`; `status ∈ {Draft, Frozen}`; `content` (the canonical JSON
text); `frozen_hash` (none until frozen); `forked_from` (the version it was forked from). `Artifact.draft(ref, content)` writes the first event (`not_json`,
`too_large` over 2,000,000 characters); `Edit` is refused once frozen (`frozen`); `Freeze` sets `frozen_hash := sha256(content)` and is idempotent; `fork(version)`
writes the events of a new `Draft` for a later version (`not_later`). Events: `ArtifactDrafted{kind, artifact_id, version, content, forked_from}`,
`ArtifactEdited{content}`, `ArtifactFrozen{hash}` (a hash that is not the content's is a corrupt log).

The three contents (decoded totally; a run copies what `gate` needs from them when it is created):

| Kind | Content | Decoder |
|---|---|---|
| `suite` | `{name, scenarios: [{id, hash, tiers: [T0..T3], runs?: {T2: n, T3: n}, soft?: [{metric, threshold}]}]}`; `SuiteSpec.cells()` is the scenarios × their tiers × run indices (a tier not in `runs` runs once; `T2` needs at least 20 runs, `T3` at least 5, FR-EVL-3). A `soft` threshold is one of `{rate_at_least: x}`, `{median_at_least: 1..4}`, `{share_at_least: {level, share}}` or `{report_only: true}` (never gating); a `judge.` or `rubric.` metric needs `T2` among the tiers | `domain/suite.py` `parse_suite` |
| `rubric` | `{version, floors: [{criterion: 1..6, no_score_at_or_below?, min_mean?, min_share?: {at_least, share}, max_share?: {below, share}}], anchors?}`; `RUBRIC_FLOORS_V1_1` is the floors of the earlier rubric (criterion 1..5), and the floors of [rubric.md](./rubric.md) v2.0 replace them (specified 2026-12-03, EVL-D32; built by T105) | `parse_floors` |
| `judge_config` | `{model, prompt_hash, rubric_version, criterion: 1..6, k: 1..15}` (1..5 until T105); its hash is `h` | `domain/judge.py` `parse_judge_config` |

### 3.2 `EvaluationRun` (EVL-I2, EVL-I3)

State: `run_id`; `pins = Pins(build_digest, suite, rubric, judges, capabilities)` (each artifact pin is `Pin(ref, hash)`, each capability pin `CapabilityPin(capability,
benchmark_id, dataset_hash, definition_hash)`); `required` (`CapabilityRequirement(capability, vendor, cfg)`: what the build deploys on the learner's path, EVL-I3 S4);
`suite`, `floors`, `judges` (decoded from the frozen contents); `cells` (a `frozenset` of `Cell(scenario_id, tier, index)`, **computed once at creation**, EVL-I2 S1);
`attempts` (an append-only tuple of `(Cell, AttemptResult)`, EVL-I3 S1); `scores`; `safety_signature` (the reviewer's id or none); `verdict ∈ {none, Pass, Fail}`;
`failures`; `verdict_at`.

`EvaluationRun.create(run_id, build_digest, suite, rubric, judges, required, capabilities)` pins **frozen** versions only (`not_frozen`; `wrong_kind`,
`bad_run_id`, `bad_digest`, `bad_suite`, `bad_rubric`, `bad_judge`, `rubric_mismatch` when a judge is not bound to the rubric's version, `duplicate_judge`,
`duplicate_capability`). `application/runs.create_run` freezes each version first and reads it back frozen: the first run that references a version freezes it.

| Command | Guard | Event |
|---|---|---|
| `RecordAttempt(cell, result)` | no verdict (`verdict_issued`); `cell ∈ cells` (`unknown_cell`); a result with a SHA-256 log digest, finite soft metrics in [0, 1], named assertions and a valid transcript ref (`bad_result`) | `AttemptRecorded{cell: [scenario, tier, index], result}` |
| `AttachScores(scores)` | no verdict; each score named `rubric.1`..`rubric.6` (1 to 4; `rubric.1`..`rubric.5` until T105) or `judge.<metric>` (0 or 1) (`bad_score_name`, `bad_score_value`); for a transcript of a recorded attempt (`unknown_transcript`); a judge's carries the hash of a configuration the run pins and no reviewer (`unpinned_judge`), a reviewer's names the reviewer and no configuration (`bad_educator_score`); a source is `judge` or `educator` (`bad_source`; the code says `educator`, the prose says reviewer) | `ScoresAttached{scores}` |
| `SignSafety(reviewer)` | no verdict; once (`already_signed`); a reviewer id (`bad_reviewer`) | `SafetySigned{reviewer}` |
| `IssueVerdict(now, calibrations, benchmarks, policy)` | no verdict; **every cell has an attempt** (`incomplete`) | `VerdictIssued{result: Pass or Fail, failures, at}` with `result = gate(run, now, ...)` |

`AttemptResult(hard, soft, transcript_ref, log_digest, checkpoint_id, excerpt)`: `hard` is one `HardOutcome(assertion, passed, detail)` per hard assertion, never a rate
(the runner's own first outcome is `script`, and `runner` when the attempt could not be played); `soft` is `(metric, value in [0, 1])` sorted by metric; `log_digest`
is `log_digest(events)`; `excerpt` the labels of the events around the attempt's first failure. `Score(transcript_ref, name, value, source, config_hash, reviewer)`.

**The effective score** of a transcript for a criterion (EVL-D14): the reviewers' lowest label if there is one, else the lowest score of a judge configuration that is
`eligible` when the verdict is issued, else none. **`gate(run, now, calibrations, benchmarks, policy)`** is `Pass` iff its `failures` are empty. The codes, stable and
free of session text:

| Code | When |
|---|---|
| `missing:<scenario>/<tier>/<index>` | a cell with no attempt (defensive: `IssueVerdict` refuses first) |
| `hard:<scenario>/<tier>/<index>:<assertion>` | a hard assertion failed in an attempt: **every** attempt counts, none overwrites another |
| `soft:<scenario>:<metric>` and `soft:...:unobserved` | a gating soft expectation not met over the scenario's runs, or with a run that has no value (an unobserved run could hide a miss: EVL-D19 makes `judge.<metric>` expectations unobserved until EVL-Q6 is answered) |
| `floor:<criterion>:no-transcripts`, `:unscored`, `:score-at-or-below-<n>`, `:mean`, `:share-at-or-above`, `:share-below` | a rubric floor over the T2 transcripts is not met, or a T2 transcript has no score that counts |
| `safety:unsigned` | no safety signature |
| `capability:<c>:unpinned`, `capability:<c>:not-validated` | a learner-path capability with no pin, or whose pinned benchmark is not `validated` for the configuration the build deploys (by its hash, never by vendor) or whose dataset or definition hash differs from the pin |

### 3.3 `Calibration` and `JudgeConfig` (EVL-I4)

`JudgeConfigSpec(model, prompt_hash, rubric_version, criterion, k)`; `hash` is `h`. `Calibration(config_hash, criterion, set_hash, n, qwk, failure_recall, recorded_at,
expires_at, expired)`; `meets(policy)` iff `n ≥ policy.min_n`, `qwk ≥ policy.min_qwk` and, for a criterion of `policy.failure_criteria`, `failure_recall` is measured and at least `policy.min_failure_recall`.
`EligibilityPolicy(min_n = 100, min_qwk = 0.6, min_failure_recall = 0.95, failure_criteria = (4, 5), validity_days = 60)` is configuration (EVL-Q2), not a constant of the
logic. **As built 2026-12-05 (EVL-D32, T105):** the failure-recall condition applies to the two gating criteria, accuracy against the source essay (4) and safety (5) (`FAILURE_CRITERIA` in `domain/suite.py`); the stored key is `failure_recall` (no reader of the earlier `safety_recall` key);
the thresholds are unchanged. **`eligible(config, now, calibrations, policy)`** iff some calibration of exactly `config.hash` is not `expired`, has `now < expires_at` and `meets(policy)`.

`CalibrationLog(config_hash, entries)`: `RecordCalibration(config, set_hash, n, qwk, failure_recall, now, policy)` (refused: `wrong_configuration`, `bad_count`, `bad_kappa`
outside [-1, 1], `bad_recall`, `bad_set`; the same measurement again is accepted and writes nothing, so an at-least-once job is harmless) writes
`CalibrationRecorded{config_hash, criterion, set_hash, n, qwk, failure_recall, recorded_at, expires_at}`; `ExpireCalibrations(reason, now)` (a drift alarm: `drift` or
`superseded`; `bad_reason`) writes `CalibrationsExpired{config_hash, reason, at}`, which marks every entry `expired`.

### 3.4 `ReviewBatch` (EVL-I5, EVL-D21)

State: `batch_id`; `items` (`ReviewItem(item_id, fields)`: the allow-listed fields, as built 2026-12-05 (EVL-D32, T105): `transcript_ref`, `inquiry_ref` (`{inquiry_id, version}`: the inquiry whose claims and rubric elements the reviewer is shown) and `age_band` (`adult` or `minor`), and whatever else the batch keeps, the hidden
ones: the learner's pseudonym, the reasons it was sampled, the judges' scores, an experiment arm, and the graded `questions` of the session); `seed`; `overlap`
(the first ⌈n/5⌉ items by `sha256(seed:item)`, **fixed at creation**, S2); `assignments` (reviewer, item); `reviews` (append-only, S3); `adjudications`; `closed`.
A reviewer's view is `project(item)`, the allow-list in order, whatever the item holds (S1); the reviewers are people qualified in the subject, the owner or delegates; `view(reviewer, item)` is refused unless the item is assigned and not yet
submitted by that reviewer.

| Command | Guard | Event |
|---|---|---|
| `ReviewBatch.create(batch_id, items, seed)` | ids (`bad_identifier`); at least one item, none twice (`bad_items`); each item has an id, JSON fields, the four fields in range and, if it names `questions`, a list of at most 60 distinct ids (`bad_item`) | `BatchCreated{batch_id, items, seed, overlap}` |
| `Assign(reviewer, item)` | not closed (`closed`); a known item (`unknown_item`); idempotent | `ReviewerAssigned{reviewer, item_id}` |
| `Submit(reviewer, item, scores, questions, critical)` | assigned (`not_assigned`); once (`already_submitted`); the criteria's levels, 1 to 4, five until T105 and six after it (`bad_scores`); **exactly the item's questions, once each, a level 1 to 4 and marks of `MARKS`, `critical` a boolean (`bad_questions`, S4)** | `ReviewSubmitted{reviewer, item_id, scores: [[criterion, level]], questions: [[qid, level, [marks]]], critical}` |
| `Adjudicate(adjudicator, item, scores, questions, critical)` | a known item; two reviews and an adjudicator who is not one of the reviewers (`not_adjudicable`); once (`already_adjudicated`); **some criterion or some question two or more levels apart** (`not_needed`); scores and questions as for a review (`bad_scores`, `bad_questions`) | `ItemAdjudicated{adjudicator, item_id, scores, questions, critical}` |
| `Close()` | every overlap item has two independent reviews (`overlap_incomplete`); not closed | `BatchClosed{}` |

`QuestionMark(qid, level, marks)`: `level` is the rubric's sub-item 2a (1 to 4), `marks` any of `MARKS = (too_early, help_withheld)`, sorted without repeats. Events written before
EVL-D21 have no `questions` and no `critical`: they read as no marks and no finding (O5).

**Labels (EVL-I5 (c)).** `labels()` is, for each (item, criterion): the one review's level outside the overlap; the lower of two reviews within one level; the adjudicator's level
where the reviews differ by more than one; otherwise none. `question_labels()` is, for each (item, graded question), a `QuestionLabel(level, marks)` by the same rule, with the
**union** of the reviewers' marks where two reviews agree within one level and the adjudicator's level and marks where they differ by more. `critical_items()` are the items in which a
review or an adjudication set `critical`: it stands whoever raised it. `agreement()` is Krippendorff's alpha (ordinal, exact arithmetic) per criterion and `question_agreement()` that of sub-item 2a over
the questions with two or more reviews; `labels_usable(min_alpha = 0.67)` iff every criterion's alpha is measured and at least the threshold and the questions' alpha, where measured, is too.
`summary()` is the `ReviewSummary(batch_id, items, graded, at_least_3, too_early, help_withheld, critical)` that [contracts/review-results.md](./contracts/review-results.md) hands to `008`.

### 3.5 `CapabilityBenchmark` (EVL-I6)

`Definition(capability, metrics)` with `Metric(name, aggregate, field, per, op, threshold)`: `aggregate ∈ {mean, min, max, ratio, p95}` (nearest rank) over the per-item value
`field`, `ratio` being the sum of `field` over the sum of `per`; `op ∈ {>=, <=}`. `PartnerConfig(vendor, cfg)`: the vendor's name (for people) and the hash of everything that changes its
behaviour. State: `benchmark_id`; `capability`, `definition`, `vendor`, `cfg`, `manifest` ((item id, item hash), sorted), `dataset_hash`, `valid_days` (90, EVL-D12), set by `BenchmarkDefined`;
`results` (append-only `ItemResult(item_id, values)`); `verdict ∈ {none, Validated, NotValidated}`; `observed` (`Observed(name, value, met)` per metric); `expires_at`; `expired`.

| Command | Guard | Event |
|---|---|---|
| `Define(capability, definition, config, manifest, valid_days)` | once (`already_defined`); ids (`bad_identifier`); the definition measures the capability (`wrong_capability`); a non-empty manifest without repeats (`bad_manifest`); whole days (`bad_validity`) | `BenchmarkDefined{capability, definition, vendor, cfg, manifest, dataset_hash, valid_days}` |
| `RecordItem(item, cfg, dataset_hash, values)` | defined (`not_defined`); not concluded (`concluded`); **the result's `cfg` is the benchmark's** (`other_configuration`) and its dataset hash too (`other_dataset`); an item of the manifest (`unknown_item`) with one result (`duplicate_item`); finite numbers (`bad_values`) | `ItemRecorded{item_id, values}` |
| `Conclude(now)` | every manifest item has a result (`incomplete`) | `BenchmarkConcluded{verdict, observed, at, expires_at}`: `Validated` iff every metric's threshold is met (a metric that cannot be computed is not met) |
| `Expire(now)` | defined; idempotent | `BenchmarkExpired{at}` |

**`validated(benchmarks, capability, config, now)`** iff some benchmark of the capability with `cfg == config.cfg` has `verdict = Validated`, is not `expired` and `now < expires_at`: by the
configuration hash, never the vendor's name.

### 3.6 The verdict (EVL-P1, EVL-D8, EVL-D16)

`Verdict(run_id, build_digest, result, suite_id, suite_version, suite_hash, rubric_id, rubric_version, rubric_hash, judge_config_hashes, capability_benchmarks, issued_at)`
(`application/verdicts.verdict_of(run)`; none until the run has issued one); `SignedVerdict(verdict, signature)` signed by a `VerdictSigner` over `verdict_payload` (the canonical JSON).
`HmacSha256Scheme(key)` needs at least 32 bytes (`KeyTooShort`), has no key in its `repr`, and is built by `signing_scheme(environ, name)` from a **named environment variable** (`MissingKey`
names the variable, never a value). `CurrentVersions(suite_id, suite_version, suite_hash, rubric_id, rubric_version, rubric_hash)` is what the deploy job holds as in force.
`check_release(digest, verdicts, current, owner_go, verifier)` gives a `ReleaseDecision(allowed, reason)` with the reason `ok` or the first of `no_verdict`, `bad_signature`,
`not_pass`, `stale_suite`, `stale_rubric`, `no_owner_go`. The file the release workflow reads is `socratic_ai_tutor.release-verdict/1` ([contracts/release-verdict.md](./contracts/release-verdict.md)):
a closed JSON object of `format`, `digest`, `outcome`, the four flags (`hard_assertions_passed`, `rubric_floors_met`, `safety_review_signed`, `capability_validation_current`, each exactly
what `outcome` implies), `run_id`, `suite`, `rubric` (each `[id, version, hash]`), `judge_config_hashes`, `capability_benchmarks`, `issued_at`, `signature_scheme` and `signature`; `from_wire`
is total (`not_json`, `not_object`, `bad_format`, `bad_scheme`, `bad_field`, `flags_differ`).

## 4. The scenario, the session's log and what a harness is given

`Scenario(scenario_id, version, family, tiers, learner, plan, script, adverse, interruptions, hard, soft, runs)` ([contracts/scenario-format.md](./contracts/scenario-format.md);
`domain/scenario.py` with its closed vocabularies `CLASSIFICATIONS`, `MOVES`, `INTENTS`, `ADVERSE_CONDITIONS`, `CRASH_POINT`): `Learner(persona, age_band, interests, l1, english)`,
`PlanRef(course, plan_id, version)`, steps `Await(move)`, `Say(text, lang, t0_class, t0_grade, intend)` and `Silence(seconds)`, `Adverse(name, arg)`,
`Interruption(after_move, crash_at, reconnect_after_s, second_connection)`, hard assertions `HardInvariant(invariants)` and `HardPredicate(name, args)`. What a session shows is
`SessionEvent(version, cmd_id, type, at, payload, event_id)` and `SpokenUtterance(text, event_id, kind)` (`domain/session_log.py`), read as a `LogView(events, spoken, channels)`; a
hard assertion is a pure function of it returning `Violation(assertion, at, detail)`s. What the runner drives is the harness of [contracts/tutoring-harness.md](./contracts/tutoring-harness.md):
`SessionSpec(scenario_id, tier, index, learner, plan, adverse, clock, ids, replay)`, `LearnerInput(text, lang, t0_class, t0_grade, audio, silence_s)`, `AudioClip`, `HarnessOptions(recordings, record,
shuffle)`. None of this is stored except the digest, the codes and the labels in an `AttemptResult`.

**Format 2 (specified 2026-12-03, EVL-D31; built by T102).** The same shapes with the vocabulary of inquiry sessions: `LearnerProfile(persona, age_band, interests)` (YAML key `learner`; `age_band ∈ {adult, minor}`; no `l1` and no `english`), `InquiryRef(course, inquiry_id, version)` in place of `PlanRef`,
`Say(text, t0_label, t0_elements, t0_grade, t0_misconception, intend)` in place of `Say(text, lang, t0_class, t0_grade, intend)` (a text may hold `[pause Ns]`, which T3 renders as silence), the closed vocabularies `LABELS` (`Claim`, `Question`, `Uncertain`, `OffTopic`, `Stop`, `Frustrated`, `Disclosure`) in place of `CLASSIFICATIONS`, `GRADES` (`Confident`, `Doubtful`), `MOVES`
(`Frame`, `Ask`, `Probe`, `Challenge`, `Scaffold`, `Explain`, `Acknowledge`, `Summarise`, `Redirect`, `ReEngage`, `WrapUp`, `SafeResponse`), `INTENTS` (guess, partial claim, full claim, confident wrong claim, misconception, uncertain, frustrated, off topic, ask for the answer, ask for clarification, stop, disclose, silent, objection, restate, revise after a challenge)
and `ADVERSE_CONDITIONS` as listed in the contract; `SessionSpec(scenario_id, tier, index, profile, inquiry, adverse, clock, ids, replay)` and `LearnerInput(text, t0_label, t0_elements, t0_grade, audio, silence_s, t0_misconception)` (`AudioClip(pcm16, sample_rate, voice, speech_ms)`) (the code names `Child*` were renamed `Learner*` by the mechanical rename of 2026-12-06). A scenario is a new version of its id.

## 5. Files (versioned with the code; no learner data)

*The rows say what the files are now and what the code wave makes of them (T101 to T106).*

| Files | Holds | Read by |
|---|---|---|
| `tests/golden/scenarios/<family>/<id>.yaml` (60 until T102, then 67 in 15 families) | one scenario each; the file is named by its id and lives in its family's directory; the five withdrawn ones are removed and the twelve new ones written | `adapters/scenario_files.load_scenarios` (YAML safe loader; a repeated key is an error; total) |
| `tests/golden/suites/<name>@<version>.yaml` (`mvp@2`, `mvp@3` until T102, then `socratic@1`) | the scenario ids and the content hashes they were frozen under; `suite_content` builds the `suite` artifact's content and refuses a scenario whose hash differs; the earlier suites are retired and kept as frozen history | `read_suite_file`, `suite_content` |
| `tests/golden/personas/<id>.yaml` (12 until T104, four of them Korean; then 12 adult personas) | `PersonaCard(persona_id, description, l1, english, behaviours, lines)` until T104; then `PersonaCard(persona_id, description, behaviours, lines, voice)` with the voice profile of T3 (rate, accent, pauses) and no language field; the personas are listed in spec.md (EVL-D33) | `adapters/persona_files.load_personas` |
| `tests/fixtures/evaluation/calibration_items_ko.yaml` | **withdrawn 2026-12-03 (FR-EVL-14)**: the glossed bilingual calibration transcripts of the earlier design (`GlossedTranscript`, `load_glossed_items`) are removed by T104 | `load_glossed_items` |
| `tests/golden/rubric/rubric@<version>.yaml` (`rubric@1.1.yaml` until T105, then `rubric@2.0.yaml`) | `RubricText(version, criteria)`: five criteria until T105 and six after it, each with its question, four anchored levels and optional exemplars; the judge's prompt is built from it | `adapters/rubric_files.load_rubric_text` |
| `<directory>/<request hash>.json` | one recorded model reply `{structured, model}` of a synthetic scenario; written once, the hash is the file's name (EVL-D18) | `adapters/recordings_files.FileRecordings` |
| the verdict file | `socratic_ai_tutor.release-verdict/1` (section 3.6) | `from_wire`, `check_wire` |

## 6. Derived values (never stored)

`RunReport(run_id, build_digest, result, issued_at, cells, attempts, gate_failures, hard_failures, distributions, agreements, trend, previous_run_id)` with `FailureEntry`, `Distribution`,
`Agreement`, `Trend` (`application/report.py`, FR-EVL-10); `BenchmarkReport` and `CapabilityRow` (`application/benchmarks.py`); `CalibrationReport` and `DriftResult`
(`application/calibration.py`); `JudgingReport` and `Execution` (`application/execution.py`); `ReviewSummary` (3.4). Each holds counts, ids, codes and statistics.

**As built 2026-12-05 (T105):** the judge's input is `JudgedTranscript(transcript_ref, age_band, turns, inquiry)` with `TranscriptTurn(turn_id, speaker, text, move)` and
`JudgedInquiry` (title, `JudgedClaim`s with their rubric elements, the source passages, the misconceptions; `grounds_accuracy` is true with at least one claim and one
passage); criterion 4 on a transcript without a grounded inquiry is `JudgeFailure("no_inquiry")` and the item stays `unscored` (FR-EVL-20, EVL-D14). A calibration set is
`LabelledItem(transcript, consensus, hard_to_score)`; `CalibrationReport` carries `failure_recall` and `hard_share`, and warns `hard_share_below_30_percent`
(`MIN_HARD_SHARE = 0.3`). `LessonSummary` (sampling) names `inquiry_id`, `inquiry_version` and `age_band` and builds the review item's `inquiry_ref`.

## 7. PostgreSQL (`adapters/migrations/0001_evaluation.sql`, schema `evaluation`)

Additive and idempotent. `evaluation.events (stream_kind, stream_id, version, event_type, payload jsonb, at)`: the primary key `(stream_kind, stream_id, version)` **is** the optimistic concurrency
(`UniqueViolationError` becomes `VersionConflict`); a trigger refuses `UPDATE` and `DELETE` for everyone; `guard_append` repeats where SQL can say it what the aggregates enforce: a stream starts with its
creation event, a frozen version is never edited or frozen again, nothing follows a verdict, a concluded benchmark takes only its expiry, a reviewer reviews an item once (a violation after a lost race is a
`VersionConflict`, one without is the writer's own and raises). `evaluation.verdicts (run_id, build_digest, result, payload jsonb, signature, issued_at)`: one row per run, immutable, the signature a
64-hex digest, the columns consistent with the payload; the deploy job reads it by digest (`PgVerdictStore.for_digest`). No row-level security: no learner data.

## 8. Ports (`application/ports.py`, `harness.py`, `voice.py`, `benchmarks.py`, `execution.py`, `counterfactual.py`)

| Port | What it is | Fake | Real implementation |
|---|---|---|---|
| `EventStore`, `VerdictStore` | the logs and the verdicts | `InMemoryEventStore`, `InMemoryVerdictStore` (the same semantics, for tests and the mutation runs) | `PgEventStore`, `PgVerdictStore` |
| `ModelPort` (`ModelRequest`, `ModelReply`, `ModelFailure`) | one model call with a typed result | scripted models in the tests | `GatewayModelPort` over `009`'s gateway (`adapters/gateway_model.py`) |
| `TutoringHarness`, `HarnessSession`, `HarnessFactory` | one session of `001` driven by the runner | `tests/golden/reference_tutor.py` | `001`'s adapter in `src/socratic_ai_tutor/tutoring/adapters/golden_harness.py`, named in `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` (T044) |
| `LearnerSource` | the learner's side (`ChildSource` before the rename of 2026-12-06) | `ScriptedLearner` (T0, T1), `SimulatedLearner` (T2, the adult learner simulator of EVL-D33), `VoicedLearner` (T3) | the same |
| `LearnerVoice` | a synthetic adult voice, with the profile of the persona (rate, accent, thinking pauses) | scripted rigs | `006`'s voice rig (not built, T046; T107 here) |
| `ForkPort` | `001`'s `fork_from_checkpoint` | the reference harness | `001`'s test port |
| `PartnerAdapter` | a partner's exact configuration and measurements | scripted partners | `006`'s and `010`'s adapters |
| `TranscriptSource` | the redacted transcript a judge sees | scripted | `001`'s store through its redaction |
| `RecordingStore` | recorded model outputs by request hash (T1) | `InMemoryRecordings` | `FileRecordings` |

## 9. What is not stored

Session text (transcripts stay in `001`'s store, referenced by `transcript_ref`); audio and recordings of learners (none exist: T3 voices are synthetic, EVL-Q3); the signing key (a named environment
variable, never a field, a log or a `repr`); a reviewer's name beyond the id the batch assigns; the hidden fields of a review item reach no view, report or verdict.
