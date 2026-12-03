# Pilot protocol (draft for pre-registration)

**Owner**: `008-outcomes` · **Status**: draft; locked by OUT-I1, on the owner's word, before the first enrollment; every number, threshold and date here is a proposal or a placeholder for the owner and the lead reviewer to ratify (OUT-Q3, OUT-Q5) · **Last amended**: 2026-12-03 (OUT-2026-12-03 b: the protocol for a pilot with volunteer adult learners; the Korean pilot, its calendar and the partner's families withdrawn; before: OUT-2026-11-29 b: the second receptive set is an open question, OUT-Q13; OUT-2026-11-29: the Analysis section says what the pinned analysis computes; 2026-11-27, OUT-2026-11-27 c)

## Aim and hypotheses

Does a voice-first Socratic AI tutor help adult learners understand claims from the owner's essays better, retain that understanding, and come back, with questions the tutor never states as the control?

- **H1 (primary)**: at the delayed post-test, the gain on the `choice` questions of taught items exceeds the gain on those of held-out items by at least 20 percentage points (proposed).
- **H2**: the same holds for `explain` questions, scored as the share of the claim's rubric elements found in the learner's own words (at least 15 points, proposed; OUT-Q18).
- **H3**: the acceptance criteria SC-OUT-1, SC-OUT-3, SC-OUT-5 and SC-OUT-6 are met ([acceptance-criteria.md](./acceptance-criteria.md)).
- **H4 (commercial)**: *withdrawn 2026-12-03* with the willingness-to-pay test (OUT-D12): the pilot makes no offer and measures no price.

## Design

Within-subject, counterbalanced: two sets of assessed items, A and B (claims of published inquiries of `003`, each with its assessment questions, `choice` and `explain`, with options, rubric elements and concealed terms; six claims each in the draft, two `choice` questions and one `explain` question per claim, balanced for difficulty by the reviewers, OUT-Q20); each learner is taught the inquiries behind one set
and the other is held out; assignment from a block-randomized list (blocks of four) generated with a recorded seed and locked with this protocol (OUT-I3). A third set (C) of inquiries is taught but not assessed, and is the only content of sessions during the delay window. The sets are disjoint in inquiries and claims, and the claims of a held-out item have specific concealed terms, so that the tutor can be confined (OUT-P1, OUT-D28, OUT-Q20): **the tutor never teaches a held-out inquiry and never states a held-out question, its claim or its concealed terms**. The volunteers are asked in the consent not to study, look up or discuss the assessed topics, or ask another assistant about them, until the delayed post-test (OUT-D11).

## Participants

About 40 volunteer adult learners enrolled (target ≥ 30 completers; proposed, OUT-D3), 18 and over (the age band is declared, never a birth date), who can follow a conversation in English (self-declared, checked at enrollment). Each consents for themselves, with the `core` and `research` scopes, under the applicable law of their jurisdiction, after reading the AI notice and the list of processors and countries (`004-family`); they can stop at any time. People with speech or language differences are welcome and reported as a separate stratum. Minors are not in the
pilot unless the owner decides otherwise (OUT-Q10). Who is invited, by whom and how is the owner's choice (OUT-Q1); the incentive is the owner's (their decision of 2026-11-27 for the earlier pilot, free use and a small thank-you for completing the tests, nothing tied to any offer, is to be re-confirmed); the learners' jurisdiction or jurisdictions and the legal review are OUT-Q19. **Nothing is sent to anyone, and no one is enrolled, before the owner's word.**

## Procedure (days relative to each learner's enrollment; every calendar date and blackout day is the owner's, OUT-Q5)

