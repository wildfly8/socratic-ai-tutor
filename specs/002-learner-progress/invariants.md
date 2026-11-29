# Invariants: Learner progress

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-11-29 (LRN-2026-11-29: `004`'s gate and `003`'s types)

## The model

**`LearnerProgress`** (one per learner). An evidence record is `e = {eventId, sessionId, item, kind, outcome,
occurredAt, localDay}` with `kind ∈ {Introduction, Recall}`; for an introduction `outcome ∈ {Correct(h), Revealed}`, for a
recall `outcome ∈ {Independent, Unverified, Supported, Failed}` (from `001`'s `QuestionResolved`: `Check` with
`Correct(0, Confident)`, `Correct(0, Doubtful)`, `Correct(h > 0, ·)`, `Revealed`). Intake keeps only these fields: `frus`,
grades and classifications other than the outcome are not part of the record (LRN-I4 S4.4). `key(e) = (occurredAt,
eventId)`. A **report** `R = report(E, Life, v)` is an immutable snapshot rendered at cut-off `v` (the learner's
applied version, below; LRN-D8) from `σ`, `E` and the lesson-lifecycle facts `Life` (the closed lessons: whether each
completed and its active seconds, from `tutoring.lifecycle`) through a typed template (LRN-D6).

State: `E` (the set of evidence records, by `eventId`); `Life` (the set of lesson facts, by `eventId`); the learner's
`version` (the number of distinct facts applied so far; every fact in `E` or `Life` carries the version at which it was applied,
`seq`, and the `seq` values are exactly 1 to `version`); per word `w` a snapshot `σ(w) = {state, box, lastAt, nextAt,
indepSessions, indepDays, lastRecall, lastKey, lastVersion}`. `E≤v` and `Life≤v` are the records with `seq ≤ v`.

The fold `F` over `E_w` in canonical (key) order, starting from `{Unseen, box ⊥}`:
- *Introduction*: if `Unseen` → `Introduced`, `box := 1`; `lastAt := occurredAt`.
- *Recall(Independent)*: (if `Unseen`, first as an introduction) `indepSessions ∪= {sessionId}`, `indepDays ∪= {localDay}`,
  `box := min(box + 1, 5)`, `lastRecall := Independent`; `state := Mastered` if `|indepSessions| ≥ 2 ∧ |indepDays| ≥ 2`,
  else `Practicing`.
- *Recall(Supported)*: (if `Unseen`, first as an introduction) `lastRecall := Supported`; `box` unchanged; `state :=
  Practicing` if `indepSessions ≠ ∅`, else `Introduced`.
- *Recall(Unverified)*: (if `Unseen`, first as an introduction) `box`, `state` and `lastRecall` unchanged: not good enough
  evidence to promote or to demote (LRN-D2); the schedule step below still runs (the word was practised).
- *Recall(Failed)*: (if `Unseen`, first as an introduction) `lastRecall := Failed`; `box := 1`; `state := Practicing` if
  `indepSessions ≠ ∅`, else `Introduced`.
- every step: `lastAt := occurredAt`, `nextAt := lastAt + interval(box)` with `interval = [0, 1, 2, 4, 7]` days for boxes
  1–5, `lastKey := key(e)`.

Commands: `ApplyEvidence(e)` (from the consumer, LRN-P1), `ApplyLesson(l)` (the same, for a lesson fact),
`RenderReport(v)` (appends a report), `Purge` (deletion, also of reports). `ApplyEvidence`: if `e.eventId ∈ E`, no
change (the same record again is a *duplicate*; the same id with other content is a *conflict*, and the first record stands);
else `E := E ∪ {e}` and `version := version + 1`; if `key(e) > σ(e.item).lastKey`, the incremental path applies one step of
`F` to `σ(e.item)`; otherwise `σ(e.item) := F(E_item)` (recompute). `ApplyLesson` does the same for `Life`, with no word
touched. `Purge`: `E := ∅`, `Life := ∅`, `σ := ∅`, `version := 0`, no reports.

**Assumptions**: **A1** `progress.evidence` has a unique `(learner_id, event_id)` and is written only through
`ApplyEvidence`; **A2** the consumer's transaction holds the child gate's share lock (`004` FAM-P1): the gate's own transaction (`ChildGate.token`, `FOR SHARE`) is held open around the store's, from before it begins until after it has committed (`FamilyGate`, amended LRN-2026-11-29); **A3** the outbox relay
of `009-platform` delivers every outbox row at least once, in any order, possibly duplicated; **A4** (added
LRN-2026-11-28) the transactions of one learner never interleave: a write transaction locks the learner's row after the child
gate's share lock (a share lock does not keep two consumers of one learner apart), so `ApplyEvidence` is a read-modify-write
that no other write interleaves with and `version` has no gaps.

