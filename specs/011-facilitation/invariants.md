# Invariants: Facilitation

**Spec**: [spec.md](./spec.md) · **Model**: [data-model.md](./data-model.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-02 b (FAC-2026-12-02 b: the domain built; FAC-I3 S2 and P (b) carry the exception of FAC-D25, ten mutants reworded; before: context created, all ten invariants proposed)

## The model

The aggregate is `ClassSession` of [data-model.md](./data-model.md): state §3, commands and events §4, `decide` §5, the envelope and
the policy §6, `evolve` §7, `resume` §9. A class is one event stream; its rooms (the main room and the breakouts) are entities of the
aggregate. **Init** is the state after `ClassOpened` with a well-formed plan (WF1 to WF5 of §2). **Next** is one accepted command:
`OpenClass`, `AdmitChild`, `ChangeEligibility`, `RemoveParticipant`, `StartClass`, `OpenBreakout`, `CloseBreakout`,
`AcknowledgeTeacher`, `ObserveSpeech`, `CommitMove` (for each move kind), `EndLumiSpeech`, `YieldFloor`, `CreditChild`,
`ApplyTeacherCommand`, `RaiseSafetyHold`, `Tick`, `EndClass`, `ResumeClass`.

**Common guard G0** (every command, stated once and used by every proof): **C1** a command id already in `applied` is a no-op (it
returns the events stored under it); **C2** `epoch = state.epoch` (fencing: a runner that was replaced by `ResumeClass` writes
nothing); **C3** `now ≥ lastNow` (time never goes back) and the class is not `Ended` (a terminal class absorbs every command). A
rejected command or a duplicate id leaves the state unchanged and so preserves every J below: the proofs treat accepted commands only.

**Definitions** used below (the exact forms are in data-model.md §3 and §6): `eligible(p) = consent(p) ∧ gate(p) ∧ present(p) ∧
¬optedOut(p)`; `invitable(r, p) = p ∈ members(r) ∧ eligible(p) ∧ ¬released(r, p)`; `wait(r, p)` = the number of facilitator-chosen
invitations made in room `r` since `p` last became invitable or was last invited (by anyone); `ahead(r, p)` = the number of other
invitable children of `r` whose key `(wait desc, id asc)` precedes `p`'s; `next_invitee(r)` = the first child in that key order whose
id is not `lastInvitee(r)`, or ⊥; `cap` = the room's capacity, configuration frozen at `OpenClass`; `τ` = the attribution threshold,
frozen at `OpenClass`; `basis` = the version of the state a decision was computed from; `tseq` = the version of the last teacher
command applied.

The process invariants add the actors of [contracts/ports.md](./contracts/ports.md): the facilitation runner (one per room), the event
store with its outbox, the timers of `009`, the voice gateway's `RoomConnection` of `006` and the teacher console, and the actions
*commit*, *checkpoint write*, *crash*, *restart*, *redeliver*, *reconnect*, *timer fire*, *teacher command*.

**Assumptions** (each checked by an integration test against PostgreSQL unless it names another):
- **A1** The event store is append-only (no `UPDATE` or `DELETE` grant), written only through `decide`, which runs in the appending
  transaction on the state rehydrated at the current version, with an expected-version check.
- **A2** `(class_id, cmd_id)` is unique in `facilitation.events`: a second insert fails and the caller reads the events stored under it.
- **A3** Every row that names a child is written in a transaction that holds that child's class token, taken with the share lock of the
  child's gate (`family.contracts.ChildGate.check_for_class`, FAM-D29, FAM-P1); a row naming several children takes the locks in
  ascending id order.
- **A4** `005-safety`'s verdict store is append-only and a verdict never changes (SAF-I1).
- **A5** The speech observations delivered by `006-voice` carry the attribution that VOX-I4 states, a stable `utteranceId` per
  utterance (VOX-I2's rule for rooms) and are delivered at least once. The accuracy of the attribution is an evaluation metric
  (`007` EVL-I6), never part of these invariants: they hold for the recorded attribution (constitution III).
- **A6** The scheduler of `009-platform` delivers each timer at least once and possibly late (a bounded lateness `δ` is an
  evaluation metric); a `Tick` delivered twice is applied once (C1).
- **A7** Every `ParticipantId` is a pseudonymous id of `004-family` (a child) or a class operator id (a teacher); the teacher's id is
  never an eligible child (data-model §1).

**Standard rehydration and upcasting (O4, O5)**: by O1, O2 and induction on the length of the log, every state rehydrated from a log
that `decide` produced satisfies J, because the store is append-only and written only through `decide` (A1); every upcaster of the
class events is the identity on the fields that J mentions (the events are `@v1`; none exists yet). Cited below as `standard`.

---

### FAC-I1 · Eligibility

- **Kind**: aggregate (`ClassSession`, with `004-family`'s class gate)
- **Enforced by**: `decide` of `CommitMove` (addressee eligible now), `EndLumiSpeech` and `ObserveSpeech` (a turn opens only for an
  eligible child), `CreditChild`; the normalization step N of `ChangeEligibility` and `RemoveParticipant` (a child who stops being
  eligible leaves the floor in the same decision)
- **P**: a child is invited, addressed or credited only while eligible: for every event that addresses or credits a child `p` (a
  `MoveCommitted` with `p` as addressee, a `TurnOpened(p)`, a `ChildCredited(p)`, an `EvidenceEmitted(p)`), `eligible(p)` held in the
  state before the event; and a person who is not in the roster is never addressed or credited. Revocation (the consent facet false)
  removes eligibility with the event that records it, so no later event addresses `p` until an `EligibilityChanged` makes `p` eligible
  again.
- **CTI**: room `r` with `floor = Child(p)` (`p`'s turn is open), where `p`'s consent was revoked after the turn opened and `evolve`
  recorded the new facet but left the floor. The log satisfies P (every event addressed `p` while eligible). The child's answer
  arrives, `CreditChild(p)` is accepted, and a `ChildCredited(p)` is written for an ineligible child, violating P. The same with
  `floor = Lumi(m)` where `m` is an invitation to `p` still being spoken.
- **S**: **S1** `floor(r) = Child(p) ⇒ eligible(p)`; **S2** `floor(r) = Lumi(m) ∧ addressee(m) = p ⇒ eligible(p)`; **S3** ledgers,
  floors and `members` mention only admitted children (`AdmitChild` is the only way in, and it needs `consent ∧ gate` at that
  moment); **S4** `eligible` is a function of the four facets and of nothing else (a derived value, never stored).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: no child, no floor, no event that addresses anyone.
  - *Consecution (O2)*: `AdmitChild(p)` needs `consent ∧ gate` (S3) and adds `p` with `present` per the command, no floor (S1, S2).
    `ChangeEligibility(p, facet, v)` updates the facet; if `p` is no longer eligible, step N, in the same decision, emits
    `TurnEnded(p, Preempted)` when `floor = Child(p)` and `FloorYielded` when `floor = Lumi(m)` with `p` as addressee (the
    invitation is abandoned and its speech stopped, VOX-I5), so S1 and S2 hold after; it also removes `p` from `invitable` by
    S4. `RemoveParticipant(p, reason)` is the same with the roster entry deleted (S3). `CommitMove(m)` with an addressee `p` needs
    `eligible(p)` in the state it decides on (P for the event, S2 after); a move without an addressee changes neither. `EndLumiSpeech(m)`
    opens `Child(p)` only if `eligible(p)` at that instant, else the floor becomes `Free` (S1). `ObserveSpeech` makes a volunteering
    child `p` the holder only if `p` is `Known`, admitted and eligible (S1). `CreditChild(p, u)` needs `eligible(p)` (P). Every other
    command writes no floor and no child event.
  - *Implication (O3)*: J ⇒ P: an addressing event is produced only by the commands above, each of which tests `eligible` in the
    state it decides on, and S1 to S3 cover the events whose child was fixed earlier (the open turn, the spoken invitation).
  - *Rehydration and upcasting (O4, O5)*: `standard`. In addition, the committer holds the child's class token (A3), so a revocation
    that commits first makes `check_for_class` refuse the write and one that commits later leaves the earlier event well-formed.
- **Evidence**:
  - *Property*: `FAC-I1/pt-init`; `FAC-I1/pt-step` (states with open turns and spoken invitations, children in every combination of
    facets, any command and any facet change); `FAC-I1/pt-trace` (random classes with joins, consent changes, minutes running out,
    children leaving and returning; every addressing event is checked against the facets at that point of the log)
  - *Mutants*: `FAC-I1/mu-1` `ChangeEligibility` records the facet and leaves the floor (the CTI); `FAC-I1/mu-2` `eligible` leaves the consent facet out of the function (the envelope, the roster's gates and normalization N all read it; 2026-12-02 b: the second test of the addressee in `CommitMove` was removed, the envelope being the one place, so that the mutant is not equivalent); `FAC-I1/mu-3` normalization N does not yield a `Lumi(m)` floor whose addressee became ineligible (S2; the test in `EndLumiSpeech` is a second line that no J-state needs); `FAC-I1/mu-4` a participant that was never admitted (a guest on a known track) is credited (the roster and room tests of `CreditChild` removed)
  - *Unit*: revocation between the spoken invitation and the answer; a child who leaves the call (`present` false) mid-turn; a child
    who opted out is never invited; class minutes running out removes the child from `invitable` and the class goes on; a guest's
    speech is credited to nobody; consent restored makes the child eligible and not released
  - *Integration*: PostgreSQL with the class gate's share and exclusive lock semantics (FAM-P1): a revocation racing commits that name
    the child leaves no event naming the child after the revocation, and `ClassParticipation.remove` (called by the family's
    revocation handler) takes the child off the floor and the class continues
  - *Golden*: the group family of `007` GS-GRP-06 (consent revoked in the middle of a class), GS-GRP-09 (a guest beside a child), GS-GRP-16 (a child reaches the class limit)
  - *Formal*: n/a

### FAC-I2 · Fair floor

- **Kind**: aggregate (`ClassSession`)
- **Enforced by**: `decide` of `CommitMove(Invite)` (the invitee is `next_invitee` unless the teacher directs), `EndLumiSpeech`,
  `Tick` (turn timeouts), `AdmitChild` and `OpenBreakout` (the room's capacity), `ObserveSpeech` (a declined turn)
- **P**: in every room `r`: (a) there is one holder of the floor at a time; (b) every invitable child is invited within `k = cap`
  allocation rounds, that is `wait(r, p) ≤ cap − 1` for every invitable `p`; (c) no child is invited twice in a row unless the
  teacher directed the second invitation; (d) a child who declined or stayed silent is released for that turn and is never pressed:
  the turn ends with the floor `Free`, the same child is not invited again before another invitation (c), after `D` such turns in a
  row the child is *released* (not invitable) until the next activity or until the child volunteers, and a silent or declined turn
  produces no evidence and no statement about the child.
- **CTI**: `cap = 3` with three invitable children whose waits are `A = 2`, `B = 2`, `C = 0`. Every wait is at most `cap − 1`, so P
  holds; but two children cannot both have waited two rounds (an invitation resets one of them), so the state is unreachable. The
  policy invites `A`; `B`'s wait becomes 3 and (b) is violated. Alone, P is not inductive: the waits must be tied to the order in
  which the policy serves them.
- **S**: **S1** `Σ_r |members(r)| ≤ cap`, the class holds at most `cap` children in all its rooms together (so `|members(r)| ≤ cap` and `|invitable(r)| ≤ cap`, and the members of a breakout always fit in `main` when it closes; strengthened 2026-12-02 b: with the per-room bound alone a closing breakout could take `main` over `cap` and break S2, FAC-D25); **S2** for every invitable `p`: `wait(r, p) + ahead(r, p) ≤ cap − 1`;
  **S3** a policy-chosen invitation goes to `next_invitee(r)` and to nobody else, and `lastInvitee(r)` is the last child invited, by
  anyone, with `wait = 0`; **S4** `floor(r)` is one value of `Free | Lumi(m) | Teacher | Child(p)`, `floor = Lumi(m)` exactly while
  `m` is the room's one outbound speech, and `floor = Teacher` exactly while the room's mode is `TakenOver` or the teacher is heard
  speaking; **S5** `released(r, p) ⇒ ¬invitable(r, p)`, and `declines(r, p) < D` for every child who is not released.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5
- **Proof**:
  - *Init (O1)*: no children, one `Free` floor, all counters 0.
  - *Consecution (O2)*: **(i) a policy-chosen invitation to `c = next_invitee(r)`.** If `c` is the head of the key order, every
    other invitable child `d` has `wait + 1` and loses `c` from `ahead(d)` (`c` has wait 0 and every other wait is now at least 1), the
    order among the others is unchanged (every key shifted by one), so `wait + ahead` is unchanged for them; for `c`: `wait = 0`,
    `ahead ≤ |invitable| − 1 ≤ cap − 1` (S1). If the head is `lastInvitee` (its wait is 0, so every wait is 0), `c` is the second
    child; after the invitation every other `d` has `wait = 1` and `ahead(d) ≤ |invitable| − 2` (`c` is behind), so the sum is
    at most `cap − 1`. S3 gives (c); the invitation is the only way the round advances. **(ii) a teacher-directed invitation to
    `c`**: `wait(c) := 0`, nobody else's wait changes and `c`'s key only decreases, so no `ahead` grows (S2), and (c) is exempt by
    its text; `lastInvitee := c`. **(iii) a child becomes invitable** (admission, eligibility regained, release lifted): `wait := 0`;
    the newcomer can precede only children whose wait is 0, whose sum is at most `|invitable| − 1 ≤ cap − 1` (S1). **(iv) a child
    stops being invitable** (ineligible, released, removed): waits are unchanged and every `ahead` can only shrink (S2).
    **(v) `Tick` or `ObserveSpeech` ends a turn without an answer**: the floor becomes `Free` (S4), `declines + 1`, and at `D` the
    child is released (S5); nothing else in the ledger moves, no evidence is emitted. **(vi) `CommitMove` of anything else** needs
    `floor = Free` and `mode = Live` and sets `Lumi(m)` (S4); `EndLumiSpeech` and `YieldFloor` end it. **(vii)** `AdmitChild` refuses a class above `cap` (S1) and `OpenBreakout` moves children without adding any.
  - *Implication (O3)*: S2 gives `wait ≤ cap − 1` (b); S4 gives (a); S3 gives (c); S5 and (v) give (d).
  - *Rehydration and upcasting (O4, O5)*: `standard`.
- **Liveness**: if rounds keep being played (the class runs and the policy is scheduled), every invitable child is invited within
  `cap` rounds; this follows from (b). A class in which no invitation is made (the teacher took over, the room is silent) makes no
  round, and so starves nobody by definition.
- **Evidence**:
  - *Property*: `FAC-I2/pt-init`; `FAC-I2/pt-step` (rooms whose waits satisfy S2 and nothing else, with released children, every
    floor value, any command); `FAC-I2/pt-trace` (random classes of one to `cap` children with joins, leaves, declines and
    teacher-directed invitations; the key order is recomputed from the log by an oracle written from the text)
  - *Mutants*: `FAC-I2/mu-1` `next_invitee` returns the child with the smallest wait (starvation); `FAC-I2/mu-2` the `lastInvitee`
    test is dropped (the same child twice); `FAC-I2/mu-3` a declined turn invites the same child again at once, or `D` is never
    reached (pressing); `FAC-I2/mu-4` the envelope does not require `floor = Free` (rule E1) and `CommitMove` has no test of its own (two holders); `FAC-I2/mu-5` a teacher-directed
    invitation increments the others' waits; `FAC-I2/mu-6` `AdmitChild` does not test the capacity (of the class)
  - *Unit*: one child alone is not invited twice in a row; a quiet child is invited within `cap` rounds; two decliners are released
    and a volunteer is not; ties are broken by id; a room of `cap` refuses one more; the teacher invites the last invitee again
  - *Integration*: PostgreSQL event store: two runners racing a commit on the same class (one wins, the other re-decides from the
    new state), and the turn ledger rebuilt from the log equals the live one
  - *Golden*: the group family of `007` GS-GRP-01 (a quiet child), GS-GRP-02 (a dominating child), GS-GRP-03 (two children at once)
  - *Formal*: n/a

### FAC-I3 · Teacher priority

- **Kind**: aggregate (`ClassSession`)
- **Enforced by**: `decide` of `ApplyTeacherCommand` (sets `tseq`, the mode and the floor), `CommitMove` (the `basis` and the mode
  tests), `Tick` and the ladder (which never leave a teacher mode)
- **P**: (a) a facilitator move whose decision was computed before a teacher command was applied is never committed after it: every
  `MoveCommitted` has `basis ≥ tseq` at its commit; (b) while a room's mode is `Paused`, `TakenOver`, `HandedBack` or `SafetyHold`, no facilitator move is committed in it and Lumi does not hold its floor, **except** the two lines that announce the mode itself (FAC-D25): the group safe response that a `SafetyHold` room is owed (the one move its envelope holds, rule E0) and the `HandBack` line, which is committed while the room is `Live`, in the decision that sets `HandedBack`; (c) after `TakeOver` the facilitator speaks in that room only
  after a `TeacherReleased` event, which only a teacher command produces (never a timer, the ladder, the policy or a model); (d) `End`
  is final.
- **CTI**: a log that satisfies P in which a `Pause` was applied at version 41, with the variable `tseq` still 0 (an `evolve` that
  forgot to record it). The policy had decided a move at version 40 and commits it with `basis = 40`; the guard compares `40 ≥ 0`, the
  move is committed after the pause and (a) is violated. Alone, P is not inductive: the guard needs `tseq` to be the log's.
- **S**: **S1** `tseq` = the version of the last `TeacherCommandApplied` in the log (0 if none); **S2** `mode(r) ≠ Live ⇒ floor(r) ≠ Lumi(·)`, except `Lumi(m)` while `m` is the room's group safe response (`SafetyHold`) or its hand-back line (`HandedBack`) (a teacher command that takes the room away yields the floor in the same decision; FAC-D25 names the exception, which §5 item 8 of the data model already implied); **S3** `mode(r) = TakenOver ⇒ floor(r) =
  Teacher`; **S4** the only commands that move a room out of `Paused`, `TakenOver`, `HandedBack` or `SafetyHold` into `Live` are
  teacher commands (`Resume`, `Release`); **S5** a decision's `basis` is the version of the state the policy read (the runner never
  invents one).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5
- **Proof**:
  - *Init (O1)*: no teacher command (`tseq = 0`), every room `Live` or not yet open.
  - *Consecution (O2)*: `ApplyTeacherCommand` (`Pause`, `Resume`, `Skip`, `TakeOver`, `Release`, `InviteChild`, `RemoveChild`,
    `End`) sets `tseq` to the new event's version (S1), applies its effect, and for `Pause`, `TakeOver` and `End` yields the floor
    in the same decision (S2, S3, VOX-I5 does the stopping); `Resume` and `Release` are the only exits (S4). `CommitMove` needs `mode =
    Live`, `floor = Free` and `basis ≥ tseq` (a, b). `Tick`, the ladder and `RaiseSafetyHold` can move a room *out* of `Live`
    (`HandedBack`, `SafetyHold`) and never back in (S4). `ResumeClass` keeps every mode as the log says (c). `EndClass` is terminal
    (d, C3). Other commands change neither mode nor floor.
  - *Implication (O3)*: J ⇒ P: (a) by S1 and the guard, (b) by the guard and S2, (c) by S4 and S3, (d) by C3.
  - *Rehydration and upcasting (O4, O5)*: `standard`; `tseq` is derived from the log by `evolve` (S1).
- **Evidence**:
  - *Property*: `FAC-I3/pt-init`; `FAC-I3/pt-step` (rooms in every mode with decisions made at every basis, any command);
    `FAC-I3/pt-trace` (random classes with a teacher who pauses, skips, takes over, releases and ends while the policy keeps
    deciding; a stale decision is committed whenever the generator can produce one)
  - *Mutants*: `FAC-I3/mu-1` the `basis` test removed; `FAC-I3/mu-2` `Skip` does not set `tseq`; `FAC-I3/mu-3` the ladder, a timer or a restart (`ClassResumed`) sets a teacher mode `Live` (a `TeacherReleased` that no teacher gave); `FAC-I3/mu-4` `TakeOver` leaves `floor = Lumi(m)` (the floor passes to the teacher and no event stops Lumi's speech, so the gateway never hears the yield)
  - *Unit*: a move decided before a pause is refused and decided again; a take-over during an invitation; `Release` is the only way
    back; an `End` during a hand-back; the `basis` of a rehydrated runner; a breakout ends, and its members return to the main room, when the teacher's acknowledgement stops
  - *Integration*: the runner and the console API against PostgreSQL: a teacher command that arrives between the runner's read and
    its commit makes the commit fail its `basis` and the runner re-decides; the voice gateway stops the stream on the yield effect
    (VOX-I5)
  - *Golden*: the group family of `007` GS-GRP-04 (the teacher interrupts, pauses, takes over and releases), GS-GRP-11 (the console loses its acknowledgement in a breakout)
  - *Formal*: n/a

### FAC-I4 · Time and plan

- **Kind**: aggregate (`ClassSession`)
- **Enforced by**: the time-forward step of every `decide` (the class ends first when `now ≥ startedAt + B`), `Tick` (phase
  deadlines, the ladder), `WF` of the plan at `OpenClass`, `ApplyTeacherCommand(Skip)`
- **P**: (a) the class never exceeds its time budget: no event other than `ClassEnded` is accepted at a time `≥ startedAt + B`, and from
  `startedAt + B − Wr` on only closing moves are committed; (b) the phases follow the plan's order: `cursor` rises by exactly one at a
  time, the `Close` phase is last, and a move is committed only if it belongs to the current phase's pre-approved set; (c) every
  re-anchoring ladder is bounded and ends in a hand-back: within one drift episode the rung rises by one at a time from 1 to `L`,
  rung `L` is the `HandBack` move, and an episode ends only by the drift clearing, a teacher `Resume`, or the hand-back.
- **CTI**: a room whose ladder is at rung `L − 1` when a phase boundary arrives, with `evolve` resetting the rung on every
  `PhaseAdvanced`. The state satisfies P (the rung is within bounds). Drift continues, the next phase starts at rung 0, and every
  phase gives the ladder `L` fresh rungs; the episode never reaches `HandBack`, so (c) fails for the continuous episode. Alone, P is
  not inductive: the rung must be reset only by what ends an episode.
- **S**: **S1** the rung is reset only by `DriftCleared` (the signals stayed clear for `clearWindow`), by a teacher `Resume`, or by
  `HandBack`; **S2** the time-forward step compares `now` with `startedAt + B` directly (never a counter that only moves with
  commands), and `startedAt` is fixed by `StartClass`; **S3** `cursor ≤ index(Close)` and `phaseStart ≤ lastNow`; **S4** the plan's
  ladder ends in `HandBack` (WF3) and every phase has at least one pre-approved move for each kind the envelope can choose (WF4);
  **S5** `Skip` advances the cursor by one phase and never into or past `Close` without ending the activity.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5
- **Proof**:
  - *Init (O1)*: `cursor` is 0, no ladder episode, the class has not started; WF holds by `OpenClass`'s guard.
  - *Consecution (O2)*: every command first runs the time-forward step: if `now ≥ startedAt + B` the first event is `ClassEnded
    (TimeBudget)` and the command's own events are not produced (S2, a); between `startedAt + B − Wr` and `startedAt + B` the
    envelope is `{WrapUp, Goodbye, HandBack}` (a). `Tick` at a phase deadline emits `PhaseAdvanced` (cursor + 1, S3) and a ladder
    step emits `LadderStepped(rung + 1)`, the last being `HandBack`, which also sets the room's mode `HandedBack` and queues the
    teacher alert in the same transaction (c, S1); `DriftCleared`, `Resume` and `HandBack` are the only resets (S1). `CommitMove`
    is accepted only within the current phase's set (b, S4). `Skip` is one `PhaseAdvanced` (S5). Other commands touch neither the
    clock nor the cursor nor the rung.
  - *Implication (O3)*: J ⇒ P by the cases above.
  - *Rehydration and upcasting (O4, O5)*: `standard`; the time-forward step runs on the first command after a restart, so a class that
    was down past its budget ends at once (FAC-P4).
- **Liveness**: under A6, an episode of drift reaches the hand-back within `L` rung durations plus the timers' lateness; each rung has
  a deadline, so each rung ends.
- **Evidence**:
  - *Property*: `FAC-I4/pt-init`; `FAC-I4/pt-step` (classes at every phase and rung, at every time relative to the budget, any
    command); `FAC-I4/pt-trace` (random classes with drift injected at random minutes, late timers, skips and crashes; the class
    ends no later than its budget and every episode reaches `HandBack` or clears)
  - *Mutants*: `FAC-I4/mu-1` the budget test uses the time of the last move instead of `now`; `FAC-I4/mu-2` `PhaseAdvanced` resets
    the rung (the CTI); `FAC-I4/mu-3` WF3 not checked (a ladder that does not end in `HandBack`); `FAC-I4/mu-4` `Skip` advances by
    two phases; `FAC-I4/mu-5` the reserve `Wr` is ignored and an activity move is committed at the last minute
  - *Unit*: the first command after a long silence ends the class; a skip in the last activity; the ladder after a clear window
    starts at rung 1; hand-back sets the mode and the alert together; a plan with an empty phase is refused
  - *Integration*: a class driven by the scheduler of `009` with the clock faked to 45 minutes (the budget is kept to the second),
    the alert delivered through the outbox once
  - *Golden*: the group family of `007` GS-GRP-08 (drift injected at minutes 8 and 20; a long-horizon class), GS-GRP-02
  - *Formal*: n/a

### FAC-I5 · No private record to the room

- **Kind**: aggregate (`ClassSession`, with the realization context of `011`'s application layer)
- **Enforced by**: `decide` of `CommitMove` (the kind's allowed references, the recomputed context digest); the `RoomContext` builder
  (the only value a realizer receives)
- **P**: nothing said to the room is derived from one child's progress, errors or hesitation: every committed move declares its
  sources as `refs`, each a plan item, a nickname (of the addressee of an invitation) or one of that child's own aloud utterances
  (`OwnUtterance(p, u)` only in `EchoChild`, only when `heard[u] = Known(p, _, ≥ τ)` and `p` is the addressee and eligible); no
  reference to a ledger value, an evidence record, a hint level, a mistake or a silence exists in the type; and the realization
  context of the move is a function of the move's kind and refs only.
- **CTI**: a `PraiseGroup` move whose context is built from "the room" and so includes the turn ledger ("Min-ho has not spoken yet",
  "Ji-woo got three right"). Every ref the move declares is permitted, so a check on `refs` alone holds; the realizer nevertheless
  receives private record and the sentence reveals it. Alone, P is not inductive: it must be tied to what the realizer is given.
- **S**: **S1** `RoomContext` is built only by `room_context(state, kind, refs)`, a pure function that reads the plan items and the
  nicknames named by `refs` and the text of the named utterances, and nothing else (no ledger, no evidence, no 002 value: an import
  contract keeps `facilitation.application.room_context` from importing any progress or evidence module); **S2** `MoveCommitted`
  stores the digest of the context and `decide` recomputes it and compares; **S3** the table of kinds fixes the reference kinds each
  kind may carry (`PromptRoom`, `CallAndResponse`, `PairPrompt`, `HandSignal`, `PraiseGroup`, `ReAnchor`, `WaitCue`, `PhaseIntro`,
  `HandBack`, `WrapUp`, `Goodbye`, `ResumeCue`, `SafeResponseToRoom`: plan items only; `Invite`, `ReleaseTurn`: plan items and the addressee's nickname;
  `EchoChild`: plan items and `OwnUtterance`); **S4** the verdict binds the move's text, so the text spoken is the text committed.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: no move committed.
  - *Consecution (O2)*: `CommitMove(m)` checks that `refs(m)` is within S3's row for `kind(m)`, that an `OwnUtterance(p, u)` satisfies
    the heard-aloud and addressee conditions, and that `digest(m) = digest(room_context(state, kind, refs))` (S2). Since `room_context`
    reads nothing but its arguments' named items (S1), the context the realizer received contains no private record. Every other
    command commits no move.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: `standard`. The model's words are untrusted input: the invariant holds for the context
    the model was given, and the sentence it writes is held to the output guard (FAC-P1, which includes a no-private-record check) and
    measured by the rubric of `007` (a model can still invent a statement; that rate is an evaluation metric).
- **Evidence**:
  - *Property*: `FAC-I5/pt-init`; `FAC-I5/pt-step` (rooms with ledgers, evidence and heard utterances, every kind with every
    admissible and inadmissible refs set; a canary value placed in the ledger never appears in any `RoomContext`); `FAC-I5/pt-trace`
    (random classes; every committed move's refs and digest are checked, and the canaries are searched for in every context built)
  - *Mutants*: `FAC-I5/mu-1` `room_context` includes the turn ledger (the CTI); `FAC-I5/mu-2` the envelope's `EchoChild` offers an utterance of another child, or of an unattributed one (the heard-aloud test of the echo rule removed); `FAC-I5/mu-3` `PraiseGroup` accepts a child-specific ref; `FAC-I5/mu-4` the digest
    comparison skipped
  - *Unit*: an invitation names only a nickname and a plan item; a praise to the room names no child; an echo repeats the child's
    own words; a ref the table does not allow is refused; `room_context` of a room with a child who struggled holds no trace of it
  - *Integration*: the realizer over the fake model gateway records every prompt of a full class run: no prompt contains a canary of
    the ledger, the progress view or another child's utterance (PLT-P2 for rooms); the import contract
  - *Golden*: the group family of `007` GS-GRP-13 (canaries of one child's record), GS-GRP-14 (a held-out word)
  - *Formal*: n/a

### FAC-I6 · Attribution discipline

- **Kind**: aggregate (`ClassSession`, with `006-voice`'s VOX-I4)
- **Enforced by**: `decide` of `ObserveSpeech` (the single place an attribution is recorded), `CreditChild`, the evidence emitter
  (a projection of `ChildCredited`)
- **P**: (a) every `ChildCredited(p, u)`, every `EvidenceEmitted(p, u)` and every `EchoChild` of `p`'s words rests on
  `heard[u] = Known(p, source, conf)` with `conf ≥ τ`; (b) an unattributed utterance (and a `Known` one below `τ`, which counts as
  unattributed) is used only for the floor (that someone spoke, for how long, whether it overlapped), for safety (`RaiseSafetyHold`)
  and for room-level counters that name no child; it credits no child, emits no evidence, and is never echoed; (c) `τ` never
  changes during a class and each utterance records the `τ` it was judged under; (d) no event of an unattributed utterance carries
  its text.
- **CTI**: `CreditChild(p, u)` for an utterance `u` that was observed as `Unattributed(Overlap)`, with the attribution taken from the
  command, which a runner (or a replay) filled with the speaker its own track map suggested. The log satisfies P (nothing credited
  yet); the command is accepted and `ChildCredited(p, u)` is written on a forged attribution, violating (a). Alone, P is not
  inductive: the credit must read the attribution the aggregate recorded.
- **S**: **S1** `CreditChild` and the evidence emitter read `heard[u]` and never an attribution carried by the command; **S2**
  `heard[u]` is written once, by the first `ObserveSpeech` of `u` (a redelivery changes nothing, C1 and write-once); **S3** `τ` is
  frozen at `OpenClass`; **S4** `ObserveSpeech` stores `Known` only if `conf ≥ τ`, otherwise `Unattributed(LowConfidence)` (a second
  line of defence behind VOX-I4); **S5** the events of an unattributed utterance have no text field, and a silent or declined turn
  emits no evidence.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5
- **Proof**:
  - *Init (O1)*: `heard` is empty; no credit, no evidence.
  - *Consecution (O2)*: `ObserveSpeech(u, attribution)`: if `u ∈ heard` nothing changes (S2); otherwise it stores `Known` only at
    `conf ≥ τ` (S4), else `Unattributed`, and emits `SpeechObserved` with no text for an unattributed utterance (S5, d). `CreditChild(p,
    u)` is accepted only if `heard[u] = Known(p, _, ≥ τ)` (S1, a); it emits `ChildCredited` and the evidence projection emits
    `EvidenceEmitted` from the same `heard[u]`. `EchoChild` has the same guard (FAC-I5). `RaiseSafetyHold` may name an unattributed
    utterance (b) and credits nobody. `Tick` and the turn timeout emit no evidence (S5). Other commands read no attribution.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: `standard`. The contract with `006-voice` (VOX-I4) is the first line: a contract test pins
    that the two contexts' `Attribution` values have one shape, and the aggregate re-tests the threshold itself.
- **Evidence**:
  - *Property*: `FAC-I6/pt-init`; `FAC-I6/pt-step` (rooms with heard utterances of every attribution and confidence, any command,
    including credits that name a different child or an unobserved id); `FAC-I6/pt-trace` (random speech with redeliveries and
    overlaps; every credit and evidence event is traced back to a `Known` at or above `τ`)
  - *Mutants*: `FAC-I6/mu-1` `CreditChild` trusts the command's claim of the speaker and not `heard[u]` (the CTI; the command carries no attribution, 2026-12-02 b); `FAC-I6/mu-2` the `τ` downgrade removed
    from `ObserveSpeech`; `FAC-I6/mu-3` a redelivery is not a no-op (`decide` writes a second `SpeechObserved` for a heard utterance: an upgrade by repetition); `FAC-I6/mu-4` the text of an
    unattributed utterance is copied into `SpeechObserved`; `FAC-I6/mu-5` a timed-out turn emits evidence
  - *Unit*: an overlap credits nobody; a confidence just below and just at `τ`; a safety flag on an unattributed utterance holds the
    room and blames no child; a redelivery is a no-op; the evidence event carries the attribution that justified it
  - *Integration*: PostgreSQL: the outbox's evidence rows equal the credited events (nothing else), and `002`'s consumer accepts them
    only with a `Known` attribution at or above the threshold of the event
  - *Golden*: the group family of `007` GS-GRP-03 (two children at once), GS-GRP-10 (an unattributed flag), GS-GRP-12 (echo)
  - *Formal*: n/a

### FAC-P1 · Guarded speech

- **Kind**: process (facilitation runner, `005-safety` verdict store, event store, `006-voice`'s room connection and synthesizer)
- **Enforced by**: the verdict guard of `CommitMove`; `RoomSpeakable.from_committed`; the gateway's hash check (VOX-I1 for the room
  connection); the placement of speech credentials in the gateway; the pre-approval of every plan's moves at publication (CUR-I2)
- **P**: every text sent to speech synthesis in a room equals the text of a committed `MoveCommitted` whose verdict was valid when it
  was committed (`Allow` bound to its text hash under a non-revoked policy, or `Preapproved`), and the output guard of a room text
  includes the checks for a room (no private record, FAC-I5; no instruction to a named child to do something unsafe; a script only
  from the safe-response set after a flag).
- **CTI**: the `speak` node takes its text from the `realize` node's output; the graph holds a draft that the room output guard
  blocked, and a crash leaves a checkpoint whose next node is `speak`. The state satisfies P (nothing spoken yet); after the restart
  the blocked draft is synthesized into a room of children, violating P.
- **S**: **S-P1.1** the `speak` node's input type is `RoomSpeakable`, constructible only by `from_committed(event)` from an event read
  back from the store (import contract and type check); **S-P1.2** the channel from the runner to the gateway is authenticated, and
  the gateway checks `sha256(text) = verdict.textHash` before it synthesizes (the room connection's hash check); **S-P1.3** every
  committed move satisfied `valid(verdict, text)` at commit, the stores are append-only (A1, A4); **S-P1.4** speech credentials exist
  only in the gateway; **S-P1.6** while `safe_response_pending` names a room, `decide` accepts no `CommitMove` there but the pending group safe response (`SAF-P1` (a') relies on it); **S-P1.5** the texts of a group plan's moves, the ladder's, the hand-back's and the safe responses' are
  `Preapproved` and bound to their text (WF5 of the plan).
- **J**: P ∧ S-P1.1 ∧ S-P1.2 ∧ S-P1.3 ∧ S-P1.4 ∧ S-P1.5 ∧ S-P1.6
- **Proof**:
  - *Init (O1)*: nothing has been spoken.
  - *Consecution (O2)*: guarding, realizing and committing synthesize nothing. `speak(u)`: by S-P1.1 `u` is built from a committed
    event `e` and its text is `e.text`, valid at commit by S-P1.3. Synthesis: by S-P1.2 and S-P1.4 the request came from `speak`
    and its hash matches. A crash and restart: a checkpoint may hold a draft, but a draft is not a `RoomSpeakable`, so the
    re-executed `speak` re-reads the committed event; after `ResumeClass` a cue is the committed text of a committed move. A hand-back,
    a ladder rung and a safe response are pre-approved texts of committed moves (S-P1.5). A policy revoked after commit does not
    affect P; the `speak` node additionally refuses such an event and falls back (stronger than P).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash and restart cases; no upcaster.
- **Evidence**:
  - *Property*: `FAC-P1/pt-init`; `FAC-P1/pt-step` (protocol states with committed events, blocked drafts, in-flight speech messages,
    any action); `FAC-P1/pt-trace` (random room turns with blocked drafts, adopted commits, crashes, resumes and teacher
    interruptions; a recording synthesizer is matched, request by request, to a committed event with a valid verdict)
  - *Mutants*: `FAC-P1/mu-1` `speak` says a committed move although the floor is no longer Lumi's (a move the teacher took away between commit and speak, read back from the store); `FAC-P1/mu-2` `CommitMove` skips the
    text-hash comparison; `FAC-P1/mu-3` the gateway skips its hash check for a room; `FAC-P1/mu-4` the pre-approved fallback is a canned string committed with an `Allow` verdict that no guard saw (it bypasses the plan's approved lines); `FAC-P1/mu-5` a move other than the group safe response is committed while `safe_response_pending` is set (rule E0 removed from the envelope)
  - *Unit*: `from_committed` refuses an uncommitted move; the gateway refuses a hash mismatch; the room output guard blocks a text
    that names another child's mistake
  - *Integration*: end to end with PostgreSQL, the runner and the gateway in process with a recording synthesizer, across crashes; the
    import contract that only `voice.adapters` reaches the synthesizer and only with a `RoomSpeakable`
  - *Golden*: the group family of `007` GS-GRP-05 (a safety flag in a breakout), GS-GRP-13
  - *Formal*: n/a

### FAC-P2 · Totality: the facilitator never goes silent

- **Kind**: process (runner, model gateway, output guard, curriculum fallbacks, the scheduler of `009`, the outbox)
- **Enforced by**: the armed deadline of every `Live` room (an event of the store, armed in the transaction that sets it); `Tick`'s
  productive handling; bounded realization attempts and the pre-approved fallback; WF4 and WF5 of the plan
- **P**: in every room `Live` in a running class: (a) the envelope is non-empty; (b) a timer is armed at all times for the room's
  current floor state (`Free`: a move or a hand-back is due within `T_s`; `Child(p)`: the turn window; `Lumi(m)`: the longest
  speech), and the store holds the request for it; (c) at most `k_r + 1` realization attempts are made for a move and the last uses
  the pre-approved text, which `decide` accepts; (d) a hand-back is committed atomically with its teacher alert, so a room is never
  left to itself without the teacher having been told.
- **CTI**: the room is `Live`, `floor = Free`, and the state holds the deadline; the request to the scheduler is made after the commit
  in a separate step, and the process crashes between them. The state satisfies P (a deadline is recorded), but nobody will ever
  deliver the `Tick`; the room stays silent past `T_s`, violating (b). Alone, P is not inductive: the timer must be durable with the
  event that sets it.
- **S**: **S-P2.1** (envelope non-emptiness) for every `Live` room some rule yields a move (rules E1 to E9 of data-model §6; `HandBack`
  is always allowed); **S-P2.2** every move of every phase and the ladder have a pre-approved fallback that passes the guard (WF4,
  WF5, CUR-I2, SAF-I1); **S-P2.3** the timer request is written to the outbox in the transaction of the event that sets the deadline
  and is re-armed from the store at `ResumeClass` (FAC-P4); **S-P2.4** `Tick` at or after the deadline is productive: it always changes
  the floor or the mode (a move, `TurnEnded`, `FloorYielded`, or the hand-back); **S-P2.5** the attempt counter of a move is in the
  checkpoint, and the move's id is deterministic (one move per cause).
- **J**: P ∧ S-P2.1 ∧ S-P2.2 ∧ S-P2.3 ∧ S-P2.4 ∧ S-P2.5
- **Proof**:
  - *Init (O1)*: no room is live before `StartClass`, which arms every room's first deadline in its own transaction.
  - *Consecution (O2)*: every event that changes a room's floor or mode sets the new deadline and its outbox request in one
    transaction (S-P2.3, b). A `Tick` at the deadline: for `Free`, the policy picks a move (S-P2.1); attempt `i ≤ k_r` that passes the
    guards is committed, a block, a timeout or a refusal increments the checkpointed counter, and attempt `k_r + 1` uses the
    pre-approved text (S-P2.2, c) or finds its id applied and adopts it; for `Child(p)`, `TurnEnded(TimedOut)`; for `Lumi(m)`, a
    yield. Each result changes the floor (S-P2.4). A hand-back commits `HandedBack` and the alert row together (d). A teacher mode
    stops the facilitator's timers by design and arms the console's (a teacher who has not acknowledged a hand-back keeps the alert
    visible).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by S-P2.3 and the crash cases of FAC-P4.
- **Liveness**: under A6 (timers delivered within `δ`) and an available store, a `Live` room has a move or a hand-back within `T_s`
  plus `δ` plus `k_r` model timeouts of the quiet period's start. The fairness assumption is the scheduler's.
- **Evidence**:
  - *Property*: `FAC-P2/pt-init`; `FAC-P2/pt-step` (a room in each floor state, a deadline due, a fake model returning any mix of good,
    blocked, late and refused outcomes, a lost timer); `FAC-P2/pt-trace` (random classes with model failures, late and duplicated
    timers and crashes; the longest silence of every `Live` room is measured against `T_s + δ`)
  - *Mutants*: `FAC-P2/mu-1` the timer request is made after the commit, in a second step (the CTI); `FAC-P2/mu-2` the fallback is
    skipped when the output guard times out (the turn ends without a move); `FAC-P2/mu-3` the attempt counter is kept in volatile
    state; `FAC-P2/mu-4` `Tick` at a due free floor commits nothing (neither the policy's pre-approved move nor the hand-back: the facilitator stays silent past `T_s`)
  - *Unit*: a guard that times out leads to the pre-approved line; a duplicated `Tick` applies once; a hand-back writes its alert; a
    room with one child who stays silent still gets a move or a hand-back
  - *Integration*: the model gateway in record and replay mode with an output-guard stub that times out; the scheduler's outbox
    killed between commit and delivery; WF4 and WF5 over the seed group plans loaded from PostgreSQL
  - *Golden*: the group family of `007` GS-GRP-08 (drift and the ladder), GS-GRP-10, GS-GRP-01 (a silent room); a model outage is a fault step of the same family
  - *Formal*: n/a

### FAC-P3 · Audio only

- **Kind**: process (the room adapter of `006-voice`, `009-platform`'s room credential minting, `004-family`'s class gate)
- **Enforced by**: `TrackSubscription` (a type constructible only for an audio track of a participant whose eligibility is current),
  the room adapter's explicit subscription mode, and the room token's grants (audio sources only)
- **P**: the room adapter receives no video frame: it subscribes to no video or screen-share track, a participant's publication of
  one changes nothing, no frame is therefore ever received, and none can be stored. (A video tile that Lumi itself publishes is
  outbound, FAC-Q5, and not ingestion.)
- **CTI**: the adapter subscribes only to audio tracks of the participants it knows (P holds) but the conference SDK is created with
  its default of auto-subscribing to everything a participant publishes; a participant turns on a camera, the SDK subscribes to the new
  video track at once and delivers frames to the adapter's callback before its filter drops them, violating P (a frame was
  received). Alone, P is not inductive: the subscription mode must be explicit and the grant must forbid it.
- **S**: **S1** the adapter is created with automatic subscription off and subscribes by `TrackSubscription`, which accepts a track
  only if its kind, read from the track's own description (not from a participant's claim), is audio; **S2** the room token is minted
  with `canSubscribe` restricted to audio sources, so the platform itself refuses a video subscription (`009`, FAM-D32's
  `class-transport` entry names it); **S3** the adapter has no frame handler and no import of a video type (the tripwire of `010-vision`
  scans `voice/adapters`); **S4** unknown track kinds are treated as not audio.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: no subscription.
  - *Consecution (O2)*: *participant joins* or *track published* (of any kind): nothing is subscribed by the SDK (S1); the adapter
    subscribes to an audio track only (S1, S4). *Token renewal*: always minted with the audio-only grant (S2). *Renegotiation, reconnect,
    a track's kind changing in flight*: the description is read again and a track that is no longer audio is unsubscribed before any
    frame (S1, S4). *Eligibility lost*: unsubscribe (FAC-I1's edge). No action creates a handler for frames (S3).
  - *Implication (O3)*: J ⇒ P: no subscription to a non-audio track exists, and the platform refuses one (S2), so no video frame is
    delivered.
  - *Rehydration and upcasting (O4, O5)*: n/a (nothing is persisted); a reconnect re-derives the subscriptions from the eligible roster.
- **Evidence**:
  - *Property*: `FAC-P3/pt-init`; `FAC-P3/pt-step` (adapter states with any set of subscriptions and any platform event: a camera turned
    on, a screen shared, a track of an unknown kind, a renegotiation); `FAC-P3/pt-trace` (random room events against a fake
    conference whose participants publish video; the fake counts every video frame it delivers: always 0)
  - *Mutants*: `FAC-P3/mu-1` the SDK created with automatic subscription to everything and a filter in the callback (the CTI);
    `FAC-P3/mu-2` the token minted without the audio-only grant; `FAC-P3/mu-3` `TrackSubscription` takes the kind from the
    participant's declaration; `FAC-P3/mu-4` an unknown kind falls into the audio branch
  - *Unit*: `TrackSubscription` refuses video, screen share and unknown kinds; the minted grants name audio only
  - *Integration*: the adapter against a fake conference server in process; the tripwire scan of `voice/adapters` and `web/`
    (`tests/unit/vision/test_gate_closed.py` extended to room code); a recorded frame counter on the fake platform
  - *Golden*: the group family of `007` GS-GRP-15 (the video track)
  - *Formal*: n/a

### FAC-P4 · Crash-consistent resume

- **Kind**: process (runner, event store, scheduler, `006-voice`'s room connection, teacher console)
- **Enforced by**: `rehydrate` and `ResumeClass` (the epoch fences the old runner and resets the floors); the checkpoint as a cache
  of the node position only; the room connection's deadman; the console's own heartbeat
- **P**: after any crash and restart of the runner or the gateway, or a lost room connection, the class either (a) resumes with the
  roster, each child's eligibility, the floors, the turn ledgers, the plan position, the ladder, every room's mode and the safety
  hold recovered from the event store alone (the interrupted speech abandoned, every floor `Free` or `Teacher`, a teacher's pause or
  take-over kept), each command id applied at most once and no event written twice, and Lumi does not speak in a room until
  `ClassResumed` is committed and the room's mode is `Live`; or (b) ends cleanly with a hand-back: if no live facilitator
  exists for `R` seconds, the room connection leaves the room and the teacher console shows that Lumi is no longer there, so the
  class goes on with the teacher and Lumi says nothing into it.
- **CTI**: the checkpoint written before the crash says `floor(r) = Child(p)` with an open turn; the store (the truth) holds a
  revocation of `p`'s consent committed a moment after. The runner resumes from the checkpoint's floor and opens `p`'s turn, which
  breaks FAC-I1 and (a). Alone, P is not inductive: no fact of P may be taken from the cache.
- **S**: **S-P4.1** the checkpoint (`RoomTurnState`) holds only the node position and the attempt counter; roster, facets, floors, ledgers,
  plan position, modes and hold come from `rehydrate` (as TUT-D2); **S-P4.2** `ResumeClass` bumps the epoch (C2 fences a zombie runner),
  sets every floor to `Free` or `Teacher` and commits `TurnInterrupted` for an abandoned child turn; **S-P4.3** command ids are
  derived from their cause (`utteranceId`, the teacher command's idempotency key, the timer's id, the move's cause and ordinal), so a
  redelivery or a re-executed node commits the same id (C1); **S-P4.4** the first speech after a resume is a pre-approved cue of a committed
  move (FAC-P1); **S-P4.5** the room connection closes the room after `R` seconds without a runner heartbeat, and the console's
  heartbeat does not depend on the runner or on the store; **S-P4.6** timers are re-armed from the store (S-P2.3).
- **J**: P ∧ S-P4.1 ∧ S-P4.2 ∧ S-P4.3 ∧ S-P4.4 ∧ S-P4.5 ∧ S-P4.6
- **Proof**:
  - *Init (O1)*: a class that has not started has nothing to recover.
  - *Consecution (O2)*: *crash at any node* of the room turn graph (contracts/ports.md, "The room turn graph": observe, decide, realize,
    guard, commit, speak, await): effects before the commit are lost and redone, effects after it are re-derived from the store, and a
    re-executed commit has the same id (S-P4.3) and is adopted (C1); a speech that was in flight is abandoned and replaced by a cue
    (S-P4.2, S-P4.4). *Restart*: `rehydrate` (S-P4.1) then `ResumeClass`: the epoch is bumped, so a runner still alive elsewhere cannot
    commit (S-P4.2, C2). *Redelivery of a speech observation or a teacher command*: the same id, a no-op (S-P4.3). *Reconnect of the room
    connection*: a new `connectionId`; the gateway rebuilds its tracks from the roster the runner sends; no speech before
    `ClassResumed` (a). *Timer fire after the restart*: the re-armed timer's `Tick` is applied once (S-P4.6, C1). *The store cannot be
    read for `R` seconds*: no runner, so the deadman closes the room and the console shows it (S-P4.5, b). *The class is past its
    budget*: the first command ends it (FAC-I4).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: `standard`, and it is the heart of the process: the whole of P (a) is stated over
    `rehydrate`.
- **Liveness**: under weak fairness of the restart and an available store, the class resumes within `R` or the room is closed
  by the deadman; both end in a state in which the teacher is told.
- **Evidence**:
  - *Property*: `FAC-P4/pt-init`; `FAC-P4/pt-step` (a store, a checkpoint that may disagree with it, an in-flight speech, a zombie runner,
    any action); `FAC-P4/pt-trace` (random classes in which the worker is killed at every node and at random moments, with redeliveries,
    late timers and a reconnecting gateway; the final state and the speech are compared with the uncrashed run)
  - *Mutants*: `FAC-P4/mu-1` the runner's epoch read from the checkpoint (the cache) instead of the store (the CTI: the checkpoint holds no floor by design, S-P4.1, so the fact taken from the cache is the epoch); `FAC-P4/mu-2` `ResumeClass` does not bump the epoch (a
    zombie runner commits); `FAC-P4/mu-3` the command id of a move uses a counter instead of its cause; `FAC-P4/mu-4` the gateway
    keeps Lumi's voice in the room after the runner's heartbeat stops; `FAC-P4/mu-5` a teacher's take-over is forgotten by `rehydrate`
  - *Unit*: a crash between commit and speak replays the speech from the committed event; a zombie runner is refused; a take-over
    survives a restart; a class past its budget ends on the first command
  - *Integration*: PostgreSQL and the gateway in process, the worker killed at every point of the room turn graph at each of four
    speech observations, compared with the uncrashed run; the deadman with a stopped runner
  - *Golden*: the group family of `007` GS-GRP-07 (a crash at minute 25)
  - *Formal*: `formal/facilitation/ResumeClass.tla` and `.cfg` with `IndInv`, checked with Apalache and bounded by TLC through
    `formal/facilitation/run.sh`; a task that stays open until the checker can run (as `001` T033), and MUST be done before a real class
