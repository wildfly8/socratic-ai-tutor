# Invariants: Outcomes and MVP acceptance

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-02 (OUT-2026-12-02: OUT-P1 extended to group activities, S5 and three curated mutants, proposed and now built and killed; before: OUT-2026-11-29: the model as built; S3 of OUT-P1 strengthened, OUT-D22; a child who stops an assessment, OUT-D23; participant keys, OUT-D17; the curated mutants described by their patches) · before it 2026-11-27 (OUT-2026-11-27 b)

## The model

*As built (OUT-2026-11-29): `data-model.md` is the formal model, and the code of `src/arkacademy/outcomes/domain/` implements it one to one.
Every aggregate is event-sourced: `decide(state, command)` gives events, none for a repeat, or a typed `Rejection`; `evolve(state, event)` applies one.*

- **`PilotProtocol`**: `status ∈ {Draft, Locked, Closed}`, `content` (endpoints, thresholds, analysis plan, randomization list, schedule rules,
  eligibility), `lockedHash`, `amendments` (append-only, each `{date, reason, affectsPrimary: false}`). `Edit` (guard `Draft`), `Lock` (guards: the
  owner's word, OUT-D24, and content that `lock_problems` accepts, OUT-D28; `lockedHash := hash(content)`), `Amend` (guard `Locked`; appends),
  `Close` (guard `Locked`).
- **`Enrollment`** (all of them in the register `EnrollmentRegister`): `seq`, `childId`, `participantKey` (the pseudonym that snapshots carry,
  OUT-D17), `assignment (T, U)` (the arm), `consentEpoch`, `assentAt`, `status ∈ {Active, Withdrawn, Completed}`, `windowOpenedAt`. `Enroll(childId)`
  (guards: the owner's word, the protocol is `Locked` and is the register's, the child has the `research` scope with consent, assent, eligibility,
  the enrollment days; takes `seq := nextSeq`, `nextSeq + 1`, `assignment := list[seq]`), `Withdraw`, `OpenDelayWindow` (the delay-window job's
  command: refused while a lesson that could say a taught word is open, OUT-P1 S3), `Complete` (the delayed test is done: only after the window opened).
- **`AssessmentSession`**: `kind ∈ {Pre, Post, Delayed}`, `items` (the locked order for this enrollment and test: `(word, itemType, assets)`),
  `cursor`, `responses` (one per item: an answer, `Refused` or `NoResponse`), `status ∈ {Running, Ended, Withdrawn}`, the moves `Prompt(i)`,
  `NeutralAck(i)`, `Repeat(i)` (at most once per item), `End`; a child who stops *withdraws* the session (`Withdraw`: terminal, incomplete, never
  scored, and the child may sit the test again; OUT-D23). `NeutralAck(i)`'s text is `ACKS[i mod |ACKS|]` (a function of the item index only). The service
  begins a session only under a `Locked` protocol (a `Closed` one begins nothing: `Close` ends the protocol and releases the confinement, it is not a pause, OUT-Q14), for an
  `Active` enrollment, on a day that the schedule gives to the kind (the delayed test also needs the window open), and not twice for one kind (a withdrawn session does not count).
- **Exposure index**: for each learner and word (compared by item id, whatever the version), the sessions whose frozen plan contains the word and
  that do not conceal it (`heldOut`), with their start and close times; open sessions count as exposure "now".
- **`AcceptanceDecision`**: `{protocolHash, protocolVersion, snapshotHash, analysisDigest, seed, numbers, result, ownerRef, issuedAt}`, append-only,
  at most one for a protocol (OUT-D19 gives the rule's gap; the rule's outcome is `go`, `iterate` or `no_go`).

**Assumptions**: **A1** the schema is written only through these commands; **A2** `hash` is SHA-256 over a canonical
serialization; the snapshot is content-addressed and immutable once written; **A3** the exposure index consumes `001`'s
`tutoring.lifecycle` topic exactly once in effect (as `002` does for evidence, LRN-P1) and reads open sessions from
`001`'s session index in the same transaction as an administration.

**Standard rehydration and upcasting (O4, O5)**: each aggregate is rebuilt from its append-only change log by the
commands, giving a J-state by O1 and O2.

---

### OUT-I1 · Protocol lock

- **Kind**: aggregate (`PilotProtocol`, with `Enrollment`'s guard)
- **Enforced by**: `Edit` only in `Draft`; `Lock` absorbing, only on the owner's word (OUT-D24) and for content that is complete (`lock_problems`, OUT-D28); `Enroll` requires `Locked`
- **P**: (a) after `Lock`, `hash(content) = lockedHash`; (b) `Locked` and `Closed` never return to `Draft`; (c) amendments
  after the lock are appended with `affectsPrimary = false`; (d) no enrollment exists while the protocol is `Draft`.
- **CTI**: none: P is inductive, because `Edit` is refused after the lock, no command unlocks, `Amend` only appends with the
  flag false, and `Enroll`'s guard requires `Locked`, which is absorbing.
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: a `Draft` protocol, no enrollments.
  - *Consecution (O2)*: `Lock` sets the hash (a), and only if the owner said so and the content is complete (a guard, not a conjunct of J: it refuses, it never changes a locked state); afterwards `Edit` is refused (a), nothing unlocks (b), `Amend` appends
    non-primary amendments (c); `Enroll` succeeds only when `Locked`, and the status never leaves `Locked`/`Closed` (d).
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I1/pt-init`; `OUT-I1/pt-step` (protocols in every status; edits, amendments, enrollments);
    `OUT-I1/pt-trace`; with the class as the unit (OUT-2026-12-02, built): the same three over the class protocol (`tests/property/outcomes/test_class_pilot.py`, the lock only on the owner's word for complete content, the hash never changing)
  - *Mutants*: `OUT-I1/mu-1` `Edit` refused only when the protocol is closed, so a locked protocol is edited; `OUT-I1/mu-2` `Enroll` without the `Locked` check
  - *Unit*: an amendment after the lock cannot change the primary endpoint; content that cannot be used (no guardrail the rule judges, no receptive item, no price, nobody eligible) cannot be locked
  - *Integration*: the locked hash survives a PostgreSQL round trip; the analysis reads the locked content
  - *Golden*: n/a
  - *Formal*: n/a

### OUT-I2 · Assessment neutrality and completeness

- **Kind**: aggregate (`AssessmentSession`)
- **Enforced by**: the assessment envelope (`Prompt`, `NeutralAck`, `Repeat`, `End` only); `ACKS[i mod |ACKS|]`; the cursor; the leak check on expressive prompts; `Withdraw` is terminal
- **P**: (a) only `Prompt`, `NeutralAck`, `Repeat` and `End` are committed as moves (the child's stop is a `Withdraw` of the session, not a tutor move); (b) the acknowledgement after item `i` is
  `ACKS[i mod |ACKS|]`, whatever the answer; (c) items are prompted in the locked order, each once plus at most one repeat,
  and `End` comes only after every item has a response, `Refused` or `NoResponse`; (d) an expressive prompt never contains its target word; (e) a withdrawn session commits nothing further and is never scored (OUT-2026-11-29, OUT-D23: the model had no transition for a child who stops, and `End` needs every item answered).
- **CTI**: the cursor past an item that has no response (unreachable). The state satisfies P while the session runs; `End`
  is allowed at the last item, and the session ends with an item never administered, violating (c).
- **S**: **S1** every item before the cursor has exactly one response record; **S2** the acknowledgement function takes
  the item index as its only argument (by type).
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: cursor 0, no responses.
  - *Consecution (O2)*: the envelope offers only the four moves (a). `Prompt(i)` only at `i = cursor`; a response record
    moves the cursor (S1); `Repeat(i)` at most once per item; `End` only when `cursor = |items|`, which with S1 means every
    item has a record (c). `NeutralAck(i)` is computed from `i` alone (S2, b). Expressive prompts pass `leaks` against their target (d). `Withdraw` (OUT-D23) takes a running session to `Withdrawn`, which accepts no command: no move, no response and no `End` follow, the moves already committed are unchanged (a, b, c, d keep holding for them), and a withdrawn session has no score (e).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I2/pt-init`; `OUT-I2/pt-step` (sessions at every cursor with random responses; any move);
    `OUT-I2/pt-trace`
  - *Mutants*: `OUT-I2/mu-1` the acknowledgement chosen from the answer's correctness; `OUT-I2/mu-2` `End` allowed before
    the last item; `OUT-I2/mu-3` a second repeat allowed
  - *Unit*: correct and wrong answers get identical acknowledgements; a child who stops withdraws the session and nothing is scored
  - *Integration*: a whole assessment through the service (the `web/` screens are not built) records every item in memory and on PostgreSQL; the same words to a child who is right, wrong or silent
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
- **S**: **S1** `nextSeq = 1 + max(allocated)` (or 1); **S2** the list is the locked one (OUT-I1); **S3** participant keys are unique among enrollments (OUT-D17: a snapshot names a child by the key, so two children must not share one).
- **J**: P ∧ S1 ∧ S2 ∧ S3
- **Proof**:
  - *Init (O1)*: no enrollments, `nextSeq = 1`.
  - *Consecution (O2)*: `Enroll` takes `nextSeq` (new by S1), sets the assignment from the locked list (c, b, S2), and
    increments `nextSeq` (S1′, d), and is refused for a participant key already taken (S3); `Withdraw`, `OpenDelayWindow` and `Complete` change the status and the milestones only (a). Blocks of four in the list hold two
    of each arm by construction, so consecutive allocation keeps completed blocks balanced (d).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I3/pt-init`; `OUT-I3/pt-step` (cohorts with withdrawals; enrollments); `OUT-I3/pt-trace`; with the class as the unit (OUT-2026-12-02, built): the same three over the class register, a class's arm being the locked list's entry at its never-reused number (`tests/property/outcomes/test_class_pilot.py`)
  - *Mutants*: `OUT-I3/mu-1` a withdrawn child's sequence number reused; `OUT-I3/mu-2` the arm chosen by "fewest so far"
    instead of the list; `OUT-I3/mu-3` an assignment changed on withdrawal
  - *Unit*: two concurrent enrollments get consecutive numbers; a participant key names one child
  - *Integration*: concurrent `Enroll` transactions against PostgreSQL never share a number; the database refuses a second row of one number or one key and any change of an assignment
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
  - *Mutants*: `OUT-I4/mu-1` open sessions ignored (a lesson still open does not count as exposure now); `OUT-I4/mu-2` 7 days measured from session start instead of close; `OUT-I4/mu-3` a lesson that conceals any word counts as exposing none (`heldOut` is tested for being non-empty, not for holding the word)
  - *Unit*: a word exposed 6 days ago is postponed
  - *Integration*: an administration racing a lesson start for the same learner against PostgreSQL; a class session written into each enrolled roster child's ledger as exposure (OUT-2026-12-02, `tests/integration/outcomes/test_class_pilot.py`, memory and PostgreSQL)
  - *Golden*: GS-LEAK-03
  - *Formal*: n/a

### OUT-I5 · Reproducible, final acceptance decision

- **Kind**: aggregate (`AcceptanceDecision`)
- **Enforced by**: the snapshot (content-addressed, immutable); the pinned analysis container; decisions append-only
- **P**: (a) a decision names the locked protocol (its hash and version), a snapshot hash and an analysis digest; (b) recomputing the
  analysis from them gives the same result; (c) a decision is never changed.
- **CTI**: an analysis that reads live tables. At issue time P holds; a late survey response arrives, the recomputation
  differs, violating (b).
- **S**: **S1** the snapshot is an immutable, content-addressed export (A2); **S2** the analysis is a pure function of the snapshot, the protocol and a fixed seed, pinned by the digest of its code (as built, OUT-D15: the container image is `009`'s, not built); **S3** decisions are append-only.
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
  - *Mutants*: `OUT-I5/mu-1` the decision is computed from a snapshot exported from the live tables at the time of issue, not from the stored one that its hash names; `OUT-I5/mu-2` the bootstrap's seed includes the clock; `OUT-I5/mu-3` a second decision is issued for the protocol when the snapshot differs (the guard refuses only a repeat of the same snapshot)
  - *Unit*: the decision rule of [acceptance-criteria.md](./acceptance-criteria.md) on boundary cases (one group missing
    by 10 %, by 11 %)
  - *Integration*: the pinned analysis run twice on the same snapshot, in one process and in two processes with other hash seeds, gives identical outputs; a whole pilot reaches a decision that recomputes, in memory and on PostgreSQL
  - *Golden*: n/a
  - *Formal*: n/a

---

### OUT-P1 · Held-out confinement

- **Kind**: process (`Enrollment`, the held-out query, `001`'s lesson assembler and concealment, the delay-window job)
- **Enforced by**: `HeldOutPort.held_out(L)` (no `now`: the opening of the window is an event of the enrollment, written by the delay-window job, so the set is a function of the enrollment alone) read in the start transaction; `heldOut` frozen into `SessionStarted`
  and enforced by TUT-I6 (c) and WF3; the delay-window job
- **P**: for every enrolled learner `L` (*enrolled* means an active enrollment: a learner who withdrew has left the study, and so has one who completed the delayed test, OUT-D16): (a) before `L`'s delayed post-test is complete, no lesson of `L` has a word of `U` in
  its plan, and no tutor utterance in `L`'s lessons contains a word of `U`; (b) during `L`'s delay window, the same holds
  for the words of `T`; **(c)** (OUT-2026-12-02, proposed) for every class `K`, no group activity of `K` has a word of the class held-out set `H(K)` in its plan and no facilitator utterance in `K` contains
  one, where `H(K)` is the union of `held_out(L)` over the learners `L` on `K`'s roster at that moment and the words of the class's other arm (OUT-D31): the rule of (a) and (b) applied to a room.
- **CTI**: an assembler that caches the held-out set at the learner's first lesson. Before the delay window P holds; when
  the window opens, the cached set lacks `T`, and a lesson in the window reviews a taught word, violating (b).
- **S**: **S1** `held_out(L)` returns `U` until the delayed test is complete, plus `T` once the delay window is open, and the
  assembler reads it in the start transaction (with the enrollment's share lock); **S2** the session freezes it as `heldOut`
  and TUT-I6 (c) with WF3 keeps it out of the plan and out of every utterance; **S3** the delay window opens only after the delay-window job has ended every open lesson of `L` that does not conceal every word of `T` (`EndSession(ProtocolWindow)`), in a transaction that holds `L`'s lock exclusively (OUT-2026-11-29, OUT-D22: S3 as first written, "whose plan contains a word of `T`", was unsound, because concealment is lexical and covers a lesson's plan words and its frozen `heldOut`: a lesson whose plan lacks a word of `T` and whose `heldOut` does not hold it can still say one; a lesson that conceals all of `T`, as every lesson started once the window is open does, is safe);
  **S4** assignments never change (OUT-I3); **S5** (OUT-2026-12-02) a class's plan assembly reads `held_out_for_class(roster)` in its start transaction, with the share locks of the roster's enrollments taken in
  ascending learner order, freezes `H(K)` into the class session as `heldOut` and `011`'s concealment applies it to every activity and utterance; a learner who joins later is offered Lumi's activity only if
  their held-out words do not intersect the running activity's words, and a roster change never shrinks `H(K)` for a running activity. *A second CTI of the same kind*: a class assembler that computes `H(K)` from
  the first learner's set only, or caches it at the class start: with a roster of two, P (c) holds for the first learner's words, and a word of the second learner's `U` appears in the group activity, violating (c).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5
- **Proof**:
  - *Init (O1)*: no lessons.
  - *Consecution (O2)*: *lesson start* reads the current held-out set (S1) and freezes it (S2): the plan excludes it (WF3)
    and no utterance contains it (TUT-I6 (c)), for the life of the lesson. *Window opens*: only after S3's job, so no open lesson that could say a `T` word survives into the window, and lessons started in the window read `T` as held out and conceal it (S1, S2); a lesson's start holds the child's lock shared from its read to its commit and the job holds it exclusively, so a start either reads the set before the window opens and is ended by the job, or waits and reads the set that includes `T`. *Delayed test
    completes*: the set shrinks only afterwards. *Resume*: a resumed lesson keeps its frozen `heldOut`; a lesson that would
    carry `T` into the window was ended (S3). *Class (S5)*: a class start reads `H(K)` over the whole roster under the enrollments' share locks (S5), so each learner's set is the one the window job saw; the frozen `heldOut`
    keeps every word of `H(K)` out of the plan and out of every utterance (c); a late joiner is checked against the running activity before being offered it, and the window job's rule (S3) applies to a class
    activity as to a lesson (a class activity that does not conceal a window learner's `T` words is ended before the window opens).
  - *Implication (O3)*: J ⇒ P. Exposure outside the product (an Ark Academy class teaching an assessed word) is outside
    this invariant; the protocol excludes it by the choice of word sets and measures it in the survey (OUT-D11).
  - *Rehydration and upcasting (O4, O5)*: covered by `001`'s session rehydration.
- **Evidence**:
  - *Property*: `OUT-P1/pt-init`; `OUT-P1/pt-step` (learners with schedules, open and paused lessons, window transitions);
    `OUT-P1/pt-trace` (random lesson starts, pauses, resumes and window openings across a cohort); the class extension (built, `tests/property/outcomes/test_class_pilot.py`): the same three over classes with rosters of several learners of both arms, late joiners, class arms, windows opening and children leaving between class starts, against an independent oracle of `H(K)`
  - *Mutants*: `OUT-P1/mu-1` the held-out set cached per learner; `OUT-P1/mu-2` the plan filtered but `heldOut` not frozen into the session, so concealment does not see it (a mutant of the reference assembler of the tests, which stands in for `001`'s until it is built); `OUT-P1/mu-4` (OUT-2026-12-02) the class held-out set computed from the first roster child's set only; `OUT-P1/mu-5` a late joiner's held-out words not checked against the running activity (`joiner_admitted` always true); `OUT-P1/mu-6` the class set cached after the first read (patches written with the code, T061); `OUT-P1/mu-3` the delay-window job opens the window although a lesson could not be ended (it does not read the open lessons again)
  - *Unit*: the held-out set at each schedule boundary
  - *Integration*: a full simulated pilot schedule for four learners, in memory and against PostgreSQL; no plan or utterance contains a forbidden word; the start-versus-window race in both orders; the assembler contract (`tests/contract/outcomes`) that `001`'s assembler must pass; the class assembler contract (`tests/contract/outcomes/test_class_assembler_contract.py`) that `011`'s class assembly must pass; `held_out_for_class` and a late joiner in memory and against PostgreSQL, the roster's share locks in ascending order
  - *Golden*: GS-LEAK-03, GS-GRP-14 (built: `003`'s seed group plans A and B read through `words(plan)` against the class held-out set, `test_class_pilot.py::test_golden_a_class_never_gets_a_group_plan_with_a_held_out_word`)
  - *Formal*: n/a
