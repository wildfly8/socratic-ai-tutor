# Invariants: Learner progress

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-11-27 (LRN-2026-11-27)

## The model

**`LearnerProgress`** (one per learner). An evidence record is `e = {eventId, sessionId, item, kind, outcome,
occurredAt, localDay}` with `kind ∈ {Introduction, Recall}`; for an introduction `outcome ∈ {Correct(h), Revealed}`, for a
recall `outcome ∈ {Independent, Supported, Failed}` (from `001`'s `QuestionResolved`: `Check` with `Correct(0)`,
`Correct(h > 0)`, `Revealed`). `key(e) = (occurredAt, eventId)`.

State: `E` (the set of evidence records, by `eventId`); per word `w` a snapshot `σ(w) = {state, box, lastAt, nextAt,
indepSessions, indepDays, lastRecall, lastKey}`.

The fold `F` over `E_w` in canonical (key) order, starting from `{Unseen, box ⊥}`:
- *Introduction*: if `Unseen` → `Introduced`, `box := 1`; `lastAt := occurredAt`.
- *Recall(Independent)*: (if `Unseen`, first as an introduction) `indepSessions ∪= {sessionId}`, `indepDays ∪= {localDay}`,
  `box := min(box + 1, 5)`, `lastRecall := Independent`; `state := Mastered` if `|indepSessions| ≥ 2 ∧ |indepDays| ≥ 2`,
  else `Practicing`.
- *Recall(Supported)*: (if `Unseen`, first as an introduction) `lastRecall := Supported`; `box` unchanged; `state :=
  Practicing` if `indepSessions ≠ ∅`, else `Introduced`.
- *Recall(Failed)*: (if `Unseen`, first as an introduction) `lastRecall := Failed`; `box := 1`; `state := Practicing` if
  `indepSessions ≠ ∅`, else `Introduced`.
- every step: `lastAt := occurredAt`, `nextAt := lastAt + interval(box)` with `interval = [0, 1, 2, 4, 7]` days for boxes
  1–5, `lastKey := key(e)`.

Commands: `ApplyEvidence(e)` (from the consumer, LRN-P1), `Purge` (deletion). `ApplyEvidence`: if `e.eventId ∈ E`, no
change; else `E := E ∪ {e}`; if `key(e) > σ(e.item).lastKey`, the incremental path applies one step of `F` to
`σ(e.item)`; otherwise `σ(e.item) := F(E_item)` (recompute). `Purge`: `E := ∅`, `σ := ∅`.

**Assumptions**: **A1** `progress.evidence` has a unique `(learner_id, event_id)` and is written only through
`ApplyEvidence`; **A2** the consumer's transaction holds the child gate's share lock (`004` FAM-P1); **A3** the outbox relay
of `009-platform` delivers every outbox row at least once, in any order, possibly duplicated.

**Standard rehydration and upcasting (O4, O5)**: the snapshot is a cache of `F(E)`; rehydration recomputes it from `E`,
which by LRN-I1 gives the stored snapshot; upcasters map evidence records field by field and are property-tested to
preserve `F`.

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
    `lastKey` not updated on recompute
  - *Unit*: two records with the same `occurredAt` in either arrival order; a late record before an earlier recall
  - *Integration*: the unique `(learner_id, event_id)` against PostgreSQL; rehydration recomputes the stored snapshot
  - *Golden*: GS-LEARN-03
  - *Formal*: n/a

### LRN-I2 · Mastery soundness

- **Kind**: aggregate (`LearnerProgress`)
- **Enforced by**: the `Recall` steps of `F`
- **P**: `σ(w).state = Mastered` ⇒ `E_w` holds independent recalls from at least two distinct sessions on at least two
  distinct local days, and the latest recall of `w` in canonical order is independent.
- **CTI**: `σ(w).indepDays = {d1, d2}` while `E_w` holds independent recalls on `d1` only (unreachable). The state
  satisfies P (`w` is `Practicing`); an independent recall in a new session on `d1` makes `w` `Mastered` with one day of
  evidence, violating P.
- **S**: LRN-I1 (`σ(w) = F(E_w)`), and the fold lemma: in `F`, `indepSessions` and `indepDays` are exactly the sessions and
  days of the independent recalls folded so far, and `state = Mastered` only right after an independent recall with both
  counts ≥ 2.
- **J**: P ∧ LRN-I1 ∧ fold lemma
- **Proof**:
  - *Init (O1)*: no word is `Mastered`.
  - *Consecution (O2)*: by LRN-I1 the snapshot after any `ApplyEvidence` is `F(E′_w)`. By induction over the fold:
    `Mastered` is set only by an independent recall with `|indepSessions| ≥ 2 ∧ |indepDays| ≥ 2`, which are the sets of the
    records folded so far; a later supported or failed recall sets `Practicing` or `Introduced`; so at the end of the fold,
    `Mastered` implies the counts over `E_w` and that the last recall is independent.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `LRN-I2/pt-init`; `LRN-I2/pt-step` (snapshots `F(E)` for random `E`, one more record of each kind);
    `LRN-I2/pt-trace`
  - *Mutants*: `LRN-I2/mu-1` mastery after two sessions on one day (`indepDays` check removed); `LRN-I2/mu-2` a supported
    recall counted as independent; `LRN-I2/mu-3` no demotion after a failed recall
  - *Unit*: two sessions on one day → `Practicing`; two days → `Mastered`; mastered then failed → `Practicing`
  - *Integration*: rehydration recomputes the same state from the stored evidence
  - *Golden*: GS-LEARN-03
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
    supported recall keeps a box in 1..5 (or sets 1 when the word was `Unseen`); each step sets `nextAt` from the new box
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

---

### LRN-P1 · Exactly-once effect of evidence

- **Kind**: process (`001`'s outbox, `009`'s relay, the evidence consumer, `004`'s child gate)
- **Enforced by**: outbox rows written in the committing transaction (`001` TUT-D13); the consumer's transaction (gate
  share lock, `ApplyEvidence`, `processed_events` row); set semantics (LRN-I1); the gate's `Deleted` status
- **P**: (a) every evidence event affects the learner's state at most once; (b) while the learner's consent stays active,
  every published evidence event is eventually applied; (c) after the learner's revocation or deletion commits, no
  evidence is applied, and a redelivery after a purge does not bring data back.
- **CTI**: a consumer that does not check the gate. After a deletion purges the learner's rows, the relay redelivers an
  outbox row; the state satisfies P (nothing applied after the purge yet); the consumer applies it and re-creates the
  learner's evidence, violating (c).
- **S**: **S1** every evidence event in `progress` was in a committed outbox row (outbox written atomically with the
  session event); **S2** the consumer applies an event only in a transaction holding the gate's share lock with status
  `Granted` and scope core (A2), and the token is used only in that transaction; **S3** `ApplyEvidence` has set semantics
  (LRN-I1) and `processed_events(event_id)` is unique and written in the same transaction; **S4** deletion sets the gate to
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
  - *Mutants*: `LRN-P1/mu-1` the gate check removed from the consumer; `LRN-P1/mu-2` the gate token reused across a batch
    of transactions; `LRN-P1/mu-3` `processed_events` written after the commit of the state change
  - *Unit*: a delivery for a revoked learner is dropped with its reason recorded
  - *Integration*: against PostgreSQL: the consumer killed between statements; a revocation racing a consumer transaction
    (the row locks serialize them); a redelivery after a purge
  - *Golden*: GS-CONSENT-01
  - *Formal*: n/a (SHOULD: `formal/progress/EvidenceDelivery.tla` if the relay changes)
