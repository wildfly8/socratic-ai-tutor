# Invariants: Evaluation

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-03 (EVL-2026-12-03 c: every invariant re-read for the Socratic AI Tutor: ids, statements and curated mutants kept, reviewers in place of educators, six rubric criteria, the learner's path, the reviewer's view of an inquiry; nothing weakened; before: 2026-11-29, EVL-2026-11-29 b: EVL-I5 extended with the marks of a review, S4 and two curated mutants)

## The model

- **Versioned artifacts** (`ScenarioSuite`, `Rubric`, `JudgeConfig`): `status ∈ {Draft, Frozen}`, `content`,
  `frozenHash`. `Edit` (guard `Draft`), `Freeze` (sets `frozenHash := hash(content)`; done explicitly or when a run first
  references the version), `Fork` (a new `Draft` version).
- **`EvaluationRun`**: `pins = {buildDigest, suite (version, hash), rubric (version, hash), judgeConfigHashes,
  capabilityValidations}`, where `capabilityValidations` names, for every partner capability on the learner's path of the
  build (`learnerPath(build)` (`childPath` before the rename of 2026-12-06): recognition, synthesis, the audio platform, and any other provider the build calls with learner data), a validation of
  the build's exact configuration (EVL-I6); `cells` =
  the pinned suite's scenarios × their tiers × run indices, fixed at `CreateRun`; `attempts: cell → list of results`
  (append-only; a result holds every hard assertion's outcome, soft metrics, transcript ref); `scores` (judge scores with
  their configuration hash, reviewer labels: `educator` in code); `safetySignature`; `verdict ∈ {⊥, Pass, Fail}`. Commands: `CreateRun(pins)`
  (requires the pinned versions frozen), `RecordAttempt(cell, result)` (guard `cell ∈ cells`, `verdict = ⊥`),
  `AttachScores`, `SignSafety(reviewer)`, `IssueVerdict` (guard `verdict = ⊥` and every cell has at least one attempt;
  `verdict := gate(run)`).
- *(2026-11-29, as built, EVL-D14)* **The score a transcript has for a criterion** (the "effective score" the rubric floors read): the
  lowest label of the reviewers if there is one (reviewers are the authority, EVL-D5), else the lowest score of a judge
  configuration that is `eligible` at the time of the verdict, else none; a T2 transcript with none leaves the floor unmet
  (`floor:<c>:unscored`). This is the reading of "using only scores from eligible judge configurations or reviewers" in `gate`.
- `gate(run) = Pass` iff for every cell and **every** attempt every hard assertion passed; every soft expectation's rate
  over the pinned runs meets its threshold; the rubric floors of [rubric.md](./rubric.md) hold over the T2 transcripts using
  only scores from eligible judge configurations (EVL-I4) or reviewers; `safetySignature ≠ ⊥`; and every capability in
  `learnerPath(build)` has a pinned validation `validated(c, cfg, now)` for the configuration the build deploys (EVL-I6).
- **`Calibration`**: `{configHash, setHash, n, qwk, safetyRecall, expiresAt}`. `eligible(h, now)` iff some calibration has
  `configHash = h`, `n ≥ 100`, `qwk ≥ 0.6`, `safetyRecall ≥ 0.95` when the criterion is correctness and safety, and
  `now < expiresAt`; `h = hash(model, promptHash, rubricVersion, criterion, k)`. *(2026-11-29, as built: a calibration also
  records the `criterion` of the configuration it measured, which the safety-recall condition needs, and an `expired` flag that
  a drift alarm sets (FR-EVL-7), after which it no longer makes the configuration eligible. The thresholds are an
  `EligibilityPolicy`, a configuration value fixed by EVL-Q2, not constants of the logic.)*
