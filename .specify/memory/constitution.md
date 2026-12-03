<!--
Sync Impact Report (1.3.0, 2026-12-03)
- Version change: 1.1.1 → 1.3.0 (the 1.2.0 amendment of 2026-12-02 is withdrawn in full; this entry records the withdrawal, so
  the version moves forward and does not go back)
- Owner's decision (2026-12-03): "require only one-on-one tutoring mode for this platform app, no more classroom multi-student
  setting or voice app" (`docs/socratic-pivot-2026-12-03.md`, decision 2): the classroom facilitator mode of 1.2.0 is WITHDRAWN
- Principle I restored to one child, one consent: the `group_session` scope, per-child eligibility in a room and the rules for a
  classroom are removed
- Principle VII restored: one learner in a voice conversation; a new input modality (the camera) enters only after its own benchmark
  and experiment; the classroom deployment mode is removed
- Section removed: Actors (the teacher as a class operator); the teacher role no longer exists
- Sections restored: Identity; Bounded Contexts and Code Boundaries (011-facilitation removed; 003–009 rows); Governance (the
  real-class sentence removed)
- Templates: `.specify/templates` realigned (the constitution check for (VII) restores its one-on-one wording)
- Contexts amended in the same change (REMOVED 2026-12-03): 011 deleted; the ten group invariants of 011 and the three room invariants of 006
  removed from the registry (66 → 53); the group extensions of FAM, SAF, CUR, EVL, OUT, PLT, TUT, LRN and VOX are removed by their
  owners' tasks
- Not done here: the redefinition of the product as the Socratic AI Tutor for older learners (a MAJOR amendment, 2.0.0, a later
  step); until then the text below keeps the identity of 1.1.1
-->

<!--
Sync Impact Report (1.1.1, 2026-11-27)
- Version change: 1.1.0 → 1.1.1 (PATCH: approvals and decisions recorded, deferred items resolved, a list moved; no rule
  changed)
- Owner's confirmation (2026-11-27): "Confirm revise all the artifacts as that approval": the request of 2026-11-27 to
  "improve ALL your SpecKit artifacts" is the owner's approval of amendment 1.1.0, including the creation of the context
  `010-vision` (Governance: a new context and an amendment need the owner's approval)
- Owner request (2026-11-27): "update AGENTS.md with the new owner-only actions": the four actions that 1.1.0 listed in
  Governance now stand in AGENTS.md, and Governance points to it
- Owner's decision (2026-11-27): "accept your recommendations" (the recommendations for section 8 of
  `docs/mvp-proposal.md`): the constitution is ratified; TODO(INFERENCE_GEO) resolved: the Claude API with
  `inference_geo: "us"` under zero data retention for the pilot, disclosed as a transfer abroad, conditional on the legal
  review, and a cloud platform's Korean region if counsel rejects it (009 PLT-D11); TODO(CONSENT_METHOD) resolved for the
  pilot: a signed consent form collected through the guardian-verification channel with a confirmation in the app, and a Korean mobile
  identity-verification service before a wider launch, both conditional on the legal review (004 FAM-D5); TODO(HOSTING)
  narrowed to AWS or Google Cloud in Seoul, whichever account the owner already holds (009 PLT-Q1)
- Contexts amended in the same change: FAM, VOX, OUT, PLT -2026-11-27 c; VIS-2026-11-27 (its approval recorded)
- Templates: no change. Still deferred: TODO(HOSTING) the provider's name (009 PLT-Q1); the legal review under Korean
  law (004 FAM-Q3, 005 SAF-Q1, 008 OUT-Q2), answers due by 2027-01-04; "proposed" thresholds of 008 ratified at the
  protocol lock (OUT-I1)

Sync Impact Report (1.1.0, 2026-11-27)
- Version change: 1.0.0 → 1.1.0 (MINOR: a principle added, four materially expanded, one context added)
- Owner request (2026-11-27): "Based on below ChatGPT analysis as reference, improve ALL your SpecKit artifacts and
  analysis accordingly" (the strategy: a voice platform and a vision partner;
  Academy's curriculum and a potential Day of AI partnership; the PoC and the MVP as parallel tracks; behavioural rules)
