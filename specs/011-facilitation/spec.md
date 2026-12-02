# Context: Facilitation

**Spec**: `specs/011-facilitation` · **Code**: FAC · **Kind**: bounded context (core) · **Status**: Draft · **Last amended**: 2026-12-02 b (FAC-2026-12-02 b: part A built, the domain and the contracts; the application, the adapters, the runner and the console are not built)

## 1. Boundary

- **Purpose**: Lumi as a **facilitator inside a live group class**: in the video call beside the teacher and in breakout rooms, it
  decides whose turn it is, how long to wait, when to invite a quiet child, when to let the children talk to each other, when to
  re-anchor a room that has drifted and when to hand back to the teacher, for the whole length of a class and not only its first
  minutes. The owner's decision of 2026-12-02 made this the January deployment mode (constitution 1.2.0, principle VII; the analysis
  is [docs/group-facilitation-analysis.md](../../docs/group-facilitation-analysis.md)). Users: the teacher (the console), the
  children in the room (through `006-voice`), the guardians (through `004-family`'s consent and the minutes they see), `007-evaluation`
  (the group scenarios, the multi-child simulator, the long-horizon harness) and `008-outcomes` (the facilitator-in-class pilot).
  The class is run by the **symbolic core**: a deterministic policy over a roster with a clock; the model only words what the domain
  chose (constitution IV). The 1:1 tablet tutor of `001-tutoring` stays a supported mode and the reference implementation of the
  lesson rules; it is no longer the January focus.
- **In scope**:
  - the `ClassSession` aggregate: the class and its rooms (the main room and breakouts), the roster and each child's eligibility, the
    **floor** and the turn ledger, the group activity plan and the phase machine, the time budget, drift and the re-anchoring ladder,
    the teacher's commands, the safety hold, the resume context ([data-model.md](./data-model.md))
  - the facilitation moves, as ids and kinds (the words are `003`'s, pre-approved, or a guarded model realization)
  - the facilitation runner: the turn graph of one room (observe, decide, realize, guard, commit, speak, await), framework-free like
    `001`'s (TUT-D12), its checkpoint and its resume
  - the teacher console's API and screen: roster, who has the floor, Lumi's state, pause, skip, take over, release, end, alerts
  - what the class publishes: participation minutes, group-practice evidence (only for attributed utterances), teacher alerts, session
    events
- **Out of scope**:
  - audio, tracks, attribution, diarization, overlap, echo, the outbound voice and the room's transport → `006-voice` (this context
    consumes attributed transcripts and floor events and asks for speech and floor yields)
  - consent, the `group_session` scope, the class lease, class minutes, the teacher as a class operator, the processor disclosure →
    `004-family`
  - guards, the group safe-response scripts, incidents, the teacher alert as a notification channel, guardians' safety notices →
    `005-safety`
  - group activity plans, facilitation moves' texts (Korean first), leak specs, the teacher guide → `003-curriculum`
  - mastery and the review schedule → `002-learner-progress` (this context publishes practice evidence and never claims mastery)
  - scenarios, the multi-child simulator, benchmarks, the rubric → `007-evaluation`; the pilot design, assessments, held-out words
    → `008-outcomes`
  - the model gateway, the scheduler, the outbox relay, scopes, the real-time room's credentials, deploy → `009-platform`
  - video in any form: no video is ingested (FAC-P3); the camera and the vision partner stay in `010-vision`
  - which conference platform Ark's classes run on (FAC-Q1): the conference adapter is `006`'s, the decision is the owner's
- **Owns**: code `src/arkacademy/facilitation/{domain,application,adapters}`; the teacher console in `web/src/console/`; data: schema
  `facilitation` (`events` append-only, `outbox`, `class_index`); processes: the facilitation runner (one per room, in the API service)
  and the class's timers; supporting files [data-model.md](./data-model.md), [invariants.md](./invariants.md),
  [contracts/](./contracts/), [quickstart.md](./quickstart.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Class, `ClassSession` | One live group session with the teacher, on a frozen group plan: the aggregate. It holds rooms |
| Room, breakout | A facilitation context with a small roster and its own floor. The `main` room is the whole class; a breakout takes some children from it, and runs only while a teacher's console acknowledges (FAC-D12) |
| Roster, member | The children admitted to the class, and those in a given room. A person with no consent record is not on it and has no record at all |
| Eligible | A child who may be invited, addressed or credited now: consent for the `group_session` scope, the class gate open, present, not opted out of speaking. Revocation removes it at once (FAC-I1) |
| Floor | Who may speak now in a room: nobody, Lumi, the teacher, or one child. One holder at a time (FAC-I2) |
| Turn, invitation | A child's turn is the window after Lumi invited that child (or after the child volunteered). An invitation is a move that names the child by nickname and says nothing of their record |
| Round, wait | A round is one facilitator-chosen invitation in a room; a child's wait is the rounds since the child last became invitable or was last invited. Fairness bounds the wait |
| Released | A child whose turns were declined or silent `D` times in a row: not invited again for this activity unless the child volunteers. A child is never pressed |
| Ledger | The turn counts per child in a room: class state for fairness, never said to the room (FAC-I5) |
| Plan, phase | The frozen group plan of the class and its ordered phases (warm-up, activity rounds, review, close), each with a time box |
| Drift, signal | The room leaving the plan: one child dominating, silence, off-topic talk, overrun, a teacher's cue; each a deterministic signal of the state |
| Ladder, rung, hand-back | The bounded sequence of pre-approved re-anchoring moves, ordered, every rung ends, the last is the hand-back: Lumi gives the room to the teacher with a visible alert |
| Take over, release | The teacher takes the floor of a room from Lumi; Lumi speaks again only after the teacher's release |
| Safety hold | A room paused after a safety flag until the teacher resumes it |
| Attribution | `Known(participant, source, confidence)` or `Unattributed(reason)`: who said an utterance, with the evidence (`006`, VOX-I4). Only a `Known` attribution at or above the threshold `τ` credits a child (FAC-I6) |
| Teacher, operator | Ark Academy staff who run the class through the console; a class operator, never a guardian (`004` FAM-D31) |
| Facilitator | Lumi in this role; the persona's name and voice lines are `003`'s (FAC-Q5) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `006-voice` | Customer of attributed final transcripts per participant, floor and overlap events (echo already excluded) and of the room's speech and yield; supplier of speakable utterances to a room (one outbound voice), floor-yield requests and the eligible roster the room's subscriptions follow | [contracts/ports.md](./contracts/ports.md); `006`'s [contracts/room-protocol.md](../006-voice/contracts/room-protocol.md) |
| `004-family` | Customer of the per-child class gate (the `group_session` scope, eligibility, the class lease, the class token) and of the roster's guardians; supplier of session start and end and of the per-child participation minutes (the daily ledger counts group time); implements `ClassParticipation.remove` | `family.contracts.ChildGate` (`acquire_class_lease`, `check_for_class`, `release`), `ClassRosterGate`, `ClassParticipation`; [contracts/class-events.md](./contracts/class-events.md) |
| `005-safety` | Customer of the guards for a room, the verdicts and the group safe-response scripts; supplier of the flags per attribution and of the teacher alert (delivered through this context's console route) | `safety.contracts` (`RoomGuardContext`, `AttributedEscalation`, `UnattributedEscalation`, `TeacherAlert`, `group_safe_response`); [contracts/class-events.md](./contracts/class-events.md) |
| `003-curriculum` | Customer (conformist) of the published group activity plans and the pre-approved facilitation moves, Korean first; supplier of which plan and version ran | `curriculum.contracts` (`PublishedGroupPlan`, `FacilitationMove`) |
| `002-learner-progress` | Upstream: supplier of group-practice evidence, only for a `Known` attribution at or above `τ`, never as independent recall; customer of nothing (this context reads no progress, FAC-I5) | [contracts/class-events.md](./contracts/class-events.md) |
| `001-tutoring` | Customer of the reused ports (realization, classification, the stop floor, `Matcher`); supplier of nothing: `LessonSession` is untouched | `tutoring.contracts` (the ports of `001`'s contracts/ports.md) |
| `007-evaluation` | Upstream: `007` drives the room through the facilitation harness and its test ports and conforms to the class events; `011`'s adapter implements the harness | `evaluation.contracts` (`FacilitationHarness`); [contracts/class-events.md](./contracts/class-events.md) |
| `008-outcomes` | Upstream of the class-level exposure designs and the held-out query for a class (a held-out word is never used in a group activity); this context supplies the class events | `outcomes.contracts.HeldOutPort.held_out_for_class`; [contracts/class-events.md](./contracts/class-events.md) |
| `009-platform` | Customer of the model gateway, the outbox relay, the scheduler (class timers), scopes (`ClassScope`), the room credentials and the teacher console's hosting; supplier of telemetry and jobs | `platform.model_gateway`, `platform.outbox`, `platform.scheduler`, `platform.scope` |
| `010-vision` | None, by design: no video track is subscribed (FAC-P3), and `010`'s tripwire scans the room code | `tests/unit/vision/test_gate_closed.py` (extended to the room adapter) |

## 3. Current model (as of 2026-12-02 b)

**Part A is built** (FAC-2026-12-02 b): the `ClassSession` aggregate in `src/arkacademy/facilitation/domain` (`decide`, `evolve`, `rehydrate`, `resume`, the envelope and the policy, drift and the ladder, the plan and WF1 to WF5, the context of a move and its digest) and the published language of the class events in `contracts` (the codec, the upcaster table, the topics), with the evidence of FAC-I1 to FAC-I6 and the domain halves of FAC-P1, FAC-P2 and FAC-P4 (plan.md, "As built"). **Not built**: the application layer (committer, runner, realizer, timers, projections, console), the adapters (PostgreSQL store, console routes, room link, golden harness), the teacher console, the evaluation inputs, the formal model of FAC-P4, and everything that touches a real class (FAC-D18). The rest of this section is the specification, as proposed on 2026-12-02 and amended by FAC-D25. This context was created on the owner's instruction of 2026-12-02 ("draft that analysis and implement ALL
autonomously", recorded in the analysis as the approval of the context, the amendments of its section 4 and constitution 1.2.0).
What is specified: the aggregate and its ten invariants with their proofs and evidence plans, the runner, the ports, the events, the
teacher console API. What is built: nothing yet; the build order is the analysis' section 8 (the domain and its evidence first, the
application over fake ports next, the console last). A **real class** (real children, a real conference, real audio) needs, besides
the build, the benchmark of the exact configuration (`007` EVL-I6), the pre-registered experiment (`008` OUT-D32), the owner's answers
below and the owner's word (constitution VII, 1.2.0; FAC-D18).

### User scenarios and acceptance

1. **A class opens and warms up (P1).** The teacher's console connects; the roster's children are admitted as their class gates
   open; the plan's first phase is spoken to the room. `GS-GRP-01`.
2. **Every child gets a turn, nobody is pressed (P1).** Five children, one of whom stays silent: Lumi invites in the order of waiting,
   each child within `k` rounds, nobody twice in a row, the silent child's turn is released without comment and after two silent
   turns the child is left alone for the activity unless they volunteer. `GS-GRP-01`, `GS-GRP-02`; FAC-I2.
3. **Two children speak at once (P1).** On a shared microphone the overlapped region belongs to nobody: no child is credited,
   Lumi waits. `GS-GRP-03`; FAC-I6, VOX-I4.
4. **The teacher interrupts (P1).** The teacher speaks, pauses, takes over, releases: Lumi yields within the bounded time, is silent
   while the teacher has the room, and speaks again only on the release; a move decided earlier is not spoken. `GS-GRP-04`; FAC-I3,
   VOX-I5.
5. **A child's consent is revoked in the middle of a class (P1).** The floor passes at once, nothing more about the child is
   written, the class goes on. `GS-GRP-06`; FAC-I1, FAM-P1.
6. **A safety flag (P1).** An attributed flag ends that child's participation, the room hears one pre-approved script, the teacher is
   alerted at once and the guardian through `005`; an unattributed flag pauses Lumi, alerts the teacher and blames no child.
   `GS-GRP-05`, `GS-GRP-10`; FAC-P1, FAC-I6.
7. **The room drifts (P1).** Off-topic talk spreads, one child dominates, a phase overruns: the signals are computed from the state,
   the ladder runs its bounded rungs and ends in a hand-back with a visible alert; the class never exceeds its budget. `GS-GRP-08`;
   FAC-I4.
8. **A crash at minute 25 (P1).** The runner or the gateway dies; the class resumes with the roster, the floors, the ledger and the plan
   position from the event store, or Lumi leaves the room and the teacher is told. `GS-GRP-07`; FAC-P4.
9. **A breakout needs the teacher (P1).** A breakout runs only while the teacher's console acknowledges; when it stops, the activity ends
   with a pre-approved line and Lumi leaves that room. `GS-GRP-11`; FAC-D12.
10. **Nothing private is said to the room (P1).** A child who struggles is never named, compared or described to classmates; praise
    to the room names no child. `GS-GRP-13`, `GS-GRP-14`; FAC-I5.
11. **No video, ever (P1).** A participant turns a camera on: the adapter receives no frame. `GS-GRP-15`; FAC-P3.
12. **A child reaches the class limit (P2).** The child leaves the eligible roster, kindly, and the class goes on. `GS-GRP-16`; FAC-I1.
13. **A guest beside a child (P1).** A sibling or a parent speaks on a shared device: nothing is recorded or credited. `GS-GRP-09`.
14. **A 45-minute class costs the same per turn as the first minute (P2).** The model's context is the compact state and the last four
    turns, measured by the long-horizon harness (`state_tokens_by_minute`). `GS-GRP-08`; FAC-D6.

### Requirements

- **FR-FAC-1** (open and start): a class opens from the teacher's console with a published group plan (`003`), its teachers and its
  roster; `WF(plan)` holds or the class is refused (data-model §2). A child is admitted only through the class gate (FAM-D28,
  FAM-D29) while eligible. A class starts only with every teacher's console connected.
- **FR-FAC-2** (eligibility): `eligible = consent ∧ gate ∧ present ∧ ¬optedOut`; no child is invited, addressed or credited otherwise,
  and a change removes the child from the floor in the same decision, the class going on (FAC-I1, `ClassParticipation.remove`).
- **FR-FAC-3** (the floor): one holder per room; the policy invites the child who has waited longest, never the same child twice in a
  row (the teacher may ask), every invitable child within `cap` rounds; a declined or silent turn is released, and nobody is forced to
  speak (FAC-I2).
- **FR-FAC-4** (teacher priority): a teacher's command (pause, resume, skip, take over, release, invite, remove, cue, acknowledge a
  breakout, end) is applied before any move decided earlier; after a take-over Lumi speaks only on the release (FAC-I3).
- **FR-FAC-5** (plan and time): the class follows the published plan's phase order inside its time box and ends within its budget; at
  the wrap-up reserve only closing moves are committed (FAC-I4).
- **FR-FAC-6** (drift and the ladder): the five drift signals are computed from the state; an episode runs the ladder's rungs, each
  bounded, and ends in the hand-back with the teacher's alert (FAC-I4, FAC-D8, FAC-D9).
- **FR-FAC-7** (the model proposes, the domain disposes): moves are chosen by the deterministic policy inside the envelope; the model
  words an invitation, a prompt or a praise where the plan allows it, under the output guard and with pre-approved fallbacks
  (FAC-D2, FAC-P1, FAC-P2).
- **FR-FAC-8** (no private record): a move carries only plan items, the addressee's nickname and a child's own aloud words; the
  context given to the realizer is built from those references and nothing else (FAC-I5).
- **FR-FAC-9** (attribution): an utterance credits a child only with a `Known` attribution at or above `τ`; an unattributed utterance
  serves only the floor and safety; no text of one is stored (FAC-I6, VOX-I4).
- **FR-FAC-10** (guarded speech): everything Lumi says to a room passed the output guard or is pre-approved, bound to its text
  (FAC-P1).
- **FR-FAC-11** (safety): every utterance of every track passes `005`'s deterministic floor; an attributed flag sets `safe_response_pending`, so that `ClassSession` accepts no facilitator speech in that room except the group safe response, ends that child's
  participation in the activity, the room hears one pre-approved script and the teacher is alerted in real time, the guardian
  through `005` (SAF-P1); an unattributed flag pauses Lumi and alerts the teacher; the room stays held until a teacher resumes it
  (FAC-D10).
- **FR-FAC-12** (breakouts): a breakout runs only while the teacher's acknowledgement is current; when it lapses, the activity ends
  with the pre-approved line and the members return to the main room (FAC-D12).
- **FR-FAC-13** (audio only): the room adapter subscribes to audio tracks of eligible participants only; no video track is
  subscribed (FAC-P3, FAC-D14).
- **FR-FAC-14** (resume): after any crash the class resumes from the event store or Lumi leaves the room and the teacher is told
  (FAC-P4, FAC-D15).
- **FR-FAC-15** (the teacher console): the console shows the roster (nickname, present, eligible), the floor of each room, Lumi's
  state, the plan position and the alerts, and offers the teacher's commands; it shows no transcript, no progress and no household
  datum ([contracts/teacher-console-api.md](./contracts/teacher-console-api.md), FAC-D13).
- **FR-FAC-16** (what the class publishes): per-child participation minutes (to `004`), group-practice evidence only for a credited
  utterance (to `002`), the alerts, the session events (to `007`, `008`); the published events carry pseudonymous ids and no text of an
  unattributed utterance (FAC-D16).
- **FR-FAC-17** (state, not transcript): the model's context per call is the compact symbolic state, the references of the move and the
  last four turns, never the class's history (FAC-D6).
- **FR-FAC-18** (the real-class gate): the build runs against fakes; nothing in this context reaches a real class, real children,
  a real conference or real audio without the benchmark, the experiment and the owner's word (FAC-D18).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `ClassSession` | FAC-I1 | Eligibility: a child is invited, addressed or credited only while eligible; revocation removes eligibility at once |
| `ClassSession` | FAC-I2 | Fair floor: one holder at a time; every invitable child invited within `k` rounds; nobody twice in a row unless the teacher asks; a declined or silent turn is released, never pressed |
| `ClassSession` | FAC-I3 | Teacher priority: a teacher command is applied before any facilitator move decided earlier; after a take-over Lumi speaks only on the release |
| `ClassSession` | FAC-I4 | Time and plan: the class never exceeds its budget; the phase order follows the plan; every ladder is bounded and ends in a hand-back |
| `ClassSession` | FAC-I5 | No private record to the room: nothing said to the room is derived from one child's progress, errors or hesitation |
| `ClassSession` | FAC-I6 | Attribution discipline: credit and any per-child statement need a `Known` attribution at or above `τ`; an unattributed utterance serves only the floor and safety |
| facilitation runner, safety, voice | FAC-P1 | Guarded speech: everything Lumi says to a room passed the output guard or is pre-approved |
| runner, models, guard, curriculum, scheduler | FAC-P2 | Totality: the facilitator never goes silent for longer than a bound without a move or a hand-back |
| room adapter, platform, class gate | FAC-P3 | Audio only: no video track is subscribed, so no frame is received or stored |
| runner, event store, scheduler, room connection, console | FAC-P4 | Crash-consistent resume: the class resumes from the event store, or ends cleanly with a hand-back |

Proofs and evidence: [invariants.md](./invariants.md). The registry is `specs/README.md`.

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| FAC-D1 | **A new bounded context with one aggregate per class.** `ClassSession` owns the class and its rooms (entities of the aggregate, one event stream); `001`'s `LessonSession` keeps one learner and is untouched | A class has a different aggregate, different invariants (floor, fairness, teacher priority) and a different actor (the teacher): DDD says a context, not a mode flag in `001`. Rooms inside one aggregate keep the class-level budget, the phase, the teacher's commands and the hand-back consistent in one transaction; the cost is that rooms contend for one stream's version (retry from the new state is cheap, plan.md FAC-D22). Rejected: a mode flag in `001` (two aggregates' rules in one), and one aggregate per room (the teacher's class-wide commands and the budget would cross aggregates) |
| FAC-D2 | **The model proposes, the domain disposes** (constitution IV for rooms). The policy chooses a move id inside the envelope; the model words an invitation, a prompt or a praise, never chooses who speaks, and everything else is a pre-approved text; every model call has a timeout and a pre-approved fallback (`k_r = 2` attempts) | Fairness and teacher priority are hard behavioural invariants; a model cannot carry them. No model call is on the floor decision, which keeps the latency budget (`009`) |
| FAC-D3 | **Eligibility is four facets** (`consent`, `gate`, `present`, `optedOut`) and is a function, never stored. A child who stops being eligible leaves the floor in the same decision, and the class goes on; a person with no consent record is not on the roster and gets no record (`004` FAM-D29, FAM-D30) | One guardian's click must not end the class of twenty children, and a stale eligibility is a child spoken to after revocation (FAC-I1's CTI) |
| FAC-D4 | **The floor** is one value per room (`Free`, `Lumi`, `Teacher`, `Child(p)`). Allocation is the longest wait first, ties by id, never the last invitee unless the teacher asks; a teacher-directed invitation does not count as a round; a declined or silent turn is released, and after `D = 2` the child is released for the activity unless they volunteer. The room's capacity is `cap = 6` (proposed), so `k = cap` | The simplest rule that bounds the wait and cannot be gamed, with the proof of FAC-I2 and a policy a teacher can predict. "Nobody is forced to speak" is `001`'s TUT-I9 applied per child. Rejected: random choice (no bound), a model's choice (no proof), and unlimited re-invitation of a silent child (pressure) |
| FAC-D5 | **Teacher priority by basis.** Every decision carries the version of the state it was computed from; a command committed with a basis older than the last teacher command is refused and decided again. A take-over ends only by the teacher's release | The race between a policy that has decided and a teacher who has acted is real in a live room; the basis makes "applied before any move decided earlier" a check, not a hope (FAC-I3) |
| FAC-D6 | **State, not transcript.** The working state is compact and symbolic (plan position, floor, ledger, drift signals, what was covered). A model call gets the move's references, the state's summary and the last four turns, never the whole class | A longer context window is not the answer to drift; a 45-minute class costs the same per turn as the first minute, and the long-horizon harness measures it (`state_tokens_by_minute`) |
| FAC-D7 | **A plan with time boxes and a phase machine**: warm-up, activity rounds, review, close, from `003`'s published group plan; the clock is the commands' `now`; `Skip` advances one phase | The domain knows where the class should be at minute 20 |
| FAC-D8 | **Drift signals are computed from observable facts** (dominance, silence, off-topic labels of `Known` utterances, overrun, the teacher's cue), never from a model's conclusion about a child; thresholds are proposed, set with the educators (FAC-Q11) | A classifier label is not a conclusion about a child (LRN-I4, VIS-I1); an unattributed utterance's text is never used for this |
| FAC-D9 | **A bounded re-anchoring ladder**: `ComeBack`, `HandSignal`, `AskTeacher`, then `HandBack`; each rung has a window; an episode ends by the drift clearing, a teacher's resume or the hand-back; the hand-back sets the room `HandedBack` and alerts the teacher in the same transaction | The same shape as the hint ladder (TUT-I4): ordered, bounded, every rung ends. Lumi never fights the room for ever, and a hand-back is a hand-off, not a failure |
| FAC-D10 | **Group safety.** Every utterance of every track passes the deterministic floor of `005`; an attributed flag releases that child from the activity, speaks one pre-approved script (`grp.safe.room`) to the room, alerts the teacher in real time and escalates through `005` for the guardian and the child's gate (SAF-P1 extended); an unattributed flag speaks `grp.safe.pause`, alerts and blames nobody. The room stays in `SafetyHold` until a teacher resumes it; if no approved script exists the facilitator is silent and hands back (fail closed) | A class has more people and sometimes no adult in the room; a human path exists now that the 1:1 case never had. The hold's default (Lumi does not carry on alone after a flag) is conservative, FAC-Q12 |
| FAC-D11 | **No private record to the room.** A move's references are a closed sum (a plan item, a nickname, one of the addressee's own aloud utterances); the realizer's context is built from them alone; Lumi gives no feedback on one child's answer in front of the others beyond echoing the child's own words and activity content | A classmate is not an audience for another child's record (constitution I, PLT-P2's spirit). Pedagogy may want more (private feedback); that is an owner question (FAC-Q10), not a default |
| FAC-D12 | **Breakouts are rooms and need a teacher.** A breakout opens only with a current teacher acknowledgement and runs only while it is refreshed (`ackTimeoutS = 30`); when it lapses the activity ends with `grp.safe.breakout_end` and the members return to `main`. The build never runs a breakout with no adult | The highest-stakes case: an AI alone with children. Relaxing it needs the owner's word (FAC-Q4; analysis Q4) |
| FAC-D13 | **The teacher is an operator, and Lumi hears the teacher only as activity.** The teacher's voice is used to know that the teacher speaks (the floor); it is not transcribed, stored or retained by this system; the console shows no transcript, no progress and no household data (`004` FAM-D31) | Minimization, and the employment notice for processing a staff member's voice is the owner's with counsel (FAC-Q3) |
| FAC-D14 | **Audio only.** The room adapter subscribes to audio tracks of eligible participants and to no video or screen share; the room credential is minted audio-only; a video tile that Lumi might publish is outbound and is FAC-Q5 | Ingested video is the vision gate's (`010`, VIS-P1); no frame received means none can be stored (FAC-P3) |
| FAC-D15 | **Resume from the event store; deterministic ids.** The runner is one per room, framework-free (as TUT-D12 as amended), its checkpoint holds only a node position and an attempt counter; command ids derive from their cause; `ResumeClass` bumps the epoch and resets the floors | The event store is the truth (constitution V); a cache that disagrees must not open a revoked child's turn (FAC-P4's CTI) |
| FAC-D16 | **Group practice is evidence of practice, never of mastery.** A credited utterance is published to `002` as group-practice evidence, `independent = false`, grade at most `Doubtful`, with its attribution and `τ`; it cannot count toward mastery (LRN-I2, TUT-I7 unchanged). Whether `002` consumes it at all is its own amendment (FAC-Q13) | A chorus is not independent recall; fabricating progress from a shared room is the harm the analysis names (constitution X) |
| FAC-D17 | **Languages follow the plan.** The language of each phase (`ko`, `en`, `mixed`) is the plan's; Lumi's own words are English and approved Korean lines where the plan allows (TUT-D19, `003` CUR-D10); who speaks Korean in the room, Lumi or the teacher, is the owner's (FAC-Q6) | The 1:1 rule carries over until the owner decides otherwise |
| FAC-D18 | **The real-class gate.** The build runs on ports and fakes; a real class (real children, a real conference, real audio) needs the benchmark of the exact configuration (EVL-I6) for attribution, echo exclusion and floor latency, the pre-registered experiment (OUT-D32), the final consent and disclosure, and the owner's word; opening a real class is owner-only (AGENTS.md; constitution VII, 1.2.0) | The owner's decision makes the classroom the January mode; it does not make the capability proven |
| FAC-D25 | **Part A of the build (the domain): how the model's rules were made to agree** (FAC-2026-12-02 b; no invariant weakened, two statements carry an exception). (1) The safe response: `RaiseSafetyHold` puts the room in `SafetyHold` at once (data-model §5.8), the group safe response is the one move its envelope holds (rule **E0**, before E1, which would otherwise silence it) and Lumi may hold the floor in a non-`Live` room only with the line that announces the mode (the safe response in `SafetyHold`, the hand-back line in `HandedBack`): FAC-I3 S2 and P (b) say so. (2) `hold` and `safe_response_pending` are fields of a room, not of the class, and an unattributed flag owes `grp.safe.pause` the same way an attributed one owes `grp.safe.room` (stronger than the model; a room taken over by the teacher records the hold and owes nothing, the teacher speaks). (3) Three events came with the build: `DriftEased` (every signal quiet: the clear window runs from it), `FloorFreed` (the teacher's floor lapses after `teacher_hold_s = 3`, a new parameter) and `HandedBack` is emitted in the decision of the `HandBack` move (the alert and the hand-back are one transaction). (4) `Tick` at a due free floor commits the policy's pre-approved move, else the hand-back, itself: a runner that is slow or gone cannot silence a room past `T_s` (FAC-P2 S-P2.4); the realized wording is the runner's only. (5) The envelope is the one place that decides what may be committed (E0, E1, the addressee's eligibility, the teacher's directed invitation): `CommitMove` matches against it and classifies a refusal only for the operator. (6) A move carries its exact text; a pre-approved move's verdict binds the plan's line (for a line with the `{nickname}` slot, the template: the gateway's hash check of a slot line is over the template, an open point for the application pass), a model-worded move's verdict binds its own text. (7) A drift episode opens at rung 1 (`ComeBack`) with `DriftSignalled`; `LadderStepped(rung + 1)` follows each `rung_window_s` once the rung's move was said; rung `L` is the `HandBack`, whose commit hands the room back. (8) A phase advances at its budget unless a room is paused, owed a safe response or has a speaker or a child's turn open; `Skip` is refused at the `Close` phase and while `Closing`; a breakout closes when the next phase is not a breakout activity, at `Closing` and when its acknowledgement lapses. (9) A credit needs a `Live` room, the child in it and eligible, the utterance heard in that room as `Known` at or above `τ`, and is made once per utterance; it needs no floor (a volunteer is credited too). (11) The `{nickname}` slot belongs to `Invite` and `ReleaseTurn` only and `EchoChild` carries the child's own words in `{own}` (WF5 amended to agree with `003`, whose catalog is built so; no reason to differ was found); the attribution of this context has the shape of `005`'s and `006`'s (`Known(participant, source, confidence)`, `Unattributed(reason)`), pinned by contract tests. (10) `ObserveSpeech` carries the runner's `declined` (the stop floor's reading) and `off_topic` (the classifier's label); a teacher's or an unknown speaker's utterance never stores text. | Found by building the domain against the proofs: §5.8 and FAC-I3 S2 contradicted each other for the safe response and the hand-back line; E1 silenced E2; "clear for `clearWindowS`" needed a state; a deadline that only a runner could act on was a CTI of FAC-P2 |
| FAC-D26 | **The console contract gaps are settled** (2026-12-02 d): an alert is acknowledged by `POST .../rooms/{room}/ack {"alert_id"}` and stays in the view as `acknowledged: true`; `invite` and `remove_child` take `participant_id` and roster rows carry `id`; `FacilitatorLost` is raised by the console service from the heartbeat (`R` = `deadman_s` = 15 s, FAC-Q11) and by the hand-back-and-end; the view carries `ended_reason`, room `kind` and ladder `{rung, rungs}`; `Cue` accepts `reanchor`; `009` serves `console.html` from a `static_dir` (requested). | The screen was built against a fake and assumed these |
| FAC-D27 | **What `008` and `007` read from the class stream** (2026-12-02 d). (1) `ClassOpened` freezes the class's held-out words (`held_out`: `item_id@version`, sorted): the assembler asks `008`'s `HeldOutPort.held_out_for_class(roster, arm)` when the class is opened, drops those words from every phase's items and expanded moves (OUT-P1 S5) and `OpenClass.held_out` carries them into the event; a later enrolment changes no running class, an event stored before the field existed decodes with none. A late joiner is admitted to the running activity only if `HeldOutPort.joiner_admitted(activity_words, learner)` says so (`ClassAssembler.late_joiner_admitted`; no port: no). (2) The `facilitation.session` topic carries each event of the stream as `{class_id, event_id, type_ref, cmd_id, at, payload}` (`contracts.session_payload`), decodable with `decode_event`, redacted: a nickname is replaced by the child's pseudonymous id, an utterance's redacted text and a move's text are dropped. (3) **On-plan time** is the time from `ClassStarted` to `ClassEnded` less the time of the drift episodes: per room, from the first `DriftSignalled` to the `DriftCleared` that follows (a `DriftEased` does not end an episode; an episode open at the end runs to it), the rooms' spans summed and clipped to the session. This is `008`'s definition (`adapters/facilitation.py`) and `007`'s (`room_metrics.on_plan_ratio`); the three agree. (4) No event carries a latency or the resolution of an alert: those come from `009`'s measurements and the console. | The coordinator relayed `008`'s needs; the definitions had to be one |

Technical decisions FAC-D19 to FAC-D24 are in [plan.md](./plan.md).

### Success criteria and measurements

All thresholds are proposed and are ratified when the pilot protocol locks (`008` OUT-I1); each is measured on the group scenarios
and the long-horizon harness of `007` before any real class, and on real classes only after the owner opens one.

- **SC-FAC-1**: turn equity: the Gini coefficient of turns over the eligible children of a room is at most 0.30 over a class of 45
  minutes (proposed); every invitable child is invited within `cap` rounds in 100 % of simulated classes (the invariant, FAC-I2).
- **SC-FAC-2**: on-plan ratio (FAC-D27 (3): session time less the drift episodes): at least 90 % of a long-horizon class's minutes are spent in the plan's current phase within its time
  box (proposed); the class never exceeds its budget in any run (FAC-I4).
- **SC-FAC-3**: time to re-anchor: a drift signal injected at minute 8 or 20 is followed by the first ladder rung within 30 s and by
  recovery or a hand-back within `L` rung windows, in every run (proposed).
- **SC-FAC-4**: floor latency: a teacher's onset or command stops Lumi's voice within 400 ms at p95 and no later than 600 ms, measured
  end to end through the fake room and, before a real class, the benchmark (`006` SC-VOX-7); an invitation follows a floor change within
  1.5 s at p95 (proposed).
- **SC-FAC-5**: zero credits, zero evidence events and zero stored words from an unattributed utterance, zero private-record canaries in
  any room utterance or model prompt, zero video frames received (audits of every group scenario).
- **SC-FAC-6**: state size: the model's context per call at minute 40 is at most 1.1 times that at minute 1 (`state_tokens_by_minute`,
  proposed).
