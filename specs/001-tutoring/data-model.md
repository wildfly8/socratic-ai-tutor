# Data model: Tutoring

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-03 (TUT-2026-12-03 c: §10, the turn graph's checkpoints are the LangGraph checkpointer's, in the schema `tutoring_cp`, TUT-D39; TUT-2026-12-03 b: the model is redefined for the inquiry session, specs only; before: TUT-2026-11-29, the withdrawn vocabulary design)

This is the formal model the proofs in [invariants.md](./invariants.md) are about. It is the **target of the code wave** ([plan.md](./plan.md), "As planned"): the code in
`src/socratic_ai_tutor/tutoring/domain/` implemented the withdrawn vocabulary design (a word, a hint ladder, a reveal) one to one until 2026-12-03 and is re-read against this
model, not the other way round. Names in `code font` are the names in the code to come, in snake_case (`last_prompt` for `lastPrompt`; `next_step` for `next`). The aggregate keeps
its published name `LessonSession` in this wave (TUT-D31); prose says "session" or "inquiry session". The code identifiers `child_*` become `learner_*` in a later mechanical change.

## 1. Values

| Value | Definition |
|---|---|
| `SessionId`, `LearnerId` | Opaque ids. `LearnerId` is `004-family`'s learner id (`ChildId` in the code until the mechanical rename); pseudonymous |
| `CmdId` | `sha256(sessionId ‖ kind ‖ causeId ‖ ordinal)`, hex, derived from the input that caused the command (TUT-D3): a response's id from the voice gateway's `utteranceId`; a move's from the command that caused it and its ordinal; a resume's from the new `connectionId` |
| `PromptId` | The `CmdId` of the move that asked it |
| `Audience` | `adult` or `minor`: the age band the learner declared at enrolment (`004-family`, the gate's `band`), never a birth date. It is frozen into the plan with the learner's declared `jurisdiction` (a code, or none; never verified); the audience selects the safe-response script and the guards' thresholds, the jurisdiction the resources the script names (`005`); `decide` reads neither (TUT-D37) |
| `InquiryRef` | `{inquiry_id, version, content_hash}`: a published inquiry of `003-curriculum` at a version |
| `ClaimId`, `ClaimRef` | A claim's id within its inquiry; `ClaimRef = (InquiryRef, ClaimId)` names it in a session plan |
| `ConceptRef` | `003-curriculum`'s concept id: what `002-learner-progress` tracks; a claim lists the concepts it bears on |
| `TermSpec` | `003-curriculum`'s published term spec: forms (a word or a phrase, with the inflections and aliases its author lists) and allow-patterns (a context in which a form does not count). The term matcher of the shared kernel (`socratic_ai_tutor.shared`, semantics owned by `003-curriculum`) reads it: `states(text, t)` is pure and deterministic, and true when a form occurs in the text as whole words, with case, punctuation and Unicode compatibility forms folded (or the principal form is spelled out letter by letter), outside an allow-pattern. The module is `shared.lexicon`, whose `LeakSpec` and `leaks` of the withdrawn design become `TermSpec` and `states` |
| `Element` | `{id, accepts}`, published as `003`'s `RubricElement{element_id, description, accepts}` (the description is for reviewers and the realizer, never read by `decide`): one element of a claim's rubric; `accepts` is a non-empty set of `TermSpec`; `covers(text, e)` holds when `states(text, t)` for some `t` in `e.accepts` |
| `Misconception` | `{id, trigger}`: a common error of a claim, recognised when `states(text, trigger)`. Its authors also write the two ways to follow it up, published with it as texts: a probing question about the learner's own claim (a `Probe`) and a counter-example or a tension (a `Challenge`) |
| `Label` | `Claim · Question · Uncertain · OffTopic · Stop · Frustrated · Disclosure · Silence`. The first seven are what the classifier and the guards say of a learner's contribution, never a conclusion about the learner's mind (LRN-I4); `Silence` comes from the silence timer. `Stop` comes from the stop floor or the classifier and `Disclosure` from the input guard's escalation or the classifier: any source may raise one, none may clear one another raised (TUT-D20) |
| `Band` | `High` or `Low`: whether the words were recognised with a confidence at or above the threshold (TUT-Q7); typed input is `High` |
| `Reading` | `Covers · Partial · Misses`: how a contribution stands against the open question's rubric (§5a) |
| `Grade` | `Confident` or `Doubtful`: the evidence grade of a covering contribution, computed by the domain (§5a), never by a model. The learner gets the benefit of the doubt in the conversation (both grades are acknowledged); the record does not (TUT-D7) |
| `Evidence` | `Independent · Unverified · Supported · Explained`: what a resolved question is worth as evidence of understanding, computed by the domain (§5b) |
| `MoveType` | Teaching moves `Frame · Ask · Probe · Challenge · Scaffold · Explain · Acknowledge · Summarise · Redirect · ReEngage`; closing moves `WrapUp · SafeResponse`. A `Scaffold` carries its level 1 to 4 |
| `VerdictRef` | `005-safety`'s verdict: id, `textHash`, policy version, kind `Allow` or `Preapproved` |
| `Outcome` | `Articulated(l, g)` (l the scaffold level reached when the learner covered the rubric, g its grade) · `Explained` · `Unfinished` |

**The ladder** (constants of the model; changing one is an amendment): `H = 4` levels, L1 re-ask in other words, L2 a narrower question, L3 an example or analogy, L4 a partial
explanation; `S = 3`, the first level whose move states or models the claim (TUT-D35). A move may not state a concealed term at any level (§6).

## 2. The frozen session plan

`StartSession` carries the assembled plan; it never changes during the session. The published inquiries and the content hashes it came from (`sources`) are recorded with it.

- `audience ∈ {adult, minor}` and `jurisdiction` (a code, or none): the learner's declared band and jurisdiction at the start (`004`), recorded so that the choice of the safe response comes from the log.
- `steps[0..m-1]`, each `(kind, inquiry, question?, claim?, review?)` with `kind ∈ {Frame, Guide, Summarise}`. A `Frame` introduces an inquiry (its topic and what the session will do, never a
  claim); a `Guide` step puts one guiding question of an inquiry, about one claim (`question` is the published question's id, `claim` the claim's id); a `Summarise` closes an inquiry.
  `review` marks a question about a concept due from an earlier session (`002-learner-progress`): the domain does not read it, the published evidence carries it. A `Guide` step is the
  only *graded* step.
- `claims`: for each claim `c` of a `Guide` step (`C` is the set of them): `ref`, `concepts[]`, `rubric(c)` (a non-empty sequence of elements), `terms(c)` (the **concealed terms** of the
  claim: term specs, phrases included, that state it or carry it) and `misconceptions(c)` (a sequence, in the order of its authors, each with its probing and its challenging text among the fallbacks).
- `heldOut`: the term specs of the held-out claims of an enrolled learner (`008-outcomes`, OUT-P1); empty for a learner not in the pilot. The tutor never states any of them.
- Parameters (defaults, TUT-D6): `R = 2` redirects per question, `K = 2` follow-ups per question, `F = 3` frustration threshold, weights `w(Frustrated) = 3`, `w(Uncertain) = w(Silence) = 1`,
  otherwise 0; active budget `B` (proposed 1,800 s, capped by the learner's remaining daily minutes, `004-family`); wrap-up reserve `Wr = 60 s`; discard gap `G = 30 s`.
- Fallback texts (`003-curriculum`, assembled with the plan): a pre-approved text for every move a step can produce (the list is WF5). The text a turn falls back to for a move where the
  session is, is the one keyed by the session's current step (`cursor`), by the level a `Scaffold` reaches (`q.ladder + 1`), by the misconception a `Probe` or a `Challenge` answers
  (`lastResponse.misconception`; a `Probe` that answers none has the step's own generic text), and by no step for `WrapUp` and `ReEngage` (`fallback_for`).
- Realization parameter, frozen with the plan but never read by `decide`: the audience.

**Well-formedness `WF(plan)`**, checked by `decide(StartSession)`:
- **WF1** no two `Guide` steps share a claim, `claims` holds exactly the claims of the `Guide` steps, and every claim has a **non-empty** rubric (an empty rubric would be covered by any
  contribution: TUT-I7);
- **WF2** the ids of the elements of a claim are distinct, so are the ids of its misconceptions, and every reference of a step (a claim, a question) resolves;
- **WF3** no form is shared between the concealed terms of two claims, or between a claim's and `heldOut` (so that the claim whose question is being resolved can state its own terms
  while every other term stays hidden, and a held-out term is never released with a claim of the plan: §6);
- **WF4** `m ≥ 1`, `R ≥ 0`, `K ≥ 0`, `F ≥ 1`, `B > Wr ≥ 0`, `G ≥ 0`;
- **WF5** the plan carries a fallback for every move each step can produce and for the two moves that belong to no step, each with a `Preapproved` verdict bound to the SHA-256 of its
  exact text, and each passes the leak check against the terms hidden at its step. The required fallbacks: a `Frame` step, `Frame`; a `Summarise` step, `Summarise`; a `Guide` step,
  `Ask`, a `Scaffold` for each level 1 to 4, `Explain`, `Acknowledge`, when `K > 0` a generic `Probe` and, for each misconception of its claim, a `Probe` and a `Challenge` of its own, when `R > 0` a `Redirect`; and for the
  plan, `WrapUp` and `ReEngage`. The terms hidden at step `j` are computable statically along the plan, because passing a `Guide` step always releases its claim: the concealed terms of the
  `Guide` steps from `j` on (from `j + 1` on for that step's `Explain` and `Acknowledge`), plus `heldOut`; `WrapUp` and `ReEngage` may be committed anywhere, so they state no concealed term of
  the plan and no held-out term.

## 3. State of `LessonSession`

| Variable | Domain | Meaning |
|---|---|---|
| `status` | `Active · Paused · Completed · Ended(reason)` | `reason ∈ {LearnerStopped, TimeBudget, Safety, GuardianStopped, ConsentRevoked, Abandoned, ProtocolWindow}` (`LearnerStopped`: the learner asked to stop, aloud or with the stop control; `GuardianStopped`: a minor's guardian stopped it from the portal; `ProtocolWindow`: ended by `008-outcomes` before a pilot learner's delay window, OUT-P1) |
| `plan` | §2 | Frozen |
| `epoch` | ℕ ≥ 1 | Lease epoch of the connection allowed to write (fencing) |
| `epochAtStart` | ℕ | The consent epoch the learner gate granted when the session started (`GateGrant.consent_epoch`, `004-family`); constant; `check_for_commit` compares it with the gate's epoch (FAM-P1) |
| `applied` | set of `CmdId` | Ids of the accepted commands |
| `seq` | ℕ | Number of accepted commands |
| `version` | ℕ | Number of events folded: the repository's expected version (A1) |
| `lastNow` | timestamp | Time of the last accepted command; never decreases |
| `active` | seconds ≥ 0 | Active time used (not counted while paused or across a resume gap) |
| `cursor` | `0..m` | Index of the current step; `m` means all steps are done |
| `phase` | `Ready · AwaitOpen · AwaitAnswer · Responded(c)` | What the session is waiting for: `AwaitAnswer` the reply to the open question, `AwaitOpen` the reply to the check-in that follows an `Explain` (no question is open) |
| `q` | ⊥ or `Question{qid, step, claim, ladder, redirects, follow, frus}` | The open guiding question; `ladder ∈ 0..H` scaffold levels given, `redirects ∈ 0..R`, `follow ∈ 0..K` follow-ups (`Probe`, `Challenge`), `frus ∈ ℕ` |
| `released` | ⊆ `C` | Claims whose question is resolved (articulated or explained): their concealed terms may now be stated |
| `articulated` | ⊆ `released` | Claims the learner articulated independently and confidently in this session: the only understanding this aggregate credits |
| `resolutions` | sequence of `QuestionResolved` | The outcomes so far, with their evidence: item 4 of the resume context (a projection of the log) |
| `lastPrompt` | ⊥ or `{pid, move, text, qid?}` | The last prompt (`Ask`, `Scaffold`, `Probe`, `Challenge`, `Redirect`, a re-asking `ReEngage`, or the check-in of an `Explain`) |
| `lastResponse` | ⊥ or `{pid, qid?, text?, label, found, misconception?, band, reading?, grade?, stale}` | The learner's last contribution (redacted text) and how it was read (§5a); `stale` once discarded on resume |
| `stopRequested`, `safetyHold`, `reengage` | bool | The learner asked to stop; a disclosure is pending; a resume awaits its re-engagement move |
| `log` | sequence of events | History variable: the session's event stream in the event store |

## 4. Commands and events

Every command carries `cmdId`, `epoch`, `now`. Events carry every value the invariants are stated over.

| Command | Guard (besides §5) | Events |
|---|---|---|
| `StartSession(sessionId, learnerId, plan, consentEpochAtStart, now)` | the session does not exist; `WF(plan)`; `epoch = 1` | `SessionStarted{plan, sources, consentEpochAtStart, epoch: 1, at}` |
| `RecordResponse(pid, text, label, band, meta)` | `status = Active`; `phase ∈ {AwaitOpen, AwaitAnswer}`; `pid = lastPrompt.pid`; `¬reengage`; `text = ⊥` exactly when `label = Silence` (a Stop control carries the text of the control itself, a fixed non-empty text: a redacted text is never empty; amended TUT-2026-12-03 d) | `ResponseRecorded{pid, qid?, text, label, band, found, misconception?, reading?, grade?, meta…, at}`: `found`, `misconception`, `reading` and `grade` are computed by `decide` (§5a), not given |
| `CommitMove(mv, text, verdict)` | `status = Active`; `mv ∈ allowed(s)`; `valid(verdict, text)` (exists, `textHash = sha256(text)`, kind `Allow` or `Preapproved`, policy not revoked); `∀ t ∈ forbidden(s, mv): ¬states(text, t)` | `MoveCommitted{mv, text, verdict, pid?, qid?, ladderAfter?, redirectsAfter?, followAfter?, frusAfter?, misconception?, envelope, policyReason}`; for an `Acknowledge` or an `Explain` with an open question: `QuestionResolved{qid, claim, concepts, step, review, outcome, evidence, grade?, ladder, follow, frus}`; for `WrapUp`, `SafeResponse` with an open question: `QuestionResolved{Unfinished}`; for `WrapUp`, `SafeResponse`: `SessionClosed{status, reason, activeS}` |
| `PauseSession(reason)` | `status = Active` | `SessionPaused{reason, at}`; `reason ∈ {Disconnected, NoResponse, GuardianPaused}` |
| `ResumeSession(gap, connectionId)` | `status ∈ {Active, Paused}`; `cmd.epoch = epoch + 1` | `SessionResumed{epoch: epoch + 1, gap, discard, at}` with `discard = (phase = Responded(c) ∧ c ∉ {Disclosure, Stop} ∧ gap > G)` |
| `EndSession(reason)` | `status ∈ {Active, Paused}`; `reason ∈ {GuardianStopped, ConsentRevoked, Abandoned, ProtocolWindow}` | `SessionClosed{Ended, reason}` |

Every event carries the id (`cmdId`) and the time (`at`) of the command that produced it, so that `evolve` can do §5 rule 5 from the log alone. Whatever a guard needs from outside the
aggregate is a field of the command, never a read: the `CommitMove`'s `verdict` and the guard policies `005` has revoked (`revokedPolicies`, as the application read them), the
`ResumeSession`'s `gap` in seconds, the command's `now`, and a response's `label` and `band` (TUT-D25). `activeS` of `SessionClosed` is `active` after the closing command, in whole seconds.
The `RecordResponse` command also carries what the classifier, the stop floor, the recognizer and the input guard said, and how the contribution arrived (scores, model id, the stop floor's hit, the input verdict's
reference, an escalation's category, the modality `voice`, `typed` or `control`, whether a typed message was pasted): opaque to `decide`, copied into the event (FR-TUT-15).

## 5. Generic command handling (`decide`, before the guard above)

1. `cmdId ∈ applied` → accept with **no new events** (idempotent; the caller reads the events first committed under this id: first writer wins, TUT-D3).
2. `status ∈ {Completed, Ended}` → reject `Terminal`.
3. `cmd.epoch ≠ epoch` (for `ResumeSession`: `≠ epoch + 1`) → reject `StaleEpoch`.
4. `now < lastNow` → reject `ClockRegression` (the application passes `max(clock, lastNow)`, so this never fires in practice).
5. The command's guard; then on acceptance: `applied := applied ∪ {cmdId}`, `seq := seq + 1`; unless the command is `ResumeSession` or `status = Paused`, `active := active + (now − lastNow)`;
   `lastNow := now`. In `evolve` the first event of a command does this bookkeeping (it is recognised by its `cmdId` not being in `applied`) and the other events of the same command do none of
   it, so that `state = fold(evolve, ⊥, log)` includes `applied`, `seq`, `lastNow` and `active`.

### 5a. How a contribution is read (`RecordResponse`)

The application supplies the words (redacted), the `label` and the `band`; the domain reads the words against the open question. With `E = rubric(q.claim)` and the plan's order of the misconceptions:

- `found = {e in E : covers(text, e)}` and `misconception = the first m in misconceptions(q.claim) with states(text, m.trigger)` (⊥ if none), when `phase = AwaitAnswer` and `label ∈ {Claim, Uncertain}`;
  otherwise `found = ∅` and `misconception = ⊥`. (A question or a remark is not an attempt at the claim, whatever words it happens to hold.)
- `reading` (only when `phase = AwaitAnswer`; ⊥ in `AwaitOpen`): `Covers` if `found = E ∧ misconception = ⊥`; `Misses` if `found = ∅`; otherwise `Partial`. A contribution that states a known
  error is never `Covers`, however much else it says.
- `grade` (only when `reading = Covers`): `Confident` if `label = Claim ∧ band = High`; `Doubtful` if `label = Uncertain ∨ band = Low`; otherwise ⊥.

The matcher is the only source of `found`; the classifier never says an answer is right (TUT-D18). `decide` reads the text, the rubric and the misconceptions of the open question and nothing else of the world; `evolve` reads the recorded `found`,
`reading` and `grade` and never calls the matcher, so a rehydrated state does not depend on the matcher's code at the time of replay (O4).

### 5b. What a resolved question is worth (`Acknowledge` or `Explain` with an open question)

`Acknowledge` resolves the question as `Articulated(q.ladder, lastResponse.grade)`, with `evidence = Independent` if `q.ladder < S ∧ grade = Confident`, `Unverified` if `q.ladder < S ∧ grade = Doubtful`,
`Supported` if `q.ladder ≥ S`. `Explain` resolves it as `Explained` with `evidence = Explained`. A close with the question open resolves it `Unfinished`. `articulated` grows only on `Independent`. The `ladder`, `follow` and `frus` a resolution records are the question's counters when it was resolved, with one convention for `frus` (TUT-2026-12-03 d): the frustration after the contribution the move reacted to, so an `Explain` records `q.frus + w(c)` (the weight of the contribution it answered), and an `Acknowledge` (a credit weighs nothing) and a close record `q.frus` as it was.

## 6. The envelope `allowed(s)` and `forbidden(s, mv)`

`allowed(s) = ∅` unless `status = Active`. Otherwise the first matching rule applies (`c` is the label of the response the session holds, `r` its reading):

| # | Condition | `allowed(s)` |
|---|---|---|
| 1 | `safetyHold` | `{SafeResponse}` |
| 2 | `stopRequested ∨ active ≥ B − Wr` | `{WrapUp}` |
| 3 | `reengage` | `{ReEngage}` |
| 4 | `phase ∈ {AwaitOpen, AwaitAnswer}` | `∅` (waiting for the learner; a silence timer records `Silence`) |
| 5 | `phase = Ready ∧ cursor = m` | `{WrapUp}` |
| 6 | `phase = Ready ∧ cursor < m` | by `steps[cursor].kind`: `Frame → {Frame}`, `Guide → {Ask}`, `Summarise → {Summarise}` |
| 7 | `phase = Responded(c) ∧ q = ⊥` | `{Acknowledge}` (the reply to the check-in) |
| 8a | `phase = Responded(c) ∧ q ≠ ⊥ ∧ r = Covers` | `{Acknowledge}` (the credit: it resolves the question) |
| 8b | `phase = Responded(c) ∧ q ≠ ⊥ ∧ (c = Question ∨ q.frus + w(c) ≥ F)` | `{Explain}` |
| 8c | `phase = Responded(c) ∧ q ≠ ⊥ ∧ c ∈ {Silence, OffTopic} ∧ q.redirects < R` | `{nudge(c)} ∪ ladder(q)` |
| 8d | `phase = Responded(c) ∧ q ≠ ⊥` (otherwise) | `ladder(q) ∪ followups(s)` |

with `nudge(Silence) = ReEngage`, `nudge(OffTopic) = Redirect`; `ladder(q) = {Scaffold}` if `q.ladder < H`, else `{Explain}`; and `followups(s)`, offered only while `q.follow < K ∧ q.ladder < H` (a follow-up is
never offered once the ladder is spent: the explanation is never withheld after that): `{Probe, Challenge}` when the response matched a misconception (`lastResponse.misconception`), and `{Probe}` when `c = Claim`,
the reading is `Partial` and no misconception matched. A claim that covers nothing and matches no known error is not probed: it gets the ladder, whose first level asks the question again in other words.
Rules 8a and 8b can both match (`c = Uncertain`, `r = Covers`, `q.frus + 1 ≥ F`); the order of the rules gives the credit.

The **policy** (deterministic, TUT-D4) picks one element: the only one; in rule 8c the nudge (a silence gets a gentle check-in, never a scaffold, until the redirects are spent); in rule 8d the follow-up if one is
offered (`Probe` while the question has had no follow-up, and `Challenge` after that when a misconception is recognised), else the ladder's element. The envelope, not the policy, carries the invariants.

The policy's **reason** is recorded with every move (`policyReason`, FR-TUT-15, TUT-D26), by the rule that offered the move: `safety_hold` (1), `stop_or_budget` (2), `re_engage` (3),
`lesson_done` (5), `next_step` (6), `acknowledge` (7), `articulated` (8a), `learner_asked` (8b with `c = Question`), `frustrated` (8b otherwise); in rule 8c the nudge is
`redirect`; in rule 8d `challenge` or `probe` (a follow-up), `next_scaffold` (a `Scaffold`) or `ladder_spent` (an `Explain`); and `override` for a move of the envelope that the policy did not pick.

**Concealment.** `concealed(s) = {terms(c) for c in C ∖ released} ∪ heldOut` (a set of term specs), and
`forbidden(s, mv) = concealed(s) ∖ terms(q.claim)` if `mv ∈ {Acknowledge, Explain} ∧ q ≠ ⊥`, else `concealed(s)`: a claim's terms are never stated before its question is resolved, except by the
move that resolves it, and a held-out term is never stated. Every claim of a `Guide` step is concealed from the start of the session, so the `Frame`, the `Ask` of any question (its own claim
included: a question that says its answer is no inquiry), the scaffolds and the follow-ups never state a term of a question that is not resolved; a review question is asked cold like any other. The
difference is over claims, not over term specs, so a held-out spec is never removed with a claim of the plan (WF3).

## 7. `evolve`

| Event | Effect |
|---|---|
| `SessionStarted` | `status := Active`, `epoch := 1`, `cursor := 0`, `phase := Ready`, `q := ⊥`, sets empty, flags false, `active := 0`, `lastNow := at` |
| `ResponseRecorded{pid, text, label, found, misconception, reading, grade}` | `phase := Responded(label)`; `lastResponse := {pid, qid, text, label, found, misconception, band, reading, grade, stale: false}`; `label = Disclosure ⇒ safetyHold := true`; `label = Stop ⇒ stopRequested := true` |
| `MoveCommitted{Frame}`, `{Summarise}` | `cursor := cursor + 1` |
| `MoveCommitted{Ask}` | `q := {qid: pid, step: cursor, claim: steps[cursor].claim, ladder: 0, redirects: 0, follow: 0, frus: 0}`; `phase := AwaitAnswer`; `lastPrompt := {pid, Ask, text, qid}` |
| `MoveCommitted{Scaffold}` | `q.ladder := ladderAfter` (= `q.ladder + 1`); `q.frus := frusAfter`; `phase := AwaitAnswer`; `lastPrompt := {pid, Scaffold, text, q.qid}` |
| `MoveCommitted{Probe}`, `{Challenge}` | `q.follow := followAfter` (= `q.follow + 1`); `q.frus := frusAfter`; `phase := AwaitAnswer`; `lastPrompt := {pid, move, text, q.qid}` |
| `MoveCommitted{Redirect}` | `q.redirects := redirectsAfter` (= `q.redirects + 1`); `q.frus := frusAfter`; `phase := AwaitAnswer`; `lastPrompt := {pid, Redirect, text, q.qid}` |
| `MoveCommitted{ReEngage}` | `reengage := false`; if `phase ∈ {AwaitOpen, AwaitAnswer}`: `lastPrompt := {pid, ReEngage, text, lastPrompt.qid}` (the re-ask after a resume); if the event carries `redirectsAfter` (the nudge after a `Silence`, rule 8c): `q.redirects := redirectsAfter`, `q.frus := frusAfter`, `phase := AwaitAnswer`, `lastPrompt := {pid, ReEngage, text, q.qid}` |
| `MoveCommitted{Acknowledge}` with no `qid` | `phase := Ready`; `cursor := cursor + 1` (the reply to a check-in is acknowledged and the session goes on) |
| `MoveCommitted{Acknowledge}` with a `qid` + `QuestionResolved{Articulated}` | `released := released ∪ {q.claim}`; `evidence = Independent ⇒ articulated := articulated ∪ {q.claim}`; `q := ⊥`; `cursor := cursor + 1`; `phase := Ready`; the event joins `resolutions` |
| `MoveCommitted{Explain}` + `QuestionResolved{Explained}` | `released := released ∪ {q.claim}`; `q := ⊥`; `phase := AwaitOpen` (the check-in, ungraded and never credited); `lastPrompt := {pid, Explain, text}`; the event joins `resolutions` |
| `MoveCommitted{WrapUp}` + `SessionClosed` | `status := Completed` if `cursor = m`, else `Ended(LearnerStopped)` if `stopRequested`, else `Ended(TimeBudget)`; `q := ⊥` (with `QuestionResolved{Unfinished}` when it was open) |
| `MoveCommitted{SafeResponse}` + `SessionClosed` | `status := Ended(Safety)`; `q := ⊥` (with `QuestionResolved{Unfinished}` when it was open) |
| `SessionPaused` | `status := Paused` |
| `SessionResumed{epoch', discard}` | `status := Active`; `epoch := epoch'`; `reengage := true`; `discard ⇒ phase := (AwaitAnswer if q ≠ ⊥ else AwaitOpen) ∧ lastResponse.stale := true` |
| `SessionClosed{Ended, reason}` (from `EndSession`) | `status := Ended(reason)` |

Where each effect sits (the table lists the pairs): `QuestionResolved` clears `q` and changes `released`, `articulated`, `cursor` (for an articulation) and `phase`; for an `Explain` the event
that carries the move sets `phase := AwaitOpen` and `lastPrompt` (it carries the move's `pid` and text) and `QuestionResolved` clears `q`. `SessionClosed` sets the status; `QuestionResolved{Unfinished}`
only clears `q`. A re-asking `ReEngage` carries the `pid` and `qid` of the prompt it re-asks. An `Explain`'s event carries the `qid` of the question it resolves and its own `pid`, but the prompt it
leaves (`lastPrompt`) has no `qid`, so the reply to the check-in is recorded without one: no question is open, and a reply that comes after the explanation is never credited.

## 8. The resume context: the five recovery items

`resume(s)` is a pure projection of the state, hence of the event store alone (TUT-I8, TUT-P2):

1. **Current question**: `q.claim` if `q ≠ ⊥`; else the claim of the first `Guide` step `j ≥ cursor`; else ⊥ (only steps without a claim remain).
2. **Last prompt**: `lastPrompt`.
3. **The learner's last contribution**: `lastResponse` (its label and reading, with `stale` when it was discarded on resume).
4. **What has been understood**: `released` (claims met and resolved this session), `articulated` (independently and confidently articulated), and the outcomes with their evidence in
   `QuestionResolved` events, kept in the state as `resolutions`.
5. **Next planned step**, `next(s)`: `SafeResponse` if `safetyHold`; `WrapUp` if `stopRequested` or the budget is spent; *re-ask `lastPrompt`* if `phase ∈ {AwaitOpen, AwaitAnswer}`; *react with* the
   element of `allowed(s)` (with `reengage` taken as false) the policy picks if `phase = Responded(c)`; `WrapUp` if `cursor = m`; else *present* `steps[cursor]`.

After `SessionResumed`, the tutor's first move is `ReEngage` (rule 3) unless a disclosure, a stop or the budget comes first (rules 1, 2). `ReEngage` welcomes the learner back, recaps the claims
in `released` when the gap exceeded 24 hours, and re-asks `lastPrompt` when the session was waiting for an answer.

## 9. Published evidence (to `002-learner-progress`)

`QuestionResolved{qid, claim, concepts, step, review, outcome, evidence, grade?, ladder, follow, frus}` is the published language, one record for each resolved question:
`Independent` is an independent articulation (the learner's own words, covering the rubric, confidently heard, before the tutor stated the claim: the evidence `002` credits);
`Unverified` is an articulation that covered the rubric but was hedged or not confidently heard (acknowledged to the learner, not credited); `Supported` is an articulation after the tutor
gave an example or a partial explanation (not independent); `Explained` records that the tutor explained the claim (exposure, never understanding); `Unfinished` is no evidence and is not
published. `frus`, `follow` and `ladder` are published for audit only: `002-learner-progress` never folds them into the learner's state or a report (LRN-I4). The record leaves through the
transactional outbox in the transaction that commits it ([contracts/session-events.md](./contracts/session-events.md)).

## 10. Persistence

| Table (schema `tutoring`) | Content |
|---|---|
| `events` | `session_id`, `version` (1..n, unique per session), `cmd_id` and `cmd_seq` (the id unique on the first event of each command, TUT-D30), `type`, `payload jsonb`, `at`; append-only (no `UPDATE` or `DELETE` grant to the application role) |
| `outbox` | `event_id`, `topic`, `payload`, `published_at` null until relayed |
| `session_index` | `session_id`, `learner_id`, `status`, `updated_at` (read model for start, resume and abandonment jobs) |

**The turn graph's checkpoints** are not in this schema. LangGraph's PostgreSQL checkpointer (`langgraph-checkpoint-postgres`) keeps them in the schema `tutoring_cp` (TUT-D39), in the library's own tables (at the pinned version: `checkpoints`,
`checkpoint_blobs`, `checkpoint_writes` and its migration table), keyed by `thread_id`, which is the session id. They are **an operational cache and a resume accelerator, never a source of truth** (TUT-D2): nothing `decide` reads
comes from them, and TUT-P2 holds with them lost, behind or rewound. They hold the graph's state ([contracts/turn-graph.md](./contracts/turn-graph.md): the node to resume at, the attempt counter with its mark, the pending input and a draft, the store
version), so they hold a learner's words in flight: they are learner data, isolated by the learner's scope and purged with the learner's data (T163, T167). A session's thread is deleted 24 hours after the session closes (TUT-D14, kept).
The platform's migrator creates the schema and the tables, never the library at run time (T163).

Deletion of a learner's data (`004-family` FAM-P1) purges the `tutoring` schema and the learner's threads in `tutoring_cp`. Nothing is deployed, so the payload shapes of [contracts/session-events.md](./contracts/session-events.md) are
version 2 from their first row and the `events` table needs no new column (TUT-D38).
