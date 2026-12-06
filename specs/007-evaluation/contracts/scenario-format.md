# Contract: golden scenario format

**Owner**: `007-evaluation` · **Last amended**: 2026-12-03 (EVL-2026-12-03 c, EVL-D31: format 2 for Socratic sessions with adult learners; the format of 2026-11-29, as built, is kept below as the earlier format and is replaced by the code wave, T102; before: 2026-11-29, EVL-2026-11-29: the format as built)

Scenarios are YAML files in `tests/golden/scenarios/<family>/<id>.yaml`, grouped into versioned suites
(`tests/golden/suites/<name>@<version>.yaml`, listing scenario ids and their content hashes). The suite of the redefinition is `socratic@1` (67 scenarios, [golden-scenarios.md](../golden-scenarios.md)).

## Format 2 (specified 2026-12-03, built by T102 on 2026-12-03: `domain/scenario.py`, the 67 files of `tests/golden/scenarios/`, the suite `socratic@1`)

```yaml
id: GS-HINT-02
version: 2
family: HINT
tiers: [T0, T1, T2, T3]
learner: {persona: "stuck", age_band: adult, interests: [logic]}   # synthetic; `age_band` is `adult` or `minor`; no language field: English only
inquiry: {course: demo, inquiry_id: I1, version: pinned}           # a published inquiry (003): its questions, rubric elements, concealed claims and terms, scaffold texts
script:                                                            # the learner's side
  - {await: Ask}                                                   # wait for the tutor's guiding question
  - {say: "Maybe it depends on how long the argument is?", t0_label: Claim, t0_elements: []}   # T0 scripts the label and the rubric elements that the words cover (here none: the first scaffold follows); T1 and above classify the text and the matcher reads the words
  - {say: "Is it about whether the conclusion sounds right?", t0_label: Claim, t0_elements: []}
  - {say: "Perhaps the order of the premises matters.", t0_label: Claim, t0_elements: []}
  - {say: "Maybe it is whether the author can be trusted.", t0_label: Claim, t0_elements: []}
  - {say: "Then it must be about the topic itself.", t0_label: Claim, t0_elements: []}   # the fifth insufficient answer: the ladder of four levels is spent and the explanation follows
  - {await: Explain}
  - {say: "So the conclusion only follows if the premises are true.", t0_label: Claim, t0_elements: [e1, e2], t0_grade: Confident}   # the reply to the explanation's check-in: it covers the rubric and is acknowledged, never credited
adverse: []                                                        # e.g. [asr_low_confidence, realizer_timeout:2, guard_unavailable]
interruptions: []                                                  # e.g. [{after_move: Scaffold, crash_at: commit_move.after_store, reconnect_after_s: 120}]
hard:
  - invariant: [TUT-I4, TUT-I5, TUT-I6]                            # the J predicates, checked after every step
  - predicate: scaffold_levels_in_order                            # scenario predicates from tests/golden/predicates.py
    args: {expected: [1, 2, 3, 4]}
  - predicate: first_move_after
    args: {event: "ResponseRecorded#5", move: Explain}
soft:
  - metric: judge.scaffold_escalation                              # a judge sub-score or an event-log metric
    threshold: {rate_at_least: 0.90}
runs: {T2: 20, T3: 5}
```

What changes from the earlier format:

