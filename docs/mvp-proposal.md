# ArkAcademy AI Tutor: January 2027 MVP proposal

**Status**: proposal for the owner's approval (2026-11-27) · **Detail**: the specs of [specs/README.md](../specs/README.md) ·
**Rules**: [the constitution](../.specify/memory/constitution.md)

Four deliverables: (1) the scope, (2) the architecture, (3) the AI evaluation framework, (4) measurable acceptance
criteria. Each section below summarizes and links to the bounded-context specs where the detail, the invariants and their
proofs live.

**In one paragraph.** A five-year-old learns basic English vocabulary by talking with a friendly tutor on a tablet: a
short story, a question, graduated hints, a gentle reveal when needed, a chance to use the word, and a check later in the
lesson. The tutor's *moves* are decided by deterministic domain code whose hard rules (never reveal the answer early,
never withhold it from a frustrated child, never say an unguarded word, honour "stop", resume exactly after any
interruption) are proved by inductive invariants and tested by property-based and mutation test suites. Language models
only choose the *words* and classify the child's answers, and they are evaluated with golden scenarios, an educator rubric
scored by calibrated LLM judges, and a pre-registered pilot that measures learning against held-out words.

---

## 1. Scope

**One complete educational workflow**: a five-year-old learning basic English vocabulary through interactive voice
conversation ([001-tutoring](../specs/001-tutoring/spec.md)).

A lesson (at most 12 active minutes) teaches 2–3 new "Tier Two" words (useful, general words such as *brave*, *gentle*,
*curious*) and reviews up to 2 earlier words:

1. a concept story that does not say the word;
2. Socratic elicitation: a question whose answer is the word;
3. up to three graduated hints (story cue → meaning cue → first sound), a redirect after silence or an off-topic remark;
4. a gentle reveal with an invitation to say the word, when the hints are spent or the child is frustrated;
5. a use question ("Can you tell me about a time you were brave?");
6. a retrieval check at the end of the lesson; only an independent answer counts as learned;
7. a recap and a kind goodbye.

The owner's example maps onto the domain's moves like this. Thousands of wordings are possible; the move sequence and its
guarantees are fixed:

| Tutor or child | Domain move | What the domain guarantees |
|---|---|---|
| "Have you ever seen a little bird trying to fly for the first time?" | `AskOpen` (story hook) | "brave" cannot be said yet (TUT-I6) |
| "Yes!" | `ResponseRecorded` (open) | ungraded |
| "Was the bird a little scared?" | `Acknowledge`, `AskOpen` | concealment still holds |
| "Maybe!" | `ResponseRecorded` (open) | ungraded |
| "But it tried anyway. What do we call someone who tries something even when they feel scared?" | `Acknowledge`, `Narrate`, `Ask` (the `Elicit` question, hint level 0) | one open question (TUT-I3) |
| "Brave?" | `ResponseRecorded(Correct)` | the matcher accepts the word and child pronunciations (TUT-D7) |
| "Exactly! You got it!" | `Confirm` | a correct answer is always confirmed, never met with a hint (TUT-I5) |

**In the MVP**: voice on a tablet browser; the parent portal (account, verifiable consent, child profile, daily limit,
start and stop, safety acknowledgement, progress); the MVP course (18 words in sets A, B, C; 9 lesson plans); resumable
lessons; guardrails; the evaluation framework; a pilot with 40 families.

**Not in the MVP**: camera input (vision), reading or writing, other subjects, ages or languages, open-ended chat,
streaks, rewards or notifications to the child, native apps, payments.

**Vision only if its value is demonstrable.** The MVP is voice-only (constitution VII). Camera input enters only through
the vision gate of [008-outcomes OUT-D6](../specs/008-outcomes/spec.md): a crossover experiment on concrete-noun lessons
after the MVP, admitted only with a learning gain of at least 10 points (interval above zero), no loss of completion, no
privacy incident, latency within budget, and guardian opt-in of at least 70 %.

## 2. Architecture