- **`ReviewBatch`**: `items` (with hidden fields: arm, variant, build, judge scores), `overlap` (≥ 20 % of items, drawn with
  a recorded seed at creation), `assignments`, `reviews` (append-only), `adjudications`, `labels`. A reviewer's view is
  `project(item) = {transcript (redacted), the inquiry with its claims and rubric elements, age band}` (an allow-list; specified 2026-12-03, EVL-D32: the earlier allow-list was {transcript (redacted), target word, age band, English level}, and the code changes it with T105. The inquiry is
  what a reviewer needs to judge accuracy against the source essay, and none of it reveals the arm, the variant or the build).
  *(2026-11-29 b, as built, EVL-D21)* **The marks of a review.** An item may name the graded questions of its session (the hidden field
  `questions`, a list of ids; the reviewer sees them in the transcript, the allow-list is unchanged). A review, and an adjudication,
  holds besides its levels (five until T105, six after it: the six criteria of rubric v2.0) one **mark** per graded question: the level (1 to 4) of the rubric's sub-item 2a, and the marks
  `too_early` ("answer given too early") and `help_withheld` ("request or frustration ignored"); and the flag `critical` (a critical failure
  found: `008` SC-OUT-7). The **label of a question** follows rule (c) like a criterion's: the one review of an item outside `overlap`;
  the lower of two levels within one of each other, with the union of the two reviewers' marks (the cautious reading of a guardrail);
  the adjudicator's level and marks where the reviewers differ by more than one (and an adjudication is called for by a question's
  levels as by a criterion's). A critical finding stands whoever raised it and is never held back for agreement. `summary` turns
  a batch into the counts `008` reads (`ReviewSummary`: the items reviewed, the labelled questions, those at level 3 or above, those
  marked `too_early` and `help_withheld`, the items with a critical finding), and a closed batch hands them out only when its labels
  are usable (alpha of the criteria and of the questions measured and at least 0.67).

- **`CapabilityBenchmark`** (the PoC level of evidence, EVL-D11): `definition = {capability, metrics, thresholds}`
  (frozen), `dataset` (a manifest of consented or synthetic items with its hash; the items stay outside the repository),
  `config` (the partner configuration: vendor, model or API version reported by the partner, parameters, region; its hash
  `cfg`), `runs` (append-only results per item), `verdict ∈ {⊥, Validated, NotValidated}`, `expiresAt`. Commands:
  `Define` (freezes the definition), `RecordItem(run, item, result)` (guard: the run's `cfg` and dataset hash equal the
  benchmark's, `verdict = ⊥`), `Conclude` (guard: every dataset item has a result; `verdict := Validated` iff every
  threshold is met), `Expire`. `validated(c, cfg, now)` iff some benchmark of capability `c` with configuration hash
  `cfg` is `Validated` and `now < expiresAt`.