**Standard rehydration and upcasting (O4, O5)**: the snapshot is a cache of `F(E)`; rehydration recomputes it from `E`,
which by LRN-I1 gives the stored snapshot; upcasters map evidence records field by field and are property-tested to
preserve `F`.

**As built (LRN-2026-11-28), refinements that leave every P and J unchanged except where an entry says so**: `LearnerProgress`
(`progress/domain/progress.py`) is a frozen value whose methods return the next state and a result (`Applied`, `Duplicate`,
`Conflict`); `F` is `word.step` and `word.fold`; an evidence record also carries the item's version (read only by due
reviews, as `σ.lastVersion`, the version of the last record in canonical order) and keeps nothing else of the published
event; intake drops `frus`, the hint level, the grade and every classification after deciding the outcome. The consumer
asks the child gate in every transaction and keeps no token; the tokens are `family.contracts.GateToken`s since LRN-2026-11-29, and the repository asks the token again before it writes (`require`: for this learner, with consent and the scope `core`, and current, that is, read in a transaction that has not ended), so that a hold of the gate that has lapsed refuses the write. `processed_events` has one row per event id: the latest outcome,
except that an applied row is never replaced, so an event dropped while consent was not active and delivered again under a new
consent ends up applied; a drop for lack of consent is written without the learner (FAM-P1). The word `met` in a report means
"has evidence": `F` folds the first recall of an unseen word as its introduction, so the report agrees with `σ` for a word whose
introduction never arrived.

---

### LRN-I1 · Evidence-determined state

- **Kind**: aggregate (`LearnerProgress`)
- **Enforced by**: `ApplyEvidence` (set semantics; incremental path only when `key(e) > lastKey`)
- **P**: for every word `w`, `σ(w) = F(E_w)` in canonical order; hence applying an evidence record that is already in `E`
  changes nothing, and applying any set of records in any order yields the same state.
- **CTI**: `σ(w).lastKey` is smaller than the key of a record already in `E_w` (unreachable). The state can still satisfy P
  for the records so far; a new record whose key lies between `lastKey` and that record's key takes the incremental path
  and is folded after a record it should precede, so `σ(w) ≠ F(E_w)`.
- **S**: **S1** `E` holds each `eventId` once (A1); **S2** `σ(w).lastKey = max{key(e) | e ∈ E_w}` (or ⊥ when `E_w = ∅`).
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: `E = ∅`, `σ = ∅`, and `F(∅)` is `Unseen` for every word.
  - *Consecution (O2)*: a duplicate changes nothing. A new `e` with `key(e) > lastKey`: by S2 it is the last record of
    `E_w ∪ {e}` in canonical order, so one step of `F` on `σ(w) = F(E_w)` gives `F(E_w ∪ {e})`, and `lastKey := key(e)`
    is the new maximum (S2′). Otherwise the word is recomputed: `σ(w) := F(E_w ∪ {e})`, whose `lastKey` is the maximum.
    Other words are untouched. `Purge` returns to Init.
  - *Implication (O3)*: J ⇒ P; order independence follows because `F` depends only on the set `E_w` sorted by key.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `LRN-I1/pt-init`; `LRN-I1/pt-step` (J-states built as `F` of random evidence sets; a new, duplicate, early
    or late record); `LRN-I1/pt-trace` (random sequences, then the same multiset permuted and duplicated: equal state)
  - *Mutants*: `LRN-I1/mu-1` the incremental path taken for every new record; `LRN-I1/mu-2` the duplicate check removed
    (`E` as a list); `LRN-I1/mu-3` canonical order by `occurredAt` only (ties broken by arrival); `LRN-I1/mu-4`
    `lastKey` taken from the arriving record on the recompute path too (it goes backwards on a late record; as first written,
    "not updated on recompute", the mutant was equivalent: on a recompute the maximum key is unchanged, so a stale `lastKey` is
    the right one; clarified LRN-2026-11-28)
  - *Unit*: two records with the same `occurredAt` in either arrival order; a late record before an earlier recall
  - *Integration*: the unique `(learner_id, event_id)` against PostgreSQL; rehydration recomputes the stored snapshot
  - *Golden*: GS-LEARN-03
  - *Formal*: n/a

### LRN-I2 · Mastery soundness