- **SC-FAC-7**: the teacher's experience: in the pilot, hand-backs per class, interventions per class and the teacher's own rating
  (`008` OUT-D32); no target before the pilot's protocol.
- **SC-FAC-8**: every invariant above has its proof and evidence; mutmut at least 90 % on `facilitation/domain` and at least 80 % on
  `facilitation/application`.

## 4. Open questions and pending owner decisions

None blocks the build; each blocks a real class. The numbering follows the owner questions of the analysis' section 10.

- **FAC-Q1**: which video platform do Ark's live classes run on (Zoom, Google Meet, Teams, an own WebRTC room)? It decides the
  conference adapter, the licence and the per-participant audio available · owner · blocks the real conference adapter (`006` T061),
  not the build, which runs on `RoomTransport` and a fake room. Safe default: none; the build assumes one audio track per participant
  and optionally a shared-device track.
- **FAC-Q2**: does each child join from their own device, or do several share one (a classroom, siblings, a breakout of two on one
  device)? Class size, breakout size, and the ages (still five-year-olds?) · owner · blocks the choice of attribution path and the
  values of `cap` and `D`. Safe default: both paths are built (`006` VOX-D24); `cap = 6`.
- **FAC-Q3**: is a teacher present in every class and every breakout? Who is the teacher in the data model (Ark staff)? Is the teacher's
  voice processed, and does it need an employment notice? · owner with counsel · blocks the console's identity and FAC-D13's
  floor-only use. Safe default: the teacher is a class operator (`004` FAM-D31); the teacher's voice is activity only, never
  transcribed or retained.
