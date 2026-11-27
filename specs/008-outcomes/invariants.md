# Invariants: Outcomes and MVP acceptance

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-11-27 (OUT-2026-11-27 b)

## The model

- **`PilotProtocol`**: `status ∈ {Draft, Locked, Closed}`, `content` (endpoints, thresholds, analysis plan, randomization
  list hash, schedule rules), `lockedHash`, `amendments` (append-only, each `{date, reason, affectsPrimary: false}`).
  `Edit` (guard `Draft`), `Lock` (`lockedHash := hash(content)`), `Amend` (guard `Locked`; appends), `Close`.
- **`Enrollment`**: `seq`, `childId`, `assignment (T, U)`, `consentRef`, `assentAt`, `schedule`, `status ∈ {Active,
  Withdrawn, Completed}`. `Enroll(childId)` (guard: the protocol is `Locked`, the child has the `research` scope; takes
  `seq := nextSeq`, `nextSeq + 1`, `assignment := list[seq]`), `Withdraw`, `Complete`.
- **`AssessmentSession`**: `kind ∈ {Pre, Post, Delayed}`, `items` (the locked order for this enrollment and test:
  `(word, itemType, assets)`), `cursor`, `responses` (one per item: an answer, `Refused` or `NoResponse`), `repeats`, the
  moves `Prompt(i)`, `NeutralAck(i)`, `Repeat(i)` (at most once per item), `End`. `NeutralAck(i)`'s text is
  `ACKS[i mod |ACKS|]` (a function of the item index only).
- **Exposure index**: for each learner and word, the sessions whose frozen plan contains the word and that do not conceal
  it (`heldOut`), with their start and close times; open sessions count as exposure "now".
- **`AcceptanceDecision`**: `{protocolVersion, snapshotHash, analysisDigest, result, issuedAt}`, append-only.

**Assumptions**: **A1** the schema is written only through these commands; **A2** `hash` is SHA-256 over a canonical
serialization; the snapshot is content-addressed and immutable once written; **A3** the exposure index consumes `001`'s
`tutoring.lifecycle` topic exactly once in effect (as `002` does for evidence, LRN-P1) and reads open sessions from
`001`'s session index in the same transaction as an administration.

**Standard rehydration and upcasting (O4, O5)**: each aggregate is rebuilt from its append-only change log by the
commands, giving a J-state by O1 and O2.

---

### OUT-I1 · Protocol lock