- **Kind**: aggregate (`LearnerProgress`)
- **Enforced by**: the `Recall` steps of `F`
- **P**: `σ(w).state = Mastered` ⇒ `E_w` holds independent (confidently heard) recalls from at least two distinct
  sessions on at least two distinct local days, and the latest recall of `w` in canonical order that is not `Unverified`
  is independent; an `Unverified` recall never counts toward mastery.
- **CTI**: `σ(w).indepDays = {d1, d2}` while `E_w` holds independent recalls on `d1` only (unreachable). The state
  satisfies P (`w` is `Practicing`); an independent recall in a new session on `d1` makes `w` `Mastered` with one day of
  evidence, violating P.
- **S**: LRN-I1 (`σ(w) = F(E_w)`), and the fold lemma: in `F`, `indepSessions` and `indepDays` are exactly the sessions and
  days of the `Independent` recalls folded so far (an `Unverified` step changes neither), and `state = Mastered` only right
  after an independent recall with both counts ≥ 2, or after an `Unverified` step that left it unchanged.
- **J**: P ∧ LRN-I1 ∧ fold lemma
- **Proof**:
  - *Init (O1)*: no word is `Mastered`.
  - *Consecution (O2)*: by LRN-I1 the snapshot after any `ApplyEvidence` is `F(E′_w)`. By induction over the fold:
    `Mastered` is set only by an independent recall with `|indepSessions| ≥ 2 ∧ |indepDays| ≥ 2`, which are the sets of the
    records folded so far; a later supported or failed recall sets `Practicing` or `Introduced`; an `Unverified` recall
    changes neither the counts nor the state; so at the end of the fold, `Mastered` implies the counts over `E_w` and that
    the last recall other than an unverified one is independent.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `LRN-I2/pt-init`; `LRN-I2/pt-step` (snapshots `F(E)` for random `E`, one more record of each kind);
    `LRN-I2/pt-trace`
  - *Mutants*: `LRN-I2/mu-1` mastery after two sessions on one day (`indepDays` check removed); `LRN-I2/mu-2` a supported
    recall counted as independent; `LRN-I2/mu-3` no demotion after a failed recall; `LRN-I2/mu-4` an `Unverified` recall
    counted as independent (a doubtful answer makes a word mastered)
  - *Unit*: two sessions on one day → `Practicing`; two days → `Mastered`; mastered then failed → `Practicing`; one
    independent and one unverified recall on two days → not `Mastered`
  - *Integration*: rehydration recomputes the same state from the stored evidence
  - *Golden*: GS-LEARN-03, GS-ASR-04
  - *Formal*: n/a

### LRN-I3 · Schedule well-formedness

- **Kind**: aggregate (`LearnerProgress`)
- **Enforced by**: the box and schedule step of `F`
- **P**: for every word with evidence, `box ∈ 1..5` and `nextAt = lastAt + interval(box) ≥ lastAt`; an `Unseen` word has
  no box and no schedule.
- **CTI**: none: P is inductive, because every path that writes `box` (the incremental step and the recompute) caps it at
  5, floors it at 1, and recomputes `nextAt` from the new `box` and `lastAt` in the same step.
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: no word has evidence.
  - *Consecution (O2)*: an introduction sets box 1; an independent recall sets `min(box + 1, 5)`; a failed recall sets 1; a
    supported or unverified recall keeps a box in 1..5 (or sets 1 when the word was `Unseen`); each step sets `nextAt` from the new box
    and `lastAt`, and every interval is ≥ 0. `Purge` returns to Init.
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `LRN-I3/pt-init`; `LRN-I3/pt-step` (snapshots with every box and outcome); `LRN-I3/pt-trace` (long runs of
    independent recalls)
  - *Mutants*: `LRN-I3/mu-1` the cap at 5 removed; `LRN-I3/mu-2` `nextAt` computed from the old box; `LRN-I3/mu-3` a failed
    recall decrements the box instead of resetting it to 1
  - *Unit*: six independent recalls stay in box 5; intervals per box
  - *Integration*: the due-review query against PostgreSQL returns exactly the words with `nextAt ≤ now`
  - *Golden*: n/a
  - *Formal*: n/a

### LRN-I4 · Guardian reports state only what the evidence shows

- **Kind**: aggregate (`LearnerProgress`, with its report snapshots)
- **Enforced by**: `RenderReport`, a pure function of `σ`, `E` and `Life` read in one transaction; the typed report record
  and its fixed templates (Korean and English); intake that keeps no affect or perception field (LRN-D6)