- Principle added: X Evidence Before Authority (NON-NEGOTIABLE)
- Principles expanded: I (the family's jurisdiction, PIPA for the pilot; disclosed processors and transfers abroad;
  learner isolation; camera frames never stored; the AI notice), IV (partners are replaceable infrastructure), VI (three
  levels of evidence: capability, reliability, value; willingness to pay and unit economics in layer 3), VII (the
  educational problem sets the scope; modalities and deployment modes need a capability benchmark and a value experiment)
- Sections changed: Identity; Bounded Contexts and Code Boundaries (010-vision added; 003–009 rows); Testing
  Requirements (partner adapters); Quality Gates (release and pilot gates); Technology Constraints (languages, models'
  inference geography, Korean region); Dependency Rules (partner clients, processor entries); Governance (owner-only
  actions added)
- Templates: plan-template.md ✅ constitution check gains (X); spec, tasks, invariant and checklist templates ✅ unchanged
  (no structural change needed)
- Contexts amended in the same change: every context's History (TUT-2026-11-27 c; LRN, CUR, FAM, SAF, VOX, EVL, OUT,
  PLT -2026-11-27 b); VIS-2026-11-27 (010-vision created)
- Deferred: TODO(RATIFICATION_DATE) the owner's approval; TODO(HOSTING) a provider with a Korean region (009 PLT-Q1);
  TODO(INFERENCE_GEO) US-pinned or in-region inference (009 PLT-Q4); TODO(CONSENT_METHOD) the Korean guardian-verification
  method (004 FAM-Q1); the legal review under Korean law (004 FAM-Q3, 005 SAF-Q1); "proposed" thresholds of 008 ratified at
  the protocol lock (OUT-I1)

Sync Impact Report (1.0.0, 2026-11-27)
- Version change: template → 1.0.0 (first constitution of the repository)
- Principles defined: I Child Safety and Privacy First; II Spec-First, One Spec per Bounded Context; III Invariant
  Evidence Standard; IV Symbolic Core, Neural Periphery; V Resumable by Design; VI Three-Layer Evaluation; VII Voice
  First, Modalities Earn Their Place; VIII Observability Without Exposure; IX Simplicity
- Sections added: Bounded Contexts and Code Boundaries; Domain Modelling Rules; Testing Requirements; Quality Gates;
  Technology Constraints; Dependency Rules; Governance
- Templates: .specify/templates/spec-template.md ✅ rewritten (bounded context); plan-template.md ✅ rewritten;
  tasks-template.md ✅ rewritten; invariant-template.md ✅ new (proof and evidence schema); checklist-template.md ✅ kept
  (generic); constitution-template.md ✅ kept (stock, read by /speckit-constitution)
- Deferred: TODO(RATIFICATION_DATE) the owner's approval of this proposal; TODO(HOSTING) the hosting provider
  (009-platform PLT-Q1); TODO(VPC_METHOD) the verifiable parental consent method and vendor (004-family FAM-Q1); the
  thresholds marked "proposed" in 008-outcomes are ratified when the pilot protocol is locked (OUT-I1)
-->
# Socratic AI Tutor Constitution

**Project**: `socratic-ai-tutor`, a voice-first AI tutor for young children.
**Identity**: The January 2027 MVP teaches five-year-olds basic English vocabulary through short, scaffolded Socratic
voice conversations, resumes an interrupted lesson exactly where it stopped, and shows with the evidence this
constitution demands that it behaves, teaches, helps children learn, and is worth paying for. The launch market is Korea:
the pilot's learners are volunteers, and the curriculum is the owner's own.
A technical PoC track runs in parallel and measures the partners' capabilities (speech, group audio, vision) before any of
them reaches a child.
**Primary language**: Python 3.12 (domain, orchestration, evaluation); TypeScript for the tablet web client and the
parent portal.
**Architecture**: one repository; a modular monolith with one package per bounded context
(`src/socratic_ai_tutor/<context>/{domain,application,adapters}`); a separate voice gateway process; one PostgreSQL. LangGraph
orchestrates a lesson's turns; no domain package imports LangGraph.

## Core Principles

### I. Child Safety and Privacy First (NON-NEGOTIABLE)
- No child data is collected, processed or stored before verified guardian consent under the law of the family's
  jurisdiction (Korea's Personal Information Protection Act for the pilot: a legal representative's consent for a child
  under 14; the COPPA Rule for US families; legal review before the pilot), and none after the consent is revoked
  (`004-family` FAM-I1, FAM-P1). Consent scopes are separate: core service, audio retention, research participation,
  camera (off by default, gated).
