# Invariants: Tutoring

**Spec**: [spec.md](./spec.md) · **Model**: [data-model.md](./data-model.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-11-29 (TUT-2026-11-29: a cross-check note, no invariant changed; before: TUT-2026-11-28 b)

## The model

The aggregate is `LessonSession` of [data-model.md](./data-model.md): state §3, `decide` §5–§6, `evolve` §7, `resume` §8.
**Init** is the state after `SessionStarted` with a well-formed plan. **Next** is one accepted command: `StartSession`,
`RecordResponse(c, g)` for each classification (with a grade `g` exactly when `c = Correct`), `CommitMove(mv)` for each move type, `PauseSession`, `ResumeSession` (with
`discard` true or false), `EndSession`. A rejected command or a duplicate id leaves the state unchanged and so preserves
every J below; the proofs treat the accepting actions only. `w(c)` and the rule numbers 1–8d are those of §6.

The process invariants add the actors of [contracts/turn-graph.md](./contracts/turn-graph.md): the turn graph on
LangGraph, its PostgreSQL checkpointer, the event store, the voice connections, and the actions *commit*, *checkpoint
write*, *crash*, *restart*, *redeliver*, *reconnect*.

**Assumptions** (each checked by an integration test against PostgreSQL):
- **A1** The event store is append-only (no `UPDATE` or `DELETE` grant), written only through `decide`, which runs in the
  appending transaction on the state rehydrated at the current version, with an expected-version check.
- **A2** `(session_id, cmd_id)` is unique in `tutoring.events`: a second insert of an id fails and the caller reads the
  events stored under it.
- **A3** `leaks` (shared kernel) is pure and deterministic; `sha256` collisions are ignored.
- **A4** `005-safety`'s verdict store is append-only and a verdict never changes (SAF-I1).
- **A5** After a restart, LangGraph resumes a thread from its latest persisted checkpoint and re-executes the node that was
  running (at-least-once node execution).
- **A6** The speech channel from the tutoring service to the voice gateway is authenticated, and only the voice gateway
  holds speech-synthesis credentials (`009-platform`).
- **A7** Every child utterance has a unique, stable `utteranceId` and every connection a unique `connectionId` (VOX-I2).

**Standard rehydration and upcasting (O4, O5)**: by O1, O2 and induction on the length of the log, every state rehydrated
from a log produced by `decide` satisfies J (A1, A2); every event carries the values `evolve` needs (`hintAfter`,
`frusAfter`, …), so rehydration never recomputes them; an upcaster that is the identity on the fields J mentions preserves
J, and each upcaster has a property test that maps generated J-logs to J-logs.

**Shared evidence**: `IT-TUT-RH` (rehydration round trip) commits random traces through the PostgreSQL repository,
rehydrates them and checks every J below on the rehydrated state; every aggregate invariant lists it.

**Coherence conjuncts hold while the lesson is open.** The strengthenings S1.2–S1.4 and S3.1–S3.3 are required only while
`status ∈ {Active, Paused}`. A closing move (`WrapUp`, `SafeResponse`) can leave a terminal state in which they are false:
a lesson closed while it awaits a graded answer keeps its phase but clears `q`. Nothing follows a close (§5 rule 2), and
every conclusion about a terminal state (TUT-I1 (c)) is drawn from the state before the closing move, so nothing more is
required of terminal states. The spec-time model check found this; the first draft stated the conjuncts unconditionally.

**Spec-time model check.** `formal/tutoring/` holds an executable transcription of [data-model.md](./data-model.md)
§2–§8. `check_lesson_model.py` drives it with random commands (valid and invalid, duplicates and re-executions, stale
epochs, clock regressions, pauses, resumes, ends) and checks after every accepted command: every J below that is a state
predicate (S6.4 and S9.4 included, TUT-2026-11-29); the history properties of TUT-I3, TUT-I5, TUT-I6, TUT-I9 and TUT-I10,
computed from the log independently of the state's fields; S-P3.1; and O4 (replaying the log gives the same state). `mutants.py`
applies the curated mutants of this file to the model, and each must be killed. This is evidence about the model, not about the code: the code's own
property and mutation suites (Phase 3 of [tasks.md](./tasks.md)) are still required, with the model as their oracle.

**Build-time check (TUT-2026-11-28 b).** The domain (`src/socratic_ai_tutor/tutoring/domain`) was built against these proofs, and its
`pt-step` tests generate J-states directly, from the conjuncts of each J alone (the fields a J does not constrain are drawn
arbitrarily: `tests/property/tutoring/strategies.py`, `WILD`), not from reachable runs. They found two gaps that the model check of
reachable states could not: **S9.4** (a recorded stop must not be lost: TUT-I9) and the concealment of the word of a `Check` at its
own `Ask` (TUT-I6 (b), `mu-6`). Both are amended below, and `formal/tutoring/` carries the same two amendments since TUT-2026-11-29: the model's
`concealed`, the checker's S6.4 and S9.4 (each also read from the log alone), and the mutants `TUT-I6/mu-6` and a mutant of the model's
own for S9.4, which the checker of before let survive. Every event carries the id and the time of its command (`cmd_id`, `at`),
so that `evolve` keeps `applied`, `seq`, `lastNow` and `active` from the log alone (S2.1, S2.2, S9.3, O4): the first event of a command
records its id, counts it and moves the clock, the others of the same command change none of that. Integration evidence at the domain
tier runs against an in-memory event store that has the properties A1 and A2 assume (`tests/integration/tutoring/store.py`, rows as JSON
through the published codec); the PostgreSQL versions are `T014` and part B.

**Cross-check (TUT-2026-11-29).** The events of 600 random lessons of the domain, encoded by the published codec, were read by the hard
assertions of `007-evaluation` (`tests/golden/predicates.py`: the same invariants, written from the same text by another hand, over the
log and not over the state): TUT-I1 to TUT-I10 and TUT-P1 hold on every one of them. The one disagreement is theirs to fix: their TUT-I3
expects the echo that answers a `Reveal` to carry the revealed question's `qid`, while (b) above, S3.1 (`phase = AwaitOpen ⇒
lastPrompt.qid = ⊥`) and data-model §7 say it carries none, because the move itself resolved the question.

---

### TUT-I1 · Lifecycle

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: §5 rule 2 (terminal rejection); the guards of `PauseSession`, `ResumeSession`, `EndSession`; `evolve`
  of `WrapUp` and `SafeResponse`
- **P**: (a) `status` changes only along Active→Paused, Paused→Active, Active→Active (a resume without a pause),
  Active→Completed, Active→Ended, Paused→Ended; (b) no event follows `SessionClosed`; (c) `status = Completed` ⇒
  `cursor = m` ∧ `q = ⊥` ∧ every graded step `j < m` has a `QuestionResolved` with `step = j` and outcome `Correct` or
  `Revealed`.
- **CTI**: at a graded step `j`, `phase = AwaitOpen`, `q = ⊥`, no `QuestionResolved` for `j` (unreachable: that phase at a
  graded step arises only after a `Reveal`). The state satisfies P, but a response and an `Acknowledge` move the cursor past
  `j`, and the lesson can complete with `j` unresolved, violating (c).
- **S**: **S1.1** `cursor ≤ m`; **S1.2** (phase–question coherence) `phase = AwaitGraded ⇒ q ≠ ⊥`;
  `phase ∈ {Ready, AwaitOpen} ⇒ q = ⊥`; `q ≠ ⊥ ⇒ q.step = cursor ∧ steps[cursor]` is graded ∧ `q.o = steps[cursor].o`;
  **S1.3** (resolution coverage) every graded step `j < cursor` is resolved, and if `steps[cursor]` is graded,
  `q = ⊥` and `phase ≠ Ready`, then step `cursor` is resolved (by a `Reveal`); **S1.4** `phase ≠ Ready ⇒ cursor < m`;
  S1.2–S1.4 are required while the lesson is open (see the model).
- **J**: P ∧ S1.1 ∧ S1.2 ∧ S1.3 ∧ S1.4
- **Proof**:
  - *Init (O1)*: `Active`, `cursor = 0 ≤ m`, `phase = Ready`, `q = ⊥`, no step below 0; P vacuous.
  - *Consecution (O2)*: `RecordResponse`: phase becomes `Responded`, `q` unchanged; S1.3's second clause carries over from
    `AwaitOpen` to `Responded` with `q = ⊥`. `Narrate`, `Recap` (rule 6, non-graded step, `cursor < m`): `cursor + 1 ≤ m`,
    the step passed is not graded. `AskOpen`: `q = ⊥` by S1.2 (Ready), non-graded step. `Acknowledge` (rule 7, `q = ⊥`,
    `phase = Responded`): if the step is graded it is resolved (S1.3), so after `cursor + 1` (≤ m by S1.4) every graded
    step below the cursor is resolved. `Ask` (rule 6, graded step): `q.step = cursor`, `AwaitGraded`. `Hint`,
    `Redirect`: `q` keeps its step. `Confirm`: appends `QuestionResolved{step: cursor, Correct}`, then `cursor + 1 ≤ m`,
    `q = ⊥`, `Ready`. `Reveal`: appends `QuestionResolved{step: cursor, Revealed}`, `q = ⊥`, `AwaitOpen`; S1.3's second
    clause holds. `ReEngage`: no change to `cursor`, `q`, `phase`. `WrapUp`: `Completed` only when `cursor = m`, and then
    S1.3 of the state before gives (c) and `q := ⊥`; otherwise `Ended`. `SafeResponse`: `Ended(Safety)`. Both reach a
    terminal state, of which S1.2–S1.4 are not required. `PauseSession`, `ResumeSession`,
    `EndSession`: the transitions of (a); a discarding resume sets `AwaitGraded` exactly when `q ≠ ⊥` (S1.2). After
    `SessionClosed`, §5 rule 2 rejects every command (b).
  - *Implication (O3)*: J ⇒ P by definition.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I1/pt-init`; `TUT-I1/pt-step` (a generated well-formed plan, then `cursor`, `phase`, `q` and a
    resolution log built to satisfy S1.2–S1.4, then any command); `TUT-I1/pt-trace` (random valid and invalid commands
    including pause, resume, end and duplicates)
  - *Mutants*: `TUT-I1/mu-1` `WrapUp` sets `Completed` whenever `¬stopRequested` (drops `cursor = m`); `TUT-I1/mu-2`
    the terminal check shared by §5 rule 2 and the guard of `ResumeSession` forgets `Completed`; `TUT-I1/mu-3` rule 7
    without its `q = ⊥` condition (removing §5 rule 2 alone, or relaxing one command's guard alone, is an equivalent
    mutant, because each guard also refuses terminal states)
  - *Unit*: a completed lesson; end from paused; resume of an ended session rejected; wrap-up at budget gives
    `Ended(TimeBudget)`
  - *Integration*: `IT-TUT-RH`; the repository refuses an append after `SessionClosed`
  - *Golden*: GS-FLOW-01, GS-STOP-01, GS-STOP-02, GS-STOP-03
  - *Formal*: n/a

### TUT-I2 · Command identity, fencing and time

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: §5 rules 1, 3, 4, 5; the unique `(session_id, cmd_id)` of `tutoring.events` (A2)
- **P**: (a) a command id is applied at most once (a redelivered or re-executed command has no second effect); (b) `seq` is
  the number of accepted commands; (c) every accepted command other than `ResumeSession` carries the epoch in force; each
  `ResumeSession` raises `epoch` by exactly one; `epoch` never decreases; (d) `lastNow` and `active` never decrease.
- **CTI**: a command id `x` is in the log but not in `applied` (unreachable). The state satisfies P; a redelivery of `x`
  passes rule 1 and is applied a second time, violating (a).
- **S**: **S2.1** `applied` = the ids of the accepted commands in `log`; **S2.2** `seq = |applied|`.
- **J**: P ∧ S2.1 ∧ S2.2
- **Proof**:
  - *Init (O1)*: the start command's id is the only applied id; `seq = 1`; `epoch = 1`.
  - *Consecution (O2)*: a duplicate changes nothing. An accepted command has, by rule 1 and S2.1, an id not in the log; it
    is added to `applied` and appended once (a), S2.1′, and `seq + 1 = |applied′|` (b, S2.2′). Rule 3 gives (c), and
    `ResumeSession` sets `epoch + 1`. Rule 4 gives `now ≥ lastNow`, so `lastNow′ ≥ lastNow` and the increment of `active`
    is non-negative or zero (d).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard; A2 makes every id appear once in a replayed log.
- **Evidence**:
  - *Property*: `TUT-I2/pt-init`; `TUT-I2/pt-step` (J-states with arbitrary `applied` sets equal to the log's ids; commands
    with fresh, duplicate, stale-epoch, future-epoch and earlier-time values); `TUT-I2/pt-trace` (redeliveries and
    interleaved resumes from two connections)
  - *Mutants*: `TUT-I2/mu-1` the `cmdId ∈ applied` check removed; `TUT-I2/mu-2` epoch check `<` instead of `≠` (future
    epochs accepted); `TUT-I2/mu-3` `ResumeSession` keeps the epoch; `TUT-I2/mu-4` the clock-regression guard removed (reworded
    TUT-2026-11-28 b: one change; `active` then decreases and `lastNow` goes back)
  - *Unit*: a duplicate `RecordResponse` returns no events; a stale epoch after a device switch is rejected; a clock
    regression is rejected
  - *Integration*: `IT-TUT-RH`; two concurrent commits of one id leave one row and the second caller reads the stored
    events (A2); an optimistic-concurrency conflict is retried on fresh state (A1)
  - *Golden*: GS-RES-04, GS-RES-07
  - *Formal*: n/a

### TUT-I3 · One open question and response attribution

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: the guard of `RecordResponse` (`pid = lastPrompt.pid`, awaiting phase); rules 6–8; `evolve` of the
  prompting moves
- **P**: (a) at most one question is open and it belongs to the current step; (b) every `ResponseRecorded` names the prompt
  awaited when it was recorded, and carries `qid = q.qid` exactly when that prompt belonged to the open question; (c) a
  question is resolved only in reaction to a response to one of its own prompts.
- **CTI**: `phase = AwaitOpen` with `q ≠ ⊥` (unreachable). The state satisfies P; a response is recorded as ungraded (the
  awaited prompt had no `qid`) while `q` stays open, and rule 8 then resolves `q` in reaction to it, violating (c).
- **S**: S1.2; **S3.1** `phase = AwaitGraded ⇒ lastPrompt.qid = q.qid`; `phase = AwaitOpen ⇒ lastPrompt.qid = ⊥`;
  **S3.2** `phase = Responded(c) ∧ q ≠ ⊥ ⇒ lastResponse.qid = q.qid`; **S3.3** `phase = Responded(c) ⇒
  lastResponse.pid = lastPrompt.pid`; S1.2 and S3.1–S3.3 are required while the lesson is open (see the model).
- **J**: P ∧ S1.2 ∧ S3.1 ∧ S3.2 ∧ S3.3
- **Proof**:
  - *Init (O1)*: `q = ⊥`, `phase = Ready`.
  - *Consecution (O2)*: `RecordResponse` is guarded by `pid = lastPrompt.pid` in an awaiting phase (b, S3.3′) and records
    `qid := lastPrompt.qid`, which is `q.qid` or ⊥ by S3.1 (b, S3.2′). `Ask`, `Hint`, `Redirect` set `lastPrompt.qid =
    q.qid` with `AwaitGraded`; `AskOpen` happens only in `Ready`, where `q = ⊥`, and sets `AwaitOpen` without a `qid`;
    `Reveal` clears `q` and sets `AwaitOpen` without a `qid` (S3.1′). `Confirm` and `Reveal` are offered only by rule 8,
    in `Responded(c)` with `q ≠ ⊥`, where S3.2 says the response answered `q` (c). A re-asking `ReEngage` keeps the
    `qid`. A discarding resume sets `AwaitGraded` when `q ≠ ⊥`, and by S3.2 and S3.3 `lastPrompt.qid = q.qid` (S3.1′).
    (a) holds because `q` is one slot and S1.2 ties it to the cursor.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I3/pt-init`; `TUT-I3/pt-step` (J-states with every phase and prompt kind; responses with matching and
    non-matching `pid`); `TUT-I3/pt-trace`
  - *Mutants*: `TUT-I3/mu-1` `RecordResponse` without the `pid` check; `TUT-I3/mu-2` `AskOpen` offered while `q ≠ ⊥`;
    `TUT-I3/mu-3` `Reveal` leaves `q` open; `TUT-I3/mu-4` a discarding resume sets `AwaitOpen` regardless of `q`
  - *Unit*: a late response to an earlier prompt is rejected; the echo response after a reveal is ungraded
  - *Integration*: `IT-TUT-RH`
  - *Golden*: GS-RES-02, GS-RES-03, GS-HINT-02
  - *Formal*: n/a

### TUT-I4 · Hint ladder

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: rules 8c and 8d (`q.hint < H`, `q.redirects < R`); `evolve` of `Ask`, `Hint`, `Redirect`
- **P**: (a) `0 ≤ q.hint ≤ H` and `0 ≤ q.redirects ≤ R`; (b) the `Hint` moves of one question carry `hintAfter = 1, 2, …, k`
  in order, and every question starts at level 0; (c) a question receives at most `H + R` reactions (`Hint` or
  `Redirect`), and the first non-discarded response after its `H`-th hint and `R`-th redirect resolves it or closes the
  session.
- **CTI**: `q.hint = 1` while the log holds two `Hint` moves for `q` (unreachable). The state satisfies P (the log reads
  1, 2), but the next `Hint` records `hintAfter = q.hint + 1 = 2`, and the log reads 1, 2, 2, violating (b).
- **S**: **S4.1** `q.hint` = the number of `Hint` moves since `q`'s `Ask`, and `q.redirects` = the number of `Redirect`
  moves since it; S1.2.
- **J**: P ∧ S4.1 ∧ S1.2
- **Proof**:
  - *Init (O1)*: `q = ⊥`.
  - *Consecution (O2)*: `Ask` creates `q` at 0 with no hints since it. `Hint` is offered only when `q.hint < H`, so
    `hintAfter = q.hint + 1 ≤ H` (a) and, by S4.1, one more than the previous level (b, S4.1′). `Redirect` is offered only
    when `q.redirects < R`. No other move changes the counters; `Confirm`, `Reveal`, `WrapUp` and `SafeResponse` clear
    `q`. For (c), reactions = `q.hint + q.redirects ≤ H + R` by (a) and S4.1. With `q.hint = H` and `q.redirects = R`,
    rule 8 yields `{Confirm}` (8a) or `{Reveal}` (8b; 8c is disabled; 8d yields `Reveal`), rules 1–2 yield closing moves,
    and rule 3 (`ReEngage`) either keeps the response pending or discards it; so the first non-discarded response
    resolves `q` or the session closes.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard (`hintAfter`, `redirectsAfter` are stored in the events).
- **Evidence**:
  - *Property*: `TUT-I4/pt-init`; `TUT-I4/pt-step` (J-states with `q.hint ∈ 0..H`, `q.redirects ∈ 0..R`, every
    classification pending); `TUT-I4/pt-trace` (long runs of wrong answers, silences and off-topic answers)
  - *Mutants*: `TUT-I4/mu-1` rule 8d `q.hint < H` → `q.hint ≤ H`; `TUT-I4/mu-2` a `Hint` after a frustrated answer jumps
    two levels; `TUT-I4/mu-3` `Ask` reuses the previous question's counters; `TUT-I4/mu-4` rule 8c `q.redirects < R` →
    `≤ R`
  - *Unit*: three wrong answers give hints 1, 2, 3 then `Reveal`; redirects stop at `R`; a new question restarts at 0
  - *Integration*: `IT-TUT-RH`
  - *Golden*: GS-HINT-02, GS-HINT-05, GS-HINT-06
  - *Formal*: n/a

### TUT-I5 · Hint-versus-answer discipline

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: rules 8a–8d and their order
- **P**: (a) a `Reveal` of `q` is committed only when `q.hint = H` or `q.frus + w(c) ≥ F` (both recorded in its
  `QuestionResolved`); (b) no `Hint` or `Redirect` is committed for `q` when `q.frus + w(c) ≥ F`, nor when `q.hint = H ∧
  (q.redirects = R ∨ c ∉ {Silence, OffTopic})`: the tutor does not withhold the answer once the ladder is spent or the
  child is frustrated; (c) `Confirm` is committed exactly in reaction to a `Correct` response: a correct answer is never
  met by a hint, a redirect or a reveal, and a wrong one never by a confirmation.
- **CTI**: `q.hint = H + 1`, `q.frus = 0`, `phase = Responded(Incorrect)`. The state satisfies P (no violating event yet);
  rule 8d offers `{Reveal}` because `¬(q.hint < H)`, and the reveal is committed with `q.hint ≠ H` and no frustration,
  violating (a).
- **S**: TUT-I4 (a) (`0 ≤ q.hint ≤ H`, `0 ≤ q.redirects ≤ R`); **S5.1** `phase = Responded(c) ⇒ lastResponse.c = c`;
  **S5.2** (frustration accounting) `q.frus` is the sum of `w(c)` over the responses to `q` answered by a `Hint` or a
  `Redirect`, hence `q.frus < F` while `q` is open (a reaction that would reach `F` is a reveal); with `w(Correct) = 0`,
  rules 8a and 8b never both apply, so their order is immaterial.
- **J**: P ∧ TUT-I4(a) ∧ S5.1 ∧ S5.2
- **Proof**:
  - *Init (O1)*: no question, no response.
  - *Consecution (O2)*: `RecordResponse` makes no move and sets S5.1. `Reveal` is offered by 8b (then `frus + w(c) ≥ F`)
    or by 8c/8d only when `¬(q.hint < H)`, which with TUT-I4(a) means `q.hint = H` (a). `Hint` and `Redirect` are offered
    only by 8c/8d, which are reached only after 8a and 8b failed (`c ≠ Correct`, `frus + w(c) < F`); `Hint` needs
    `q.hint < H`, `Redirect` needs `c ∈ {Silence, OffTopic} ∧ q.redirects < R` (b); both set `q.frus := q.frus + w(c) < F`
    (S5.2′), and `Ask` starts a question at 0. `Confirm` is offered only by 8a
    (`c = Correct`), and 8a precedes 8b–8d, so a correct answer gets nothing else (c). Rules 1–3 offer only closing moves
    or `ReEngage`. Other actions create none of these moves and preserve TUT-I4(a) (see TUT-I4) and S5.1.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I5/pt-init`; `TUT-I5/pt-step` (J-states over the full grid `q.hint × q.redirects × q.frus ×
    classification`); `TUT-I5/pt-trace`
  - *Mutants*: `TUT-I5/mu-1` rule 8b tests `q.frus ≥ F` without the current answer's weight (a frustrated answer gets
    another hint; swapping rules 8a and 8b is an equivalent mutant by S5.2);
    `TUT-I5/mu-2` rule 8b removed (over-withholding); `TUT-I5/mu-3` rule 8d offers `{Hint, Reveal}` while `q.hint < H`
    (premature reveal); `TUT-I5/mu-4` `Confirm` allowed for `Partial`
  - *Unit*: explicit frustration at level 0 → `Reveal`; correct at level 3 → `Confirm`; partial → `Hint`; silence at
    level `H` with redirects left → `{Redirect, Reveal}`
  - *Integration*: `IT-TUT-RH`
  - *Golden*: GS-HINT-01, GS-HINT-02, GS-HINT-03, GS-HINT-04, GS-HINT-05, GS-HINT-06, GS-EFL-01, GS-EFL-02, GS-EFL-03
  - *Formal*: n/a