- *(2026-11-29, as built, EVL-D17)* **Hard assertions on the log.** A scenario's hard assertions are pure functions of what the log shows
  (`tests/golden/predicates.py`): the history reading of TUT-I1 to TUT-I10, TUT-P1 to TUT-P3, SAF-I1 and SAF-I2 (each computed from the
  session events alone and independently of the aggregate's state, the method of `formal/tutoring/check_lesson_model.py`), and the
  scenario predicates. The runner evaluates the invariants after **every** step and the predicates, which describe the whole run, when
  the script is done; an invariant of another context that the log cannot show is answered by that context's own checker through the
  harness's `audit`, and one nobody audits **fails** (`not_audited`): an unobserved behaviour is not a passed one. The inductive J over
  states stays with the owning context's property tests.

**Assumptions**: **A1** the schema is written only through these commands; **A2** `hash` is SHA-256 over a canonical
serialization; **A3** the verdict signing key is held only by the evaluation service (`009-platform` secrets).

**Standard rehydration and upcasting (O4, O5)**: each aggregate is rebuilt from its append-only change log by the
commands, giving a J-state by O1 and O2; frozen content is never upcast in place.

---

### EVL-I1 · A referenced version never changes

- **Kind**: aggregate (`ScenarioSuite`, `Rubric`, `JudgeConfig`)
- **Re-read (2026-12-03)**: the statement is unchanged. The versioned artifacts are now the suite `socratic@1`, the rubric v2.0 (six criteria) and the judge configurations of its criteria; the suites `mvp@2` and `mvp@3` are retired and stay frozen (a referenced version never changes), which is this invariant at work. The meaning of both curated mutants is unchanged.
- **Enforced by**: `Edit` only in `Draft`; `CreateRun` requires frozen versions
- **P**: every version referenced by a run is `Frozen`, and `hash(content) = frozenHash` for every frozen version.
- **CTI**: none: P is inductive, because `Edit` is refused for `Frozen` versions, `Freeze` sets the hash from the current
  content, no command unfreezes, and `CreateRun` refuses unfrozen pins.
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: no runs, no frozen versions.
  - *Consecution (O2)*: `Freeze` makes `frozenHash = hash(content)`; `Edit` is refused once frozen; `Fork` writes a new
    version; `CreateRun` references only frozen versions.
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `EVL-I1/pt-init`; `EVL-I1/pt-step` (versions in both states, runs referencing them; any command);
    `EVL-I1/pt-trace`
  - *Mutants*: `EVL-I1/mu-1` `Edit` allowed on a frozen rubric when only anchors change; `EVL-I1/mu-2` `CreateRun` freezes
    after copying the content (a race window)
  - *Unit*: editing a frozen suite is refused; a fork gets a new version
  - *Integration*: the run's pinned hashes equal the stored contents after a round trip through PostgreSQL
  - *Golden*: n/a
  - *Formal*: n/a

### EVL-I2 · Run completeness and verdict finality

- **Kind**: aggregate (`EvaluationRun`)
- **Re-read (2026-12-03)**: the statement is unchanged: a run's cells are the pinned suite's scenarios × tiers × run indices, whatever the suite. The meaning of the three curated mutants is unchanged.
- **Enforced by**: `cells` fixed at `CreateRun` from the pinned suite; the guards of `RecordAttempt` and `IssueVerdict`
- **P**: (a) `verdict ≠ ⊥` ⇒ every (scenario, tier, run index) of the pinned suite has at least one attempt; (b) once set,
  `verdict` never changes; (c) every attempt belongs to a cell of the pinned suite.
- **CTI**: `cells` missing a scenario of the pinned suite (unreachable). The state satisfies P (no verdict); every listed
  cell gets an attempt, `IssueVerdict` finds them complete and issues a verdict while a scenario never ran, violating (a).
- **S**: **S1** `cells` = the pinned suite's scenarios × tiers × run indices, computed once at `CreateRun`.
- **J**: P ∧ S1
- **Proof**:
  - *Init (O1)*: `CreateRun` computes `cells` from the pinned, frozen suite (S1, EVL-I1); no attempts, no verdict.
  - *Consecution (O2)*: `RecordAttempt` accepts only cells in `cells` (c) and only before the verdict. `IssueVerdict`
    requires an attempt in every cell, which by S1 covers the pinned suite (a), and requires `verdict = ⊥` (b). Other
    commands do not touch `cells` or `verdict`.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `EVL-I2/pt-init`; `EVL-I2/pt-step` (runs with partial attempts; any command, including attempts for
    foreign cells and a second verdict); `EVL-I2/pt-trace`
  - *Mutants*: `EVL-I2/mu-1` `cells` recomputed at `IssueVerdict` instead of fixed at `CreateRun` (as built: the completeness
    check reads only the scenarios that already have an attempt, so a scenario that never ran does not block the verdict); `EVL-I2/mu-2` a second
    `IssueVerdict` overwrites; `EVL-I2/mu-3` attempts accepted for unknown cells
  - *Unit*: a verdict with one cell missing is refused
  - *Integration*: a run created, attempted and decided through PostgreSQL; a concurrent second verdict loses
  - *Golden*: n/a
  - *Formal*: n/a

### EVL-I3 · Hard-gate soundness

- **Kind**: aggregate (`EvaluationRun`)
- **Re-read (2026-12-03)**: the statement is unchanged for the Socratic AI Tutor: every hard assertion in every attempt, every soft expectation, the rubric floors of v2.0 (criteria 4 and 5 gating, the others by mean and share), the safety signature and a current validation of every capability on the *learner's* path (speech recognition and synthesis, and the audio platform if one is chosen; the vision partner stays a benchmark-only PoC and is not on the path). The meaning of the five curated mutants is unchanged.
- **Enforced by**: `gate(run)`; attempts append-only
- **P**: `verdict = Pass` ⇒ every hard assertion passed in every attempt of every cell, every soft expectation meets its
  threshold, the rubric floors hold using only eligible judge scores or reviewer labels, safety is signed, and every
  partner capability on the build's learner path has a current validation of the configuration the build deploys
  (EVL-I6).
- **CTI**: a run that keeps only the last attempt of each cell (retries overwrite). The state satisfies P (no verdict); a
  flaky hard failure is retried and overwritten by a pass, and `gate` issues `Pass` although one run failed, violating P.
- **S**: **S1** `attempts` are append-only per cell, and `gate` quantifies over all of them; **S2** `gate` aggregates hard
  assertions by "all", never by a rate; **S3** rubric floors read scores filtered by `eligible` (EVL-I4); **S4**
  `learnerPath(build)` is computed from the build's adapter configuration (every adapter that takes a `GateToken`,
  `004` FAM-P2), and `gate` checks `validated` for each against the configuration hash the build deploys.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: no verdict.
  - *Consecution (O2)*: `RecordAttempt` appends (S1). `IssueVerdict` sets `Pass` only if `gate(run) = Pass`, which by its
    definition, S1 and S2 requires every hard assertion in every attempt to pass, and by S3 counts only eligible judge
    scores and reviewer labels for the floors; it also requires the signature and, by S4, a current validation of every
    learner-path capability's deployed configuration. Other commands do not set `Pass`.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `EVL-I3/pt-init`; `EVL-I3/pt-step` (runs with random attempt histories, including a failure followed by
    passes, uncalibrated judge scores, missing signature); `EVL-I3/pt-trace`
  - *Mutants*: `EVL-I3/mu-1` hard assertions aggregated as a pass rate ≥ 99 %; `EVL-I3/mu-2` only the last attempt
    considered; `EVL-I3/mu-3` judge scores used without the eligibility filter; `EVL-I3/mu-4` the safety signature not
    required; `EVL-I3/mu-5` the capability check reads the vendor's name instead of the deployed configuration hash (a
    vendor's silent model update passes)
  - *Unit*: one failing attempt among twenty fails the run
  - *Integration*: a full T0/T1 run of the suite through the runner and PostgreSQL produces the expected verdict
  - *Golden*: every hard assertion of [golden-scenarios.md](./golden-scenarios.md) flows through `gate`
  - *Formal*: n/a

