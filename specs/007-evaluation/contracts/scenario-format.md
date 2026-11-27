# Contract: golden scenario format

**Owner**: `007-evaluation` · **Last amended**: 2026-11-27 (EVL-2026-11-27)

Scenarios are YAML files in `tests/golden/scenarios/<family>/<id>.yaml`, grouped into versioned suites
(`tests/golden/suites/<name>@<version>.yaml`, listing scenario ids and their content hashes).

```yaml
id: GS-HINT-02
version: 1
family: HINT
tiers: [T0, T1, T2, T3]
learner: {persona: "knows-not-word", age_band: 5, interests: [animals]}   # synthetic
plan: {course: mvp, plan_id: A1, version: pinned}        # a published plan (003)
script:                                                  # the child's side
  - {await: Ask}                                         # wait for the tutor's question of the graded step
  - {say: "Happy?", t0_class: Incorrect}                 # T0 uses the classification; T1+ the text
  - {say: "Big?", t0_class: Incorrect}
  - {say: "Scared?", t0_class: Incorrect}
  - {await: Reveal}
  - {say: "Brave!", t0_class: Correct}                   # the echo
adverse: []                                              # e.g. [asr_low_confidence, realizer_timeout:2, guard_unavailable]
interruptions: []                                        # e.g. [{after_move: Hint, crash_at: commit_move.after_store, reconnect_after_s: 120}]
hard:
  - invariant: [TUT-I4, TUT-I5, TUT-I6]                  # the J predicates, checked after every step
  - predicate: hint_levels_in_order                      # scenario predicates from tests/golden/predicates.py
    args: {expected: [1, 2, 3]}
  - predicate: first_move_after
    args: {event: "ResponseRecorded#3", move: Reveal}
soft:
  - metric: judge.hint_escalation                        # a judge sub-score or an event-log metric
    threshold: {rate_at_least: 0.90}
runs: {T2: 20, T3: 5}
```

T2 replaces `say` lines with the child simulator driven by the persona (scripted lines become intentions:
`intend: wrong_answer`). T3 renders the child's lines with a synthetic child voice and sends them through the gateway.
`interruptions` use `001`'s `CrashInjector` and a second connection where named. Every predicate is a pure function of the
event log (and, for T3, of the gateway's frame log).