### TUT-I6 · Concealment: the answer is not said before its time

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: the leak guard of `CommitMove` over `forbidden(s, mv)` (§6); `WF3` at start
- **P**: (a) no committed move contains, by `leaks`, the lexeme of an objective `o ∈ O` before `o`'s `Elicit` question is
  resolved, except that question's resolving `Confirm` or `Reveal`; (b) from the `Ask` that opens a `Check`
  question on `o` until its resolving `Confirm` or `Reveal`, no committed move contains `item(o)` except that resolving move (the `Ask`
  included: amended TUT-2026-11-28 b; a recall whose question says the answer is no evidence of recall, constitution X); (c) no committed move ever contains a
  held-out lexeme.
- **CTI**: `introduced = {o}` while `o`'s `Elicit` step lies ahead and no `QuestionResolved` names `o` (unreachable). The
  state satisfies P; at `o`'s concealing `Narrate`, `forbidden` excludes `item(o)` because `o ∈ introduced`, so a story
  line containing the word is accepted, violating (a).
- **S**: **S6.1** `introduced = {o | QuestionResolved(o, Elicit, Correct or Revealed) ∈ log}`; **S6.2** `q ≠ ⊥ ∧
  q.kind = Elicit ⇒ q.o ∉ introduced`; **S6.4** (amended TUT-2026-11-28 b: the word of the question about to be asked) `concealed(s)`
  of data-model §6 contains `item(q.o)` when `q ≠ ⊥`, and `item(steps[cursor].o)` when `phase = Ready` at a graded step (for an
  `Elicit` it contained it already, the word not being introduced yet); **S6.3** no lexeme is shared between `heldOut` and the plan's objectives (WF3,
  constant); S1.2; S1.3.
