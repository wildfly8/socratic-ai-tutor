# Lumi as a facilitator in live group classes: impact analysis

**Date**: 2026-12-02 (Pacific) · **Status**: draft for the owner; the owner's instruction of 2026-12-02 ("draft that analysis and
implement ALL autonomously") is recorded as the approval to build what is proposed here (a new context, amendments to the
others, a constitution amendment). Everything that reaches real children, families, partners or prices stays owner-only
(AGENTS.md); nothing here changes that.

## 1. The decision and what it reverses

**Input** (the Ark Academy side, 2026-12-02): the January focus is narrowed to Lumi as a **facilitator inside live group
classes**, working in the video call alongside the teacher and in breakouts. The hardest problems are **multi-speaker voice**,
**real-time facilitation** and **keeping a session on track past the first few minutes**, not a 1:1 tablet tutor.

**What this reverses in our own documents**
- `docs/mvp-proposal.md` open decision 1 ("tutor, classroom assistant or platform?": a one-child tutor at home) and "not a
  classroom assistant".
- `006-voice` VOX-D11 (the product stays one child per connection; a classroom mode needs an amendment with invariants of its
  own, starting with speaker attribution) and VOX-I1 (one speaker at a time).
- Constitution VII: a deployment mode (a classroom with group audio) enters the product only after (1) a capability
  benchmark of the exact partner configuration passes (EVL-I6) and (2) a pre-registered experiment shows incremental value
  with no privacy, safety or latency regression (OUT-D6).

**What we keep from VII.** The owner's decision makes the classroom the January deployment mode; it does not make the
capability *proven*. So the build proceeds, but the gates stay where they were: the benchmark (EVL-I6) and the experiment
(OUT-D6) decide whether Lumi runs in a **real** class, and opening a real class is an owner action. VII is amended to say
exactly that (constitution 1.2.0, section 6).

**What survives untouched.** Consent and per-child isolation, the camera gate, the draft-text lock, the evaluation layers,
the outbox and platform plumbing, the parent portal. The 1:1 tablet tutor stays as a supported mode and as the reference
implementation of the lesson rules; it is no longer the January focus.

## 2. The three hard problems, stated technically

### 2.1 Multi-speaker voice: who said that?

In a video call there are two situations, and they are very different:

| Situation | What the audio looks like | Attribution |
|---|---|---|
| **Own device**: each child joins from a device | One audio track per participant, tagged by the conference platform | By **track**: the speaker is the participant that owns it. No diarization. Confidence is 1 for identity, but not for "this is the child and not a sibling or a parent beside them" (the track is a household, not a person) |
| **Shared microphone**: several children in one room (a classroom, siblings on one tablet, a breakout of two on one device) | One mixed track | **Diarization** (a partner capability, to be benchmarked) with a confidence; below a threshold the utterance is **unattributed** |

So the design is **attribution by evidence, with a confidence and an honest "unknown"** (VOX-D11 already says the rule: a
response is credited to a child only above a confidence threshold, otherwise it is unattributed, never credited to another
child). The new part is to make it a first-class concept: every utterance reaching the facilitator carries an
`Attribution = Known(participant, source, confidence) | Unattributed(reason)`; progress evidence (002) and any
per-child statement by Lumi need a `Known` attribution above the threshold; safety (005) treats an unattributed flag
conservatively (the teacher is alerted, no child is blamed or credited).

Also in 2.1: **overlapping speech** (two children at once; the teacher and a child at once), **per-track endpointing**
(each track has its own voice-activity state), **the teacher always wins** (Lumi yields the floor within a bounded time
when a teacher speaks or issues a command), and **echo**: Lumi's own voice comes back through the room's microphones and
must not be transcribed as a child (self-echo exclusion by track identity and by a reference signal).

### 2.2 Real-time facilitation: who talks when, and what does Lumi do?