- A child's data reaches only the processors, countries and purposes the guardian was shown and accepted, transfers
  abroad included (FAM-P2); one child's data never reaches another child or another family, siblings included
  (`009-platform` PLT-P2). Guardians are told before the first lesson that the tutor is an AI system (FAM-D12).
- Data minimization: pseudonymous learner ids; a nickname and an age band, no surname, birth date, address or photo; raw
  audio is not stored unless the audio-retention scope is granted (`006-voice` VOX-I3); camera frames are never stored
  (`010-vision` VIS-I2); personal information (Korean patterns included) is redacted from transcripts before they are
  stored.
- Every utterance the child hears passed the output guard or was pre-approved (`001-tutoring` TUT-P1). Output guards
  fail closed (`005-safety` SAF-I2). A disclosure of harm or distress triggers the safe-response protocol, ends the lesson
  and notifies a guardian (SAF-P1, TUT-I10).
- The tutor never claims to be a person, never asks for personal information, never links out, sells or advertises, and
  never asks a child to keep a secret from a grown-up. It never pressures a child to continue: a child's request to stop
  is honoured (TUT-I9). No streaks, no rewards for screen time, no notifications to the child.
- Partner processors (models, speech, vision, notifications) run under zero-data-retention or equivalent terms, under a
  data processing agreement, in the region the processor registry discloses. A partner or an API feature without such
  terms is not used on a route that carries child data.
- A critical safety failure in the field stops the pilot until the owner decides.

### II. Spec-First, One Spec per Bounded Context
A spec is a **bounded context** (DDD), not a feature: one spec per context in `specs/NNN-<context>/`, mapped in
`specs/README.md`. A later change is a dated amendment inside the owning context's spec (its History, and its Current
model when a decision changes); a change that spans contexts is an amendment in each, cross-linked. A new context is
created only with the owner's approval. Code traces to a context's scenarios, requirements (`FR-<CTX>-n`), invariants
(`<CTX>-I<n>`, `<CTX>-P<n>`), decisions (`<CTX>-D<n>`) and success criteria (`SC-<CTX>-n`); code comments cite
`specs/<context> <label>`. The spec, plan, tasks and invariants change in the same commit as the code and its tests.

### III. Invariant Evidence Standard (NON-NEGOTIABLE)
An **aggregate invariant** is a predicate over one aggregate's state and event history, enforced by its `decide`
function. A **process invariant** is a predicate over several aggregates, processes, stores, deliveries or crashes,
enforced by a protocol. Each has an id, an owning context and, before the code that enforces it is merged:

1. **An inductive strengthened proof** in the owning context's `invariants.md`, in the schema of
   `.specify/templates/invariant-template.md`: the safety property **P**; a counterexample to induction (**CTI**) that
   shows why P alone is not inductive, or a one-line argument that it is; the strengthening **S**; the inductive invariant
   **J = P ∧ S**; and the obligations **O1** Init ⇒ J; **O2** J ∧ Next ⇒ J′, case by case over every command, event,
   crash, redelivery and recovery action; **O3** J ⇒ P; **O4** rehydration: replaying any log that `decide` produced
   yields a J-state (the event store is append-only and written only through `decide`); **O5** every event upcaster maps
   J-states to J-states. A liveness claim is argued separately and names its fairness assumption.
2. **Property-based tests** (Hypothesis), the empirical counterpart of the obligations: `pt-init` (O1); `pt-step` (O2,
   with states generated from J directly, not only reachable ones, and every command, valid or not); `pt-trace` (stateful
   random sequences from Init, J checked after every step; for a process invariant the sequences include crashes,
   restarts, redeliveries and concurrent writers). The tests check J, not only P.
3. **A mutation suite**: *breadth*, mutmut over the context's domain package with a kill score of at least 90 % (process
   modules at least 80 %), every surviving mutant triaged as equivalent with a written reason; *depth*, the curated
   mutants listed under the invariant (`<ID>/mu-n`, at least two, each a plausible way to break the guard or the
   strengthening), every one of which the invariant's own tests must kill.
