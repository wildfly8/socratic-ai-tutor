# Pilot protocol (draft for pre-registration)

**Owner**: `008-outcomes` · **Status**: draft; locked by OUT-I1 before the first enrollment · **Last amended**: 2026-11-29 (OUT-2026-11-29 b: the second receptive set is an open question, OUT-Q13) · before it OUT-2026-11-29 (the Analysis section says what the pinned analysis computes) · before it 2026-11-27 (OUT-2026-11-27 c)

## Aim and hypotheses

Does a voice-first AI tutor help five-year-old Korean children learn and retain new English vocabulary through short,
scaffolded conversations, will children and families use it, and will families pay for it?

- **H1 (primary)**: at the delayed post-test, the receptive gain on taught words exceeds the gain on held-out words by at
  least 20 percentage points.
- **H2**: the same holds for expressive items (at least 15 points).
- **H3**: the acceptance criteria SC-OUT-1, SC-OUT-3, SC-OUT-5 and SC-OUT-6 are met ([acceptance-criteria.md](./acceptance-criteria.md)).
- **H4 (commercial)**: at least 30 % of completing families accept the paid continuation offer (SC-OUT-11).

## Design

Within-subject, counterbalanced: twelve assessed words in two sets of six (A and B, balanced for difficulty by Ark
Academy's educators, `003` CUR-D1); each child is taught one set and the other is held out; assignment from a
block-randomized list (blocks of four) generated with a recorded seed and locked with this protocol (OUT-I3). A third set
(C) is taught but not assessed, and is the only content of lessons during the delay window. No assessed word is scheduled
in the cohort's Ark Academy classes during the pilot, and the cohort's teachers are asked not to teach them until the
delayed post-test (OUT-D11).

## Participants

40 children enrolled (target ≥ 30 completers), aged 4½ to 6 (international age), from Ark Academy families in Korea, who
can follow simple spoken English instructions (Ark Academy's placement). A guardian gives verified consent under Korean
law with the `core` and `research` scopes, after reading the AI notice and the list of processors and countries
(`004-family` FAM-D5, FAM-D11, FAM-D12); the child gives assent through a short scripted question in Korean and English
and can stop at any time. Children with speech or language differences are welcome and reported as a separate stratum.
Recruitment through Ark Academy: the classes and families invited are the owner's choice (OUT-Q1). Incentive (the
owner's decision, 2026-11-27): free use during the pilot and a small thank-you for completing the tests; nothing is tied
to the paid offer, which would bias SC-OUT-11.

## Procedure (local dates in Korea, approved by the owner on 2026-11-27, OUT-Q5)

Seollal (Lunar New Year) 2027 falls on Saturday 6 February; its public holidays run from Friday 5 February to Monday
8 February (the Monday by the substitute-holiday rule, to be confirmed against the official calendar), and many families
travel. No assessment is scheduled on those days.

| When | Step |
|---|---|
| by 2027-01-08 | Release gate passed (`007`); this protocol locked; consent flows verified in Korean; legal review done (`004` FAM-Q3) |
| 2027-01-11 – 01-15 | Enrollment, onboarding, pre-test of all twelve assessed words (day 0) |
| 2027-01-18 – 01-31 | Teaching window (days 1–14): lessons of the taught set with reviews, then set C; free use within the daily limit; no reminders to the child |
| 2027-02-01 – 02-02 | Immediate post-test (day 15) |
| 2027-02-01 – 02-08 | Delay window: lessons of set C only; assessed words concealed (OUT-P1); Seollal holidays from 02-05 |
| 2027-02-09 – 02-12 | Delayed post-test (each word at least 7 days after its last exposure, OUT-I4); end-of-pilot survey; optional interview; the paid continuation offer at $1,500 a year, made by Ark Academy through its billing on the owner's word (OUT-D12, OUT-Q7) |
| by 2027-02-19 | The offer's 7-day acceptance window closes |
| by 2027-02-23 | Snapshot frozen, analysis run, acceptance decision recorded (OUT-I5) |

## Measures

- **Receptive**: for each assessed word, two four-picture sets (assessment pictures only; `003` publishes one set for each word as of 2026-11-29: OUT-Q13); the assessor asks "Which picture
  shows *brave*?" (the instruction may be given in Korean; the word is always said in English); correct or not. The
  assessor says every assessed word at every test, for taught and held-out words alike.
- **Expressive**: the assessor gives the word's description ("What do we call someone who tries even when they're
  scared?"); the child's answer is scored by the matcher, and an educator blind to condition scores 20 % of items and every
  item whose transcript is graded doubtful (from the assessment audio retained for scoring under the `research` scope).
- **Use and engagement**: from the event logs (completion, resumption, return, child-initiated starts, independent use).
- **Satisfaction**: surveys in Korean after week 1 and at the end; ten parent interviews; interviews with the cohort's Ark
  Academy teachers.
- **Willingness to pay**: acceptance of the paid continuation offer within 7 days (SC-OUT-11); the survey's four price
  questions (SC-OUT-11b).
- **Cost**: the product's variable cost per active learner-month (SC-OUT-9).
- **Exposure outside the product**: the end survey asks whether the child met the assessed words elsewhere.

## Analysis (pinned code, OUT-I5)

- **Primary**: a mixed-effects logistic regression on item correctness with fixed effects for condition (taught or held
  out), test (pre or delayed) and their interaction, and random intercepts for child and word; the estimand is the
  interaction expressed as a difference in percentage points (marginal effects), with a 95 % interval by parametric
  bootstrap (2000 draws, fixed seed).
- **As built (OUT-2026-11-29, OUT-D15)**: the pinned analysis (`analysis/`, standard library only, exact arithmetic) computes the
  same estimand, the difference in percentage points between each child's gain on taught words and gain on held-out words, as the
  mean over the completers of that per-child difference, with a 95 % interval from a cluster bootstrap over children (2000 draws, a
  seed derived from the protocol and the snapshot). The mixed-effects regression and the multiple-imputation analysis are not built:
  they need a statistics library that the repository does not carry. The sensitivity analyses built are the paired t quantities, the
  estimate without the children whose guardians report outside exposure, the estimate by stratum, and one that counts the
  non-completers as no gain. Whether the pre-registration names the cluster bootstrap as primary or adds the mixed model before the
  lock is the owner's and the lead educator's choice (OUT-Q9); the protocol's `analysis.estimator` says which one is locked.
- **Sensitivity**: a paired t-test on the per-child gain difference; an analysis including non-completers with multiple
  imputation; an analysis excluding children whose guardians report exposure to assessed words outside the product; the
  speech-and-language-difference stratum reported separately.
- **Commercial**: the acceptance share with its Wilson 95 % interval; no claim beyond the cohort.
- **Missing data**: completers are the primary analysis set.
- **No interim analysis** of the learning endpoint or of willingness to pay. Safety is monitored continuously: a critical
  failure pauses the pilot until the owner decides.

## Threats to validity

- **Class exposure**: the children also attend Ark Academy classes; controlled by the choice of word sets and measured in
  the survey (OUT-D11).
- **Novelty**: two weeks favour novelty; return (SC-OUT-5) is reported per week as well as over the 14 days.
- **Selection**: Ark Academy's families are engaged, paying customers of an English academy; the results speak first for
  families like them, and the channel's own pull on willingness to pay is stated in the evidence package (OUT-D14).
- **Holidays**: Seollal and winter-vacation intensive classes change routines; assessments avoid the holidays, and lessons
  on holidays are allowed but not expected.
- **Recognition**: a doubtful transcript never counts as learned in the product (`001` TUT-I7), and in assessment it is
  scored by a blind educator.

## Ethics and data

Informed guardian consent under Korean law (PIPA, including the notice of processors and of transfers abroad), the
child's assent and the right to stop; data handling under `004-family` (FAM-D8, FAM-D11) and the redaction rules of
`005-safety`; the paid offer and every contact with families only on the owner's word; an ethics review before any
publication (OUT-Q2); no real child data in the repository.
