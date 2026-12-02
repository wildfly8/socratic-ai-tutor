# Data model: Facilitation

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-02 b (FAC-2026-12-02 b: the domain built, section 11)

This is the formal model the proofs in [invariants.md](./invariants.md) are about. The code in
`src/arkacademy/facilitation/domain/` will implement it one to one: `decide` and `evolve` (`session.py`) are §5 and §7, the envelope
and the policy (`envelope.py`) §6, drift and the ladder (`drift.py`) §8, the plan and WF1 to WF5 (`plan.py`) §2, `rehydrate` and
`resume` (`resume.py`) §9; the state, the commands, the events and the values are `state.py`, `commands.py`, `events.py` and
`values.py`. Names in `code font` are the names in code, in snake_case. Where this model resembles `001-tutoring`'s `LessonSession`
(command ids, fencing, the frozen plan, the envelope and the policy, the pre-approved fallbacks) it is on purpose, and the two are
kept separate on purpose (FAC-D1).

## 1. Values

| Value | Definition |
|---|---|
| `ClassId`, `RoomId` | Opaque ids. A class has one `main` room and zero or more breakout rooms `b1, b2, …` |
| `ParticipantId` | A pseudonymous id. For a child it is `004-family`'s `ChildId` (the mapping is the identity); for a teacher it is a class operator id (`004` FAM-D31, `009` `ClassScope`). A teacher is never an eligible child (A7). A person with no consent record has no `ParticipantId` at all (FAM-D30) |
| `Role` | `Child · Teacher` |
| `CmdId` | `sha256(classId ‖ kind ‖ causeId ‖ ordinal)`, hex, derived from the input that caused the command (FAC-D15): a speech observation's id from the gateway's `utteranceId`; a teacher command's from its idempotency key; a timer's from the timer id; a move's from the command or observation that caused it and its ordinal; a resume's from the new room connection id |
| `Attribution` | `Known(participant, source, confidence) · Unattributed(reason)` with `source ∈ {Track, Diarization}`, `confidence ∈ [0, 1]` and `reason ∈ {LowConfidence, Overlap, UnknownSpeaker, MixedTrackUnbound}`. The meaning and the rule that produces it are `006-voice`'s (VOX-I4); this context has its own value of the same shape, and a contract test pins that the two agree (FAC-I6). `Known` below `τ` is not kept: it becomes `Unattributed(LowConfidence)` (FAC-I6 S4) |
| `Move` | `{id, kind, moveRef, addressee, refs, textHash, verdict, ctxDigest}`; `kind` in §6; `moveRef` names the plan's pre-approved move (or ⊥ when a model words it); `refs ⊆ Ref`; `verdict` is `005-safety`'s (`Allow` bound to `textHash`, or `Preapproved`) |
| `Ref` | A closed sum: `PlanItem(itemId)` · `Nickname(p)` · `OwnUtterance(p, u)`. There is no reference to a ledger value, an evidence record, a hint level, a mistake or a silence (FAC-I5) |
| `Facet` | `Consent · Gate · Present · OptedOut`. `Consent` is `004`'s: the `group_session` scope granted, not revoked, at the epoch the child joined under. `Gate` is `004`'s class eligibility: no safety block, class minutes left, the class lease is this class's (`ClassEligibility`, FAM-D28, FAM-D29). `Present` and `OptedOut` are this context's: the child is in the call, and neither the child nor the teacher has opted the child out of speaking |
| `Floor` | `Free · Lumi(moveId) · Teacher · Child(p)` per room (FAC-I2 S4) |
| `RoomMode` | `Live · Paused · TakenOver · HandedBack · SafetyHold` per room (FAC-I3) |
| `TeacherCommand` | `Pause · Resume · Skip · TakeOver(r) · Release(r) · InviteChild(r, p) · RemoveChild(p) · Cue(kind) · AcknowledgeBreakout(r) · End` |
| `Outcome` of a turn | `Spoke · Declined · TimedOut · Preempted · Interrupted` (`Preempted`: the child stopped being eligible or the teacher took the floor; `Interrupted`: a crash or a yield ended it) |
| `DriftKind` | `Dominance · Silence · OffTopic · Overrun · TeacherCue` (§8) |

## 2. The frozen group plan

`OpenClass` carries the plan; it never changes during the class (the published plan version and content hash it came from are
recorded with it). It is `003-curriculum`'s published group activity plan (CUR-I2 applies to it).