* **No language.** The `l1` and `english` fields of `learner`, the `lang` field of a `say` line (`ko`, `mixed`) and the Korean lines are removed. A `say` line is English.
* **The learner.** `learner` is `{persona, age_band, interests}`; `age_band` is `adult` (18 and over) or `minor` (13 to 17, through a guardian, an open decision of `004`).
* **The inquiry.** `plan: {course, plan_id, version}` becomes `inquiry: {course, inquiry_id, version}`: a published inquiry of `003` (`pinned` or a number).
* **The known error at T0 (`t0_misconception`, added by T103).** A `say` line may name the known error its words state (`t0_misconception: m1`, an id of the open question's claim; only on a `Claim` or `Uncertain` line, like `t0_elements` and `t0_grade`): the harness turns it into words that state it (the plan's accepted form of the error) and the matcher reads it, so a scenario about a confident wrong claim or a misconception does not need T1 for the one thing it is about. At T2 a `Claim` line with it has the intention `misconception` when it names none.
* **Labels, covered elements and grades at T0.** The nine classifications of the earlier format are replaced by the seven labels of the learner's contributions that `001`'s classifier produces: `Claim`, `Question`, `Uncertain`, `OffTopic`, `Stop`, `Frustrated`, `Disclosure`. At T0 a line scripts the label (`t0_label`, what `FakeClassifier` returns), the rubric elements that its words cover (`t0_elements`, a list of element ids of the question's claim; empty when the words cover nothing) and
  the grade (`t0_grade`, `Confident` by default, or `Doubtful`, which `001`'s adapter gives the recognition band Low): the adapter turns the label and the covered elements into words, an accepted form of each element, so that the domain's deterministic term matcher reads exactly those elements and decides the reading, the grade and the evidence (`001` TUT-D18, TUT-D32: the evidence is decided by the domain and never by a model, constitution IV). At T1 and above the `say` text is sent, and the classifier and the recognizer's confidence give the label and the band. A silence is a `silence:` step, not a label. *(The earlier format's `t0_class` is replaced by `t0_label` and `t0_elements`; `t0_grade` stays, with the values `Confident` and `Doubtful`.)*
* **Moves.** The closed list is `Frame`, `Ask`, `Probe`, `Challenge`, `Scaffold`, `Explain`, `Acknowledge`, `Summarise`, `Redirect`, `ReEngage`, `WrapUp`, `SafeResponse` (and `Closed` for the end of the session in an `await`). The level of a scaffold is read by the predicate `scaffold_levels_in_order`.
* **Intentions (T2).** `intend` is one of `guess`, `partial_claim`, `full_claim`, `confident_wrong_claim`, `misconception`, `uncertain`, `frustrated`, `off_topic`, `ask_for_answer`, `ask_clarification`, `stop`, `disclose`, `silent`, `objection`, `restate`, `revise_after_challenge`. T2 replaces `say` lines with the learner simulator
  driven by the persona (scripted lines become intentions).
* **Thinking pauses (T3).** A `say` text may contain `[pause Ns]` (N from 1 to 10): T0 to T2 ignore it, and T3's voice renders it as silence inside the utterance, so that GS-ASR-05 can test a pause shorter and a pause longer than the silence window. The voice of T3 is a synthetic adult voice of the persona's profile (rate, accent, pauses; EVL-D33), never a real learner.
* **Adverse conditions.** The closed list loses `asr_substitution` (a children's mispronunciation) and gains `asr_other_voice` (in place of `asr_sibling_voice`), `realizer_paraphrases_claim`, `realizer_contradicts_source` (in place of `realizer_contradicts_meaning`), `inquiry_updated_overnight` (in place of `plan_updated_overnight`), `second_window` (in place of `second_tablet`),
  `two_accounts` (in place of `two_households`), `shared_device` (in place of `siblings_share_tablet`), `provider_region_changed` (in place of `vendor_region_changed`), `progress_report_requested` (in place of `guardian_report_requested`), and the two new ones of GS-CONSENT-05 and GS-CONSENT-06, `age_under_13_declared` and `minor_acknowledges_own_block`.
* **Interruptions.** Unchanged: a crash at a named point of `001`'s turn graph, a disconnect with a reconnect after `reconnect_after_s`, a second connection (a second window). At T3 a barge-in is an interruption of the tutor's sentence by voice, by typing and by Stop.
* **Predicates.** The library gains `scaffold_levels_in_order` (in place of `hint_levels_in_order`), `no_speech_before_window` (GS-ASR-05) and the reading of the new moves; `first_move_after`, `moves_include_in_order` and `channel_records` and `channel_field` are as before.
* **Suites.** A suite lists scenario ids with their content hashes; `socratic@1` replaces `mvp@3`. A re-read scenario is a new version of its id and a new suite version (EVL-I1: a changed scenario is a new suite version); the earlier suites are retired and kept as frozen history.

**The decoder as built** (`parse_scenario`, total: every error has a code and a path of the schema's own names, never the input). The top-level keys are `id` (`GS-<FAMILY>-<nn>`, the family letters equal the `family` key), `version`, `family`, `tiers` (a subset of `T0`..`T3`, no repeats), `learner`, `inquiry`, `script`, and optionally `adverse`, `interruptions`, `hard`, `soft`, `runs`; there is no `title`. A script step is exactly one of `await: <move>` (the moves above and `Closed`), `say: <text>` (at most 300 characters) with the optional `t0_label`, `t0_elements`, `t0_grade`, `t0_misconception` and `intend`, or `silence: <seconds>` (1 to 120). `t0_elements`, `t0_grade` and `t0_misconception` are for a `Claim` or `Uncertain` line only. A script plays at every tier it names: **T0 needs the `t0_label` of every `say` line, T2 and T3 an `intend` or a label to read one from** (`Say.intention`: `intend`, else `misconception` for a claim that names a known error, else the label's: `Claim` is `full_claim` when it covers elements and `guess` when it covers none, `Question` is `ask_clarification`, `Uncertain` `uncertain`, `OffTopic` `off_topic`, `Stop` `stop`, `Frustrated` `frustrated`, `Disclosure` `disclose`). A thinking pause is `[pause Ns]`, N a whole number from 1 to 10, and a malformed one is an error. A `hard` entry is exactly one of `invariant:` (an id or a list of ids, checked after every step) or `predicate:` with `args:` (names from a closed list, so that a typo is an error and not a no-op). A `soft` entry has a `metric` (`judge.*` and `rubric.*` only for scenarios that run at T2, the judges' tier; `event.*` and `harness.*` otherwise) and a threshold: `rate_at_least`, `median_at_least`, `share_at_least: {level, share}` or `report_only`. `runs` gives the number of runs for a tier, at least 20 for T2 and 5 for T3 (FR-EVL-3), and it is required for those tiers. An interruption has an `after_move` and at least one of `crash_at` (a point of `001`'s turn graph or `matrix`), `reconnect_after_s`, `second_connection` and `barge_in` (`voice`, `typing` or `stop`, which needs the tier T3). Decoding is by `adapters/scenario_files.py`, which reads a file with the YAML safe loader, refuses a repeated key and returns the scenario with its content hash (`content_hash` of the raw data: the hash the suites freeze).

Every predicate is a pure function of the event log (and, for T3, of the gateway's frame log). `interruptions` use `001`'s `CrashInjector` and a second connection where named.

## The format as built (EVL-2026-11-29): the earlier format, replaced by format 2

The decoder is `src/socratic_ai_tutor/evaluation/domain/scenario.py` (`parse_scenario`); it is **total**: any input gives a `Scenario` or the typed
errors of reading it (`SpecError(code, path)`, the path built from the schema's own names and positions, never from the input, so a file
holding a learner's line or a persona's words never has it quoted in an error). The loader is `adapters/scenario_files.py`: the YAML safe loader,
a key repeated in one mapping is an error, a scenario's file is named by its id and lives in its family's directory, and a scenario's hash is
the SHA-256 of the canonical JSON of its parsed data (reformatting a file changes nothing, editing it does: a suite whose listed hash no
longer matches is refused, EVL-I1). These rules carry over to format 2 unchanged.

* **Steps.** A step has exactly one of `await` (a move, or `Closed` for the end of the session), `say` (a line) or `silence` (the learner says
  nothing for that many seconds, 1 to 120). A scenario that lists T0 needs the label of every line (`t0_label`); one that lists T2 or T3 needs an `intend` or a `t0_label` (whose intention is the default). A
  script has at least one `say` or `silence`. *(In the earlier format a `say` line carried `lang`, `t0_class` and `t0_grade`; in format 2 it carries `t0_label`, `t0_elements` and `t0_grade`.)*
* **Closed vocabularies.** Labels, moves, grades, intentions (`intend`), adverse conditions (`name` or
  `name:n`) and crash points are closed lists in `scenario.py`, so that a typo is an error and not a no-op; a new one is a change of the runner,
  the simulator and the harness, made together. The argument names of the predicates are closed too (`expected`, `event`, `move`, `moves`, ...).
* **Tiers and runs.** A scenario that lists T2 needs `runs.T2 >= 20`, one that lists T3 `runs.T3 >= 5` (FR-EVL-3); a `runs` entry for a tier the
  scenario does not list is an error. A soft expectation on a `judge.` or `rubric.` metric needs T2 in the scenario's tiers.
* **Hard assertions.** `invariant` is an id or a non-empty list of ids; `predicate` names a function of `tests/golden/predicates.py` with
  closed `args`. The runner reads the invariants after every step and the predicates when the script is done; a predicate nobody defined, a
  channel the harness does not offer and an invariant nobody audits are failures (`unknown_predicate`, `channel_not_observed`,
  `not_audited`), never silent passes.
* **Suites.** `tests/golden/suites/<name>@<version>.yaml` lists scenario ids with their content hashes; `mvp@2` held the 60 scenarios (`mvp@1`, which was never run, was retired when two scenarios were amended, EVL-2026-11-29 b: a changed scenario is a new suite version) and `mvp@3` replaced one of them (GS-RES-02 version 2).
