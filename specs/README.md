# Socratic AI Tutor specs: one spec per bounded context

**Rule** (constitution, principle II; carried over from the owner's rule in `mts-cloud`). A spec is a **bounded context**
(DDD), not a feature. There is one spec per context. A later change is a **dated amendment inside the owning context's
spec** (its History, and its Current model when a decision changes); a change that spans contexts is an amendment in each
context it changes, cross-linked. A new spec is created only for a **new bounded context**, with the owner's approval.

**The product** (constitution 2.0.0, 2026-12-03). A one-on-one Socratic AI tutor for older learners (teenagers and adults), in
English, by voice with text as a fallback, teaching from the owner's own essays. The design source of the redefinition is
[docs/socratic-redefinition-brief.md](../docs/socratic-redefinition-brief.md), with the owner's decisions in
[docs/socratic-pivot-2026-12-03.md](../docs/socratic-pivot-2026-12-03.md); each context's spec is amended to it by its own dated
entry. The earlier design for a young learner is withdrawn and stays in the contexts' Histories.

## The contexts

| Spec | Code | Kind | Owns |
|---|---|---|---|
| [001-tutoring](001-tutoring/spec.md) | TUT | core | The inquiry session: the `LessonSession` aggregate (move envelope and policy, scaffold ladder, honest explanation, concealment of claims and terms, stop, budget, safety stop, resume context), session assembly from a published inquiry, understanding of the learner's contributions (labels by a model, the evidence grade by the domain), realization of a move's words, the LangGraph turn graph, checkpointing and resume |
| [002-learner-progress](002-learner-progress/spec.md) | LRN | supporting | Understanding evidence over time, per concept: independent articulations and their confidence, "understood" only after independent articulation in two sessions on two different days, the spaced review schedule, due reviews, the learner's progress view and weekly report (the guardian of a minor receives it too) |
| [003-curriculum](003-curriculum/spec.md) | CUR | supporting | The owner's content as inquiries and courses: concepts, claims (rubric elements, concealed terms), questions with scaffold ladders and honest explanations, misconceptions, fallback texts; provenance and the `in-house` licence; the read-only knowledge-base importer (the anti-corruption layer to the owner's essays) and its drafting step; review by a person and publication; retrieval; the semantics of `shared.lexicon` |
| [004-family](004-family/spec.md) | FAM | supporting | The learner's account and consent: an adult's own consent, a minor's verified guardian consent (no learner under 13) and its scopes, the guardian of a minor, the disclosure of processors, the AI notice, limits (the learner's own, or the guardian's for a minor), the learner gate (consent, safety block, lease, daily ledger), entitlement, deletion, the guardian portal for minors and the learner's settings screen |
| [005-safety](005-safety/spec.md) | SAF | supporting | Input and output guards in English for adults and minors, the grounding check, verdicts, pre-approval, the safe response for crisis disclosures with resources the owner approves, incidents, notices to the guardian of a minor |
| [006-voice](006-voice/spec.md) | VOX | generic | One learner per connection: the voice gateway (voice activity detection, English speech recognition and synthesis behind ports, turn-taking, barge-in), the audio platform adapter (an open-source or free-tier platform that the owner chooses; a port with fakes until then), the talk screen (calm, for adults), audio retention |
| [007-evaluation](007-evaluation/spec.md) | EVL | supporting | Capability benchmarks of provider configurations; layers 1 and 2 for Socratic sessions: golden scenarios at tiers T0–T3 (a learner who guesses, a stuck learner, an over-confident learner, a misconception, a frustrated learner, an off-topic learner, a learner who asks for the answer, a stop request, a safety disclosure, a crash and resume), the learner simulator for adults, the rubric (question quality, no premature answer, honesty, accuracy against the source essay, safety), calibrated LLM judges, review by people, the release verdict |
| [008-outcomes](008-outcomes/spec.md) | OUT | supporting | Layer 3 and acceptance: the pilot with volunteer adult learners, enrolment, pre and post understanding on held-out questions that the tutor never states, delayed tests, outcome metrics, the acceptance decision, the evidence package, the vision-gate experiment; nothing contacts anyone without the owner's word |
| [009-platform](009-platform/spec.md) | PLT | generic | Build, CI and evidence gates, deploy, the model gateway (the model provider behind it) and its inference region, telemetry with redaction, learner isolation, the processor registry, the outbox relay, migrations, the shared kernel |
| [010-vision](010-vision/spec.md) | VIS | generic, gated | The camera as a source of observations, never conclusions: the vision partner's anti-corruption layer (Nuance Lab), the observation language, ephemeral frames, the gate; benchmark only until `008`'s experiment admits it |

