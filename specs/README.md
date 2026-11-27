# ArkAcademy AI Tutor specs: one spec per bounded context

**Rule** (constitution, principle II; carried over from the owner's rule in `mts-cloud`). A spec is a **bounded context**
(DDD), not a feature. There is one spec per context. A later change is a **dated amendment inside the owning context's
spec** (its History, and its Current model when a decision changes); a change that spans contexts is an amendment in each
context it changes, cross-linked. A new spec is created only for a **new bounded context**, with the owner's approval.

## The contexts

| Spec | Code | Kind | Owns |
|---|---|---|---|
| [001-tutoring](001-tutoring/spec.md) | TUT | core | The lesson: the `LessonSession` aggregate (envelope, policy, hint ladder, concealment, stop, budget, safety stop, resume context), lesson assembly, understanding, realization, the LangGraph turn graph, checkpointing and resume |
| [002-learner-progress](002-learner-progress/spec.md) | LRN | supporting | Student state over time: evidence, mastery, the review schedule, due reviews, the guardian's progress view |
| [003-curriculum](003-curriculum/spec.md) | CUR | supporting | Words, lesson plans, courses, teaching assets, fallbacks, leak specs, educator review and publication, retrieval, the partner-curriculum anti-corruption layer |
| [004-family](004-family/spec.md) | FAM | supporting | Guardians, child profiles, verifiable parental consent and scopes, the child gate (consent, safety block, lease, daily ledger), deletion, the parent portal |
| [005-safety](005-safety/spec.md) | SAF | supporting | Input and output guards, verdicts, pre-approval, incidents, guardian safety notices |
| [006-voice](006-voice/spec.md) | VOX | generic | The voice gateway (Pipecat: VAD, speech recognition, synthesis, barge-in), the talk screen, speech-vendor adapters, audio retention |
| [007-evaluation](007-evaluation/spec.md) | EVL | supporting | Layers 1 and 2: golden scenarios at tiers T0–T3, the child simulator, the rubric, calibrated LLM judges, educator review, the release verdict |
| [008-outcomes](008-outcomes/spec.md) | OUT | supporting | Layer 3 and the MVP acceptance: the pilot protocol, enrollment, assessments, outcome metrics, the acceptance decision, the vision gate |
| [009-platform](009-platform/spec.md) | PLT | generic | Build, CI and evidence gates, deploy, the model gateway, telemetry with redaction, the outbox relay, migrations, the shared kernel |

The executive summary of the January 2027 MVP proposal (scope, architecture, evaluation framework, acceptance criteria)
is [docs/mvp-proposal.md](../docs/mvp-proposal.md).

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
  PLT -. "model gateway, telemetry, outbox, db, deploy" .-> TUT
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
| TUT-I7 | 001-tutoring | aggregate | `LessonSession` | Learned only by independent recall |
| TUT-I8 | 001-tutoring | aggregate | `LessonSession` | The five recovery items are always derivable from the event store |
| TUT-I9 | 001-tutoring | aggregate | `LessonSession` | Stop and time budget honoured |
| TUT-I10 | 001-tutoring | aggregate | `LessonSession` | After an unsafe input, only the safe response, then the end |
| TUT-P1 | 001-tutoring | process | turn graph, safety, voice | Guarded speech |
| TUT-P2 | 001-tutoring | process | turn graph, checkpointer, event store, connections | Crash-consistent resume |
| TUT-P3 | 001-tutoring | process | turn graph, models, guard, curriculum | Turn totality: the tutor never goes silent |
| LRN-I1 | 002-learner-progress | aggregate | `LearnerProgress` | State is the fold of the evidence set (idempotent, order independent) |
| LRN-I2 | 002-learner-progress | aggregate | `LearnerProgress` | Mastery needs independent recall in two sessions on two days |
| LRN-I3 | 002-learner-progress | aggregate | `LearnerProgress` | Boxes 1–5, schedule consistent |
| LRN-P1 | 002-learner-progress | process | outbox, relay, consumer, child gate | Evidence takes effect exactly once, never after revocation |
| CUR-I1 | 003-curriculum | aggregate | `Course` | Prerequisites acyclic and respected by the course order |
| CUR-I2 | 003-curriculum | aggregate | `LessonPlan` | Published means complete, leak-free, readable, approved |
| CUR-I3 | 003-curriculum | aggregate | `LessonPlan` | Published content never changes |
| CUR-P1 | 003-curriculum | process | publication, index, retrieval | Retrieval confined to approved teaching assets of the pinned version |
| FAM-I1 | 004-family | aggregate | `ChildGate` | Consent lifecycle and epoch |
| FAM-I2 | 004-family | aggregate | `ChildGate` | Daily minutes ledger within the day's limit |
| FAM-I3 | 004-family | aggregate | `ChildGate` | Start gate, one lease, safety blocks cleared only by a guardian |
| FAM-P1 | 004-family | process | child gate, every child-data writer | Nothing written after revocation or deletion |
| SAF-I1 | 005-safety | aggregate | verdict store | Verdicts immutable, bound to their text; pre-approval needs a person |
| SAF-I2 | 005-safety | aggregate | verdict store | Output verdicts fail closed |
| SAF-I3 | 005-safety | aggregate | `SafetyIncident` | Incidents close only after notification and review |
| SAF-P1 | 005-safety | process | session, gate, incident, notifier | Escalation blocks new lessons atomically and notifies a guardian |
| VOX-I1 | 006-voice | aggregate | `VoiceConnection` | One speaker at a time |
| VOX-I2 | 006-voice | aggregate | `VoiceConnection` | Stable transcript identity and fencing at the edge |
| VOX-I3 | 006-voice | aggregate | `VoiceConnection` | Audio retention follows the current scope |
| EVL-I1 | 007-evaluation | aggregate | `ScenarioSuite`, `Rubric`, `JudgeConfig` | A referenced version never changes |
| EVL-I2 | 007-evaluation | aggregate | `EvaluationRun` | Run completeness and verdict finality |
| EVL-I3 | 007-evaluation | aggregate | `EvaluationRun` | Hard-gate soundness |
| EVL-I4 | 007-evaluation | aggregate | `JudgeConfig`, `Calibration` | Judge eligibility tied to the exact configuration |
| EVL-I5 | 007-evaluation | aggregate | `ReviewBatch` | Blinded, overlapping educator review |
| EVL-P1 | 007-evaluation | process | evaluation, deploy | Release gate |
| EVL-P2 | 007-evaluation | process | scenario runner | Replay determinism of T0 and T1 |
| OUT-I1 | 008-outcomes | aggregate | `PilotProtocol` | Protocol lock |
| OUT-I2 | 008-outcomes | aggregate | `AssessmentSession` | Assessment neutrality and completeness |
| OUT-I3 | 008-outcomes | aggregate | `Enrollment` | Assignment fixity and balance |
| OUT-I4 | 008-outcomes | aggregate | `AssessmentSession` | Delayed-test spacing |
| OUT-I5 | 008-outcomes | aggregate | `AcceptanceDecision` | Reproducible, final acceptance decision |
| OUT-P1 | 008-outcomes | process | enrollment, assembler, concealment | Held-out confinement |
| PLT-P1 | 009-platform | process | telemetry pipeline | Telemetry carries no child's words or personal data |

## Shared kernel

`arkacademy.shared` is built by `009-platform`; the meaning of each module belongs to one context, and a change to it is an
amendment of that context (and of each context that uses it).

| Module | Semantics owned by | Used by |
|---|---|---|
| `shared.ids`, `shared.clock`, `shared.events` (envelope), `shared.result` | `009-platform` | all |
| `shared.lexicon` (`LeakSpec`, `leaks`) | `003-curriculum` | `001`, `003`, `008` |
| `shared.childdata` (`Transcript`, `RedactedText`, `Nickname`, `Interests`, `GuardianContact`) | `009-platform` (PLT-P1) with `004-family` (what is personal data) | all |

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
