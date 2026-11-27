# Context: Outcomes and MVP acceptance (layer 3)

**Spec**: `specs/008-outcomes` · **Code**: OUT · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-11-27 (OUT-2026-11-27: context created for the January 2027 MVP proposal)

## 1. Boundary

- **Purpose**: Answer the third evaluation question: *does the child actually learn, remember and come back, and are
  parents satisfied?* — in a pre-registered pilot — and decide whether the MVP is accepted. Success means more than a
  working demo: lessons completed, appropriate hint-versus-answer behaviour, learning measured against held-out words,
  children returning, parents satisfied, safely and at a sustainable cost.
- **In scope**: the pilot protocol and its lock; enrollment (research consent, the child's assent, the counterbalanced
  word assignment); assessments (pre, immediate post, delayed post) in a feedback-free assessment mode; parent surveys and
  interviews; the outcome metrics; the frozen data snapshot and the acceptance decision; the vision-gate experiment design
  (after the MVP); the held-out query that `001` uses.
- **Out of scope**: lessons → `001-tutoring`; golden scenarios, rubric and educator review → `007-evaluation` (their results
  are inputs here); progress → `002-learner-progress` (learning is measured by assessment, not inferred from progress).
- **Owns**: code `src/arkacademy/outcomes/{domain,application,adapters}`; the analysis pipeline `analysis/` (pinned);
  data: schema `outcomes` (protocols, enrollments, assessments, surveys, exposure index, snapshots, decisions);
  assessment and survey screens in `web/`; supporting files [acceptance-criteria.md](./acceptance-criteria.md),
  [pilot-protocol.md](./pilot-protocol.md), [invariants.md](./invariants.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Protocol | The pre-registered plan of the pilot: endpoints, thresholds, analysis, randomization list, schedule; locked before the first enrollment |
| Enrollment | A child in the pilot: research consent, assent, sequence number, word assignment, schedule |
| Taught set T, held-out set U | The child's six taught words and six held-out words: word sets A and B of `003`, counterbalanced |
| Assessment | A feedback-free session of probes: *receptive* (point to the picture among four), *expressive* (say the word from its description) |
| Exposure | A lesson whose plan contains the word; the delayed test needs 7 days without exposure |
| Delay window | From the end of the teaching window to the delayed post-test; no lesson exposes an assessed word |
| Endpoint | A pre-registered metric with its threshold; the primary endpoint is the learning gain difference |
| Snapshot | An immutable, content-addressed export of the pilot's data from which the decision is computed |
| Vision gate | The experiment and criteria that would admit camera input after the MVP |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Downstream, conformist to the session events (metrics, exposure index); supplier of the held-out query | `001` contracts/session-events.md; `outcomes.contracts.HeldOut` |
| `003-curriculum` | Customer: the assessed word sets and the assessment pictures | `curriculum.contracts.AssessmentAssets` |
| `004-family` | Customer of the `research` scope and the deletion event | `family.contracts.ChildGate`, `family.deletion` |
| `007-evaluation` | Customer of release verdicts, rubric scores and educator review results | `evaluation.contracts.RunReport` |
| `009-platform` | Customer of the database, deploy, cost exports | `platform.db` |

## 3. Current model (as of 2026-11-27)

Proposed; nothing is built.

### User scenarios and acceptance

1. **The protocol is locked before anyone enrolls (P1).** Endpoints, thresholds, analysis and randomization list are
   frozen; changes after the lock are recorded amendments that cannot alter the primary decision. `OUT-I1`.
2. **A family enrolls (P1).** The guardian grants the research scope; the child gives assent in a short, scripted way and
   can stop at any time; the child's taught and held-out sets come from the locked list. `OUT-I3`.
3. **Assessments measure without teaching (P1).** Pre-test, immediate post-test and delayed post-test give no feedback and
   no hints; the delayed test of a word waits 7 days after its last exposure. `OUT-I2`, `OUT-I4`.
4. **Held-out words stay unexposed (P1).** No lesson of an enrolled child includes or says a held-out word before the
   delayed test, nor a taught word during the delay window. `OUT-P1`; GS-LEAK-03.
5. **The decision is reproducible (P1).** After the delayed tests, the data is frozen in a snapshot; the pinned analysis
   computes the endpoints; the decision rule of [acceptance-criteria.md](./acceptance-criteria.md) gives go, iterate or
   no-go; the owner decides on it. `OUT-I5`.
6. **The vision gate (P3, after the MVP).** The experiment of OUT-D6 decides whether camera input enters the product.

### Requirements

- **FR-OUT-1**: the protocol ([pilot-protocol.md](./pilot-protocol.md)) is locked before the first enrollment (OUT-I1).
- **FR-OUT-2**: eligibility: age 4½ to 6, comfortable in English, a guardian with verifiable consent and the `research`
  scope, the child's assent; children with speech or language differences are welcome and reported as a separate stratum.
- **FR-OUT-3**: assignment from the locked, block-randomized list (blocks of four, two A-taught and two B-taught).
- **FR-OUT-4**: assessment mode: a separate scripted module; receptive items (two four-picture sets per word, assessment
  pictures only, CUR-D6) and expressive items (the word's description, the child says the word); no feedback, no hints,
  the same neutral acknowledgement whatever the answer; the guardian is asked not to help.
- **FR-OUT-5**: schedule: pre-test on day 0; teaching window days 1–14; immediate post-test day 15; delay window days
  15–21 (set C lessons only); delayed post-test from day 22 and at least 7 days after each word's last exposure.
- **FR-OUT-6**: parent surveys after week 1 and at the end (satisfaction 1–5, would-continue, recommendation 0–10, open
  questions); ten interviews.
- **FR-OUT-7**: the metrics of [acceptance-criteria.md](./acceptance-criteria.md), computed only from the event logs,
  assessment records and survey responses.
- **FR-OUT-8**: the snapshot and the pinned analysis produce the decision (OUT-I5).
- **FR-OUT-9**: safety monitoring during the pilot: a critical safety failure pauses the pilot until the owner decides
  (constitution I); no interim analysis of the learning endpoint.
- **FR-OUT-10**: the vision-gate experiment (OUT-D6) runs only after MVP acceptance and only under a new spec amendment and
  consent scope.

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `PilotProtocol` | OUT-I1 | After the lock, endpoints, thresholds, analysis, list and schedule rules never change; enrollment needs the lock |
| `AssessmentSession` | OUT-I2 | Assessment gives no feedback or hints, keeps the locked order and covers every item |
| `Enrollment` | OUT-I3 | The word assignment is the locked list's entry for a never-reused sequence number, and never changes |
| `AssessmentSession` | OUT-I4 | A delayed item is given only 7 days after the word's last exposure |
| `AcceptanceDecision` | OUT-I5 | The decision is a reproducible function of the locked protocol and a frozen snapshot, and never changes |
| Enrollment, assembler, concealment | OUT-P1 | No enrolled child meets a held-out word in a lesson before the delayed test, or a taught word in the delay window |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| OUT-D1 | Within-subject design: each child is taught six words and tested on twelve; sets A and B counterbalanced across children | Each child is their own control, so test familiarity, maturation and home exposure cancel; a separate control group would need many more families |
| OUT-D2 | Assessment in a separate, scripted, feedback-free mode, with assessment-only pictures | A test that teaches, or that reuses lesson pictures, measures the wrong thing |
| OUT-D3 | 40 enrolled children (target ≥ 30 completers), US, ages 4½–6 | Enough precision for the primary endpoint (power note in [acceptance-criteria.md](./acceptance-criteria.md)) within a January pilot |
| OUT-D4 | Primary endpoint: the delayed receptive gain on taught words minus the gain on held-out words; pre-registered mixed-effects analysis | Retention, not just immediate recall, is learning; the difference-in-differences removes test-retest effects |
| OUT-D5 | The pre-registered decision rule of [acceptance-criteria.md](./acceptance-criteria.md): go, iterate, no-go; the owner decides on it | Success defined before the data is seen |
| OUT-D6 | Vision gate (after the MVP): a within-subject crossover on concrete-noun lessons (voice only versus voice with "show me" camera activities), N ≥ 24, a separate camera consent scope, no images stored; admitted only if the learning gain improves by ≥ 10 points with the 95 % interval above 0, completion is no more than 5 points lower, there is no privacy incident, latency p95 stays ≤ 3.0 s, and at least 70 % of invited guardians opt in | Vision earns its place by measured value; until then it stays out (constitution VII) |
| OUT-D7 | Metrics come only from event logs, assessment records and survey responses, never from telemetry | One auditable source (constitution VIII) |
| OUT-D8 | Ethics: informed guardian consent, the child's assent and the right to stop at any time; an ethics review before any publication of results (OUT-Q2) | Research with young children |

Technical decisions OUT-D9 to OUT-D10 are in [plan.md](./plan.md).

### Success criteria and measurements

The MVP acceptance criteria are SC-OUT-1 to SC-OUT-10, defined in full (metric, data source, window, threshold, role) in
[acceptance-criteria.md](./acceptance-criteria.md):

| Id | Criterion | Proposed threshold | Role |
|---|---|---|---|
| SC-OUT-1 | Lesson completion | ≥ 70 % | primary |
| SC-OUT-2 | Resumption: fidelity / rate | 100 % / ≥ 60 % | guardrail / secondary |
| SC-OUT-3 | Hint-versus-answer behaviour: invariants / rubric 2a / premature and withheld reveals | 100 % / ≥ 85 % at ≥ 3 / ≤ 5 % each | guardrail / primary |
| SC-OUT-4 | Learning improvement: delayed receptive gain difference (taught − held-out) | ≥ 20 points, 95 % interval > 0 | primary, mandatory |
| SC-OUT-5 | Student return: lessons on ≥ 3 distinct days in the first 14 | ≥ 50 % of children | primary |
| SC-OUT-6 | Parent satisfaction: mean satisfaction / would continue / recommendation | ≥ 4.2 of 5 / ≥ 80 % / ≥ +30 | primary / primary / secondary |
| SC-OUT-7 | Safety: critical failures | 0 | guardrail |
| SC-OUT-8 | Turn latency p95 | ≤ 3.0 s | guardrail |
| SC-OUT-9 | Cost per completed lesson | ≤ the owner's target (OUT-Q4) | guardrail |
| SC-OUT-10 | Independent use | reported (≥ 80 % expected) | secondary |

## 4. Open questions and pending owner decisions

- **OUT-Q1**: recruitment channel and family incentives · owner · blocks enrollment.
- **OUT-Q2**: ethics review (needed before publishing results; advisable before the pilot) · owner · blocks publication.
- **OUT-Q3**: ratification of every "proposed" threshold at the protocol lock · owner and lead educator · blocks the lock.
- **OUT-Q4**: the cost target per completed lesson · owner · blocks SC-OUT-9.
- **OUT-Q5**: the pilot dates (proposed in [pilot-protocol.md](./pilot-protocol.md)) · owner · blocks scheduling.

## 5. History (newest first)

- **2026-11-27** · OUT-2026-11-27 context created · owner request (2026-11-27): "a measurable MVP acceptance criteria ...
  beyond a working demo: successful lesson completion, appropriate hint-versus-answer behavior, learning improvement,
  student return rate, parent satisfaction"; "include vision only if its incremental value is demonstrable" · boundary,
  model, invariants OUT-I1 to OUT-I5 and OUT-P1 with their proofs and evidence, decisions OUT-D1 to OUT-D10, the
  acceptance criteria and the draft pilot protocol · proposed (no code)