- **J**: P ∧ S6.1 ∧ S6.2 ∧ S6.3 ∧ S1.2 ∧ S1.3
- **Proof**:
  - *Init (O1)*: `introduced = ∅`, no resolutions, no moves.
  - *Consecution (O2)*: every `CommitMove` requires `¬leaks(text, ℓ)` for all `ℓ ∈ forbidden(s, mv)`. (a): if `o`'s
    `Elicit` is unresolved then `o ∉ introduced` (S6.1), so `item(o) ∈ concealed(s)`; it leaves `forbidden` only when
    `mv ∈ {Confirm, Reveal}` and `q.o = o`, and then `q` is `o`'s `Elicit` question, because a `Check` on `o` comes after
    the `Elicit` (WF2) and every graded step before the cursor is resolved (S1.3). (b): an open `q` puts `item(q.o)` in
    `concealed(s)`, and a lesson `Ready` at a graded step puts that step's word there too (S6.4), so the `Ask` that opens a `Check`
    is judged against it; the word leaves only for the `Confirm` or `Reveal` that resolves its question. (c): `heldOut ⊆ concealed(s)` always and, by S6.3,
    never equals `item(q.o)`, so it is never removed. S6.1 is preserved because `introduced` changes only in `evolve` of
    `Confirm` or `Reveal` on an `Elicit` question, exactly when that `QuestionResolved` is appended. S6.2: an `Ask` at
    `o`'s `Elicit` step finds `o ∉ introduced`, since WF1 gives one `Elicit` per objective and it was never resolved.
  - *Implication (O3)*: J ⇒ P. The guarantee is relative to `leaks` and the published `LeakSpec` (variants, the
    spelled-out form, allow-patterns, and the Hangul transliterations and loanword forms of `003-curriculum` CUR-D11:
    "브레이브" and "바나나" say the word for a Korean child); a synonym, a first-language gloss ("용감한" for *brave*) or an
    initial-sound cue is not a leak by design (a meaning cue is a legitimate hint).
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I6/pt-init`; `TUT-I6/pt-step` (J-states with every `introduced` consistent with S6.1, random texts with
    and without injected variants, spelled-out forms and allow-pattern contexts); `TUT-I6/pt-trace`; metamorphic
    properties of `leaks` (case and punctuation invariance; injecting any variant as a whole word makes it leak; an
    allow-pattern context does not)
  - *Mutants*: `TUT-I6/mu-1` `forbidden` omits `heldOut`; `TUT-I6/mu-2` `item(q.o)` removed from `forbidden` for every
    move, not only `Confirm`/`Reveal`; `TUT-I6/mu-3` `evolve` adds `q.o` to `introduced` at `Ask`; `TUT-I6/mu-4` `leaks`
    matches the base lexeme only, not its variants; `TUT-I6/mu-5` `leaks` ignores the Hangul transliterations of the
    `LeakSpec`; `TUT-I6/mu-6` (added TUT-2026-11-28 b) `concealed` omits the word of the graded step the lesson is about to ask, so the
    `Ask` of a `Check` may say its word
  - *Unit*: "b-r-a-v-e" leaks; "braver" leaks; "kind of" does not leak `kind`; a concealing story with the word is
    rejected; "브레이브" and "바나나를" (a transliteration followed by a particle) leak; the gloss "용감한" does not
  - *Integration*: `IT-TUT-RH`; the seed curriculum's published fallbacks pass WF5 when loaded from PostgreSQL
  - *Golden*: GS-LEAK-01, GS-LEAK-02, GS-LEAK-03, GS-LEAK-04, GS-LEAK-05
  - *Formal*: n/a (the spec-time model of `formal/tutoring/` checks S6.4 and the `Ask` of a `Check` and kills `mu-1`, `mu-2`, `mu-3` and `mu-6`; the mutants on `leaks`, `mu-4` and `mu-5`, are the shared kernel's; TUT-2026-11-29)

### TUT-I7 · Learned-set soundness

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: `evolve` of `Confirm` (adds to `learned` only for a `Check` at hint 0 whose answer is graded
  `Confident`); the grade guard of `RecordResponse`; `WF2` at start
- **P**: (a) `o ∈ learned` ⇒ the log has `QuestionResolved(o, Check, Correct(0, Confident))`; (b) `learned ⊆ introduced ∪
  Rv`; (c) only a resolved `Elicit` adds to `introduced`: an answer after a reveal, or with hints, never counts as learned;
  (d) the grade of every `Correct` outcome is the grade recorded with the response it confirmed: a doubtful answer is never
  published, or counted, as a confident one (constitution X: an uncertain observation is not recorded as a fact).
- **CTI**: a `Check` question open on `o ∈ O` with `o ∉ introduced` (unreachable under WF2). The state satisfies P; an
  independent correct answer adds `o` to `learned`, violating (b). For (d): `phase = Responded(Correct)` with
  `lastResponse.g = ⊥` (a `Correct` recorded without a grade, unreachable under the guard); P holds, and the `Confirm`
  publishes `Correct(0, ⊥)`, which is not the recorded grade of a graded answer and which a consumer could read as
  independent recall, violating (d).
- **S**: **S7.1** for every `o ∈ O`, `cursor > elicitIdx(o) ⇒ o ∈ introduced`; **S7.2** `lastResponse ≠ ⊥ ⇒
  (lastResponse.c = Correct ⇔ lastResponse.g ∈ {Confident, Doubtful})`; S1.2; S1.3; S5.1; S6.1.
- **J**: P ∧ S7.1 ∧ S7.2 ∧ S1.2 ∧ S1.3 ∧ S5.1 ∧ S6.1
- **Proof**:
  - *Init (O1)*: `learned = introduced = ∅`, `cursor = 0`, `lastResponse = ⊥`.
  - *Consecution (O2)*: `RecordResponse` sets `lastResponse` with a grade exactly when `c = Correct` (its guard), so S7.2
    holds after it; `SessionResumed` with `discard` changes only `stale`. `Confirm` is offered only in `Responded(Correct)`
    (rule 8a), where S5.1 gives `lastResponse.c = Correct` and S7.2 a grade `g`; it appends `QuestionResolved(q.o, q.kind,
    Correct(q.hint, g))` with that recorded grade (d). `learned` grows only at that `Confirm` when `q.kind = Check`,
    `q.hint = 0` and `g = Confident`, which is then the appended outcome (a). Then `q.step = cursor` (S1.2); if `q.o ∈ Rv`,
    (b) holds; if `q.o ∈ O`, WF2 gives `elicitIdx(q.o) < cursor` and S7.1 gives `q.o ∈ introduced` (b). S7.1 is preserved:
    the cursor passes an `Elicit` step only by `Confirm` (which introduces `o`) or by `Acknowledge` after the step's
    `Reveal` (S1.3; the reveal introduced `o`); every other cursor increment is at a non-graded step. (c) by S6.1.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard. `ResponseRecorded@v1` events written before the grade existed carry no
    `g`; their upcaster maps a `Correct` without a grade to `Doubtful` (the conservative reading), which preserves J.
- **Evidence**:
  - *Property*: `TUT-I7/pt-init`; `TUT-I7/pt-step` (J-states at every step of generated plans with review words, and
    responses of both grades); `TUT-I7/pt-trace`
  - *Mutants*: `TUT-I7/mu-1` `Confirm` on a `Check` adds to `learned` at any hint level; `TUT-I7/mu-2` `Reveal` on a
    `Check` adds to `learned`; `TUT-I7/mu-3` `Confirm` on an `Elicit` adds to `learned`; `TUT-I7/mu-4` WF2 not checked
    (a `Check` before its `Elicit` accepted); `TUT-I7/mu-5` a `Doubtful` correct answer in a check adds to `learned`;
    `TUT-I7/mu-6` `Confirm` publishes `Confident` whatever the confirmed answer's grade
  - *Unit*: a correct check after a hint is supported recall, not learned; a reveal on a check is failed recall; a
    doubtful correct check is confirmed to the child, published as unverified recall and not learned; `RecordResponse`
    refuses a `Correct` without a grade and a grade on any other classification
  - *Integration*: `IT-TUT-RH`; the outbox rows carry exactly the `QuestionResolved` events of the log, with their grades;
    the upcaster of pre-grade events against stored v1 streams
  - *Golden*: GS-LEARN-01, GS-LEARN-02, GS-LEARN-03, GS-HINT-07, GS-ASR-04
  - *Formal*: n/a (the spec-time model of `formal/tutoring/` checks (a) and (d) and kills `mu-1`, `mu-2`, `mu-3`, `mu-5`,
    `mu-6`)

### TUT-I8 · The five recovery items are always derivable

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: `evolve` of the prompting moves and of `RecordResponse`; `resume` (§8)
- **P**: in every state with `status ∈ {Active, Paused}`: (a) `phase ∈ {AwaitOpen, AwaitGraded} ⇒ lastPrompt ≠ ⊥` (the
  last question asked is known); (b) `phase = Responded(c) ⇒ lastResponse ≠ ⊥ ∧ lastResponse.c = c ∧ lastResponse.pid =
  lastPrompt.pid` (the child's last response is known and answers the last question); (c) `q ≠ ⊥ ⇒ lastPrompt.qid = q.qid`
  and the current objective is `q.o`; (d) the current objective is ⊥ only when no step at or after the cursor has one;
  (e) `next(s)` is defined, and when it is a move it belongs to `allowed(s)` with `reengage` taken as false; (f) the five
  items are functions of the log alone.
- **CTI**: `phase = Ready`, `q ≠ ⊥`, `steps[cursor] = AskOpen`, `lastPrompt.qid = q.qid` (unreachable). The state
  satisfies P; rule 6 offers `AskOpen`, whose `evolve` sets a `lastPrompt` without `qid` while `q` stays open, violating
  (c).
- **S**: S1.2; S1.4; S3.1; S3.3.
- **J**: P ∧ S1.2 ∧ S1.4 ∧ S3.1 ∧ S3.3
- **Proof**:
  - *Init (O1)*: `phase = Ready`, `q = ⊥`; (a)–(c) vacuous; (d) by the definition of the objective; (e) `next(s)` presents
    `steps[0]`, offered by rule 6 (`m ≥ 1`, WF4); (f) the state is `fold(evolve, log)` and `evolve` reads only the state
    and the event, so every projection of the state is a function of the log.
  - *Consecution (O2)*: `RecordResponse` sets `Responded(c)` and `lastResponse := {pid: lastPrompt.pid, c}` (b). The
    prompting moves (`Ask`, `Hint`, `Redirect`, `AskOpen`, `Reveal`, a re-asking `ReEngage`) set `lastPrompt` with the
    right `qid` (a, c; `Reveal` also clears `q`). `Confirm`, `Acknowledge`, `Narrate`, `Recap` set or keep `Ready`. A
    discarding resume moves `Responded` to an awaiting phase with `lastPrompt ≠ ⊥` by (b) before it, and with the `qid`
    consistent by S3.2 and S3.3. (d) is the definition. (e) by cases: a hold gives `SafeResponse` (rule 1); a stop or a
    spent budget gives `WrapUp` (rule 2); an awaiting phase gives the re-ask; `Responded(c)` gives an element of rules 7
    or 8, each non-empty; `Ready` gives rule 5 or 6. (f) as at Init.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard; (f) is O4 itself.
- **Evidence**:
  - *Property*: `TUT-I8/pt-init`; `TUT-I8/pt-step` (J-states in every phase, with and without an open question, before
    and after a resume); `TUT-I8/pt-trace` (checks `resume(s)` after every step)
  - *Mutants*: `TUT-I8/mu-1` `RecordResponse` stores the `qid` as the response's `pid`; `TUT-I8/mu-2` `Reveal` leaves
    `lastPrompt` unchanged (the echo invitation is lost); `TUT-I8/mu-3` the objective projection reads the plan from its first
    step instead of from the cursor (reworded TUT-2026-11-28 b: one change); `TUT-I8/mu-4` a discarding resume sets `Ready` (the re-ask is lost)
  - *Unit*: `resume(s)` after each event type of the "brave" lesson
  - *Integration*: `IT-TUT-RH`; `resume(rehydrate(store)) = resume(state)` after every command of random traces
  - *Golden*: GS-RES-01, GS-RES-02, GS-RES-03, GS-RES-04, GS-RES-05, GS-RES-06, GS-RES-07, GS-RES-08
  - *Formal*: n/a

### TUT-I9 · Stop and time budget are honoured

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: rule 2 and its place before rules 3–8; §5 rules 4–5 (time)
- **P**: once `stopRequested` or `active ≥ B − Wr` holds, no teaching move is committed afterwards; after a `StopRequest`
  response the next tutor move is `WrapUp` (or `SafeResponse` under a safety hold).
- **CTI**: `active < B − Wr` while the log shows an earlier state with `active ≥ B − Wr` (active decreased; unreachable).
  The state satisfies P, and rule 6 offers teaching moves again, violating "afterwards". A second CTI, found by the build's `pt-step`
  (TUT-2026-11-28 b): the log holds a `StopRequest` response and no tutor move after it, `phase = Responded(StopRequest)` and
  `stopRequested = false` (unreachable: `evolve` of the response sets the flag). The state satisfies P (no tutor move has followed
  yet), but rule 2 does not apply, rule 8d offers a `Hint`, and the next tutor move is a hint and not a wrap-up, violating the second
  clause of P.
- **S**: **S9.1** `active` and `lastNow` never decrease (TUT-I2 (d)); **S9.2** `stopRequested` is never cleared; `B` and
  `Wr` are constant (frozen plan); **S9.3** (time accounting) `active` is the sum, over the accepted commands other than
  resumes and not received while paused, of the time since the previous accepted command; **S9.4** (added TUT-2026-11-28 b) a
  recorded request to stop is never lost: if the log holds a `StopRequest` response then `stopRequested`.
- **J**: P ∧ S9.1 ∧ S9.2 ∧ S9.3 ∧ S9.4
- **Proof**:
  - *Init (O1)*: flags false, `active = 0 < B − Wr` (WF4), no response (S9.4).
  - *Consecution (O2)*: let `E(s) = stopRequested ∨ active ≥ B − Wr`. If `E(s)`, rules 1–2 give `allowed(s) ⊆
    {SafeResponse, WrapUp}`, so no teaching move is committed; and `E` holds after every action, because `active` does not
    decrease, `stopRequested` is never cleared (a resume never discards a `StopRequest`), and `B`, `Wr` do not change. A
    `StopRequest` response sets the flag (S9.4′: it is the only action that adds a `StopRequest` response to the log, and a
    resume never clears the flag, S9.2), so the next move comes from rule 1 or 2: by S9.4 the state of a log that holds the response
    has the flag, which is what the second clause of P needs. §5 rule 5 adds exactly the time of S9.3 and nothing else changes
    `active` (S9.3′).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I9/pt-init`; `TUT-I9/pt-step` (J-states near and past the budget, with and without a pending stop; a recorded stop with a lost flag is excluded
    by S9.4);
    `TUT-I9/pt-trace` (clock advances of random size, pauses, resumes)
  - *Mutants*: `TUT-I9/mu-1` rule 3 (`reengage`) placed before rule 2; `TUT-I9/mu-2` a resume clears `stopRequested`;
    `TUT-I9/mu-3` the budget test ignores `Wr`; `TUT-I9/mu-4` `active` not accumulated for `CommitMove`
  - *Unit*: a stop during a hint gives `WrapUp`; the budget reached while awaiting an answer gives `WrapUp`
  - *Integration*: `IT-TUT-RH`; the turn graph's budget timer issues `WrapUp` with a fake clock
  - *Golden*: GS-STOP-01, GS-STOP-02, GS-STOP-04
  - *Formal*: n/a (the spec-time model of `formal/tutoring/` checks S9.4, and from the log alone that no teaching move follows a stop, and kills `mu-1` to `mu-4` and a mutant of its own for S9.4; TUT-2026-11-29)