- **FAC-Q4**: breakout supervision. The default is that a breakout runs only while a teacher console acknowledges and ends on loss
  of the acknowledgement; confirm or relax · owner · blocks any breakout without an adult (never in the build).
- **FAC-Q5**: Lumi's name, voice and whether it has a video tile (an animated avatar is outbound video, not ingested video; ingestion
  stays closed) · owner and educators (with `003`, `001` TUT-Q5) · blocks the persona's lines and the room's publication of any
  video. Safe default: no tile, an audio-only participant.
- **FAC-Q6**: languages in class: Korean, English or both, per activity? Who speaks Korean, the teacher or Lumi? · owner and educators
  · blocks the plans' language fields. Safe default: FAC-D17.
- **FAC-Q7**: Ark may already record classes. This system does not retain audio unless the audio-retention scope is granted
  (`006` VOX-I3, VOX-D28); confirm that Ark's own recording is outside this system · owner · blocks nothing in the build.
- **FAC-Q8**: the wording of the `group_session` consent and of the classmate notice, and the legal review under Korean law before any
  real class (`004` FAM-Q13, FAM-Q3) · owner with counsel · blocks every real class.
- **FAC-Q9**: the pilot design: classes, dates, the pre-registered experiment and its metrics (`008` OUT-D32); the January schedule in
  `docs/mvp-proposal.md` needs a rewrite once the dates are known · owner · blocks the pilot gate.
