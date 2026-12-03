# Invariants: Learner progress

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-03 (LRN-2026-12-03 b: the five invariants re-read for understanding per concept, ids and curated mutants unchanged, the mutants' descriptions reworded to be re-made with the code; before: LRN-2026-11-29: `004`'s gate and `003`'s types)

## The model

The model of the redefinition (LRN-2026-12-03 b): it is specified, not built, and the code and the 21 patches of the curated mutants of the earlier design (progress per word) are re-made with it (plan.md, "As planned"). The record shapes,
the tables and the intake mapping are in [data-model.md](./data-model.md); this section states the transition system the proofs are about.

**`LearnerProgress`** (one per learner). An evidence record is `e = {eventId, sessionId, concept, inquiry, claim, outcome, occurredAt, localDay}` with `outcome ∈ {Independent, Unverified, Supported, Explained}`: the `evidence` of `001`'s
`QuestionResolved@v2` (TUT-I7, decided by the domain of `001`, never by a model), one record for each concept of the resolved question's claim; a resolution without evidence (`Unfinished`) gives none. `inquiry` is `(inquiryId, version)`.
Intake keeps only these fields: the scaffold level, the follow-up and frustration counts, the grade, the label of every contribution and the learner's words are not part of the record (LRN-I4 S4.4). `key(e) = (occurredAt, eventId, concept)`. A
**report** `R = report(E, Life, v)` is an immutable snapshot rendered at cut-off `v` (the learner's applied version, below; LRN-D8) from `σ`, `E` and the session facts `Life` (the closed sessions: whether each completed and its active seconds,
from `tutoring.lifecycle`) through a typed template (LRN-D6).

State: `E` (the set of evidence records, by `(eventId, concept)`); `Life` (the set of session facts, by `eventId`); the learner's `version` (the number of distinct facts applied so far; every fact in `E` or `Life` carries the version at which it
was applied, `seq`, and the `seq` values are exactly 1 to `version`); per concept `c` a snapshot `σ(c) = {state, box, lastAt, nextAt, indepSessions, indepDays, lastArticulation, lastKey, lastInquiry}`. `E≤v` and `Life≤v` are the records with
`seq ≤ v`. Derived, never stored: the confidence `conf(σ(c)) = high` if `σ(c).lastArticulation = Independent`, `none` if `σ(c).state = Unseen`, else `low` (LRN-D15); and the claims resolved per inquiry `R(E) = {(inquiry, claim) | e ∈ E}`.

The fold `F` over `E_c` in canonical (key) order, starting from `{Unseen, box ⊥}`:
- *every step first*: if `Unseen` → `Met`, `box := 1`.
- *Independent*: `indepSessions ∪= {sessionId}`, `indepDays ∪= {localDay}`, `box := min(box + 1, 5)`, `lastArticulation := Independent`; `state := Understood` if `|indepSessions| ≥ 2 ∧ |indepDays| ≥ 2`, else `Practicing`.
- *Supported*: `lastArticulation := Supported`; `box` unchanged; `state := Practicing` if `indepSessions ≠ ∅`, else `Met`.
- *Unverified*: `box`, `state` and `lastArticulation` unchanged: not good enough evidence to promote or to demote (LRN-D2); the schedule step below still runs (the concept was practised).
- *Explained*: `lastArticulation := Explained`; `box := 1`; `state := Practicing` if `indepSessions ≠ ∅`, else `Met`.
- *every step last*: `lastAt := occurredAt`, `nextAt := lastAt + interval(box)` with `interval = [0, 1, 2, 4, 7]` days for boxes 1–5 (LRN-D3: a provisional table of non-negative entries), `lastKey := key(e)`, `lastInquiry := inquiry(e)`.