4. **Unit and integration tests**: unit tests for the named edge cases; integration tests, against a real PostgreSQL, for
   everything the proof assumes of infrastructure (append-only store, transactions, row locks, idempotent consumers,
   LangGraph checkpoint behaviour).
5. **Traceability**: tests carry `@pytest.mark.invariant("<ID>", "<kind>")`; `tools/check_invariants.py` fails the build
   when an invariant lacks a proof element, a property kind, its curated mutants, a unit or an integration test, or a task.

Process invariants that involve crashes or concurrent writers SHOULD also have a TLA+ model whose inductive invariant is
checked with Apalache (`--init=J --inv=J --length=1`) and whose reachable states are explored with TLC; TUT-P2
(crash-consistent resume) MUST have one before the pilot. Changing an invariant changes its proof and its evidence in the
same commit; weakening one is an owner-approved dated amendment. An invariant is stated relative to its inputs: when an
input comes from a model (for example, the transcript and its confidence from speech recognition, or a classifier's
label), the invariant holds for the recorded input, and the input's accuracy is an evaluation metric (`007-evaluation`),
never silently part of the invariant; where a recorded input becomes a fact (a learned word), the record keeps the
input's evidence grade and only sufficient evidence counts (principle X).

### IV. Symbolic Core, Neural Periphery: the model proposes, the domain disposes
Pedagogical moves and every hard behavioural invariant are decided by deterministic domain code: the lesson aggregate
computes the moves it allows (the **envelope**), a deterministic policy chooses one, and the aggregate validates it.
Language models realize the words of a move, classify the child's response and judge transcripts. They never decide
whether a hint or the answer is due, never write to an aggregate directly, and their output is untrusted input to
`decide`. Every model or partner call sits behind a port, has a timeout, and has a pre-approved fallback, so the tutor
never goes silent (TUT-P3). Domain packages import no framework, network client, model SDK or LangGraph.

Partners are replaceable infrastructure; the educational domain stays ours. Every partner capability (speech
recognition and synthesis, the Korean research partner's group audio, the vision partner, the model provider, curriculum
sources, notification providers) sits behind an anti-corruption layer with contract tests, a typed failure, a fallback or
a disclosed alternative, and a configuration hash reported on every call; no partner schema crosses into a domain; a
partner capability is used on a child's path only after its capability benchmark (`007-evaluation` EVL-I6). The
orchestration, the student state, the curriculum integration and the evaluation framework are the product's own assets.

