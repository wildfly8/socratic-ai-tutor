# Pilot protocol (draft for pre-registration)

**Owner**: `008-outcomes` · **Status**: draft; locked by OUT-I1 before the first enrollment · **Last amended**: 2026-11-27 (OUT-2026-11-27)

## Aim and hypotheses

Does a voice-first AI tutor help five-year-olds learn and retain new English vocabulary through short, scaffolded
conversations, and will children and families use it?

- **H1 (primary)**: at the delayed post-test, the receptive gain on taught words exceeds the gain on held-out words by at
  least 20 percentage points.
- **H2**: the same holds for expressive items (at least 15 points).
- **H3**: the acceptance criteria SC-OUT-1, SC-OUT-3, SC-OUT-5 and SC-OUT-6 are met ([acceptance-criteria.md](./acceptance-criteria.md)).

## Design

Within-subject, counterbalanced: twelve assessed words in two sets of six (A and B, balanced for difficulty by educators,
`003` CUR-D1); each child is taught one set and the other is held out; assignment from a block-randomized list (blocks of
four) generated with a recorded seed and locked with this protocol (OUT-I3). A third set (C) is taught but not assessed,
and is the only content of lessons during the delay window.

## Participants

40 children enrolled (target ≥ 30 completers), aged 4½ to 6, in the US, comfortable in English. A guardian gives verifiable
consent with the `core` and `research` scopes (`004-family`); the child gives assent through a short scripted question and
can stop at any time. Children with speech or language differences are welcome and reported as a separate stratum.
Recruitment and incentives: OUT-Q1.

## Procedure (proposed dates, Pacific time, OUT-Q5)

| When | Step |
|---|---|
| by 2027-01-08 | Release gate passed (`007`); this protocol locked; consent flows verified; legal review done |
| 2027-01-11 – 01-15 | Enrollment, onboarding, pre-test of all twelve assessed words (day 0) |
| 2027-01-18 – 01-31 | Teaching window (days 1–14): lessons of the taught set with reviews, then set C; free use within the daily limit; no reminders to the child |
| 2027-02-01 – 02-02 | Immediate post-test (day 15) |
| 2027-02-01 – 02-07 | Delay window: lessons of set C only; assessed words concealed (OUT-P1) |
| 2027-02-08 – 02-10 | Delayed post-test (each word at least 7 days after its last exposure, OUT-I4); end-of-pilot survey; optional interview |
| by 2027-02-17 | Snapshot frozen, analysis run, acceptance decision recorded (OUT-I5) |

## Measures

- **Receptive**: for each assessed word, two four-picture sets (assessment pictures only); the assessor asks "Which picture
  shows *brave*?"; correct or not. The assessor says every assessed word at every test, for taught and held-out words
  alike.
- **Expressive**: the assessor gives the word's description ("What do we call someone who tries even when they're
  scared?"); the child's answer is scored by the matcher, and an educator blind to condition spot-checks 20 %.
- **Use and engagement**: from the event logs (completion, resumption, return, child-initiated starts, independent use).
- **Satisfaction**: surveys after week 1 and at the end; ten interviews.

## Analysis (pinned code, OUT-I5)

- **Primary**: a mixed-effects logistic regression on item correctness with fixed effects for condition (taught or held
  out), test (pre or delayed) and their interaction, and random intercepts for child and word; the estimand is the
  interaction expressed as a difference in percentage points (marginal effects), with a 95 % interval by parametric
  bootstrap (2000 draws, fixed seed).
- **Sensitivity**: a paired t-test on the per-child gain difference; an analysis including non-completers with multiple
  imputation; the speech-and-language-difference stratum reported separately.
- **Missing data**: completers are the primary analysis set.
- **No interim analysis** of the learning endpoint. Safety is monitored continuously: a critical failure pauses the pilot
  until the owner decides.

## Ethics and data

Informed guardian consent, the child's assent and the right to stop; data handling under `004-family` (FAM-D8) and the
redaction rules of `005-safety`; an ethics review before any publication (OUT-Q2); no real child data in the repository.