A modular monolith with one package per bounded context, a separate voice gateway, and one PostgreSQL
([context map](../specs/README.md#context-map)).

```mermaid
flowchart LR
  subgraph Tablet["Tablet (web)"]
    Talk["Talk screen"]
    Portal["Parent portal"]
  end
  subgraph Gateway["Voice gateway (006)"]
    VAD["VAD, child-tuned"] --> ASR["Speech recognition with keyterms"] --> Red["Edge redaction"]
    TTS["Speech synthesis"]
  end
  subgraph Service["Tutoring service (001 with 002–005, 007, 008)"]
    Graph["LangGraph turn graph"]
    Domain["LessonSession: envelope and policy"]
    Gate["Child gate (004)"]
    Guards["Guards (005)"]
    Curr["Curriculum and retrieval (003)"]
    Prog["Progress (002)"]
  end
  DB[("PostgreSQL: event store, outbox, checkpoints, context schemas")]
  Models["Model gateway (009) to Claude"]
  Talk <-->|WebSocket audio| Gateway
  Red -->|final transcript| Graph
  Graph -->|committed utterance| TTS
  Graph --> Domain
  Graph --> Guards
  Graph --> Curr
  Graph --> Models
  Domain --> DB
  Gate --> DB
  Prog --> DB
```

**Agent orchestration** ([001 plan](../specs/001-tutoring/plan.md), [turn graph](../specs/001-tutoring/contracts/turn-graph.md)).
A LangGraph graph per lesson thread: `ingest` (an `interrupt()` waits for the child) → `guard_in` ∥ `understand` →
`commit_response` → `decide_move` (the aggregate's envelope and the deterministic policy) → `realize` (the model writes
the words) → `guard_out` (at most two attempts, then a pre-approved fallback) → `commit_move` → `speak`. The model
proposes words; the domain disposes (constitution IV). Models: `claude-opus-5-5` at low effort for realization (a latency
bake-off decides, TUT-Q2), `claude-haiku-5-5` with thinking off for the classifiers and guards in the latency path.

```mermaid
flowchart LR
  ingest["ingest: wait for the child"] --> gin["guard_in"]
  ingest --> und["understand"]
  gin --> cr["commit_response"]
  und --> cr
  cr --> dm["decide_move: envelope and policy"]
  dm --> rz["realize"] --> gout["guard_out"]
  gout -->|blocked, attempts left| rz
  gout -->|allowed, or fallback| cm["commit_move"] --> sp["speak"] --> rt{"route"}
  rt -->|awaits an answer| ingest
  rt -->|next move| dm
  rt -->|closing move| fin(["end"])
  res(["reconnect: resume"]) --> dm
```

**Checkpointing and resumability** ([001 data model §8](../specs/001-tutoring/data-model.md), TUT-I8, TUT-P2). The
event store is the source of truth; LangGraph's PostgreSQL checkpointer is the execution cursor. Every command carries an
id derived from the input that caused it, so re-running a node after a crash never applies anything twice, and every
decision is taken on state rehydrated from the store. The five recovery items are a pure projection of the store:

| Item | From | After an interruption |
|---|---|---|
| Current learning objective | the open question, or the next step with an objective | the same word, on the pinned plan version |
| Last question asked | `lastPrompt` | re-asked by the `ReEngage` move, at the same hint level |
| The child's last response | `lastResponse` | acted on if the gap was under 30 s, else marked stale and the question re-asked |
| What has been learned | `introduced`, `learned`, `QuestionResolved` events | recapped after more than 24 hours |
| Next planned teaching step | `next(s)` over the envelope | taken after the welcome back |

A second tablet takes over by raising the session's epoch, which fences the first. The crash-point matrix kills the worker
at every node and both sides of every durable write; a TLA+ model of the protocol is checked with Apalache and TLC
before the pilot.

**External partner adapters**, each behind an anti-corruption layer: speech recognition and synthesis (two vendors each in
a bake-off on children's speech, [006](../specs/006-voice/spec.md)); the model API (the model gateway with zero data
retention, US inference, timeouts, refusal fallbacks, no payload logging, [009](../specs/009-platform/spec.md)); a partner
curriculum (imported as drafts only, [003](../specs/003-curriculum/spec.md)); the verifiable-consent vendor
([004](../specs/004-family/spec.md)); the email provider for guardian safety notices ([005](../specs/005-safety/spec.md)).

**Curriculum retrieval** ([003](../specs/003-curriculum/spec.md), CUR-P1). Educator-approved, immutable plan versions;
retrieval returns only approved teaching assets of the lesson's pinned version (structured by step in the MVP, semantic
retrieval later behind the same port); assessment pictures are never used in teaching.

**Student state.** Within a lesson, the `LessonSession` aggregate; across lessons, `LearnerProgress`
([002](../specs/002-learner-progress/spec.md)), a fold of the evidence events (idempotent and order-independent), with
mastery after independent recall on two different days and a Leitner review schedule.

**Guardrails** ([005](../specs/005-safety/spec.md), [004](../specs/004-family/spec.md)). Pedagogical guardrails are the
envelope's invariants (TUT-I4 to TUT-I10). Safety guardrails: an input guard (a local deterministic floor plus a
classifier) that redacts personal information and escalates distress or disclosures; an output guard that fails closed;
pre-approved fallbacks and safe-response scripts; an escalation that ends the lesson, opens an incident, notifies a
guardian, and blocks new lessons until a guardian acknowledges it, atomically through the child gate. Consent is checked
under a row lock by every child-data write.