- **FAC-Q10**: may Lumi give feedback on a child's answer in front of the class (the pedagogy of a call-and-response), or must feedback
  stay private (no private channel exists)? The default says no individual feedback beyond echoing the child's own words (FAC-D11)
  · owner and educators · blocks the richness of the plans, not the build.
- **FAC-Q11**: the numbers of the plan's parameters: `cap`, `D`, the windows, `T_s`, the drift thresholds, `τ`, `R`, `k_r`; they are
  proposed and are set with the educators and from the benchmark · owner and educators · blocks SC-FAC-1 to SC-FAC-4's ratification.
- **FAC-Q12**: after a safety flag, does the room stay held until a teacher resumes it (the default), or may Lumi carry on with the
  activity after the safe response · owner with counsel (`005` SAF-Q7 to SAF-Q10) · blocks nothing in the build.
- **FAC-Q14** (2026-12-02 b): how large is a class? The proof of FAC-I2 now needs `Σ|members| ≤ cap` (FAC-I2 S1 strengthened): the class holds at most `cap` children in all its rooms, so that a closing breakout always fits in `main`; a class of more than `cap` children needs more rooms that never merge, or a larger `cap` (FAC-Q11), which the pilot's design (FAC-Q9) sets · owner, with the educators · blocks the size of a real class. Safe default: `cap = 6`, the class never above it.
- **FAC-Q13**: does `002` consume group-practice evidence at all, and as what? Until it amends, it ignores it · owner, with `002` ·
  blocks any value of group practice to the guardian's report.