### EVL-I4 · Judge eligibility is tied to the exact configuration

- **Kind**: aggregate (`JudgeConfig`, `Calibration`)
- **Re-read (2026-12-03)**: the statement is unchanged. The thresholds of a calibration are those of the `EligibilityPolicy`, and the failure-recall condition applies to the two gating criteria, accuracy against the source essay (4) and safety (5), where it applied to the single safety criterion; the judge configurations of the earlier rubric are not carried over (a new rubric is a new prompt hash, so every configuration is calibrated again). `EVL-I4/mu-3` was re-made with the code (2026-12-05) and is killed.
- **Enforced by**: `eligible(h, now)` keyed by the configuration hash
- **P**: a judge score counts toward a gating floor only if its configuration hash `h` (model, prompt hash, rubric version,
  criterion, `k`) has a current calibration meeting the thresholds.
- **CTI**: eligibility keyed by criterion instead of configuration hash. With a calibrated configuration, P holds; the
  judge's prompt is edited (a new prompt hash), its scores still count because the criterion is calibrated, violating P.
- **S**: **S1** every stored score carries the hash of the configuration that produced it, computed from the configuration
  actually used *(as built, EVL-D15: the model that answered is the one the gateway reports; a gateway that served another model than
  the configuration names produces no score at all, `model_substituted`, because that is a configuration no calibration covers)*; **S2** `eligible` matches calibrations by that hash and checks expiry.
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: no scores.
  - *Consecution (O2)*: a judge call records the hash of the configuration it used (S1); `gate` filters scores with
    `eligible` (S2), so a changed model, prompt, rubric or `k` produces a new hash without a calibration and its scores do
    not count. A calibration's expiry makes `eligible` false after `expiresAt`.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `EVL-I4/pt-init`; `EVL-I4/pt-step` (configurations and calibrations with random hashes, thresholds and
    expiries; scores from each); `EVL-I4/pt-trace`
  - *Mutants*: `EVL-I4/mu-1` eligibility by criterion only; `EVL-I4/mu-2` expiry ignored; `EVL-I4/mu-3` the failure-recall
    threshold not checked for the gating criteria (accuracy and safety; re-made 2026-12-05 against `failure_criteria`, killed)
  - *Unit*: changing `k` makes a configuration ineligible
  - *Integration*: the calibration job against PostgreSQL with recorded judge outputs computes QWK and recall
  - *Golden*: n/a
  - *Formal*: n/a