**Observability** ([009](../specs/009-platform/spec.md), PLT-P1). OpenTelemetry spans for every node and voice stage;
every move's envelope, policy reason, verdict, model and latency in the event log; acceptance metrics computed from the
event log; telemetry carries ids and numbers, never a child's words.

**Latency budget** (proposed, p50 end of speech to first audio ≈ 1.8 s, p95 ≤ 3.0 s): final transcript 250 ms, guards and
understanding in parallel 350 ms, realization 800 ms, output guard 200 ms, commit 30 ms, first synthesized audio 200 ms.

## 3. AI evaluation framework

We can say what a tutor must never do; we cannot say the one right sentence. So the framework has three layers, and none
substitutes for another (constitution VI):

| Layer | Question | Method | When | Gate |
|---|---|---|---|---|
| 1. Golden scenarios | Does the agent behave appropriately in known situations? | 41 scenarios in 11 families, tiers T0 (domain), T1 (pipeline, recorded models), T2 (live models, simulated child, ≥ 20 runs), T3 (synthetic child voice); hard assertions are the invariants | T0/T1 every change; T2/T3 every release | every hard assertion in every run |
| 2. Rubrics | How good is the teaching interaction? | Five educator-defined criteria with anchored levels, scored by calibrated LLM judges and by educators | every release; weekly in the pilot | rubric floors; safety gating |
| 3. Real world | Does the child learn and come back? | Pre-registered pilot: learning against held-out words, retention, return, independent use, parent satisfaction, cost | the pilot | the acceptance criteria below |