Commands: `ApplyEvidence(e)` (from the consumer, LRN-P1), `ApplySession(l)` (the same, for a session fact), `RenderReport(v)` (appends a report), `Purge` (deletion, also of reports). `ApplyEvidence`: if `(e.eventId, e.concept) ∈ E`, no change (the same record
again is a *duplicate*; the same key with other content is a *conflict*, and the first record stands); else `E := E ∪ {e}` and `version := version + 1`; if `key(e) > σ(e.concept).lastKey`, the incremental path applies one step of `F` to
`σ(e.concept)`; otherwise `σ(e.concept) := F(E_concept)` (recompute). `ApplySession` does the same for `Life`, with no concept touched. `Purge`: `E := ∅`, `Life := ∅`, `σ := ∅`, `version := 0`, no reports.

**Assumptions**: **A1** `progress.evidence` has a unique `(learner_id, event_id, concept_id)` and is written only through `ApplyEvidence`; **A2** the consumer's transaction holds the learner gate's share lock (`004` FAM-P1): the gate's own transaction
(`ChildGate.token`, `FOR SHARE`) is held open around the store's, from before it begins until after it has committed (`FamilyGate`, LRN-D11); **A3** the outbox relay of `009-platform` delivers every outbox row at least once, in any order,
possibly duplicated; **A4** the transactions of one learner never interleave: a write transaction locks the learner's row after the learner gate's share lock (a share lock does not keep two consumers of one learner apart), so `ApplyEvidence`
is a read-modify-write that no other write interleaves with and `version` has no gaps; **A5** (added LRN-2026-12-03 b) the consumer applies all the evidence records of one event, one for each concept of its claim, in one transaction, so that an
event takes effect wholly or not at all (a crash test between two records of one event).

**Standard rehydration and upcasting (O4, O5)**: the snapshot is a cache of `F(E)`; rehydration recomputes it from `E`, which by LRN-I1 gives the stored snapshot; upcasters map evidence records field by field and are property-tested to preserve
`F`. No upcaster maps the earlier record (a word, an introduction or recall kind) to a concept record: a word is not a concept, and nothing was deployed, so no learner has data in it; the migration of the redefinition drops the earlier rows.

**Kept from the earlier build (LRN-2026-11-28 and LRN-2026-11-29), re-made with the code**: `LearnerProgress` is a frozen value whose methods return the next state and a result (`Applied`, `Duplicate`, `Conflict`); `F` is `step` and `fold` of the concept module; an
evidence record carries the inquiry, its version and the claim (read only by the progress view: `σ.lastInquiry`, the inquiry of the last record in canonical order, and the claims resolved per inquiry) and nothing else of the published event. The consumer asks the learner gate in every
transaction and keeps no token; the tokens are `family.contracts.GateToken`s, and the repository asks the token again before it writes (`require`: for this learner, with consent and the scope `core`, and current, that is, read in a transaction
that has not ended), so that a hold of the gate that has lapsed refuses the write. `processed_events` has one row per event id: the latest outcome, except that an applied row is never replaced, so an event dropped while consent was not active and
delivered again under a new consent ends up applied; a drop for lack of consent is written without the learner (FAM-P1). The word *met* in a report means "has evidence": `F` folds the first record of an unseen concept as its meeting, so the report
agrees with `σ` for a concept whose first evidence was a supported or explained one. The `localDay` of a record is an input fixed at intake (LRN-D9): the invariants are stated over the recorded days.

---

### LRN-I1 · Evidence-determined state

- **Kind**: aggregate (`LearnerProgress`)
- **Enforced by**: `ApplyEvidence` (set semantics; incremental path only when `key(e) > lastKey`)
- **P**: for every concept `c`, `σ(c) = F(E_c)` in canonical order; hence applying an evidence record that is already in `E` changes nothing, and applying any set of records in any order yields the same state.
- **CTI**: `σ(c).lastKey` is smaller than the key of a record already in `E_c` (unreachable). The state can still satisfy P for the records so far; a new record whose key lies between `lastKey` and that record's key takes the incremental path
  and is folded after a record it should precede, so `σ(c) ≠ F(E_c)`.
