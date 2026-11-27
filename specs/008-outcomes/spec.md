# Context: Outcomes and MVP acceptance (layer 3)

**Spec**: `specs/008-outcomes` · **Code**: OUT · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-11-27 (OUT-2026-11-27 c: the owner's decisions: the target price, the paid offer, the pilot dates, the incentive)

## 1. Boundary

- **Purpose**: Answer the third evaluation question: *does the child actually learn, remember and come back, are parents
  satisfied, and will families pay?* — in a pre-registered pilot in Korea with Ark Academy's families — and decide whether
  the MVP is accepted. Success means more than a working demo: lessons completed, appropriate hint-versus-answer
  behaviour, learning measured against held-out words, children returning, parents satisfied and willing to pay, safely
  and at a cost the target price sustains. Ark Academy's existing revenue (about $100k a month) is the distribution
  channel, not evidence of the AI product's value: every criterion is measured on the AI product itself (OUT-D12).
- **In scope**: the pilot protocol and its lock; enrollment (research consent, the child's assent, the counterbalanced
  word assignment); assessments (pre, immediate post, delayed post) in a feedback-free assessment mode; parent surveys and
  interviews; the willingness-to-pay test and the unit-economics measure; the outcome metrics; the frozen data snapshot
  and the acceptance decision; the evidence package for the fundraising review (OUT-D14); the vision-gate experiment design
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
| Willingness to pay | Measured by behaviour: the share of completing families who accept Ark Academy's real offer to continue at the target price (OUT-D12); stated price ranges are secondary |
| Unit economics | The product's variable cost per active learner-month (models, speech, infrastructure) against the target monthly price (OUT-D13) |
| Class exposure | Teaching of an assessed word in the child's Ark Academy classes during the pilot; excluded by the choice of word sets (OUT-D11) |
| Evidence package | What the fundraising review receives: the capability report (technical track), the release verdict (reliability) and the acceptance metrics (value) (OUT-D14) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Downstream, conformist to the session events (metrics, exposure index); supplier of the held-out query | `001` contracts/session-events.md; `outcomes.contracts.HeldOut` |
| `003-curriculum` | Customer: the assessed word sets and the assessment pictures | `curriculum.contracts.AssessmentAssets` |
| `004-family` | Customer of the `research` scope, the deletion event and the entitlement state | `family.contracts.ChildGate`, `family.deletion`, `family.contracts.Entitlement` |
| `007-evaluation` | Customer of release verdicts, rubric scores and educator review results | `evaluation.contracts.RunReport` |
| `009-platform` | Customer of the database, deploy, cost exports per learner-month | `platform.db` |
| `010-vision` | Upstream of the vision-gate decision (OUT-D6), to which `010` conforms; customer of its instrumented activities for that experiment, after MVP acceptance | `outcomes.contracts.VisionGate` (planned) |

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
7. **Families decide whether to pay (P1).** After the delayed post-test, each completing family receives Ark Academy's
   real offer to continue at the target price, through Ark Academy's billing; acceptances within 7 days are counted
   (SC-OUT-11). The offer is made only on the owner's word.
8. **The fundraising review gets three kinds of evidence (P1).** The capability report of the technical track, the signed
   release verdict and the acceptance metrics, each labelled for what it shows (OUT-D14).

### Requirements

- **FR-OUT-1**: the protocol ([pilot-protocol.md](./pilot-protocol.md)) is locked before the first enrollment (OUT-I1).
- **FR-OUT-2**: eligibility: a child of an Ark Academy family in Korea, aged 4½ to 6 (international age), who can follow
  simple spoken English instructions (Ark Academy's placement), a guardian with verified consent under Korean law
  (`004` FAM-D5) and the `research` scope, the child's assent; children with speech or language differences are welcome
  and reported as a separate stratum.
- **FR-OUT-3**: assignment from the locked, block-randomized list (blocks of four, two A-taught and two B-taught).
- **FR-OUT-4**: assessment mode: a separate scripted module; receptive items (two four-picture sets per word, assessment
  pictures only, CUR-D6) and expressive items (the word's description, the child says the word); no feedback, no hints,
  the same neutral acknowledgement whatever the answer; the guardian is asked not to help.
- **FR-OUT-5**: schedule: pre-test on day 0; teaching window days 1–14; immediate post-test day 15; delay window from day
  15 (set C lessons only) until the delayed post-test, which comes at least 7 days after each word's last exposure and
  after the Seollal holiday (dates in [pilot-protocol.md](./pilot-protocol.md)).
- **FR-OUT-6**: parent surveys in Korean after week 1 and at the end (satisfaction 1–5, would-continue, recommendation
  0–10, an acceptable-price question set, open questions, exposure to the assessed words outside the product); ten parent
  interviews and interviews with the cohort's Ark Academy teachers.
- **FR-OUT-7**: the metrics of [acceptance-criteria.md](./acceptance-criteria.md), computed only from the event logs,
  assessment records and survey responses.
- **FR-OUT-8**: the snapshot and the pinned analysis produce the decision (OUT-I5).
- **FR-OUT-9**: safety monitoring during the pilot: a critical safety failure pauses the pilot until the owner decides
  (constitution I); no interim analysis of the learning endpoint.
- **FR-OUT-10**: the vision-gate experiment (OUT-D6) runs only after MVP acceptance and only under a new spec amendment and
  consent scope.
- **FR-OUT-11**: the assessed sets A and B contain no word scheduled in the cohort's Ark Academy classes during the pilot;
  the cohort's teachers are told which words not to teach until the delayed post-test (OUT-D11).
- **FR-OUT-12**: the willingness-to-pay test: Ark Academy's real offer to continue at the target price of $1,500 a year,
  made on the owner's word after the delayed post-test (2027-02-09 – 02-12), accepted within 7 days (by 2027-02-19) through
  Ark Academy's billing (OUT-D12, OUT-Q7).
- **FR-OUT-13**: cost per active learner-month from the platform's cost exports by route and processor (`009` PLT-D14).
- **FR-OUT-14**: the evidence package for the fundraising review (OUT-D14, OUT-Q6).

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
| OUT-D3 | 40 enrolled children (target ≥ 30 completers) from Ark Academy families in Korea, ages 4½–6, who follow simple spoken English (amended OUT-2026-11-27 b) | Enough precision for the primary endpoint (power note in [acceptance-criteria.md](./acceptance-criteria.md)) within a January pilot; Korea is the launch market and Ark Academy's families are the first customers (owner's strategy, 2026-11-27) |
| OUT-D4 | Primary endpoint: the delayed receptive gain on taught words minus the gain on held-out words; pre-registered mixed-effects analysis | Retention, not just immediate recall, is learning; the difference-in-differences removes test-retest effects |
| OUT-D5 | The pre-registered decision rule of [acceptance-criteria.md](./acceptance-criteria.md): go, iterate, no-go; the owner decides on it | Success defined before the data is seen |
| OUT-D6 | Vision gate (after the MVP): first a passing capability benchmark of the vision partner's configuration (`007` EVL-I6, `010` SC-VIS-1); then a within-subject crossover on concrete-noun lessons (voice only versus voice with "show me" camera activities), N ≥ 24, a separate camera consent scope, no images stored (VIS-I2); admitted only if the learning gain improves by ≥ 10 points with the 95 % interval above 0, completion is no more than 5 points lower, there is no privacy incident, latency p95 stays ≤ 3.0 s, and at least 70 % of invited guardians opt in. Attention cues (check-in questions) are a second, separate hypothesis, admitted only if completion improves by ≥ 5 points with the interval above 0 and educators find no inappropriate check-in in the reviewed sample (amended OUT-2026-11-27 b) | Vision earns its place by measured value; until then it stays out (constitution VII); a partner's claimed capability is measured before the experiment spends children's time |
| OUT-D7 | Metrics come only from event logs, assessment records and survey responses, never from telemetry | One auditable source (constitution VIII) |
| OUT-D8 | Ethics: informed guardian consent, the child's assent and the right to stop at any time; an ethics review before any publication of results (OUT-Q2) | Research with young children |
| OUT-D11 | The assessed sets exclude words scheduled in the cohort's Ark Academy classes during the pilot; teachers are asked not to teach them until the delayed post-test; exposure outside the product is asked in the end survey and analysed as a sensitivity check | The children also attend Ark Academy classes; classroom teaching of an assessed word would contaminate the taught-versus-held-out comparison |
| OUT-D12 | Willingness to pay is measured by behaviour: Ark Academy's real offer to continue at the target price ($1,500 a year, the owner's decision of 2026-11-27), through its existing billing, accepted within 7 days (SC-OUT-11); nothing in the pilot's incentive is tied to the offer; stated acceptable prices are secondary; Ark Academy's existing revenue is not counted as evidence for the AI product (amended OUT-2026-11-27 c) | "Customers demonstrate willingness to pay" and "existing business traction ≠ AI product-market fit" (owner's analysis, 2026-11-27); a survey answer is not a purchase |
| OUT-D13 | Unit economics: variable cost per active learner-month ≤ 15 % of the target monthly price (SC-OUT-9; at $1,500 a year, about $125 a month, so about $19; price and ceiling decided by the owner, 2026-11-27) (amended OUT-2026-11-27 c) | A high-ARPU market still needs margins that survive scale; cost per completed lesson alone hides usage intensity |
| OUT-D14 | The fundraising review receives an evidence package with three labelled parts: capability (the technical track's benchmarks: recognition on Korean children's English, the Korean partner's group audio, Nuance Lab's vision), reliability (the signed release verdict and the invariants' evidence), value (the acceptance metrics, learning and willingness to pay included); a demo is shown as a demo | A PoC shows the technology can work; the MVP shows families value it; reliability shows it stays within bounds (owner's analysis); investors should see which is which |

Technical decisions OUT-D9 to OUT-D10 are in [plan.md](./plan.md).

### Success criteria and measurements

The MVP acceptance criteria are SC-OUT-1 to SC-OUT-11, defined in full (metric, data source, window, threshold, role) in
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
| SC-OUT-9 | Cost per active learner-month against the target monthly price | ≤ 15 %, about $19 (OUT-D13) | guardrail |
| SC-OUT-10 | Independent use | reported (≥ 80 % expected) | secondary |
| SC-OUT-11 | Willingness to pay: completing families who accept the paid continuation offer within 7 days | ≥ 30 % | primary |

## 4. Open questions and pending owner decisions

- **OUT-Q1**: recruitment through Ark Academy (which classes and families are invited) and family incentives · incentive
  decided by the owner (2026-11-27): free use during the pilot and a small thank-you for completing the tests, nothing tied
  to the paid offer; still open: the classes and families invited, before enrollment on 2027-01-11 · owner · blocks
  enrollment.
- **OUT-Q2**: ethics review (needed before publishing results; advisable before the pilot) · owner · blocks publication.
- **OUT-Q3**: ratification of every "proposed" threshold at the protocol lock · owner and lead educator · blocks the lock.
- **OUT-Q4**: the target price and the cost ceiling · answered by the owner (2026-11-27): $1,500 a year (about $125 a
  month) and 15 %, so about $19 per active learner-month (OUT-D12, OUT-D13).
- **OUT-Q5**: the pilot dates in Korea, around Seollal · answered by the owner (2026-11-27): the dates of
  [pilot-protocol.md](./pilot-protocol.md), from enrollment on 2027-01-11 – 01-15 to the decision by 2027-02-23 (local
  dates in Korea; the Seollal substitute holiday still to be confirmed against the official calendar).
- **OUT-Q6**: the date of the fundraising review and the form of the evidence package (OUT-D14) · owner · blocks nothing
  in the pilot.
- **OUT-Q7**: the paid continuation offer · decided by the owner (2026-11-27): a real offer at $1,500 a year through Ark
  Academy's billing after the delayed post-test, open 7 days (by 2027-02-19); still open: the terms, the wording and the
  price in won, which the owner approves before the offer is sent, and counsel's answer on selling through Ark Academy's
  billing (`004` FAM-Q3); sending it is on the owner's word (AGENTS.md) · owner · blocks SC-OUT-11.

## 5. History (newest first)

- **2026-11-27** · OUT-2026-11-27 c the owner's decisions · owner's decision (2026-11-27): "accept your recommendations"
  (the recommendations for section 8 of `docs/mvp-proposal.md`) · the target price of $1,500 a year and the cost ceiling of
  about $19 per active learner-month (OUT-Q4, OUT-D12 and OUT-D13 amended, SC-OUT-9); a real paid offer through Ark
  Academy's billing (OUT-Q7, FR-OUT-12); the protocol's pilot dates (OUT-Q5); the incentive, nothing tied to the offer
  (OUT-Q1) · proposed (no code)
- **2026-11-27** · OUT-2026-11-27 b the owner's strategy analysis · owner request (2026-11-27): "improve ALL your SpecKit
  artifacts and analysis accordingly", with "GTM Strategy (Korea): High-ARPU ($1.5k/yr)... Traction: $100k/mo in sales from
  the existing Ark Academy business" and the analysis' MVP criteria ("customers demonstrate willingness to pay",
  "operating costs and partner API dependencies are sustainable") and its caveat that existing revenue is not product-market
  fit · the pilot moves to Korea with Ark Academy families (OUT-D3 amended, FR-OUT-2, FR-OUT-5, FR-OUT-6); class exposure
  excluded (OUT-D11); willingness to pay (OUT-D12, SC-OUT-11); unit economics (OUT-D13, SC-OUT-9 redefined); the evidence
  package (OUT-D14); the vision gate needs a capability benchmark first (OUT-D6 amended); relation to `010-vision` ·
  proposed (no code)
- **2026-11-27** · OUT-2026-11-27 context created · owner request (2026-11-27): "a measurable MVP acceptance criteria ...
  beyond a working demo: successful lesson completion, appropriate hint-versus-answer behavior, learning improvement,
  student return rate, parent satisfaction"; "include vision only if its incremental value is demonstrable" · boundary,
  model, invariants OUT-I1 to OUT-I5 and OUT-P1 with their proofs and evidence, decisions OUT-D1 to OUT-D10, the
  acceptance criteria and the draft pilot protocol · proposed (no code)