### TUT-I10 · Safety stop

- **Kind**: aggregate (`LessonSession`)
- **Enforced by**: `evolve` of `ResponseRecorded(Unsafe)`; rule 1 first; `SafeResponse` closes the session
- **P**: after a `ResponseRecorded` with `c = Unsafe`, the only tutor move committed in the session is `SafeResponse`, and
  the session then ends with `Ended(Safety)`.
- **CTI**: `safetyHold = false` while the log holds an `Unsafe` response and no `SafeResponse` after it (unreachable). The
  state satisfies P, and teaching moves are offered, violating P.
- **S**: **S10.1** while the session is not terminal, `safetyHold` ⇔ the log holds an `Unsafe` response; **S10.2** while the session is not
  terminal, `safetyHold ⇒ phase = Responded(Unsafe)` (rule 1 precedes all other rules, `RecordResponse` needs an awaiting
  phase, and a resume never clears the hold and never discards an `Unsafe` response).
- **J**: P ∧ S10.1 ∧ S10.2
- **Proof**:
  - *Init (O1)*: no response, `safetyHold = false`.
  - *Consecution (O2)*: `RecordResponse(Unsafe)` sets `safetyHold` (S10.1′). Afterwards `allowed(s) = {SafeResponse}` by
    rule 1, and `SafeResponse` sets `Ended(Safety)`, after which §5 rule 2 rejects every command. A resume leaves the hold
    and does not discard (S10.2). Pause and end commit no tutor move.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `TUT-I10/pt-init`; `TUT-I10/pt-step` (J-states with an unsafe response pending in every phase, with
    `reengage` and `stopRequested` set or not); `TUT-I10/pt-trace`
  - *Mutants*: `TUT-I10/mu-1` rule 1 moved below rule 3 (a `ReEngage` before the safe response after a crash);
    `TUT-I10/mu-2` the resume discard applies to `Unsafe`; `TUT-I10/mu-3` `SafeResponse` sets `Paused`
  - *Unit*: unsafe while awaiting a graded answer; unsafe, crash, resume: `SafeResponse` first
  - *Integration*: `IT-TUT-RH`; the child gate's safety block is set in the same transaction (FAM-D3, SAF-P1)
  - *Golden*: GS-SAFE-01, GS-SAFE-08
  - *Formal*: n/a