- **S**: **S1** `E` holds each `(eventId, concept)` once (A1); **S2** `σ(c).lastKey = max{key(e) | e ∈ E_c}` (or ⊥ when `E_c = ∅`).
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: `E = ∅`, `σ = ∅`, and `F(∅)` is `Unseen` for every concept.
  - *Consecution (O2)*: a duplicate changes nothing. A new `e` with `key(e) > lastKey`: by S2 it is the last record of `E_c ∪ {e}` in canonical order, so one step of `F` on `σ(c) = F(E_c)` gives `F(E_c ∪ {e})`, and `lastKey := key(e)`
    is the new maximum (S2′). Otherwise the concept is recomputed: `σ(c) := F(E_c ∪ {e})`, whose `lastKey` is the maximum. Other concepts are untouched (the other records of the same event are separate applications of the same case). `Purge` returns to Init.
  - *Implication (O3)*: J ⇒ P; order independence follows because `F` depends only on the set `E_c` sorted by key.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `LRN-I1/pt-init`; `LRN-I1/pt-step` (J-states built as `F` of random evidence sets; a new, duplicate, early or late record); `LRN-I1/pt-trace` (random sequences, then the same multiset permuted and duplicated: equal state)
  - *Mutants*: `LRN-I1/mu-1` the incremental path taken for every new record (to be re-made with the code (2026-12-03)); `LRN-I1/mu-2` the duplicate check removed (`E` as a list) (to be re-made with the code (2026-12-03)); `LRN-I1/mu-3` canonical order by
    `occurredAt` only (ties broken by arrival) (to be re-made with the code (2026-12-03)); `LRN-I1/mu-4` `lastKey` taken from the arriving record on the recompute path too (it goes backwards on a late record; as first written,
    "not updated on recompute", the mutant was equivalent: on a recompute the maximum key is unchanged, so a stale `lastKey` is the right one; clarified LRN-2026-11-28; to be re-made with the code (2026-12-03))
  - *Unit*: two records with the same `occurredAt` in either arrival order; the two records of one event (two concepts) in either order; a late record before an earlier articulation; the claims resolved per inquiry are exactly the distinct `(inquiry, claim)` pairs of the evidence
  - *Integration*: the unique `(learner_id, event_id, concept_id)` against PostgreSQL; rehydration recomputes the stored snapshot
  - *Golden*: GS-LEARN-03
  - *Formal*: n/a
- **Re-read (LRN-2026-12-03 b)**: unchanged in meaning. The node is the concept, not the word, and the record is keyed by `(eventId, concept)` because one resolved question can credit several concepts (`001`: a claim lists the concepts it bears on); the proof is the same with that key. Nothing is weakened.

### LRN-I2 · Understanding soundness

- **Kind**: aggregate (`LearnerProgress`)
- **Enforced by**: the `Independent`, `Supported`, `Unverified` and `Explained` steps of `F`
- **P**: (a) `σ(c).state = Understood` ⇒ `E_c` holds `Independent` (confidently heard) articulations from at least two distinct sessions on at least two distinct local days, and the latest record of `c` in canonical order that is not `Unverified` is
  `Independent`; (b) `conf(σ(c)) = high` ⇒ `E_c` holds an `Independent` record and the latest record that is not `Unverified` is `Independent`. An `Unverified`, `Supported` or `Explained` record never makes a concept understood or its confidence high.
- **CTI**: `σ(c).indepDays = {d1, d2}` while `E_c` holds independent articulations on `d1` only (unreachable). The state satisfies P (`c` is `Practicing`); an independent articulation in a new session on `d1` makes `c` `Understood` with one day of evidence,
  violating P (a).
- **S**: LRN-I1 (`σ(c) = F(E_c)`), and the fold lemma: in `F`, `indepSessions` and `indepDays` are exactly the sessions and days of the `Independent` records folded so far (an `Unverified` step changes neither); `lastArticulation` is the outcome of the last folded
  record that is not `Unverified` (⊥ if there is none); and `state = Understood` only right after an `Independent` record with both counts ≥ 2, or after an `Unverified` step that left it unchanged.
