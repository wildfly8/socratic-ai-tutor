# Context: Learner progress

**Spec**: `specs/002-learner-progress` · **Code**: LRN · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-12-03 (LRN-2026-12-03 c: BUILT, phase 2 of tasks.md, T052 to T066, the code and its evidence; before it LRN-2026-12-03 b: REDEFINED for the Socratic tutor: understanding evidence per concept, not progress per word; before it LRN-2026-12-03: REMOVED the group-practice relation and the former partner's mentions; LRN-2026-11-29: `004`'s real gate under the stores, `003`'s types, the two `ProgressView`s reconciled)

## 1. Boundary

- **Purpose**: The learner's long-term state of **understanding**: which concepts the learner has met, has put into their own words and has understood, derived only from the evidence of inquiry sessions (and,
  for "understood", only from independent, confidently heard articulation in two sessions on two different days), which concepts are due for review, and the learner's own progress report, which states only what that
  evidence shows (for a minor, the guardian receives the same report). Users: `001-tutoring` (session assembly: due reviews and the claims already resolved), the learner (the progress view and the weekly report), the
  guardian of a minor (the same report in the guardian portal of `004`).
- **In scope**: the `LearnerProgress` aggregate; intake of the evidence published by `001` (idempotent, order independent); the understanding rule; the review schedule (Leitner boxes, provisional defaults); the
  due-review query and the progress view; the learner's progress view and weekly report (concepts met, put into the learner's own words and understood; sessions and minutes; no scores, rankings, comparisons or claims
  about feelings or attention); purge on deletion.
- **Out of scope**: session decisions, among them the evidence grade of an articulation (`001` TUT-I7) → `001-tutoring`; concepts, inquiries and claims → `003-curriculum`; consent, deletion decisions and the screens that
  serve the report → `004-family`; assessments and outcome metrics → `008-outcomes` (learning is measured there, not inferred from progress).
