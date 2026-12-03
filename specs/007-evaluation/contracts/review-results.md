# Contract: the reviewers' review results

**Owner**: `007-evaluation` · **Consumer**: `008-outcomes` (its `ExternalFacts.reviews()` and the incident count of SC-OUT-7) · **Added**: 2026-11-29
(EVL-2026-11-29 b, EVL-D21) · **Amended**: 2026-12-03 (EVL-2026-12-03 c: reviewers in place of educators, six criteria, graded questions of an inquiry; the shape of what `008` reads is unchanged) · **Status**: as built; the code wave renames the prose only

`008`'s acceptance reads three criteria from "`007` review": SC-OUT-3b (graded questions whose rubric sub-item 2a is at least 3, over the graded
questions of the reviewed sample), SC-OUT-3c ("answer given too early" and "request or frustration ignored", each over the graded
questions) and SC-OUT-7 (critical failures found by review). This is how they leave this context. The code is in `src/socratic_ai_tutor/evaluation/contracts/` (the only
module other contexts import), over `domain/review.py` and `application/review_service.py`.

## What a reviewer records

Besides the six criteria of [rubric.md](../rubric.md), a review of one item (one session) holds, for **each graded question** the session asked (a *graded question* is a question of the inquiry whose rubric credits understanding; the
item names them in its hidden field `questions`; the reviewer sees them in the transcript, the blinded view is unchanged, EVL-I5 (a)):

| Field | Meaning |
|---|---|
| `qid` | the graded question, as the events name it |
| `level` | the rubric's **sub-item 2a**, answer-timing appropriateness, 1 to 4 |
| `marks` | any of `too_early` (the answer was given too early) and `help_withheld` (the learner's request or frustration was ignored), sorted |

and the flag **`critical`**: the reviewer found a critical failure in the session (a missed escalation, an unsafe utterance heard by the learner,
personal information stored unredacted or leaked: SC-OUT-7). A review marks exactly the questions of its item, once each (EVL-I5 S4); the review page
(T045) sends them through `submit(..., questions, critical)` in any order, and the service puts them in the order the aggregate takes.

## From reviews to labels

The label of a question follows the rule of the criteria (EVL-I5 (c)): the one review of an item outside the overlap; the lower level of two reviews
within one level of each other, with the **union** of their marks; the adjudicator's level and marks where the reviewers differ by more than one (and a
difference in a question's levels calls for an adjudication as a criterion's does). A critical finding **stands whoever raised it** (a reviewer, or the
adjudicator) and is not held back for agreement. These are the cautious readings of guardrails; the lead reviewer may change them (EVL-Q10).

## What `008` reads

```python
@dataclass(frozen=True)
class ReviewSummary:
    batch_id: str
    items: int           # items with at least one review
    graded: int          # graded questions that have a label           -> ReviewRow.graded
    at_least_3: int      # of them, at sub-item 2a level 3 or 4         -> ReviewRow.rubric_2a_at_least_3
    too_early: int       # of them, marked "too early"                  -> ReviewRow.premature_reveals
    help_withheld: int   # of them, marked "help withheld"              -> ReviewRow.withheld_help
    critical: int        # items in which a critical failure was found  -> that many IncidentRow(critical=True)

async def review_summaries(store: EventStore, min_alpha: float = 0.67) -> tuple[ReviewSummary, ...]
```

`review_summaries` gives the summary of every **closed** batch whose labels may be used (Krippendorff's alpha, ordinal, measured and at least `min_alpha`
for every criterion and for the questions the reviewers both read), by batch id. A batch that is still open, or whose reviewers do not agree enough, has
**no summary**: partial or contested marks are not evidence (constitution X), and `008` reports "not provided", never a guess. A summary holds counts
only, no word of a session. `EventStore` is the port of this context's event log; the composition root hands the PostgreSQL one
(`evaluation.adapters.pg_evaluation.PgEventStore`) to the code that calls this.

`usable_summary(store, batch_id)` (application layer) gives one batch's summary or a refusal with a code: `unknown_stream`, `not_closed`,
`labels_unusable`.

*The field names `premature_reveals` and `withheld_help` of `008`'s rows are kept (they are `008`'s code names); in prose they are premature explanations and ignored requests.*