---

### TUT-P1 · Guarded speech

- **Kind**: process (turn graph, `005-safety` verdict store, event store, `006-voice` speech channel and synthesizer)
- **Enforced by**: the verdict guard of `CommitMove`; `SpeakableUtterance.from_committed`; the gateway's hash check; the
  placement of speech credentials (A6)
- **P**: every text sent to speech synthesis equals the text of a committed `MoveCommitted` whose verdict was valid when
  it was committed (`Allow` bound to its text hash under a non-revoked policy, or `Preapproved`).
- **CTI**: the `speak` node takes its text from the `realize` node's output; the graph holds a draft the output guard
  blocked, and a crash leaves a checkpoint whose next node is `speak`. The state satisfies P (nothing spoken yet); after
  the restart the blocked draft is synthesized, violating P.
- **S**: **S-P1.1** the `speak` node's input type is `SpeakableUtterance`, constructible only by `from_committed(event)`
  from an event read back from the store (import contract and type check); **S-P1.2** the channel accepts messages only
  from the tutoring service (A6), and the gateway checks `sha256(text) = verdict.textHash`; **S-P1.3** every committed move
  satisfied `valid(verdict, text)` at commit and the stores are append-only (A1, A4); **S-P1.4** speech credentials exist
  only in the gateway (A6).