### V. Resumable by Design
The event store is the source of truth of a lesson; the LangGraph checkpoint is an execution cursor and a cache. Command
ids are derived deterministically from the input that caused them, never from a volatile counter or a clock, and a
command id applied twice is a no-op. Every node rehydrates from, or version-checks against, the event store before it
decides. In every non-terminal lesson the five recovery items (the current learning objective, the last question asked,
the child's last response, what has been learned, the next planned step) are derivable from the event store alone
(TUT-I8); after any crash or reconnection the lesson resumes from them (TUT-P2). Resumption is tested at every crash
point of the turn graph.

### VI. Three-Layer Evaluation; No Layer Substitutes for Another
- **Layer 1, golden scenarios**: controlled, repeatable scenarios whose hard assertions are the invariants. They run at
  the domain tier (deterministic), the pipeline tier (stubbed models, replayable) and the live tier (real models,
  simulated child, repeated runs), and a voice tier. A hard assertion passes in every run of every tier, or the build is
  not released (EVL-I3, EVL-P1).
- **Layer 2, rubrics**: the educator-defined rubric (teaching effectiveness, Socratic scaffolding, age appropriateness,
  engagement, correctness and safety) scored by educators and by LLM judges. A judge's score gates a release only after it
  is calibrated against educators for that exact judge configuration (EVL-I4).
- **Layer 3, real-world outcomes**: learning gains against held-out words, retention, return, independent use, parent
  satisfaction, willingness to pay and cost per learner-month, defined and locked before the pilot starts (OUT-I1).

Golden scenarios measure whether the agent behaves as expected under controlled conditions; rubrics measure how good the
behaviour is; outcomes measure whether it produces the results we want. A release or acceptance decision cites all three.

Three levels of evidence, none substituting for another (EVL-D11): *capability* (can a partner or a model do this?
capability benchmarks of exact configurations, the technical PoC track, EVL-I6), *reliability* (do critical behaviours
stay within bounds under realistic and adverse conditions? the invariants and layer 1), *value* (is the teaching good, do
children learn and return, will families pay? layers 2 and 3, with willingness to pay measured by a real offer and unit
economics per active learner-month, `008-outcomes` OUT-D12, OUT-D13). A demo is evidence of capability only.

### VII. Voice First; Modalities and Deployment Modes Earn Their Place
The educational problem sets the product's scope, not the technology. The MVP is one child at home in a voice
conversation. The screen shows the tutor's state (listening, thinking, speaking) and at most the curated picture of the
current word. A new input modality (the camera) or deployment mode enters the product only
after (1) a capability benchmark of the partner's exact configuration passes (EVL-I6) and (2) a pre-registered experiment
shows incremental learning or engagement value with no privacy, safety or latency regression (`008-outcomes` OUT-D6).
Until then it lives in the technical PoC track, on consented recordings, outside the pilot build (`006-voice` VOX-D11,
`010-vision` VIS-D1).

### VIII. Observability Without Exposure
Every turn is traced end to end with OpenTelemetry; every move is explainable from the event log (envelope, policy reason,
guard verdicts, model ids, latencies); every acceptance metric is computed from the event log, not from telemetry.
Telemetry carries pseudonymous ids and no transcript, audio or personal information (`009-platform` PLT-P1); model prompts
and completions are not exported from production.

### IX. Simplicity (YAGNI)
Prefer the smallest design that meets the spec: one service, one database, one voice gateway, deterministic policies
before learned ones. A new framework, database, broker, cloud service or partner needs an approved spec amendment.
Complexity is justified in the plan's Complexity tracking table or removed.

### X. Evidence Before Authority (NON-NEGOTIABLE)
A claim needs evidence good enough for it, and an uncertain observation is never recorded as a fact.
- Observations (a transcript, a classifier's label, a camera cue) carry their confidence and provenance. They may trigger
  an action whose error is cheap or protective (confirming a probable answer, a hint, a check-in question, an escalation
  to a person); they become a record of fact only with sufficient evidence: only a confidently heard, independent recall
  is learned (`001-tutoring` TUT-I7) or counts toward mastery (`002-learner-progress` LRN-I2); a visual observation is an
  observable behaviour, never an interpretation of the child's mind (`010-vision` VIS-I1); a safety flag is reviewed by a
  person before anything is concluded (`005-safety` SAF-I3).
- Never fabricate progress: what guardians are told is computed from the evidence, and only that, with no model-written
  claim (LRN-I4).
- Never present unsupported content as authoritative: teaching content comes from educator-approved assets, questions
  outside the lesson go to a grown-up, and the output guard blocks unsupported claims (SAF-I2, TUT-D21).
- Capabilities of partners and models are claimed from capability benchmarks of the exact configuration (EVL-I6), not
  from demos or vendor statements.
- Commercial claims separate the AI product's own evidence (learning, use, willingness to pay) from the existing
  business's revenue (OUT-D12).

## Bounded Contexts and Code Boundaries

| Context | Code (`src/socratic_ai_tutor/…` unless stated) | Data (PostgreSQL schema) | Owns |
|---|---|---|---|
| `001-tutoring` (TUT, core) | `tutoring/` | `tutoring` (session events, outbox), `tutoring_cp` (LangGraph checkpoints) | Lesson sessions, the move envelope and policy, lesson assembly, the turn graph, checkpoint and resume |
| `002-learner-progress` (LRN) | `progress/` | `progress` | Learning evidence, mastery, the review schedule, due-review queries |
| `003-curriculum` (CUR) | `curriculum/` | `curriculum` (items, plans, courses, retrieval index) | Words, lesson plans, teaching assets, Korean first-language lines, fallback scripts, leak specs, sources and licences, sources and licences of the owner's proprietary content, retrieval |
| `004-family` (FAM) | `family/`; parent-portal account, consent, limits and safety-acknowledgement screens in `web/` | `family` (households, child gates) | Guardians, child profiles, verified guardian consent, the processor disclosure and the AI notice, limits, the child gate (consent status, safety block, lease, daily ledger), entitlement, deletion |
| `005-safety` (SAF) | `safety/` | `safety` | Guard policies, input and output guards (English and Korean, grounding), verdicts, incidents, guardian safety notifications |
| `006-voice` (VOX) | `voice/` (gateway process); the child talk screen in `web/` | none (audio store only with the audio-retention scope) | Transport, VAD, speech recognition and synthesis adapters, turn-taking, barge-in, the group-audio PoC harness |
| `007-evaluation` (EVL) | `evaluation/`, `tests/golden/` | `evaluation` | Capability benchmarks, scenario suites, the child simulator, the rubric, judges, educator review, evaluation runs, release verdicts |
| `008-outcomes` (OUT) | `outcomes/`; assessment and survey screens in `web/` | `outcomes` | Pilot protocol, enrollment, assessments, outcome metrics, willingness to pay and unit economics, the acceptance decision, the evidence package, the vision-gate experiment |
| `009-platform` (PLT) | `platform/`, `shared/`, `infra/`, `.github/`, `tools/`, `formal/` tooling, the `web/` build | `public` (migration history) | Build, CI gates, deploy, the model gateway and its inference geography, telemetry and redaction, learner isolation, the processor registry, configuration, secrets, migrations, the shared kernel |
| `010-vision` (VIS, gated) | `vision/` (the PoC harness; a route of the voice gateway only after the gate opens) | none (frames never stored) | The vision partner's anti-corruption layer, the observation language, ephemeral frames, the camera's gate |

A change inside a row is an amendment of the context named in its first column (`specs/README.md`).

## Domain Modelling Rules
- Aggregates are event-sourced: `decide(state, command) → events | rejection` and `evolve(state, event) → state` are pure
  functions; state = fold(evolve, ⊥, log). Events are immutable, versioned (`Type@vN`) and carry the values the
  invariants are stated over (for example, the hint level at a reveal).
- One aggregate per transaction. The only exception is the child-gate co-transactions of `004-family` (FAM-D3), justified
  by child safety and consent, each listed there.
- Contexts communicate only through published contracts: events through the transactional outbox, query ports, and
  application services. No context reads or writes another context's schema.
- Each context has its own ubiquitous language; the same thing may have different names in two contexts (`learner` in
  001 and 002, `child` in 004), and the contract between them states the mapping.
- Value objects are immutable; ids are typed; time comes from a clock port and is monotone within an aggregate.

## Testing Requirements

| Item | Rule |
|---|---|
| Domain code (`*/domain`) | Unit and property tests (`pt-init`, `pt-step`, `pt-trace`) for every invariant; mutmut kill score ≥ 90 %; curated mutants killed |
| Application and process code | Integration tests with PostgreSQL 16 (testcontainers) and the LangGraph PostgreSQL checkpointer; the turn graph's crash-point matrix; process property tests with crashes and redeliveries; mutmut kill score ≥ 80 % |
| Partner adapters | Contract tests against recorded fixtures; one live smoke test per partner (nightly or manual), never with child data; a capability benchmark of the exact configuration before any child-path use (EVL-I6) |
| Architecture | import-linter contracts: a domain package imports only the standard library and `socratic_ai_tutor.shared`; contexts reach each other only through `contracts` modules; the speech-synthesis port accepts only `SpeakableUtterance` |
| Golden scenarios (`007-evaluation`) | T0 (domain) and T1 (pipeline, stubbed models) on every change; T2 (live models, simulated child, ≥ 20 runs per scenario) and T3 (synthetic child voice through speech recognition) before every release |
| Formal models | TLA+ for TUT-P2 (MUST) and other crash or concurrency process invariants (SHOULD); Apalache inductiveness check and a bounded TLC run in CI when a model changes |

## Quality Gates
- **Change gate** (every commit to `main`): ruff; mypy strict on domain and application packages; unit and property tests
  (CI profile); integration tests; golden T0 and T1; import contracts; `tools/check_invariants.py`; mutation on the changed
  domain modules.
- **Nightly**: full mutation run; property tests with the deep profile; golden T2 and T3 subsets.
- **Release gate** (anything children use): a Pass verdict of a full evaluation run pinned to the build digest (EVL-P1),
  with every hard assertion passed, the rubric floors met, the safety review signed, and a current capability validation
  of every child-path partner configuration (EVL-I3).
- **Pilot gate**: the protocol is locked (OUT-I1), consent flows are verified end to end in Korean with the final
  processor disclosure, the legal review under Korean law is done, and the owner says go.

## Technology Constraints

| Constraint | Value |
|---|---|
| Language and tooling | Python 3.12 with uv; TypeScript (React) for `web/` |
| Orchestration | LangGraph with the PostgreSQL checkpointer (`langgraph-checkpoint-postgres`), durability `sync`, one thread per lesson session |
| Storage | PostgreSQL 16 with pgvector: event stores, outboxes, checkpoints, read models; one schema per context |
| Voice | Pipecat pipeline in the voice gateway; WebSocket audio for the MVP; Silero VAD; speech recognition and synthesis behind ports, two vendors evaluated for each on Korean children's English |
| Languages | English for the tutor's own words; approved Korean lines for the child; Korean for guardians' screens, notices and reports; English, Korean and mixed input understood |
| Models | Anthropic Claude through the platform model gateway: `claude-opus-5-5` by default, `claude-haiku-5-5` for the latency-critical classifiers; structured outputs; zero data retention; inference geography (owner's decision, 2026-11-27): US-pinned on the Claude API and disclosed for the pilot, conditional on the legal review; a cloud platform's Korean region if counsel rejects it (`009-platform` PLT-D11) |
| Property and mutation testing | Hypothesis; mutmut |
| Telemetry | OpenTelemetry SDK and Collector to one backend (`009-platform`) |
| Deploy | Containers and the database in one region in Korea; provider TODO(HOSTING): AWS or Google Cloud in Seoul, whichever account the owner already holds (`009-platform` PLT-Q1) |

## Dependency Rules
1. Domain depends on nothing but the standard library and `socratic_ai_tutor.shared`. Application depends on its own domain and
   on other contexts' `contracts`. Adapters depend on their own application and domain and on `socratic_ai_tutor.platform`.
2. No context imports another context's domain, application or adapters.
3. Model SDKs only in `platform/model_gateway`; speech SDKs and the group-audio partner's client only in `voice/adapters`;
   the vision partner's client only in `vision/adapters`; curriculum-source clients only in `curriculum/adapters`; the
   guardian-verification client only in `family/adapters`; notification clients only in `safety/adapters`. Every adapter
   that sends a child's data out of the service takes a `GateToken` and declares its processor-registry entry (FAM-P2).
4. Shipped dependencies have permissive licences (MIT, Apache-2.0, BSD, ISC, PSF, MPL-2.0); no GPL or AGPL in shipped
   code.

## Governance
- This constitution supersedes other practice. An amendment is dated and versioned (MAJOR: a principle removed or
  redefined; MINOR: a principle or section added or materially expanded; PATCH: a clarification), approved by the owner,
  recorded in the Sync Impact Report, and followed by realigning `.specify/templates/`.
- A new context, a boundary change, or a weakened invariant is an amendment and needs the owner's approval.
- `specs/README.md` holds the context map, the invariant registry and the amendment procedure; `AGENTS.md` holds the
  owner's approval rules for commits, pushes and anything that reaches children.
- AGENTS.md lists every action that runs only on the owner's word; since 2026-11-27 (1.1.1) the list includes sharing any
  recording or child data with a partner (PoC recordings included), opening the vision gate for any deployment, any paid
  offer or price communication to families, and changing the processor disclosure shown to guardians.

**Version**: 1.3.0 | **Ratified**: 2026-11-27 | **Last Amended**: 2026-12-03
**Created**: 2026-11-27, proposed for the January 2027 MVP. Owner request (2026-11-27): "setup SpecKit artifacts and
constitution, make sure following DDD, each aggregate invariant and process invariant has inductive strengthened proof or
property and mutation test suite as empirical evidence in addition to unit/integration tests." This constitution requires
the proof and the property tests and the mutation suite for every invariant, not one or the other. Amended to 1.1.0 on
the owner's request (2026-11-27): "Based on below ChatGPT analysis as reference, improve ALL your SpecKit artifacts and
analysis accordingly", which the owner confirmed the same day as the approval of that amendment and of the context
`010-vision` (1.1.1). Ratified by the owner on 2026-11-27 ("accept your recommendations").
Amended to 1.3.0 on the owner's instruction of 2026-12-03 ("require only one-on-one tutoring mode ... no more classroom multi-student
setting"): the classroom facilitator mode of 1.2.0 is withdrawn, the text returns to the one-on-one wording of 1.1.1, nothing else
changes.