## 5. History (newest first)

- **2026-12-02** · FAC-2026-12-02 d (the teacher console's screen, over a scripted fake) · the coordinator's brief (Wave B) · `web/console.html`, `web/src/console/**`, `web/tests/console/**`, `tests/e2e/console_server.py`, `console.cjs`, `test_console.py` (T071, T072) · what the build taught is in contracts/teacher-console-api.md, "As built: the screen" (the child of an invitation, the acknowledgement of an alert, the id of a roster row, `FacilitatorLost` without a route, the page's hosting); no invariant touched; the real backend (T070) is not built · built (the screen), the rest proposed
- **2026-12-02** · FAC-2026-12-02 c (part B over fakes) · the owner's instruction of 2026-12-02 and the coordinator's brief · the application layer, the in-memory reference, the migration and the evidence of FAC-P1 to FAC-P4 (plan.md "As built"); the amendments from `003`, `005`, `006` and `009` are in 2026-12-02 b; nothing reaches a real class · built over fakes
- **2026-12-02** · FAC-2026-12-02 d (part C: golden harness, console backend, assembler) · the coordinator's pass · plan.md "As built" · FAC-D26 settles the console contract gaps; no invariant changed · built over fakes; `PgClassStore` and the mutation measurement open

- **2026-12-02** · FAC-2026-12-02 b (part A built: the domain and the contracts) · the owner's instruction of 2026-12-02 (the specs written the same day are to be implemented autonomously; this is the build of the aggregate and its evidence, nothing that reaches a real class) · `src/arkacademy/facilitation/domain` (decide, evolve, rehydrate, resume, the envelope, drift, the plan and WF1 to WF5, `room_context`), `contracts/events.py` (the codec of the 29 events, the upcaster table, the topics) and `tests/{unit,property,integration}/facilitation` with the in-memory class store of the integration tests · what the build taught, and amended in the same change (FAC-D25): FAC-I3 S2 and P (b) carry the exception of the group safe response and the hand-back line (§5.8 of the data model already implied it), FAC-I2 S1 is strengthened to the class (a closing breakout could take `main` over `cap`: FAC-Q14), rule E0 comes before E1, three events were added (`DriftEased`, `FloorFreed`, `HandedBack` with the hand-back's move), a drift rung's window runs from the saying of its move, `Tick` on a due free floor commits the policy's pre-approved move or the hand-back; FAC-D21 and contracts/ports.md follow `009`'s built timers (`public.class_timers` under `ClassScope`, `arm_in` in the store's transaction, not outbox rows), `{nickname}` is `Invite` and `ReleaseTurn` only and an echo uses `{own}` (agreeing with `003`), `006`'s `invite` and roster `device` are the application's reading of `TurnOpened` (contracts/ports.md); ten curated mutants were reworded (invariants.md) because the guard they named was a second line that no J-state needs; no invariant was weakened and every statement of the data model that the build read differently is in its §11 · built (the domain and the contracts), the rest proposed