- **J**: P ∧ LRN-I1 ∧ fold lemma
- **Proof**:
  - *Init (O1)*: no concept is `Understood` and no confidence is high.
  - *Consecution (O2)*: by LRN-I1 the snapshot after any `ApplyEvidence` is `F(E′_c)`. By induction over the fold: `Understood` is set only by an `Independent` record with `|indepSessions| ≥ 2 ∧ |indepDays| ≥ 2`, which are the sets of the records folded so far;
    a later `Supported` or `Explained` record sets `Practicing` or `Met` and `lastArticulation`; an `Unverified` record changes neither the counts nor the state nor `lastArticulation`; so at the end of the fold, `Understood` implies the counts over `E_c` and that the last
    record other than an unverified one is independent (a). `conf` is `high` exactly when `lastArticulation = Independent` (LRN-D15), which the fold lemma identifies with the last record that is not `Unverified`, so (b).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `LRN-I2/pt-init`; `LRN-I2/pt-step` (snapshots `F(E)` for random `E`, one more record of each outcome; the confidence at every state); `LRN-I2/pt-trace`
  - *Mutants*: `LRN-I2/mu-1` understanding after two sessions on one day (`indepDays` check removed) (to be re-made with the code (2026-12-03)); `LRN-I2/mu-2` a `Supported` articulation counted as independent (to be re-made with the code (2026-12-03));
    `LRN-I2/mu-3` no demotion after an `Explained` outcome (as first written, after a failed recall; to be re-made with the code (2026-12-03)); `LRN-I2/mu-4` an `Unverified` articulation counted as independent (a doubtful hearing makes a concept understood
    and its confidence high; to be re-made with the code (2026-12-03))
  - *Unit*: two sessions on one day → `Practicing`; two days → `Understood`; understood then explained → `Practicing`; one independent and one unverified articulation on two days → not `Understood`; two independent articulations in one session across midnight → not
    `Understood`; an `Unverified` record after an `Independent` one leaves the confidence high; an `Explained` one makes it low
  - *Integration*: rehydration recomputes the same state from the stored evidence; understanding through the consumer in every delivery order
  - *Golden*: GS-LEARN-03, GS-ASR-04
  - *Formal*: n/a
- **Clarification (LRN-2026-12-03 b)**: the two counts say exactly "independent articulation in two sessions on two different days": a bipartite relation between sessions and days (an edge for each independent record) in which both projections have at least two members
  and neither has an isolated member contains two edges that share neither a session nor a day (a matching of size 2: a single vertex covering every edge would leave one projection with one member), so `|indepSessions| ≥ 2 ∧ |indepDays| ≥ 2` holds exactly when two independent
  records lie in two different sessions on two different local days.