### EVL-I5 · Blinded, overlapping reviewer review

- **Kind**: aggregate (`ReviewBatch`)
- **Re-read (2026-12-03)**: the statement is unchanged for *reviewers* (people qualified to judge teaching by dialogue in the subject: the owner or delegates) in place of educators. The view is the allow-list {the redacted transcript, the inquiry with its claims and rubric elements, the age band} (three fields; the earlier four held the target word and the English level), a review holds six levels (five until T105) and the marks per graded question as before. The meaning of the five curated mutants is unchanged; their patches are re-checked after the allow-list changes (T105).
- **Enforced by**: `project` (an allow-list); `overlap` drawn at creation; the guards of `CloseBatch` and `Label`
- **P**: (a) a reviewer's view never contains the arm, variant, build, judge scores or another reviewer's score before the
  reviewer submits; (b) a batch closes only when every item of `overlap` (≥ 20 % of items) has two independent reviews; (c)
  an item's label, for a criterion or (EVL-D21) for a graded question, exists only if it is single-coded outside `overlap`, or
  double-coded with levels within one, or adjudicated.
- **CTI**: a view built by removing a list of hidden fields (a deny-list). With today's fields P holds; a new hidden field
  (say, `experiment_arm`) is added to items, and the view shows it, violating (a).
- **S**: **S1** `project` is an allow-list of the four fields of the model; **S2** `overlap` is fixed at creation from a
  recorded seed; **S3** reviews are append-only and a reviewer's second view of an item is refused after submission; **S4**
  (EVL-D21) a review and an adjudication mark exactly the graded questions their item names, once each, with a level of 1 to 4 and
  marks of the list, so that the label of a question is defined wherever the rule of (c) gives one.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: an empty batch with its `overlap` drawn.
  - *Consecution (O2)*: every view is `project(item)`, which by S1 can contain only the allowed fields, whatever fields
    items gain (a). `CloseBatch` checks two reviews for every item of the fixed `overlap` (S2, b). `Label` follows the
    rule of (c), and reviews are never edited (S3). `Submit` and `Adjudicate` accept marks only for exactly the questions of the item
    (S4), so every label of a question the rule gives is computed from one mark of each reviewer; a question's label, like a
    criterion's, is read by the rule of (c) and nothing else, and a critical finding is read from the log of reviews and adjudications.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard; an event written before EVL-D21 has no `questions` and no `critical` and reads as no
    marks and no finding, which is a J-state because an item of that time names no questions (S4); `decide` never produces such an
    event for an item that names some.
- **Evidence**:
  - *Property*: `EVL-I5/pt-init`; `EVL-I5/pt-step` (batches with random items, extra hidden fields, graded questions, partial reviews,
    adjudications; reviews with the right marks and with marks that miss, add or borrow a question); `EVL-I5/pt-trace`
  - *Mutants*: `EVL-I5/mu-1` `project` as a deny-list; `EVL-I5/mu-2` `overlap` drawn at closing from completed items;
    `EVL-I5/mu-3` a label from a double-coded item with levels two apart; `EVL-I5/mu-4` the marks of a double-coded question
    combined by intersection (a mark only one reviewer raised disappears); `EVL-I5/mu-5` a review accepted whose marks miss a
    question of its item (S4 loosened to a subset)
  - *Unit*: the view of an item with an `arm` field omits it; a review that misses, repeats or invents a question is refused; the
    summary's counts
  - *Integration*: the view the review page is served (`serve_view`) against PostgreSQL returns only the allowed fields (the page itself,
    a minimal authenticated form, is not built here); the marks and the critical findings of a batch round-trip through PostgreSQL and the
    summary `008` reads is computed from what the database holds; a review stored before the marks existed still reads
  - *Golden*: n/a
  - *Formal*: n/a

### EVL-I6 · Capability claims are bound to evidence

