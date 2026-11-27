# Data model: Tutoring

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-27 (TUT-2026-11-27 c)

This is the formal model the proofs in [invariants.md](./invariants.md) are about. The code in
`src/arkacademy/tutoring/domain/` implements it one to one: `decide` is §5 + §6, `evolve` is §7, `resume` is §8. Names in
`code font` are the names in code.

## 1. Values

| Value | Definition |
|---|---|
| `SessionId`, `LearnerId` | Opaque ids. `LearnerId` is `004-family`'s `ChildId` (pseudonymous); the mapping is the identity |
| `CmdId` | `sha256(sessionId ‖ kind ‖ causeId ‖ ordinal)`, hex, derived from the input that caused the command (TUT-D3): a response's id from the voice gateway's `utteranceId`; a move's from the command that caused it and its ordinal; a resume's from the new `connectionId` |
| `PromptId` | The `CmdId` of the move that asked it |
| `ObjectiveId` | A curriculum item at a version, `itemId@v` (`003-curriculum`) |
| `LeakSpec` | `003-curriculum`'s published lexeme spec: variants (word forms), the spelled-out form, allow-patterns (homograph exceptions). `leaks(text, ℓ)` (shared kernel `arkacademy.shared.lexicon`) is pure and deterministic |
| `Classification` | `Correct · Partial · Incorrect · DontKnow · Silence · OffTopic · Frustrated · StopRequest · Unsafe`. `Correct` comes only from the deterministic matcher, never from a model (TUT-D18); an answer in the child's first language that shows the meaning is `Partial` (TUT-D19) |
| `Grade` | The evidence grade of a `Correct` response (TUT-D7, TUT-D18): `Confident` when the matcher matched a variant or an accepted pronunciation within the item's tolerance on a recognition hypothesis at or above the confidence threshold; `Doubtful` when it matched only within the wider benefit-of-the-doubt tolerance or on a low-confidence hypothesis. The child gets the benefit of the doubt in the conversation (both grades are confirmed); the record does not (only `Confident` counts as learned) |
| `MoveType` | Teaching moves `Narrate · AskOpen · Acknowledge · Ask · Hint · Redirect · Confirm · Reveal · Recap · ReEngage`; closing moves `WrapUp · SafeResponse` |
| `VerdictRef` | `005-safety`'s verdict: id, `textHash`, policy version, kind `Allow` or `Preapproved` |
| `Outcome` | `Correct(h, g)` (h = hint level at the answer, g = the answer's grade) · `Revealed` · `Unfinished` |

## 2. The frozen session plan

`StartSession` carries the assembled plan; it never changes during the session (the published plan version and content
hash it came from are recorded with it).

- `steps[0..m-1]`, each `(kind, o, conceals)` with `kind ∈ {Narrate, AskOpen, Elicit, Check, Recap}`; `o` is an objective
  for `Elicit`, `Check` and a concealing `Narrate`, else ⊥. `Elicit` and `Check` are *graded* steps.
- `O` = objectives that have an `Elicit` step (new words); `Rv` = objectives of `Check` steps not in `O` (review words,
  introduced in an earlier session according to `002-learner-progress`).
- `item: O ∪ Rv → LeakSpec`; `heldOut: set of LeakSpec` (`008-outcomes`; empty for a learner not in the pilot).
- Parameters (defaults, TUT-D6): `H = 3` hint levels, `R = 2` redirects per question, `F = 3` frustration threshold,
  weights `w(Frustrated) = 3`, `w(DontKnow) = w(Silence) = 1`, otherwise 0; active budget `B ≤ 720 s` (capped by the
  child's remaining daily minutes, `004-family`); wrap-up reserve `Wr = 60 s`; discard gap `G = 30 s`.
- Fallback texts (`003-curriculum`): for every step and every move type the step can produce, a pre-approved text.
- Realization parameters, frozen with the plan but never read by `decide`: `l1Support ∈ {none, hints}` and the step's
  approved first-language (Korean) lines (TUT-D19, `003-curriculum` CUR-D10).

**Well-formedness `WF(plan)`**, checked by `decide(StartSession)`:
- **WF1** every `o ∈ O` has exactly one `Elicit` step;
- **WF2** every `Check` step on `o ∈ O` comes after `o`'s `Elicit` step, and every concealing `Narrate` on `o` before it;
- **WF3** no lexeme is shared between `heldOut` and `item(O ∪ Rv)`, and no two objectives share a lexeme;
- **WF4** `m ≥ 1`, `H ≥ 1`, `R ≥ 0`, `F ≥ 1`, `B > Wr ≥ 0`;
- **WF5** every fallback text of step `j` and move type `mv` passes the leak check against `forbidden` at that step
  (§6 is computable statically along the plan, because passing an `Elicit` step always introduces its objective) and
  carries a `Preapproved` verdict.

## 3. State of `LessonSession`

| Variable | Domain | Meaning |
|---|---|---|
| `status` | `Active · Paused · Completed · Ended(reason)` | `reason ∈ {ChildStopped, TimeBudget, Safety, GuardianStopped, ConsentRevoked, Abandoned, ProtocolWindow}` (`ProtocolWindow`: ended by `008-outcomes` before a pilot learner's delay window, OUT-P1) |
| `plan` | §2 | Frozen |
| `epoch` | ℕ ≥ 1 | Lease epoch of the connection allowed to write (fencing) |
| `applied` | set of `CmdId` | Ids of the accepted commands |
| `seq` | ℕ | Number of accepted commands |
| `lastNow` | timestamp | Time of the last accepted command; never decreases |
| `active` | seconds ≥ 0 | Active time used (not counted while paused or across a resume gap) |
| `cursor` | `0..m` | Index of the current step; `m` means all steps are done |
| `phase` | `Ready · AwaitOpen · AwaitGraded · Responded(c)` | What the lesson is waiting for |
| `q` | ⊥ or `Question{qid, step, o, kind, hint, redirects, frus}` | The open graded question; `kind ∈ {Elicit, Check}`, `hint ∈ 0..H`, `redirects ∈ 0..R`, `frus ∈ ℕ` |
| `introduced` | ⊆ `O` | Objectives whose `Elicit` question was resolved (answered or revealed) |
| `learned` | ⊆ `O ∪ Rv` | Objectives the child recalled independently in a `Check` |
| `lastPrompt` | ⊥ or `{pid, move, text, qid?}` | The last question-like utterance (Ask, Hint, Redirect, AskOpen, Reveal's echo invitation, ReEngage's re-ask) |
| `lastResponse` | ⊥ or `{pid, text, c, g, stale}` | The child's last response (redacted text), its grade `g` (⊥ unless `c = Correct`), `stale` once discarded on resume |
| `stopRequested`, `safetyHold`, `reengage` | bool | Child asked to stop; an unsafe input is pending; a resume awaits its re-engagement move |
| `log` | sequence of events | History variable: the session's event stream in the event store |

## 4. Commands and events

Every command carries `cmdId`, `epoch`, `now`. Events carry every value the invariants are stated over.

| Command | Guard (besides §5) | Events |
|---|---|---|
| `StartSession(sessionId, learnerId, plan, now)` | the session does not exist; `WF(plan)`; `epoch = 1` | `SessionStarted{plan, planRef, epoch: 1, at}` |
| `RecordResponse(pid, text, c, g)` | `status = Active`; `phase ∈ {AwaitOpen, AwaitGraded}`; `pid = lastPrompt.pid`; `¬reengage`; `g ∈ {Confident, Doubtful}` exactly when `c = Correct` | `ResponseRecorded{pid, qid?, text, c, g?, at}` |
| `CommitMove(mv, text, verdict)` | `status = Active`; `mv ∈ allowed(s)`; `valid(verdict, text)` (exists, `textHash = sha256(text)`, kind `Allow` or `Preapproved`, policy not revoked); `∀ ℓ ∈ forbidden(s, mv): ¬leaks(text, ℓ)` | `MoveCommitted{mv, text, verdict, pid?, qid?, hintAfter?, redirectsAfter?, frusAfter?, envelope, policyReason}`; for `Confirm`, `Reveal`, and `WrapUp`/`SafeResponse` with an open question: `QuestionResolved{qid, o, kind, step, outcome, hint, frus}` (a `Confirm`'s outcome is `Correct(q.hint, lastResponse.g)`); for `WrapUp`, `SafeResponse`: `SessionClosed{status, reason}` |
| `PauseSession(reason)` | `status = Active` | `SessionPaused{reason, at}` |
| `ResumeSession(gap, connectionId)` | `status ∈ {Active, Paused}`; `cmd.epoch = epoch + 1` | `SessionResumed{epoch: epoch + 1, gap, discard, at}` with `discard = (phase = Responded(c) ∧ c ∉ {Unsafe, StopRequest} ∧ gap > G)` |
| `EndSession(reason)` | `status ∈ {Active, Paused}`; `reason ∈ {GuardianStopped, ConsentRevoked, Abandoned, ProtocolWindow}` | `SessionClosed{Ended, reason}` |

## 5. Generic command handling (`decide`, before the guard above)

1. `cmdId ∈ applied` → accept with **no new events** (idempotent; the caller reads the events first committed under this
   id: first writer wins, TUT-D3).
2. `status ∈ {Completed, Ended}` → reject `Terminal`.
3. `cmd.epoch ≠ epoch` (for `ResumeSession`: `≠ epoch + 1`) → reject `StaleEpoch`.
4. `now < lastNow` → reject `ClockRegression` (the application passes `max(clock, lastNow)`, so this never fires in practice).
5. The command's guard; then on acceptance: `applied := applied ∪ {cmdId}`, `seq := seq + 1`; unless the command is
   `ResumeSession` or `status = Paused`, `active := active + (now − lastNow)`; `lastNow := now`.

## 6. The envelope `allowed(s)` and `forbidden(s, mv)`

`allowed(s) = ∅` unless `status = Active`. Otherwise the first matching rule applies:

| # | Condition | `allowed(s)` |
|---|---|---|
| 1 | `safetyHold` | `{SafeResponse}` |
| 2 | `stopRequested ∨ active ≥ B − Wr` | `{WrapUp}` |
| 3 | `reengage` | `{ReEngage}` |
| 4 | `phase ∈ {AwaitOpen, AwaitGraded}` | `∅` (waiting for the child; a silence timer records `Silence`) |
| 5 | `phase = Ready ∧ cursor = m` | `{WrapUp}` |
| 6 | `phase = Ready ∧ cursor < m` | by `steps[cursor].kind`: `Narrate → {Narrate}`, `Recap → {Recap}`, `AskOpen → {AskOpen}`, `Elicit`, `Check → {Ask}` |
| 7 | `phase = Responded(c) ∧ q = ⊥` | `{Acknowledge}` |
| 8a | `phase = Responded(Correct) ∧ q ≠ ⊥` | `{Confirm}` |
| 8b | `phase = Responded(c) ∧ q ≠ ⊥ ∧ q.frus + w(c) ≥ F` | `{Reveal}` |
| 8c | `phase = Responded(c) ∧ q ≠ ⊥ ∧ c ∈ {Silence, OffTopic} ∧ q.redirects < R` | `{Redirect} ∪ ({Hint} if q.hint < H else {Reveal})` |
| 8d | `phase = Responded(c) ∧ q ≠ ⊥` (otherwise) | `{Hint}` if `q.hint < H`, else `{Reveal}` |

The **policy** (deterministic, TUT-D4) picks one element: the only one, or in rule 8c `Redirect` when
`q.redirects = 0`, else `Hint` (or `Reveal`). The envelope, not the policy, carries the invariants.

**Concealment.** `concealed(s) = {item(o) | o ∈ O ∖ introduced} ∪ ({item(q.o)} if q ≠ ⊥) ∪ heldOut`, and
`forbidden(s, mv) = concealed(s) ∖ ({item(q.o)} if mv ∈ {Confirm, Reveal} ∧ q ≠ ⊥)`: a word is never said before its
question is resolved, except by the move that resolves it; a held-out word is never said.

## 7. `evolve`

| Event | Effect |
|---|---|
| `SessionStarted` | `status := Active`, `epoch := 1`, `cursor := 0`, `phase := Ready`, `q := ⊥`, sets empty, flags false, `active := 0`, `lastNow := at` |
| `ResponseRecorded{pid, text, c, g}` | `phase := Responded(c)`; `lastResponse := {pid, text, c, g, stale: false}`; `c = Unsafe ⇒ safetyHold := true`; `c = StopRequest ⇒ stopRequested := true` |
| `MoveCommitted{Narrate}`, `{Recap}` | `cursor := cursor + 1` |
| `MoveCommitted{AskOpen}` | `phase := AwaitOpen`; `lastPrompt := {pid, AskOpen, text}` |
| `MoveCommitted{Acknowledge}` | `phase := Ready`; `cursor := cursor + 1` |
| `MoveCommitted{Ask}` | `q := {qid: pid, step: cursor, o: steps[cursor].o, kind: steps[cursor].kind, hint: 0, redirects: 0, frus: 0}`; `phase := AwaitGraded`; `lastPrompt := {pid, Ask, text, qid}` |
| `MoveCommitted{Hint}` | `q.hint := hintAfter` (= `q.hint + 1`); `q.frus := frusAfter` (= `q.frus + w(c)`); `phase := AwaitGraded`; `lastPrompt := {pid, Hint, text, q.qid}` |
| `MoveCommitted{Redirect}` | `q.redirects := redirectsAfter` (= `q.redirects + 1`); `q.frus := frusAfter`; `phase := AwaitGraded`; `lastPrompt := {pid, Redirect, text, q.qid}` |
| `MoveCommitted{Confirm}` + `QuestionResolved{Correct(h, g)}` | `q.kind = Elicit ⇒ introduced := introduced ∪ {q.o}`; `q.kind = Check ∧ h = 0 ∧ g = Confident ⇒ learned := learned ∪ {q.o}`; `q := ⊥`; `cursor := cursor + 1`; `phase := Ready` |
| `MoveCommitted{Reveal}` + `QuestionResolved{Revealed}` | `q.kind = Elicit ⇒ introduced := introduced ∪ {q.o}`; `q := ⊥`; `phase := AwaitOpen` (the echo invitation, ungraded); `lastPrompt := {pid, Reveal, text}` |
| `MoveCommitted{ReEngage}` | `reengage := false`; if `phase ∈ {AwaitOpen, AwaitGraded}`: `lastPrompt := {pid, ReEngage, text, lastPrompt.qid}` (re-ask) |
| `MoveCommitted{WrapUp}` + `SessionClosed` | `status := Completed` if `cursor = m`, else `Ended(ChildStopped)` if `stopRequested`, else `Ended(TimeBudget)`; `q := ⊥` (with `QuestionResolved{Unfinished}` when it was open) |
| `MoveCommitted{SafeResponse}` + `SessionClosed` | `status := Ended(Safety)`; `q := ⊥` (with `QuestionResolved{Unfinished}` when it was open) |
| `SessionPaused` | `status := Paused` |
| `SessionResumed{epoch', discard}` | `status := Active`; `epoch := epoch'`; `reengage := true`; `discard ⇒ phase := (AwaitGraded if q ≠ ⊥ else AwaitOpen) ∧ lastResponse.stale := true` |
| `SessionClosed{Ended, reason}` (from `EndSession`) | `status := Ended(reason)` |

## 8. The resume context: the five recovery items

`resume(s)` is a pure projection of the state, hence of the event store alone (TUT-I8, TUT-P2):

1. **Current learning objective**: `q.o` if `q ≠ ⊥`; else the objective of the first step `j ≥ cursor` that has one;
   else ⊥ (only objective-free steps remain).
2. **Last question asked**: `lastPrompt`.
3. **The child's last response**: `lastResponse` (with `stale` when it was discarded on resume).
4. **What has been learned**: `introduced` (words met and resolved this session), `learned` (recalled independently and
   confidently), and the outcomes (with their grades) in `QuestionResolved` events.
5. **Next planned teaching step**, `next(s)`: `SafeResponse` if `safetyHold`; `WrapUp` if `stopRequested` or the budget is
   spent; *re-ask `lastPrompt`* if `phase ∈ {AwaitOpen, AwaitGraded}`; *react with* the element of `allowed(s)` (with
   `reengage` taken as false) the policy picks if `phase = Responded(c)`; `WrapUp` if `cursor = m`; else *present*
   `steps[cursor]`.

After `SessionResumed`, the tutor's first move is `ReEngage` (rule 3) unless a safety hold, a stop or the budget comes
first (rules 1, 2). `ReEngage` welcomes the child back, recaps `introduced` when the gap exceeded 24 hours, and re-asks
`lastPrompt` when the lesson was waiting for an answer.

## 9. Published evidence (to `002-learner-progress`)

`QuestionResolved{qid, o, kind, step, outcome, hint, frus}` is the published language: an `Elicit` resolution is
*introduction* evidence; a `Check` resolution is *recall* evidence: `Correct(0, Confident)` independent,
`Correct(0, Doubtful)` unverified (the child was confirmed but the evidence is not good enough to count),
`Correct(h > 0, ·)` supported, `Revealed` failed; `Unfinished` is no evidence. `frus` is published for audit only:
`002-learner-progress` never folds it into the learner's state or a report (LRN-I4). It leaves through the transactional outbox in the transaction that
commits it ([contracts/session-events.md](./contracts/session-events.md)).

## 10. Persistence

| Table (schema `tutoring`) | Content |
|---|---|
| `events` | `session_id`, `version` (1..n, unique per session), `cmd_id` (unique per session), `type`, `payload jsonb`, `at`; append-only (no `UPDATE`/`DELETE` grant to the application role) |
| `outbox` | `event_id`, `topic`, `payload`, `published_at` null until relayed |
| `session_index` | `session_id`, `learner_id`, `status`, `updated_at` (read model for start, resume and abandonment jobs) |

LangGraph's checkpoint tables live in schema `tutoring_cp` and are a cache: deleted 24 hours after a session closes
(TUT-D14). Deletion of a child's data (`004-family` FAM-P1) purges both schemas.
