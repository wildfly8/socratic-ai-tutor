# Context: Learner progress

**Spec**: `specs/002-learner-progress` · **Code**: LRN · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-12-03 (LRN-2026-12-03: REMOVED the group-practice relation and the former partner's mentions; before: LRN-2026-11-29: `004`'s real gate under the stores, `003`'s types, the two `ProgressView`s reconciled)

## 1. Boundary

- **Purpose**: The learner's long-term state: which words the child has met, practised and mastered, derived only from
  the evidence of lessons (and, for mastery, only from confidently heard, independent recall), and which words are due for
  review; and the guardian's progress reports, which state only what that evidence shows. Users: `001-tutoring` (lesson
  assembly), the guardian (the progress view and the weekly report in the parent portal, in Korean for the pilot).
- **In scope**: the `LearnerProgress` aggregate; intake of the evidence published by `001` (idempotent, order
  independent); the mastery rule; the review schedule (Leitner boxes); the due-review query; the guardian's progress view
  and weekly report (words met, recalled on their own and mastered, lessons and minutes; no scores, rankings or claims about
  feelings or attention); purge on deletion.
- **Out of scope**: lesson decisions → `001-tutoring`; words and plans → `003-curriculum`; consent and deletion decisions
  → `004-family`; assessments and outcome metrics → `008-outcomes` (learning is measured there, not inferred from progress).