A 1:1 tutor reacts to one child. A facilitator **allocates attention**: it decides whose turn it is, how long to wait, when
to invite a quiet child, when to let children talk to each other, when to hand back to the teacher. That is a **policy
over a roster with a clock**, which is exactly the kind of thing the constitution says belongs in the **symbolic core**
(principle IV: the model proposes words, the domain disposes). So:

- A new aggregate, `ClassSession`, owns: the roster and each participant's *eligibility* (consent, present, opted out of
  speaking), the **floor** (who may speak now), the **turn ledger** (turns taken per child), the **activity plan** and the
  current phase, the **time budget**, the teacher's commands, and the **drift state** (2.3).
- The model never decides *who* speaks; it only words an invitation the domain has chosen ("Ji-woo, would you like to try?"),
  from a pre-approved or guarded set (TUT-P1 carries over as FAC-P1).
- Fairness is an invariant, not a hope: no child with consent and eligibility waits more than *k* allocation rounds without
  an invitation, no child is invited twice in a row unless the teacher asks, and **nobody is forced to speak** (a child who
  declines or stays silent is released for a round, never pressed; this is TUT-I9's "a child's request to stop is honoured",
  applied per child).
- Breakouts are **rooms**: each room is its own facilitation context (a small roster, a local floor), under one class plan
  and one teacher console. A breakout without a teacher in it is the highest-stakes case (2.4).

### 2.3 Staying on track past the first few minutes

Why sessions drift: attention decays, off-topic talk accumulates, a model that keeps a long chat history degrades, and nobody
notices until the plan is lost. The design answer is **not a longer context window**:

- **State, not transcript.** The facilitator's working state is a compact, symbolic summary (plan position, floor, turn
  ledger, drift signals, what has been covered). Each model call gets that summary plus the last few turns, never the whole
  session. A 45-minute class costs the same per turn as the first minute.
- **A plan with time boxes and a phase machine** (warm-up, activity rounds, review, close). The domain knows where the class
  *should* be at minute 20.
- **Drift signals** computed deterministically from observable facts: participation entropy (one child dominating),
  silence length, off-topic classifier labels (a classifier label, never a conclusion about a child, as LRN-I4 / VIS-I1
  require), overrun against the time box, teacher cues.
- **A bounded re-anchoring ladder** drawn from pre-approved moves ("let's come back to our word", "everyone show me with your
  hands", "ask the teacher"), the same shape as the hint ladder (TUT-I4): ordered, bounded, every rung ends, the last rung is
  **hand back to the teacher** with a visible alert. Lumi never fights the room for ever.
- **Long-horizon evaluation** (section 6): 30 to 45 minute simulated classes with injected drift. Drift is measured, not
  asserted.

### 2.4 The new safety surface

A class has more people, more chances for harm, and sometimes no adult in the room. The rules:
- Every attributed utterance passes the same input guard (005); a flag from any child ends **that child's participation**
  in the activity, triggers the safe response *to the room* from a pre-approved script, and alerts the teacher in real time
  (a human path that the 1:1 case never had) and the child's guardian (SAF-P1 unchanged).
- An **unattributed** flag alerts the teacher and the facilitator pauses; it blames no child.
- **No per-child private data is said to the group** (progress, mistakes, hesitation, anything from 002): a classmate is
  not an audience for another child's record (PLT-P2's spirit; a new invariant, FAC-I5).
- **Breakout without a teacher**: a configuration the owner must approve (open question Q4). The default in the build is
  that Lumi runs a breakout only while a teacher console is connected and acknowledging, and ends the breakout activity
  on loss of that acknowledgement.

## 3. Where it lives: a new context, `011-facilitation` (FAC)

DDD says a different aggregate with different invariants and a different actor (the teacher) is a different context, not a
mode flag in `001-tutoring`. `001` keeps one learner per `LessonSession`; `011` owns the class.

