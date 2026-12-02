# ArkAcademy AI Tutor specs: one spec per bounded context

**Rule** (constitution, principle II; carried over from the owner's rule in `mts-cloud`). A spec is a **bounded context**
(DDD), not a feature. There is one spec per context. A later change is a **dated amendment inside the owning context's
spec** (its History, and its Current model when a decision changes); a change that spans contexts is an amendment in each
context it changes, cross-linked. A new spec is created only for a **new bounded context**, with the owner's approval.

## The contexts

| Spec | Code | Kind | Owns |
|---|---|---|---|
| [001-tutoring](001-tutoring/spec.md) | TUT | core | The lesson: the `LessonSession` aggregate (envelope, policy, hint ladder, concealment, stop, budget, safety stop, resume context), lesson assembly, understanding, realization, the LangGraph turn graph, checkpointing and resume |
| [002-learner-progress](002-learner-progress/spec.md) | LRN | supporting | Student state over time: evidence, mastery from confident recall only, the review schedule, due reviews, the guardian's progress view and weekly report |
| [003-curriculum](003-curriculum/spec.md) | CUR | supporting | Words, lesson plans, courses, teaching assets, fallbacks, leak specs (Hangul transliterations included), Korean first-language lines, sources and licences, educator review and publication, retrieval, the anti-corruption layers to Ark Academy's curriculum (and later MIT's Day of AI); group activity plans, facilitation moves and the teacher guide |
| [004-family](004-family/spec.md) | FAM | supporting | Guardians, child profiles, verified guardian consent under the family's law (PIPA for the pilot) and its scopes, the disclosure of processors, the AI notice, the `group_session` scope, the child gate (consent, safety block, lease of either kind, daily ledger with class minutes), the teacher as a class operator, entitlement, deletion, the parent portal |
| [005-safety](005-safety/spec.md) | SAF | supporting | Input and output guards in English and Korean, the grounding check, verdicts, pre-approval, incidents, guardian safety notices, the group safe-response scripts and the teacher alert |
| [006-voice](006-voice/spec.md) | VOX | generic | The voice gateway (Pipecat: VAD, speech recognition of Korean children's English, synthesis, barge-in), the talk screen, speech-vendor adapters, the room (`RoomConnection`: per-participant tracks, attribution, floor and yield, echo exclusion, the diarization and mixed-track path), the group-audio benchmark harness, audio retention |
| [007-evaluation](007-evaluation/spec.md) | EVL | supporting | Capability benchmarks of partner configurations (the PoC level), layers 1 and 2: golden scenarios at tiers T0–T3, the child simulator (Korean learners included), the rubric, calibrated LLM judges, educator review, the release verdict, the group scenarios `GS-GRP`, the multi-child simulator and the long-horizon harness |
| [008-outcomes](008-outcomes/spec.md) | OUT | supporting | Layer 3 and the MVP acceptance: the Korean pilot with Ark Academy families, enrollment, assessments, outcome metrics, willingness to pay and unit economics, the acceptance decision, the evidence package, the vision gate, the facilitator-in-class pilot design (OUT-D32) |
| [009-platform](009-platform/spec.md) | PLT | generic | Build, CI and evidence gates, deploy, the model gateway and its inference geography, telemetry with redaction, learner isolation, the processor registry, the outbox relay, real-time room credentials and latency budget, class timers, the teacher console's hosting and scopes, migrations, the shared kernel |
| [011-facilitation](011-facilitation/spec.md) | FAC | core | Lumi as a facilitator in live group classes: the `ClassSession` aggregate (rooms, roster eligibility, the fair floor and turn ledger, the plan and phase machine, drift and the bounded re-anchoring ladder, the teacher's commands, group safety, resume), the facilitation runner, the teacher console API and screen |
| [010-vision](010-vision/spec.md) | VIS | generic, gated | The camera as a source of observations, never conclusions: the vision partner's anti-corruption layer (Nuance Lab), the observation language, ephemeral frames, the gate; only the technical PoC until `008`'s experiment admits it |

The executive summary of the January 2027 MVP proposal (strategy and market, scope, architecture, evaluation framework,
acceptance criteria, the two tracks) is [docs/mvp-proposal.md](../docs/mvp-proposal.md).

**January deployment mode** (owner's decision, 2026-12-02): Lumi as a facilitator in live group classes (`011-facilitation`, [docs/group-facilitation-analysis.md](../docs/group-facilitation-analysis.md), constitution 1.2.0). The build proceeds on ports and fakes; the benchmark (`007` EVL-I6) and the experiment (`008` OUT-D32) still gate a real class, and opening one is owner-only. The 1:1 tablet tutor stays a supported mode.

**Two tracks** (owner's strategy analysis, 2026-11-27). The *product MVP* is one complete workflow: a Korean five-year-old
learning English vocabulary by voice at home, piloted with Ark Academy's families (contexts 001–009). The *technical PoC*
runs in parallel and measures the partners' capabilities (recognition of Korean children's English, the Korean research
partner's group audio, Nuance Lab's vision) as capability benchmarks (`007` EVL-I6), offline and outside the pilot build
(`006` VOX-D11, superseded 2026-12-02 by VOX-D22 to VOX-D28 for the classroom; `010-vision`). The educational problem sets the product's scope; a capability enters the product only
after its benchmark and a value experiment.

## Context map

Each spec's section 2 holds its relations; every relation appears in both specs (`tools/check_invariants.py` checks it).

```mermaid
flowchart LR
  VOX["006 Voice"] -- "final transcripts" --> TUT["001 Tutoring (core)"]
  TUT -- "speakable utterances, fencing" --> VOX
  CUR["003 Curriculum"] -- "published plans, leak specs, retrieval" --> TUT
  LRN["002 Learner progress"] -- "due reviews" --> TUT
  TUT -- "evidence events (outbox)" --> LRN
  FAM["004 Family"] -- "child gate (FAM-D3)" --> TUT
  SAF["005 Safety"] -- "guards, verdicts, scripts" --> TUT
  TUT -- "escalations (outbox)" --> SAF
  CUR -- "pre-approval requests" --> SAF
  OUT["008 Outcomes"] -- "held-out words" --> TUT
  TUT -- "session events" --> OUT
  EVL["007 Evaluation"] -- "drives (test ports), reads events" --> TUT
  EVL -- "verdicts, rubric scores, reviews" --> OUT
  EVL -- "signed release verdict" --> PLT["009 Platform"]
  PLT -. "model gateway, telemetry, outbox, db, deploy, scopes, processor registry" .-> TUT
  VIS["010 Vision (gated)"] -. "cues, after the gate only" .-> TUT
  VIS -- "PoC runs" --> EVL
  OUT -- "vision-gate decision" --> VIS
  FAM -- "vision scope, disclosure" --> VIS
  FAC["011 Facilitation (core)"] -- "speakable utterances, floor yields, eligible roster" --> VOX
  VOX -- "attributed transcripts, floor events (room)" --> FAC
  FAM -- "class gate, group_session, class lease" --> FAC
  FAC -- "participation minutes, ClassParticipation.remove" --> FAM
  SAF -- "room guards, group scripts" --> FAC
  FAC -- "attributed and unattributed flags, teacher alert" --> SAF
  CUR -- "group plans, facilitation moves" --> FAC
  FAC -- "group-practice evidence (Known only)" --> LRN
  EVL -- "drives (facilitation harness), group scenarios" --> FAC
  FAC -- "class events" --> OUT
  OUT -- "class held-out words" --> FAC
  PLT -. "model gateway, scheduler, outbox, scopes, room credentials" .-> FAC
  FAC -. "no video subscribed (FAC-P3)" .-> VIS
  ARK[["Ark Academy curriculum (outside)"]] -- "drafts via ACL" --> CUR
  KRP[["Korean research partner (outside)"]] -. "group audio: benchmark, candidate diarizer" .-> VOX
  CONF[["Conference platform (outside, FAC-Q1)"]] -. "audio tracks only" .-> VOX
  NUA[["Nuance Lab (outside)"]] -. "observations via ACL, PoC only" .-> VIS
```

## Invariant registry

Every aggregate and process invariant, with its proof and evidence in the owning context's `invariants.md`
(constitution, principle III). `tools/check_invariants.py` checks that this table, the contexts' tables, the
`invariants.md` files and the tasks agree.

| Invariant | Context | Kind | Aggregate or process | Statement |
|---|---|---|---|---|
| TUT-I1 | 001-tutoring | aggregate | `LessonSession` | Lifecycle: legal transitions, terminal states absorb, completed means every graded step resolved |
| TUT-I2 | 001-tutoring | aggregate | `LessonSession` | Command identity, fencing and time |
| TUT-I3 | 001-tutoring | aggregate | `LessonSession` | One open question; responses attributed to the prompt they answer |
| TUT-I4 | 001-tutoring | aggregate | `LessonSession` | Hint ladder: levels in order, bounded, every question ends |
| TUT-I5 | 001-tutoring | aggregate | `LessonSession` | Hint versus answer: reveal only after the ladder or on frustration, never withheld after that |
| TUT-I6 | 001-tutoring | aggregate | `LessonSession` | Concealment: no word said before its question is resolved; held-out words never |
| TUT-I7 | 001-tutoring | aggregate | `LessonSession` | Learned only by a confidently heard, independent recall; the evidence grade is the answer's own |
| TUT-I8 | 001-tutoring | aggregate | `LessonSession` | The five recovery items are always derivable from the event store |
| TUT-I9 | 001-tutoring | aggregate | `LessonSession` | Stop and time budget honoured |
| TUT-I10 | 001-tutoring | aggregate | `LessonSession` | After an unsafe input, only the safe response, then the end |
| TUT-P1 | 001-tutoring | process | turn graph, safety, voice | Guarded speech |
| TUT-P2 | 001-tutoring | process | turn graph, checkpointer, event store, connections | Crash-consistent resume |
| TUT-P3 | 001-tutoring | process | turn graph, models, guard, curriculum | Turn totality: the tutor never goes silent |
| LRN-I1 | 002-learner-progress | aggregate | `LearnerProgress` | State is the fold of the evidence set (idempotent, order independent) |
| LRN-I2 | 002-learner-progress | aggregate | `LearnerProgress` | Mastery needs independent, confidently heard recall in two sessions on two days |
| LRN-I3 | 002-learner-progress | aggregate | `LearnerProgress` | Boxes 1–5, schedule consistent |
| LRN-I4 | 002-learner-progress | aggregate | `LearnerProgress` | Guardian reports state only what the evidence shows: no unverified recall as learned, no feelings, attention, comparisons or model text |
| LRN-P1 | 002-learner-progress | process | outbox, relay, consumer, child gate | Evidence takes effect exactly once, never after revocation |
| CUR-I1 | 003-curriculum | aggregate | `Course` | Prerequisites acyclic and respected by the course order |
| CUR-I2 | 003-curriculum | aggregate | `LessonPlan` | Published means complete, leak-free (Hangul transliterations included), readable, licensed for commercial use, approved; also group plans (leak-free along phases, with an approved teacher guide) |
| CUR-I3 | 003-curriculum | aggregate | `LessonPlan` | Published content never changes |
| CUR-P1 | 003-curriculum | process | publication, index, retrieval | Retrieval confined to approved teaching assets of the pinned version |
| FAM-I1 | 004-family | aggregate | `ChildGate` | Consent lifecycle and epoch; the `group_session` scope is separate and never implied by `core` |
| FAM-I2 | 004-family | aggregate | `ChildGate` | Daily minutes ledger within the day's limit; class minutes within the class limit |
| FAM-I3 | 004-family | aggregate | `ChildGate` | Start gate, one lease of either kind (lesson or class), safety blocks cleared only by a guardian |
| FAM-P1 | 004-family | process | child gate, every child-data writer | Nothing written after revocation or deletion, class-store rows included |
| FAM-P2 | 004-family | process | child gate, processor registry, outbound adapters | A child's data reaches only the processors, countries and purposes the guardian accepted; a mixed track only under the tokens of every child it may carry |
| SAF-I1 | 005-safety | aggregate | verdict store | Verdicts immutable, bound to their text; pre-approval needs a person |
| SAF-I2 | 005-safety | aggregate | verdict store | Output verdicts fail closed, grounding included: no unsupported claim is allowed |
| SAF-I3 | 005-safety | aggregate | `SafetyIncident` | Incidents close only after notification and review; a class-level incident closes after the teacher alert |
| SAF-P1 | 005-safety | process | session, gate, incident, notifier | Escalation blocks new lessons atomically and notifies a guardian, in class sessions too; an unattributed flag blocks no child |
| VOX-I1 | 006-voice | aggregate | `VoiceConnection`, `RoomConnection` | One speaker at a time per connection |
| VOX-I2 | 006-voice | aggregate | `VoiceConnection` | Stable transcript identity and fencing at the edge |
| VOX-I3 | 006-voice | aggregate | `VoiceConnection`, `RoomConnection` | Audio retention follows the current scope; room audio needs every holder's scope |
| VOX-I4 | 006-voice | aggregate | `RoomConnection` | Attribution confidence: credited to a child only at or above the threshold and only on that child's own evidence, never to another child |
| VOX-I5 | 006-voice | aggregate | `RoomConnection` | Floor and yield: the one outbound voice stops when the teacher speaks or a yield is asked, is never resumed, and is paced within a bounded lead |
| VOX-I6 | 006-voice | aggregate | `RoomConnection` | Echo exclusion: Lumi's own voice is never an utterance, never credited, never a barge-in |
| EVL-I1 | 007-evaluation | aggregate | `ScenarioSuite`, `Rubric`, `JudgeConfig` | A referenced version never changes |
| EVL-I2 | 007-evaluation | aggregate | `EvaluationRun` | Run completeness and verdict finality |
| EVL-I3 | 007-evaluation | aggregate | `EvaluationRun` | Hard-gate soundness, child-path capability validations included |
| EVL-I4 | 007-evaluation | aggregate | `JudgeConfig`, `Calibration` | Judge eligibility tied to the exact configuration |
| EVL-I5 | 007-evaluation | aggregate | `ReviewBatch` | Blinded, overlapping educator review |
| EVL-I6 | 007-evaluation | aggregate | `CapabilityBenchmark` | A partner capability is validated only by a complete run on a frozen dataset with that exact configuration, until it expires; coverage of the room (attribution, echo, floor latency) included |
| EVL-P1 | 007-evaluation | process | evaluation, deploy | Release gate |
| EVL-P2 | 007-evaluation | process | scenario runner | Replay determinism of T0 and T1 |
| OUT-I1 | 008-outcomes | aggregate | `PilotProtocol` | Protocol lock |
| OUT-I2 | 008-outcomes | aggregate | `AssessmentSession` | Assessment neutrality and completeness |
| OUT-I3 | 008-outcomes | aggregate | `Enrollment` | Assignment fixity and balance |
| OUT-I4 | 008-outcomes | aggregate | `AssessmentSession` | Delayed-test spacing |
| OUT-I5 | 008-outcomes | aggregate | `AcceptanceDecision` | Reproducible, final acceptance decision |
| OUT-P1 | 008-outcomes | process | enrollment, assembler, concealment | Held-out confinement, group activities included (the class held-out set) |
| PLT-P1 | 009-platform | process | telemetry pipeline | Telemetry carries no child's words or personal data |
| PLT-P2 | 009-platform | process | repositories, row-level security, prompt assembly, reports, caches | One learner's data never reaches another learner or another family; a group prompt contains no child's record |
| VIS-I1 | 010-vision | aggregate | `VisionSession` | Observations are observable behaviours with confidence, never interpretations of the child's mind |
| VIS-I2 | 010-vision | aggregate | `VisionSession` | Frames are ephemeral: at most 2 seconds, never written anywhere |
| VIS-P1 | 010-vision | process | client camera, vision route, child gate, configuration | Camera only with the gate open, the vision scope and a current connection |
| FAC-I1 | 011-facilitation | aggregate | `ClassSession` | Eligibility: a child is invited, addressed or credited only while eligible; revocation removes eligibility at once |
| FAC-I2 | 011-facilitation | aggregate | `ClassSession` | Fair floor: one holder; every invitable child invited within `k` rounds; nobody twice in a row unless the teacher asks; a declined or silent turn is released, never pressed |
| FAC-I3 | 011-facilitation | aggregate | `ClassSession` | Teacher priority: a teacher command is applied before any move decided earlier; after a take-over Lumi speaks only on the release |
| FAC-I4 | 011-facilitation | aggregate | `ClassSession` | Time and plan: never over the budget, phase order follows the plan, every ladder is bounded and ends in a hand-back |
| FAC-I5 | 011-facilitation | aggregate | `ClassSession` | No private record to the room: nothing said to the room is derived from one child's progress, errors or hesitation |
| FAC-I6 | 011-facilitation | aggregate | `ClassSession` | Attribution discipline: credit and per-child statements need a `Known` attribution at or above the threshold; an unattributed utterance serves only the floor and safety |
| FAC-P1 | 011-facilitation | process | runner, safety, voice | Guarded speech for rooms: everything Lumi says to a room passed the output guard or is pre-approved |
| FAC-P2 | 011-facilitation | process | runner, models, guard, curriculum, scheduler | Totality: the facilitator never goes silent past a bound without a move or a hand-back |
| FAC-P3 | 011-facilitation | process | room adapter, platform, class gate | Audio only: no video track is subscribed, so no frame is received or stored |
| FAC-P4 | 011-facilitation | process | runner, event store, scheduler, room connection, console | Crash-consistent resume of a class, or a clean hand-back |

## Shared kernel

`arkacademy.shared` is built by `009-platform`; the meaning of each module belongs to one context, and a change to it is an
amendment of that context (and of each context that uses it).

| Module | Semantics owned by | Used by |
|---|---|---|
| `shared.ids`, `shared.clock`, `shared.events` (envelope), `shared.result` | `009-platform` | all |
| `shared.lexicon` (`LeakSpec`, `leaks`, Hangul transliterations) | `003-curriculum` | `001`, `003`, `008` |
| `shared.scope` (`LearnerScope`, `GuardianScope`, `ClassScope`, `OperatorScope`) | `009-platform` (PLT-P2) with `004-family` (guardianship, the class operator) | every context with child data; `ClassScope` and `OperatorScope` by `011` |
| `shared.childdata` (`Transcript`, `RedactedText`, `Nickname`, `Interests`, `GuardianContact`, `Frame`, `Observation`) | `009-platform` (PLT-P1) with `004-family` (what is personal data) and `010-vision` (frames, observations) | all |

## How to change a context

1. Find the owning context in the table above. A change that crosses contexts is one amendment per context, each linking
   the others.
2. Write the change as a **dated entry** in that context's History (newest first): date, what the owner decided, what
   changed in this context, status. Update the **Current model** and the **Decisions in force** so they state what is true
   now (a superseded decision leaves the Current model and stays in History).
3. A new or changed invariant gets its proof and its evidence in `invariants.md` (schema:
   `.specify/templates/invariant-template.md`), a row in the registry above, a row in the context's "Aggregates and
   invariants" table, and an evidence task in `tasks.md`. Weakening an invariant needs the owner's approval.
4. Name a new decision with the next free number of the context's `<CTX>-D<n>` labels; label the change itself
   `<CTX>-YYYY-MM-DD` (with a letter for a second change on one day).
5. Move the contracts, data model or quickstart that the change touches along with it; add open work to `tasks.md`.
6. Run `python3 tools/check_invariants.py`. Implementation follows in the same commit series; code comments cite
   `specs/<context> <label>`.

## Conventions

- Ids: requirements `FR-<CTX>-n`; aggregate invariants `<CTX>-In`; process invariants `<CTX>-Pn`; decisions `<CTX>-Dn`;
  success criteria `SC-<CTX>-n`; open questions `<CTX>-Qn`; golden scenarios `GS-<FAMILY>-nn`
  ([007-evaluation/golden-scenarios.md](007-evaluation/golden-scenarios.md)).
- Evidence ids: `<ID>/pt-init`, `<ID>/pt-step`, `<ID>/pt-trace`, `<ID>/mu-n`; tests carry
  `@pytest.mark.invariant("<ID>", "<kind>")` with kind `pt-init`, `pt-step`, `pt-trace`, `unit` or `integration`; curated
  mutants are patches `tests/mutants/<ID>/mu-n.patch`.
- In a Relations table the Relation cell says what **this** context is to the one in the first column; the other context
  holds the mirror row, and the two agree.
- Dates are `YYYY-MM-DD`; times are Pacific.