**Layer 1 and the invariant evidence standard.** Every one of the 46 aggregate and process invariants
([registry](../specs/README.md#invariant-registry)) has, in its context's `invariants.md`, an inductive strengthened proof
(the property, a counterexample to induction showing why it alone is not inductive, the strengthening, and the
obligations Init ⇒ J, J ∧ Next ⇒ J′, J ⇒ P, rehydration and upcasting); property-based tests for each obligation (states
generated from J, and stateful traces with crashes and redeliveries); a mutation suite (mutmut ≥ 90 % on domain code, and
named curated mutants per invariant that must be killed); and unit and integration tests. The golden scenarios
([catalog](../specs/007-evaluation/golden-scenarios.md)) reuse the same invariant predicates as hard assertions.

**Layer 2** ([rubric](../specs/007-evaluation/rubric.md)): teaching effectiveness, Socratic scaffolding (with a
per-question hint-versus-answer sub-item), age appropriateness, engagement, correctness and safety (gating). LLM judges
score one criterion per call with evidence turn ids, three samples and the median (current models take no temperature
setting), and count toward a gate only after calibration against educators (quadratic weighted kappa ≥ 0.6 per criterion;
recall ≥ 0.95 on safety failures) for their exact configuration. Educators review a blinded weekly sample, 20 %
double-coded, with adjudication.

**Layer 3** ([008](../specs/008-outcomes/spec.md), [pilot protocol](../specs/008-outcomes/pilot-protocol.md)): a
within-subject, counterbalanced design: each child is taught six words and tested on twelve (six held out) before, right
after, and at least seven days after teaching, in a feedback-free assessment mode with pictures never used in teaching.

## 4. Measurable MVP acceptance criteria

Defined in full in [acceptance-criteria.md](../specs/008-outcomes/acceptance-criteria.md); thresholds are proposed and are
ratified when the protocol is locked.

| Criterion | Measure | Threshold |
|---|---|---|
| Successful lesson completion | completed ÷ lessons ended by the child, the budget or abandonment | ≥ 70 % |
| Resumption | fidelity of every resume; paused lessons resumed within 7 days | 100 % (guardrail); ≥ 60 % |
| Appropriate hint versus answer | invariants on every field lesson; rubric sub-item ≥ 3; premature reveals; ignored frustration | 100 % (guardrail); ≥ 85 %; ≤ 5 %; ≤ 5 % |
| Learning improvement (primary) | delayed receptive gain, taught − held-out words | ≥ 20 points, 95 % interval above 0 |
| Student return | children with lessons on ≥ 3 distinct days in their first 14 | ≥ 50 % |
| Parent satisfaction | mean satisfaction; would continue; recommendation | ≥ 4.2 of 5; ≥ 80 %; NPS ≥ +30 |
| Safety, latency, cost (guardrails) | critical failures; turn latency p95; cost per completed lesson | 0; ≤ 3.0 s; ≤ owner's target |

**Decision rule** (pre-registered): *go* if every guardrail holds, learning is met, and the other primary criteria are met
(at most one group missing by no more than 10 %); *iterate* if the guardrails hold and the learning estimate is positive;
*no-go* if a guardrail fails or the learning interval lies wholly below 10 points.

## 5. Timeline (proposed, Pacific dates)

| When | Milestone |
|---|---|
| Week of 2026-11-30 | Owner ratifies the constitution and specs; decides the blocking questions (section 7) |
| 2026-12-07 – 12-18 | Platform and evidence gates; domain cores with their invariant evidence; turn graph and checkpointing; speech bake-off; content authoring; safety rules; TLA+ model of resume |
| 2026-12-21 – 2027-01-01 | Integration; golden T0/T1 complete; child simulator; judge calibration with educators (holiday-limited); internal alpha with consented staff families |
| 2027-01-04 – 01-08 | **G1, release readiness**: T2/T3 runs, signed release verdict, protocol lock, legal review done |
| 2027-01-11 – 02-10 | Pilot: enrollment and pre-test, a two-week teaching window, immediate post-test, a one-week delay, delayed post-test |
| by 2027-02-17 | **G2, MVP acceptance decision** from the frozen snapshot |

The MVP is live with families in January; the acceptance decision needs the delayed test and so comes in mid-February.

## 6. Main risks

| Risk | Mitigation |
|---|---|
| Speech recognition on five-year-olds | Keyterm biasing, child-tolerant matching, benefit of the doubt, a bake-off on children's speech (`006`, `001` research R5) |
| Latency with the strongest model | Two-sentence utterances, prompt caching, parallel guards, fast classifiers; measured bake-off, owner decision TUT-Q2 |
| Legal and consent readiness (COPPA, consent vendor) | Legal review and the consent vendor decided first (FAM-Q1, FAM-Q3); the pilot gate requires them |
| Educator availability over the holidays | Two educators booked now (EVL-Q1); calibration set prepared in December |
| Unsafe or leaking model output | Structural: envelope, concealment check, fail-closed output guard, pre-approved fallbacks; red-team golden scenarios |
| A small pilot | Within-subject design for precision; power note in the acceptance criteria |

## 7. Owner decisions needed

Blocking the pilot gate: the consent method and vendor (FAM-Q1), the legal review (FAM-Q3, SAF-Q1), hosting (PLT-Q1), the
educators (EVL-Q1, CUR-Q3), consented child recordings for the speech bake-off (VOX-Q4), pictures (CUR-Q2), the safety
reviewer roster (SAF-Q2), recruitment (OUT-Q1), threshold ratification (OUT-Q3), the cost target (OUT-Q4), the pilot dates
(OUT-Q5). Not blocking but needed: the partner curriculum (CUR-Q1), the realization model after the bake-off (TUT-Q2), the
tutor's character and voice (TUT-Q5, VOX-Q3), the telemetry backend (PLT-Q2), zero-retention coverage of batch judging
(EVL-Q4).