**`011-facilitation` owns**: `ClassSession` (class and rooms), the roster eligibility rules, the floor and turn ledger, the
activity plan and phase machine, drift and the re-anchoring ladder, the teacher's commands and console contract, the
facilitation moves (as ids; the texts are `003`'s), the group safety dispositions, the facilitation runner (turn graph
for a room) and its ports.

**Relations** (each mirrored in the other context's table):
| Other context | 011 receives | 011 gives |
|---|---|---|
| 006 voice | attributed final transcripts per participant, floor and overlap events, echo-excluded | speakable utterances to a room (one outbound voice), floor-yield requests |
| 004 family | per-child **group-session eligibility** (consent scope `group_session`, gate), the roster's guardians | session start and end, per-child participation minutes (the daily ledger counts group time) |
| 005 safety | guards, verdicts, group scripts | flags per attribution, teacher alerts |
| 003 curriculum | published **group activity plans** and pre-approved facilitation moves, Korean first | which plan and version ran |
| 002 progress | nothing | evidence events, **only for `Known` attributions above the threshold** |
| 001 tutoring | the realization and classification ports (reused), the stop floor | nothing; `LessonSession` is untouched |
| 007 evaluation | drives the room through test ports | session events, benchmark inputs |
| 008 outcomes | class-level exposure designs | session events |
| 009 platform | model gateway, outbox, scheduler, scopes | telemetry, jobs |
| 010 vision | nothing, by design | **no video subscription**: FAC-P3 |

## 4. Amendments by context (what each owner changes)

| Context | Amendment | New or changed invariants |
|---|---|---|
| **Constitution** | 1.2.0: VII restated (classroom mode is the January deployment mode; the benchmark and the experiment still gate a real class); I extended to groups (consent per child, classmates are not an audience, no video ingestion); a new section on the teacher as an actor | none weakened |
| **006 voice** | A multi-participant room: `RoomConnection` beside `VoiceConnection` (VOX-I1 stays for 1:1, restated as "one speaker at a time **per connection**"); per-participant tracks, attribution, overlap, echo exclusion, floor-yield; the diarization port and the mixed-track path; group-audio PoC harness becomes the benchmark for the mixed-track path | VOX-I4 attribution confidence rule (never credit another child), VOX-I5 floor and yield, VOX-I6 echo exclusion; VOX-I3 (audio retention) extended to room audio |
| **004 family** | Consent scope `group_session` (separate, never implied by core); roster eligibility; guests and siblings; the processor disclosure for the conference and diarization processors (owner-only to publish); the **teacher** as a role (class operator), not a guardian | FAM-I1 extended (scopes); FAM-P2 extended (conference processor); a teacher-role rule in FAM-D |
| **005 safety** | Group safe-response scripts (Korean first), attributed and unattributed flags, teacher alert as a notification channel | SAF-P1 extended to class sessions |
| **003 curriculum** | Group activity plans (call-and-response, pair prompts, hand signals, a song), facilitation moves with Korean text and a leak spec where a word is concealed, teacher guide; the persona's name and voice lines (Lumi) | CUR-I2 applies to group plans |
| **007 evaluation** | Group scenario family `GS-GRP-nn`, a multi-child simulator, long-horizon scenarios with drift injection, and `EVL-I6` benchmarks for attribution (diarization error, speaker-attributed word error, overlap handling) and for echo exclusion | none weakened; EVL-I6 gets group benchmarks |
| **008 outcomes** | A facilitator-in-class pilot design (class and child level outcomes; the exposure that 1:1 excluded is now the intervention); held-out words per child still confined | OUT-P1 extended (a held-out word is never used in a group activity) |
| **009 platform** | Real-time room transport port and latency budget (end-to-end target for an invitation after a floor change), per-participant isolation in prompts and caches, teacher console routes, scheduler jobs for class timers | PLT-P2 extended (a group prompt contains no other child's record) |
| **010 vision** | No change; a tripwire proves the room adapter subscribes to audio only | VIS-P1 unchanged; FAC-P3 |
| **001 tutoring** | Reused ports only; one note in its History that the group facilitator is `011` | none |

## 5. New invariants (draft; each gets a proof sketch, property tests and curated mutants in `011`'s `invariants.md`)

Aggregate (`ClassSession`):
- **FAC-I1 Eligibility.** A child is invited, addressed or credited only while eligible (consent scope `group_session`
  granted and not revoked, gate open, present, not opted out). Revocation removes eligibility at once.
- **FAC-I2 Fair floor.** One holder of the floor at a time; every eligible child is invited within *k* rounds; nobody is
  invited twice in a row unless the teacher asks; a declined or silent turn is released, never pressed.
- **FAC-I3 Teacher priority.** A teacher command (pause, skip, take over, end) is applied before any facilitator move that
  was decided earlier; after `take over`, the facilitator speaks only on the teacher's release.
- **FAC-I4 Time and plan.** The class never exceeds its time budget; the phase order follows the plan; every re-anchoring
  ladder is bounded and ends in a hand-back to the teacher.
- **FAC-I5 No private record to the room.** Nothing said to the room is derived from one child's progress, errors or
  hesitation (only the activity's own content, and the child's own words when that child chose to say them aloud).
- **FAC-I6 Attribution discipline.** Evidence and any per-child statement need a `Known` attribution above the threshold
  (shared with VOX-I4); an unattributed utterance can be used only for floor and safety.

Process:
- **FAC-P1 Guarded speech.** Everything Lumi says to a room passed the output guard or is pre-approved (TUT-P1 for rooms).
- **FAC-P2 Totality.** The facilitator never goes silent for longer than a bound without a move or a hand-back (TUT-P3 for
  rooms).
- **FAC-P3 Audio only.** The room adapter subscribes to no video track; no frame is received, so none can be stored.
- **FAC-P4 Crash-consistent resume.** After a crash the class resumes with the roster, the floor, the ledger and the plan
  position recovered from the event store, or ends cleanly with a hand-back (V, as TUT-P2).

## 6. Evaluation and the experiment

- **Layer 1 (benchmarks, EVL-I6).** Attribution on own-device tracks (identity, household versus child), diarization on
  shared microphones (diarization error, speaker-attributed word error, overlap), echo exclusion, end-to-end floor latency.
  The **partner choice is empirical**: track-based attribution needs no vendor; diarization candidates (the Azure Speech
  conversation transcription configuration and the Korean research partner) are measured, and a config that does not pass is
  not used for a real class.
- **Layer 2 (golden and simulated).** `GS-GRP-nn` scenarios: a quiet child, a dominating child, two children at once, the
  teacher interrupting, a safety flag in a breakout, a consent revocation mid-class, a crash at minute 25, drift injection
  at minutes 8 and 20. The child simulator becomes a **multi-child simulator** (several Korean learner personas in one
  room). Long-horizon metrics: on-plan ratio, turn equity (Gini), time to re-anchor, teacher interventions, hand-backs.
- **Layer 3 (pilot).** Facilitator-in-class outcomes and the teacher's experience; the experiment (OUT-D6) is pre-registered
  before any real class. Opening a real class is owner-only.

## 7. What can be built now, and what cannot

**Buildable without keys or owner decisions** (ports and fakes, the same method as the first ten contexts): the whole
`ClassSession` domain with its proofs and mutation evidence, the facilitation runner, the room and attribution model in
`006` with a fake room, the diarization and conference ports with fakes, the consent scope and roster gate in `004`, group
safety in `005`, group plans and moves in `003` (drafts, marked so), the group scenarios, the multi-child simulator and the
long-horizon harness in `007`, the pilot records in `008`, the platform ports in `009`, and the **teacher console** (a web
screen: roster, who has the floor, Lumi's state, pause and take over and end, alerts) in `web/`.

**Blocked on an owner decision or a key**: the real conference adapter (which platform Ark's classes run on), the real
diarization vendor adapter and its benchmark data (consented recordings, owner-only), Azure and model keys, the final
Korean texts, the processor disclosure, the pilot protocol, anything with real children.

## 8. Build order

1. **Specs** (this week): the constitution amendment, the new context `011` (spec, plan, tasks, invariants, data model,
   contracts, quickstart), the amendments above in each context, the registry and the context map, all passing
   `check_invariants.py`.
2. **Domain and evidence**: `ClassSession` with proofs, property tests and curated mutants; `006` room attribution; `004`
   group scope; `005` group safety.
3. **Application and adapters**: the facilitation runner over fake ports; the in-memory and PostgreSQL stores; the teacher
   console API.
4. **Evaluation**: group scenarios, the multi-child simulator, long-horizon runs, the benchmark harness for attribution.
5. **Web**: the teacher console.
6. **Integration, converge, verification**, then the owner's decisions (below) decide the real adapters.

## 9. Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| Misattribution in a shared room | A privacy leak and fabricated progress (X, PLT-P2) | Confidence threshold and "unattributed" as a first-class state (VOX-I4, FAC-I6); benchmark before use |
| Lumi talking over the teacher or over children | Destroys the class | Floor invariant, teacher priority (FAC-I2, FAC-I3), bounded yield time measured in the benchmark |
| Drift and degradation in long sessions | The owner's named hard problem | Symbolic state, time boxes, bounded ladder, long-horizon evaluation |
| Latency in a multi-party call | Invitations that arrive late break turn-taking | End-to-end budget in 009, measured; one outbound voice; no model call on the floor decision |
| An AI alone with children in a breakout | Highest safety and legal stakes | Teacher acknowledgement required; ends on loss; owner decision Q4 |
| Consent for classmates and guests | PIPA applies to every child heard | Eligibility per child; unconsented voices are dropped at the edge |
| Scope: the plan is large and the date is near | Quality over breadth | Fakes everywhere; real adapters wait for decisions; the 1:1 tablet remains as the fallback |

## 10. Questions for the owner (none blocks the build; each blocks a real class)

1. **Platform**: which video platform do Ark's live classes run on (Zoom, Google Meet, Teams, an own WebRTC room)? It decides
   the conference adapter, the licence and the per-participant audio available.
2. **Devices and rooms**: does each child join from their own device, or do several share one (classroom, siblings)? Class
   size, breakout size, and the ages (still five-year-olds?).
3. **Teacher in the loop**: is a teacher present in every class and every breakout? May Lumi run a breakout with no adult
   in the room (Q4)? Who is the teacher in the data model (Ark staff)? Does their voice get processed (employment notice)?
4. **Breakout supervision**: the default in the build is that a breakout runs only while a teacher console acknowledges.
   Confirm or relax.
5. **Persona and voice**: Lumi's name, voice and whether it has a video tile (an animated avatar is outbound video, not
   ingested video; ingestion stays closed).
6. **Languages in class**: Korean, English or both, per activity? Who speaks Korean, the teacher or Lumi?
7. **Recording**: Ark may already record classes. Lumi does not retain audio unless the audio-retention scope is granted
   (VOX-I3); confirm that Ark's own recording is out of scope for this system.
8. **Consent**: wording of the `group_session` scope and the classmate notice; legal review before any real class.
9. **Pilot design**: classes, dates, the pre-registered experiment and its metrics (`008`); the January schedule in
   `docs/mvp-proposal.md` needs a rewrite once the dates are known.

## 11. Approval record

- 2026-12-02: the owner's instruction "draft that analysis and implement ALL autonomously in your long agentic horizon" is
  taken as the approval of: the new context `011-facilitation`, the amendments in section 4 and the constitution
  amendment 1.2.0. Not covered, and still owner-only: any real class or child, any partner data sharing, any price, the
  processor disclosure, opening the vision gate, commits and pushes (each needs "commit then push").