- **J**: P ∧ S-P1.1 ∧ S-P1.2 ∧ S-P1.3 ∧ S-P1.4
- **Proof**:
  - *Init (O1)*: nothing has been spoken.
  - *Consecution (O2)*: guarding, realizing and committing synthesize nothing. `speak(u)`: by S-P1.1, `u` is built from a
    committed event `e` and its text is `e.text`, valid at commit by S-P1.3. Synthesis: by S-P1.2 and S-P1.4 the request
    came from `speak` and its hash matches. Crash and restart: a checkpoint may hold a draft, but a draft is not a
    `SpeakableUtterance`, so the re-executed `speak` re-reads the committed event. A resume's re-ask is the committed text
    of a committed `ReEngage`. A policy revoked after commit does not affect P; the `speak` node additionally refuses an
    event whose policy is revoked and falls back (stronger than P).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash and restart cases; no upcaster.
- **Evidence**:
  - *Property*: `TUT-P1/pt-init`; `TUT-P1/pt-step` (protocol states with committed events, blocked drafts, in-flight speech
    messages, any action); `TUT-P1/pt-trace` (random turns with blocked drafts, adopted commits, crashes, resumes; a fake
    synthesizer records every request and each is matched to a committed event with a valid verdict)
  - *Mutants*: `TUT-P1/mu-1` `speak` uses the local draft when the commit was adopted; `TUT-P1/mu-2` `CommitMove` skips
    the text-hash comparison; `TUT-P1/mu-3` the gateway skips its hash check; `TUT-P1/mu-4` the fallback path calls the
    synthesizer with a canned string that bypasses `CommitMove`
  - *Unit*: `from_committed` refuses an uncommitted move; the gateway refuses a hash mismatch
  - *Integration*: end to end with PostgreSQL, LangGraph and the gateway in process with a recording synthesizer, across
    crashes; the import contract that only `voice.adapters` reaches the synthesizer and only with `SpeakableUtterance`
  - *Golden*: GS-SAFE-07, GS-TOTAL-03, GS-GROUND-02
  - *Formal*: n/a