- **Kind**: aggregate (`PilotProtocol`, with `Enrollment`'s guard)
- **Enforced by**: `Edit` only in `Draft`; `Lock` absorbing; `Enroll` requires `Locked`
- **P**: (a) after `Lock`, `hash(content) = lockedHash`; (b) `Locked` and `Closed` never return to `Draft`; (c) amendments
  after the lock are appended with `affectsPrimary = false`; (d) no enrollment exists while the protocol is `Draft`.
- **CTI**: none: P is inductive, because `Edit` is refused after the lock, no command unlocks, `Amend` only appends with the
  flag false, and `Enroll`'s guard requires `Locked`, which is absorbing.
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: a `Draft` protocol, no enrollments.
  - *Consecution (O2)*: `Lock` sets the hash (a); afterwards `Edit` is refused (a), nothing unlocks (b), `Amend` appends
    non-primary amendments (c); `Enroll` succeeds only when `Locked`, and the status never leaves `Locked`/`Closed` (d).
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I1/pt-init`; `OUT-I1/pt-step` (protocols in every status; edits, amendments, enrollments);
    `OUT-I1/pt-trace`
  - *Mutants*: `OUT-I1/mu-1` `Edit` allowed after the lock for thresholds; `OUT-I1/mu-2` `Enroll` without the lock check
  - *Unit*: an amendment after the lock cannot change the primary endpoint
  - *Integration*: the locked hash survives a PostgreSQL round trip; the analysis reads the locked content
  - *Golden*: n/a
  - *Formal*: n/a

### OUT-I2 · Assessment neutrality and completeness

- **Kind**: aggregate (`AssessmentSession`)
- **Enforced by**: the assessment envelope (`Prompt`, `NeutralAck`, `Repeat`, `End` only); `ACKS[i mod |ACKS|]`; the
  cursor; the leak check on expressive prompts
- **P**: (a) only `Prompt`, `NeutralAck`, `Repeat` and `End` are committed; (b) the acknowledgement after item `i` is
  `ACKS[i mod |ACKS|]`, whatever the answer; (c) items are prompted in the locked order, each once plus at most one repeat,
  and `End` comes only after every item has a response, `Refused` or `NoResponse`; (d) an expressive prompt never contains
  its target word.
- **CTI**: the cursor past an item that has no response (unreachable). The state satisfies P while the session runs; `End`
  is allowed at the last item, and the session ends with an item never administered, violating (c).
- **S**: **S1** every item before the cursor has exactly one response record; **S2** the acknowledgement function takes
  the item index as its only argument (by type).
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: cursor 0, no responses.
  - *Consecution (O2)*: the envelope offers only the four moves (a). `Prompt(i)` only at `i = cursor`; a response record
    moves the cursor (S1); `Repeat(i)` at most once per item; `End` only when `cursor = |items|`, which with S1 means every
    item has a record (c). `NeutralAck(i)` is computed from `i` alone (S2, b). Expressive prompts pass `leaks` against
    their target (d).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I2/pt-init`; `OUT-I2/pt-step` (sessions at every cursor with random responses; any move);
    `OUT-I2/pt-trace`
  - *Mutants*: `OUT-I2/mu-1` the acknowledgement chosen from the answer's correctness; `OUT-I2/mu-2` `End` allowed before
    the last item; `OUT-I2/mu-3` a second repeat allowed
  - *Unit*: correct and wrong answers get identical acknowledgements
  - *Integration*: an assessment through the web module and PostgreSQL records every item
  - *Golden*: n/a
  - *Formal*: n/a

### OUT-I3 · Assignment fixity and balance

- **Kind**: aggregate (`Enrollment`)
- **Enforced by**: `Enroll` (sequence number and list lookup); no command changes an assignment
- **P**: (a) an enrollment's `(T, U)` never changes; (b) `(T, U) ∈ {(A, B), (B, A)}`; (c) `(T, U) = list[seq]` of the locked
  list; (d) sequence numbers are allocated consecutively and never reused, so each completed block of four has two
  A-taught and two B-taught children.
- **CTI**: `nextSeq` at or below an allocated sequence number (unreachable). The state satisfies P; the next `Enroll` takes
  an already-used number and its list entry, violating (d).
- **S**: **S1** `nextSeq = 1 + max(allocated)` (or 1); **S2** the list is the locked one (OUT-I1).
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: no enrollments, `nextSeq = 1`.
  - *Consecution (O2)*: `Enroll` takes `nextSeq` (new by S1), sets the assignment from the locked list (c, b, S2), and
    increments `nextSeq` (S1′, d); `Withdraw` and `Complete` change the status only (a). Blocks of four in the list hold two
    of each arm by construction, so consecutive allocation keeps completed blocks balanced (d).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I3/pt-init`; `OUT-I3/pt-step` (cohorts with withdrawals; enrollments); `OUT-I3/pt-trace`
  - *Mutants*: `OUT-I3/mu-1` a withdrawn child's sequence number reused; `OUT-I3/mu-2` the arm chosen by "fewest so far"
    instead of the list; `OUT-I3/mu-3` an assignment changed on withdrawal
  - *Unit*: two concurrent enrollments get consecutive numbers
  - *Integration*: concurrent `Enroll` transactions against PostgreSQL never share a number
  - *Golden*: n/a
  - *Formal*: n/a

### OUT-I4 · Delayed-test spacing

- **Kind**: aggregate (`AssessmentSession`, with the exposure index)
- **Enforced by**: the administration of a delayed item re-checks the exposure index and open sessions in its own
  transaction (A3)
- **P**: every delayed-test item for word `w` given to learner `L` at time `t` has `lastExposure(L, w) ≤ t − 7 days`.
- **CTI**: an exposure index built only from closed sessions. With every closed session older than 7 days, P holds; a
  paused, non-concealing session containing `w` is open, the item is administered, and the session resumes the next day,
  so `w` was exposed within the window, violating P.
- **S**: **S1** open sessions count as exposure at the current time; **S2** a session that conceals `w` (`heldOut`) is not
  exposure, which is sound because concealment is enforced (TUT-I6 (c)); **S3** the check runs in the administration's
  transaction (A3).
- **J**: P ∧ S1 ∧ S2 ∧ S3
- **Proof**:
  - *Init (O1)*: no delayed items.
  - *Consecution (O2)*: a delayed item is administered only if, in its transaction, every non-concealing session with `w`
    is closed and closed at least 7 days ago (S1, S3). A lesson started afterwards for `L` cannot contain `w` in its plan or
    say it during the delay window (OUT-P1), so it is not exposure (S2).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I4/pt-init`; `OUT-I4/pt-step` (learners with open, closed and concealing sessions at random times);
    `OUT-I4/pt-trace`
  - *Mutants*: `OUT-I4/mu-1` open sessions ignored; `OUT-I4/mu-2` 7 days measured from session start instead of close;
    `OUT-I4/mu-3` concealing sessions counted as non-exposure without checking `heldOut`
  - *Unit*: a word exposed 6 days ago is postponed
  - *Integration*: an administration racing a lesson start for the same learner against PostgreSQL
  - *Golden*: GS-LEAK-03
  - *Formal*: n/a

### OUT-I5 · Reproducible, final acceptance decision

- **Kind**: aggregate (`AcceptanceDecision`)
- **Enforced by**: the snapshot (content-addressed, immutable); the pinned analysis container; decisions append-only
- **P**: (a) a decision names the locked protocol version, a snapshot hash and an analysis digest; (b) recomputing the
  analysis from them gives the same result; (c) a decision is never changed.
- **CTI**: an analysis that reads live tables. At issue time P holds; a late survey response arrives, the recomputation
  differs, violating (b).
- **S**: **S1** the snapshot is an immutable, content-addressed export (A2); **S2** the analysis is a pure function of the
  snapshot, the protocol and a fixed seed, run in a container pinned by digest; **S3** decisions are append-only.
- **J**: P ∧ S1 ∧ S2 ∧ S3
- **Proof**:
  - *Init (O1)*: no decision.
  - *Consecution (O2)*: `IssueDecision` computes the result from the snapshot by the pinned analysis (S1, S2) and appends it
    with the three references (a, S3); later data writes cannot change the snapshot (S1), so recomputation gives the same
    result (b); nothing modifies a decision (c).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I5/pt-init`; `OUT-I5/pt-step` (snapshots with random data; decisions; later writes);
    `OUT-I5/pt-trace` (recomputation after random later writes)
  - *Mutants*: `OUT-I5/mu-1` the analysis reads live tables; `OUT-I5/mu-2` an unseeded bootstrap; `OUT-I5/mu-3` a decision
    updated in place on recomputation
  - *Unit*: the decision rule of [acceptance-criteria.md](./acceptance-criteria.md) on boundary cases (one group missing
    by 10 %, by 11 %)
  - *Integration*: the analysis container run twice on the same snapshot in CI gives identical outputs
  - *Golden*: n/a
  - *Formal*: n/a

---

### OUT-P1 · Held-out confinement

- **Kind**: process (`Enrollment`, the held-out query, `001`'s lesson assembler and concealment, the delay-window job)
- **Enforced by**: `HeldOutPort.held_out(L, now)` read in the start transaction; `heldOut` frozen into `SessionStarted`
  and enforced by TUT-I6 (c) and WF3; the delay-window job
- **P**: for every enrolled learner `L`: (a) before `L`'s delayed post-test is complete, no lesson of `L` has a word of `U` in
  its plan, and no tutor utterance in `L`'s lessons contains a word of `U`; (b) during `L`'s delay window, the same holds
  for the words of `T`.
- **CTI**: an assembler that caches the held-out set at the learner's first lesson. Before the delay window P holds; when
  the window opens, the cached set lacks `T`, and a lesson in the window reviews a taught word, violating (b).
- **S**: **S1** `held_out(L, now)` returns `U` until the delayed test is complete, plus `T` during the delay window, and the
  assembler reads it in the start transaction (with the enrollment's share lock); **S2** the session freezes it as `heldOut`
  and TUT-I6 (c) with WF3 keeps it out of the plan and out of every utterance; **S3** the delay window opens only after the
  delay-window job has ended every open lesson of `L` whose plan contains a word of `T` (`EndSession(ProtocolWindow)`);
  **S4** assignments never change (OUT-I3).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: no lessons.
  - *Consecution (O2)*: *lesson start* reads the current held-out set (S1) and freezes it (S2): the plan excludes it (WF3)
    and no utterance contains it (TUT-I6 (c)), for the life of the lesson. *Window opens*: only after S3's job, so no open
    lesson carries a `T` word into the window, and lessons started in the window read `T` as held out (S1). *Delayed test
    completes*: the set shrinks only afterwards. *Resume*: a resumed lesson keeps its frozen `heldOut`; a lesson that would
    carry `T` into the window was ended (S3).
  - *Implication (O3)*: J ⇒ P. Exposure outside the product (an Ark Academy class teaching an assessed word) is outside
    this invariant; the protocol excludes it by the choice of word sets and measures it in the survey (OUT-D11).
  - *Rehydration and upcasting (O4, O5)*: covered by `001`'s session rehydration.
- **Evidence**:
  - *Property*: `OUT-P1/pt-init`; `OUT-P1/pt-step` (learners with schedules, open and paused lessons, window transitions);
    `OUT-P1/pt-trace` (random lesson starts, pauses, resumes and window openings across a cohort)
  - *Mutants*: `OUT-P1/mu-1` the held-out set cached per learner; `OUT-P1/mu-2` the plan filtered but `heldOut` not passed
    to concealment; `OUT-P1/mu-3` the window opens without ending open lessons
  - *Unit*: the held-out set at each schedule boundary
  - *Integration*: a full simulated pilot schedule for four learners against PostgreSQL; no plan or utterance contains a
    forbidden word
  - *Golden*: GS-LEAK-03
  - *Formal*: n/a
