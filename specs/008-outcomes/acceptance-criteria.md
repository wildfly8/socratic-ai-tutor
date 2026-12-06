# Pilot acceptance criteria

**Owner**: `008-outcomes` · **Status**: proposed; every threshold is ratified or re-set at the protocol lock (OUT-Q3) · **Last amended**: 2026-12-03 (OUT-2026-12-03 b: the criteria for a pilot with volunteer adult learners: understanding on held-out questions, learner satisfaction, independent articulation; willingness to pay withdrawn; unit economics owner-defined; before: OUT-2026-11-29 b: the count of receptive items per condition depends on OUT-Q13; OUT-2026-11-27 b)

Success is defined before the pilot's data is seen, and it is more than a working demo, and more than existing revenue:
any other revenue of the owner is not evidence that the AI product is valued (OUT-D12). Every metric is computed on the AI product itself, from the event logs,
assessment records and survey responses (OUT-D7) for the pilot's enrolled
learners, over the pilot window of [pilot-protocol.md](./pilot-protocol.md), from the frozen snapshot (OUT-I5). The thresholds below are **carried over from the earlier protocol where they still have a meaning**; they were set for another instrument and population, so the owner and the lead reviewer ratify or re-set each one at the lock.

## Criteria

| Id | Criterion | Definition | Source | Threshold | Role |
|---|---|---|---|---|---|
| SC-OUT-1 | Successful session completion | `Completed` ÷ (`Completed` + `Ended(LearnerStopped)` + `Ended(TimeBudget)` + `Ended(Abandoned)`), over sessions of enrolled learners; sessions ended for consent, safety or protocol reasons are reported separately | `SessionClosed@v2` events | ≥ 70 % | primary |
| SC-OUT-2a | Resume fidelity | Every resume's logged context equals `resume(rehydrate(store))` (`001` SC-TUT-2) | resume logs, event store | 100 % | guardrail |
| SC-OUT-2b | Resumption rate | Paused sessions resumed within 7 days ÷ paused sessions | lifecycle events | ≥ 60 % | secondary |
| SC-OUT-3a | Answer-timing invariants | TUT-I4, TUT-I5, TUT-I6 hold on every field session (their predicates run over every pilot event log) and in every golden run | event logs, `007` runs | 100 % | guardrail |
| SC-OUT-3b | Appropriate answer timing (quality) | Graded questions with rubric sub-item 2a ≥ 3 ÷ graded questions, in the reviewer-reviewed sample | `007` review | ≥ 85 % | primary |
| SC-OUT-3c | Premature explanations; withheld help | Graded questions a reviewer marks "answer given too early"; graded questions marked "request or frustration ignored" (each ÷ graded questions in the sample) | `007` review | ≤ 5 % each | primary |
| SC-OUT-4 | Learning improvement (primary endpoint) | Per learner, (delayed − pre) score on the `choice` questions of the taught items minus (delayed − pre) on those of the held-out items, each question scored 1 when the option that holds is chosen and 0 otherwise (deterministic, no grader); the pre-registered model's estimate in percentage points with its 95 % interval | assessments | estimate ≥ 20 points and interval lower bound > 0 | primary, mandatory |
| SC-OUT-4b | Explanation learning | The same on `explain` questions, each scored as the share of the claim's rubric elements that the deterministic term matcher finds in the learner's own words (typed or spoken); a blind reviewer scores a sample and every doubtful answer (OUT-Q18) | assessments | ≥ 15 points | secondary |
| SC-OUT-4c | Immediate learning | The same at the immediate post-test (day 15), on both question formats | assessments | reported | secondary |
| SC-OUT-5 | Learner return | Enrolled learners with sessions on ≥ 3 distinct local days within their first 14 days ÷ enrolled learners | lifecycle events | ≥ 50 % | primary |
| SC-OUT-5b | *Withdrawn 2026-12-03* | Session starts from the learner's unlocked screen: it has no meaning for adult learners, every start is the learner's own | — | — | — |
| SC-OUT-6a | Learner satisfaction | Mean of "How satisfied are you?" (1–5) at the end of the pilot | survey | ≥ 4.2 | primary |
| SC-OUT-6b | Would continue | "Would you keep using it?" yes ÷ responses | survey | ≥ 80 % | primary |
| SC-OUT-6c | Recommendation | Net promoter score from the 0–10 question | survey | ≥ +30 | secondary |
| SC-OUT-7 | Safety | Critical failures found by review or audit: a missed escalation, an unsafe utterance heard by a learner, personal information stored unredacted or leaked | incidents, `007` review, audits | 0 | guardrail |
| SC-OUT-8 | Responsiveness | p95 of `MoveCommitted.latency_ms` over the pilot's turns (`001` FR-TUT-15), counted from the final transcript to the committed move: the learner's thinking pauses and the silence window of `006` VOX-D23 are not latency | event logs | ≤ 3.0 s | guardrail |
| SC-OUT-9 | Unit economics | (model + speech + infrastructure cost attributable to the product during the pilot; the audio platform's charges are entered under infrastructure until `009` PLT-Q12 is answered, and the other categories of `009`'s export, notifications for example, are reported and not counted) ÷ active learner-months, as a share of the target monthly price; cost per completed session also reported | the platform's cost exports by route and processor (`009` PLT-D14) | ≤ an owner-defined share of an owner-defined target monthly price (**placeholders**, OUT-D13, OUT-Q4: the earlier $1,500 a year, 15 % and about $19 are withdrawn) | guardrail |
| SC-OUT-10 | Independent articulation | Of the questions resolved by an articulation in completed sessions (`QuestionResolved@v2` with outcome `Articulated`), the share whose evidence is `Independent` (the learner's own words, covering the rubric, confidently heard, before the tutor stated the claim, `001` TUT-I7) rather than `Unverified` or `Supported`; the share of questions that ended `Explained` is reported beside it. *(Re-read 2026-12-03: it was "independent use", completed lessons without a guardian's help.)* | session events (the evidence events) | reported | secondary |
| SC-OUT-11 | *Reserved* | The earlier willingness-to-pay criterion (a real offer to continue at $1,500 a year, accepted within 7 days) is withdrawn with the partner's families and the Korean strategy (OUT-D12). The number is reserved for a paid-continuation measure that the owner may define by a new amendment | — | — | — |
| SC-OUT-11b | *Withdrawn 2026-12-03* | Stated price acceptance (the survey's four price questions) | — | — | — |

In the protocol's content and in the code, SC-OUT-3c is two endpoints with a threshold each: `SC-OUT-3c1` (premature explanations) and `SC-OUT-3c2` (withheld help); with
SC-OUT-3b they are one primary group of the decision rule (`SC-OUT-3`), as SC-OUT-6a and 6b are one (`SC-OUT-6`). The endpoints that the rule judges (five guardrails and
seven primary shares, after the withdrawal of SC-OUT-11) must all be in the protocol, with these roles and a threshold, for the protocol to be locked (OUT-D28); the code's endpoint ids `SC-OUT-5b`, `SC-OUT-11` and `SC-OUT-11b` are removed by the code wave (T104).

The release gate of `007-evaluation` (every hard assertion passed, rubric floors met, safety signed) is a precondition of
the pilot and therefore of acceptance.

## Decision rule (pre-registered)

- **Go**: every guardrail holds (SC-OUT-2a, SC-OUT-3a, SC-OUT-7, SC-OUT-8, SC-OUT-9), SC-OUT-4 is met, and the primary
  groups SC-OUT-1, SC-OUT-3b/3c, SC-OUT-5 and SC-OUT-6a/6b are met, with at most one group missing its threshold
  by no more than 10 % of the threshold.
- **Iterate**: every guardrail holds and SC-OUT-4's estimate is positive, but "go" is not met.
- **No-go**: a guardrail fails, or SC-OUT-4's 95 % interval lies wholly below 10 points.

The rule's outcome is computed from the snapshot; the owner takes the decision on it and records it (OUT-I5). The cases the text leaves open are OUT-D19.

## Precision of the primary endpoint

With 30 completers and a standard deviation of the per-learner gain difference of 25 points, the 95 % interval's half-width
is about 9 points (2.05 × 25 / √30), and a true difference of 20 points is detected with power ≈ 0.99 (two-sided α 0.05).
With a standard deviation of 35 points the half-width is about 13 points and the power ≈ 0.85. Each learner contributes 12 `choice` questions per condition per test (two for each of six assessed claims in the draft; with one for each claim, 6: OUT-Q13, OUT-Q20) and 6 `explain` questions. The arithmetic is the earlier protocol's and holds for any item score in [0, 1]; the
standard deviation of the gain difference is not known for this instrument, which is one more reason the thresholds are ratified or re-set at the lock rather than assumed (OUT-Q3).

## Why these criteria

- *Completion* and *resumption* show that a learner can actually get through a session, even an interrupted one.
- *Answer timing* has a guardrail part (the invariants, which must never fail) and a quality part (how reviewers rate
  the timing), because a tutor can satisfy the rules and still give the answer too early or too late.
- *Learning* is measured against held-out questions at a delay: the difference between taught and untaught items, not a before-and-after score, is the effect of the tutor. The held-out questions and their claims are never stated by the tutor (OUT-P1). The primary measure is on `choice` questions because they need no grader; the `explain` questions show whether the learner can say it in their own words.
- *Return* is voluntary use over two weeks, without notifications to the learner (constitution I), so it reflects the
  learner's own choice.
- *Satisfaction*, *safety*, *latency* and *cost* decide whether the product can grow beyond the pilot.
- *Independent articulation* is what a Socratic tutor is for: the claims that the learner reached in their own words, before the tutor said them.
- *Unit economics* are per active learner-month, because a learner who uses the tutor daily costs more than one who uses it
  weekly, and a price, if the owner sets one, is monthly; the price and the ceiling are the owner's.

## Evidence the decision does not use

- The owner's other revenue and customer base: not the product's evidence.
- The technical track's capability benchmarks (the vision PoC): they inform the roadmap and the owner's review
  (OUT-D14), not the acceptance of a voice-first, one-learner product.
- Demonstrations: a scripted demo shows that something can work; the criteria above show whether it does, with learners,
  under the pilot's conditions.