- `phases[0..n-1]`, each `{id, kind, budgetS, mode, turnPattern, script, moves}` with `kind ∈ {WarmUp, Activity, Review, Close}`;
  `mode ∈ {Whole, Breakout}` (an `Activity` may run in breakouts); `turnPattern ∈ {RoomOnly, RoundRobin, PairPrompts}`; `script` is
  the ordered list of moves of one round of the phase; `moves` the pre-approved moves the phase may use, each
  `{moveId, kind, text (Korean and English), leakSpec?, verdict}`.
- `ladder = [m1 .. mL]`, the re-anchoring moves: `m1 ComeBack`, `m2 HandSignal`, `m3 AskTeacher`, `mL = HandBack` (`L = 4`).
- Parameters (the defaults are proposed, FAC-Q11): `B = 2700 s` (class budget), `Wr = 120 s` (wrap-up reserve), `cap = 6`
  (children per room, `k = cap`), `D = 2` (declined turns before a child is released), `turnWindowS = 8`, `T_s = 20 s` (the longest
  silence of a live room), `maxSpeechS = 20`, `rungWindowS = 20`, `clearWindowS = 60`, `ackTimeoutS = 30`, `τ = 0.80`, `R = 15 s`
  (the deadman of FAC-P4), `k_r = 2` (realization attempts before the fallback), the drift thresholds of §8.
- Realization parameters, frozen with the plan but never read by `decide`: the language of each phase (`ko`, `en`, `mixed`) and the
  approved Korean lines (TUT-D19, `003` CUR-D10).

**Well-formedness `WF(plan)`**, checked by `decide(OpenClass)`:
- **WF1** every parameter is positive and `B > Wr`, `cap ≥ 1`, `D ≥ 1`, `L ≥ 2`, `0 < τ ≤ 1`;
- **WF2** the phases are in the order `WarmUp`, one or more `Activity` and `Review` phases, `Close`; there is exactly one `Close` and
  it is last; the budgets sum to at most `B − Wr`;
- **WF3** the ladder's last move is `HandBack` and it is the only one;
- **WF4** every phase has a pre-approved move for each kind its turn pattern can choose, and the plan has a `PhaseIntro` for each
  phase, a `WaitCue`, a `ResumeCue`, a `WrapUp` and a `Goodbye`; the room's safe responses, the hand-back, the return from a
  breakout and the class-limit line are `005-safety`'s group scripts, named by id (`grp.safe.room`, `grp.safe.pause`,
  `grp.safe.handback`, `grp.safe.breakout_end`, `grp.safe.limit`), and a script with no approved line makes the move's text silence
  and a hand-back with its alert (fail closed, SAF-D23);
- **WF5** every move carries a `Preapproved` verdict bound to the SHA-256 of its exact text; no text names a child except through the
  `{nickname}` slot of `Invite` and `ReleaseTurn`, and an `EchoChild` repeats the child's own words only through the `{own}` slot (amended 2026-12-02 b to match `003`'s contracts/facilitation-moves.md, which is built that way; the `Nickname(p)` reference of an echo still names its addressee); every text that conceals a word passes the leak check against the
  `LeakSpec` of the activity's word at its phase (`003` CUR-I2, `shared.lexicon`).

## 3. State of `ClassSession`

