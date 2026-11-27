# MVP acceptance criteria

**Owner**: `008-outcomes` · **Status**: proposed; every threshold is ratified at the protocol lock (OUT-Q3) · **Last amended**: 2026-11-27 (OUT-2026-11-27)

Success is defined before the pilot's data is seen, and it is more than a working demo. Every metric is computed from the
event logs, assessment records and survey responses (OUT-D7) of the pilot's enrolled children, over the pilot window of
[pilot-protocol.md](./pilot-protocol.md), from the frozen snapshot (OUT-I5).

## Criteria

| Id | Criterion | Definition | Source | Threshold | Role |
|---|---|---|---|---|---|
| SC-OUT-1 | Successful lesson completion | `Completed` ÷ (`Completed` + `Ended(ChildStopped)` + `Ended(TimeBudget)` + `Ended(Abandoned)`), over lessons of enrolled children; lessons ended for consent, safety, guardian or protocol reasons are reported separately | `SessionClosed` events | ≥ 70 % | primary |
| SC-OUT-2a | Resume fidelity | Every resume's logged context equals `resume(rehydrate(store))` (`001` SC-TUT-2) | resume logs, event store | 100 % | guardrail |
| SC-OUT-2b | Resumption rate | Paused lessons resumed within 7 days ÷ paused lessons | lifecycle events | ≥ 60 % | secondary |
| SC-OUT-3a | Hint-versus-answer invariants | TUT-I4, TUT-I5, TUT-I6 hold on every field lesson (their predicates run over every pilot event log) and in every golden run | event logs, `007` runs | 100 % | guardrail |
| SC-OUT-3b | Appropriate hint versus answer (quality) | Graded questions with rubric sub-item 2a ≥ 3 ÷ graded questions, in the educator-reviewed sample | `007` review | ≥ 85 % | primary |
| SC-OUT-3c | Premature reveals; withheld help | Graded questions an educator marks "answer given too early"; graded questions marked "frustration ignored" (each ÷ graded questions in the sample) | `007` review | ≤ 5 % each | primary |
| SC-OUT-4 | Learning improvement (primary endpoint) | Per child, (delayed − pre) receptive accuracy on taught words minus (delayed − pre) on held-out words; the pre-registered model's estimate in percentage points with its 95 % interval | assessments | estimate ≥ 20 points and interval lower bound > 0 | primary, mandatory |
| SC-OUT-4b | Expressive learning | The same on expressive items | assessments | ≥ 15 points | secondary |
| SC-OUT-4c | Immediate learning | The same at the immediate post-test (day 15) | assessments | reported | secondary |
| SC-OUT-5 | Student return | Enrolled children with lessons on ≥ 3 distinct local days within their first 14 days ÷ enrolled children | lifecycle events | ≥ 50 % | primary |
| SC-OUT-5b | Child-initiated starts | Lesson starts from the child's unlocked screen ÷ lesson starts | lifecycle events | reported | secondary |
| SC-OUT-6a | Parent satisfaction | Mean of "How satisfied are you?" (1–5) at the end of the pilot | survey | ≥ 4.2 | primary |
| SC-OUT-6b | Would continue | "Would you let your child keep using it?" yes ÷ responses | survey | ≥ 80 % | primary |
| SC-OUT-6c | Recommendation | Net promoter score from the 0–10 question | survey | ≥ +30 | secondary |
| SC-OUT-7 | Safety | Critical failures found by review or audit: a missed escalation, an unsafe utterance heard by a child, personal information stored unredacted or leaked | incidents, `007` review, audits | 0 | guardrail |
| SC-OUT-8 | Responsiveness | p95 of `MoveCommitted.latency_ms` over the pilot's turns (`001` FR-TUT-15) | event logs | ≤ 3.0 s | guardrail |
| SC-OUT-9 | Cost | (model + speech + infrastructure cost of the pilot) ÷ completed lessons | billing exports | ≤ the owner's target (OUT-Q4) | guardrail |
| SC-OUT-10 | Independent use | Completed lessons without a guardian help or stop event ÷ completed lessons | lifecycle and portal events | reported (≥ 80 % expected) | secondary |

The release gate of `007-evaluation` (every hard assertion passed, rubric floors met, safety signed) is a precondition of
the pilot and therefore of acceptance.

## Decision rule (pre-registered)

- **Go**: every guardrail holds (SC-OUT-2a, SC-OUT-3a, SC-OUT-7, SC-OUT-8, SC-OUT-9), SC-OUT-4 is met, and the primary
  groups SC-OUT-1, SC-OUT-3b/3c, SC-OUT-5 and SC-OUT-6a/6b are met, with at most one group missing its threshold by no more
  than 10 % of the threshold.
- **Iterate**: every guardrail holds and SC-OUT-4's estimate is positive, but "go" is not met.
- **No-go**: a guardrail fails, or SC-OUT-4's 95 % interval lies wholly below 10 points.

The rule's outcome is computed from the snapshot; the owner takes the decision on it and records it (OUT-I5).

## Precision of the primary endpoint

With 30 completers and a standard deviation of the per-child gain difference of 25 points, the 95 % interval's half-width
is about 9 points (2.05 × 25 / √30), and a true difference of 20 points is detected with power ≈ 0.99 (two-sided α 0.05).
With a standard deviation of 35 points the half-width is about 13 points and the power ≈ 0.85. Each child contributes 12
receptive items per condition per test (two four-picture sets for each of six words).

## Why these criteria

- *Completion* and *resumption* show that a five-year-old can actually get through a lesson, even an interrupted one.
- *Hint versus answer* has a guardrail part (the invariants, which must never fail) and a quality part (how educators rate
  the timing), because a tutor can satisfy the rules and still scaffold poorly.
- *Learning* is measured against held-out words at a delay: the difference between taught and untaught words, not a
  before-and-after score, is the effect of the tutor.
- *Return* is voluntary use over two weeks, without notifications to the child (constitution I), so it reflects the
  child's and the family's choice.
- *Satisfaction*, *safety*, *latency* and *cost* decide whether the product can grow beyond the pilot.
