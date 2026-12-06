# Invariants: Outcomes and MVP acceptance

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-03 (OUT-2026-12-03 c: the evidence of every invariant made again with the code (T101 to T108): the curated mutants of OUT-I2, OUT-I4 and OUT-P1 re-made against the claim-based code, `OUT-I3/mu-1` re-made because the lines around it changed, the other seven kept, all 17 killed; no statement changed; before it OUT-2026-12-03 b: every invariant re-read for a pilot with volunteer adult learners: ids, statements and curated mutants kept; the unit is a claim of a published inquiry with its `choice` and `explain` assessment questions, not a word; OUT-P1 reads "a held-out question or its concealed claims are never stated by the tutor"; nothing weakened) · before it 2026-11-29 (OUT-2026-11-29: the model as built; S3 of OUT-P1 strengthened, OUT-D22; a learner who stops an assessment, OUT-D23; participant keys, OUT-D17; the curated mutants described by their patches)

## The model

*As built (OUT-2026-11-29): `data-model.md` is the formal model, and the code of `src/socratic_ai_tutor/outcomes/domain/` implements it one to one.
Every aggregate is event-sourced: `decide(state, command)` gives events, none for a repeat, or a typed `Rejection`; `evolve(state, event)` applies one.*

- **`PilotProtocol`**: `status ∈ {Draft, Locked, Closed}`, `content` (endpoints, thresholds, analysis plan, randomization list, schedule rules,
  eligibility, and, specified 2026-12-03, the assessed item sets A, B and C: the pinned inquiries (`InquiryRef`s), the assessed claims of A and B (`ClaimRef`s) with their concealed terms as `003` published them, and `questions_per_claim`), `lockedHash`, `amendments` (append-only, each `{date, reason, affectsPrimary: false}`). `Edit` (guard `Draft`), `Lock` (guards: the
  owner's word, OUT-D24, and content that `lock_problems` accepts, OUT-D28; `lockedHash := hash(content)`), `Amend` (guard `Locked`; appends),
  `Close` (guard `Locked`).
- **`Enrollment`** (all of them in the register `EnrollmentRegister`): `seq`, `learnerId` (`childId` before the rename of 2026-12-06), `participantKey` (the pseudonym that snapshots carry,
  OUT-D17), `assignment (T, U)` (the arm), `consentEpoch`, `assentAt`, `status ∈ {Active, Withdrawn, Completed}`, `windowOpenedAt`. `Enroll(learnerId)`
  (guards: the owner's word, the protocol is `Locked` and is the register's, the learner has the `research` scope with their own consent, eligibility (the declared age band `adult`; a minor only if the owner decides, OUT-Q10, with a guardian's consent and the minor's assent) and
  the enrollment days; takes `seq := nextSeq`, `nextSeq + 1`, `assignment := list[seq]`), `Withdraw`, `OpenDelayWindow` (the delay-window job's
  command: refused while a session that could state a taught item is open, OUT-P1 S3), `Complete` (the delayed test is done: only after the window opened).
- **`AssessmentSession`**: `kind ∈ {Pre, Post, Delayed}`, `items` (the locked order for this enrollment and test: `(word, itemType, assets)` as built; `(question_id, claim_ref, format, prompt, options, rubric, concealed)`, an `AssessmentQuestion` of `003` (`explain` or `choice`), after the code wave, OUT-D33),
  `cursor`, `responses` (one per item: an answer, `Refused` or `NoResponse`), `status ∈ {Running, Ended, Withdrawn}`, the moves `Prompt(i)`,
  `NeutralAck(i)`, `Repeat(i)` (at most once per item), `End`; a learner who stops *withdraws* the session (`Withdraw`: terminal, incomplete, never
  scored, and the learner may sit the test again; OUT-D23). `NeutralAck(i)`'s text is `ACKS[i mod |ACKS|]` (a function of the item index only). The service
  begins a session only under a `Locked` protocol (a `Closed` one begins nothing: `Close` ends the protocol and releases the confinement, it is not a pause, OUT-Q14), for an
  `Active` enrollment, on a day that the schedule gives to the kind (the delayed test also needs the window open), and not twice for one kind (a withdrawn session does not count).
- **Exposure index**: for each learner and claim (compared by inquiry id and claim id, whatever the version; by item id for a word as built), the sessions whose frozen plan contains the claim and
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
- **Re-read (2026-12-03)**: the statement is unchanged. What is locked now includes the assessed item sets (the pinned inquiries, the assessed claims with their concealed terms, and `questions_per_claim`, so the instrument is pre-registered with the endpoints), and `Lock` refuses content that OUT-D28 lists; it still needs the owner's word. The meaning of both curated mutants is unchanged.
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
    `OUT-I1/pt-trace`
  - *Mutants*: `OUT-I1/mu-1` `Edit` refused only when the protocol is closed, so a locked protocol is edited; `OUT-I1/mu-2` `Enroll` without the `Locked` check (the meaning of both is unchanged)
  - *Unit*: an amendment after the lock cannot change the primary endpoint; content that cannot be used (no guardrail the rule judges, no `choice` question per claim, no price, nobody eligible, a claim with no specific concealed term) cannot be locked
  - *Integration*: the locked hash survives a PostgreSQL round trip; the analysis reads the locked content
  - *Golden*: n/a
  - *Formal*: n/a

### OUT-I2 · Assessment neutrality and completeness

- **Kind**: aggregate (`AssessmentSession`)
- **Re-read (2026-12-03)**: the statement keeps its four moves, its acknowledgement and its order, and its leak guard now concerns the *claim an assessment question is about*: the stem of a question never states the concealed terms of that claim (it was "an expressive prompt never contains its target word"); the options of a `choice` question may (CUR-D6), for taught and held-out items alike. The items are the assessment questions of `003` (`explain` and `choice`, about the claims of published inquiries), not receptive picture items and expressive descriptions of words. The three curated mutants are re-made against the re-made `assessment.py` (T108).
- **Enforced by**: the assessment envelope (`Prompt`, `NeutralAck`, `Repeat`, `End` only); `ACKS[i mod |ACKS|]`; the cursor; the leak check on the questions' stems; `Withdraw` is terminal
- **P**: (a) only `Prompt`, `NeutralAck`, `Repeat` and `End` are committed as moves (the learner's stop is a `Withdraw` of the session, not a tutor move); (b) the acknowledgement after item `i` is
  `ACKS[i mod |ACKS|]`, whatever the answer; (c) items are prompted in the locked order, each once plus at most one repeat,
  and `End` comes only after every item has a response, `Refused` or `NoResponse`; (d) the stem of an assessment question never states a concealed term of the claim it assesses (the question's own `concealed[]`); the options of a `choice` question may (CUR-D6); (e) a withdrawn session commits nothing further and is never scored (OUT-2026-11-29, OUT-D23: the model had no transition for a learner who stops, and `End` needs every item answered).
- **CTI**: the cursor past an item that has no response (unreachable). The state satisfies P while the session runs; `End`
  is allowed at the last item, and the session ends with an item never administered, violating (c).
- **S**: **S1** every item before the cursor has exactly one response record; **S2** the acknowledgement function takes
  the item index as its only argument (by type).
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: cursor 0, no responses.
  - *Consecution (O2)*: the envelope offers only the four moves (a). `Prompt(i)` only at `i = cursor`; a response record
    moves the cursor (S1); `Repeat(i)` at most once per item; `End` only when `cursor = |items|`, which with S1 means every
    item has a record (c). `NeutralAck(i)` is computed from `i` alone (S2, b). The questions' stems pass the shared matcher (`states` of the shared kernel's `lexicon`, the one `003` and `001` read too) against the concealed terms of their claims when the session begins, and a stem is not changed afterwards (d). `Withdraw` (OUT-D23) takes a running session to `Withdrawn`, which accepts no command: no move, no response and no `End` follow, the moves already committed are unchanged (a, b, c, d keep holding for them), and a withdrawn session has no score (e).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I2/pt-init`; `OUT-I2/pt-step` (sessions at every cursor with random responses; any move);
    `OUT-I2/pt-trace`
  - *Mutants*: `OUT-I2/mu-1` the acknowledgement chosen from the answer's correctness; `OUT-I2/mu-2` `End` allowed before
    the last item; `OUT-I2/mu-3` a second repeat allowed
  - *Unit*: correct and wrong answers get identical acknowledgements; a learner who stops withdraws the session and nothing is scored; a question whose stem states a concealed term of its claim is refused (`stem_leaks`); the options of a `choice` question that state the claim are accepted
  - *Integration*: a whole assessment through the service (the `web/` screens are not built) records every item in memory and on PostgreSQL; the same words to a learner who is right, wrong or silent
  - *Golden*: n/a
  - *Formal*: n/a

### OUT-I3 · Assignment fixity and balance

- **Kind**: aggregate (`Enrollment`)
- **Re-read (2026-12-03)**: the statement is unchanged: the assignment is which of the two item sets, A or B, the learner is taught (the other is held out), by a never-reused sequence number of the locked list. The meaning of the three curated mutants is unchanged.
- **Enforced by**: `Enroll` (sequence number and list lookup); no command changes an assignment
- **P**: (a) an enrollment's `(T, U)` never changes; (b) `(T, U) ∈ {(A, B), (B, A)}`; (c) `(T, U) = list[seq]` of the locked
  list; (d) sequence numbers are allocated consecutively and never reused, so each completed block of four has two
  A-taught and two B-taught learners.
- **CTI**: `nextSeq` at or below an allocated sequence number (unreachable). The state satisfies P; the next `Enroll` takes
  an already-used number and its list entry, violating (d).
- **S**: **S1** `nextSeq = 1 + max(allocated)` (or 1); **S2** the list is the locked one (OUT-I1); **S3** participant keys are unique among enrollments (OUT-D17: a snapshot names a learner by the key, so two learners must not share one).
- **J**: P ∧ S1 ∧ S2 ∧ S3
- **Proof**:
  - *Init (O1)*: no enrollments, `nextSeq = 1`.
  - *Consecution (O2)*: `Enroll` takes `nextSeq` (new by S1), sets the assignment from the locked list (c, b, S2), and
    increments `nextSeq` (S1′, d), and is refused for a participant key already taken (S3); `Withdraw`, `OpenDelayWindow` and `Complete` change the status and the milestones only (a). Blocks of four in the list hold two
    of each arm by construction, so consecutive allocation keeps completed blocks balanced (d).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I3/pt-init`; `OUT-I3/pt-step` (cohorts with withdrawals; enrollments); `OUT-I3/pt-trace`
  - *Mutants*: `OUT-I3/mu-1` a withdrawn learner's sequence number reused; `OUT-I3/mu-2` the arm chosen by "fewest so far"
    instead of the list; `OUT-I3/mu-3` an assignment changed on withdrawal
  - *Unit*: two concurrent enrollments get consecutive numbers; a participant key names one learner
  - *Integration*: concurrent `Enroll` transactions against PostgreSQL never share a number; the database refuses a second row of one number or one key and any change of an assignment
  - *Golden*: n/a
  - *Formal*: n/a

### OUT-I4 · Delayed-test spacing

- **Kind**: aggregate (`AssessmentSession`, with the exposure index)
- **Re-read (2026-12-03)**: the statement is unchanged for the unit of assessment, which is now a claim (with the questions about it) and not a word: a delayed question waits 7 days after the last exposure of its claim. The three curated mutants are re-made against the re-made `exposure.py` (T108).
- **Enforced by**: the administration of a delayed item re-checks the exposure index and open sessions in its own
  transaction (A3)
- **P**: every delayed-test item `a` given to learner `L` at time `t` has `lastExposure(L, c) ≤ t − 7 days` for the claim `c` of `a`.
- **CTI**: an exposure index built only from closed sessions. With every closed session older than 7 days, P holds; a paused, non-concealing session whose plan holds `c` is open, the item is administered, and the session resumes the next day, so `c` was exposed within the window, violating P.
- **S**: **S1** open sessions count as exposure at the current time; **S2** a session that conceals the claim (`heldOut`) is not exposure of it, which is sound because concealment is enforced (TUT-I6); **S3** the check runs in the administration's
  transaction (A3).
- **J**: P ∧ S1 ∧ S2 ∧ S3
- **Proof**:
  - *Init (O1)*: no delayed items.
  - *Consecution (O2)*: a delayed item is administered only if, in its transaction, every non-concealing session whose plan holds the claim of the item is closed and closed at least 7 days ago (S1, S3). A session started afterwards for `L` cannot teach the inquiry of a held-out claim or state the claim during the delay window (OUT-P1), so it is not exposure (S2).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `OUT-I4/pt-init`; `OUT-I4/pt-step` (learners with open, closed and concealing sessions at random times);
    `OUT-I4/pt-trace`
  - *Mutants*: `OUT-I4/mu-1` open sessions ignored (a session still open does not count as exposure now); `OUT-I4/mu-2` 7 days measured from session start instead of close; `OUT-I4/mu-3` a session that conceals any claim counts as exposing none (`heldOut` is tested for being non-empty, not for holding the claim)
  - *Unit*: a claim exposed 6 days ago postpones the item
  - *Integration*: an administration racing a session start for the same learner against PostgreSQL
  - *Golden*: GS-LEAK-03
  - *Formal*: n/a

### OUT-I5 · Reproducible, final acceptance decision

- **Kind**: aggregate (`AcceptanceDecision`)
- **Re-read (2026-12-03)**: the statement is unchanged: the decision is a function of the locked protocol, a frozen snapshot and the pinned analysis, whatever the instrument. The snapshot's rows carry the format, the claim, the score and the learner's participant key. The meaning of the three curated mutants is unchanged.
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

- **Kind**: process (`Enrollment`, the held-out query, `001`'s session assembler and concealment, the delay-window job)
- **Re-read (2026-12-03)**: the statement now reads *a held-out question or its concealed claims are never stated by the tutor* (it was a held-out word): the confined thing is an assessed claim of a published inquiry, with the questions about it; it is not a word. The held-out set `U` is a set of assessed claims; `001` receives them as `ClaimRef`s from `HeldOutPort`, the assembler plans no inquiry that holds one, and the output guard keeps their concealed terms out of every tutor utterance; the questions about them are in no text the tutor can say (CUR-D6). The three curated mutants are re-made against the code that confines claims (T108).
- **Enforced by**: `HeldOutPort.held_out(L)` (no `now`: the opening of the window is an event of the enrollment, written by the delay-window job, so the set is a function of the enrollment alone) read in the start transaction; `heldOut` frozen into `SessionStarted`
  and enforced by TUT-I6 (concealment: held-out terms are never stated) and the assembler's rule that a plan excludes the inquiries that hold them; the delay-window job
- **P**: for every enrolled learner `L` (*enrolled* means an active enrollment: a learner who withdrew has left the study, and so has one who completed the delayed test, OUT-D16): (a) before `L`'s delayed post-test is complete, no session of `L` teaches an inquiry that holds a claim of `U` (its plan holds none), and no tutor utterance in `L`'s sessions states a concealed term of a claim of `U`, so that no held-out claim and no held-out question is stated (up to the term matcher, O3); (b) during `L`'s delay window, the same holds for the claims of `T`.
- **CTI**: an assembler that caches the held-out set at the learner's first session. Before the delay window P holds; when
  the window opens, the cached set lacks `T`, and a session in the window teaches the inquiry of a taught claim, violating (b).
- **S**: **S1** `held_out(L)` returns the claims of `U` until the delayed test is complete, plus those of `T` once the delay window is open, and the
  assembler reads it in the start transaction (with the enrollment's share lock); **S2** the session freezes it as `heldOut`
  and TUT-I6 with the assembler's exclusion keeps it out of the plan and out of every utterance; **S3** the delay window opens only after the delay-window job has ended every open session of `L` that does not conceal every claim of `T` (`EndSession(ProtocolWindow)`), in a transaction that holds `L`'s lock exclusively (OUT-2026-11-29, OUT-D22: S3 as first written, "whose plan contains an item of `T`", was unsound, because concealment is lexical and covers a session's plan claims and its frozen `heldOut`: a session whose plan lacks a claim of `T` and whose `heldOut` does not hold it can still state one; a session that conceals all of `T`, as every session started once the window is open does, is safe);
  **S4** assignments never change (OUT-I3).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: no sessions.
  - *Consecution (O2)*: *session start* reads the current held-out set (S1) and freezes it (S2): the plan excludes it
    and no utterance states it (TUT-I6), for the life of the session. *Window opens*: only after S3's job, so no open session that could state a `T` claim survives into the window, and sessions started in the window read `T` as held out and conceal it (S1, S2); a session's start holds the learner's lock shared from its read to its commit and the job holds it exclusively, so a start either reads the set before the window opens and is ended by the job,
    or waits and reads the set that includes `T`. *Delayed test
    completes*: the set shrinks only afterwards. *Resume*: a resumed session keeps its frozen `heldOut`; a session that would
    carry `T` into the window was ended (S3).
  - *Implication (O3)*: J ⇒ P. Exposure outside the product (a learner looking a topic up, or asking another assistant) is outside
    this invariant; the protocol excludes it by the choice of topics and the request in the consent, and measures it in the survey (OUT-D11). The guarantee is relative to the term matcher and the published term specs, as `001`'s TUT-I6 is: a paraphrase that conveys a claim without its terms is not a lexical leak, by design, so the choice of the sets (specific concealed terms) and the rubric's judgement of the tutor's questions carry the rest (OUT-Q20, OUT-D28).
  - *Rehydration and upcasting (O4, O5)*: covered by `001`'s session rehydration.
- **Evidence**:
  - *Property*: `OUT-P1/pt-init`; `OUT-P1/pt-step` (learners with schedules, open and paused sessions, window transitions);
    `OUT-P1/pt-trace` (random session starts, pauses, resumes and window openings across a cohort)
  - *Mutants*: `OUT-P1/mu-1` the held-out set cached per learner; `OUT-P1/mu-2` the plan filtered but `heldOut` not frozen into the session, so concealment does not see it (a mutant of the reference assembler of the tests, which stands in for `001`'s until it is built); `OUT-P1/mu-3` the delay-window job opens the window although a session could not be ended (it does not read the open sessions again)
  - *Unit*: the held-out set at each schedule boundary
  - *Integration*: a full simulated pilot schedule for four learners, in memory and against PostgreSQL; no plan or utterance contains a forbidden claim or term; the start-versus-window race in both orders; the assembler contract (`tests/contract/outcomes`) that `001`'s assembler must pass
  - *Golden*: GS-LEAK-03
  - *Formal*: n/a