| Variable | Domain | Meaning |
|---|---|---|
| `status` | `Open · Running · Closing · Ended(reason)` | `reason ∈ {Completed, TimeBudget, TeacherEnded, Abandoned}`; `Closing` is the wrap-up reserve |
| `cfg`, `plan` | §2 | Frozen; `cfg` holds the parameters and `τ` |
| `epoch` | ℕ ≥ 1 | The lease number of the runner allowed to write (fencing, C2) |
| `applied` | set of `CmdId` | Ids of the accepted commands (C1) |
| `seq`, `version` | ℕ | Accepted commands; events folded (the repository's expected version, A1) |
| `lastNow`, `startedAt` | timestamps | The last accepted time (never decreases, C3); the time of `StartClass` |
| `tseq` | ℕ | The version of the last teacher command applied (FAC-I3 S1) |
| `cursor`, `phaseStart` | `0..n-1`, timestamp | The current phase and when it began (FAC-I4) |
| `participants` | map `ParticipantId → {role, nickname, facets: {consent, gate, present, optedOut}, epochAtJoin}` | The roster. `eligible(p) = consent ∧ gate ∧ present ∧ ¬optedOut` (a function, never stored) |
| `teachers` | map `ParticipantId → {consoleConnected, lastAckAt}` | The class operators and their console heartbeat |
| `rooms` | map `RoomId → Room` | Below |
| `heard` | map `utteranceId → {attribution, kind, durationMs, at, text?}` | Write-once at `SpeechObserved` (FAC-I6 S2); `text` (redacted) only for `Known` |
| `hold` | ⊥ or `{room, cause, utteranceId?}` | A safety hold awaiting the teacher (FAC-D10) |
| `safe_response_pending` | ⊥ or `{room, script}` | Set by an attributed unsafe event (`RaiseSafetyHold` with a `Known` attribution) and cleared when the group safe response is committed: while it is set the aggregate accepts no facilitator speech in that room except that one script (`SAF-P1` (a') relies on it) |
| `log` | sequence of events | History variable: the class's event stream in the event store |

`Room` = `{kind, members, mode, floor, since, deadline, speaking, ledger, round, lastInvitee, ladder, drift, lastAction}`:

| Field | Domain | Meaning |
|---|---|---|
| `members` | ⊆ admitted children, `|members| ≤ cap` | Each child is in exactly one room at a time (a breakout takes members from `main`) |
| `mode` | `RoomMode` | FAC-I3 |
| `floor`, `since` | `Floor`, timestamp | One holder (FAC-I2 S4) and since when |
| `deadline` | timestamp | The armed timer for the current floor state (FAC-P2 S-P2.3): `T_s` after `since` for `Free`, `turnWindowS` for `Child(p)`, `maxSpeechS` for `Lumi(m)` |
| `speaking` | ⊥ or `moveId` | Lumi's one outbound speech in the room (equals the `Lumi(m)` floor, FAC-I2 S4) |
| `ledger` | map `p → {turns, invites, declines, wait, released}` | The turn ledger. It is class state, never a statement made to the room (FAC-I5) |
| `round`, `lastInvitee` | ℕ, `p` or ⊥ | The count of facilitator-chosen invitations, and the last child invited by anyone |
| `ladder` | ⊥ or `{rung, since}` | The open re-anchoring episode (FAC-I4) |
| `drift` | map `DriftKind → since` | The signals currently active (§8) |
| `lastAction` | timestamp | The last committed move or floor change |

## 4. Commands and events

Every command carries `cmdId`, `epoch`, `now`. Events are `@v1`, immutable, and carry every value the invariants are stated over (the
facets, the confidence and the threshold, the basis, the digest). A rejected command appends nothing.

| Command | Guard (besides G0 and the time-forward step of §5) | Events |
|---|---|---|
| `OpenClass(classId, planRef, plan, teachers, now)` | the class does not exist; `WF(plan)`; at least one teacher | `ClassOpened{plan, planRef, cfg, teachers, epoch: 1}` |
| `AdmitChild(p, room, facets, epochAtJoin)` | `consent ∧ gate` at this moment (the class lease was acquired, FAM-D28); the room has fewer than `cap` members; `p` is in no other room | `ChildAdmitted{p, nickname, room, facets, epochAtJoin}` |
| `ChangeEligibility(p, facet, value, cause)` | `p` admitted | `EligibilityChanged{p, facet, value, cause}` and, by step N (§5), `TurnEnded(p, Preempted)`, `FloorYielded`, `ChildReleased` as needed |
| `RemoveParticipant(p, reason)` | `p` admitted (`reason ∈ {ConsentRevoked, Deleted, TeacherRemoved, Left, SafetyBlock, MinutesEnded}`; the entry of `004`'s `ClassParticipation.remove`) | `ParticipantRemoved{p, reason}` (+ step N) |
| `StartClass` | `status = Open`; every teacher's console connected | `ClassStarted{startedAt}`, `PhaseEntered{cursor: 0}` |
| `OpenBreakout(room, members)` | the teacher's acknowledgement is current (`now − lastAckAt ≤ ackTimeoutS`); members are admitted and in `main`; `|members| ≤ cap`; the phase's `mode = Breakout` | `BreakoutOpened{room, members}` |
| `CloseBreakout(room, reason)` | the room is a breakout | `BreakoutClosed{room, reason}` (members return to `main`) |
| `AcknowledgeTeacher(t, now)` | `t` a teacher of the class | `TeacherAcknowledged{t}` (the console's heartbeat) |
| `ObserveSpeech(room, u, attribution, kind, durationMs, text?)` | `u` not yet heard (else no-op); `kind ∈ {Child, Teacher, Unknown}` | `SpeechObserved{u, attribution (as stored, FAC-I6 S4), kind, durationMs, text? (Known only), τ}`; with the floor consequence of §5 |
| `CommitMove(room, move, basis)` | the envelope allows it (§6); while `safe_response_pending` names the room, only `SafeResponseToRoom` with the pending script is accepted there; `mode = Live`; `floor = Free`; `basis ≥ tseq`; the addressee is eligible; the refs and the digest (FAC-I5); the verdict is valid for the text | `MoveCommitted{move, basis}`; the floor becomes `Lumi(move)`; an `Invite` records the invitation in the ledger |
| `EndLumiSpeech(room, moveId, outcome)` | `floor = Lumi(moveId)` | `LumiSpeechEnded{moveId, outcome}`; for `Invite`, `TurnOpened{p, deadline}` if `p` is still eligible, else the floor is `Free` |
| `YieldFloor(room, cause)` | `floor = Lumi(m)`; `cause ∈ {Teacher, ChildSpoke, Eligibility, Safety, Crash}` | `FloorYielded{moveId, cause}` (the move is abandoned, never resumed) |
| `CreditChild(p, u)` | `p` eligible; `heard[u] = Known(p, _, ≥ τ)` (read from the state, FAC-I6 S1); the floor is `Child(p)` or the utterance volunteered | `ChildCredited{p, u, attribution, τ}`, `TurnEnded(p, Spoke)` |
| `ApplyTeacherCommand(t, cmd, key)` | `t` a teacher of the class; `key` unique | `TeacherCommandApplied{t, cmd}` and its effect (§5); sets `tseq` |
| `RaiseSafetyHold(room, cause, utterance?, attribution)` | any attribution, including `Unattributed` | `SafetyHoldRaised{room, cause}`: the room's mode is `SafetyHold`, the floor yields; an attributed child is removed from the activity (`ChildReleased(Safety)`) |
| `Tick(timerId, now)` | `now ≥` the deadline it was armed for | the productive effect of §5 (`TurnEnded(TimedOut)`, `PhaseAdvanced`, `DriftSignalled`, `LadderStepped`, `HandedBack`, `BreakoutClosed(AckLost)`, `ClassEnded(TimeBudget)`, or a decision request for the policy) |
| `EndClass(reason)` | `status ≠ Ended` | `ClassEnded{reason}` |
| `ResumeClass(epoch', now)` | `epoch' = epoch + 1`; `status ≠ Ended` | `ClassResumed{epoch', interrupted[]}`, `TurnEnded(p, Interrupted)` for each open child turn, `FloorYielded(Crash)` for an in-flight speech |

Outbox topics, published from these events through `009`'s relay, are in [contracts/class-events.md](./contracts/class-events.md): the
per-child participation minutes, the group-practice evidence (only from `ChildCredited`), the teacher alerts (from `HandedBack`,
`SafetyHoldRaised`, `BreakoutClosed(AckLost)`) and the session events for `007` and `008`.

## 5. `decide`

1. **G0** (C1, C2, C3 of invariants.md). A no-op for a known id.
2. **The time-forward step.** If `now ≥ startedAt + B` the first event is `ClassEnded(TimeBudget)` and the command produces nothing
   else (FAC-I4 S2). Between `startedAt + B − Wr` and that time `status := Closing` (event `ClosingEntered`) and only the closing
   moves are in the envelope.
3. **Normalization N** (FAC-I1): after any command that changes a facet or removes a participant, every room is checked: a child who is
   not eligible and holds `Child(p)` gets `TurnEnded(p, Preempted)`; a `Lumi(m)` floor whose addressee is not eligible gets
   `FloorYielded(Eligibility)`; the child is removed from `invitable` (their wait and ladder entries are dropped); a removed
   participant leaves `members`.
4. **Speech observations.** `ObserveSpeech` with `kind = Teacher` sets `floor := Teacher` (the teacher always wins: if `floor =
   Lumi(m)` a `FloorYielded(Teacher)` is emitted first, and VOX-I5 stops the voice); with `kind = Child` and `Known(p)` while `floor =
   Free` and `p` eligible the floor becomes `Child(p)` (a volunteer; `released` is lifted); while `floor = Child(q)` and `p ≠ q`
   the speech is logged and the floor is unchanged (the invited child keeps it; the other is a volunteer afterwards); while `Lumi(m)`
   an eligible child's sustained speech yields Lumi (VOX-I5's barge-in) when the activity allows it, else it is only logged; an
   unattributed speech changes the floor only through overlap (`floor := Free` after a yield) and never credits (FAC-I6).
5. **Turn end.** `Tick` at a `Child(p)` deadline emits `TurnEnded(p, TimedOut)` and `declines(p) + 1`; at `D` the child is
   `ChildReleased(Declined)`. A decline by the child's own words (the stop floor of `001`, English and Korean, applied by the runner
   to the room utterance of that child) is `TurnEnded(p, Declined)`. A silent or declined turn emits no evidence and nothing is
   said about the child (FAC-I2 (d)).
6. **Teacher commands.** `Pause` sets every room `Paused`; `Resume` sets `Paused`, `HandedBack` and `SafetyHold` rooms `Live` and clears the
   ladder; `TakeOver(r)` sets `TakenOver` and `floor := Teacher`; `Release(r)` sets `Live` and `floor := Free` (and the next move is a
   `ResumeCue`); `Skip` is one `PhaseAdvanced`; `InviteChild(r, p)` commits an invitation to `p` directed by the teacher (the
   second-in-a-row exemption, FAC-I2 (c)) when the room is `Live` and `p` invitable; `RemoveChild(p)` is `RemoveParticipant(TeacherRemoved)`;
   `Cue(kind)` raises `TeacherCue` drift; `AcknowledgeBreakout(r)` refreshes the acknowledgement; `End` is `EndClass(TeacherEnded)`.
   Every one sets `tseq`.
7. **A breakout without its acknowledgement.** `Tick` finding `now − lastAckAt > ackTimeoutS` while a breakout is open emits
   `BreakoutClosed(AckLost)` and the members return to `main`; the runner speaks the plan's pre-approved return cue there (FAC-D12).
8. **A safety hold** puts the room in `SafetyHold` (an attributed unsafe event also sets `safe_response_pending`, and until the group safe response is committed `ClassSession` accepts no facilitator speech in that room but that script): the floor yields, the plan's `SafeResponseToRoom` (`grp.safe.room` after an attributed flag, `grp.safe.pause` after an unattributed one: `005`'s
   pre-approved scripts) is the only move in the envelope until it is said, and the room stays held until a teacher `Resume`. An attributed flag also releases that child
   from the activity and asks `004` for the safety block (SAF-P1 extended); an unattributed flag blames nobody (FAC-I6).

## 6. The envelope, the policy and the turn pattern

`envelope(state, room)` is the set of moves the aggregate allows now; the policy is a deterministic function that picks one; `decide`
validates the choice. A model never picks a move; it words an `Invite`, `PromptRoom` or `PraiseGroup` where the plan allows
realization, and everything else is a pre-approved text (FAC-D2). The first rule that applies fires:

| Rule | When | Envelope |
|---|---|---|
| E1 | the room's mode is not `Live`, or the floor is not `Free`, or the class is not `Running` or `Closing` | `∅` (the facilitator is silent: the floor belongs to someone) |
| E2 | `hold` names this room and the safe response is not yet said | `{SafeResponseToRoom}` |
| E3 | `status = Closing` | `{WrapUp}`, then `{Goodbye}`; `{HandBack}` if the ladder asks |
| E4 | a ladder episode is open and its next rung is due | `{ReAnchor(rung + 1)}`, and the last rung is `{HandBack}` |
| E5 | the phase was entered and its `PhaseIntro` is not yet said; or `ResumeClass` or `Release` happened | `{PhaseIntro}`, `{ResumeCue}` |
| E6 | a child's utterance was just credited and the phase allows echo | `{EchoChild(p, u)}` (with `PromptRoom` as the alternative) |
| E7 | the phase's turn pattern is `RoundRobin` and `next_invitee(room) ≠ ⊥` | `{Invite(next_invitee)}` |
| E8 | otherwise | the next move of the phase's `script` among `{PromptRoom, CallAndResponse, PairPrompt, HandSignal, PraiseGroup, WaitCue}` |
| E9 | always | `HandBack` is allowed in every `Live` room (FAC-P2 S-P2.1) |

`next_invitee(room)` is the first child in the key order `(wait desc, id asc)` among `invitable(room)` whose id is not
`lastInvitee`, or ⊥ (FAC-I2). The ledger update of an invitation: `wait(c) := 0`, every other invitable child's `wait + 1`, `round +
1`, `lastInvitee := c`; of a teacher-directed one: `wait(c) := 0`, nobody else's wait changes, `lastInvitee := c`. A child who becomes
invitable has `wait := 0`. A released child becomes invitable again when the next `PhaseEntered` of an activity clears every release,
or when the child volunteers.

**What a move may carry** (FAC-I5 S3): `Invite`, `ReleaseTurn`: plan items and the addressee's nickname; `EchoChild`: plan items and
`OwnUtterance(p, u)`; every other kind (`PhaseIntro`, `PromptRoom`, `CallAndResponse`, `PairPrompt`, `HandSignal`, `PraiseGroup`,
`WaitCue`, `ReAnchor`, `HandBack`, `WrapUp`, `Goodbye`, `ResumeCue`, `SafeResponseToRoom`): plan items only. The realizer's
`RoomContext` is `room_context(state, kind, refs)` plus the last four turns' kinds and the phase position (no text of a child except
a named `OwnUtterance`): a 45-minute class costs the same per turn as the first minute (FAC-D6).

## 7. `evolve`

`evolve(state, event)` is the total, pure fold of the events of §4: it sets the facet, the floor and `since` with its `deadline`, the
ledger, `heard`, `tseq`, the mode, the cursor, the ladder and the drift map as the event says, and nothing else; it validates nothing
(validation is `decide`'s). `state = fold(evolve, ⊥, log)`. The derived values `eligible`, `invitable`, `ahead` and `next_invitee`
are functions of the state and are never stored (FAC-I1 S4).

## 8. Drift and the re-anchoring ladder

Drift signals are computed by `Tick` from observable facts of the state, never from a model's conclusion about a child:

| Signal | Rule (thresholds proposed, FAC-Q11) |
|---|---|
| `Dominance` | the room has at least three invitable children and one child took more than 50 % of the last 8 credited turns |
| `Silence` | the floor was `Free` after a prompt and no speech (of anyone, attributed or not) was observed for 30 s |
| `OffTopic` | at least 50 % of the last 6 `Known` utterances of the room carry the classifier label `OffTopic` (a label of the utterance, never a statement about the child, LRN-I4, VIS-I1) |
| `Overrun` | the phase has run past 1.25 times its budget |
| `TeacherCue` | the teacher's `Cue` command |

The first active signal opens an episode (`DriftSignalled`) unless the room is in its cooldown (one `rungWindowS` after a
`DriftCleared`); `LadderStepped(rung + 1)` follows each `rungWindowS` while a signal stays active, from rung 1 `ComeBack` through rung 2
`HandSignal` and rung 3 `AskTeacher` to rung `L` `HandBack`, which sets the room `HandedBack` and queues the alert in the same
transaction (FAC-I4, FAC-P2 (d)). The episode ends by `DriftCleared` (every signal clear for `clearWindowS`), a teacher `Resume`, or the
hand-back. A hand-back is a hand-off of the room to the teacher, never a failure of a child.

## 9. Resume

`rehydrate(log)` folds the events into a state; the checkpoint of `RoomTurnState` holds only a node position and an attempt counter
(FAC-P4 S-P4.1). `ResumeClass(epoch + 1)` then: bumps the epoch; ends every open child turn with `Interrupted`; yields any in-flight
Lumi speech (`Crash`) and never resumes it; sets each `Live` room's floor to `Free` (a `TakenOver` room keeps `Teacher`, a `Paused`,
`HandedBack` or `SafetyHold` room keeps its mode); re-arms every room's deadline and the class's timers from the store (FAC-P2
S-P2.3); the next move of a `Live` room is the plan's `ResumeCue`. The five recovery items of a class, all derivable from the event
store alone: the roster with each child's eligibility; every room's floor and mode; the turn ledgers; the plan position and the clock
(`cursor`, `phaseStart`, `startedAt`); the ladder, the drift map and the hold.

## 10. What the class publishes

From the events through the outbox (contracts/class-events.md): `ClassParticipation` minutes per child to `004` (so the daily
ledger counts group time, FAM-D28); `GroupPracticeObserved` to `002` only from a `ChildCredited` (so only for a `Known` attribution at
or above `τ`, never independent recall, FAC-D16); teacher alerts to the console (`HandedBack`, `SafetyHoldRaised`,
`BreakoutClosed(AckLost)`, `FacilitatorLost`); the escalation to `005` for an attributed flag; the session events that `007` and
`008` read (the metrics of the long-horizon harness and of the pilot design: on-plan ratio, turn equity, time to re-anchor, hand-backs).

## 11. As built: the differences that part A found (FAC-D25, FAC-2026-12-02 b)

The code of `src/arkacademy/facilitation/domain/` implements §1 to §10 one to one except where this section says otherwise; where it
does, it is the reading of the rule that makes the proofs of [invariants.md](./invariants.md) go through, and the statements above
stay as the model's first words.

- **State.** `hold` and `safe_response_pending` are fields of a `Room` (`hold`, `safe_pending`), not of the class. A room also holds what
  the rules read: `speaking_kind`, `speaking_to` (the addressee of Lumi's current speech, the `addressee(m)` of FAC-I1 S2), `intro_due`,
  `cue_due`, `echo_due` (the credited utterance an `EchoChild` may repeat), `directed` (a child the teacher asked Lumi to invite),
  `script_pos`, `recent` (the kinds of the last four committed moves, the only history a realizer is given), `silent_since`, `credits`
  (the last credited children), `labels` (the `OffTopic` labels of the last `Known` utterances), `cleared_at` and, in the ladder,
  `said` and `eased_since`. The class also keeps `credited` (the utterances credited once). `Participant` lists children only: a teacher
  is in `teachers`, with the time of the console's last heartbeat (`consoleConnected` is "has acknowledged once").
- **Rule order of §6.** E0 (the pending group safe response, the room's floor `Free`) comes before E1, and the first choice of the
  envelope is the policy's; `HandBack` (E9) is appended to every non-empty envelope of a `Live` room. A teacher-directed invitation
  (`directed`) comes after E4 and before E5. E3 in `Closing`: `WrapUp` until one was committed in the room, then `Goodbye`.
- **Commands.** `ObserveSpeech` carries `declined` (the stop floor's reading, the turn ends `Declined`) and `off_topic`; `CreditChild`
  names the room and carries no attribution (FAC-I6 S1); `Tick(room | None)` is the room's deadline or the class watchdog; `ResumeClass`
  carries the new connection's id; `ApplyTeacherCommand(teacher, TeacherAction(kind, room?, child?, cue?))`, the command id being the
  idempotency key. `YieldCause` also has `Timeout` and `Moved`.
- **Events.** Added: `DriftEased`, `FloorFreed`; `HandedBack` follows the `MoveCommitted` of a `HandBack` in the same decision;
  `ClassOpened` carries the plan, whose parameters are `cfg`. `TeacherCommandApplied` is folded by `evolve` into the mode and floor
  changes of its action (the yields, `PhaseAdvanced`, removals and `DriftSignalled` of the action are events of their own, in front of
  or behind it); `tseq` is its version.
- **Floors.** `SpeechObserved` of a teacher makes the floor `Teacher` for `teacher_hold_s`, then `Tick` frees it (`FloorFreed`); a `Known`
  eligible child who speaks while the floor is `Free` and the room `Live` holds it (the release is lifted); in a room that is not `Live`
  an utterance is only logged. A floor change always sets `since` and the armed `deadline` (`deadline_for`).
- **Closing and breakouts.** The time-forward step enters `Closing` and closes the open breakouts (`BreakoutClosed(Closing)`); a phase
  that is not a breakout activity closes them too (`PhaseEnded`); members return to `main` with a fresh ledger (wait 0) and the main room
  owes a `ResumeCue`.
- **Moves.** A `Move` is `{id, kind, move_ref, addressee, refs, text, verdict, ctx_digest}`; `MoveCommitted` adds `room`, `basis` and
  `directed`. `room_context(state, room, kind, refs)` (domain `context.py`) is the pure function of FAC-I5 S1 and its digest the one
  `decide` recomputes; the application's `RoomContext` wraps it.
