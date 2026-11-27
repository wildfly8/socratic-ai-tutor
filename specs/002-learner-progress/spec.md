# Context: Learner progress

**Spec**: `specs/002-learner-progress` · **Code**: LRN · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-11-27 (LRN-2026-11-27: context created for the January 2027 MVP proposal)

## 1. Boundary

- **Purpose**: The learner's long-term state: which words the child has met, practised and mastered, derived only from
  the evidence of lessons, and which words are due for review. Users: `001-tutoring` (lesson assembly), the guardian
  (the progress view in the parent portal).
- **In scope**: the `LearnerProgress` aggregate; intake of the evidence published by `001` (idempotent, order
  independent); the mastery rule; the review schedule (Leitner boxes); the due-review query; the guardian's progress view
  (words met and mastered, no scores, no rankings); purge on deletion.
- **Out of scope**: lesson decisions → `001-tutoring`; words and plans → `003-curriculum`; consent and deletion decisions
  → `004-family`; assessments and outcome metrics → `008-outcomes` (learning is measured there, not inferred from progress).
- **Owns**: code `src/arkacademy/progress/{domain,application,adapters}`; data: schema `progress` (`evidence`,
  `word_state`, `processed_events`); the evidence consumer; the progress screen in `web/`; supporting files
  [invariants.md](./invariants.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Learner | The child, as `LearnerId` (`004`'s `ChildId`) |
| Evidence | A fact from a lesson about one word: *introduction* (the word's `Elicit` was resolved: answered after `h` hints, or revealed) or *recall* (a `Check`: *independent* with no hint, *supported* with hints, *failed* when revealed) |
| Word state | `Unseen`, `Introduced`, `Practicing`, `Mastered`, derived from the evidence |
| Box, interval | Leitner box 1–5 of a word and its review interval: 0, 1, 2, 4, 7 days |
| Due | A word whose next review time has come |
| Canonical order | Evidence sorted by `(occurredAt, eventId)`; the state is a fold in this order |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Downstream, conformist to the session events (evidence); supplier of the due-review query | `001` contracts/session-events.md (`tutoring.evidence`); `progress.contracts.DueReviews` |
| `003-curriculum` | Conformist to `ItemRef` (progress is kept per item, across item versions) | `curriculum.contracts.ItemRef` |
| `004-family` | Customer of the child gate (every evidence write takes its share lock, FAM-P1); conformist to `ChildId`; consumer of the deletion event | `family.contracts.ChildGate`, `family.deletion` |
| `009-platform` | Customer of the outbox relay, database, telemetry and deploy | `platform.outbox`, `platform.db` |

## 3. Current model (as of 2026-11-27)

Proposed; nothing is built.

### User scenarios and acceptance

1. **Evidence becomes state (P1).** After a lesson in which the child discovered "brave" and later recalled it without a
   hint, "brave" is `Practicing` in box 2 and due again in one day. `LRN-I1` property tests; GS-LEARN-03.
2. **Mastery takes two days (P1).** Independent recall in two sessions on two different days makes a word `Mastered`;
   two recalls on the same day do not. `LRN-I2`.
3. **Redelivery and reordering change nothing (P1).** The outbox relay delivers an evidence event twice and out of order;
   the state is the same as with one in-order delivery. `LRN-P1`.
4. **Due words come back (P2).** The next lesson's assembly asks for at most two due words, most overdue first. Unit
   test of the query.
5. **The guardian sees progress (P3).** The progress view lists words met and mastered with the date each was met; no
   scores, comparisons or streaks.

### Requirements

- **FR-LRN-1**: evidence arrives from `tutoring.evidence` through the outbox relay, at least once and in any order; each
  event is applied in one transaction with its `processed_events` row and the child gate's share lock (FAM-P1); a learner
  whose consent is not active gets nothing applied.
- **FR-LRN-2**: a word's state, box and next review time are a pure function of the learner's evidence for that word in
  canonical order (LRN-D1, LRN-I1).
- **FR-LRN-3**: the mastery rule LRN-D2; the schedule LRN-D3.
- **FR-LRN-4**: `due_reviews(learner, limit=2)` returns introduced words whose next review time has passed, most overdue
  first, excluding words of published plans the learner has not met.
- **FR-LRN-5**: on `family.deletion` the learner's evidence, state and processed rows are purged; evidence redelivered
  afterwards is dropped by the gate check.
- **FR-LRN-6**: the progress view shows words met (and when) and words mastered; nothing else about performance.

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `LearnerProgress` | LRN-I1 | The stored word state equals the fold of the evidence set in canonical order (idempotent, order independent) |
| `LearnerProgress` | LRN-I2 | `Mastered` only with independent recall in two sessions on two days, the latest recall independent |
| `LearnerProgress` | LRN-I3 | Boxes stay in 1–5 and the next review time is the last evidence time plus the box's interval |
| Outbox, relay, consumer, child gate | LRN-P1 | Each evidence event takes effect at most once, eventually once while consent is active, never after revocation or deletion |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| LRN-D1 | The state is a fold of the evidence set in canonical order; the incremental path is taken only for evidence later than everything stored, otherwise the word is recomputed | Idempotent and order-independent by construction, so at-least-once, unordered delivery is safe; an order-sensitive incremental update was rejected (LRN-I1's CTI) |
| LRN-D2 | `Mastered` = independent recall in ≥ 2 sessions on ≥ 2 distinct local days, and the latest recall independent; a later supported or failed recall demotes | Spacing evidence (research R7 of `001`); a single lesson's success is not mastery |
| LRN-D3 | Leitner boxes 1–5 with intervals 0, 1, 2, 4, 7 days; independent recall moves up one box, failed recall back to box 1, supported recall keeps the box | Simple, explainable spacing for daily-use children; tuned later from pilot data (LRN-Q1) |
| LRN-D4 | Progress is kept per curriculum item (all versions of a word together) | A corrected item version must not reset a child's progress |

### Success criteria and measurements

- **SC-LRN-1**: evidence is applied within 60 s of its lesson event (p95) in the pilot.
- **SC-LRN-2**: no evidence is lost: every published evidence id is applied or dropped for a recorded consent reason (a
  nightly audit compares the outbox with `processed_events`).
- **SC-LRN-3**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `progress/domain`.

## 4. Open questions and pending owner decisions

- **LRN-Q1**: review intervals and whether supported recall should move a box · owner and lead educator · blocks nothing
  (defaults ship).

## 5. History (newest first)

- **2026-11-27** · LRN-2026-11-27 context created · owner request (2026-11-27), as for `001-tutoring` · boundary, model,
  invariants LRN-I1 to LRN-I3 and LRN-P1 with their proofs and evidence, decisions LRN-D1 to LRN-D5 · proposed (no code)