- **P**: every guardian report `R` of a learner, rendered at cut-off `v` (a version of the learner's progress, LRN-D8), (a) lists
  as *met* exactly the items with evidence in `E≤v` (an introduction, or a recall, which `F` folds as the introduction of an
  unseen word), each with the day of its first evidence; (b) lists as *recalled on their own* exactly the items with an `Independent` recall in
  `E≤v` (never one whose recalls are only unverified or supported) and as *mastered* exactly the items whose fold
  `F(E≤v_w)` is `Mastered`; (c) states lesson counts and active minutes equal to those of `Life≤v` within the report's period (all of `Life≤v` when it has
  none; the word lists are cumulative and dated, so the week's new words are those dated in the week; LRN-D8); and (d) contains no
  field outside its typed set: no statement about the child's feelings, attention, effort or frustration, no comparison
  with other children, no score, and no text written by a model (constitution X: no fabricated progress).
- **CTI**: a stale snapshot `σ(w).state = Mastered` while `F(E_w) = Practicing` (unreachable under LRN-I1). The state
  satisfies P (no report yet); `RenderReport` reads `σ` and lists `w` as mastered, violating (b).
- **S**: **S4.1** LRN-I1 (`σ = F(E)`); **S4.2** `RenderReport` reads `σ`, `E` and `Life` in one repeatable-read
  transaction (or under the learner's row lock) and records as `v` the version it read, and a report is never edited
  afterwards; **S4.3** the
  report is a closed record of typed fields (sets of item references with dates, counts, durations) rendered by fixed
  templates with no free-text slot, and no model is called on the report path (import contract: `progress.reports` may not
  import `platform.model_gateway`); **S4.4** an evidence record keeps only `kind`, `outcome`, `sessionId`, `occurredAt`,
  `localDay` and the item: intake drops `frus`, grades other than the outcome and every classification, so no affect or
  perception value exists in `E`.
- **J**: P ∧ S4.1 ∧ S4.2 ∧ S4.3 ∧ S4.4
- **Proof**:
  - *Init (O1)*: no evidence, no report.
  - *Consecution (O2)*: `ApplyEvidence` preserves S4.1 (LRN-I1) and S4.4 (intake) and changes no stored report (S4.2), each
    of which keeps its own `v`. `RenderReport` reads `σ`, `E` and `Life` in one snapshot (S4.2); by S4.1 `σ = F(E)` at that
    snapshot, so *met* is the introduced items (a), *recalled on their own* is the items with an `Independent` outcome and
    *mastered* is `F`'s `Mastered` (b), the counts come from `Life` at the same snapshot (c), and S4.3 leaves no other field
    (d); by S4.4 no affect or perception value could be rendered even through a typed field. `Purge` removes `E`, `σ` and
    every report of the learner (FAM-P1).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: `σ` by LRN-I1; reports are immutable snapshots, never upcast in place; the
    nightly audit re-renders every report from the stored `E≤v` and compares (SC-LRN-4).
- **Evidence**:
  - *Property*: `LRN-I4/pt-init`; `LRN-I4/pt-step` (random evidence sets with every recall outcome, including unverified
    and supported recalls, and lifecycle facts; render, then recompute every field from `E≤v` and `Life≤v`);
    `LRN-I4/pt-trace` (interleavings of out-of-order and duplicated `ApplyEvidence` with `RenderReport`)
  - *Mutants*: `LRN-I4/mu-1` *recalled on their own* lists introduced words; `LRN-I4/mu-2` an unverified recall is listed
    as recalled on its own; `LRN-I4/mu-3` the report states the current `v` over the contents of an older snapshot (the lists come from `E≤v′` with
    `v′ < v`; the audit that re-renders at the stated cut-off finds it);
    `LRN-I4/mu-4` the template adds a line about how the child felt, inferred from typed fields (as first written, a line
    computed from `frus` with intake keeping `frus`: that needs a new field in the record, the intake and the template, which
    one patch cannot make, and S4.4 is covered by the intake tests; clarified LRN-2026-11-28)
  - *Unit*: a report with no evidence; a word with only unverified recalls appears as met, not as recalled; the Korean and
    the English templates render the same fields; the golden Korean and English texts byte for byte
  - *Integration*: against PostgreSQL, a report rendered while evidence is being applied (repeatable read gives one
    snapshot); the nightly audit re-renders every report; the report endpoint serves a report only to a guardian of that
    child (`009-platform` PLT-P2)
  - *Golden*: GS-LEARN-04, GS-ASR-04
  - *Formal*: n/a

---

### LRN-P1 · Exactly-once effect of evidence

- **Kind**: process (`001`'s outbox, `009`'s relay, the evidence consumer, `004`'s child gate)
- **Enforced by**: outbox rows written in the committing transaction (`001` TUT-D13); the consumer's transaction (gate
  share lock, `ApplyEvidence`, `processed_events` row); set semantics (LRN-I1); the gate's `Deleted` status
- **P**: (a) every evidence event affects the learner's state at most once; (b) while the learner's consent stays active,
  every published evidence event is eventually applied; (c) while the learner's consent is not active (after a revocation or a deletion commits), no
  evidence is applied, and a redelivery after a purge does not bring data back; a consent granted again is a new consent (`004`
  FAM-I1, epoch + 1) and evidence delivered under it is applied (clarified LRN-2026-11-28).
- **CTI**: a consumer that does not check the gate. After a deletion purges the learner's rows, the relay redelivers an
  outbox row; the state satisfies P (nothing applied after the purge yet); the consumer applies it and re-creates the
  learner's evidence, violating (c).
- **S**: **S1** every evidence event in `progress` was in a committed outbox row (outbox written atomically with the
  session event); **S2** the consumer applies an event only in a transaction holding the gate's share lock with status
  `Granted` and scope core (A2), the token is used only in that transaction, and the repository refuses to write under a token that does not permit it or is no longer current (`004`'s A3; amended LRN-2026-11-29, a strengthening); **S3** `ApplyEvidence` has set semantics
  (LRN-I1) and `processed_events(event_id)` is unique and written in the same transaction, an applied row never replaced; **S4** deletion sets the gate to
  `Deleted` (absorbing, `004` FAM-I1) before the purge.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: nothing published or applied.
  - *Consecution (O2)*: *publish* (a session event with its outbox row) changes nothing here (S1). *Deliver* `e` (first
    time, duplicate or out of order): the consumer locks the gate (S2); with an active consent it applies `e`, a no-op if
    `e` is already in `E` (S3, a); with a revoked or deleted consent it records the drop and applies nothing (c). *Crash*
    inside the consumer's transaction: nothing commits, and the relay redelivers (A3). *Revoke* and *delete* take the
    gate's exclusive lock, so they serialize with every consumer transaction: a consumer committing after them saw the
    new status and applied nothing (c). *Purge* after `Deleted`: later deliveries see `Deleted` (S4, c).
  - *Implication (O3)*: J ⇒ P (a), (c).
  - *Rehydration and upcasting (O4, O5)*: covered by the crash case.
- **Liveness**: (b) under weak fairness of the relay (every undelivered row is eventually delivered, A3) and an available
  database, every evidence event of a learner with active consent is applied; SC-LRN-1 measures the delay.
- **Evidence**:
  - *Property*: `LRN-P1/pt-init`; `LRN-P1/pt-step` (protocol states: outbox rows, delivered and processed sets, gate
    status; any delivery, crash, revoke, delete); `LRN-P1/pt-trace` (random interleavings of publishes, duplicated and
    reordered deliveries, consumer crashes, revocations and deletions)
  - *Mutants*: `LRN-P1/mu-1` the gate check removed from the consumer; `LRN-P1/mu-2` the gate token reused across transactions
    (the first delivery's token cached per learner, as a batch would reuse it); `LRN-P1/mu-3` `processed_events` written after the commit of the state change; `LRN-P1/mu-4` (added 2026-11-29) the repository does not ask the token before it writes; `LRN-P1/mu-5` (added) the adapter gives the gate row back before the store has committed, so a revocation is not ordered after the write; `LRN-P1/mu-6` (added) a token whose status is none of `004`'s is read as no reason to drop (fail open); `mu-1` and `mu-2` were rewritten for the new reading of the token
  - *Unit*: a delivery for a revoked learner is dropped with its reason recorded; the token is read in every transaction; every status of `004`'s gate maps to its drop reason and an unknown one drops (fail closed); a repository refuses a write under a token that does not permit it, has ended, or was never read in a transaction
  - *Integration*: against PostgreSQL and `004`'s real gate (the family storage on the same database, read as its own role; `tests/integration/cross` runs a revocation, a deletion and a re-consent across progress, vision and safety on it): the consumer killed between statements; a write after the hold of the gate lapsed is refused; the application role has no privilege on `family`; a revocation racing a consumer transaction
    (the row locks serialize them); a redelivery after a purge
  - *Golden*: GS-CONSENT-01
  - *Formal*: n/a (SHOULD: `formal/progress/EvidenceDelivery.tla` if the relay changes)