The product proposal (the problem, the product, a session on one page, content, architecture, evaluation, the pilot, risks and
open questions) is [docs/mvp-proposal.md](../docs/mvp-proposal.md).

**Two tracks.** The *product track* is one complete workflow: a one-on-one Socratic session between an older learner and the
tutor, in English, by voice, on the owner's own essays, piloted with volunteer adult learners (contexts 001–009). The
*technical PoC track* runs beside it and measures what the product depends on as capability benchmarks (`007` EVL-I6): the audio
platform and the speech providers that the owner chooses ([docs/voice-platform-comparison.md](../docs/voice-platform-comparison.md)),
and the vision partner's camera API (Nuance Lab), which is benchmark-only and gated (`010-vision`); it runs offline and outside
the product build. The educational problem sets the product's scope; a capability enters the product only after its benchmark
and, for a new modality, a value experiment (constitution VII).

## Context map

Each spec's section 2 holds its relations; every relation appears in both specs (`tools/check_invariants.py` checks it).

```mermaid
flowchart LR
  VOX["006 Voice"] -- "final transcripts" --> TUT["001 Tutoring (core)"]
  TUT -- "speakable utterances, fencing" --> VOX
  CUR["003 Curriculum"] -- "published inquiries, concealed terms, retrieval" --> TUT
  LRN["002 Learner progress"] -- "due reviews, claims resolved" --> TUT
  TUT -- "evidence events (outbox)" --> LRN
  FAM["004 Family"] -- "learner gate" --> TUT
  SAF["005 Safety"] -- "guards, verdicts, scripts" --> TUT
  TUT -- "escalations (outbox)" --> SAF
  CUR -- "pre-approval requests" --> SAF
  OUT["008 Outcomes"] -- "held-out claims" --> TUT
  TUT -- "session events" --> OUT
  EVL["007 Evaluation"] -- "drives (test ports), reads events" --> TUT
  EVL -- "verdicts, rubric scores, reviews" --> OUT
  EVL -- "signed release verdict" --> PLT["009 Platform"]
  PLT -. "model gateway, telemetry, outbox, db, deploy, scopes, processor registry" .-> TUT
  VIS["010 Vision (gated)"] -. "cues, after the gate only" .-> TUT
  VIS -- "benchmark runs" --> EVL
  OUT -- "vision-gate decision" --> VIS
  FAM -- "vision scope, disclosure" --> VIS
  KB[["Owner's knowledge base (outside): essays only"]] -- "read-only importer (anti-corruption layer)" --> CUR
  AUD[["Audio platform and speech providers (outside): the owner chooses"]] -. "audio, recognition, synthesis through ports" .-> VOX
  NUA[["Nuance Lab (outside)"]] -. "observations via ACL, benchmark only" .-> VIS
```

## Invariant registry

Every aggregate and process invariant, with its proof and evidence in the owning context's `invariants.md`
(constitution, principle III). `tools/check_invariants.py` checks that this table, the contexts' tables, the
`invariants.md` files and the tasks agree.

The statements were re-read on 2026-12-03 for the Socratic tutor from the redefinition brief (section 3 for `001`, 4 for
`002`, 5 for `003`, 6 for the others); the ids are unchanged, because the evidence machinery depends on them, and the curated
mutants keep their ids (they are re-made with the code). Each context's `invariants.md` holds the exact statement and its proof.

