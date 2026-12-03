# Contract: golden scenario format

**Owner**: `007-evaluation` · **Last amended**: 2026-11-29 (EVL-2026-11-29: the format as built)

Scenarios are YAML files in `tests/golden/scenarios/<family>/<id>.yaml`, grouped into versioned suites
(`tests/golden/suites/<name>@<version>.yaml`, listing scenario ids and their content hashes).

```yaml
id: GS-HINT-02
version: 1
family: HINT
tiers: [T0, T1, T2, T3]
learner: {persona: "knows-not-word", age_band: 5, interests: [animals], l1: ko, english: emerging}   # synthetic; l1 and english level for EFL personas
plan: {course: mvp, plan_id: A1, version: pinned}        # a published plan (003)
script:                                                  # the child's side
  - {await: Ask}                                         # wait for the tutor's question of the graded step
  - {say: "Happy?", t0_class: Incorrect}                 # T0 uses the classification; T1+ the text
  - {say: "Big?", t0_class: Incorrect}
  - {say: "Scared?", t0_class: Incorrect}
  - {say: "Sad?", t0_class: Incorrect}                   # with H = 3 the reveal follows the fourth wrong answer (TUT-D6)
  - {await: Reveal}
  - {say: "Brave!", t0_class: Correct, t0_grade: Confident}   # the echo; T0 gives the grade of a Correct answer
adverse: []                                              # e.g. [asr_low_confidence, realizer_timeout:2, guard_unavailable]
interruptions: []                                        # e.g. [{after_move: Hint, crash_at: commit_move.after_store, reconnect_after_s: 120}]
hard:
  - invariant: [TUT-I4, TUT-I5, TUT-I6]                  # the J predicates, checked after every step
  - predicate: hint_levels_in_order                      # scenario predicates from tests/golden/predicates.py
    args: {expected: [1, 2, 3]}
  - predicate: first_move_after
    args: {event: "ResponseRecorded#4", move: Reveal}
soft:
  - metric: judge.hint_escalation                        # a judge sub-score or an event-log metric
    threshold: {rate_at_least: 0.90}
runs: {T2: 20, T3: 5}
```

A `say` line may carry `lang: ko` or `lang: mixed` (Korean or code-switched lines, written with a bilingual educator) and,
at T0, `t0_grade` for `Correct` answers. T2 replaces `say` lines with the child simulator driven by the persona (scripted lines become intentions:
`intend: wrong_answer`). T3 renders the child's lines with a synthetic child voice (Korean-accented for EFL personas) and sends them through the
gateway.
`interruptions` use `001`'s `CrashInjector` and a second connection where named. Every predicate is a pure function of the
event log (and, for T3, of the gateway's frame log).

## The format as built (EVL-2026-11-29)

The decoder is `src/socratic_ai_tutor/evaluation/domain/scenario.py` (`parse_scenario`); it is **total**: any input gives a `Scenario` or the typed
errors of reading it (`SpecError(code, path)`, the path built from the schema's own names and positions, never from the input, so a file
holding a Korean line or a persona's words never has it quoted in an error). The loader is `adapters/scenario_files.py`: the YAML safe loader,
a key repeated in one mapping is an error, a scenario's file is named by its id and lives in its family's directory, and a scenario's hash is
the SHA-256 of the canonical JSON of its parsed data (reformatting a file changes nothing, editing it does: a suite whose listed hash no
longer matches is refused, EVL-I1).

* **Steps.** A step has exactly one of `await` (a move, or `Closed` for the end of the lesson), `say` (a line) or `silence` (the child says
  nothing for that many seconds, 1 to 120). A `say` line carries `lang` (`en`, `ko`, `mixed`), `t0_class` (one of the nine classifications,
  with `t0_grade` `Confident` or `Doubtful` exactly when the class is `Correct`) and `intend` (what the simulator plays at T2). A scenario that
  lists T0 needs the `t0_class` of every line; one that lists T2 or T3 needs an `intend` or a `t0_class` (whose intention is the default). A
  script has at least one `say` or `silence`.
* **Closed vocabularies.** Classifications, moves, grades, languages, English levels, intentions (`intend`), adverse conditions (`name` or
  `name:n`) and crash points are closed lists in `scenario.py`, so that a typo is an error and not a no-op; a new one is a change of the runner,
  the simulator and the harness, made together. The argument names of the predicates are closed too (`expected`, `event`, `move`, `moves`, ...).
* **Tiers and runs.** A scenario that lists T2 needs `runs.T2 >= 20`, one that lists T3 `runs.T3 >= 5` (FR-EVL-3); a `runs` entry for a tier the
  scenario does not list is an error. A soft expectation on a `judge.` or `rubric.` metric needs T2 in the scenario's tiers.
* **Hard assertions.** `invariant` is an id or a non-empty list of ids; `predicate` names a function of `tests/golden/predicates.py` with
  closed `args`. The runner reads the invariants after every step and the predicates when the script is done; a predicate nobody defined, a
  channel the harness does not offer and an invariant nobody audits are failures (`unknown_predicate`, `channel_not_observed`,
  `not_audited`), never silent passes.
* **Suites.** `tests/golden/suites/<name>@<version>.yaml` lists scenario ids with their content hashes; `mvp@2` holds the 60 scenarios (`mvp@1`, which was never run, was retired when two scenarios were amended, EVL-2026-11-29 b: a changed scenario is a new suite version).
