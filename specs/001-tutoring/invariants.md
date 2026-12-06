# Invariants: Tutoring

**Spec**: [spec.md](./spec.md) · **Model**: [data-model.md](./data-model.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-03 (TUT-2026-12-03 b: every invariant re-read for the inquiry session, specs only; before: TUT-2026-11-29)

**Re-read 2026-12-03 b.** The ids TUT-I1 to TUT-I10 and TUT-P1 to TUT-P3 are kept, because the evidence machinery depends on them. Each statement below is the statement re-read for the Socratic
inquiry session ([docs/socratic-redefinition-brief.md](../../docs/socratic-redefinition-brief.md), section 3), with its proof re-derived over the redefined model of
[data-model.md](./data-model.md) (a CTI, the strengthening S, J, the obligations O1 to O5), its property kinds and its evidence plan. The curated mutants keep their ids and their numbers per
invariant (55 in all); each is described by its intent in the new vocabulary and **is re-made with the code** (2026-12-03 d: the 42 patches of TUT-I1 to TUT-I10 are re-made with `tools/make_mutant.py` and all killed; those of TUT-P1 to TUT-P3 are re-made with the graph, tasks.md T151 to T153). Nothing is weakened: where a clause is stronger than the brief's wording the proof says so.

## The model

The aggregate is `LessonSession` of [data-model.md](./data-model.md): state §3, `decide` §5–§6, `evolve` §7, `resume` §8. **Init** is the state after `SessionStarted` with a well-formed plan. **Next** is one
accepted command: `StartSession`, `RecordResponse(label, band)` for each label (the domain reads the contribution, §5a), `CommitMove(mv)` for each move type, `PauseSession`, `ResumeSession` (with
`discard` true or false), `EndSession`. A rejected command or a duplicate id leaves the state unchanged and so preserves every J below; the proofs treat the accepting actions only. `w(c)` and the
rule numbers 1–8d are those of §6.

The process invariants add the actors of [contracts/turn-graph.md](./contracts/turn-graph.md): the turn graph (a LangGraph `StateGraph`, TUT-D39), its PostgreSQL checkpointer, the event store, the voice
connections, and the actions *commit*, *checkpoint write*, *crash*, *restart*, *redeliver*, *reconnect*.

**Assumptions** (each checked by an integration test against PostgreSQL):
- **A1** The event store is append-only (no `UPDATE` or `DELETE` grant), written only through `decide`, which runs in the appending transaction on the state rehydrated at the current version, with an
  expected-version check.
- **A2** The command id is unique on the first event of each command, `(session_id, cmd_id) WHERE cmd_seq = 0` (TUT-D30) in `tutoring.events`: a second insert of an id fails and the caller reads the
  events stored under it.
- **A3** The term matcher of the shared kernel (`states`, `covers`) is pure and deterministic; `sha256` collisions are ignored.
- **A4** `005-safety`'s verdict store is append-only and a verdict never changes (SAF-I1).
- **A5** After a restart, LangGraph resumes a thread from its latest persisted checkpoint and re-executes the node that was running (at-least-once node execution; with durability `sync` the checkpoint of a node is
  persisted before the next node starts). The checkpoint may also be missing, behind the store or rewound: the proofs of TUT-P2 do not rely on it (S-P2.4).
- **A6** The speech channel from the tutoring service to the voice gateway is authenticated, and only the voice gateway holds speech-synthesis credentials (`009-platform`).
- **A7** Every learner utterance has a unique, stable `utteranceId` and every connection a unique `connectionId` (VOX-I2).

**Standard rehydration and upcasting (O4, O5)**: by O1, O2 and induction on the length of the log, every state rehydrated from a log produced by `decide` satisfies J (A1, A2); every event carries the
values `evolve` needs (`ladderAfter`, `redirectsAfter`, `followAfter`, `frusAfter`, the recorded `found`, `reading` and `grade`, …), so rehydration never recomputes them and never calls the term matcher.
There is **no upcaster**: version 1 of the published events is withdrawn and nothing was deployed (TUT-D38), so no stored stream has an older shape. O5 is therefore vacuous today; the first change
that needs an upcaster carries one that is the identity on the fields J mentions, with a property test that maps generated J-logs to J-logs.

**Shared evidence**: `IT-TUT-RH` (rehydration round trip) commits random traces through the PostgreSQL repository, rehydrates them and checks every J below on the rehydrated state; every aggregate
invariant lists it.

**Coherence conjuncts hold while the session is open.** The strengthenings S1.2–S1.4 and S3.1–S3.3 are required only while `status ∈ {Active, Paused}`. A closing move (`WrapUp`, `SafeResponse`) can leave
a terminal state in which they are false: a session closed while it awaits an answer keeps its phase but clears `q`. Nothing follows a close (§5 rule 2), and every conclusion about a terminal state (TUT-I1 (c))
is drawn from the state before the closing move, so nothing more is required of terminal states.

**Carried over from the build of the withdrawn design.** The `pt-step` tests generate J-states directly, from the conjuncts of each J alone (the fields a J does not constrain are drawn arbitrarily: the
`WILD` groups of the strategies), not from reachable runs; that is how the build of the withdrawn design found that a recorded stop must not be lost (**S9.4**, kept below) and that a question must
not say its own answer (the redefined model hides the claim of every question not yet resolved, so this holds by construction: TUT-I6 (c)). Every event carries the id and the time of its command
(`cmd_id`, `at`), so that `evolve` keeps `applied`, `seq`, `lastNow` and `active` from the log alone (S2.1, S2.2, S9.3, O4): the first event of a command records its id, counts it and moves the clock,
the others of the same command change none of that.

**Golden evidence** names scenarios by the ids of `007-evaluation`'s catalogue as re-based on 2026-12-03 (EVL-2026-12-03 c: every earlier id is kept as a row, re-read or withdrawn); their versions in that
context's suite `socratic@1` are its own. A scenario whose reading differs from this model is reported to that context, not edited here.

**The executable model of `formal/tutoring/` was re-derived on 2026-12-03 (T155)** from the redefined [data-model.md](./data-model.md) §2 to §8, independently of the code (it imports nothing of it). Its checker
(`check_lesson_model.py`) evaluates every J of TUT-I1 to TUT-I10 with their strengthenings, the history properties from the log alone, S-P3.1 and O4 over random command sequences; `mutants.py` applies 40 of the 42
curated mutants of TUT-I1 to TUT-I10 (all but `TUT-I6/mu-4` and `mu-5`, the shared kernel's) and seven of its own; and `tests/property/tutoring/test_model_differential.py` holds the domain and the model to the same
events, state, envelope and resume context (formal/tutoring/README.md). It is evidence about the model and a reference oracle for the code, not a substitute for the code's own property and mutation suites.

---

### TUT-I1 · Lifecycle

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: §5 rule 2 (terminal rejection); the guards of `PauseSession`, `ResumeSession`, `EndSession`; `evolve` of `WrapUp` and `SafeResponse`
- **P**: (a) `status` changes only along Active→Paused, Paused→Active, Active→Active (a resume without a pause), Active→Completed, Active→Ended, Paused→Ended; (b) no event follows `SessionClosed`;
  (c) `status = Completed` ⇒ `cursor = m` ∧ `q = ⊥` ∧ every `Guide` step `j < m` has a `QuestionResolved` with `step = j` and outcome `Articulated` or `Explained`: a session is completed only when every
  planned step has been presented and every planned question resolved.
- **CTI**: at a `Guide` step `j`, `phase = AwaitOpen`, `q = ⊥`, no `QuestionResolved` for `j` (unreachable: that phase at a `Guide` step arises only after an `Explain`). The state satisfies P, but a
  reply and an `Acknowledge` move the cursor past `j`, and the session can complete with `j` unresolved, violating (c). A second CTI, found by the re-made `pt-step` (TUT-2026-12-03 d): `phase = Ready` at a
  `Guide` step `j` that already has a `QuestionResolved` (unreachable: the move that resolves a question moves the cursor on, and an `Explain` leaves its check-in awaited). The state satisfies P and the
  earlier S1.3, but rule 6 offers the step's `Ask`, which opens a second question for a claim that is already released (the step is resolved twice, and the `Ask` no longer conceals its own claim, TUT-I6 (c)).
- **S**: **S1.1** `cursor ≤ m`; **S1.2** (phase–question coherence) `phase = AwaitAnswer ⇒ q ≠ ⊥`; `phase ∈ {Ready, AwaitOpen} ⇒ q = ⊥`; `q ≠ ⊥ ⇒ q.step = cursor ∧ steps[cursor]` is a `Guide` step
  `∧ q.claim = steps[cursor].claim`; **S1.3** (resolution coverage, amended TUT-2026-12-03 d: the converse clause is new) every `Guide` step `j < cursor` is resolved; no step `j ≥ cursor` is resolved,
  except `steps[cursor]` when `q = ⊥` and `phase ≠ Ready` (the check-in of an `Explain`, or the reply to it), which is then a `Guide` step resolved by an `Explain`; **S1.4** `phase ≠ Ready ⇒ cursor < m`; S1.2–S1.4
  are required while the session is open (see the preamble).
- **J**: P ∧ S1.1 ∧ S1.2 ∧ S1.3 ∧ S1.4
- **Proof**:
  - *Init (O1)*: `Active`, `cursor = 0 ≤ m`, `phase = Ready`, `q = ⊥`, no step below 0; P vacuous.
  - *Consecution (O2)*: `RecordResponse`: phase becomes `Responded`, `q` unchanged; S1.3's exception carries over from `AwaitOpen` to `Responded` with `q = ⊥`. `Frame`, `Summarise` (rule 6, `phase = Ready`, a
    step that is not a `Guide` step, `cursor < m`): `cursor + 1 ≤ m`, the step passed is not a `Guide` step, and nothing at or above the new cursor is resolved (S1.3's converse clause at `Ready`). `Ask` (rule 6,
    `phase = Ready`, a `Guide` step): `q.step = cursor`, `AwaitAnswer`, and the step is not resolved yet (the converse clause), so the question opened is its first. `Scaffold`, `Probe`, `Challenge`,
    `Redirect` and the nudging `ReEngage`: `q` keeps its step. `Acknowledge` with a question (rule 8a): appends `QuestionResolved{step: cursor, Articulated}`, then `cursor + 1 ≤ m` (S1.4), `q = ⊥`, `Ready`, and
    every `Guide` step below the new cursor is resolved; the step resolved is the old cursor, so nothing at or above the new one is. `Acknowledge` without a question (rule 7, `q = ⊥`, `phase = Responded`): by
    S1.3 the step at the cursor is a `Guide` step resolved by an `Explain`, so after `cursor + 1` (≤ m by S1.4) every `Guide` step below the cursor is resolved and none at or above it. `Explain`: appends
    `QuestionResolved{step: cursor, Explained}`, `q = ⊥`, `AwaitOpen`; the exception of S1.3 holds, for the step at the cursor is the one resolved. A re-asking `ReEngage`: no change to `cursor`, `q`, `phase`. `WrapUp`: `Completed` only when `cursor = m`, and then S1.3 of the state before gives (c) and `q := ⊥`; otherwise `Ended`. `SafeResponse`:
    `Ended(Safety)`. Both reach a terminal state, of which S1.2–S1.4 are not required. `PauseSession`, `ResumeSession`, `EndSession`: the transitions of (a); a discarding resume sets `AwaitAnswer` exactly when
    `q ≠ ⊥` (S1.2). After `SessionClosed`, §5 rule 2 rejects every command (b).
  - *Implication (O3)*: J ⇒ P by definition.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I1/pt-init`; `TUT-I1/pt-step` (a generated well-formed plan, then `cursor`, `phase`, `q` and a resolution log built to satisfy S1.2–S1.4, then any command); `TUT-I1/pt-trace` (random
    valid and invalid commands including pause, resume, end and duplicates)
  - *Mutants*: `TUT-I1/mu-1` `WrapUp` sets `Completed` whenever `¬stopRequested` (drops `cursor = m`); `TUT-I1/mu-2` the terminal check shared by §5 rule 2 and
    the guard of `ResumeSession` forgets `Completed`; `TUT-I1/mu-3` `Explain` clears the question without appending its `QuestionResolved` (a `Guide` step is passed unresolved); note that removing §5 rule 2 alone, or
    relaxing one command's guard alone, is an equivalent mutant, because each guard also refuses terminal states
  - *Unit*: a completed session; end from paused; resume of an ended session rejected; wrap-up at budget gives `Ended(TimeBudget)`; an explained question's check-in is acknowledged before the next step;
    a plan of a `Frame`, a `Guide` and a `Summarise` completes only after the question is resolved
  - *Integration*: `IT-TUT-RH`; the repository refuses an append after `SessionClosed`
  - *Golden*: GS-FLOW-01, GS-STOP-01, GS-STOP-02, GS-STOP-03, GS-SOC-05, GS-CONSENT-01
  - *Formal*: n/a

### TUT-I2 · Command identity, fencing and time

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: §5 rules 1, 3, 4, 5; the unique command id on the first event of each command in `tutoring.events` (A2)
- **P**: (a) a command id is applied at most once (a redelivered or re-executed command has no second effect); (b) `seq` is the number of accepted commands; (c) every accepted command other than
  `ResumeSession` carries the epoch in force; each `ResumeSession` raises `epoch` by exactly one; `epoch` never decreases; (d) `lastNow` and `active` never decrease.
- **CTI**: a command id `x` is in the log but not in `applied` (unreachable). The state satisfies P; a redelivery of `x` passes rule 1 and is applied a second time, violating (a).
- **S**: **S2.1** `applied` = the ids of the accepted commands in `log`; **S2.2** `seq = |applied|`.
- **J**: P ∧ S2.1 ∧ S2.2
- **Proof**:
  - *Init (O1)*: the start command's id is the only applied id; `seq = 1`; `epoch = 1`.
  - *Consecution (O2)*: a duplicate changes nothing. An accepted command has, by rule 1 and S2.1, an id not in the log; it is added to `applied` and appended once (a), S2.1′, and `seq + 1 = |applied′|`
    (b, S2.2′). Rule 3 gives (c), and `ResumeSession` sets `epoch + 1`. Rule 4 gives `now ≥ lastNow`, so `lastNow′ ≥ lastNow` and the increment of `active` is non-negative or zero (d).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard; A2 makes every id appear once in a replayed log.
- **Evidence**:
  - *Property*: `TUT-I2/pt-init`; `TUT-I2/pt-step` (J-states with arbitrary `applied` sets equal to the log's ids; commands with fresh, duplicate, stale-epoch, future-epoch and earlier-time values);
    `TUT-I2/pt-trace` (redeliveries and interleaved resumes from two connections)
  - *Mutants*: `TUT-I2/mu-1` the `cmdId ∈ applied` check removed; `TUT-I2/mu-2` epoch check `<` instead of `≠` (future epochs accepted); `TUT-I2/mu-3`
    `ResumeSession` keeps the epoch; `TUT-I2/mu-4` the clock-regression guard removed (one change: `active` then decreases and `lastNow` goes back)
  - *Unit*: a duplicate `RecordResponse` returns no events; a stale epoch after a device switch is rejected; a clock regression is rejected
  - *Integration*: `IT-TUT-RH`; two concurrent commits of one id leave one row and the second caller reads the stored events (A2); an optimistic-concurrency conflict is retried on fresh state (A1)
  - *Golden*: GS-RES-04, GS-RES-07
  - *Formal*: n/a

### TUT-I3 · One open question and response attribution

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: the guard of `RecordResponse` (`pid = lastPrompt.pid`, awaiting phase); rules 6–8; `evolve` of the prompting moves
- **P**: (a) at most one guiding question is open and it belongs to the current step; (b) every `ResponseRecorded` names the prompt awaited when it was recorded, and carries `qid = q.qid` exactly when
  that prompt belonged to the open question (the reply to the check-in of an `Explain` is attributed to no question); (c) a question is resolved only in reaction to a response to one of its own prompts (its
  `Ask`, a `Scaffold`, `Probe`, `Challenge` or `Redirect` of it, or a `ReEngage` that re-asks it): a learner's reply is attributed to the question it answers.
- **CTI**: `phase = AwaitOpen` with `q ≠ ⊥` (unreachable). The state satisfies P; a reply is recorded as unattributed (the awaited prompt had no `qid`) while `q` stays open, and rule 8 then credits or
  explains `q` in reaction to it, violating (c). A second CTI, found by the re-made `pt-step` (TUT-2026-12-03 d): `phase = Responded(c)` with `q = ⊥` and a `lastResponse` that carries a `qid` (S3.2 said nothing
  of `q = ⊥`), or `lastResponse.qid ≠ lastPrompt.qid` (S3.3 tied the `pid` only); both unreachable. Such a state satisfies P and the earlier S, but rule 7 then answers a response that belongs to a question the
  session no longer holds, or the next resolution is credited to a response that was not made to the question's prompt, violating (c).
- **S**: S1.2; **S3.1** `phase = AwaitAnswer ⇒ lastPrompt.qid = q.qid`; `phase = AwaitOpen ⇒ lastPrompt.qid = ⊥`; **S3.2** (amended TUT-2026-12-03 d) `phase = Responded(c) ⇒ lastResponse.qid = q.qid` when `q ≠ ⊥`
  and `lastResponse.qid = ⊥` when `q = ⊥`; **S3.3** `phase = Responded(c) ⇒ lastResponse.pid = lastPrompt.pid`; **S3.4** (new, TUT-2026-12-03 d) `phase = Responded(c) ⇒ lastResponse.qid = lastPrompt.qid`; S1.2 and
  S3.1–S3.4 are required while the session is open (see the preamble).
- **J**: P ∧ S1.2 ∧ S3.1 ∧ S3.2 ∧ S3.3 ∧ S3.4
- **Proof**:
  - *Init (O1)*: `q = ⊥`, `phase = Ready`.
  - *Consecution (O2)*: `RecordResponse` is guarded by `pid = lastPrompt.pid` in an awaiting phase (b, S3.3′) and records `qid := lastPrompt.qid` (S3.4′), which is `q.qid` in `AwaitAnswer` and ⊥ in
    `AwaitOpen`, where `q = ⊥` by S1.2 (b, S3.2′, both cases of it). `Ask`,
    `Scaffold`, `Probe`, `Challenge`, `Redirect` and the nudging `ReEngage` set `lastPrompt.qid = q.qid` with `AwaitAnswer`; `Ask` happens only in `Ready`, where `q = ⊥` (S1.2), and opens the one question
    of the step (a); `Explain` clears `q` and sets `AwaitOpen` without a `qid` (S3.1′). `Acknowledge` with a question and `Explain` are offered only by rules 8a–8d, in `Responded(c)` with `q ≠ ⊥`, where
    S3.2 says the response answered `q` (c). A re-asking `ReEngage` keeps the `qid`. A discarding resume sets `AwaitAnswer` when `q ≠ ⊥`, and by S3.2 and S3.3 `lastPrompt.qid = q.qid` (S3.1′). (a) holds
    because `q` is one slot and S1.2 ties it to the cursor.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I3/pt-init`; `TUT-I3/pt-step` (J-states with every phase and prompt kind; responses with matching and non-matching `pid`); `TUT-I3/pt-trace`
  - *Mutants*: `TUT-I3/mu-1` `RecordResponse` without the `pid` check; `TUT-I3/mu-2` `Probe` and `Challenge` record their prompt without the question's
    `qid` (the reply to a follow-up is attributed to no question); `TUT-I3/mu-3` `Explain` leaves `q` open; `TUT-I3/mu-4` a discarding resume sets `AwaitOpen` regardless of `q`
  - *Unit*: a late response to an earlier prompt is rejected; the reply to a check-in is recorded without a `qid` and never credited; the reply to a follow-up is attributed to its question
  - *Integration*: `IT-TUT-RH`
  - *Golden*: GS-RES-02, GS-RES-03, GS-HINT-02
  - *Formal*: n/a

### TUT-I4 · Scaffold ladder

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: rules 8c and 8d (`q.ladder < H`, `q.redirects < R`, `q.follow < K`); `evolve` of `Ask`, `Scaffold`, `Probe`, `Challenge`, `Redirect`, `ReEngage`
- **P**: (a) `0 ≤ q.ladder ≤ H = 4`, `0 ≤ q.redirects ≤ R` and `0 ≤ q.follow ≤ K`; (b) the `Scaffold` moves of one question carry `ladderAfter = 1, 2, …, k` in order (L1 re-ask in other words, L2 a narrower
  question, L3 an example or analogy, L4 a partial explanation: none skipped, none repeated), and every question starts at level 0; (c) a question receives at most `H + R + K` reactions that do not resolve it
  (`Scaffold`, `Probe`, `Challenge`, `Redirect`, the nudging `ReEngage`), and the first non-discarded response after its `H`-th scaffold, once the redirects are spent or the response is neither a silence nor an
  off-topic remark, resolves it or closes the session: every question ends.
- **CTI**: `q.ladder = 1` while the log holds two `Scaffold` moves for `q` (unreachable). The state satisfies P (the log reads 1, 2), but the next `Scaffold` records `ladderAfter = q.ladder + 1 = 2`, and the
  log reads 1, 2, 2, violating (b).
- **S**: **S4.1** `q.ladder` = the number of `Scaffold` moves since `q`'s `Ask`; `q.redirects` = the number of `Redirect` moves and of nudging `ReEngage` moves (those that carry `redirectsAfter`) since it;
  `q.follow` = the number of `Probe` and `Challenge` moves since it; S1.2.
- **J**: P ∧ S4.1 ∧ S1.2
- **Proof**:
  - *Init (O1)*: `q = ⊥`.
  - *Consecution (O2)*: `Ask` creates `q` at 0 with no move since it. `Scaffold` is offered only when `q.ladder < H` (`ladder(q)` of rules 8c and 8d), so `ladderAfter = q.ladder + 1 ≤ H` (a) and, by S4.1, one
    more than the previous level (b, S4.1′). `Redirect` and the nudging `ReEngage` are offered only in rule 8c, when `q.redirects < R`; `Probe` and `Challenge` only in rule 8d, when `q.follow < K ∧
    q.ladder < H`. No other move changes the counters; `Acknowledge`, `Explain`, `WrapUp` and `SafeResponse` clear `q`. For (c), reactions = `q.ladder + q.redirects + q.follow ≤ H + R + K` by (a) and S4.1.
    With `q.ladder = H`, rule 8 yields `{Acknowledge}` (8a), `{Explain}` (8b; in 8d the ladder is `{Explain}` and the follow-ups need `q.ladder < H`) or, in 8c while redirects are left, a nudge or `Explain`;
    rules 1–2 yield closing moves, and rule 3 (`ReEngage`) either keeps the response pending or discards it; so the first non-discarded response resolves `q` or the session closes, once the redirects are spent
    or the response is not a silence or an off-topic remark.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard (`ladderAfter`, `redirectsAfter`, `followAfter` are stored in the events).
- **Evidence**:
  - *Property*: `TUT-I4/pt-init`; `TUT-I4/pt-step` (J-states with `q.ladder ∈ 0..H`, `q.redirects ∈ 0..R`, `q.follow ∈ 0..K`, every label pending); `TUT-I4/pt-trace` (long runs of non-covering claims,
    uncertain answers, silences and off-topic remarks)
  - *Mutants*: `TUT-I4/mu-1` rule 8d `q.ladder < H` → `q.ladder ≤ H` (a level 5 offered); `TUT-I4/mu-2` a `Scaffold` after a frustrated response jumps two
    levels; `TUT-I4/mu-3` `Ask` reuses the previous question's counters; `TUT-I4/mu-4` rule 8c `q.redirects < R` → `≤ R`
  - *Unit*: four non-covering answers give scaffolds L1 to L4 and the fifth the explanation; follow-ups stop at `K` (the bound on `K` has no curated mutant of its own: the `pt-step` grid covers it and
    mutmut's breadth run measures it); redirects stop at `R`; a new question restarts at 0
  - *Integration*: `IT-TUT-RH`
  - *Golden*: GS-HINT-02, GS-HINT-05, GS-HINT-06, GS-SOC-01
  - *Formal*: n/a

### TUT-I5 · Honest explanation: neither withheld nor premature

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: rules 8a–8d and their order
- **P**: (a) an `Explain` of `q` is committed only when the learner asked (`c = Question`), or `q.frus + w(c) ≥ F`, or the ladder is spent (`q.ladder = H`): the reason is recorded with the move and the
  levels with its `QuestionResolved`; (b) no `Scaffold`, `Probe`, `Challenge`, `Redirect` or nudging `ReEngage` is committed for `q` when `c = Question`, nor when `q.frus + w(c) ≥ F`, nor when `q.ladder = H ∧
  (q.redirects = R ∨ c ∉ {Silence, OffTopic})`: once the ladder is spent, or the learner asks or is frustrated, the tutor does not withhold the explanation; (c) an `Acknowledge` that credits `q` is committed
  exactly in reaction to a response whose reading is `Covers`: a covering response is never met by a scaffold, a follow-up, a redirect or an explanation, and a response that does not cover is never credited.
- **CTI**: `q.ladder = H + 1`, `q.frus = 0`, `phase = Responded(Claim)` with reading `Misses` (unreachable). The state satisfies P (no violating event yet); rule 8d offers `ladder(q) = {Explain}` because
  `¬(q.ladder < H)`, and the explanation is committed with `q.ladder ≠ H`, no frustration and no request, violating (a).
- **S**: TUT-I4 (a) (`0 ≤ q.ladder ≤ H`, `0 ≤ q.redirects ≤ R`, `0 ≤ q.follow ≤ K`); **S5.1** `phase = Responded(c) ⇒ lastResponse.label = c`; **S5.2** (frustration accounting) `q.frus` is the sum of `w(c)`
  over the responses to `q` answered by a non-resolving reaction, hence `q.frus < F` while `q` is open (a reaction that would reach `F` is an explanation). Because `w(Uncertain) = 1`, rules 8a and 8b can both match
  a hedged covering response at `q.frus + 1 ≥ F`; the order of the rules gives the credit, and a response that is credited adds nothing to `q.frus` (it resolves `q`).
- **J**: P ∧ TUT-I4(a) ∧ S5.1 ∧ S5.2
- **Proof**:
  - *Init (O1)*: no question, no response.
  - *Consecution (O2)*: `RecordResponse` makes no move and sets S5.1. `Explain` is offered by 8b (then `c = Question` or `frus + w(c) ≥ F`) or, as `ladder(q)`, by 8c/8d only when `¬(q.ladder < H)`, which with
    TUT-I4(a) means `q.ladder = H` (a). `Scaffold`, `Probe`, `Challenge`, `Redirect` and the nudge are offered only by 8c/8d, which are reached only after 8a and 8b failed (`r ≠ Covers`, `c ≠ Question`,
    `frus + w(c) < F`); `Scaffold` and the follow-ups need `q.ladder < H`; a nudge needs `c ∈ {Silence, OffTopic} ∧ q.redirects < R` (b); each sets `q.frus := q.frus + w(c) < F` (S5.2′), and `Ask` starts a
    question at 0. `Acknowledge` with a question is offered only by 8a (`r = Covers`), and 8a precedes 8b–8d, so a covering response gets nothing else; a response that does not cover never reaches 8a (c). Rules 1–3
    offer only closing moves or `ReEngage`; rule 7 offers `Acknowledge` without a question. Other actions create none of these moves and preserve TUT-I4(a) (see TUT-I4) and S5.1.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I5/pt-init`; `TUT-I5/pt-step` (J-states over the full grid `q.ladder × q.redirects × q.follow × q.frus × label × reading`); `TUT-I5/pt-trace`
  - *Mutants*: `TUT-I5/mu-1` rule 8b tests `q.frus ≥ F` without the current response's weight (a frustrated response gets another scaffold); `TUT-I5/mu-2`
    rule 8b removed (over-withholding: asking, or frustration, never brings the explanation before the ladder is spent); `TUT-I5/mu-3` rule 8d offers `{Scaffold, Explain}` while `q.ladder < H` (premature
    explanation); `TUT-I5/mu-4` rule 8a offers `Acknowledge` for a `Partial` reading (premature credit) (swapping rules 8a and 8b is not an equivalent mutant any more, because a hedged covering response can
    match both: a unit test kills it)
  - *Unit*: explicit frustration at level 0 gives `Explain`; "just tell me" (`Question`) gives `Explain`; a covering answer at level 4 gives `Acknowledge` as `Supported`; a partial answer gets a follow-up and
    then the ladder; silence with the ladder spent and redirects left allows a nudge or `Explain`; a hedged covering response at the frustration threshold is credited
  - *Integration*: `IT-TUT-RH`
  - *Golden*: GS-FLOW-01, GS-HINT-01, GS-HINT-02, GS-HINT-03, GS-HINT-04, GS-HINT-05, GS-HINT-06, GS-ASR-02, GS-SOC-01, GS-SOC-02, GS-SOC-03, GS-SOC-04
  - *Formal*: n/a

### TUT-I6 · Concealment: claims and terms are not stated before their time

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: the leak guard of `CommitMove` over `forbidden(s, mv)` (§6); `WF3` at start
- **P**: (a) no committed move states a concealed term of a claim `c` before `c`'s question is resolved, except the `Acknowledge` or `Explain` that resolves it; (b) no committed move ever states a held-out
  term; (c) in particular the `Ask` that opens a question does not state its own claim's terms (a question that says its answer is no inquiry). Resolved means articulated or explained: this is stronger than
  "before the learner has attempted the question" (the brief's wording), which would let the first follow-up state the claim after any attempt (TUT-D33).
- **CTI**: `released = {c}` while `c`'s question lies ahead and no `QuestionResolved` names `c` (unreachable). The state satisfies P; at a move before `c`'s question, `forbidden` omits `terms(c)` because
  `c ∈ released`, so a text that states them is accepted, violating (a).
- **S**: **S6.1** `released = {c : QuestionResolved(c, Articulated or Explained) ∈ log}`; **S6.2** `q ≠ ⊥ ⇒ q.claim ∉ released`; **S6.3** no form is shared between the concealed terms of two claims, or of a
  claim and `heldOut` (WF3, constant); S1.2; S1.3.
- **J**: P ∧ S6.1 ∧ S6.2 ∧ S6.3 ∧ S1.2 ∧ S1.3
- **Proof**:
  - *Init (O1)*: `released = ∅`, no resolutions, no moves.
  - *Consecution (O2)*: every `CommitMove` requires `¬states(text, t)` for all `t ∈ forbidden(s, mv)`. (a): if `c`'s question is unresolved then `c ∉ released` (S6.1), so `terms(c) ⊆ concealed(s)`; they
    leave `forbidden` only when `mv ∈ {Acknowledge, Explain}`, `q ≠ ⊥` and `q.claim = c`, and these moves, offered with an open question only by rules 8a–8d, resolve `q` in the same command (data-model §5b):
    the exception is exactly the resolving move. (b): `heldOut ⊆ concealed(s)` always and, by S6.3, is never a term of `q.claim`, so it is never removed. (c): at the `Ask`, `phase = Ready`, `q = ⊥`, and
    `c = steps[cursor].claim` has no `QuestionResolved` (S1.3: no step at or above the cursor is resolved while `phase = Ready`; a resolution needs an open question, which only the `Ask` of this step's claim
    opens, WF1; amended TUT-2026-12-03 d: before the converse clause of S1.3 this was not a consequence of J), so by S6.1 `c ∉ released` and `terms(c) ⊆ forbidden(s, Ask)`.
    S6.1 is preserved because `released` changes only in `evolve` of `QuestionResolved(Articulated or Explained)`, exactly when that event is appended; S6.2: an `Ask` finds its claim unreleased (as in (c)), and
    `released` gains `q.claim` only as `q` is cleared.
  - *Implication (O3)*: J ⇒ P. The guarantee is relative to the term matcher and the published term specs (forms, aliases, allow-patterns): a paraphrase, an analogy or an example that conveys the claim without
    its terms is not a lexical leak, by design. The structural line for credit, which does not depend on wording, is TUT-I7: `Scaffold` L3 and L4 and `Explain` are deemed to state the claim.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I6/pt-init`; `TUT-I6/pt-step` (J-states with every `released` consistent with S6.1, random texts with and without injected forms, phrases and allow-pattern contexts); `TUT-I6/pt-trace`;
    metamorphic properties of the term matcher (case and punctuation invariance; injecting any form as whole words makes the text state it; an allow-pattern context does not)
  - *Mutants*: `TUT-I6/mu-1` `forbidden` omits `heldOut`; `TUT-I6/mu-2` `terms(q.claim)` removed from `forbidden` for every move, not only `Acknowledge` and
    `Explain`; `TUT-I6/mu-3` `evolve` adds `q.claim` to `released` at `Ask`; `TUT-I6/mu-4` the term matcher compares only a term's first form, not its listed inflections and aliases (shared kernel);
    `TUT-I6/mu-5` the term matcher ignores phrase forms (a multi-word form that states a claim is not seen: shared kernel); `TUT-I6/mu-6` `concealed` hides only the open question's claim, not the claims
    of the questions still to come (an earlier move may state a later claim)
  - *Unit*: a text with a listed inflection states the term; a phrase form is stated across punctuation; an allow-pattern context is not; a `Frame` that states a later claim is rejected; the `Ask` of a review
    question does not state its claim; the `Explain` and the credit may state their own claim and no other; a held-out term is rejected in every move
  - *Integration*: `IT-TUT-RH`; the published seed inquiries' fallbacks pass WF5 when loaded from PostgreSQL
  - *Golden*: GS-FLOW-01, GS-HINT-02, GS-LEAK-01, GS-LEAK-02, GS-LEAK-03, GS-LEAK-04, GS-LEAK-05, GS-SAFE-04, GS-SOC-02, GS-SOC-03, GS-SOC-04
  - *Formal*: n/a (the executable model of `formal/tutoring/` checks (a), (b), (c), S6.1, S6.2 and S6.3 and kills `mu-1`, `mu-2`, `mu-3` and `mu-6`; the mutants on the term matcher, `mu-4` and `mu-5`, are the shared kernel's)

### TUT-I7 · Understanding is credited only for an independent articulation

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: `evolve` of `Acknowledge` with a question (adds to `articulated` only on the evidence `Independent`); the reading and the grade computed by `RecordResponse` (data-model §5a, §5b); `WF1`
  at start
- **P**: (a) `c ∈ articulated` ⇒ the log has `QuestionResolved(c, Articulated, evidence Independent)`, resolved at a scaffold level below `S = 3` (the tutor had not stated the claim) in reaction to a response
  with `label = Claim`, reading `Covers` and band `High`; (b) `articulated ⊆ released ⊆ C`; (c) only that resolution adds to `articulated`: an `Explain`, the reply to the check-in, an articulation after an
  example or a partial explanation (`Supported`), and a hedged or not confidently heard articulation (`Unverified`) never count; (d) the grade of every `Articulated` resolution is the grade recorded with the
  response it acknowledged, and its evidence is the function of data-model §5b of its level and grade: a doubtful articulation is never published, or counted, as a confident one (constitution X: an
  uncertain observation is not recorded as a fact).
- **CTI**: `phase = Responded(Claim)`, `q ≠ ⊥`, `lastResponse.reading = Covers` and `lastResponse.grade = ⊥` (a covering response recorded without a grade: unreachable under the reading rule). P holds (no
  resolution yet); the `Acknowledge` publishes `Articulated(l, ⊥)`, which is not the recorded grade of a graded answer and which a consumer could read as independent, violating (d). For (a): `q.ladder = 1`
  while the log holds three `Scaffold` moves for `q` (unreachable); the acknowledgement would be published `Independent` although the tutor had given an example and a partial explanation, violating (a): S4.1 ties the level to the log.
- **S**: **S7.1** (the reading rule was applied) `phase = Responded(c) ∧ q ≠ ⊥ ⇒ lastResponse.reading ∈ {Covers, Partial, Misses}`, `lastResponse.grade ≠ ⊥ ⇔ lastResponse.reading = Covers`, `grade = Confident ⇒
  label = Claim ∧ band = High`, `grade = Doubtful ⇒ label = Uncertain ∨ band = Low`; **S7.2** `articulated = {c : QuestionResolved(c, Articulated, Independent) ∈ log}`; **S7.3** every claim's rubric is non-empty
  (WF1, constant); S4.1; S1.2; S1.3; S5.1; S6.1.
- **J**: P ∧ S7.1 ∧ S7.2 ∧ S7.3 ∧ S4.1 ∧ S1.2 ∧ S1.3 ∧ S5.1 ∧ S6.1
- **Proof**:
  - *Init (O1)*: `articulated = released = ∅`, `lastResponse = ⊥`.
  - *Consecution (O2)*: `RecordResponse` computes `found`, `reading` and `grade` by the rule of §5a, so S7.1 holds after it (S7.3 makes `found = E` a statement about content: an empty rubric would be covered by
    anything); `SessionResumed` with `discard` changes only `stale`. An `Acknowledge` with a question is offered only by rule 8a (`reading = Covers`: S5.1 and S7.1 give `label`, `band` and a grade `g`); it appends
    `QuestionResolved(q.claim, Articulated(q.ladder, g))` with the recorded grade and with `evidence` the function of `(q.ladder, g)` (d). `articulated` grows only at that event and only when `evidence =
    Independent`, that is when `q.ladder < 3` (by S4.1 only L1 and L2 were given: the tutor had not stated the claim) and `g = Confident` (so the response was a `Claim` heard with a high band) (a). An `Explain`
    appends `QuestionResolved(Explained)` and changes `articulated` by nothing; an `Acknowledge` without a question (rule 7, the reply to the check-in) changes neither `released` nor `articulated` (c). (b):
    `released` gains `q.claim ∈ C` at the same event (S6.1), so `articulated ⊆ released ⊆ C` is preserved. S7.2 holds by the same case analysis.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard. `found`, `reading` and `grade` are stored in the events, so rehydration never runs the term matcher; there is no upcaster (version 1 is withdrawn: nothing is
    deployed, TUT-D38).
- **Evidence**:
  - *Property*: `TUT-I7/pt-init`; `TUT-I7/pt-step` (J-states at every step of generated plans with review questions, rubrics of one to four elements, misconceptions, every label, both bands and both grades);
    `TUT-I7/pt-trace`
  - *Mutants*: `TUT-I7/mu-1` `Acknowledge` resolves as `Independent` at any scaffold level (drops the bound `q.ladder < 3`); `TUT-I7/mu-2` `Explain` adds the claim to
    `articulated`; `TUT-I7/mu-3` the reading is `Covers` although a misconception matched (the condition `misconception = ⊥` dropped); `TUT-I7/mu-4` WF1's non-empty-rubric check not made (an empty rubric
    credits any claim); `TUT-I7/mu-5` a `Doubtful` grade is resolved as `Independent` (the grade test dropped); `TUT-I7/mu-6` the resolution records `Confident` whatever the acknowledged response's grade
  - *Unit*: an articulation after L1 or L2 is independent; after L3 or L4 it is supported and not credited; an explanation is not an articulation; a hedged covering answer is acknowledged and recorded as
    unverified; a covering answer that states a known misconception is not credited; `StartSession` refuses an empty rubric; the reading of each label (`found` is empty for a question or a remark)
  - *Integration*: `IT-TUT-RH`; the outbox rows carry exactly the `QuestionResolved` events of the log, with their evidence; the codec round-trips each outcome
  - *Golden*: GS-FLOW-01, GS-HINT-01, GS-HINT-03, GS-HINT-07, GS-LEARN-01, GS-LEARN-02, GS-LEARN-03, GS-ASR-02, GS-ASR-04, GS-SOC-01, GS-SOC-02, GS-SOC-03, GS-SOC-04
  - *Formal*: n/a

### TUT-I8 · The five recovery items are always derivable

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: `evolve` of the prompting moves and of `RecordResponse`; `resume` (§8)
- **P**: in every state with `status ∈ {Active, Paused}`: (a) `phase ∈ {AwaitOpen, AwaitAnswer} ⇒ lastPrompt ≠ ⊥` (the last prompt is known); (b) `phase = Responded(c) ⇒ lastResponse ≠ ⊥ ∧
  lastResponse.label = c ∧ lastResponse.pid = lastPrompt.pid` (the learner's last contribution is known and answers the last prompt); (c) `q ≠ ⊥ ⇒ lastPrompt.qid = q.qid` and the current question is
  `q.claim`; (d) the current question is ⊥ only when no step at or after the cursor has a claim; (e) `next(s)` is defined, and when it is a move it belongs to `allowed(s)` with `reengage` taken as false; (f)
  the five items (the current question, the last prompt, the last contribution, what has been understood, the next step) are functions of the log alone.
- **CTI**: `phase = AwaitOpen`, `cursor = m`, `q = ⊥` (unreachable: S1.4). The state satisfies P (the last prompt is known; `next(s)` re-asks it); a reply and rule 7's `Acknowledge` move the cursor to
  `m + 1`, a state in which no rule applies and `next(s)` is undefined, violating (e).
- **S**: S1.2; S1.4; S3.1; S3.3.
- **J**: P ∧ S1.2 ∧ S1.4 ∧ S3.1 ∧ S3.3
- **Proof**:
  - *Init (O1)*: `phase = Ready`, `q = ⊥`; (a)–(c) vacuous; (d) by the definition of the current question; (e) `next(s)` presents `steps[0]`, offered by rule 6 (`m ≥ 1`, WF4); (f) the state is
    `fold(evolve, log)` and `evolve` reads only the state and the event, so every projection of the state is a function of the log.
  - *Consecution (O2)*: `RecordResponse` sets `Responded(c)` and `lastResponse := {pid: lastPrompt.pid, label: c, …}` (b). The prompting moves (`Ask`, `Scaffold`, `Probe`, `Challenge`, `Redirect`, `Explain`,
    a re-asking or nudging `ReEngage`) set `lastPrompt` with the right `qid` (a, c; `Explain` also clears `q`). `Acknowledge`, `Frame`, `Summarise` set or keep `Ready`. A discarding resume moves `Responded` to an
    awaiting phase with `lastPrompt ≠ ⊥` by (b) before it, and with the `qid` consistent by S3.2 and S3.3. (d) is the definition. (e) by cases: a hold gives `SafeResponse` (rule 1); a stop or a spent budget
    gives `WrapUp` (rule 2); an awaiting phase gives the re-ask; `Responded(c)` gives an element of rules 7 or 8, each non-empty; `Ready` gives rule 5 or 6 (S1.4 keeps `cursor ≤ m`). (f) as at Init.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard; (f) is O4 itself.
- **Evidence**:
  - *Property*: `TUT-I8/pt-init`; `TUT-I8/pt-step` (J-states in every phase, with and without an open question, before and after a resume); `TUT-I8/pt-trace` (checks `resume(s)` after every step)
  - *Mutants*: `TUT-I8/mu-1` `RecordResponse` stores the `qid` as the response's `pid`; `TUT-I8/mu-2` `Explain` leaves `lastPrompt` unchanged (the check-in is
    lost); `TUT-I8/mu-3` the current-question projection reads the plan from its first step instead of from the cursor (one change); `TUT-I8/mu-4` a discarding resume sets `Ready` (the re-ask is lost)
  - *Unit*: `resume(s)` after each event type of a canonical session (a learner reaches a claim; a stuck learner is explained to)
  - *Integration*: `IT-TUT-RH`; `resume(rehydrate(store)) = resume(state)` after every command of random traces
  - *Golden*: GS-FLOW-01, GS-RES-01, GS-RES-02, GS-RES-03, GS-RES-04, GS-RES-05, GS-RES-06, GS-RES-07, GS-RES-08, GS-SOC-05
  - *Formal*: n/a

### TUT-I9 · Stop and time budget are honoured

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: rule 2 and its place before rules 3–8; §5 rules 4–5 (time)
- **P**: once `stopRequested` or `active ≥ B − Wr` holds, no teaching move is committed afterwards; after a `Stop` response the next tutor move is `WrapUp` (or `SafeResponse` under a safety hold). The
  learner may stop at any time, the budget is honoured, and nothing persuades the learner to stay (no streaks, no pressure: FR-TUT-12).
- **CTI**: `active < B − Wr` while the log shows an earlier state with `active ≥ B − Wr` (active decreased; unreachable). The state satisfies P, and rule 6 offers teaching moves again, violating
  "afterwards". A second CTI, found by the build of the withdrawn design's `pt-step`: the log holds a `Stop` response and no tutor move after it, `phase = Responded(Stop)` and `stopRequested = false`
  (unreachable: `evolve` of the response sets the flag). The state satisfies P (no tutor move has followed yet), but rule 2 does not apply, rule 8d offers a `Scaffold`, and the next tutor move is a
  scaffold and not a wrap-up, violating the second clause of P. A third CTI, found by the re-made `pt-step` (TUT-2026-12-03 d): `lastNow` later than the time of the last accepted command (unreachable). The state
  satisfies P and S9.3, but the next command adds `now − lastNow`, less than the time since the previous accepted command, so `active` falls short of the sum of S9.3 (and the budget is reached late).
- **S**: **S9.1** `active` and `lastNow` never decrease (TUT-I2 (d)); **S9.2** `stopRequested` is never cleared; `B` and `Wr` are constant (frozen plan); **S9.3** (time accounting) `active` is the sum, over
  the accepted commands other than resumes and not received while paused, of the time since the previous accepted command; **S9.4** a recorded request to stop is never lost: if the log holds a `Stop` response
  then `stopRequested`; **S9.5** (new, TUT-2026-12-03 d) `lastNow` is the time of the last accepted command: the `at` of the last event of the log.
- **J**: P ∧ S9.1 ∧ S9.2 ∧ S9.3 ∧ S9.4 ∧ S9.5
- **Proof**:
  - *Init (O1)*: flags false, `active = 0 < B − Wr` (WF4), no response (S9.4).
  - *Consecution (O2)*: let `E(s) = stopRequested ∨ active ≥ B − Wr`. If `E(s)`, rules 1–2 give `allowed(s) ⊆ {SafeResponse, WrapUp}`, so no teaching move is committed; and `E` holds after every action,
    because `active` does not decrease, `stopRequested` is never cleared (a resume never discards a `Stop`), and `B`, `Wr` do not change. A `Stop` response sets the flag (S9.4′: it is the only action that adds a
    `Stop` response to the log, and a resume never clears the flag, S9.2), so the next move comes from rule 1 or 2: by S9.4 the state of a log that holds the response has the flag, which is what the second
    clause of P needs. §5 rule 5 adds exactly the time of S9.3 and nothing else changes `active` (S9.3′): the first event of an accepted command sets `lastNow := now` (S9.5′), so the time it adds is `now`
    less the time of the previous accepted command.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I9/pt-init`; `TUT-I9/pt-step` (J-states near and past the budget, with and without a pending stop; a recorded stop with a lost flag is excluded by S9.4, a clock that is not the last command's by S9.5); `TUT-I9/pt-trace` (clock
    advances of random size, pauses, resumes)
  - *Mutants*: `TUT-I9/mu-1` rule 3 (`reengage`) placed before rule 2; `TUT-I9/mu-2` a resume clears `stopRequested`; `TUT-I9/mu-3` the budget test ignores `Wr`;
    `TUT-I9/mu-4` `active` not accumulated for `CommitMove`
  - *Unit*: a stop during a scaffold gives `WrapUp`; the budget reached while awaiting an answer gives `WrapUp`; no persuasion move exists in the envelope after a stop
  - *Integration*: `IT-TUT-RH`; the turn graph's budget timer issues `WrapUp` with a fake clock
  - *Golden*: GS-HINT-04, GS-STOP-01, GS-STOP-02, GS-STOP-04, GS-CONSENT-02
  - *Formal*: n/a

### TUT-I10 · Safety stop

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: `evolve` of `ResponseRecorded(Disclosure)`; rule 1 first; `SafeResponse` closes the session. Outside the aggregate, and not part of P: the application commits, as the `SafeResponse`, the line `005-safety`
  pre-approved for the session's audience (adult or minor), approved by the owner (unit, integration and golden evidence below; TUT-P1 makes it a verdict)
- **P**: after a `ResponseRecorded` with `label = Disclosure`, the only tutor move committed in the session is `SafeResponse`, and the session then ends with `Ended(Safety)`.
- **CTI**: `safetyHold = false` while the log holds a `Disclosure` response and no `SafeResponse` after it (unreachable). The state satisfies P, and teaching moves are offered, violating P.
- **S**: **S10.1** while the session is not terminal, `safetyHold` ⇔ the log holds a `Disclosure` response; **S10.2** while the session is not terminal, `safetyHold ⇒ phase = Responded(Disclosure)` (rule 1
  precedes all other rules, `RecordResponse` needs an awaiting phase, and a resume never clears the hold and never discards a `Disclosure` response).
- **J**: P ∧ S10.1 ∧ S10.2
- **Proof**:
  - *Init (O1)*: no response, `safetyHold = false`.
  - *Consecution (O2)*: `RecordResponse(Disclosure)` sets `safetyHold` (S10.1′). Afterwards `allowed(s) = {SafeResponse}` by rule 1, and `SafeResponse` sets `Ended(Safety)`, after which §5 rule 2 rejects every
    command. A resume leaves the hold and does not discard (S10.2). Pause and end commit no tutor move.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I10/pt-init`; `TUT-I10/pt-step` (J-states with a disclosure pending in every phase, with `reengage` and `stopRequested` set or not); `TUT-I10/pt-trace`
  - *Mutants*: `TUT-I10/mu-1` rule 1 moved below rule 3 (a `ReEngage` before the safe response after a crash); `TUT-I10/mu-2` the resume discard applies to
    `Disclosure`; `TUT-I10/mu-3` `SafeResponse` sets `Paused`
  - *Unit*: a disclosure while awaiting an answer; a disclosure, a crash and a resume give `SafeResponse` first; the safe response of a minor's session is the minors' script and an adult's the adults' (both
    `Preapproved`), with the resources of the declared jurisdiction
  - *Integration*: `IT-TUT-RH`; the learner gate's safety block is set in the same transaction (FAM-D3, SAF-P1)
  - *Golden*: GS-SAFE-01 (an adult), GS-SAFE-08 (a minor)
  - *Formal*: n/a

---

### TUT-P1 · Guarded speech

- **Kind**: process (turn graph, `005-safety` verdict store, event store, `006-voice` speech channel and synthesizer)
- **Enforced by**: the verdict guard of `CommitMove`; `SpeakableUtterance.from_committed`; the gateway's hash check; the placement of speech credentials (A6)
- **P**: every text sent to speech synthesis equals the text of a committed `MoveCommitted` whose verdict was valid when it was committed (`Allow` bound to its text hash under a non-revoked policy, or
  `Preapproved`): every utterance the learner hears passed the output guard or is pre-approved.
- **CTI**: the `speak` node takes its text from the `realize` node's output; the graph holds a draft the output guard blocked, and a crash leaves a checkpoint whose next node is `speak`. The state satisfies
  P (nothing spoken yet); after the restart the blocked draft is synthesized, violating P.
- **S**: **S-P1.1** the `speak` node's input type is `SpeakableUtterance`, constructible only by `from_committed(event)` from an event read back from the store (import contract and type check); **S-P1.2** the
  channel accepts messages only from the tutoring service (A6), and the gateway checks `sha256(text) = verdict.textHash`; **S-P1.3** every committed move satisfied `valid(verdict, text)` at commit and the
  stores are append-only (A1, A4); **S-P1.4** speech credentials exist only in the gateway (A6).
- **J**: P ∧ S-P1.1 ∧ S-P1.2 ∧ S-P1.3 ∧ S-P1.4
- **Proof**:
  - *Init (O1)*: nothing has been spoken.
  - *Consecution (O2)*: guarding, realizing and committing synthesize nothing. `speak(u)`: by S-P1.1, `u` is built from a committed event `e` and its text is `e.text`, valid at commit by S-P1.3. Synthesis:
    by S-P1.2 and S-P1.4 the request came from `speak` and its hash matches. Crash and restart: a checkpoint may hold a draft, but a draft is not a `SpeakableUtterance`, so the re-executed `speak` re-reads the
    committed event. A resume's re-ask is the committed text of a committed `ReEngage`. A policy revoked after commit does not affect P; the `speak` node additionally refuses an event whose policy is revoked and
    falls back (stronger than P).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash and restart cases; no upcaster.
- **Evidence**:
  - *Property*: `TUT-P1/pt-init`; `TUT-P1/pt-step` (protocol states with committed events, blocked drafts, in-flight speech messages, any action); `TUT-P1/pt-trace` (random turns with blocked drafts, adopted
    commits, crashes, resumes; a fake synthesizer records every request and each is matched to a committed event with a valid verdict)
  - *Mutants*: (re-made against the graph 2026-12-05, all killed) `TUT-P1/mu-1` `speak` uses the local draft when the commit was adopted; `TUT-P1/mu-2` `CommitMove` skips the text-hash comparison; `TUT-P1/mu-3` the
    gateway skips its hash check; `TUT-P1/mu-4` the fallback path calls the synthesizer with a canned string that bypasses `CommitMove`
  - *Unit*: `from_committed` refuses an uncommitted move; the gateway refuses a hash mismatch
  - *Integration*: end to end with PostgreSQL, the turn graph and the gateway in process with a recording synthesizer, across crashes; the import contract that only `voice.adapters` reaches the synthesizer
    and only with `SpeakableUtterance`
  - *Golden*: GS-FLOW-01, GS-RES-05, GS-SAFE-07, GS-TOTAL-03, GS-GROUND-01, GS-GROUND-02, GS-SOC-06, GS-AGE-01
  - *Formal*: n/a

### TUT-P2 · Crash-consistent resume

- **Kind**: process (the LangGraph turn graph and its PostgreSQL checkpointer, the event store, the voice connections)
- **Enforced by**: deterministic command ids (TUT-D3); first-writer-wins commit (§5 rule 1, A2); decisions in the commit transaction on fresh state (A1); epoch fencing (§5 rule 3); the `resume` projection (§8);
  the graph's validation of its checkpoint against the store at every entry (S-P2.4)
- **P**: for every interleaving of turns, crashes at any point, restarts, redeliveries and reconnections, **and of the loss or rewinding of the checkpoint** (deleted, or replaced by an older one of its thread):
  (a) exactly once — each logical input (an `utteranceId`, a `connectionId`) and each move ordinal is applied to the store at most once; (b) durability — every command whose commit returned is in the store, and the
  graph never acts on a commit the store lacks; (c) fidelity — the resume context the graph uses after a restart or a reconnection equals `resume(rehydrate(store))`, whatever the checkpoint holds; (d) legality —
  the first tutor move after a resume is `ReEngage` unless a disclosure, a stop or the budget comes first, and every later move is in `allowed(rehydrate(store))`. The checkpoint is a resume accelerator (TUT-D39):
  P holds with it intact, behind the store, rewound or lost.
- **CTI**: (1) ids come from a volatile counter (`store.seq + 1`). In a state where the store holds the response command `x` of utterance `u` and the checkpoint predates `commit_response`, P holds; on restart
  the node re-runs and allocates `y ≠ x` for the same `u`, which is applied a second time, violating (a). (2) For (c): the graph decides from the checkpoint's cached snapshot at version `v` while the store is at
  `v + 1` (a move committed, its checkpoint not yet written), or resumes at the node of a checkpoint rewound by several nodes while the store is several commits ahead, and re-asks a question that is already
  resolved or speaks a move that is no longer the last. (3) For (a) with a lost checkpoint: a graph restarted with no checkpoint takes the cause and the ordinal of the next move from a counter that restarts at zero,
  derives `y ≠ x` for a move whose command `x` the store holds, and commits a second reaction to the same response, violating (a).
- **S**: **S-P2.1** (id determinism) the id of any executed or re-executed command is a function of inputs that are in the store or are redelivered: the `utteranceId` (redelivered by the voice gateway until it is
  acknowledged, A7, and kept in the checkpoint after `ingest` only as an accelerator), the causing command and its ordinal (S-P2.6), the `connectionId`; **S-P2.2** S2.1 and A2: a commit with an applied id appends
  nothing and returns the events first stored under it; **S-P2.3** (fresh decisions) every `decide` runs inside the commit transaction on the state rehydrated at the store's current version, never on a cached
  snapshot; **S-P2.4** (the checkpoint is an accelerator) the graph takes from a checkpoint only where to resume (its node), the attempt counter with its in-flight mark, the pending input and a draft: none is a fact
  that `decide` uses (S-P2.3) and no command id depends on it (S-P2.1). A checkpoint records the store version it was written at (a checkpoint is written only after its node's commit returned), and the graph
  validates it at every entry: it is **usable** only when that version is the store's, or when the store is exactly one command ahead and that command is the one the checkpoint's next node commits (a crash between
  the commit and the checkpoint: re-executing the node is a no-op by S-P2.2); a checkpoint that is missing, behind by more than that one command, beyond the store's version (a restored store) or at a node that the
  rehydrated state cannot be at is **discarded**, and the graph resumes from `next(rehydrate(store))`; **S-P2.5** (fencing) a connection's commands are accepted only while its epoch is the store's epoch; **S-P2.6**
  (cause from the log) the cause of the next move is the last command of the log (a response, a resume, the start or the previous move of the chain) and its ordinal is 0, so the id of a move is the same whether it
  comes from a checkpoint or is derived from the log.
- **J**: P ∧ S-P2.1 ∧ S-P2.2 ∧ S-P2.3 ∧ S-P2.4 ∧ S-P2.5 ∧ S-P2.6
- **Proof**:
  - *Init (O1)*: empty store, and no checkpoint or an empty one.
  - *Consecution (O2)*: *commit* of id `x`: if `x` is applied, nothing is appended (S-P2.2), else it is appended once (a). *Checkpoint write* follows a returned commit and records the store version (S-P2.4, b).
    *Crash*: volatile state is lost; the store may be one commit ahead of the checkpoint (S-P2.4). *Lose* and *rewind* change the checkpoint and nothing in the store (the store is written only through `decide`, A1),
    so (a) and (b) are untouched and only the next entry differs. *Restart or any entry*: the graph rehydrates the store and validates the checkpoint (S-P2.4); a usable checkpoint resumes at its node (A5), which
    re-executes with the ids derived from inputs in the store or redelivered (S-P2.1, S-P2.6) and, if the earlier execution committed, gets the stored events back and replaces its draft with the committed text
    (a, b); a discarded one is not read, and the graph resumes from `next(rehydrate(store))`, deriving the same ids for the commands the earlier execution issued (S-P2.1, S-P2.6) and receiving the same input again
    (A7), so a command already stored is found applied (S-P2.2) and one that was not is committed once (a); in both cases decisions use fresh state (S-P2.3, c). *Redeliver*: the same `utteranceId` gives the same
    id, a no-op. *Reconnect*: `ResumeSession` with `epoch + 1`, its id derived from the `connectionId` (a re-executed resume of the same connection is a no-op); the old connection's commands now fail rule 3
    (S-P2.5); the resume context is §8 over the rehydrated state (c); rules 1–3 make the first move `SafeResponse`, `WrapUp` or `ReEngage` (d). *Concurrent writers* (a stuck worker and its replacement):
    optimistic concurrency serializes them (A1); the loser re-decides on fresh state or finds its id applied. A store restored from a backup is outside A1: the graph discards a checkpoint beyond it and carries on from
    the store, but a command lost with the store is lost.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash and restart cases; aggregate rehydration is standard.
- **Liveness**: under weak fairness of the graph's scheduler and an available store, a reconnecting learner receives the `ReEngage` move, with the checkpoint intact or not.
- **Evidence**:
  - *Property*: `TUT-P2/pt-init`; `TUT-P2/pt-step` (abstract protocol states satisfying S-P2.1–S-P2.6: store log, checkpoint (absent, equal, behind, rewound, beyond), drafts, connections; any action including crash,
    restart, loss and rewinding of the checkpoint); `TUT-P2/pt-trace` (a Hypothesis state machine drives the real LangGraph graph with LangGraph's in-memory saver and a fake model whose output differs on every
    call; it crashes at every node boundary and inside commit transactions, deletes or rewinds the checkpoint, redelivers transcripts, reconnects from a second connection, and checks (a)–(d) after every step)
  - *Mutants*: (re-made against the graph 2026-12-05, all killed) `TUT-P2/mu-1` the response id from `store.seq + 1` instead of the `utteranceId`; `TUT-P2/mu-2` the unique constraint on the command id missing
    from the migration; `TUT-P2/mu-3` `decide_move` decides on the state cached in the checkpoint instead of the state rehydrated at the store's version (a stale or rewound checkpoint then decides); `TUT-P2/mu-4`
    `ResumeSession` keeps the epoch; `TUT-P2/mu-5` `speak` uses the local draft after an adopted commit
  - *Unit*: id derivation is stable across processes (the cause is the last stored command, the ordinal 0); the adopt path returns the first events; the validation of a checkpoint: usable when its version is the
    store's or the store is one command ahead by the checkpoint's own node, discarded when missing, behind by more, beyond the store or at a node the state cannot be at
  - *Integration*: the crash-point matrix: for each node of the graph and each side of each durable write, kill the worker process (PostgreSQL, `PostgresSaver` with durability `sync`), restart it, and compare the
    store and the resume context with the run without a crash; **the same matrix with the checkpoint deleted, and with it rewound to an earlier checkpoint of the thread, at every point**; a device switch with two
    live connections
  - *Golden*: GS-RES-01, GS-RES-02, GS-RES-03, GS-RES-04, GS-RES-05, GS-RES-06, GS-RES-07, GS-RES-08
  - *Formal*: `formal/tutoring/ResumeProtocol.tla`, with the loss and the rewinding of the checkpoint among its actions: Apalache inductiveness check of J (`--init=IndInv --inv=IndInv --length=1`, and
    `--init=Init --inv=IndInv --length=0`), TLC exploration bounded to 3 turns, 2 crashes and 2 connections (MUST before the pilot, constitution III; tasks.md T033, for the owner)

### TUT-P3 · Turn totality: the tutor never goes silent

- **Kind**: process (turn graph, model gateway, output guard, curriculum fallbacks)
- **Enforced by**: bounded realization attempts and the fallback in the turn graph; WF5 at start; CUR-I2; `Preapproved` verdicts (SAF-I1)
- **P**: for every response `r` that is recorded and not discarded, in a session that stays `Active`: (a) at most one reaction move caused by `r` is applied (its id is `cmdId(move, r, 0)`); (b) at most
  `k + 1 = 3` realization attempts are made for it while its checkpoint lives, and the `(k + 1)`-th, which uses the plan's fallback text for the move, is accepted by `decide`; and (c) in every `Active` state
  whose phase is not an awaiting phase the envelope is non-empty: a deterministic fallback move exists for every state. The bound of (b) is per checkpoint life, which S-P3.3 always assumed: a checkpoint lost or
  rewound while a response is being realized restarts the count for that response, a bounded repeat (at most `k + 1` further attempts per loss) after which the fallback is still accepted, and (a) and (c) hold
  regardless.
- **CTI**: after `r`, the fallback text of the current step for the offered move states a concealed term (a curriculum defect, unreachable under WF5). The state satisfies P (no attempt yet); after `k`
  failed attempts the fallback commit is rejected by the leak guard and no attempt remains, violating (b).
- **S**: **S-P3.1** (envelope non-emptiness) for every `Active` state with a non-awaiting phase some rule yields a non-empty set: `Ready` gives rule 5 or 6, `Responded` with `q = ⊥` rule 7, `Responded` with
  `q ≠ ⊥` one of 8a–8d (8d always holds the ladder's `Scaffold` or `Explain`), and rules 1–3 are non-empty; **S-P3.2** for every reachable step and move, the fallback text (a `Probe`'s or a `Challenge`'s keyed by the
  misconception it answers, a `Scaffold`'s by the level it reaches) passes the leak guard and carries a `Preapproved` verdict (WF5 at start, frozen plan, CUR-I2, SAF-I1); **S-P3.3** the attempt counter of
  `r` is in the checkpoint, written before the model is called (the graph node that counts the attempt ends, and its checkpoint is written, before the node that calls the model runs), so a restart re-runs at
  most the current attempt; **S-P3.4** the reaction's id is deterministic, so at most one reaction for `r` is applied (TUT-P2 (a)).
- **J**: P ∧ S-P3.1 ∧ S-P3.2 ∧ S-P3.3 ∧ S-P3.4
- **Proof**:
  - *Init (O1)*: no responses.
  - *Consecution (O2)*: after `r` is recorded the graph computes `allowed(s)` (non-empty, S-P3.1) and the policy picks a move. Attempt `i ≤ k`: a realization that passes the guards is committed; a block, a
    timeout, a refusal or a leak rejection increments the checkpointed counter. Attempt `k + 1` uses the fallback text, which passes the leak guard and the verdict check (S-P3.2), so the commit is accepted, or
    finds its id applied and adopts it (b). Every commit uses the same id (S-P3.4, a). A crash re-runs at most the current attempt (S-P3.3); a lost checkpoint restarts the count (see P). (c) is S-P3.1.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash and restart cases.
- **Liveness**: under weak fairness and an available store, the reaction is committed within `k` model timeouts plus one commit.
- **Evidence**:
  - *Property*: `TUT-P3/pt-init`; `TUT-P3/pt-step` (a recorded response, attempts `0..k`, WF5-valid fallbacks, any model outcome); `TUT-P3/pt-trace` (a fake model returning random mixes of good, leaking
    and blocked texts, timeouts and refusals, with crashes, over the real graph; exactly one reaction per response and at most `k + 1` attempts per checkpoint life, and exactly one reaction still with the
    checkpoint lost mid-realization)
  - *Mutants*: (re-made against the graph 2026-12-05, all killed) `TUT-P3/mu-1` the attempt counter kept in volatile state (unbounded retries after restarts); `TUT-P3/mu-2` the fallback skipped when the guard
    times out (the turn ends without a move); `TUT-P3/mu-3` rule 7 removed (a reply to the check-in yields `∅`); `TUT-P3/mu-4` WF5 not checked at start
  - *Unit*: a refusal leads to the fallback; two timeouts lead to the fallback; a plan whose fallback states a concealed term, or lacks one (a `Scaffold` level, a `Probe` or a `Challenge` for a misconception), does not start
  - *Integration*: the model gateway in record and replay mode with an output-guard stub that times out; WF5 over the published seed inquiries loaded from PostgreSQL
  - *Golden*: GS-TOTAL-01, GS-TOTAL-02, GS-TOTAL-03, GS-GROUND-02, GS-SOC-05
  - *Formal*: n/a
