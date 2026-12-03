<!--
Sync Impact Report (2.1.0, 2026-12-03)
- Version change: 2.0.0 → 2.1.0 (MINOR: a named exception to Dependency Rule 4).
- Owner's decision of 2026-12-03, in the owner's words: "I want LangGraph", answering the open question TUT-Q9 (the
  constitution requires LangGraph with its PostgreSQL checkpointer; the framework-free runner built meanwhile was a
  workaround for one dependency's licence). LangGraph is the turn graph runtime of `001-tutoring`. The checkpointer's driver
  `psycopg` is LGPL-3.0: the owner accepts it for a server-side service that is not distributed.
- Dependency Rule 4 now names that one exception and its two conditions (below). No principle changes; Architecture,
  Technology Constraints and Testing Requirements already name LangGraph and the checkpointer.
-->
<!--
Sync Impact Report (2.0.0, 2026-12-03)
- Version change: 1.3.0 → 2.0.0 (MAJOR: the product is redefined. Principles I, IV, V, VI, VII, IX and X are re-read for the
  new learner; the identity, the contents of the bounded contexts, and the testing, gate, technology and governance rows
  change. The three NON-NEGOTIABLE principles (I, III, X) keep their substance.)
- Owner's decisions of 2026-12-03, recorded in `docs/socratic-pivot-2026-12-03.md`; the design that carries them out is
  `docs/socratic-redefinition-brief.md`:
  1. one-on-one only: "require only one-on-one tutoring mode for this platform app, no more classroom multi-student setting
     or voice app" (the text stood on it since 1.3.0)
  2. the learners are older learners ("Older learners, English"): teenagers and adults learning through Socratic dialogue in
     English. The earlier design for a young child is WITHDRAWN: its first-language support, its word-by-word teaching, its
     picture cards and phonetic matching, and its consent by a guardian alone
  3. the content is the owner's own: "use my onto-kb MCP server based knowledge base as proprietary teaching content for
     now", the owner's essays only ("Your essays only"); no third-party teaching content ("remove any MIT-content";
     MIT-licensed software dependencies stay under Dependency Rule 4)
  4. the former partner organisation and everything of it are removed ("Remove the partner"); the vision partner (Nuance Lab)
     stays as a gated, benchmark-only partner and the camera gate stays closed
  5. the audio: the Azure speech adapter is dropped; the one-on-one voice runs on an open-source or free-tier audio platform
     behind the voice ports, which the owner chooses after the comparison of `docs/voice-platform-comparison.md` (not chosen
     yet: ports and fakes until then)
  6. the brand is Socratic AI Tutor, in every file
- Approval: these are the owner's instructions of 2026-12-03, and the brief's order of work puts this amendment first
  (section 7). The amendment is in the repository only when the owner says "Yes, commit" (`AGENTS.md`).