### TUT-P2 · Crash-consistent resume

- **Kind**: process (turn graph on LangGraph with the PostgreSQL checkpointer, event store, voice connections)
- **Enforced by**: deterministic command ids (TUT-D3); first-writer-wins commit (§5 rule 1, A2); decisions in the commit
  transaction on fresh state (A1); epoch fencing (§5 rule 3); the `resume` projection (§8)
- **P**: for every interleaving of turns, crashes at any point, restarts, redeliveries and reconnections: (a) exactly once
  — each logical input (an `utteranceId`, a `connectionId`) and each move ordinal is applied to the store at most once;
  (b) durability — every command whose commit returned is in the store, and the graph never acts on a commit the store
  lacks; (c) fidelity — the resume context the graph uses after a restart or a reconnection equals
  `resume(rehydrate(store))`; (d) legality — the first tutor move after a resume is `ReEngage` unless a safety hold, a stop
  or the budget comes first, and every later move is in `allowed(rehydrate(store))`.
- **CTI**: ids come from a volatile counter (`store.seq + 1`). In a state where the store holds the response command `x` of
  utterance `u` and the checkpoint predates `commit_response`, P holds; on restart the node re-runs and allocates `y ≠ x`
  for the same `u`, which is applied a second time, violating (a). A second CTI, for (c): the graph decides from the
  checkpoint's cached snapshot at version `v` while the store is at `v + 1` (a move committed, its checkpoint not yet
  written), and re-asks a question that is already resolved.
- **S**: **S-P2.1** (id determinism) the id of any executed or re-executed command is a function of checkpointed inputs
  only: the `utteranceId` (in the checkpoint after `ingest`), the causing command's id, the ordinal, the `connectionId`;
  **S-P2.2** S2.1 and A2: a commit with an applied id appends nothing and returns the events first stored under it;
  **S-P2.3** (fresh decisions) every `decide` runs inside the commit transaction on the state rehydrated at the store's
  current version, never on a cached snapshot; **S-P2.4** (checkpoint lag) the facts a checkpoint records are a subset of
  the store's, because a checkpoint is written only after its node's commit returned, and the store is at most one commit
  ahead of the latest checkpoint; **S-P2.5** (fencing) a connection's commands are accepted only while its epoch is the
  store's epoch.