- **Owns**: code `src/socratic_ai_tutor/progress/{domain,application,adapters}`; data: schema `progress` (`learner`, `evidence`,
  `lessons`, `word_state`, `reports`, `processed_events`); the evidence consumer; the progress screen in `web/`; supporting files
  [invariants.md](./invariants.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Learner | The child, as `LearnerId` (`004`'s `ChildId`) |
| Evidence | A fact from a lesson about one word: *introduction* (the word's `Elicit` was resolved: answered after `h` hints, or revealed) or *recall* (a `Check`: *independent* with no hint and a confident grade, *unverified* with no hint but a doubtful grade, *supported* with hints, *failed* when revealed) |
| Guardian report | An immutable snapshot of the progress view at a cut-off version: words met, recalled on their own, mastered; lessons and minutes. Fixed templates, no model text (LRN-D6) |
| Word state | `Unseen`, `Introduced`, `Practicing`, `Mastered`, derived from the evidence |
| Box, interval | Leitner box 1–5 of a word and its review interval: 0, 1, 2, 4, 7 days |
| Due | A word whose next review time has come |
| Canonical order | Evidence sorted by `(occurredAt, eventId)`; the state is a fold in this order |
| Version | The number of facts applied to a learner's progress, evidence and lesson facts alike, without gaps; the cut-off of a report (LRN-D8) |
| Lesson fact | A closed lesson from `tutoring.lifecycle`: completed or ended, with its active seconds and its local day (`Life` of LRN-I4) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Downstream, conformist to the session events (evidence); supplier of the due-review query | `001` contracts/session-events.md (`tutoring.evidence`, `tutoring.lifecycle`); `progress.contracts.ProgressPort` (`DueReviews` is its other name) |
| `003-curriculum` | Conformist to `ItemRef` (progress is kept per item, across item versions); reads the words' labels for the guardian's text; converts its `ProgressView` into the one `next_plan` takes (LRN-D12) | `curriculum.contracts.ItemRef`, `curriculum.contracts.WordLabels`, `curriculum.contracts.ProgressView` |
| `004-family` | Customer of the child gate (every evidence write takes its share lock, FAM-P1); conformist to `ChildId`; a manifest of the deletion job (`PurgeTarget`) | `family.contracts.ChildGate`, `GateToken`, `PurgeTarget`, `family.deletion` |
| `009-platform` | Customer of the outbox relay, database, telemetry and deploy | `platform.outbox`, `platform.db` |

## 3. Current model (as of 2026-11-29)

Proposed. Built (LRN-2026-11-28): the `LearnerProgress` aggregate and its fold (`progress/domain`), the intake of the tutoring
events, the evidence consumer with the child gate's share lock, the due-review query and progress view, the guardian report with
its fixed Korean and English templates and the two nightly audits (`progress/application`), the published contracts
(`progress/contracts`), an in-memory store and a PostgreSQL store with its migration (`progress/adapters`), with the evidence of
LRN-I1 to LRN-I4 and LRN-P1 (property, unit, integration, 18 curated mutants, mutmut). Since LRN-2026-11-29 the gate is `004`'s real
one (`family.contracts.ChildGate` and `GateToken`, read by the family storage in a transaction held around the store's own, and tested
on PostgreSQL), the item references and the words' labels are `003`'s, the two `ProgressView` types meet in
`ProgressView.for_curriculum`, progress is an entry of the family deletion job (`ProgressPurgeTarget`), and the nightly audits read
every learner through a role that bypasses row-level security. Not built: the registration of the
consumer with the outbox relay (the relay of `009` does not exist yet), the
weekly job's schedule and its delivery on the guardian's channel, the progress screen in `web/`, and the lessons and minutes of
a report until `001` publishes the active time (LRN-Q3).

### User scenarios and acceptance

1. **Evidence becomes state (P1).** After a lesson in which the child discovered "brave" and later recalled it without a
   hint, "brave" is `Practicing` in box 2 and due again in one day. `LRN-I1` property tests; GS-LEARN-03.
2. **Mastery takes two days (P1).** Independent recall in two sessions on two different days makes a word `Mastered`;
   two recalls on the same day do not. `LRN-I2`.
3. **Redelivery and reordering change nothing (P1).** The outbox relay delivers an evidence event twice and out of order;
   the state is the same as with one in-order delivery. `LRN-P1`.
4. **Due words come back (P2).** The next lesson's assembly asks for at most two due words, most overdue first. Unit
   test of the query.
5. **The guardian sees progress (P2).** The progress view and a weekly report (Korean for the pilot's families) list
   words met (with the date), words recalled on their own and words mastered, and the week's lessons and minutes; no
   scores, comparisons, streaks or statements about how the child felt. `LRN-I4`; GS-LEARN-04.
6. **A doubtful answer is not reported as learned (P1).** A check answered correctly but heard doubtfully is unverified
   recall: the word shows as met, not as recalled on its own, and it does not count toward mastery (the state and the box
   stay as they were: LRN-D2).
   `LRN-I2`, `LRN-I4`; GS-ASR-04.

### Requirements

- **FR-LRN-1**: evidence arrives from `tutoring.evidence`, and closed lessons from `tutoring.lifecycle`, through the outbox
  relay, at least once and in any order; each event is applied in one transaction with its `processed_events` row and the child
  gate's share lock (FAM-P1); a learner whose consent is not active gets nothing applied (the drop is recorded, without the
  learner).
- **FR-LRN-2**: a word's state, box and next review time are a pure function of the learner's evidence for that word in
  canonical order (LRN-D1, LRN-I1).
- **FR-LRN-3**: the mastery rule LRN-D2 (only independent, confidently heard recall counts); the schedule LRN-D3.
- **FR-LRN-4**: `due_reviews(learner, limit=2)` returns introduced words whose next review time has passed, most overdue
  first, excluding words of published plans the learner has not met; none for a learner whose consent is not active; each
  word carries the version of the item the child last met (progress is kept per item, LRN-D4).
- **FR-LRN-5**: on `family.deletion` the learner's evidence, state and processed rows are purged; evidence redelivered
  afterwards is dropped by the gate check.
- **FR-LRN-6**: the progress view and the weekly report show words met (and when), words recalled on their own and words
  mastered, and lessons and active minutes (of the report's period: the week; LRN-D8); nothing else about performance and nothing about feelings, attention or other
  children; rendered from typed fields by fixed Korean and English templates, never by a model (LRN-D6, LRN-I4).
- **FR-LRN-7**: a report is served only to a guardian of that child, through `004-family`'s portal and its notification
  channel, under the guardian scope of `009-platform` PLT-P2.

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `LearnerProgress` | LRN-I1 | The stored word state equals the fold of the evidence set in canonical order (idempotent, order independent) |
| `LearnerProgress` | LRN-I2 | `Mastered` only with independent, confidently heard recall in two sessions on two days, the latest verified recall independent |
| `LearnerProgress` | LRN-I3 | Boxes stay in 1–5 and the next review time is the last evidence time plus the box's interval |
| `LearnerProgress` | LRN-I4 | Every guardian report states exactly what the evidence at its cut-off shows, and nothing else: no unverified recall as learned, no feelings, attention, comparisons or model text |
| Outbox, relay, consumer, child gate | LRN-P1 | Each evidence event takes effect at most once, eventually once while consent is active, never after revocation or deletion |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| LRN-D1 | The state is a fold of the evidence set in canonical order; the incremental path is taken only for evidence later than everything stored, otherwise the word is recomputed | Idempotent and order-independent by construction, so at-least-once, unordered delivery is safe; an order-sensitive incremental update was rejected (LRN-I1's CTI) |
| LRN-D2 | `Mastered` = independent (confidently heard) recall in ≥ 2 sessions on ≥ 2 distinct local days, and the latest verified recall independent; a later supported or failed recall demotes; an unverified recall neither promotes nor demotes (amended LRN-2026-11-27 b) | Spacing evidence (research R7 of `001`); a single lesson's success is not mastery; a doubtful answer is not evidence either way (`001` TUT-D7, constitution X) |
| LRN-D3 | Leitner boxes 1–5 with intervals 0, 1, 2, 4, 7 days; independent recall moves up one box, failed recall back to box 1, supported and unverified recall keep the box | Simple, explainable spacing for daily-use children; tuned later from pilot data (LRN-Q1) |
| LRN-D4 | Progress is kept per curriculum item (all versions of a word together) | A corrected item version must not reset a child's progress |
| LRN-D6 | Guardian reports are immutable snapshots of typed fields rendered by fixed templates (Korean and English); no model writes or rephrases them; intake drops `frus` and every classification, so no feeling, attention or perception value can reach a report | "Never fabricate student learning progress" (owner's analysis, 2026-11-27); a report must be auditable by recomputation (LRN-I4, SC-LRN-4). A friendly model-written summary was rejected: its claims could not be checked against the evidence |
| LRN-D8 | A report's cut-off is the learner's **applied version**: every fact applied (an evidence record or a lesson fact) takes the next number, 1, 2, 3 without gaps, and a report states what the facts up to its version show. `Life` is the closed lessons (`SessionClosed@v1`: completed or ended, with its active seconds); a report has an optional period (a week, Monday to Sunday) that limits the lessons and minutes, while the word lists are cumulative and dated | The model's "highest applied evidence key" does not name a set once evidence arrives out of order: a late record with a smaller key joins "the evidence up to the cut-off" after the report was rendered, and the nightly re-render (SC-LRN-4) would disagree with an honest report. A version names the set exactly. `001` does not publish the active time of a lesson yet (LRN-Q3) |
| LRN-D9 | The consumer asks the child gate in every transaction and keeps no token; a drop for lack of consent is recorded without the learner; `processed_events` keeps one row per event, the latest outcome, an applied row never replaced; the learner's local day is computed in a configured zone (default `Asia/Seoul`) | FAM-P1: nothing about a child is written after consent ends; an event dropped during a revocation and delivered again under a new consent must be applied and audited as applied; the day boundaries of mastery follow the family's calendar (LRN-Q4) |
| LRN-D11 | The child gate reaches the stores through `GateAccess` (`share`, `read`), which `adapters/family.py` makes of `family.contracts.ChildGate.token`, read by the family storage in a transaction of the gate's own. A write transaction holds the gate row shared from before the store's own transaction begins until after it has committed (one thread holds it: a block that is cancelled, or never left, lets it go, after `max_hold_s` at the latest, and the token is then not current, so that the repository refuses to write under it); a read takes its token in a transaction that ends at once. The repository asks the token again before it writes (for the learner, with consent and the scope `core`). The store's connection holds privileges on the schema `progress` and on nothing else | The gate's methods are synchronous and take the caller's `Tx`, the stores are asynchronous on asyncpg, and no context reads or writes another's schema: reading `family.child_gate` through progress's own connection (T036 as first written, which needed an `UPDATE` privilege on the gate's table for `FOR SHARE`) was rejected; a token kept from one batch to the next is FAM-P1's counterexample to induction |
| LRN-D12 | `progress.contracts.ProgressView` (words with their state and schedule: what `ProgressPort.progress_view` returns) and `curriculum.contracts.ProgressView` (ids only: what `CurriculumPort.next_plan` takes) stay two types, each in its own context's language, and `progress.contracts.ProgressView.for_curriculum(completed_plans)` is the conversion: the introduced items are the words with evidence, and the completed plans are named by the caller, because progress sees words and not plans (`001` knows the plan of every lesson it closed `Completed`). `ItemRef` is `curriculum.contracts.ItemRef`; the words' labels are read through `curriculum.contracts.WordLabels` (CUR-D19), and a text is not made for a word the curriculum does not know | One shared type would give progress the plan ids it cannot know, or give the curriculum the states and times of a child (its type is "ids only, no child data"); keeping completed plans here needs the plan id on `SessionClosed@v1` and a new fact in `Life` (LRN-I4), a change of `001`'s contract for what its own store holds. Answers CUR-Q7 |
| LRN-D13 | Deletion is an entry of `004`'s purge job, not a subscriber of its own: `ProgressPurgeTarget` (`schema = "progress"`) runs `EvidenceConsumer.handle_deletion` and raises `PurgeRefused` unless the gate says `Deleted` (S4), so that the job keeps the schema for its next run instead of recording a purge that did not happen; the purge is idempotent. The nightly audits read the learners and the processed rows through `connect_audit`, the connection of a role that bypasses row-level security; the application's connection is bound to one learner | FAM-D10 asks every context to register a `PurgeTarget`; a purge on the word of a message alone would destroy a child's progress; row-level security hides every learner from a connection that names none |
| LRN-D7 | Weekly report for each child on the guardian's channel (`004-family`; KakaoTalk or SMS with a portal link in Korea), plus the always-current portal view | Korean parents expect regular progress notes from an academy; the channel carries a link, not the content (privacy) |

### Success criteria and measurements

- **SC-LRN-1**: evidence is applied within 60 s of its lesson event (p95) in the pilot.
- **SC-LRN-2**: no evidence is lost: every published evidence id is applied or dropped for a recorded consent reason (a
  nightly audit compares the outbox with `processed_events`).
- **SC-LRN-3**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `progress/domain`.
- **SC-LRN-4**: every guardian report re-renders identically from the stored evidence at its cut-off in the nightly audit
  (100 %).

## 4. Open questions and pending owner decisions

- **LRN-Q1**: review intervals and whether supported recall should move a box · owner and lead educator · blocks nothing
  (defaults ship).
- **LRN-Q2**: the weekly report's wording in Korean and English, and its day and time · owner and the lead
  educator · the templates ship with provisional wording (`application/templates.py`, golden texts in
  `tests/fixtures/progress/`), to be reviewed before any guardian sees one (FR-LRN-6).
- **LRN-Q3**: `001`'s `SessionClosed@v1` carried no active time, and its outbox rows for `tutoring.evidence` and
  `tutoring.lifecycle` carried no learner id; progress needs an additive optional `active_s` on `SessionClosed@v1` and the learner
  id on both rows · `001-tutoring` · **contract amended 2026-11-28** (TUT-2026-11-28: `active_s?` on `SessionClosed@v1`, `learner_id`
  on every outbox row); open until `001`'s code emits them; until then a close without `active_s` is dropped with its reason and no
  lesson or minute is reported, rather than invented.
- **LRN-Q4**: the time zone of a learner's "local day" (mastery needs two of them): `Asia/Seoul` for the pilot, a configuration
  value of the consumer · owner · blocks nothing.
- **LRN-Q5**: who supplies the plans a learner has completed to `CurriculumPort.next_plan` (LRN-D12): `001`, from the plan it pinned
  in every lesson it closed `Completed`; if `001` would rather progress kept them, `SessionClosed@v1` needs an additive optional plan
  id and `Life` a field · `001-tutoring` · blocks nothing in this context

## 5. History (newest first)

- **2026-12-03** · LRN-2026-12-03 REMOVED: the group-practice relation and the former partner's mentions · the owner's scope change of 2026-12-03 (`docs/socratic-pivot-2026-12-03.md`: one-on-one only; the classroom program withdrawn; the former partner removed) · the relations row for the withdrawn group context (evidence of a child's words in a live class) is deleted, and the weekly report's wording is reviewed by the owner and the lead educator, neutrally; LRN-I2 and every other invariant are unchanged, and nothing was ever consumed from the withdrawn context · recorded (no code)

- **2026-11-29** · LRN-2026-11-29 `004`'s real gate and `003`'s types · INTEGRATION 1, the coordinating session's brief (no new owner
  decision; no invariant weakened) · the stand-in `GateToken`, `ConsentStatus` and `ChildGate` are replaced by `family.contracts`' (LRN-D11),
  with the repository asking the token again before it writes (a strengthening of S2); `ItemRef`, `WordLabels` and the conversion of
  `ProgressView` (LRN-D12, answering CUR-Q7; `specs/003-curriculum` amended to say so); `ProgressPurgeTarget` and the audit
  connection (LRN-D13); T036a and T040 done, LRN-Q5; defects found by the swap and amended in this change: (1) a repository wrote under
  any token, because only the consumer looked at it: the stores now ask it (a lapsed hold of the gate refuses the write); (2) the
  stand-in gate had a lock-free read for the queries, but the real gate's only read is `FOR SHARE`: a read takes its token in a
  transaction that ends at once; (3) T036 as first written had the store read `family.child_gate` on its own connection and so need
  `UPDATE` on the gate's table; the family storage reads it under its own role and the store's role needs nothing on `family`; (4)
  `learner_ids()` and `processed_records()` ran on the application's connection, which row-level security empties: the audit
  connection; (5) the two `ProgressView` types could not be one (progress cannot know completed plans); · implemented (the
  registration with `009`'s relay and the roles' grants wait for `009`)
- **2026-11-28** · LRN-2026-11-28 b two follow-ups of the first build · the coordinating session, from the build's report ·
  `.importlinter` now has the contract `no-model-on-the-report-path` (T039: `socratic_ai_tutor.progress` may not import
  `socratic_ai_tutor.platform.model_gateway`; the gateway package exists as a placeholder, and a planted import in a scratch copy breaks
  it), and `001`'s contracts are amended for LRN-Q3 (`active_s?` on `SessionClosed@v1`, `learner_id` on every outbox row, the
  `async` `ProgressPort` with `progress_view`: TUT-2026-11-28) · done; `001`'s code that emits the fields is its own build
- **2026-11-28** · LRN-2026-11-28 the first code · build request (2026-11-28, through the coordinating session): implement
  every task that can be built and verified here, tests first, with the evidence of `docs/implementing-a-context.md` · the code
  and its evidence (see [plan.md](./plan.md), "As built and measurements"); decisions LRN-D8 and LRN-D9 (and LRN-D10 in the plan),
  questions LRN-Q3 and LRN-Q4; **defects found in the spec and amended** (no invariant weakened): (1) the cut-off "highest applied
  evidence key" does not name a set under out-of-order delivery, so a report cannot be re-rendered from "the evidence up to it":
  now the applied version (LRN-D8); (2) the guardian report needs `Life`, but `001` publishes no active time and no consumer
  of `tutoring.lifecycle` was specified: `ApplyLesson`, the second topic, LRN-Q3; (3) the gate's share lock lets two consumers of
  one learner interleave, so `ApplyEvidence` could lose an update: assumption A4, the learner's row lock; (4) invariants.md's
  (a) said "introduction evidence" while its proof said "the introduced items" (a recall of an unseen word is folded as its
  introduction): (a) now says "evidence"; (5) the mutants `LRN-I1/mu-4` ("lastKey not updated on recompute": equivalent, the
  maximum key does not change on a recompute), `LRN-I4/mu-3` and `mu-4` (a cache and a `frus` field that no design has) and
  `LRN-P1/mu-2` ("across a batch": a cached token) were reworded to bugs that exist; (6) scenario 6 said "met and practised"
  while `F` leaves an unverified recall's state alone: now "met"; (7) a drop followed by a delivery under a new consent left a
  `dropped` row for an applied event: one row per event, the latest outcome, an applied row never replaced (LRN-D9); (8) the
  data list lacked the learner, lesson and report tables · implemented (the aggregate, intake, consumer, queries, reports,
  audits, contracts, both stores); not built: the relay and `family.deletion` wiring, the weekly job's schedule and channel, the
  `web/` screen
- **2026-11-27** · LRN-2026-11-27 b the owner's strategy analysis · owner request (2026-11-27): "improve ALL your SpecKit
  artifacts and analysis accordingly", with the analysis' "never fabricate student learning progress", "never represent
  an uncertain observation as a confirmed fact" and an MVP with "basic parent-facing progress reports" · evidence gains the
  unverified recall (from `001`'s evidence grade); LRN-D2 and LRN-D3 amended and LRN-I2 strengthened (mutant `mu-4`); new
  LRN-I4 (guardian reports) with its proof and evidence; LRN-D6, LRN-D7, FR-LRN-7, SC-LRN-4 · proposed (no code)
- **2026-11-27** · LRN-2026-11-27 context created · owner request (2026-11-27), as for `001-tutoring` · boundary, model,
  invariants LRN-I1 to LRN-I3 and LRN-P1 with their proofs and evidence, decisions LRN-D1 to LRN-D5 · proposed (no code)