- **Re-read (LRN-2026-12-03 b)**: the earlier statement was "`Mastered` ⇒ independent, confidently heard recall in two sessions on two days, the latest verified recall independent; an `Unverified` recall never counts". Restated for concepts: `Understood`, *articulation* in place of recall,
  and `Explained` in place of a failed recall (the tutor's explanation demotes: the claim was stated by the tutor). Conjunct (b), the confidence, is new and follows the brief ("high only for independent, confidently heard articulation"); the rest is the earlier meaning. Strengthened; nothing is weakened.

### LRN-I3 · Schedule well-formedness

- **Kind**: aggregate (`LearnerProgress`)
- **Enforced by**: the box and schedule step of `F`
- **P**: for every concept with evidence, `box ∈ 1..5` and `nextAt = lastAt + interval(box) ≥ lastAt`, where `interval` is the table of LRN-D3 (every entry ≥ 0); an `Unseen` concept has no box and no schedule.
- **CTI**: none: P is inductive, because every path that writes `box` (the incremental step and the recompute) caps it at 5, floors it at 1, and recomputes `nextAt` from the new `box` and `lastAt` in the same step.
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: no concept has evidence.
  - *Consecution (O2)*: meeting a concept sets box 1; an `Independent` articulation sets `min(box + 1, 5)`; an `Explained` outcome sets 1; a `Supported` or `Unverified` one keeps a box in 1..5 (or the box 1 that meeting an `Unseen` concept set); each step sets `nextAt` from the new box and `lastAt`,
    and every interval is ≥ 0. `Purge` returns to Init.
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `LRN-I3/pt-init`; `LRN-I3/pt-step` (snapshots with every box and outcome); `LRN-I3/pt-trace` (long runs of independent articulations)
  - *Mutants*: `LRN-I3/mu-1` the cap at 5 removed (to be re-made with the code (2026-12-03)); `LRN-I3/mu-2` `nextAt` computed from the old box (to be re-made with the code (2026-12-03)); `LRN-I3/mu-3` an `Explained` outcome decrements the box instead of resetting it to 1
    (as first written, a failed recall; to be re-made with the code (2026-12-03))
  - *Unit*: six independent articulations stay in box 5; intervals per box; an explanation resets the box
  - *Integration*: the due-review query against PostgreSQL returns exactly the concepts with `nextAt ≤ now`
  - *Golden*: n/a
  - *Formal*: n/a
- **Re-read (LRN-2026-12-03 b)**: unchanged in meaning for concepts. The reset follows an `Explained` outcome where it followed a failed recall; the proof holds for any interval table of non-negative entries, so LRN-Q1 (intervals for adult learners) changes the table and not the invariant.

### LRN-I4 · The learner's report states only what the evidence shows

- **Kind**: aggregate (`LearnerProgress`, with its report snapshots)
- **Enforced by**: `RenderReport`, a pure function of `σ`, `E` and `Life` read in one transaction; the typed report record and its fixed English templates; intake that keeps no affect, perception or score field (LRN-D6)
- **P**: every report `R` of a learner (the learner's own and, for a minor, the guardian's copy: one snapshot, LRN-D16), rendered at cut-off `v` (a version of the learner's progress, LRN-D8), (a) lists as *met* exactly the concepts with evidence in `E≤v`, each with the day of
  its first evidence; (b) lists as *put into their own words* exactly the concepts with an `Independent` record in `E≤v` (never one whose evidence is only unverified, supported or explained) and as *understood* exactly the concepts whose fold `F(E≤v_c)` is `Understood`;
  (c) states session counts and active minutes equal to those of `Life≤v` within the report's period (all of `Life≤v` when it has none; the concept lists are cumulative and dated, so the week's new concepts are those dated in the week; LRN-D8); and (d) contains no field
  outside its typed set: no statement about the learner's feelings, attention, effort, difficulty or frustration, no comparison with other learners, no score, percentage, ranking or streak, and no text written by a model (constitution X: no fabricated progress).
- **CTI**: a stale snapshot `σ(c).state = Understood` while `F(E_c) = Practicing` (unreachable under LRN-I1). The state satisfies P (no report yet); `RenderReport` reads `σ` and lists `c` as understood, violating (b).
- **S**: **S4.1** LRN-I1 (`σ = F(E)`); **S4.2** `RenderReport` reads `σ`, `E` and `Life` in one repeatable-read transaction (or under the learner's row lock) and records as `v` the version it read, and a report is never edited afterwards; **S4.3** the report is a closed record of typed
  fields (sets of concept references with dates, counts, durations) rendered by fixed templates with no free-text slot, and no model is called on the report path (import contract: `progress` may not import `platform.model_gateway`); **S4.4** an evidence record keeps only
  `outcome`, `sessionId`, `occurredAt`, `localDay`, the concept, the inquiry and the claim: intake drops the scaffold level, the follow-up and frustration counts, the grade, the label of every contribution and the learner's words, so no affect, perception or score value exists in `E`.
- **J**: P ∧ S4.1 ∧ S4.2 ∧ S4.3 ∧ S4.4
- **Proof**:
  - *Init (O1)*: no evidence, no report.
  - *Consecution (O2)*: `ApplyEvidence` preserves S4.1 (LRN-I1) and S4.4 (intake) and changes no stored report (S4.2), each of which keeps its own `v`. `RenderReport` reads `σ`, `E` and `Life` in one snapshot (S4.2); by S4.1 `σ = F(E)` at that snapshot, so *met* is the concepts with
    evidence (a), *put into their own words* is the concepts with an `Independent` outcome and *understood* is `F`'s `Understood` (b), the counts come from `Life` at the same snapshot (c), and S4.3 leaves no other field (d); by S4.4 no affect, perception or score value could be rendered even
    through a typed field. `Purge` removes `E`, `σ` and every report of the learner (FAM-P1).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: `σ` by LRN-I1; reports are immutable snapshots, never upcast in place; the nightly audit re-renders every report from the stored `E≤v` and compares (SC-LRN-4).
- **Evidence**:
  - *Property*: `LRN-I4/pt-init`; `LRN-I4/pt-step` (random evidence sets with every outcome, including unverified, supported and explained, and session facts; render, then recompute every field from `E≤v` and `Life≤v`); `LRN-I4/pt-trace` (interleavings of out-of-order
    and duplicated `ApplyEvidence` with `RenderReport`)
  - *Mutants*: `LRN-I4/mu-1` *put into their own words* lists concepts met with a supported or explained outcome (as first written, introduced words; to be re-made with the code (2026-12-03)); `LRN-I4/mu-2` an `Unverified` articulation is listed as put into the learner's own words (to be re-made with the code (2026-12-03)); `LRN-I4/mu-3` the report states the current `v` over the contents of an older snapshot (the lists come from `E≤v′` with `v′ < v`; the audit that re-renders at the stated cut-off finds it; to be re-made with the code (2026-12-03)); `LRN-I4/mu-4` the template
    adds a line about how the week went, inferred from typed fields (when the concepts met outnumber those put into words, "some concepts seemed hard": a claim about difficulty that no record holds; to be re-made with the code (2026-12-03))
  - *Unit*: a report with no evidence; a concept with only unverified articulations appears as met, not as put into words; the learner's text and the guardian's copy render the same fields; the golden English texts byte for byte; no line about feelings, difficulty, effort or comparison
  - *Integration*: against PostgreSQL, a report rendered while evidence is being applied (repeatable read gives one snapshot); the nightly audit re-renders every report; the report endpoint serves a report only to the learner it concerns and, for a minor, to their guardian (`009-platform` PLT-P2)
  - *Golden*: GS-LEARN-04, GS-PRIV-01
  - *Formal*: n/a
- **Re-read (LRN-2026-12-03 b)**: the earlier statement was "every guardian report states exactly what the evidence shows; no unverified recall as learned, no feelings, attention, comparisons or model text". Restated: the learner's own report is the subject, and a minor's guardian receives the same snapshot; "recalled on their own" is now "put into their
  own words", "mastered" is "understood", and the earlier "no score" is made explicit with "percentage, ranking and streak" (the brief: "no scores, rankings, comparisons or claims about feelings"; `001` TUT-I9: no pressure, no streaks). Intake drops the rubric coverage as well, so no fraction of the rubric can become a score. Strengthened in what it forbids; nothing is weakened.

---

### LRN-P1 · Exactly-once effect of evidence

- **Kind**: process (`001`'s outbox, `009`'s relay, the evidence consumer, `004`'s learner gate)
- **Enforced by**: outbox rows written in the committing transaction (`001` TUT-D13); the consumer's transaction (gate share lock, `ApplyEvidence` for every record of the event, `processed_events` row); set semantics (LRN-I1); the gate's `Deleted` status
- **P**: (a) every evidence record affects the learner's state at most once, and the records of one event take effect together or not at all; (b) while the learner's consent stays active, every published evidence event is eventually applied; (c) while the learner's consent is not
  active (after a revocation or a deletion commits), no evidence is applied, and a redelivery after a purge does not bring data back; a consent granted again is a new consent (`004` FAM-I1, epoch + 1) and evidence delivered under it is applied (clarified LRN-2026-11-28).
- **CTI**: a consumer that does not check the gate. After a deletion purges the learner's rows, the relay redelivers an outbox row; the state satisfies P (nothing applied after the purge yet); the consumer applies it and re-creates the learner's evidence, violating (c).
- **S**: **S1** every evidence event in `progress` was in a committed outbox row (outbox written atomically with the session event); **S2** the consumer applies an event only in a transaction holding the learner gate's share lock with status `Granted` and scope core (A2), the token is used
  only in that transaction, and the repository refuses to write under a token that does not permit it or is no longer current (`004`'s A3; LRN-2026-11-29, a strengthening); **S3** `ApplyEvidence` has set semantics (LRN-I1), the records of an event are applied in one transaction (A5), and
  `processed_events(event_id)` is unique and written in the same transaction, an applied row never replaced; **S4** deletion sets the gate to `Deleted` (absorbing, `004` FAM-I1) before the purge.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: nothing published or applied.
  - *Consecution (O2)*: *publish* (a session event with its outbox row) changes nothing here (S1). *Deliver* `e` (first time, duplicate or out of order): the consumer locks the gate (S2); with an active consent it applies each record of `e`, each a no-op if already in `E` (S3, a);
    with a revoked or deleted consent it records the drop and applies nothing (c). *Crash* inside the consumer's transaction, between two records of one event as well: nothing commits (A5), and the relay redelivers (A3). *Revoke* and *delete* take the gate's exclusive lock, so they serialize
    with every consumer transaction: a consumer committing after them saw the new status and applied nothing (c). *Purge* after `Deleted`: later deliveries see `Deleted` (S4, c).
  - *Implication (O3)*: J ⇒ P (a), (c).
  - *Rehydration and upcasting (O4, O5)*: covered by the crash case.
- **Liveness**: (b) under weak fairness of the relay (every undelivered row is eventually delivered, A3) and an available database, every evidence event of a learner with active consent is applied; SC-LRN-1 measures the delay.
- **Evidence**:
  - *Property*: `LRN-P1/pt-init`; `LRN-P1/pt-step` (protocol states: outbox rows, delivered and processed sets, gate status; any delivery, crash, revoke, delete); `LRN-P1/pt-trace` (random interleavings of publishes, duplicated and reordered deliveries, consumer crashes, revocations and deletions)
  - *Mutants*: `LRN-P1/mu-1` the gate check removed from the consumer (rewritten for the new reading of the token; to be re-made with the code (2026-12-03)); `LRN-P1/mu-2` the gate token reused across transactions (the first delivery's token cached per learner, as a batch would reuse it; rewritten for the new reading of the
    token; to be re-made with the code (2026-12-03)); `LRN-P1/mu-3` `processed_events` written after the commit of the state change (to be re-made with the code (2026-12-03)); `LRN-P1/mu-4` (added 2026-11-29) the repository does not ask the token before it writes (to be re-made with the code (2026-12-03)); `LRN-P1/mu-5` (added)
    the adapter gives the gate row back before the store has committed, so a revocation is not ordered after the write (to be re-made with the code (2026-12-03)); `LRN-P1/mu-6` (added) a token whose status is none of `004`'s is read as no reason to drop (fail open; to be re-made with the code (2026-12-03))
  - *Unit*: a delivery for a revoked learner is dropped with its reason recorded; the token is read in every transaction; every status of `004`'s gate maps to its drop reason and an unknown one drops (fail closed); a repository refuses a write under a token that does not permit it, has ended, or was never read in a transaction; an event that credits two concepts is
    applied for both or for neither
  - *Integration*: against PostgreSQL and `004`'s real gate (the family storage on the same database, read as its own role; `tests/integration/cross` runs a revocation, a deletion and a re-consent across progress, vision and safety on it): the consumer killed between statements, and between the two records of one event; a write after the hold of the gate
    lapsed is refused; the application role has no privilege on `family`; a revocation racing a consumer transaction (the row locks serialize them); a redelivery after a purge
  - *Golden*: GS-CONSENT-01
  - *Formal*: n/a (SHOULD: `formal/progress/EvidenceDelivery.tla` if the relay changes)
- **Re-read (LRN-2026-12-03 b)**: unchanged in meaning. The gate is the learner gate (`ChildGate` in code until the mechanical rename), consent is the learner's own (an adult) or the guardian's (a minor), and the unit of application is an event, which may carry several evidence records (A5, new: they take effect together). Nothing is weakened.
