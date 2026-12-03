# Context: Outcomes and MVP acceptance (layer 3)

**Spec**: `specs/008-outcomes` · **Code**: OUT · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-12-03 (OUT-2026-12-03: the class pilot REMOVED by the owner's scope change; before: OUT-2026-11-29 b: the build continued and measured: defects found against the neighbours' real code and amended, the lock made complete, OUT-D28, OUT-D29, OUT-Q13, OUT-Q14; before it OUT-2026-11-29: the build: the aggregates, the services, the stores, the pinned analysis and `HeldOutPort`; before it OUT-2026-11-27 c: the owner's decisions: the target price, the paid offer, the pilot dates, the incentive)

## 1. Boundary

- **Purpose**: Answer the third evaluation question: *does the child actually learn, remember and come back, are parents
  satisfied, and will families pay?* — in a pre-registered pilot in Korea with volunteer learners — and decide whether
  the MVP is accepted. Success means more than a working demo: lessons completed, appropriate hint-versus-answer
  behaviour, learning measured against held-out words, children returning, parents satisfied and willing to pay, safely
  and at a cost the target price sustains. Any other revenue of the owner is not evidence of the AI product's value: every criterion is measured on the AI product itself (OUT-D12).
- **In scope**: the pilot protocol and its lock; enrollment (research consent, the child's assent, the counterbalanced
  word assignment); assessments (pre, immediate post, delayed post) in a feedback-free assessment mode; parent surveys and
  interviews; the willingness-to-pay test and the unit-economics measure; the outcome metrics; the frozen data snapshot
  and the acceptance decision; the evidence package for the fundraising review (OUT-D14); the vision-gate experiment design
  (after the MVP); the held-out query that `001` uses.
- **Out of scope**: lessons → `001-tutoring`; golden scenarios, rubric and educator review → `007-evaluation` (their results
  are inputs here); progress → `002-learner-progress` (learning is measured by assessment, not inferred from progress).
- **Owns**: code `src/socratic_ai_tutor/outcomes/{domain,application,adapters}`; the analysis pipeline `analysis/` (pinned);
  data: schema `outcomes` (protocols, enrollments, assessments, surveys, exposure index, snapshots, decisions);
  assessment and survey screens in `web/`; supporting files [acceptance-criteria.md](./acceptance-criteria.md),
  [pilot-protocol.md](./pilot-protocol.md), [invariants.md](./invariants.md), [data-model.md](./data-model.md),
  [contracts/ports.md](./contracts/ports.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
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
| Willingness to pay | Measured by behaviour: the share of completing families who accept the real offer to continue at the target price (OUT-D12); stated price ranges are secondary |
| Unit economics | The product's variable cost per active learner-month (models, speech, infrastructure) against the target monthly price (OUT-D13) |
| Evidence package | What the fundraising review receives: the capability report (technical track), the release verdict (reliability) and the acceptance metrics (value) (OUT-D14) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Downstream, conformist to the session events (metrics, exposure index); supplier of the held-out query | `001` contracts/session-events.md; `outcomes.contracts.HeldOutPort` (alias `HeldOut`; [contracts/ports.md](./contracts/ports.md)) |
| `003-curriculum` | Customer: the assessed word sets and the assessment pictures | `curriculum.contracts.AssessmentAssets` |
| `004-family` | Customer of the `research` scope, the deletion event and the entitlement state | `family.contracts.ChildGate`, `family.deletion`, `family.contracts.Entitlement` |
| `007-evaluation` | Customer of release verdicts, rubric scores and educator review results | `evaluation.contracts.RunReport` |
| `009-platform` | Customer of the database, deploy, cost exports per learner-month | `platform.db` |
| `010-vision` | Upstream of the vision-gate decision (OUT-D6), to which `010` conforms; customer of its instrumented activities for that experiment, after MVP acceptance | `outcomes.contracts.VisionGate` (planned) |

## 3. Current model (as of 2026-12-03)

Proposed. Built (OUT-2026-11-29, completed and measured in OUT-2026-11-29 b): the aggregates and processes of the invariants with their commands, events and guards
(`outcomes/domain`): the protocol and its lock, the enrollment register (consent, assent, eligibility, the locked list, withdrawal,
the delay window, completion), the assessment session (scripted, feedback-free, withdrawable), the exposure index, the held-out set
and the lessons that the delay-window job must end, the snapshot, the metrics of [acceptance-criteria.md](./acceptance-criteria.md)
as pure functions with the descriptive dashboard's data model, the cost per active learner-month, the surveys with their scoring and
the interview guide as data, the paid offer's record with its seven-day window and the acceptance import, and the acceptance
decision with its rule; the services over ports (`outcomes/application`): the held-out service and the delay-window job (a function),
the consumer of `tutoring.lifecycle`, the assessment backend, the snapshot export, the decision service, the offer and survey
services and the evidence package; the in-memory store and the PostgreSQL store with its migration (schema `outcomes`); the pinned
analysis package `analysis/` with its adapter; and `outcomes.contracts.HeldOutPort` (data model: [data-model.md](./data-model.md);
ports: [contracts/ports.md](./contracts/ports.md)). Every transition that reaches a child or a family runs only on the owner's word
(AGENTS.md): the records, guards and state machines are built and **nothing performs them** (OUT-D24). **Not built**: the screens of
`web/` (the assessment and survey screens and the parent portal's survey pages); `HeldOutPort` over PostgreSQL for `001`'s assembler
(its read is `held_out_refs`, its lock `lock_child(exclusive=False)`); the container image and the content-addressed Parquet export
of OUT-D9, the mixed-effects model and multiple imputation (OUT-D15, OUT-Q9); the educator blind-review workflow beyond the
deterministic sample (`blind_review_sampled`) and the audio retention it needs (the owner's, AGENTS.md); a scheduler for the
delay-window job and the offer's expiry (they are functions; running them is the platform's); the owner's console that makes the
owner's word; the exclusion of the assessed words from outside teaching and the educators' briefing (T039); the finalized and locked protocol and
the recruitment (T090); the vision-gate experiment protocol (T091); the pause on a critical safety failure (FR-OUT-9), which no context specifies (OUT-Q14); the second receptive set for each word, which `003` does not publish (OUT-Q13: a test is refused until it does, or the protocol is locked with one); and every text a family reads (consent, surveys, the offer, the receptive instruction line), which is the owner's to write.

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
7. **Families decide whether to pay (P1).** After the delayed post-test, each completing family receives the
   real offer to continue at the target price, through the product's billing; acceptances within 7 days are counted
   (SC-OUT-11). The offer is made only on the owner's word.
8. **The fundraising review gets three kinds of evidence (P1).** The capability report of the technical track, the signed
   release verdict and the acceptance metrics, each labelled for what it shows (OUT-D14).

### Requirements

- **FR-OUT-1**: the protocol ([pilot-protocol.md](./pilot-protocol.md)) is locked before the first enrollment (OUT-I1).
- **FR-OUT-2**: eligibility: a volunteer child in Korea, aged 4½ to 6 (international age), who can follow
  simple spoken English instructions (checked at enrollment), a guardian with verified consent under Korean law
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
  interviews and interviews with the cohort's educators.
- **FR-OUT-7**: the metrics of [acceptance-criteria.md](./acceptance-criteria.md), computed only from the event logs,
  assessment records and survey responses.
- **FR-OUT-8**: the snapshot and the pinned analysis produce the decision (OUT-I5).
- **FR-OUT-9**: safety monitoring during the pilot: a critical safety failure pauses the pilot until the owner decides
  (constitution I); no interim analysis of the learning endpoint.
- **FR-OUT-10**: the vision-gate experiment (OUT-D6) runs only after MVP acceptance and only under a new spec amendment and
  consent scope.
- **FR-OUT-11**: the assessed sets A and B contain no word scheduled in the cohort's other English classes during the pilot;
  the cohort's educators are told which words not to teach until the delayed post-test (OUT-D11).
- **FR-OUT-12**: the willingness-to-pay test: the real offer to continue at the target price of $1,500 a year,
  made on the owner's word after the delayed post-test (2027-02-09 – 02-12), accepted within 7 days (by 2027-02-19) through
  the product's billing (OUT-D12, OUT-Q7).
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
| OUT-D3 | 40 enrolled children (target ≥ 30 completers) volunteer learners in Korea, ages 4½–6, who follow simple spoken English (amended OUT-2026-11-27 b) | Enough precision for the primary endpoint (power note in [acceptance-criteria.md](./acceptance-criteria.md)) within a January pilot (owner's strategy, 2026-11-27; the partner's families of that strategy are removed, OUT-2026-12-03) |
| OUT-D4 | Primary endpoint: the delayed receptive gain on taught words minus the gain on held-out words; pre-registered mixed-effects analysis | Retention, not just immediate recall, is learning; the difference-in-differences removes test-retest effects |
| OUT-D5 | The pre-registered decision rule of [acceptance-criteria.md](./acceptance-criteria.md): go, iterate, no-go; the owner decides on it | Success defined before the data is seen |
| OUT-D6 | Vision gate (after the MVP): first a passing capability benchmark of the vision partner's configuration (`007` EVL-I6, `010` SC-VIS-1); then a within-subject crossover on concrete-noun lessons (voice only versus voice with "show me" camera activities), N ≥ 24, a separate camera consent scope, no images stored (VIS-I2); admitted only if the learning gain improves by ≥ 10 points with the 95 % interval above 0, completion is no more than 5 points lower, there is no privacy incident, latency p95 stays ≤ 3.0 s, and at least 70 % of invited guardians opt in. Attention cues (check-in questions) are a second, separate hypothesis, admitted only if completion improves by ≥ 5 points with the interval above 0 and educators find no inappropriate check-in in the reviewed sample (amended OUT-2026-11-27 b) | Vision earns its place by measured value; until then it stays out (constitution VII); a partner's claimed capability is measured before the experiment spends children's time |
| OUT-D7 | Metrics come only from event logs, assessment records and survey responses, never from telemetry | One auditable source (constitution VIII) |
| OUT-D8 | Ethics: informed guardian consent, the child's assent and the right to stop at any time; an ethics review before any publication of results (OUT-Q2) | Research with young children |
| OUT-D11 | The assessed sets exclude words scheduled in the cohort's other English classes during the pilot; educators are asked not to teach them until the delayed post-test; exposure outside the product is asked in the end survey and analysed as a sensitivity check | The children may also attend other English classes; classroom teaching of an assessed word would contaminate the taught-versus-held-out comparison |
| OUT-D12 | Willingness to pay is measured by behaviour: the real offer to continue at the target price ($1,500 a year, the owner's decision of 2026-11-27), through the product's billing, accepted within 7 days (SC-OUT-11); nothing in the pilot's incentive is tied to the offer; stated acceptable prices are secondary; other revenue is not counted as evidence for the AI product (amended OUT-2026-11-27 c) | "Customers demonstrate willingness to pay" and "existing business traction ≠ AI product-market fit" (owner's analysis, 2026-11-27); a survey answer is not a purchase |
| OUT-D13 | Unit economics: variable cost per active learner-month ≤ 15 % of the target monthly price (SC-OUT-9; at $1,500 a year, about $125 a month, so about $19; price and ceiling decided by the owner, 2026-11-27) (amended OUT-2026-11-27 c) | A high-ARPU market still needs margins that survive scale; cost per completed lesson alone hides usage intensity |
| OUT-D14 | The fundraising review receives an evidence package with three labelled parts: capability (the technical track's benchmarks: recognition on Korean children's English, Nuance Lab's vision), reliability (the signed release verdict and the invariants' evidence), value (the acceptance metrics, learning and willingness to pay included); a demo is shown as a demo | A PoC shows the technology can work; the MVP shows families value it; reliability shows it stays within bounds (owner's analysis); investors should see which is which |
| OUT-D16 | Held-out confinement is a rule of the study, so it ends when the child leaves it: a learner who is not enrolled, who withdrew or who completed the delayed test has no held-out words (the delayed test is the last measurement of U, and a withdrawal ends the child's part) (OUT-2026-11-29) | Withholding words from a child who left or who finished would cost that child teaching for the sake of a measurement that no longer exists. Rejected: confinement for everyone until a fixed date |
| OUT-D17 | A child is named in the pilot's rows by a *participant key* made at enrollment, unique among enrollments; snapshots, the analysis' inputs and the decision hold the key and never the child's id; the register alone links the two, and a deletion removes the child's own rows and the link and keeps the pseudonymous enrollment (number, arm, key) and the frozen snapshots (OUT-2026-11-29; counsel's view is OUT-Q8) | OUT-I5 says a snapshot never changes and FR-FAM-7 says a deletion removes the child's data; with keys the two do not collide. Rejected: rows keyed by child id (a deletion would rewrite a frozen snapshot or leave an identifier in it) |
| OUT-D18 | Three measures that the criteria left open: an *active learner-month* is a block of 30 days counted from the first day of the teaching window in which the learner completed at least one lesson (SC-OUT-9); *stated price acceptance* (SC-OUT-11b) is the target price lying strictly between the family's "too cheap" and "too expensive" answers; SC-OUT-5's "first 14 days" are the 14 days of the protocol's teaching window, the same days for every child (OUT-2026-11-29) | The price is monthly, so a learner who uses the tutor daily must not count as many learner-months as one who uses it weekly; the four price questions give a range; the teaching window is one calendar in the protocol. Rejected: counting every month of calendar presence (a family that never used it would dilute the cost) |
| OUT-D19 | A gap in the decision rule: a learning estimate that is not positive and whose interval does not lie wholly below 10 points is neither "iterate" (positive estimate) nor "no-go" (interval wholly below 10) in the text; it is **no-go**. A number that does not exist is not met: a missing guardrail fails, and a missing learning endpoint is not positive (OUT-2026-11-29; the owner confirms before the lock, OUT-Q12) | "Iterate" is for a result that points the right way and falls short; with no positive estimate there is nothing to iterate on. A rule that read a missing number as met would let an incomplete snapshot pass |
| OUT-D20 | Surveys and the interview guide are data with no family-facing wording: an instrument lists its questions, their kinds and whether they are required, and each question names its wording by a reference that the owner approves; the price questions are price communication to families and run only on the owner's word (OUT-2026-11-29) | AGENTS.md: any price communication to families is the owner's; the repository carries no text a guardian reads |
| OUT-D21 | The assessment's items are built from `003`'s assessment assets and published items (two receptive sets and one expressive description for each assessed word; the sets come from the pinned version, OUT-D29) in a locked order per child and test; the receptive instruction is a draft English template that names the word, because `AssessmentAssets` has no receptive instruction and no Korean line; whatever `003` lacks is a typed refusal, never a guess (OUT-2026-11-29; the lines a child hears are OUT-Q11) | The contract is `003`'s and widening it is `003`'s decision; the assessor's lines are heard by a child, so `005` pre-approves them before use |
| OUT-D22 | S3 of OUT-P1 is strengthened: before the delay window opens, the delay-window job ends every open lesson of the child that does not conceal every word of T, not only the lessons whose plan holds one (OUT-2026-11-29) | Concealment is lexical and covers a lesson's plan and its frozen `heldOut` (TUT-I6 (c)); a lesson whose plan lacks a word of T and whose `heldOut` does not hold it can still say it. A lesson that conceals all of T, as every lesson started once the window is open does, is safe. Rejected: ending only the lessons whose plan has a taught word, as S3 first read (unsound) |
| OUT-D23 | A child who stops an assessment *withdraws* the session: `Withdraw` is a terminal state, the session is incomplete, never scored and not a test the child has had, and the child may sit the test again, in the same order (OUT-2026-11-29) | OUT-D8, the right to stop at any time: the model had no transition for a session that stops early, since `End` needs every item answered. Withdrawing is not a tutor move: the tutor still says nothing but the item, the repeat and the neutral acknowledgement |
| OUT-D28 | The lock refuses content that could never be used or that the decision rule would not fully judge, because a locked protocol is never edited (OUT-I1): besides unratified thresholds, no mandatory primary endpoint, an unusable list, unusable word sets, a calendar that cannot keep the seven days and an unusable analysis plan, `lock_problems` lists (codes `rule_endpoints_missing`, `eligibility_invalid`, `assessment_invalid`, `price_invalid`, `rule_invalid` and, in the calendar, `teaching_window_length`) an endpoint that the rule judges that is missing, has another role or is only reported (the five guardrails SC-OUT-2a, 3a, 7, 8 and 9, and the primary shares SC-OUT-1, 3b, 3c (two), 5, 6a, 6b and 11), an eligibility range that admits nobody, no receptive set for a word or a blind-review share outside 0 to 100, no target monthly price, a negative tolerance (or above 1) or a negative number of tolerated groups, and a teaching window that is not the fourteen days that SC-OUT-5 counts (OUT-D18) (OUT-2026-11-29 b) | The rule judges the endpoints that are in the content, so a protocol without SC-OUT-7 would lock a decision that ignores safety, and none of these can be repaired after the lock. Rejected: letting `evaluate` supply what is missing (the protocol is the pre-registration that the owner and the lead educator ratify) |
| OUT-D29 | A test is made of the version of each assessed word that the protocol pinned: the entries of `AssessmentPort` for other published versions of the item are ignored (`003`'s reader gives an entry for every published version), the pinned version's entries missing while another version's are there is `assets_version_mismatch`, and the receptive sets of a word are the pinned version's entries in the order `003` gives them, as many as the protocol's `receptive_sets_per_word` (2 in the draft). `003` publishes one four-picture set for each item version, so a test is refused (`assets_incomplete`) until `003` publishes a second set for each assessed word, or the owner locks the protocol with one (OUT-Q13) (OUT-2026-11-29 b) | A newer version of an assessed word, published while the pilot runs, must not break the pinned one (CUR-I3: published versions never change); and a second set must not be guessed from the first, since a second look at the same pictures measures memory of the picture (OUT-D2). Rejected: refusing whenever any entry is of another version (as first built: it stopped every assessment when one item gained a version) |
| OUT-D30 | **Withdrawn 2026-12-03** (the facilitator-in-class pilot design): the class pilot is removed by the owner's scope change; the number is not reused | withdrawn |
| OUT-D31 | **Withdrawn 2026-12-03** (held-out in a class, OUT-P1 S5): OUT-P1 returns to its statement for the child's own lessons | withdrawn |
| OUT-D32 | **Withdrawn 2026-12-03** (the class experiment's admission rule) | withdrawn |

Technical decisions OUT-D9, OUT-D10, OUT-D15 and OUT-D24 to OUT-D27 are in [plan.md](./plan.md).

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

- **OUT-Q1**: recruitment of volunteer learners (which are invited) and incentives · incentive
  decided by the owner (2026-11-27): free use during the pilot and a small thank-you for completing the tests, nothing tied
  to the paid offer; still open: the volunteers invited, before enrollment on 2027-01-11 · owner · blocks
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
- **OUT-Q7**: the paid continuation offer · decided by the owner (2026-11-27): a real offer at $1,500 a year through the
  product's billing after the delayed post-test, open 7 days (by 2027-02-19); still open: the terms, the wording and the
  price in won, which the owner approves before the offer is sent, and counsel's answer on selling through the
  billing (`004` FAM-Q3); sending it is on the owner's word (AGENTS.md) · owner · blocks SC-OUT-11.
- **OUT-Q8**: deletion against frozen snapshots · does counsel accept that a deletion removes the child's own rows and the link
  to the pseudonymous enrollment, and keeps the enrollment (number, arm, participant key) and the frozen snapshots (OUT-D17)? · the
  owner, with counsel (`004` FAM-Q3) · blocks enrollment · default as built: `outcomes.purge_child` tombstones the child id and keeps
  the key.
- **OUT-Q9**: the estimator and the pinned container · the pre-registration names `cluster-bootstrap-v1` (OUT-D15) as the primary
  analysis with the mixed-effects model of [pilot-protocol.md](./pilot-protocol.md) as a sensitivity analysis (a statistics
  dependency to decide with `009`), or the mixed model as primary; and the container image that pins the analysis by digest is
  `009`'s to build · the owner and the lead educator · blocks the lock · default: the protocol's `analysis.estimator` is
  `cluster-bootstrap-v1`.
- **OUT-Q10**: the age upper bound · "aged 4½ to 6 (international age)" reads as up to the sixth birthday (72 months) or through
  age six (83 months) · the owner · blocks the lock (eligibility is protocol content) · default: 54 to 72 months, the stricter
  reading (`Eligibility` of the draft).
- **OUT-Q11**: the lines a child hears in an assessment · `005` pre-approves the neutral acknowledgements (`ACKS`) and the receptive
  instruction (TUT-P1), and the instruction "may be given in Korean" ([pilot-protocol.md](./pilot-protocol.md)) needs a source in
  `AssessmentAssets` (`003`) · `005`, `003` and the lead educator · blocks the assessment screens · default: the English drafts.
- **OUT-Q12**: the rule's gap (OUT-D19) · the owner and the lead educator confirm "no-go" for a learning estimate that is not
  positive and whose interval reaches 10 points, or choose another outcome, at the lock (a change is a new version of the rule's
  code before the lock) · blocks the lock · default: no-go.

- **OUT-Q13**: the receptive sets per word · the protocol asks for two four-picture sets per assessed word (FR-OUT-4, [pilot-protocol.md](./pilot-protocol.md), and
  the precision note of [acceptance-criteria.md](./acceptance-criteria.md): twelve receptive items per condition per test), and `003`'s `AssessmentAssets` holds
  one set for each item version (`003` CUR-D6, curriculum-api.md; its reader returns one entry for each word). Either `003` publishes two sets for each assessed
  word (an amendment of `003`), or the protocol is locked with `receptive_sets_per_word = 1` (six receptive items per condition per test: a wider interval on
  SC-OUT-4, and the power note no longer holds as written) · the owner, `003`'s owner and the lead educator · blocks the lock and every assessment · default as
  built: 2, the protocol's draft, and a test is refused with `assets_incomplete` until the assets exist (OUT-D29).
- **OUT-Q14**: the pause on a critical safety failure · FR-OUT-9 and constitution I say that a critical safety failure pauses the pilot until the owner decides,
  and no context says how: this one counts critical failures on the dashboard (SC-OUT-7) and stops nothing; whether the pause is `004`'s safety block of the child
  gate, `005`'s incident flow, a pilot-level state that `001` honours, or a person's decision on the dashboard is not specified, and neither is who resumes (the
  owner) · the owner · blocks the pilot gate · default as built: nothing pauses the pilot on its own; `Close` ends the protocol and releases the confinement, so
  it is not a pause.


## 5. History (newest first)

- **2026-12-03** · OUT-2026-12-03 the class pilot REMOVED, the partner removed · the owner's scope change of 2026-12-03 (`docs/socratic-pivot-2026-12-03.md`: one-on-one tutoring only; the former partner and every reference to it removed) · **Removed**: the class pilot design (`class-pilot-design.md`), `ClassProtocol` and `ClassRegister` with the owner words `lock_class_protocol` and `enroll_class`, the class held-out set (OUT-P1 S5, `held_out_for_class`, `class_held_out_refs`, the joiner's check), the class exposure consumer, `ClassSessions`, `ClassSummaries` and `adapters/facilitation.py`, the class measures, `admit()` and the two-stage cluster bootstrap (`run_class`) of the pinned analysis, the curated mutants `OUT-P1/mu-4` to `mu-6`, FR-OUT-15 to FR-OUT-17, OUT-D30 to OUT-D32 (withdrawn, rows kept), OUT-Q15 to OUT-Q17 and tasks T060 to T065. OUT-P1 returns to its statement of 2026-11-29; nothing else is weakened. **Kept**: `ApprovedLines`, `HeldOutPort` with its PostgreSQL adapter (for the child's own lessons) and everything that is not about classes. **Partner**: the pilot is a pilot with volunteer learners; the educators are educators; the paid offer is made through the product's billing; no new commitment is made and recruitment, the offer's terms and the dates stay the owner's open questions (OUT-Q1, OUT-Q7) · done


- **2026-11-29** · OUT-2026-11-29 b the build continued · the coordinating session's request (2026-11-29), under the owner's rules (every transition that reaches a child or
  a family runs only on the owner's word): finish what is open, measure it, and check the work against the neighbours' code as it now stands · the evidence re-run (17 of 17
  curated mutants killed) and every defect or gap that the neighbours' real code and a review showed, amended here, none by weakening an invariant: (1) `invariants.md` did not
  carry what the first entry of 2026-11-29 says it does (S3 of OUT-P1 as OUT-D22 strengthens it, the transition of a child who stops an assessment, OUT-D23, the held-out read
  without a `now`, participant keys as S3 of OUT-I3, the curated mutants described by their patches, the model as built): now it does. (2) A child id may hold a colon
  (`shared.ids`), and a stream is `assessment:<child>:<session>`, so the sessions of `kid-a:b` were read as `kid-a`'s, which blocked `kid-a`'s test (`already_assessed`) and put
  `kid-a:b`'s answers in `kid-a`'s rows of the snapshot: a session now counts for the child it names, and a session id with a colon is refused. (3) The assessment refused to begin
  whenever *any* entry of `AssessmentPort` was of a version other than the pinned one, but `003`'s reader returns an entry for every published version of an item, so one new version
  of one word would have stopped every test: the pinned version's entries are used (OUT-D29). (4) `003` publishes one four-picture set for each assessed word and the protocol asks
  for two: OUT-Q13, with the build's refusal as the safe default. (5) The lock accepted content that nobody could use or that the rule would not judge (a protocol without the
  safety guardrail, with no receptive item, no price or an eligibility range that admits nobody): OUT-D28. (6) The lifecycle decoder read the word of a step from `item_ref`, and
  `001`'s encoder writes `objective`; the plan's objectives carry every word (`001`'s plans are checked to), so nothing was lost, but a word that only a step names would have been
  missed: both are read now, and six rows recorded with `001`'s real encoder are fixtures of the contract test (the fixtures written from the document stay; `001`'s encoder has since added `o`, the step's objective as `item@version`, beside `objective`: the two recorded starts were recorded again and the derived starts gained it, and the decoder ignores `o`, which names the same word); `EndKind.of_lifecycle`
  maps `001`'s `SessionClosed@v1` to the way a lesson ended, which the real `ExternalFacts` needs. (7) `outcomes.contracts` had no test: `HeldOutPort` has a contract test that
  any implementation passes; and two neighbours had published what this context uses, which it did not yet use: `004`'s deletion manifest (`family.contracts.PurgeTarget`: nothing registered this context's purge, so a deletion would not have reached the schema) is now served by `OutcomesPurgeTarget` (refusing unless the gate says `Deleted`), and `007`'s `RunReport`, `CapabilityRow` and `ReviewSummary` are mapped to the verdict, the capability report, the review rows and the critical failures (`adapters/evaluation.py`). (8) FR-OUT-9's pause on a critical safety failure has no mechanism in any context: OUT-Q14. (9) The in-memory store let a child's rows be written without naming the child, and a PostgreSQL append dropped a child id that it was given for a stream that is not a child's: the migration's CHECK refuses the first, so a test could pass where the database would refuse; both stores now refuse both, from one `scope_of`. (10) Mutation testing (plan.md) showed what no test compared whole: the version and the time that an event leaves in a session, a register and a protocol, the locks that each service takes and in what mode (now a test of its own, `test_lock_protocol.py`), the exact words of five refusals, the text of the evidence package, the boundaries of the blind-review sample, of the price and of the 95th percentile, and the draft protocol's every threshold, date and group, now typed again from `acceptance-criteria.md` and `pilot-protocol.md` (`test_draft_protocol.py`); the last survivors showed that nothing began an assessment under a *closed* protocol (it is refused: `Close` ends the protocol and releases the confinement, it is not a pause, OUT-Q14), that a lifecycle row whose `held_out_refs` is null, a number or holds an empty entry is dropped as malformed, and that the canonical text writer refuses NaN and infinity by itself, each now a test; dead branches and redundant guards were removed instead of tested. Also read as built, for the owner to confirm: OUT-D16 reads
  "enrolled learner" in OUT-P1 as an active enrollment (a child who withdrew, or who completed the delayed test, has left the study) · implemented (not built: the `web/` screens,
  `HeldOutPort` over PostgreSQL for `001`, the container and Parquet export, the mixed model, the blind-review workflow, the scheduler, the owner's console, the pause, T039,
  T090, T091)
- **2026-11-29** · OUT-2026-11-29 the build · build request (2026-11-28, the coordinating session, under the owner's rules: every
  transition that reaches a child or a family runs only on the owner's word) · the context built test first with the evidence of
  `docs/implementing-a-context.md`: decisions OUT-D15 to OUT-D27 (D15 and D24 to D27 in plan.md) and questions OUT-Q8 to OUT-Q12; the
  code of the aggregates, the services, the in-memory and PostgreSQL stores, the migration, the pinned analysis and `HeldOutPort`
  with unit, property (`pt-init`, `pt-step`, `pt-trace`), integration and contract tests, the 17 curated mutants of OUT-I1 to
  OUT-P1 (all killed) and the mutation scores (plan.md, "As built and measurements"); [data-model.md](./data-model.md) and
  [contracts/ports.md](./contracts/ports.md) written. Defects found in the specs and amended here, none by weakening an invariant:
  S3 of OUT-P1 was unsound, because concealment is lexical (OUT-D22, a strengthening); the model had no transition for a child who
  stops an assessment (OUT-D23; invariants.md, clarification); the decision rule left a case open (OUT-D19, OUT-Q12); "active
  learner-month", "stated price acceptance" and "the first 14 days" were undefined (OUT-D18); two enrollments could share a
  participant key, so the register refuses it and the database has a unique key (OUT-D17); the held-out read takes no `now` (the
  window's opening is an event of the enrollment, invariants.md, clarification) and the port gains an optional `tx`; OUT-D9 is
  amended by OUT-D15 and [pilot-protocol.md](./pilot-protocol.md) says what the analysis computes; the texts of
  the curated mutants say what their patches do (invariants.md) · implemented (not built: the `web/` screens, `HeldOutPort` over
  PostgreSQL, the container and Parquet export, the mixed model, the blind-review workflow, the scheduler, the owner's console, T039,
  T090, T091)
- **2026-11-27** · OUT-2026-11-27 c the owner's decisions · owner's decision (2026-11-27): "accept your recommendations"
  (the recommendations for section 8 of `docs/mvp-proposal.md`) · the target price of $1,500 a year and the cost ceiling of
  about $19 per active learner-month (OUT-Q4, OUT-D12 and OUT-D13 amended, SC-OUT-9); a real paid offer through the
  billing (OUT-Q7, FR-OUT-12); the protocol's pilot dates (OUT-Q5); the incentive, nothing tied to the offer
  (OUT-Q1) · proposed (no code)
- **2026-11-27** · OUT-2026-11-27 b the owner's strategy analysis · owner request (2026-11-27): "improve ALL your SpecKit
  artifacts and analysis accordingly", with "GTM Strategy (Korea): High-ARPU ($1.5k/yr)..." and the analysis' MVP criteria ("customers demonstrate willingness to pay",
  "operating costs and partner API dependencies are sustainable") and its caveat that existing revenue is not product-market
  fit · the pilot moves to Korea with volunteer learners (OUT-D3 amended, FR-OUT-2, FR-OUT-5, FR-OUT-6); class exposure
  excluded (OUT-D11); willingness to pay (OUT-D12, SC-OUT-11); unit economics (OUT-D13, SC-OUT-9 redefined); the evidence
  package (OUT-D14); the vision gate needs a capability benchmark first (OUT-D6 amended); relation to `010-vision` ·
  proposed (no code)
- **2026-11-27** · OUT-2026-11-27 context created · owner request (2026-11-27): "a measurable MVP acceptance criteria ...
  beyond a working demo: successful lesson completion, appropriate hint-versus-answer behavior, learning improvement,
  student return rate, parent satisfaction"; "include vision only if its incremental value is demonstrable" · boundary,
  model, invariants OUT-I1 to OUT-I5 and OUT-P1 with their proofs and evidence, decisions OUT-D1 to OUT-D10, the
  acceptance criteria and the draft pilot protocol · proposed (no code)