| Invariant | Context | Kind | Aggregate or process | Statement |
|---|---|---|---|---|
| TUT-I1 | 001-tutoring | aggregate | `LessonSession` | Lifecycle: legal transitions, terminal states absorb, completed means every planned step presented and every planned question resolved |
| TUT-I2 | 001-tutoring | aggregate | `LessonSession` | Command identity, fencing and time |
| TUT-I3 | 001-tutoring | aggregate | `LessonSession` | One open question: one guiding question open at a time; a learner's contribution is attributed to the question it answers |
| TUT-I4 | 001-tutoring | aggregate | `LessonSession` | Scaffold ladder: L1 re-ask in other words, L2 a narrower question, L3 an example or analogy, L4 a partial explanation; ordered, bounded follow-ups and redirects, every question ends |
| TUT-I5 | 001-tutoring | aggregate | `LessonSession` | Honest explanation: after the ladder, on request or on frustration, the tutor explains; never withheld, never premature, credit exactly for a covering contribution |
| TUT-I6 | 001-tutoring | aggregate | `LessonSession` | Concealment: a claim's concealed terms are not stated before its question is resolved; held-out claims never |
| TUT-I7 | 001-tutoring | aggregate | `LessonSession` | Understanding is credited only for an independent articulation (the learner's own words, before the tutor states the claim, covering the rubric's elements); the grade is decided by the domain |
| TUT-I8 | 001-tutoring | aggregate | `LessonSession` | The five recovery items are always derivable from the event store |
| TUT-I9 | 001-tutoring | aggregate | `LessonSession` | Stop and time budget honoured: the learner may stop at any time; no pressure, no streaks |
| TUT-I10 | 001-tutoring | aggregate | `LessonSession` | After an unsafe input, only the safe response, then the end |
| TUT-P1 | 001-tutoring | process | turn graph, safety, voice | Guarded speech: every utterance the learner hears passed the output guard or is pre-approved |
| TUT-P2 | 001-tutoring | process | turn graph, checkpointer, event store, connections | Crash-consistent resume |
| TUT-P3 | 001-tutoring | process | turn graph, models, guard, curriculum | Turn totality: the tutor never goes silent; a deterministic fallback move exists for every state |
| LRN-I1 | 002-learner-progress | aggregate | `LearnerProgress` | State is the fold of the evidence set (idempotent, order independent) |
| LRN-I2 | 002-learner-progress | aggregate | `LearnerProgress` | "Understood" needs independent, confidently heard articulation of the concept in two sessions on two different days |
| LRN-I3 | 002-learner-progress | aggregate | `LearnerProgress` | Spaced review schedule: boxes 1–5 per concept, consistent with the evidence |
| LRN-I4 | 002-learner-progress | aggregate | `LearnerProgress` | The learner's report (and a minor's guardian's) states only what the evidence shows: nothing unverified as understood; no scores, rankings, comparisons, feelings, attention or model text |
| LRN-P1 | 002-learner-progress | process | outbox, relay, consumer, learner gate | Evidence takes effect exactly once, never after revocation |
| CUR-I1 | 003-curriculum | aggregate | `Course` | Inquiry prerequisites are acyclic and respected by the course order |
| CUR-I2 | 003-curriculum | aggregate | `Inquiry` | Published means complete, leak-free (no concealed term in a pre-explanation text), readable, `in-house` licensed, approved by a person |
| CUR-I3 | 003-curriculum | aggregate | `Inquiry` | Published content never changes |
| CUR-P1 | 003-curriculum | process | publication, index, retrieval | Retrieval confined to approved teaching material of the pinned version, and none that states the answer before the explanation |
| FAM-I1 | 004-family | aggregate | `LearnerGate` (the learner gate) | Consent lifecycle and epoch: an adult's own consent, a minor's through a verified guardian |
| FAM-I2 | 004-family | aggregate | `LearnerGate` (the learner gate) | Daily minutes ledger within the day's limit (the learner's own, or the guardian's for a minor) |
| FAM-I3 | 004-family | aggregate | `LearnerGate` (the learner gate) | Start gate, one lease, safety blocks cleared only by the account holder's acknowledgement (the adult learner, or the guardian of a minor) |
| FAM-P1 | 004-family | process | learner gate, every learner-data writer | Nothing written after revocation or deletion |
| FAM-P2 | 004-family | process | learner gate, processor registry, outbound adapters | A learner's data reaches only the processors, countries and purposes the learner (or a minor's guardian) accepted |
| SAF-I1 | 005-safety | aggregate | verdict store | Verdicts immutable, bound to their text; pre-approval needs a person |
| SAF-I2 | 005-safety | aggregate | verdict store | Output verdicts fail closed, grounding included: no unsupported claim is allowed |
| SAF-I3 | 005-safety | aggregate | `SafetyIncident` | Incidents close only after their notification step and a person's review |
| SAF-P1 | 005-safety | process | session, gate, incident, notifier | Escalation blocks new sessions atomically and notifies the guardian of a minor (the route for an adult is the owner's decision) |
| VOX-I1 | 006-voice | aggregate | `VoiceConnection` | One speaker at a time |
| VOX-I2 | 006-voice | aggregate | `VoiceConnection` | Stable transcript identity and fencing at the edge |
| VOX-I3 | 006-voice | aggregate | `VoiceConnection` | Audio retention follows the current scope |
| EVL-I1 | 007-evaluation | aggregate | `ScenarioSuite`, `Rubric`, `JudgeConfig` | A referenced version never changes |
| EVL-I2 | 007-evaluation | aggregate | `EvaluationRun` | Run completeness and verdict finality |
| EVL-I3 | 007-evaluation | aggregate | `EvaluationRun` | Hard-gate soundness, learner-path capability validations included |
| EVL-I4 | 007-evaluation | aggregate | `JudgeConfig`, `Calibration` | Judge eligibility tied to the exact configuration |
| EVL-I5 | 007-evaluation | aggregate | `ReviewBatch` | Blinded, overlapping reviewer review |
| EVL-I6 | 007-evaluation | aggregate | `CapabilityBenchmark` | A provider capability is validated only by a complete run on a frozen dataset with that exact configuration, until it expires |
| EVL-P1 | 007-evaluation | process | evaluation, deploy | Release gate |
| EVL-P2 | 007-evaluation | process | scenario runner | Replay determinism of T0 and T1 |
| OUT-I1 | 008-outcomes | aggregate | `PilotProtocol` | Protocol lock |
| OUT-I2 | 008-outcomes | aggregate | `AssessmentSession` | Assessment neutrality and completeness |
| OUT-I3 | 008-outcomes | aggregate | `Enrollment` | Assignment fixity and balance |
| OUT-I4 | 008-outcomes | aggregate | `AssessmentSession` | Delayed-test spacing |
| OUT-I5 | 008-outcomes | aggregate | `AcceptanceDecision` | Reproducible, final acceptance decision |
| OUT-P1 | 008-outcomes | process | enrollment, assembler, concealment | Held-out confinement: held-out questions and their claims never reach a session; the tutor never states them |
| PLT-P1 | 009-platform | process | telemetry pipeline | Telemetry carries no learner's words or personal data |
| PLT-P2 | 009-platform | process | repositories, row-level security, prompt assembly, reports, caches | One learner's data never reaches another learner or another account |
| VIS-I1 | 010-vision | aggregate | `VisionSession` | Observations are observable behaviours with confidence, never interpretations of the learner's mind |
| VIS-I2 | 010-vision | aggregate | `VisionSession` | Frames are ephemeral: at most 2 seconds, never written anywhere |
| VIS-P1 | 010-vision | process | client camera, vision route, learner gate, configuration | Camera only with the gate, the scope and a current connection |

## Shared kernel

`socratic_ai_tutor.shared` is built by `009-platform`; the meaning of each module belongs to one context, and a change to it is an
amendment of that context (and of each context that uses it).

| Module | Semantics owned by | Used by |
|---|---|---|
| `shared.ids`, `shared.clock`, `shared.events` (envelope), `shared.result` | `009-platform` | all |
| `shared.lexicon` (`TermSpec`, `states`, `covers`, `normalize`: term matching, re-read for an inquiry's concealed terms: a term as a whole-word form, a variant or spelled out, with allow-patterns; the transliteration rule of the earlier design is withdrawn) | `003-curriculum` | `001`, `003`, `008` |
| `shared.scope` (`LearnerScope`, `GuardianScope`) | `009-platform` (PLT-P2) with `004-family` (guardianship) | every context with learner data |
| `shared.learnerdata` (`Transcript`, `RedactedText`, `Nickname`, `GuardianContact`, `Frame`; `Interests` is deleted, 2026-12-06; a jurisdiction, a time zone and an adult learner's own contact are personal data too; the module and its `Learner*` names, formerly `child*`, renamed 2026-12-06) | `009-platform` (PLT-P1) with `004-family` (what is personal data) and `010-vision` (frames, observations) | all |

## How to change a context

1. Find the owning context in the table above. A change that crosses contexts is one amendment per context, each linking
   the others.
2. Write the change as a **dated entry** in that context's History (newest first): date, what the owner decided, what
   changed in this context, status. Update the **Current model** and the **Decisions in force** so they state what is true
   now (a superseded decision leaves the Current model and stays in History, marked withdrawn).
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
- The prose says *learner*, and since the mechanical rename of 2026-12-06 (`004` T136, `005` T107, `009` T103, `010` T060) so do the code
  identifiers (`LearnerId`, `LearnerGate`, `shared.learnerdata`, the `learner_*` tables and columns), which were `child_*`; the
  specs cite the code's identifier where they cite the code.
- Dates are `YYYY-MM-DD`; times are Pacific.