- **Owns**: code `src/socratic_ai_tutor/progress/{domain,application,adapters,contracts}`; data: schema `progress` (`learner`, `evidence`, `session_facts`, `concept_state`, `reports`, `processed_events`); the evidence
  consumer; the read-only route that serves the progress view and the report (the screens are `004`'s, FAM-D38); supporting files [data-model.md](./data-model.md), [invariants.md](./invariants.md),
  [contracts/progress-api.md](./contracts/progress-api.md), [plan.md](./plan.md), [tasks.md](./tasks.md), [quickstart.md](./quickstart.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Learner | The person learning, as `LearnerId` (`004`'s learner id; `ChildId` in code until the mechanical rename), an adult or a minor |
| Concept | An idea an inquiry teaches, identified by `003`'s `concept_id`, shared by every inquiry and version that teaches it; progress is kept per concept (LRN-D4) |
| Evidence | A fact from a session about one concept: how a question about it was resolved. One record for each concept of the question's claim: `Independent`, `Unverified`, `Supported` or `Explained` (LRN-D14); the concept's state counts sessions, not records (the brief's "a record per session" is the set of sessions of its independent records) |
| Independent articulation | The learner's own words, covering the question's rubric, confidently heard, before the tutor stated or modelled the claim (`001` TUT-I7); the only evidence that counts toward understanding |
| Unverified, Supported, Explained | An articulation that covered the rubric but was hedged or not confidently heard; an articulation after the tutor gave an example or a partial explanation; the tutor's explanation. None counts toward understanding |
| Concept state | `Unseen`, `Met`, `Practicing`, `Understood`, derived from the evidence |
| Confidence | Derived: `high` exactly when the latest verified articulation is `Independent`, `low` when there is evidence but not that, `none` when there is none (LRN-D15) |
| Box, interval | Leitner box 1–5 of a concept and its review interval: 0, 1, 2, 4, 7 days (provisional, LRN-Q1) |
| Due | A concept whose next review time has come |
| Resolved claim | A claim of an inquiry that the learner has evidence for, whatever the outcome; `001` continues an unfinished inquiry at its first unresolved question |
| Canonical order | Evidence sorted by `(occurredAt, eventId, concept)`; the state is a fold in this order |
| Version | The number of facts applied to a learner's progress, evidence records and session facts alike, without gaps; the cut-off of a report (LRN-D8) |
| Session fact | A closed session from `tutoring.lifecycle`: completed or ended, with its active seconds and its local day (`Life` of LRN-I4) |
| Report | An immutable snapshot of the progress view at a cut-off version: concepts met, put into words and understood; sessions and minutes. Fixed English templates, no model text (LRN-D6). It goes to the learner and, for a minor, to the guardian (LRN-D16) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Downstream, conformist to the session events (`QuestionResolved@v2` is the evidence, `SessionClosed@v2` the session fact; `SessionStarted@v2` and the other events of the lifecycle topic are ignored); supplier of the due-review query and of the claims already resolved | `001` contracts/session-events.md (`tutoring.evidence`, `tutoring.lifecycle`); `progress.contracts.ProgressPort` (`DueReviews` is its other name) |
| `003-curriculum` | Conformist to `ConceptRef` (progress is kept per concept, across inquiries and versions); reads the concepts' labels for the report's text; converts its own view into the `ProgressView` that `next_inquiry` takes (LRN-D12) | `curriculum.contracts.ConceptRef`, `curriculum.contracts.ConceptLabels`, `curriculum.contracts.ProgressView` |
| `004-family` | Customer of the learner gate (every evidence write takes its share lock, FAM-P1); conformist to the learner id; a manifest entry of the deletion job (`PurgeTarget`); `004` serves the report to the learner and, for a minor, to the guardian, and holds the learner's time zone (FAM-D37) | `family.contracts.ChildGate` (the learner gate: the code name stays until the mechanical rename), `GateToken`, `PurgeTarget`, `family.deletion` |
| `009-platform` | Customer of the outbox relay, database, telemetry, scheduler and deploy | `platform.outbox`, `platform.db` |

## 3. Current model (as of 2026-12-03 c)

**As built (LRN-2026-12-03 c, phase 2 of [tasks.md](./tasks.md), T052 to T066); the decisions LRN-D14 to LRN-D16 stay *proposed* until the owner confirms them (T051).** The code, the tests, the 21 curated mutants and the measurements of the earlier design (progress per word) are
deleted and re-made for concepts; plan.md "As built" has the figures and the History says what the build found. What the code keeps from the earlier build: the shape of the fold, the aggregate with its version and its snapshots, the consumer with the learner gate's share lock,
the learner's row lock and the processed row, the purge target, the two audits, the report as a closed record, the in-memory and PostgreSQL stores, and `ProgressView.for_curriculum`. What changed: the unit (a concept, not a word), the evidence (four outcomes of a resolved question, one
record for each concept of its claim), the vocabulary of the state (`Met`, `Practicing`, `Understood`), the confidence, the claims-resolved view, the report (the learner's own, English only) and the day's time zone. The shapes are in [data-model.md](./data-model.md) and
[contracts/progress-api.md](./contracts/progress-api.md).

### User scenarios and acceptance

1. **Evidence becomes state (P1).** In a session the learner puts the concept of validity into their own words, confidently heard, before the tutor has stated it. The concept is `Practicing` in box 2, its confidence is `high`, and it
   is due again in one day. `LRN-I1` property tests; GS-LEARN-01.
2. **Understanding takes two sessions on two days (P1).** Independent articulation of the same concept in a second session on a second day makes it `Understood`; two independent articulations on the same day, or two in one session, do
   not. `LRN-I2`; GS-LEARN-03.
3. **Redelivery and reordering change nothing (P1).** The outbox relay delivers an evidence event twice and out of order; the state is the same as with one in-order delivery. `LRN-P1`, `LRN-I1`.
4. **Due concepts come back (P2).** The next session's assembly asks for at most two due concepts, most overdue first, and for the claims already resolved so that an unfinished inquiry continues where it stopped. Unit test of the query.
5. **The learner sees their own progress (P2).** The progress view and a weekly report list the concepts met (with the date), the concepts put into the learner's own words and the concepts understood, and the week's sessions and minutes;
   no scores, rankings, comparisons, streaks or statements about how the learner felt. For a minor the guardian receives the same report. `LRN-I4`; GS-LEARN-04.
6. **A doubtful hearing is not counted (P1).** An articulation that covered the rubric but was hedged or not confidently heard is `Unverified`: the concept shows as met, not as put into the learner's own words, and it does not count
   toward understanding (the state and the box stay as they were: LRN-D2). `LRN-I2`, `LRN-I4`; GS-ASR-04.
7. **An explanation is exposure, not failure (P2).** The learner asks for the answer, or the ladder is spent, and the tutor explains: the concept is `Met` (box 1, due for review at the next session) and is reported as met; the report says nothing about
   failure, difficulty or effort. After a later independent articulation it moves on. `LRN-I2`, `LRN-I3`; GS-LEARN-02.
8. **Consent ends, evidence stops (P1).** After a revocation or a deletion no evidence is applied and a redelivery after the purge brings nothing back; a consent granted again is a new consent. `LRN-P1`; GS-CONSENT-01.
9. **A minor's guardian sees the same report (P2).** The guardian's copy is the learner's snapshot with the same fields and the same cut-off; no report is addressed to anyone else. `LRN-I4`, FR-LRN-7; GS-PRIV-01.

### Edge cases

- An event that credits two concepts (a claim that bears on both): one evidence record for each, applied together or not at all (A5); redelivery adds nothing.
- A question resolved without evidence (`Unfinished`): nothing is recorded and the claim stays unresolved, so the inquiry continues there.
- Two independent articulations in one session across midnight, or in two sessions on one day: not understood; the rule needs two sessions on two different days (LRN-I2, the clarification there).
- A late event with an earlier time than the records already applied: the concept is recomputed in canonical order; a report rendered before keeps its cut-off and re-renders identically (LRN-I1, LRN-I4).
- A learner who changes the declared time zone: the days already recorded do not change, and the new zone applies to the next events (LRN-D9); a redelivery whose day would now differ is a conflict, and the first record stands (LRN-I1).
- A concept whose inquiry gets a new version or is retired: progress stays, kept per concept; the label comes from the newest published or retired version, and a concept that no inquiry teaches is left out of a report's text (LRN-D4, LRN-D12).
- A concept understood and then explained: it is demoted to `Practicing` and its box resets to 1; one more independent articulation restores `Understood` at once if the evidence still holds two sessions on two days (LRN-I2).
- A concept with only unverified evidence: it shows as met, with confidence low, and never as put into words or understood (LRN-I2, LRN-I4).
- An event for a learner whose consent is not active, or a redelivery after a purge: dropped and recorded without the learner; a consent granted again is a new consent (LRN-P1).
- A report requested for a learner who is not in the requester's scope: `ScopeError`, and the report service is not called (FR-LRN-7).
- A report for a learner with no evidence: the fixed line "Nothing has been recorded yet.", and nothing else about performance (LRN-I4).

### Requirements

- **FR-LRN-1**: evidence arrives from `tutoring.evidence` (`QuestionResolved@v2`) and closed sessions from `tutoring.lifecycle` (`SessionClosed@v2`), through the outbox relay, at least once and in any order; each event is
  applied in one transaction with its `processed_events` row, the learner's row lock and the learner gate's share lock (FAM-P1), all the evidence records of an event together or none; a learner whose consent is not active gets
  nothing applied (the drop is recorded, without the learner).
- **FR-LRN-2**: a concept's state, confidence, box and next review time are a pure function of the learner's evidence for that concept in canonical order (LRN-D1, LRN-I1).
- **FR-LRN-3**: the understanding rule LRN-D2 (only independent, confidently heard articulation counts); the schedule LRN-D3.
- **FR-LRN-4**: `due_reviews(learner, limit=2)` returns met concepts whose next review time has passed, most overdue first, as `ConceptRef`s; none for a learner whose consent is not active; `001` resolves each concept to a published
  inquiry through `003` and skips one that none teaches; `progress_view` exposes each concept's state, confidence and schedule, and the claims resolved per inquiry (progress is kept per concept, LRN-D4).
- **FR-LRN-5**: on `family.deletion` the learner's evidence, state, session facts, reports and processed rows are purged; evidence redelivered afterwards is dropped by the gate check.
- **FR-LRN-6**: the progress view and the weekly report show concepts met (and when), concepts put into the learner's own words and concepts understood, and sessions and active minutes (of the report's period: the week;
  LRN-D8); nothing else about performance and nothing about feelings, attention or other learners; rendered from typed fields by fixed English templates, never by a model (LRN-D6, LRN-I4).
- **FR-LRN-7**: a report is served only to the learner it concerns and, for a minor, to their guardian, through `004-family`'s learner screen and guardian portal and its notification channel, under the learner's and the
  guardian's scopes of `009-platform` PLT-P2 (LRN-D16).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `LearnerProgress` | LRN-I1 | The stored concept state equals the fold of the evidence set in canonical order (idempotent, order independent) |
| `LearnerProgress` | LRN-I2 | `Understood` only with independent, confidently heard articulation of the concept in two sessions on two different days, the latest verified articulation independent; confidence is high only for independent articulation |
| `LearnerProgress` | LRN-I3 | Boxes stay in 1–5 and the next review time is the last evidence time plus the box's interval |
| `LearnerProgress` | LRN-I4 | Every report states exactly what the evidence at its cut-off shows, and nothing else: nothing unverified as understood; no scores, rankings, comparisons, feelings, attention or model text |
| Outbox, relay, consumer, learner gate | LRN-P1 | Each evidence event takes effect at most once, eventually once while consent is active, never after revocation or deletion |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

The owner's own decisions are those quoted in the History entry of 2026-12-03 b (one-on-one, older learners, English, the owner's own essays as content). The decisions marked *(proposed 2026-12-03 b)* are this amendment's design
choices inside the brief `docs/socratic-redefinition-brief.md` (itself a draft for the owner), for the owner to confirm or change; none of them is an owner decision yet.

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| LRN-D1 | The state is a fold of the evidence set in canonical order; the incremental path is taken only for evidence later than everything stored, otherwise the concept is recomputed (restated 2026-12-03 b: per concept) | Idempotent and order-independent by construction, so at-least-once, unordered delivery is safe; an order-sensitive incremental update was rejected (LRN-I1's CTI) |
| LRN-D2 | `Understood` = independent (confidently heard) articulation in ≥ 2 sessions on ≥ 2 distinct local days (equivalently, in two different sessions on two different days), and the latest verified articulation independent; a later `Supported` or `Explained` outcome demotes; an `Unverified` one neither promotes nor demotes (amended LRN-2026-11-27 b; restated 2026-12-03 b: the brief's "two sessions on two different days") | Spacing evidence; one session's success is not understanding; a doubtful hearing is not evidence either way (`001` TUT-D7, constitution X) |
| LRN-D3 | Leitner boxes 1–5 per concept with the provisional intervals 0, 1, 2, 4, 7 days; an `Independent` articulation moves up one box, an `Explained` outcome back to box 1, `Supported` and `Unverified` keep the box (restated 2026-12-03 b) | Simple, explainable spacing, kept from the earlier design as a default; whether the intervals suit adult learners of concepts, and whether a supported articulation should move a box, is LRN-Q1; LRN-I3 holds for any table of non-negative intervals |
| LRN-D4 | Progress is kept per concept: every inquiry and version that teaches it counts together; the evidence carries the inquiry and version in which the concept was last met, read only by the progress view (restated 2026-12-03 b) | A corrected inquiry version must not reset a learner's progress, and two inquiries that teach one concept add up |
| LRN-D6 | The learner's report is an immutable snapshot of typed fields rendered by fixed English templates; no model writes or rephrases it; intake drops the scaffold level, the follow-up and frustration counts, the label of every contribution, the grade and the learner's words, so that no score, feeling, attention or perception value can reach a report (restated 2026-12-03 b: English only; the Korean templates are withdrawn) | "Never fabricate student learning progress" (owner's analysis, 2026-11-27); a report must be auditable by recomputation (LRN-I4, SC-LRN-4). A friendly model-written summary was rejected: its claims could not be checked against the evidence |
| LRN-D7 | A weekly report for each learner on the learner's own account, a notice with a link and the always-current progress view, and, for a minor, the same report to the guardian on the guardian's channel (`004`); the notice carries a link, not the content (privacy); the channels and the day and time are open (LRN-Q6) (restated 2026-12-03 b: the earlier messaging channels are withdrawn) | The brief: the weekly report goes to the learner and, for a minor, to the guardian; a link and not the content keeps the report off third-party channels |
| LRN-D8 | A report's cut-off is the learner's **applied version**: every fact applied (an evidence record or a session fact) takes the next number, 1, 2, 3 without gaps, and a report states what the facts up to its version show. `Life` is the closed sessions (`SessionClosed@v2`: completed or ended, with its active seconds); a report has an optional period (a week, Monday to Sunday) that limits the sessions and minutes, while the concept lists are cumulative and dated | The "highest applied evidence key" does not name a set once evidence arrives out of order: a late record with a smaller key joins "the evidence up to the cut-off" after the report was rendered, and the nightly re-render (SC-LRN-4) would disagree with an honest report. A version names the set exactly |
| LRN-D9 | The consumer asks the learner gate in every transaction and keeps no token; a drop for lack of consent is recorded without the learner; `processed_events` keeps one row per event, the latest outcome, an applied row never replaced; the learner's local day is the day in the time zone the learner declared (`004` FAM-D37), read through a port that `004` must publish; until it does, one configured zone with UTC as the default (restated 2026-12-03 b: the earlier default zone is withdrawn; LRN-Q4) | FAM-P1: nothing about a learner is written after consent ends; an event dropped during a revocation and delivered again under a new consent must be applied and audited as applied; the day boundaries of understanding follow the learner's own calendar, the day `004` counts the daily limit in |
| LRN-D11 | The learner gate reaches the stores through `GateAccess` (`share`, `read`), which `adapters/family.py` makes of `family.contracts.ChildGate.token`, read by the family storage in a transaction held around the store's own. A write transaction holds the gate row shared from before the store's own transaction begins until after it has committed (a block that is cancelled, or never left, lets it go, after `max_hold_s` at the latest, and the token is then not current, so that the repository refuses to write under it); a read takes its token in a transaction that ends at once. The repository asks the token again before it writes (for the learner, with consent and the scope `core`). The store's connection holds privileges on the schema `progress` and on nothing else | The gate's methods are synchronous and take the caller's `Tx`, the stores are asynchronous on asyncpg, and no context reads or writes another's schema; a token kept from one batch to the next is FAM-P1's counterexample to induction |
| LRN-D12 | `progress.contracts.ProgressView` (concepts with their state, confidence and schedule, and the claims resolved per inquiry: what `ProgressPort.progress_view` returns) and `curriculum.contracts.ProgressView` (ids only: what `CurriculumPort.next_inquiry` takes) stay two types, each in its own context's language, and `progress.contracts.ProgressView.for_curriculum()` is the conversion: the met concepts are the concepts with evidence and the resolved claims are the claims with evidence, per inquiry; nobody names completed inquiries, because `003`, which knows the claims of an inquiry, decides that an inquiry is complete when all of them are resolved. `ConceptRef` is `curriculum.contracts`' (progress keeps the inquiry id and version that `001` carries on a claim, and no content hash); the concepts' labels are read through `curriculum.contracts.ConceptLabels` (CUR-D19), and no text is made for a concept the curriculum does not know (restated 2026-12-03 b; it supersedes the caller-named completed plans of 2026-11-29) | One shared type would give the curriculum the states and times of a learner (its type is "ids only, no learner data"); keeping the claims resolved here uses the evidence progress already holds, and ends the need for `001` to name the plans a learner completed (LRN-Q5 answered) |
| LRN-D13 | Deletion is an entry of `004`'s purge job, not a subscriber of its own: `ProgressPurgeTarget` (`schema = "progress"`) runs `EvidenceConsumer.handle_deletion` and raises `PurgeRefused` unless the gate says `Deleted` (S4), so that the job keeps the schema for its next run instead of recording a purge that did not happen; the purge is idempotent. The nightly audits read the learners and the processed rows through `connect_audit`, the connection of a role that bypasses row-level security; the application's connection is bound to one learner | FAM-D10 asks every context to register a `PurgeTarget`; a purge on the word of a message alone would destroy a learner's progress; row-level security hides every learner from a connection that names none |
| LRN-D14 | Evidence is the outcome of a resolved question about a concept: `Independent`, `Unverified`, `Supported` or `Explained`, exactly as `001` publishes it in `QuestionResolved@v2` (`evidence`, decided by the domain, TUT-I7), one record for each concept of the question's claim, keyed by the event and the concept, carrying the inquiry, its version and the claim; `Unfinished` is no evidence; there is no separate introduction kind: a concept is *met* by any evidence. Progress conforms to `001`'s grade and never re-derives it from the scaffold level, the grade or the label (*proposed 2026-12-03 b*) | The earlier design's introduction and recall kinds are withdrawn with the vocabulary design: in an inquiry the learner's own articulation, graded by the domain, is the evidence of understanding. A second grading here would make two sources of one fact |
| LRN-D15 | The confidence of a concept is derived: `high` exactly when its latest verified articulation is `Independent` (an `Unverified` one does not change it), `low` when it has evidence but not that, `none` when it has none; it is part of the progress view for `001`'s assembly and appears in no report as a feeling or a score (*proposed 2026-12-03 b*) | The brief: confidence is high only for independent, confidently heard articulation. It is a function of the evidence, so it needs no storage of its own and cannot drift from it (LRN-I2) |
| LRN-D16 | A report has two audiences and one snapshot: the learner always and, for a minor, the guardian in addition; the two texts differ only in who is addressed; no report is addressed to anyone else (an adult's report goes to that adult only: no school, employer or teacher) (*proposed 2026-12-03 b*) | The brief: the weekly report goes to the learner and to the guardian of a minor; one snapshot means one audit (SC-LRN-4); isolation (PLT-P2) |

Technical decisions LRN-D5 and LRN-D10 are in [plan.md](./plan.md).

### Success criteria and measurements

- **SC-LRN-1**: evidence is applied within 60 s of its session event (p95) in the pilot.
- **SC-LRN-2**: no evidence is lost: every published evidence id is applied or dropped for a recorded consent reason (a nightly audit compares the outbox with `processed_events`).
- **SC-LRN-3**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `progress/domain`.
- **SC-LRN-4**: every report re-renders identically from the stored evidence at its cut-off in the nightly audit (100 %).

## 4. Open questions and pending owner decisions

- **LRN-Q1**: the review intervals for adult learners of concepts (the defaults 0, 1, 2, 4, 7 days were kept from the earlier design, which was for daily practice) and whether a supported articulation should move a box · owner and the lead reviewer · blocks
  nothing (defaults ship).
- **LRN-Q2**: the weekly report's English wording, and its day and time · owner · the templates ship with provisional wording (`application/templates.py`, golden texts in `tests/fixtures/progress/`), to be reviewed by the owner
  before any learner or guardian sees one (FR-LRN-6).
- **LRN-Q3**: closed 2026-12-03 b: `001` emits `active_s` on `SessionClosed` and the learner id on every outbox row (TUT-2026-11-30 as built; `@v2` since TUT-2026-12-03 b), so sessions and minutes are reportable; until the
  code of this redefinition reads `@v2`, the earlier consumer reads `@v1`.
- **LRN-Q4**: the time zone of a learner's "local day" (understanding needs two of them): the zone the learner declared (`004` FAM-D37), which `004` must publish to this consumer through a port (the learner's profile read in the
  consumer's transaction, or the zone carried on the outbox row), or, until then, one configured zone with UTC as the default · `004` with `002` · blocks nothing.
- **LRN-Q5**: answered 2026-12-03 b (LRN-D12): nobody names the plans a learner completed; progress exposes the claims resolved per inquiry and `003` decides which inquiries are complete.
- **LRN-Q6**: the channels of the weekly notice for the learner (in the account, by e-mail) and for a minor's guardian, and the day and time · owner with `004` · blocks the delivery part of T037.
- **LRN-Q7**: whether the learner's report should also name the concepts that are due for review ("to revisit"): it would add a typed field computed from the schedule; not in the brief, and the default is no · owner · blocks nothing.

## 5. History (newest first)

Entries before 2026-12-03 b describe the earlier design, progress per word for five-year-old Korean learners of English vocabulary, withdrawn on 2026-12-03; they are kept as the record of what was decided, built and measured.

- **2026-12-03** · LRN-2026-12-03 c BUILT: phase 2 of tasks.md, T052 to T066 · the owner's authorisation of the code wave ("finish all above E2E autonomously"), the coordinating session's brief for agent W1-002; the decisions LRN-D14 to LRN-D16 are built as proposed and stay
  proposed until the owner answers T051 · **built**, test first, in the order of plan.md "As planned": `progress/domain` (`evidence.py`, `concept.py`, `progress.py`, `report.py`), `progress/application` (`intake.py` as a total decoder of `001`'s `@v2` rows, `ports.py` with the `LearnerZones` port and the configured zone,
  `consumer.py` applying all the records of an event with its processed row, `queries.py`, `reports.py`, `templates.py`, `audit.py`), `progress/contracts` (`ConceptProgress`, `ProgressView` with `resolved_claims`, `ReportView`, `LearnerReports`, `Audience`; `ConceptRef` is `003`'s own class), `progress/adapters`
  (`memory.py`, `pg_progress.py` on asyncpg, `family.py` kept, `migrations/0001_progress.sql` rewritten in place) · **deleted**: `domain/word.py`, the introduction and recall kinds, `LessonFact` (now `SessionFact`), the Korean templates, the `ko` language and their golden files, `WordLabels` and `ItemRef` uses, the earlier
  default zone and the caller-named completed plans, and the tests, fixtures and 21 patches of that design (the patches are re-made against the new code: same ids, same counts) · **found while building** (no invariant weakened; data-model.md §3 and §5 and progress-api.md say what the code does): (1) the guardian's copy has two more lines when the portal passes no name ("The learner's progress" and
  "Concepts the learner put into their own words: {count}"), the understood list has undated lines, the definition line follows the understood list, a concept without a label is counted but not listed (the counts are the report's own), and a learner whose consent is not active is served the empty report (the weekly job writes none);
  (2) LRN-I2's P with its converse and LRN-I3's P are table constraints of `concept_state` (a biconditional over a null `last_articulation` is null, which a CHECK lets pass: the constraint says `IS NOT DISTINCT FROM`), counted in hours so that a zone's daylight saving time cannot move `next_at`; (3) the store must keep the order in which
  reports were rendered (`reports.ordinal`, an identity column) or the two stores differ on a rehydrated aggregate; `report` is a JSON object by a CHECK; (4) the crash test is by statement: each of the twelve statements of the PostgreSQL write of a two-concept event is a crash point, and none leaves a row, all release the gate row, and the redelivery applies the whole event once (A5); (5) a hold of the gate that runs out
  before the store writes is a fault of the property model (`token-expired`: the repository refuses, A3), so `LRN-P1/mu-4` is killed by `pt-step` as well · **Not changed**: the invariants' statements and proofs (only the "to be re-made" note of each mutant is removed), the learner gate integration (LRN-D11), the purge target (LRN-D13), the report's cut-off (LRN-D8), the owner-only items.
  **Open**: T036, T037, T038, T042, T045 and T051, as before, and T067 (the files outside this context that still use the earlier names). **Evidence** (plan.md "As built"): 720 tests in the context's four test directories, all passing on the `ci` profile with a real PostgreSQL 16; the 21 curated mutants (LRN-I1 4, LRN-I2 4, LRN-I3 3, LRN-I4 4, LRN-P1 6) all KILLED; `mutmut` on `progress/domain` 507 of 508 (99.8 %) and on `progress/application` 619 of 630 (98.3 %), so SC-LRN-3 holds; ruff, mypy (strict) and `lint-imports` clean; `tools/check_invariants.py` passes in both modes. SC-LRN-1, SC-LRN-2 and SC-LRN-4 are not measured (they need a pilot's data).

- **2026-12-03** · LRN-2026-12-03 b REDEFINED for the Socratic tutor · the owner's scope change of 2026-12-03 (`docs/socratic-pivot-2026-12-03.md`, decisions 2 and 4: "require only one-on-one tutoring mode for this platform app, no more
  classroom multi-student setting or voice app"; "Older learners, English") and the redefinition brief `docs/socratic-redefinition-brief.md` (section 4; a draft for the owner, the design source of this amendment). **The earlier
  vocabulary, child and Korean design is withdrawn**: progress per word, the introduction and recall kinds of evidence, the report for a five-year-old's guardian in Korean, the Korean templates and messaging channels, the default zone
  of the pilot's families, and the lesson as the unit · **changed**: `LearnerProgress` tracks **concepts** (`003`'s `concept_id`), not words: the evidence is one record for each concept of a resolved question's claim with the four outcomes
  `Independent`, `Unverified`, `Supported` and `Explained` that `001` decides (LRN-D14), the state is `Unseen`, `Met`, `Practicing` or `Understood` with a derived confidence (LRN-D15), "understood" needs independent articulation in two
  sessions on two different days (LRN-D2), the schedule is per concept (LRN-D3), and progress exposes the claims resolved per inquiry so that `003` decides which inquiries are complete and `001` continues an unfinished one (LRN-D12,
  superseding the caller-named completed plans of LRN-2026-11-29); the report is the learner's own and, for a minor, the guardian's copy of the same snapshot, in fixed English templates (LRN-D6, LRN-D7, LRN-D16); the local day follows the
  learner's declared zone (LRN-D9); LRN-I1 to LRN-I4 and LRN-P1 are re-read in invariants.md (each keeps its id; statements restated; proofs restated with the concept as the node; the 21 curated mutants keep their ids and counts and their
  descriptions are reworded, to be re-made with the code); decisions restated in place: LRN-D1 to LRN-D4, LRN-D6 to LRN-D9, LRN-D11 to LRN-D13; new decisions LRN-D14 to LRN-D16 (proposed); FR-LRN-1 to FR-LRN-7 and SC-LRN-1 to SC-LRN-4
  restated; questions LRN-Q1, LRN-Q2, LRN-Q4 restated, LRN-Q3 closed and LRN-Q5 answered, LRN-Q6 and LRN-Q7 new and open; data-model.md, contracts/progress-api.md and quickstart.md are new; plan.md ("As planned") and tasks.md (phase 2) are
  amended · **found while amending** (no invariant weakened): (1) the stale statements that T050 recorded are corrected here: the progress screen of `web/` (T041) was built for the earlier guardian portal and is `004`'s now (FAM-D38); LRN-Q3 is
  closed; the relay and the scheduler of `009` exist (`platform.application.relay`, `platform.contracts.jobs`, PLT-D26), so T036 and T037 are no longer blocked on a service that is missing; (2) `001`'s data model asks progress for "the claims resolved per inquiry" (TUT-Q17): added to the progress view · **Not changed**: the learner gate integration (LRN-D11), the
  purge target (LRN-D13), the report's cut-off (LRN-D8), the owner-only items. **Rejected**: keeping `kind` (introduction or recall) on the evidence (the grade is `001`'s, and an introduction no longer exists apart from an articulation);
  storing the confidence (it is derived); a score or a percentage of the rubric covered in the evidence (no scores, LRN-I4); a report addressed to anyone but the learner and a minor's guardian. **Identifiers**: in this amendment's prose the word is
  *learner*; the code identifiers `child_*` (`ChildGate`, `ChildId`, `app.child_id`, the `child_id` parameters and columns) and the `word_*` names (`word.py`, `WordSnapshot`, `word_state`, `WordLabels`) are renamed in a later mechanical change,
  after the behavioural tasks (plan.md "As planned"). Status: proposed (specification only; no code or tests changed; `tools/check_invariants.py` passes)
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