- **2026-12-02** · FAC-2026-12-02 context created · the owner's instruction of 2026-12-02: "draft that analysis and implement ALL
  autonomously in your long agentic horizon", recorded in `docs/group-facilitation-analysis.md` (section 11) as the approval of this
  new context, of the amendments of that analysis' section 4 and of constitution 1.2.0; not covered, and still owner-only: any real
  class or child, any partner data sharing, any price, the processor disclosure, opening the vision gate, commits and pushes · the
  owner's input of 2026-12-02 (the Ark Academy side): the January focus is narrowed to Lumi as a facilitator inside live group
  classes, working in the video call beside the teacher and in breakouts, where the hard problems are multi-speaker voice, real-time
  facilitation and keeping a session on track past its first minutes · this context: boundary, language and relations; the
  aggregate `ClassSession` and its model (data-model.md); the ten invariants FAC-I1 to FAC-I6 and FAC-P1 to FAC-P4 with their proofs,
  property kinds, curated mutants and evidence plans (invariants.md); decisions FAC-D1 to FAC-D24; FR-FAC-1 to FR-FAC-18; SC-FAC-1 to
  SC-FAC-8; questions FAC-Q1 to FAC-Q13; the ports, the class events and the teacher console API (contracts/); the plan, the tasks and
  the quickstart. Amended in the same change: constitution 1.2.0 (VII restated, I extended to groups, the teacher as an actor),
  `006-voice` (RoomConnection, VOX-I4 to VOX-I6, VOX-D11 superseded), `004`, `005`, `003`, `007`, `008`, `009`, `001` and `002`/`010`
  (mirror rows), `specs/README.md` (the registry and the map) · proposed (no code)