| When | Step |
|---|---|
| Before the first enrollment | Release gate passed (`007`); this protocol locked (the owner's word); consent flows verified end to end with the final processor disclosure; the legal review done (OUT-Q19); the owner says go |
| Day 0 | Enrollment, onboarding, pre-test of all assessed items |
| Days 1–14 | Teaching window: sessions of the taught set's inquiries with reviews, then set C; free use within the learner's own daily limit; no reminders or notifications to the learner |
| Day 15 | Immediate post-test |
| From day 15 until the delayed post-test | Delay window: sessions of set C only; assessed items concealed (OUT-P1) |
| At least 7 days after the last exposure of each assessed item (OUT-I4) | Delayed post-test; end-of-pilot survey; optional interview |
| After the delayed tests | Snapshot frozen, analysis run, acceptance decision recorded (OUT-I5) |

Blackout days are an owner-defined list of dates on which no assessment is scheduled (the holidays of the volunteers' regions); the earlier calendar around the Korean Seollal holiday is withdrawn.

## Measures

- **Choice questions (primary)**: for each assessed claim, two in the draft (`questions_per_claim`, OUT-Q13), as `003` publishes them (`AssessmentQuestion` of format `choice`: a stem and options, exactly one of which holds); grader-free, scored 1 when the option that holds is chosen (by voice or by typing) and 0 otherwise; assessment-only wording, never a lesson's guiding question (OUT-D2); asked the same way at every test, for taught and held-out items alike. The stem never states the concealed terms of the claim; the options may (CUR-D6, OUT-I2).
- **Explain questions (secondary)**: for each assessed claim, one in the draft (OUT-Q13), an `AssessmentQuestion` of format `explain` with its rubric elements, answered in the learner's own words by voice or by typing and scored as the share of the claim's rubric elements that the deterministic term matcher finds (the matcher `001` reads understanding with); a reviewer blind to condition scores 20 % of the answers and every answer whose match is doubtful or whose transcript is graded doubtful (from the assessment audio retained for scoring under the `research` scope, on the owner's word). The stem never states the concealed terms of the claim (OUT-I2).
- **Use and engagement**: from the event logs (completion, resumption, return, independent articulation).
- **Satisfaction**: surveys after week 1 and at the end; ten learner interviews. The wording is the owner's (OUT-D20).
- **Cost**: the product's variable cost per active learner-month (SC-OUT-9; owner-defined placeholders).
- **Exposure outside the product**: the end survey asks whether the learner looked up or discussed the assessed topics, or asked another assistant about them.

## Analysis (pinned code, OUT-I5)

- **Primary**: a mixed-effects logistic regression on the correctness of `choice` questions with fixed effects for condition (taught or held out), test (pre or delayed) and their interaction, and random intercepts for learner and claim; the estimand is the
  interaction expressed as a difference in percentage points (marginal effects), with a 95 % interval by parametric
  bootstrap (2000 draws, fixed seed).
- **As built (OUT-2026-11-29, OUT-D15)**: the pinned analysis (`analysis/`, standard library only, exact arithmetic) computes the
  same estimand, the difference in percentage points between each learner's gain on taught items and gain on held-out items, as the
  mean over the completers of that per-learner difference, with a 95 % interval from a cluster bootstrap over learners (2000 draws, a
  seed derived from the protocol and the snapshot). The mixed-effects regression and the multiple-imputation analysis are not built:
  they need a statistics library that the repository does not carry. The sensitivity analyses built are the paired t quantities, the
  estimate without the learners who report outside exposure, the estimate by stratum, and one that counts the
  non-completers as no gain. Whether the pre-registration names the cluster bootstrap as primary or adds the mixed model before the
  lock is the owner's and the lead reviewer's choice (OUT-Q9); the protocol's `analysis.estimator` says which one is locked. The score of a question is a number in [0, 1]: 0 or 1 for a `choice` question, the share of the claim's rubric elements that the matcher finds for an `explain` question (OUT-Q18); the primary endpoint is computed on `choice` questions and the secondary on `explain` questions.
- **Sensitivity**: a paired t-test on the per-learner gain difference; an analysis including non-completers with multiple
  imputation; an analysis excluding learners who report outside exposure to assessed topics; the speech-and-language-difference stratum reported separately.
- **Missing data**: completers are the primary analysis set.
- **No interim analysis** of the learning endpoint. Safety is monitored continuously: a critical
  failure pauses the pilot until the owner decides (OUT-Q14).
- *(The commercial analysis, the acceptance share with its Wilson interval, is withdrawn with OUT-D12.)*

## Threats to validity

- **Outside exposure**: adult learners can search the web or ask another assistant about the assessed topics; controlled by the choice of topics, by the request in the consent and measured in the survey (OUT-D11); the sensitivity analysis excludes those who report it. The pre-test itself shows the held-out questions, and the options of a `choice` question may state the held-out claim (CUR-D6; the same for taught and held-out items), so it may prompt a learner to look them up: the same request covers it.
- **Novelty**: two weeks favour novelty; return (SC-OUT-5) is reported per week as well as over the 14 days.
- **Selection**: the volunteers are a self-selected, engaged group of adults who chose to learn this way; the results speak first for
  learners like them, and this is stated in the evidence package (OUT-D14).
- **Prior knowledge**: learners differ in what they already know of the topics; the pre-test measures it and the within-subject difference cancels it.
- **Calendar**: holidays and busy periods change routines; assessments avoid the owner's blackout days (OUT-Q5), and sessions on holidays are allowed but not expected.
- **Recognition**: a doubtful transcript never counts as understood in the product (`001` TUT-I7), and in assessment it is scored by a blind reviewer.

## Ethics and data

Informed consent of the adult learner for themselves, with the right to stop at any time, under the applicable law of the learner's jurisdiction; legal review before any real learner (OUT-Q19); data handling under `004-family` (the processor disclosure, the AI notice, deletion) and the redaction rules of
`005-safety`; every contact and any sharing of a learner's data or recording only on the owner's word; an ethics review before any
publication (OUT-Q2); no real learner data in the repository.