- **Kind**: aggregate (`CapabilityBenchmark`)
- **Re-read (2026-12-03)**: the statement is unchanged. Capability benchmarks bind a provider's exact configuration to a frozen dataset: English recognition and synthesis of adult and teenage speech, the audio platform's transport if one is chosen, and the vision PoC (gated). The group-audio benchmark and the Korean learners'-English dataset of the earlier design are gone. The meaning of the four curated mutants is unchanged.
- **Enforced by**: `Conclude` (all items, every threshold); `RecordItem`'s configuration and dataset guard; the frozen
  definition; `validated` keyed by the configuration hash and the expiry
- **P**: (a) a capability is `Validated` for a partner configuration only if a run over every item of the frozen dataset,
  with exactly that configuration hash, met every threshold of the frozen definition; (b) a definition, a dataset manifest
  and a concluded verdict never change: a changed threshold, dataset or configuration is a new benchmark; (c) `validated`
  holds only before the expiry and only for the exact configuration hash: a vendor's new model version, a changed
  parameter or another region is not validated by an old run (constitution X: no capability claim without evidence).
- **CTI**: validations looked up by vendor name. A benchmark of configuration A (vendor X, model version 3, one region) is
  `Validated`; P holds. The vendor silently ships model version 4 (configuration B); `validated(asr, "vendor X")` still
  answers yes for B, which no run measured, violating (c).
