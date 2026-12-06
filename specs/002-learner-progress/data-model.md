# Data model: Learner progress

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Contract**: [contracts/progress-api.md](./contracts/progress-api.md) · **Last amended**: 2026-12-03 (LRN-2026-12-03 c: as built, §3 and §5 say what the code does; before: LRN-2026-12-03 b, new file, the concept model)

The transition system the proofs are about (the state `E`, `Life`, `σ`, the fold `F`, the commands, the assumptions) is "The model" of [invariants.md](./invariants.md). This file gives the **shapes**: the values, the records that intake
keeps, the report, the mapping from `001`'s published language, and the tables of the schema `progress`. The code that implements it (plan.md, "As built") is `src/socratic_ai_tutor/progress/domain/` (`evidence.py`, `concept.py`, `progress.py`,
`report.py`) and `application/intake.py`. Names in `code font` are the names in code, in snake_case. The earlier shapes (a word, an introduction or recall kind, the lesson fact, the guardian report in Korean) are withdrawn and deleted (spec.md, History).

## 1. Values

| Value | Definition |
|---|---|
| `LearnerId` | `004`'s learner id (`ChildId` in code until the mechanical rename); pseudonymous |
| `ConceptId` | `003`'s `concept_id`: a slug, unique across the catalogue, kept across inquiry versions (CUR-D32) |
| `inquiry_id`, `inquiry_version` | The inquiry and its version as `001` carries them on a resolved question's claim; progress keeps no content hash, so it keeps no `InquiryRef` of `003`'s |
| `ClaimId` | A claim's id within its inquiry |
| `SessionId`, `EventId` | Opaque ids; an event id is the outbox row's event id |
| `Outcome` | `Independent · Unverified · Supported · Explained`: the `evidence` of `001`'s `QuestionResolved@v2` (LRN-D14) |
| `ConceptState` | `Unseen · Met · Practicing · Understood` |
| `LastArticulation` | `Independent · Supported · Explained`, or ⊥ while only unverified evidence exists |
| `Confidence` | `none · low · high`, derived (LRN-D15): `high` exactly when `lastArticulation = Independent`; `none` for an `Unseen` concept; `low` otherwise |
| `Box` | 1 to 5; the interval table is `[0, 1, 2, 4, 7]` days (LRN-D3, provisional) |
| `LocalDay` | The calendar day of a UTC time in the learner's declared zone (LRN-D9); it lies within one day of the UTC date |
| `Key` | `(occurredAt, eventId, concept)`: the canonical order of evidence (LRN-D1) |

## 2. The records that intake keeps (`E` and `Life`)

An **evidence record** has exactly these fields; every other field of the published event is dropped (S4.4 of LRN-I4):

| Field | Type | Constraint |
|---|---|---|
| `event_id` | text | the outbox row's event id |
| `concept_id` | text | one concept of the question's claim; with `event_id` the record's identity |
| `session_id` | text | |
| `inquiry_id`, `inquiry_version` | text, int ≥ 1 | the inquiry and version of the claim: read only by the progress view |
| `claim_id` | text | read only for the claims resolved per inquiry |
| `outcome` | `Outcome` | |
| `occurred_at` | UTC time | the row's time |
| `local_day` | date | `occurred_at` in the learner's zone, fixed at intake |

The brief's "a record per session" is a projection, not a second store: evidence is kept as one record for each resolved question and concept, and the concept's snapshot counts *sessions* (`indep_sessions`, the set of session ids of its
independent records), so two independent records in one session count once toward understanding (LRN-I2).

A **session fact** (`Life`) has `event_id`, `session_id`, `closed_at` (UTC), `local_day`, `completed` (true for `Completed`, false for `Ended`) and `active_seconds` (0 to 86,400).

The **concept snapshot** `σ(c)` has `state`, `box`, `last_at`, `next_at`, `indep_sessions`, `indep_days`, `last_articulation`, `last_key` and `last_inquiry` (the inquiry id and version of the last record in canonical order). An `Unseen` concept has no snapshot. It is a cache of `F(E_c)`
(LRN-I1): rehydration recomputes it and never trusts it.