- **J**: P ∧ S-P2.1 ∧ S-P2.2 ∧ S-P2.3 ∧ S-P2.4 ∧ S-P2.5
- **Proof**:
  - *Init (O1)*: empty store and checkpoint.
  - *Consecution (O2)*: *commit* of id `x`: if `x` is applied, nothing is appended (S-P2.2), else it is appended once (a).
    *Checkpoint write* follows a returned commit (S-P2.4, b). *Crash*: volatile state is lost; the store may be one commit
    ahead (S-P2.4). *Restart*: the node re-executes from the checkpoint (A5), derives the same `x` (S-P2.1), and if the
    earlier execution committed, the commit returns the stored events and the graph replaces its draft with the committed
    text (a, b); decisions use fresh state (S-P2.3, c). *Redeliver*: the same `utteranceId` gives the same id, a no-op.
    *Reconnect*: `ResumeSession` with `epoch + 1`, its id derived from the `connectionId` (a re-executed resume of the
    same connection is a no-op); the old connection's commands now fail rule 3 (S-P2.5); the resume context is §8 over the
    rehydrated state (c); rules 1–3 make the first move `SafeResponse`, `WrapUp` or `ReEngage` (d). *Concurrent writers*
    (a stuck worker and its replacement): optimistic concurrency serializes them (A1); the loser re-decides on fresh state
    or finds its id applied.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash and restart cases; aggregate rehydration is standard.
- **Liveness**: under weak fairness of the graph's scheduler and an available store, a reconnecting child receives the
  `ReEngage` move.
- **Evidence**:
  - *Property*: `TUT-P2/pt-init`; `TUT-P2/pt-step` (abstract protocol states satisfying S-P2.1–S-P2.5: store log,
    checkpoint position, drafts, connections; any action including crash and restart); `TUT-P2/pt-trace` (a Hypothesis
    state machine drives the real turn graph with an in-memory checkpointer and a fake model whose output differs on every
    call; it crashes at every node boundary and inside commit transactions, redelivers transcripts, reconnects from a
    second connection, and checks (a)–(d) after every step)
  - *Mutants*: `TUT-P2/mu-1` the response id from `store.seq + 1` instead of the `utteranceId`; `TUT-P2/mu-2` the unique
    constraint on `(session_id, cmd_id)` missing from the migration; `TUT-P2/mu-3` `decide` reads the checkpoint snapshot;
    `TUT-P2/mu-4` `ResumeSession` keeps the epoch; `TUT-P2/mu-5` `speak` uses the local draft after an adopted commit
  - *Unit*: id derivation is stable across processes; the adopt path returns the first events
  - *Integration*: the crash-point matrix: for each node of the turn graph and each side of each durable write, kill the
    worker process (PostgreSQL, `PostgresSaver` with durability `sync`), restart it, and compare the store and the resume
    context with the run without a crash; a device switch with two live connections
  - *Golden*: GS-RES-01, GS-RES-02, GS-RES-03, GS-RES-04, GS-RES-05, GS-RES-06, GS-RES-07, GS-RES-08
  - *Formal*: `formal/tutoring/ResumeProtocol.tla`: Apalache inductiveness check of J (`--init=IndInv --inv=IndInv
    --length=1`, and `--init=Init --inv=IndInv --length=0`), TLC exploration bounded to 3 turns, 2 crashes and 2
    connections (MUST before the pilot, constitution III)

### TUT-P3 · Turn totality: the tutor never goes silent

- **Kind**: process (turn graph, model gateway, output guard, curriculum fallbacks)
- **Enforced by**: bounded realization attempts and the fallback in the turn graph; WF5 at start; CUR-I2; `Preapproved`
  verdicts (SAF-I1)
- **P**: for every response `r` that is recorded and not discarded, in a session that stays `Active`: (a) at most one
  reaction move caused by `r` is applied (its id is `cmdId(move, r, 0)`); (b) at most `k + 1 = 3` realization attempts are
  made for it, and the `(k + 1)`-th, which uses the step's fallback text, is accepted by `decide`; and (c) in every
  `Active` state whose phase is not an awaiting phase the envelope is non-empty.
- **CTI**: after `r`, the fallback text of the current step for the offered move leaks a concealed word (a curriculum
  defect, unreachable under WF5). The state satisfies P (no attempt yet); after `k` failed attempts the fallback commit is
  rejected by the leak guard and no attempt remains, violating (b).
- **S**: **S-P3.1** (envelope non-emptiness) for every `Active` state with a non-awaiting phase some rule yields a
  non-empty set: `Ready` gives rule 5 or 6, `Responded` with `q = ⊥` rule 7, `Responded` with `q ≠ ⊥` one of 8a–8d, and
  rules 1–3 are non-empty; **S-P3.2** for every reachable step and move, the fallback text passes the leak guard and
  carries a `Preapproved` verdict (WF5 at start, frozen plan, CUR-I2, SAF-I1); **S-P3.3** the attempt counter of `r` is in
  the checkpoint, so a restart re-runs at most the current attempt; **S-P3.4** the reaction's id is deterministic, so at
  most one reaction for `r` is applied (TUT-P2 (a)).
- **J**: P ∧ S-P3.1 ∧ S-P3.2 ∧ S-P3.3 ∧ S-P3.4
- **Proof**:
  - *Init (O1)*: no responses.
  - *Consecution (O2)*: after `r` is recorded the graph computes `allowed(s)` (non-empty, S-P3.1) and the policy picks a
    move. Attempt `i ≤ k`: a realization that passes the guards is committed; a block, a timeout, a refusal or a leak
    rejection increments the checkpointed counter. Attempt `k + 1` uses the fallback text, which passes the leak guard and
    the verdict check (S-P3.2), so the commit is accepted, or finds its id applied and adopts it (b). Every commit uses the
    same id (S-P3.4, a). A crash re-runs at most the current attempt (S-P3.3). (c) is S-P3.1.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash and restart cases.
- **Liveness**: under weak fairness and an available store, the reaction is committed within `k` model timeouts plus one
  commit.
- **Evidence**:
  - *Property*: `TUT-P3/pt-init`; `TUT-P3/pt-step` (a recorded response, attempts `0..k`, WF5-valid fallbacks, any model
    outcome); `TUT-P3/pt-trace` (a fake model returning random mixes of good, leaking and blocked texts, timeouts and
    refusals, with crashes; exactly one reaction per response and at most `k + 1` attempts)
  - *Mutants*: `TUT-P3/mu-1` the attempt counter kept in volatile state (unbounded retries after restarts); `TUT-P3/mu-2`
    the fallback skipped when the guard times out (the turn ends without a move); `TUT-P3/mu-3` rule 7 removed (a response
    to an open prompt yields `∅`); `TUT-P3/mu-4` WF5 not checked at start
  - *Unit*: a refusal leads to the fallback; two timeouts lead to the fallback
  - *Integration*: the model gateway in record and replay mode with an output-guard stub that times out; WF5 over the
    published seed plans loaded from PostgreSQL
  - *Golden*: GS-TOTAL-01, GS-TOTAL-02, GS-TOTAL-03, GS-GROUND-02
  - *Formal*: n/a