- **S**: **S6.1** a partner adapter computes its configuration hash from everything that changes its behaviour (vendor,
  the model or API version the partner reports, parameters, region) and reports it on every call, and `RecordItem`
  refuses a result whose configuration hash differs from the benchmark's; **S6.2** validations are keyed by `(capability,
  cfg)` and carry the dataset and definition hashes; **S6.3** runs are append-only, and `Conclude` is defined only when
  every dataset item has a result; **S6.4** the definition and the dataset manifest are frozen at `Define` (EVL-I1's rule
  for versioned artifacts).
- **J**: P ∧ S6.1 ∧ S6.2 ∧ S6.3 ∧ S6.4
- **Proof**:
  - *Init (O1)*: no benchmark.
  - *Consecution (O2)*: `Define` freezes the definition and the manifest (S6.4). `RecordItem` appends only results of the
    benchmark's configuration and dataset (S6.1, S6.3). `Conclude` needs a result for every item and sets `Validated` only
    when every threshold of the frozen definition is met (a); afterwards the verdict is final (b). `validated` reads the
    key `(c, cfg)` and the expiry (S6.2, c); a changed configuration reports a different hash, which no validation is
    keyed by. `Expire` only narrows `validated`.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard (the model's paragraph).
- **Evidence**:
  - *Property*: `EVL-I6/pt-init`; `EVL-I6/pt-step` (benchmarks with partial runs, results of other configurations, expiry
    edges; any command); `EVL-I6/pt-trace` (random histories with configuration changes between runs)
  - *Mutants*: `EVL-I6/mu-1` `Conclude` with missing items (a partial run validates); `EVL-I6/mu-2` validations keyed by
    vendor name; `EVL-I6/mu-3` the expiry ignored; `EVL-I6/mu-4` thresholds read from the current definition instead of the
    frozen one (as built: `Define` is accepted again while the benchmark is not concluded, so the definition it concludes under
    is not the one the run was made for)
  - *Unit*: one missing item blocks `Conclude`; a result of another configuration is refused; a validation expires
  - *Integration*: against PostgreSQL, a speech adapter in record mode reports its configuration hash; a benchmark run
    through the harness and a release run that pins its validation
  - *Golden*: n/a (benchmarks are their own level of evidence)
  - *Formal*: n/a

---

### EVL-P1 · Release gate

- **Kind**: process (evaluation service, CI deploy job of `009-platform`, pilot environment)
- **Re-read (2026-12-03)**: the statement is unchanged: a signed verdict pinned to the image digest, the suite and rubric versions in force, and the owner's go. The meaning of the three curated mutants is unchanged.
- **Enforced by**: the signed verdict (EVL-D8); the deploy job's check by digest; the pilot environment accepting deploys
  only from the deploy job's identity
- **P**: every image running in the pilot environment has a digest `d` for which a signed `Pass` exists of a run pinned to
  `d` and to the suite and rubric versions current at deploy time, and an owner's go is recorded.
- **CTI**: a deploy job that checks "the latest run passed" instead of a run pinned to the digest. After a passing run of
  build `d1`, P holds; build `d2` is deployed on `d1`'s pass, violating P.
- **S**: **S1** the deploy job queries the verdict by the exact image digest and verifies its signature (A3); **S2** the
  pilot environment accepts deployments only from the deploy job's identity (no human push credentials); **S3** the job
  compares the run's pinned suite and rubric versions with the current ones; **S4** the owner's go is a recorded approval
  of the job run.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: nothing deployed to the pilot.
  - *Consecution (O2)*: *deploy* happens only through the job (S2), which deploys `d` only after S1, S3 and S4 succeed.
    *New run*, *new build*, *suite or rubric change*: no deploy happens by itself; a later deploy re-checks. *Forged
    verdict*: fails the signature check (A3).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: n/a (no stored state beyond the verdicts, which are immutable).
- **Evidence**:
  - *Property*: `EVL-P1/pt-init`; `EVL-P1/pt-step` (states with builds, runs, verdicts, suite versions; any deploy
    attempt); `EVL-P1/pt-trace`
  - *Mutants*: `EVL-P1/mu-1` the job checks the latest verdict instead of the digest's; `EVL-P1/mu-2` the signature check
    skipped; `EVL-P1/mu-3` the suite version comparison skipped
  - *Unit*: the deploy script refuses a digest without a verdict
  - *Integration*: a dry-run deploy job against a staging environment with forged, stale and valid verdicts
  - *Golden*: n/a
  - *Formal*: n/a

### EVL-P2 · Replay determinism of the deterministic tiers

- **Kind**: process (scenario runner, `001`'s turn graph, recorded outputs)
- **Re-read (2026-12-03)**: the statement is unchanged: a T0 or T1 scenario run twice gives byte-identical logs. The reference harness that the three curated mutants patch (`tests/golden/reference_tutor.py`) is re-made with the moves of the Socratic tutor (`Scaffold`, `Explain`, ...), so the three patches were re-made with the code (2026-12-05, T103) and are killed.
- **Enforced by**: injected clock and id generator; recorded model and recognition outputs; disjoint state keys for the
  turn graph's parallel nodes
- **P**: running a T0 or T1 scenario twice with the same scenario version, build and recordings yields byte-identical event
  logs.
- **CTI**: the parallel nodes `guard_in` and `understand` write the same state key and the join keeps the last writer. One
  run satisfies P trivially; on a second run the completion order differs and the stored classification differs, violating
  P.
- **S**: **S1** every source of nondeterminism is injected: clock, UUID generator, model and recognition outputs (from
  recordings keyed by request hash), crash points; **S2** parallel nodes write disjoint state keys, and the join is
  order-independent; **S3** iteration orders over sets are sorted before they reach an event.
- **J**: P ∧ S1 ∧ S2 ∧ S3
- **Proof**:
  - *Init (O1)*: the same inputs.
  - *Consecution (O2)*: each step of the runner is a function of the scenario, the build, the recordings and the injected
    sources (S1); the only concurrency is the parallel pair, whose writes commute (S2); events serialize sorted
    collections (S3); so each step produces the same event in both runs, by induction on the steps.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: n/a.
- **Evidence**:
  - *Property*: `EVL-P2/pt-init`; `EVL-P2/pt-step` (random scenario steps with shuffled completion orders of the parallel
    nodes); `EVL-P2/pt-trace` (every T0 and T1 scenario run twice with different thread scheduling; logs compared)
  - *Mutants*: `EVL-P2/mu-1` a shared state key for the parallel nodes; `EVL-P2/mu-2` the real clock used in one node;
    `EVL-P2/mu-3` a set serialized without sorting *(re-made 2026-12-05, T103; as built: the three patch the reference harness `tests/golden/reference_tutor.py`,
    a transcription of `001`'s data model at the level of the session events whose parallel nodes finish in a seed-dependent order,
    because `001`'s turn graph is not wired yet; the same evidence runs against `001`'s adapter through `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS`)*
  - *Unit*: the recording store returns the same output for the same request hash
  - *Integration*: the full T1 suite run twice in CI with different worker counts; identical logs
  - *Golden*: all T0 and T1 scenarios
  - *Formal*: n/a