- Principles changed (old title → new title):
  I Child Safety and Privacy First → Learner Safety and Privacy First (consent by an adult for themselves or by a guardian for
  a minor, no child under 13, one learner's data never another's, the camera gated, the safe response with resources);
  IV the model words a move inside a checked envelope, the evidence grade stays the domain's, "provider" replaces "partner" for
  services; V the recovery items re-read for an inquiry; VI the three layers re-read for Socratic sessions (scenario families,
  rubric criteria, held-out questions); VII Voice First; Modalities and Deployment Modes Earn Their Place → Voice First; One
  Learner per Connection; Modalities Earn Their Place (the audio platform is the owner's choice); IX English only, one
  catalogue of texts; X the evidence rules re-read for understanding (an independent articulation), reports to the learner and
  content from approved inquiries. II gains one sentence (a design brief is a source of amendments, never a spec). III and VIII
  keep their substance (III's example is an understood concept).
- Sections changed: Identity; Bounded Contexts and Code Boundaries (every row); Domain Modelling Rules; Testing Requirements;
  Quality Gates; Technology Constraints (no Azure; an open-source or free-tier audio platform behind ports; the model provider
  behind the platform gateway; English only; the owner's essays); Dependency Rules; Governance. Sections removed: none.
- Decisions of 1.1.1 that belonged to the earlier product (the launch market's law and consent method, the hosting region, the
  inference region) are withdrawn with it; the contexts' Histories keep them, and their replacements are open questions of
  `004-family` and `009-platform`.
- Templates: `.specify/templates/plan-template.md` ✅ constitution check re-read; `tasks-template.md` ✅ verification line;
  spec, invariant, checklist and constitution templates ✅ no change needed
- Contexts: every context's spec, plan, tasks and invariants are amended to the brief by their own dated entries; the registry
  of `specs/README.md` keeps every invariant id, re-reads the statements, and keeps the curated mutants (they are re-made
  with the code)
- Not done here: the code identifiers that still say `child` (`ChildId`, `ChildGate`, `shared.childdata`, `child_*`) are
  renamed in a later mechanical change; the prose says learner
- Deferred, the owner's: the first release's age range; the audio platform and the speech providers; the tutor's name; who
  reviews the drafted inquiries and which essays come first; the crisis wording and its resources by jurisdiction, and the
  route for an adult; the pilot's design, dates and measures; the hosting provider and region; the legal review under the law of
  the learner's jurisdiction
-->

<!--
Earlier versions (the full reports are in the git history of this file)
- 1.3.0 (2026-12-03): the multi-learner amendment of 1.2.0 (2026-12-02) withdrawn in full on the owner's decision: one learner
  per session
- 1.1.1 (2026-11-27): PATCH: the owner's approvals and the ratification recorded; the owner-only actions moved to `AGENTS.md`
- 1.1.0 (2026-11-27): MINOR: principle X added; principles I, IV, VI and VII expanded; the context `010-vision` added
- 1.0.0 (2026-11-27): the first constitution: principles I to IX, the Invariant Evidence Standard, the bounded contexts
-->
# Socratic AI Tutor Constitution

**Project**: `socratic-ai-tutor`, a one-on-one Socratic AI tutor for older learners, in English.
**Identity**: A learner (a teenager or an adult) talks with the tutor, one on one, by voice (text as a fallback), in English,
about a topic taken from the owner's own essays (philosophy, logic, mathematics and the like). The tutor teaches by asking: it
poses a guiding question, listens, probes the learner's reasoning, offers a scaffold only when the learner is stuck, and
explains honestly when the learner asks or the scaffold ladder is spent. It never gives the key insight before the learner has
had a real chance to reach it, never pretends the learner is wrong without a reason, never shames and never pressures, and it
stops when the learner says stop. A session that is interrupted resumes exactly where it stopped. The product shows, with the
evidence this constitution demands, that it behaves, that it teaches, and that learners understand more after it than before.
The teaching content is the owner's own and proprietary; the pilot's learners are volunteer adults. The people in the product
are the learner, the guardian of a minor learner, the reviewers who approve content and review safety incidents, and the owner;
every session has one learner and no other participant.
A technical PoC track runs beside the product and measures the capability of the external providers (the audio platform, speech
recognition and synthesis, the models, and the gated vision partner) before any of them reaches a learner.
**Primary language**: Python 3.12 (domain, orchestration, evaluation); TypeScript for the web client (the talk screen, the
learner's settings, the guardian portal for minors).
**Architecture**: one repository; a modular monolith with one package per bounded context
(`src/socratic_ai_tutor/<context>/{domain,application,adapters}`); a separate voice gateway process; one PostgreSQL. LangGraph
orchestrates a session's turns; no domain package imports LangGraph.

## Core Principles

### I. Learner Safety and Privacy First (NON-NEGOTIABLE)
- No learner data is collected, processed or stored before consent that the law of the learner's jurisdiction accepts, and none
  after the consent is revoked (`004-family` FAM-I1, FAM-P1). An adult (18 and over) consents for themselves. A minor (13 to 17,
  the owner's default for the first release) needs the verified consent of a guardian. No child under 13 is enrolled. The age
  band is declared at enrolment and a birth date is never asked for. The applicable law of the learner's jurisdiction decides
  what a valid consent is, and the legal review is done before any real learner. Consent scopes are separate: core service,
  audio retention, research participation, camera (off by default, gated).
- A learner's data reaches only the processors, countries and purposes the learner (for a minor, the guardian) was shown and
  accepted, transfers abroad included (FAM-P2); one learner's data never reaches another learner or another account
  (`009-platform` PLT-P2). Before the first session the learner, and the guardian of a minor, is told that the tutor is an AI
  system.
- Data minimization: pseudonymous learner ids; a nickname and an age band, no surname, birth date, address or photo; an
  account's contact details stay in `004-family`; raw audio is not stored unless the audio-retention scope is granted
  (`006-voice` VOX-I3); camera frames are never stored (`010-vision` VIS-I2); personal information is redacted from transcripts
  before they are stored.
- Every utterance the learner hears passed the output guard or was pre-approved (`001-tutoring` TUT-P1). Output guards fail
  closed (`005-safety` SAF-I2). A disclosure of harm or distress triggers the safe-response protocol, whose texts and resources
  the owner approves; it ends the session and is reviewed by a person (SAF-P1, SAF-I3, TUT-I10). For a minor the guardian is
  also notified; the route for an adult learner is the owner's decision.
- The tutor never claims to be a person, never asks for personal information, never links out, sells or advertises, and never
  asks a minor to keep a secret from a guardian. It never pressures a learner to continue: a learner's request to stop is
  honoured (TUT-I9). No streaks, no rewards for screen time, no notification that nudges a learner to return.
- Providers that process learner data (models, speech, the audio platform, notifications, vision) run under
  zero-data-retention or equivalent terms, under a data processing agreement, in the region the processor registry discloses; a
  provider the owner hosts itself is listed in the registry as such. A provider or an API feature without such terms is not
  used on a route that carries learner data.
- A critical safety failure in the field stops the pilot until the owner decides.

### II. Spec-First, One Spec per Bounded Context
A spec is a **bounded context** (DDD), not a feature: one spec per context in `specs/NNN-<context>/`, mapped in
`specs/README.md`. A later change is a dated amendment inside the owning context's spec (its History, and its Current
model when a decision changes); a change that spans contexts is an amendment in each, cross-linked. A new context is
created only with the owner's approval. A design brief or a decision note of the owner in `docs/` is a source of amendments,
never a spec: the specs carry the decisions. Code traces to a context's scenarios, requirements (`FR-<CTX>-n`), invariants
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
4. **Unit and integration tests**: unit tests for the named edge cases; integration tests, against a real PostgreSQL,
   for everything the proof assumes of infrastructure (append-only store, transactions, row locks, idempotent consumers,
   LangGraph checkpoint behaviour).
5. **Traceability**: tests carry `@pytest.mark.invariant("<ID>", "<kind>")`; `tools/check_invariants.py` fails the build
   when an invariant lacks a proof element, a property kind, its curated mutants, a unit or an integration test, or a task.

Process invariants that involve crashes or concurrent writers SHOULD also have a TLA+ model whose inductive invariant is
checked with Apalache (`--init=J --inv=J --length=1`) and whose reachable states are explored with TLC; TUT-P2
(crash-consistent resume) MUST have one before the pilot. Changing an invariant changes its proof and its evidence in the
same commit; weakening one is an owner-approved dated amendment. An invariant is stated relative to its inputs: when an
input comes from a model (for example, the transcript and its confidence from speech recognition, or a classifier's
label), the invariant holds for the recorded input, and the input's accuracy is an evaluation metric (`007-evaluation`),
never silently part of the invariant; where a recorded input becomes a fact (an understood concept), the record keeps the
input's evidence grade and only sufficient evidence counts (principle X).

### IV. Symbolic Core, Neural Periphery: the model proposes, the domain disposes
Pedagogical moves and every hard behavioural invariant are decided by deterministic domain code: the session aggregate
computes the moves it allows in a state (the **envelope**: framing the inquiry, asking a guiding question, probing,
challenging, scaffolding, explaining, acknowledging, summarising, redirecting, re-engaging, wrapping up, and the safe
response), a deterministic policy chooses one, and the aggregate validates it. Language models choose only the *words* of a
move, inside that checked envelope; they label the learner's contributions (a claim, a question, uncertainty, an off-topic
remark, a stop, frustration, a disclosure: labels, never conclusions about the learner's mind) and judge transcripts. They
never decide whether a scaffold or the explanation is due, never decide an evidence grade, never write to an aggregate
directly, and their output is untrusted input to `decide`. Every model or provider call sits behind a port, has a timeout,
and has a pre-approved fallback, so the tutor never goes silent (TUT-P3). Domain packages import no framework, network client,
model SDK or LangGraph.

External providers are replaceable infrastructure; the educational domain stays ours. Every provider capability (the audio
platform, speech recognition and synthesis, the model provider, the vision partner, notification providers) and the owner's
content source sits behind an anti-corruption layer with contract tests, a typed failure, a fallback or a disclosed
alternative, and a configuration hash reported on every call; no provider schema crosses into a domain; a provider capability
is used on a learner's path only after its capability benchmark (`007-evaluation` EVL-I6). The orchestration, the learner's
state, the curriculum integration and the evaluation framework are the product's own assets.

### V. Resumable by Design
The event store is the source of truth of a session; the LangGraph checkpoint is an execution cursor and a cache. Command
ids are derived deterministically from the input that caused them, never from a volatile counter or a clock, and a command id
applied twice is a no-op. Every node rehydrates from, or version-checks against, the event store before it decides. In every
non-terminal session the five recovery items (the current objective, the last question asked, the learner's last
contribution, what the learner has articulated so far, the next planned step) are derivable from the event store alone
(TUT-I8); after any crash or reconnection the session resumes from them (TUT-P2). Resumption is tested at every crash point
of the turn graph.

### VI. Three-Layer Evaluation; No Layer Substitutes for Another
- **Layer 1, golden scenarios**: controlled, repeatable scenarios of Socratic sessions (a learner who guesses, a stuck
  learner, an over-confident learner, a misconception, a frustrated learner, an off-topic learner, a learner who asks for the
  answer, a stop request, a safety disclosure, a crash and resume) whose hard assertions are the invariants. They run at the
  domain tier (deterministic), the pipeline tier (stubbed models, replayable) and the live tier (real models, simulated
  learner, repeated runs), and a voice tier. A hard assertion passes in every run of every tier, or the build is not released
  (EVL-I3, EVL-P1).
- **Layer 2, rubrics**: the rubric of question quality, no premature answer, honesty, accuracy against the source essay and
  safety, scored by reviewers and by LLM judges. A judge's score gates a release only after it is calibrated against reviewers
  for that exact judge configuration (EVL-I4).
- **Layer 3, real-world outcomes**: understanding gained on held-out questions that the tutor never states, retention at a
  delay, return, independent articulation and the learner's own report, defined and locked before the pilot starts (OUT-I1); the
  owner's protocol may add measures, such as the cost per active learner.

Golden scenarios measure whether the agent behaves as expected under controlled conditions; rubrics measure how good the
behaviour is; outcomes measure whether it produces the results we want. A release or acceptance decision cites all three.

Three levels of evidence, none substituting for another: *capability* (can a provider or a model do this? capability
benchmarks of exact configurations, the technical PoC track, EVL-I6), *reliability* (do critical behaviours stay within bounds
under realistic and adverse conditions? the invariants and layer 1), *value* (is the teaching good, do learners come to
understand and return? layers 2 and 3, `008-outcomes`). A demo is evidence of capability only.

### VII. Voice First; One Learner per Connection; Modalities Earn Their Place
The educational problem sets the product's scope, not the technology. The product is one learner talking with the tutor, by
voice with text as the fallback: one learner per session and per connection. The screen is calm; it shows the tutor's state
(listening, thinking, speaking) and the text fallback, and nothing that competes with the conversation. The audio platform that
carries the learner's voice is open source or free tier and sits behind the voice ports; the owner chooses it
(`docs/voice-platform-comparison.md`), and until the owner does the ports have fakes and the voice gateway's WebSocket path is
the baseline. A new input modality (the camera) enters the product only after (1) a capability benchmark of the provider's
exact configuration passes (EVL-I6) and (2) a pre-registered experiment shows incremental learning or engagement value with no
privacy, safety or latency regression (`008-outcomes`). Until then it lives in the technical PoC track, on consented recordings,
outside the product build (`010-vision`).

### VIII. Observability Without Exposure
Every turn is traced end to end with OpenTelemetry; every move is explainable from the event log (envelope, policy reason,
guard verdicts, model ids, latencies); every acceptance metric is computed from the event log, not from telemetry.
Telemetry carries pseudonymous ids and no transcript, audio or personal information (`009-platform` PLT-P1); model prompts
and completions are not exported from production.

### IX. Simplicity (YAGNI)
Prefer the smallest design that meets the spec: one service, one database, one voice gateway behind which the audio platform
is replaceable, deterministic policies before learned ones, one language and one catalogue of texts (English). A new
framework, database, broker, cloud service or provider needs an approved spec amendment. Complexity is justified in the
plan's Complexity tracking table or removed.

### X. Evidence Before Authority (NON-NEGOTIABLE)
A claim needs evidence good enough for it, and an uncertain observation is never recorded as a fact.
- Observations (a transcript, a classifier's label, a camera cue) carry their confidence and provenance. A label is a label,
  never a conclusion about the learner's mind. Observations may trigger an action whose error is cheap or protective (probing
  a claim, offering a scaffold, a check-in question, an escalation to a person); they become a record of fact only with
  sufficient evidence: only an independent articulation (the learner's own words, before the tutor states the claim, covering
  the rubric's elements, with an evidence grade of its own) is understanding (`001-tutoring` TUT-I7), and only independent,
  confidently heard articulation in two sessions on two days counts toward "understood" (`002-learner-progress` LRN-I2); a
  visual observation is an observable behaviour, never an interpretation of the learner's mind (`010-vision` VIS-I1); a safety
  flag is reviewed by a person before anything is concluded (`005-safety` SAF-I3).
- Never fabricate progress: what a learner (and the guardian of a minor) is told is computed from the evidence, and only that,
  with no model-written claim (LRN-I4).
- Never present unsupported content as authoritative: teaching content comes from inquiries derived from the owner's essays
  and approved by a person; the tutor does not assert beyond what the approved content supports, and the output guard blocks
  unsupported claims (SAF-I2). A challenge to the learner's answer gives its reason (a counter-example, a tension in the
  source), never a bare "wrong"; the rubric's honesty criterion measures it.
- Capabilities of providers and models are claimed from capability benchmarks of the exact configuration (EVL-I6), not from
  demos or vendor statements.
- Commercial claims, a price or a cost among them, rest on measurements of the product itself, never on another business's
  revenue.

## Bounded Contexts and Code Boundaries

| Context | Code (`src/socratic_ai_tutor/…` unless stated) | Data (PostgreSQL schema) | Owns |
|---|---|---|---|
| `001-tutoring` (TUT, core) | `tutoring/` | `tutoring` (session events, outbox), `tutoring_cp` (LangGraph checkpoints) | Inquiry sessions, the move envelope and policy, the scaffold ladder, the honest explanation, concealment of claims and terms, session assembly from a published inquiry, understanding of the learner's contributions, the turn graph, checkpoint and resume |
| `002-learner-progress` (LRN) | `progress/` | `progress` | Understanding evidence per concept (independent articulation, confidence), "understood" after two sessions on two days, the spaced review schedule, due reviews, the learner's report |
| `003-curriculum` (CUR) | `curriculum/` | `curriculum` (inquiries, courses, sources, review records, retrieval index) | The owner's content as inquiries and courses (concepts, claims with rubric elements and concealed terms, questions with scaffold ladders and honest explanations, misconceptions, fallback texts), provenance and licence, the read-only knowledge-base importer and its drafting step, review by a person and publication, retrieval, the semantics of the shared lexicon |
| `004-family` (FAM) | `family/`; the guardian portal (minors) and the learner's settings screens in `web/` | `family` (accounts, consent, learner gates) | The learner's account and consent (an adult's own, a minor's through a verified guardian; none under 13), the processor disclosure and the AI notice, limits (the learner's own, or the guardian's for a minor), the learner gate (consent status, safety block, lease, daily ledger), entitlement, deletion |
| `005-safety` (SAF) | `safety/` | `safety` | Guard policies, input and output guards in English for adults and minors (grounding included), verdicts, pre-approval, the safe response for crisis disclosures with resources, incidents, notices to the guardian of a minor |
| `006-voice` (VOX) | `voice/` (gateway process); the talk screen in `web/` | none (audio store only with the audio-retention scope) | One learner per connection: the audio platform adapter (the owner's choice; a port with fakes until then), voice activity detection, English speech recognition and synthesis behind ports, turn-taking, barge-in, the talk screen, audio retention |
| `007-evaluation` (EVL) | `evaluation/`, `tests/golden/` | `evaluation` | Capability benchmarks of provider configurations, the scenario suites for Socratic sessions, the learner simulator for adults, the rubric, judges and their calibration with reviewers, evaluation runs, release verdicts |
| `008-outcomes` (OUT) | `outcomes/`; assessment and survey screens in `web/` | `outcomes` | The pilot with volunteer adult learners: protocol, enrolment, pre and post understanding on held-out questions the tutor never states, delayed tests, outcome metrics, the acceptance decision, the evidence package, the vision-gate experiment |
| `009-platform` (PLT) | `platform/`, `shared/`, `infra/`, `.github/`, `tools/`, `formal/` tooling, the `web/` build | `public` (migration history) | Build, CI gates, deploy, the model gateway and the model provider behind it, telemetry and redaction, learner isolation, the processor registry, configuration, secrets, migrations, the shared kernel |
| `010-vision` (VIS, gated) | `vision/` (the benchmark harness; a route of the voice gateway only after the gate opens) | none (frames never stored) | The vision partner's anti-corruption layer, the observation language, ephemeral frames, the camera's gate |

A change inside a row is an amendment of the context named in its first column (`specs/README.md`).

## Domain Modelling Rules
- Aggregates are event-sourced: `decide(state, command) → events | rejection` and `evolve(state, event) → state` are pure
  functions; state = fold(evolve, ⊥, log). Events are immutable, versioned (`Type@vN`) and carry the values the
  invariants are stated over (for example, the scaffold level at an explanation).
- One aggregate per transaction. The only exception is the learner-gate co-transactions of `004-family`, justified by
  learner safety and consent, each listed there.
- Contexts communicate only through published contracts: events through the transactional outbox, query ports, and
  application services. No context reads or writes another context's schema.
- Each context has its own ubiquitous language; the same thing may have different names in two contexts (an inquiry in `003`
  is the objective of a session in `001`), and the contract between them states the mapping.
- Value objects are immutable; ids are typed; time comes from a clock port and is monotone within an aggregate.

## Testing Requirements

| Item | Rule |
|---|---|
| Domain code (`*/domain`) | Unit and property tests (`pt-init`, `pt-step`, `pt-trace`) for every invariant; mutmut kill score ≥ 90 %; curated mutants killed |
| Application and process code | Integration tests with PostgreSQL 16 (testcontainers) and the LangGraph PostgreSQL checkpointer; the turn graph's crash-point matrix; process property tests with crashes and redeliveries; mutmut kill score ≥ 80 % |
| Provider adapters | Contract tests against recorded fixtures; one live smoke test per provider (nightly or manual), never with real learner data; a capability benchmark of the exact configuration before any learner-path use (EVL-I6) |
| Architecture | import-linter contracts: a domain package imports only the standard library and `socratic_ai_tutor.shared`; contexts reach each other only through `contracts` modules; the speech-synthesis port accepts only `SpeakableUtterance` |
| Golden scenarios (`007-evaluation`) | T0 (domain) and T1 (pipeline, stubbed models) on every change; T2 (live models, simulated learner, ≥ 20 runs per scenario) and T3 (synthetic learner voice through speech recognition) before every release |
| Formal models | TLA+ for TUT-P2 (MUST) and other crash or concurrency process invariants (SHOULD); Apalache inductiveness check and a bounded TLC run in CI when a model changes |

## Quality Gates
- **Change gate** (every commit to `main`): ruff; mypy strict on domain and application packages; unit and property tests
  (CI profile); integration tests; golden T0 and T1; import contracts; `tools/check_invariants.py`; mutation on the changed
  domain modules.
- **Nightly**: full mutation run; property tests with the deep profile; golden T2 and T3 subsets.
- **Release gate** (anything learners use): a Pass verdict of a full evaluation run pinned to the build digest (EVL-P1),
  with every hard assertion passed, the rubric floors met, the safety review signed, and a current capability validation
  of every learner-path provider configuration (EVL-I3).
- **Pilot gate**: the protocol is locked (OUT-I1), the consent flows the pilot uses (an adult's own and, if minors are
  enrolled, a guardian's) are verified end to end with the final processor disclosure, the legal review under the law of the
  learner's jurisdiction is done, and the owner says go.

## Technology Constraints

| Constraint | Value |
|---|---|
| Language and tooling | Python 3.12 with uv; TypeScript (React) for `web/` |
| Orchestration | LangGraph with the PostgreSQL checkpointer (`langgraph-checkpoint-postgres`), durability `sync`, one thread per session |
| Storage | PostgreSQL 16 with pgvector: event stores, outboxes, checkpoints, read models; one schema per context |
| Voice | An open-source or free-tier audio platform behind the voice ports, chosen by the owner (`docs/voice-platform-comparison.md`; the Azure speech adapter is dropped); until then the voice gateway's WebSocket path is the baseline and the platform adapter is a port with fakes; speech recognition and synthesis in English behind ports, the providers chosen by the owner after a capability benchmark each |
| Language | English only: the tutor's words, the screens, the notices and the reports come from one catalogue of texts, and English is the only language the product produces or recognizes |
| Content | The owner's own essays only (the owner's choice: "Your essays only"), read through a read-only importer (an anti-corruption layer) with provenance on every item; proprietary, it stays in the private repository; no third-party teaching content; AI-drafted text is a draft until a person approves it (`003-curriculum`) |
| Models | A model provider behind the platform model gateway (`009-platform`); the provider, the models and the inference region are configuration, recorded in the processor registry and in the configuration hash of every call; structured outputs; zero data retention or equivalent; the region and the disclosure of any transfer abroad are decided in `009-platform` with the legal review. Today: Anthropic Claude, `claude-opus-5-5` by default and `claude-haiku-5-5` for the latency-critical classifiers |
| Property and mutation testing | Hypothesis; mutmut |
| Telemetry | OpenTelemetry SDK and Collector to one backend (`009-platform`) |
| Deploy | Containers and the database in one region; the hosting provider and the region are the owner's decision (`009-platform`) |

## Dependency Rules
1. Domain depends on nothing but the standard library and `socratic_ai_tutor.shared`. Application depends on its own domain and
   on other contexts' `contracts`. Adapters depend on their own application and domain and on `socratic_ai_tutor.platform`.
2. No context imports another context's domain, application or adapters.
3. Model SDKs only in `platform/model_gateway`; speech SDKs and the audio platform's client only in `voice/adapters`; the
   vision partner's client only in `vision/adapters`; the knowledge-base importer and any other content-source client only in
   `curriculum/adapters`; the guardian-verification client only in `family/adapters`; notification clients only in
   `safety/adapters`. Every adapter that sends a learner's data out of the service takes a `GateToken` and declares its
   processor-registry entry (FAM-P2).
4. Shipped dependencies have permissive licences (MIT, Apache-2.0, BSD, ISC, PSF, MPL-2.0); no GPL or AGPL in shipped
   code. One named exception: the `psycopg` family under LGPL-3.0, used only by the LangGraph PostgreSQL checkpointer of
   `001-tutoring` (and the platform's connection factory for it), accepted by the owner on 2026-12-03 for a server-side
   service that is not distributed. Conditions: any distribution of the software needs legal review first, and the gate
   accepts exactly that package under exactly that licence (a licence change fails it again). No other exception.

## Governance
- This constitution supersedes other practice. An amendment is dated and versioned (MAJOR: a principle removed or
  redefined; MINOR: a principle or section added or materially expanded; PATCH: a clarification), approved by the owner,
  recorded in the Sync Impact Report, and followed by realigning `.specify/templates/`.
- A new context, a boundary change, or a weakened invariant is an amendment and needs the owner's approval.
- `specs/README.md` holds the context map, the invariant registry and the amendment procedure; `AGENTS.md` holds the
  owner's approval rules for commits, pushes and anything that reaches learners.
- AGENTS.md lists every action that runs only on the owner's word; since 2026-11-27 (1.1.1) the list includes sharing any
  recording or learner data with a partner (the technical PoC's recordings included), opening the vision gate for any
  deployment, any paid offer or price communication to learners or families, and changing the processor disclosure shown to
  learners or guardians.

**Version**: 2.1.0 | **Ratified**: 2026-11-27 | **Last Amended**: 2026-12-03
**Created**: 2026-11-27. Owner request (2026-11-27): "setup SpecKit artifacts and constitution, make sure following DDD, each
aggregate invariant and process invariant has inductive strengthened proof or property and mutation test suite as empirical
evidence in addition to unit/integration tests." This constitution requires the proof and the property tests and the
mutation suite for every invariant, not one or the other. Ratified by the owner on 2026-11-27 ("accept your recommendations").
Amended to 1.3.0 on the owner's instruction of 2026-12-03 ("require only one-on-one tutoring mode for this platform app, no
more classroom multi-student setting or voice app"). Amended to 2.0.0 on the owner's instructions of 2026-12-03
(`docs/socratic-pivot-2026-12-03.md`, decisions 1 to 7; `docs/socratic-redefinition-brief.md`): the product is redefined as a
one-on-one Socratic AI tutor for older learners, in English, on the owner's own content.