**Derived reads** (never stored): `confidence(σ)`; `due(now, limit)`, the concepts whose `next_at ≤ now`, most overdue first, ties by concept id; `resolved_claims`, the distinct `(inquiry_id, claim_id)` pairs of `E`, grouped by inquiry.

## 3. The report

A **`ProgressReport`** is a closed record of typed fields, rendered by `build_report` as a pure function of one snapshot of the learner's progress (S4.1, S4.2); there is no free-text field:

| Field | Content |
|---|---|
| `learner_id`, `cut_off` | the learner and the version rendered (LRN-D8) |
| `period?` | `ReportPeriod(start, end)`, both local days included, Monday to Sunday for a weekly report; none means the whole history |
| `met` | every concept with evidence, with the day of its first evidence |
| `articulated` | every concept with an `Independent` record, with the day of the first such record |
| `understood` | every concept whose fold is `Understood` |
| `sessions_completed` | closed sessions with `completed` in the period |
| `active_minutes` | whole minutes of the active time of every closed session in the period |

The audience (the learner, or a minor's guardian) is a parameter of the **rendering**, not a field: the same record gives both texts (LRN-D16). The text is a closed catalogue of English templates (`TEXT` of `application/templates.py`) filled only from typed fields: a name that `004`
passes (for the guardian's copy; the portal may pass none), dates, counts and the concepts' labels from `003`. A concept without a label is left out of the lists and no text is made for it: an opaque id is never shown to a reader, and the counts stay the report's own (the count line says
how many concepts the report states, the list shows those that have a label). **Provisional wording** (LRN-Q2, reviewed by the owner before any learner or guardian sees it):

```text
title (learner)                  Your progress
title (guardian's copy)          {name}'s progress
title (guardian's copy, no name) The learner's progress
period                           Period: {start} to {end}                  (only when the report has a period)
met                              Concepts met: {count}
articulated (learner)            Concepts you put into your own words: {count}
articulated (guardian)           Concepts {name} put into their own words: {count}
articulated (guardian, no name)  Concepts the learner put into their own words: {count}
dated line                       - {concept} ({day})                       (under met and under articulated)
understood                       Concepts understood: {count}
undated line                     - {concept}                               (under understood)
definition                       A concept counts as understood after it was put into words, independently, in two sessions on two different days.
sessions                         Sessions completed: {count}
minutes                          Active minutes: {count}
nothing                          Nothing has been recorded yet.
footer                           This shows only what the sessions recorded.
```

The lines come in this order: the title, the period, then the met count and its dated lines, the articulated count and its dated lines, the understood count and its undated lines, the definition, the sessions and the minutes, and the footer; a report whose every field is empty
(no concept, no completed session, no minute) has the `nothing` line in place of everything between the period and the footer. A learner whose consent is not active is served that empty report: nothing about them is read (FAM-I3, FAM-P1). The two copies differ in the title and in the
articulated line, and in nothing else.

No line states a feeling, effort, difficulty, praise, comparison, score, percentage, ranking or streak, and none is computed from a typed field to say so (`LRN-I4/mu-4`).

## 4. Intake: the mapping from `001`'s published language

Intake is the anti-corruption layer between `001-tutoring`'s language ([session-events.md](../001-tutoring/contracts/session-events.md), version 2) and the records above. Every decoder is **total**: an input gives records or a typed `Dropped` whose reason is a fixed code that
never quotes the input. The grade, the labels and the scaffold level are read only to be dropped.

| Published event (topic) | Gives | How |
|---|---|---|
| `QuestionResolved@v2` (`tutoring.evidence`) | one evidence record for each distinct id in `concepts[]` | `outcome := evidence`; `inquiry_id`, `inquiry_version`, `claim_id` from `claim`; `session_id`, `event_id`, `at` from the envelope; `local_day` from `at` in the learner's zone. Dropped fields: `qid`, `step`, `review`, `outcome` (`Articulated` or `Explained`, which `evidence` already says), `grade`, `ladder`, `follow`, `frus` |
| `SessionClosed@v2` (`tutoring.lifecycle`) | one session fact | `completed := status = Completed`; `active_seconds := active_s`; `closed_at := at`. Dropped: `reason` (`LearnerStopped`, `TimeBudget`, `Safety`, `GuardianStopped`, `ConsentRevoked`, `Abandoned`, `ProtocolWindow`): a session that ended for any of them is `Ended` here |
| `SessionStarted@v2`, `SessionPaused@v2`, `SessionResumed@v2` (`tutoring.lifecycle`) | `Ignored` | a session is a fact of this context when it closes; the plan, the audience and the sources of `SessionStarted@v2` are read by other consumers |

Drop reasons: `unknown_schema` (not a `@v2` of a type this context reads, a `@v1` schema included), `malformed` (a field of the wrong type, a negative or oversized `active_s`, a malformed claim or concept id), `no_evidence` (`outcome = Unfinished`),
`no_concepts` (a resolved question whose `concepts` is empty), `missing_active_time` (a close without `active_s`, never read as zero). A drop for lack of consent is a different thing, recorded by the consumer without the learner (LRN-D9).

The consumer applies **every record of one event in one transaction** with the event's `processed_events` row (A5 of invariants.md), under the learner gate's share lock and the learner's row lock (LRN-D5, LRN-D11).

## 5. Persistence (schema `progress`)

The migration `0001_progress.sql` is rewritten for concepts rather than superseded: nothing was deployed, so the earlier tables held only test data (plan.md, "As planned", step 6; built, "As built"). Row-level security is enabled and forced on every table that holds a learner's data,
keyed by the transaction's learner scope (`app.child_id` until the mechanical rename, `009` PLT-P2); the platform's migrator lints it (`platform.domain.rls`) and finds nothing.

| Table | Content | Rules |
|---|---|---|
| `learner` | `learner_id`, `version` | the row a write transaction locks `FOR UPDATE` after the gate's share lock (A4) |
| `evidence` | the evidence records of §2, with `seq` | primary key `(learner_id, event_id, concept_id)` (A1); unique `(learner_id, seq)`; `outcome` is one of the four values |
| `session_facts` | the session facts of §2, with `seq` | primary key `(learner_id, event_id)`; unique `(learner_id, seq)`; `active_seconds` between 0 and 86,400 |
| `concept_state` | the snapshot `σ(c)`, with `last_event_id` and `last_inquiry_*` (the key of the last record in canonical order is `(last_at, last_event_id, concept_id)`) | primary key `(learner_id, concept_id)`; the proofs' P as table constraints, so that a bug cannot write a snapshot that breaks them: LRN-I3's P (`box` 1 to 5; `next_at = last_at` plus the interval of the box, counted in hours so that a zone's daylight saving time cannot move it) and LRN-I2's P with its converse (`state` is `Understood` exactly when `indep_sessions` and `indep_days` each hold two or more and `last_articulation` is `Independent`; `Met` exactly when there is no independent record; the two sets are empty together; only a `Met` concept may have no `last_articulation`); `state` is `Met`, `Practicing` or `Understood` (an `Unseen` concept has no row); `last_articulation` is `Independent`, `Supported` or `Explained` or null |
| `reports` | the immutable snapshots, `report jsonb` the closed record of §3 (a JSON object) | unique `(learner_id, cut_off, period)` (`reports_once`, the open ends of a period counted as one value); `ordinal`, an identity column, keeps the order of rendering, which the aggregate's `reports` keeps; never updated |
| `processed_events` | one row per event id: `topic`, `handled` (`applied`, `duplicate`, `conflict`, `dropped`, `ignored`), `reason`, `learner_id` | unique `event_id`; an applied row is never replaced; a drop for lack of consent carries no learner (FAM-P1) |

The store's connection has privileges on the schema `progress` and on nothing else (LRN-D11); the nightly audits read through the audit connection of a role that bypasses row-level security (LRN-D13).

## 6. Published views

`ProgressView`, `ConceptProgress`, `ReportView` and the ports are defined in [contracts/progress-api.md](./contracts/progress-api.md); they are the typed fields above, nothing more.
