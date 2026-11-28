# ArkAcademy AI Tutor: January 2027 MVP proposal

**Status**: proposal (2026-11-27), revised the same day after the owner's strategy analysis; that day the owner approved
the revision and the new context `010-vision`, ratified the constitution (1.1.1) and accepted the recommendations of
section 8, which lists what stays open ·
**Detail**: the specs of [specs/README.md](../specs/README.md) · **Rules**: [the constitution](../.specify/memory/constitution.md)

Four deliverables: (1) the scope, (2) the architecture, (3) the AI evaluation framework, (4) measurable acceptance
criteria. This revision folds in the owner's strategy: Korea first through Ark Academy's families, a voice partner and a
vision partner, Ark Academy's curriculum, the PoC and the MVP as parallel tracks, and five behavioural rules. Each
section summarizes and links to the bounded-context specs where the detail, the invariants and their proofs live.

**In one paragraph.** A Korean five-year-old from an Ark Academy family learns English words by talking with a friendly
tutor on a tablet at home: a short story, a question, graduated hints, a gentle reveal when needed, a chance to use the
word, and a check later in the lesson. The tutor's *moves* are decided by deterministic domain code whose hard rules
(never reveal the answer early, never withhold it from a frustrated child, never say an unguarded or unsupported word,
honour "stop" in English or Korean, never record a doubtful answer as learned, never mix one child's data with another's,
resume exactly after any interruption) are proved by inductive invariants and tested by property-based and mutation test
suites. Language models only choose the *words* and classify the child's answers; partners (speech, group audio, vision)
sit behind adapters and are believed only after capability benchmarks. A pre-registered pilot with 40 Ark Academy
families measures learning against held-out words, return, satisfaction and willingness to pay.

---

## 0. Strategy: what the MVP must prove, and to whom

The goal is a compelling MVP in January 2027 to secure funding. An MVP is not a demo: a demo shows that something *can*
work; an MVP shows that families *use and value* it; a reliable system shows that its critical behaviours *stay within
bounds*. Investors should see all three, each labelled for what it shows (`008` OUT-D14).

| Strategic asset | What it is | Whose | In this proposal |
|---|---|---|---|
| AI technology | The tutor: orchestration, the move envelope, student state, evaluation | The product's own | Contexts `001`, `002`, `007` |
| Proprietary content | Ark Academy's curriculum; MIT's Day of AI materials later (CC BY-NC-SA 4.0, so only under a written agreement) | Ark Academy; MIT (potential) | `003` CUR-D1, CUR-D9 |
| Technology partners | A Korean research partner (group audio for classrooms), Nuance Lab (visual context), speech vendors, the model provider | Partners, behind anti-corruption layers | `006` VOX-D11, `010-vision`, `009` PLT-D15 |
| Distribution and revenue | Ark Academy's families and teachers; about $100k a month of existing sales | Ark Academy | `008` OUT-D3, OUT-D12 |

**Market.** Korea first: families already spend heavily on English (the target price is about $1,500 a year), and many
children study English for years without the confidence to speak it. The playbook is the one Speak used: one problem,
one market, a subscription, then adjacent subjects (math; AI literacy for children and for parents). Ark Academy's
families are the first customers and its teachers the first educators.

**What we will not confuse.** Existing revenue is the channel, not evidence of the AI product's value: every acceptance
criterion is measured on the product itself (OUT-D12). A partner's description of its capability is not a capability:
it becomes one through a benchmark of its exact configuration (`007` EVL-I6). A successful demo is not reliability: that
comes from the invariants and the golden scenarios.

**Product definition** (the analysis' first question). The January MVP is an English-speaking AI tutor for one young
child at home, blended with Ark Academy's classes; it is not a classroom assistant and not a platform. The educational
problem sets the modalities: a five-year-old at home needs a voice conversation. Classroom group audio and visual context
are measured in the parallel technical track and enter the product only after a capability benchmark and a value
experiment (constitution VII).

**Why a family would pay for this rather than use a general assistant or an adult language app.** It is built for four-
to six-year-olds (short turns, scaffolding, a warm character, no persuasion, guardian controls); it teaches Ark Academy's
curriculum and reports to parents in Korean from evidence only; it carries guarantees a general tool does not (hint before
answer, no fabricated progress, guarded and grounded speech, consent and isolation of each child's data); its learning
effect is measured against held-out words; and it reaches families through an academy they already trust.

## 1. Two tracks and three kinds of evidence

| Track | Question | Scope | Output | Feeds |
|---|---|---|---|---|
| A. Product MVP | Do children learn and come back, and will families pay? | One workflow, voice, one child at home, Korea, Ark Academy's families (contexts `001`–`009`) | The pilot's acceptance decision | The acceptance (G2) and the fundraising review |
| B. Technical PoC | Can the partners do what the strategy needs? | Recognition of Korean children's English; the Korean partner's group audio; Nuance Lab's vision; latency and cost; offline, on consented recordings, outside the pilot build | Capability benchmarks and a report | The roadmap (classroom mode, vision) and the fundraising review |

| Evidence | What it shows | How | Where |
|---|---|---|---|
| Capability (PoC evaluation) | A partner or a model can do a task, at a configuration | Capability benchmarks: frozen definition, frozen dataset, exact configuration hash, complete run, expiry | `007` EVL-I6, `006`, `010` |
| Reliability | Critical behaviours stay within bounds under realistic and adverse conditions | 53 invariants with proofs, property and mutation suites; 60 golden scenarios at four tiers | Every context; `007` |
| Value (MVP evaluation) | The teaching is good, children learn and return, families pay, at a sustainable cost | The rubric with calibrated judges and educators; the pre-registered pilot | `007`, `008` |

The partner questions the analysis raises are answered by benchmarks, not by assumption: can the Korean partner identify
individual speakers in simultaneous speech, or only transcribe a group (`006` VOX-Q5)? Does Nuance Lab analyse real-time
video, frames or clips, and which behaviours (`010` VIS-Q1)?

## 2. Scope (deliverable 1)

**One complete educational workflow**: a five-year-old Korean learner of English discovering English words through an
interactive voice conversation ([001-tutoring](../specs/001-tutoring/spec.md)). A lesson (at most 12 active minutes)
teaches 2–3 new words from Ark Academy's curriculum at the cohort's level and reviews up to 2 earlier words:

1. a concept story that does not say the word;
2. Socratic elicitation: a question whose answer is the word;
3. up to three graduated hints (story cue → meaning cue, in Korean where the plan allows → first sound), a redirect after
   silence, an off-topic remark or "뭐라고?" ("what?");
4. a gentle reveal with an invitation to say the word, when the hints are spent or the child is frustrated;
5. a use question ("Can you tell me about a time you were brave?");
6. a retrieval check at the end of the lesson; only an independent, confidently heard answer counts as learned;
7. a recap and a kind goodbye.

The owner's example maps onto the domain's moves; thousands of wordings are possible, the move sequence and its
guarantees are fixed:

| Tutor or child | Domain move | What the domain guarantees |
|---|---|---|
| "Have you ever seen a little bird trying to fly for the first time?" | `AskOpen` (story hook) | "brave" cannot be said yet, nor written in Hangul (TUT-I6) |
| "Yes!" | `ResponseRecorded` (open) | ungraded |
| "But it tried anyway. What do we call someone who tries something even when they feel scared?" | `Acknowledge`, `Narrate`, `Ask` (hint level 0) | one open question (TUT-I3) |
| "용감한!" ("brave", in Korean) | `ResponseRecorded(Partial)` | the meaning is recognized, the English word is still the goal: no confirmation (TUT-I5) |
| "Yes, that's the idea! In English it starts with /br/…" | `Hint` (level 1 after a partial answer) | the hint never says the word (TUT-I6) |
| "브레이브!" ("brave" with a Korean accent) | `ResponseRecorded(Correct, Confident)` | the matcher accepts the item's Korean-transfer pronunciations (TUT-D7) |
| "Exactly! You got it!" | `Confirm` | a correct answer is always confirmed, never met with a hint (TUT-I5) |

**In the MVP**: voice on a tablet browser; the parent portal in Korean (verified guardian consent, the AI notice, the list
of processors and countries, child profile, daily limit, start and stop, safety acknowledgement, the progress view and a
weekly report); the MVP course (18 words from Ark Academy's curriculum in sets A, B, C; 9 lesson plans); resumable
lessons; guardrails in English and Korean; the evaluation framework; a pilot with 40 Ark Academy families in Korea; a real
paid continuation offer through Ark Academy's billing.

**Not in the MVP**: camera input and a classroom mode (technical track only); reading or writing; other subjects (math
and AI literacy come next); open-ended chat; streaks, rewards or notifications to the child; native apps; payment
processing in the product.

## 3. Architecture (deliverable 2)

A modular monolith with one package per bounded context, a separate voice gateway, and one PostgreSQL in a Korean region
([context map](../specs/README.md#context-map)); every partner behind an anti-corruption layer with a processor-registry
entry the guardian accepted.

```mermaid
flowchart LR
  subgraph Tablet["Tablet (web)"]
    Talk["Talk screen"]
    Portal["Parent portal (Korean)"]
  end
  subgraph Gateway["Voice gateway (006)"]
    VAD["VAD, child-tuned"] --> ASR["Recognition: Korean children's English, n-best with confidences"] --> Red["Edge redaction (EN, KO)"]
    TTS["Synthesis: English voice, Korean voice for approved lines"]
  end
  subgraph Service["Tutoring service (001 with 002–005, 007, 008)"]
    Graph["LangGraph turn graph"]
    Domain["LessonSession: envelope, policy, evidence grade"]
    Gate["Child gate and processor disclosure (004)"]
    Guards["Guards and grounding (005)"]
    Curr["Ark Academy curriculum and retrieval (003)"]
    Prog["Progress and reports (002)"]
  end
  subgraph Partners["Partners, behind anti-corruption layers"]
    Speech[["Speech vendors: Azure AI Speech first (VOX-D13)"]]
    Models[["Model gateway (009) to Claude"]]
    Notify[["Notification provider"]]
    KRP[["Korean research partner: group audio (PoC only)"]]
    NUA[["Nuance Lab: vision (010, PoC only)"]]
  end
  DB[("PostgreSQL in Korea: event store, outbox, checkpoints, context schemas, row-level security")]
  Talk <-->|WebSocket audio| Gateway
  ASR -.-> Speech
  TTS -.-> Speech
  Red -->|final transcript| Graph
  Graph -->|committed utterance| TTS
  Graph --> Domain
  Graph --> Guards
  Graph --> Curr
  Graph --> Models
  Guards --> Models
  Guards -.-> Notify
  Domain --> DB
  Gate --> DB
  Prog --> DB
```

| Component (the analysis' list) | Where | How |
|---|---|---|
| Multimodal ingestion | `006-voice`; `010-vision` behind its gate | Voice in the MVP; the camera only after a benchmark and the experiment of OUT-D6 |
| Partner adapters | Each consuming context's `adapters/` | Anti-corruption layer, contract tests, typed failure, fallback or disclosed alternative, configuration hash, processor entry, capability benchmark (PLT-D15) |
| Agent orchestrator | `001-tutoring` | LangGraph turn graph; the deterministic envelope and policy decide moves; models write words |
| Curriculum engine | `003-curriculum` | Ark Academy's materials imported as drafts, approved by educators, licensed, published immutably |
| Student state | `001` within a lesson, `002` across lessons | Event-sourced; mastery and reports from confident evidence only |
| Evaluation engine | `007-evaluation` | Capability benchmarks, golden scenarios, rubric, judges, educator review, the release verdict |
| Analytics | `008-outcomes`; `009` telemetry | Metrics from event logs and billing exports, never from telemetry; telemetry carries no child data |

**Agent orchestration** ([001 plan](../specs/001-tutoring/plan.md), [turn graph](../specs/001-tutoring/contracts/turn-graph.md)).
A LangGraph graph per lesson thread: `ingest` → `guard_in` ∥ `understand` (stop floor in English and Korean, then the
deterministic matcher with an evidence grade, then a classifier that never says `Correct`) → `commit_response` →
`decide_move` (the aggregate's envelope and the deterministic policy) → `realize` (English words from approved assets) →
`guard_out` (safety and grounding; at most two attempts, then a pre-approved fallback) → `commit_move` → `speak`. Models:
`claude-opus-5-5` at low effort for realization (a latency bake-off decides, TUT-Q2), `claude-haiku-5-5` for the
classifiers and guards in the latency path.

**Observations, interpretations and actions.** The analysis asks a reliable product to separate what was observed, how
it was interpreted, with what confidence, and what is done about it (constitution X):

| Observation | Interpretation and confidence | Action allowed | Never |
|---|---|---|---|
| A transcript near the target word | `Correct`, graded `Confident` or `Doubtful` from the recognizer's calibrated confidence | Confirm either way (benefit of the doubt in the conversation) | Record a doubtful answer as learned (TUT-I7, LRN-I2) |
| "This is too hard!" | `Frustrated` (a classifier label) | Reveal the answer gently (TUT-I5) | Report "your child was frustrated" (LRN-I4) |
| A safety-classifier flag | `Escalate` with a category | End the lesson, notify a guardian, block new lessons until acknowledged (SAF-P1) | Conclude anything about a family before a person reviews it (SAF-I3) |
| The camera sees the child looking away (gated) | `gaze_off_screen` with a confidence; no mental-state label exists (VIS-I1) | A short check-in question (TUT-D22) | Mark the child as bored or confused; change hints, reveals or progress |

**Checkpointing and resumability** ([001 data model §8](../specs/001-tutoring/data-model.md), TUT-I8, TUT-P2). The event
store is the source of truth; LangGraph's PostgreSQL checkpointer is the execution cursor. Every command carries an id
derived from the input that caused it, so re-running a node after a crash never applies anything twice. The five recovery
items are a pure projection of the store:

| Item | From | After an interruption |
|---|---|---|
| Current learning objective | the open question, or the next step with an objective | the same word, on the pinned plan version |
| Last question asked | `lastPrompt` | re-asked by the `ReEngage` move, at the same hint level |
| The child's last response | `lastResponse` (with its evidence grade) | acted on if the gap was under 30 s, else marked stale and the question re-asked |
| What has been learned | `introduced`, `learned`, `QuestionResolved` events | recapped after more than 24 hours |
| Next planned teaching step | `next(s)` over the envelope | taken after the welcome back |

**Ownership** (the analysis' fourth question). The product owns the orchestration, the student state, the curriculum
integration and the evaluation framework; partners are replaceable infrastructure under data processing agreements, each
with an alternative or a fallback (constitution IV).

**Privacy and residency** ([004](../specs/004-family/spec.md), [009](../specs/009-platform/spec.md)). Guardian consent
under Korea's Personal Information Protection Act (a legal representative's consent for a child under 14), the AI notice
required by Korea's AI Basic Act, and a disclosure of every processor and country before any data flows (FAM-P2); storage
in a Korean region; model inference US-pinned on the Claude API (the API offers `us` or `global`, not Korea) under zero
data retention and disclosed as a transfer abroad, or, if counsel rejects that, in a cloud platform's Korean region that
serves the chosen models (PLT-D11, the owner's decision of 2026-11-27); one child's data never reaches another child or
family (PLT-P2); camera frames never stored (VIS-I2).

**Latency budget** (proposed, p50 end of speech to first audio ≈ 1.8 s, p95 ≤ 3.0 s): final transcript 250 ms, guards and
understanding in parallel 350 ms, realization 800 ms, output guard with grounding 200 ms, commit 30 ms, first synthesized
audio 200 ms.

## 4. AI evaluation framework (deliverable 3)

We can say what a tutor must never do; we cannot say the one right sentence. So the framework has three layers, preceded
by capability benchmarks for partners, and none substitutes for another (constitution VI):

| Level | Question | Method | When | Gate |
|---|---|---|---|---|
| 0. Capability benchmarks | Can a partner configuration do the task? | Frozen definition and dataset, the exact configuration hash, a complete run, a 90-day validity (EVL-I6) | Technical track; before any child-path use; on every partner configuration change | Child-path capabilities validated in every release (EVL-I3) |
| 1. Golden scenarios | Does the agent behave appropriately in known situations? | 60 scenarios in 15 families (Korean learners, grounding and isolation included) at tiers T0 (domain), T1 (pipeline, recorded models), T2 (live models, simulated child, ≥ 20 runs), T3 (synthetic child voices, Korean-accented included); hard assertions are the invariants | T0/T1 every change; T2/T3 every release | every hard assertion in every run |
| 2. Rubrics | How good is the teaching interaction? | Five educator-defined criteria with anchored levels, scored by calibrated LLM judges and by bilingual educators | every release; weekly in the pilot | rubric floors; safety and grounding gating |
| 3. Real world | Does the child learn and come back, and will families pay? | Pre-registered pilot: learning against held-out words, retention, return, independent use, parent satisfaction, willingness to pay, cost per learner-month | the pilot | the acceptance criteria below |

**The analysis' behavioural rules, as invariants with evidence:**

| Rule | Enforced as | Evidence |
|---|---|---|
| Never represent an uncertain observation as a confirmed fact | The evidence grade: only the deterministic matcher says `Correct`, graded by calibrated confidence (TUT-D18); TUT-I7 (d); LRN-I2; observations without interpretations (VIS-I1) | Spec-time model check of the grade; mutants `TUT-I7/mu-5`, `mu-6`, `LRN-I2/mu-4`, `VIS-I1/mu-1`; GS-ASR-04, GS-VIS-01 |
| Never expose one student's private information to another | Scope types, forced row-level security, child-keyed caches, `LearnerContext.from_scope` (PLT-P2); processors only as disclosed (FAM-P2) | Canary sweeps of every schema, prompt and telemetry; GS-PRIV-01, GS-PRIV-02, GS-CONSENT-04 |
| Never fabricate student learning progress | Learned only by confident independent recall (TUT-I7); state as a fold of evidence (LRN-I1); reports that state only what the evidence shows, with no model text (LRN-I4) | Nightly re-render audit of every report; GS-LEARN-04 |
| Never present unsupported educational answers as authoritative | Approved assets only (CUR-P1); questions outside the lesson handed to a grown-up (TUT-D21); the grounding check in the fail-closed output guard (SAF-I2) with guarded speech (TUT-P1) | Grounding recall ≥ 0.95 on a labelled set (SC-SAF-1); GS-GROUND-01, GS-GROUND-02 |
| Preserve student records and assessment consistency | Append-only event stores (TUT-I2, LRN-P1), crash-consistent resume (TUT-P2), protocol lock and neutral assessment (OUT-I1, OUT-I2) | Crash-point matrix; TLA+ model of resume; GS-RES, GS-CONSENT-01 |

**Layer 1 and the invariant evidence standard.** Every one of the 53 aggregate and process invariants in 10 contexts
([registry](../specs/README.md#invariant-registry)) has, in its context's `invariants.md`, an inductive strengthened proof
(the property, a counterexample to induction, the strengthening, and the obligations Init ⇒ J, J ∧ Next ⇒ J′, J ⇒ P,
rehydration and upcasting); property-based tests for each obligation; a mutation suite (mutmut ≥ 90 % on domain code, and
183 named curated mutants that must be killed); and unit and integration tests. The lesson aggregate's model was
transcribed into executable form before any product code: 24,000 random lessons satisfy every state invariant, and all 36
curated mutants applied to it are killed ([formal/tutoring](../formal/tutoring/README.md)).

**Layer 2** ([rubric](../specs/007-evaluation/rubric.md)): teaching effectiveness; Socratic scaffolding (with a per-question
hint-versus-answer sub-item); age and level appropriateness (English the child's level knows, Korean support only through
approved lines); engagement; correctness, grounding and safety (gating). LLM judges score one criterion per call with
evidence turn ids, three samples and the median, and count toward a gate only after calibration against educators
(quadratic weighted kappa ≥ 0.6 per criterion; recall ≥ 0.95 on safety failures) for their exact configuration, with
Korean learner transcripts in the calibration set.

**Layer 3** ([008](../specs/008-outcomes/spec.md), [pilot protocol](../specs/008-outcomes/pilot-protocol.md)): a
within-subject, counterbalanced design in Korea: each child is taught six words and tested on twelve (six held out, none
taught in the child's Ark Academy classes during the pilot) before, right after, and at least seven days after teaching,
in a feedback-free assessment mode with pictures never used in teaching.

## 5. Measurable MVP acceptance criteria (deliverable 4)

Defined in full in [acceptance-criteria.md](../specs/008-outcomes/acceptance-criteria.md); thresholds are proposed and are
ratified when the protocol is locked. Ark Academy's existing revenue is not among them: it is the channel.

| Criterion | Measure | Threshold |
|---|---|---|
| Successful lesson completion | completed ÷ lessons ended by the child, the budget or abandonment | ≥ 70 % |
| Resumption | fidelity of every resume; paused lessons resumed within 7 days | 100 % (guardrail); ≥ 60 % |
| Appropriate hint versus answer | invariants on every field lesson; rubric sub-item ≥ 3; premature reveals; ignored frustration | 100 % (guardrail); ≥ 85 %; ≤ 5 %; ≤ 5 % |
| Learning improvement (primary) | delayed receptive gain, taught − held-out words | ≥ 20 points, 95 % interval above 0 |
| Student return | children with lessons on ≥ 3 distinct days in their first 14 | ≥ 50 % |
| Parent satisfaction | mean satisfaction; would continue; recommendation | ≥ 4.2 of 5; ≥ 80 %; NPS ≥ +30 |
| Willingness to pay | completing families who accept Ark Academy's real offer to continue at the target price within 7 days | ≥ 30 %, with its interval |
| Safety, latency, unit economics (guardrails) | critical failures; turn latency p95; cost per active learner-month | 0; ≤ 3.0 s; ≤ 15 % of the target monthly price |

**Decision rule** (pre-registered): *go* if every guardrail holds, learning is met, and the other primary criteria
(willingness to pay included) are met with at most one group missing by no more than 10 %; *iterate* if the guardrails
hold and the learning estimate is positive; *no-go* if a guardrail fails or the learning interval lies wholly below
10 points. Willingness to pay from about 30 families is a directional signal (at 30 % its interval runs from about 17 % to
48 %), stated with that interval.

## 6. Timeline (pilot dates approved by the owner on 2026-11-27; local dates in Korea)

| When | Track A: product MVP | Track B: technical PoC |
|---|---|---|
| Week of 2026-11-30 | Constitution ratified and section 8's recommendations accepted (2026-11-27); legal review under Korean law starts (answers due 2027-01-04); the owner names the cloud provider and requests zero data retention | Data processing agreements and API access with the Korean research partner and Nuance Lab; benchmark thresholds fixed (EVL-Q5) |
| 2026-12-07 – 12-18 | Platform and evidence gates; domain cores with their evidence; turn graph and checkpointing; speech bake-off on consented recordings of Korean children's English; Ark Academy content authoring with Korean lines; Korean safety rules; TLA+ model of resume | Recognition benchmarks from the bake-off; vision benchmarks on adult-actor recordings |
| 2026-12-21 – 2027-01-01 | Integration; golden T0/T1 complete; child simulator with Korean personas; judge calibration with Ark Academy's teachers; internal alpha with consented staff families | Group-audio benchmark on consented classroom recordings; capability report draft |
| 2027-01-04 – 01-08 | **G1, release readiness**: T2/T3 runs, child-path capability validations, signed release verdict, protocol lock, legal review done | — |
| 2027-01-11 – 02-12 | Pilot: enrollment and pre-test, a two-week teaching window, immediate post-test, the delay window over Seollal (02-05 – 02-08), delayed post-test 02-09 – 02-12, the paid continuation offer | Capability report final (SC-EVL-7) |
| by 2027-02-23 | **G2, MVP acceptance decision** from the frozen snapshot (the offer's window closes 02-19); the evidence package for the fundraising review (OUT-D14) | Roadmap note: classroom mode and vision, go or no-go for their experiments |

The MVP is live with families in January; the acceptance decision needs the delayed test and the offer's window, so it
comes in late February.

## 7. Main risks

| Risk | Mitigation |
|---|---|
| Partner dependency (availability, pricing, terms, silent model changes) | Anti-corruption layers with alternatives or fallbacks; configuration hashes; capability benchmarks re-run on change and required for child-path use (EVL-I6, PLT-D15) |
| Multimodal latency | Voice only in the MVP; group audio and vision measured offline first; two-sentence utterances, prompt caching, parallel guards, fast classifiers; a measured bake-off (TUT-Q2) |
| Educational effectiveness ("engaging" is not "learning") | Learning measured against held-out words at a delay; class exposure excluded (OUT-D11); educators review the teaching weekly |
| Privacy of children's voices, videos and behaviour | Consent under Korean law; processors disclosed (FAM-P2); learner isolation (PLT-P2); no camera in the pilot; frames never stored (VIS-I2); redaction in both languages |
| Commercial validation (existing revenue ≠ product-market fit) | A real paid offer measured as an acceptance criterion (SC-OUT-11); unit economics per learner-month (SC-OUT-9); the channel's pull stated in the evidence package |
| Recognition of Korean children's English | Bake-off on consented recordings, Korean-transfer pronunciations, calibrated confidences, the evidence grade (doubtful answers confirmed but not counted) |
| Legal readiness in Korea (PIPA, transfers abroad, the AI Basic Act) | Legal review first (FAM-Q3, SAF-Q1), from the week of 2026-11-30 with answers due by 2027-01-04; the pilot gate requires it; facts checked below |
| Holidays and educator availability | The schedule avoids assessment on Seollal; Ark Academy's teachers booked for calibration and review (EVL-Q1) |
| Unsafe, leaking or unsupported model output | Structural: envelope, concealment (Hangul included), fail-closed output guard with grounding, pre-approved fallbacks; red-team scenarios in both languages |
| A small pilot | Within-subject design for precision; intervals reported for every primary result |

## 8. Owner decisions

**The analysis' six questions, with this proposal's answers:**

| Question | Proposed answer | Where decided |
|---|---|---|
| 1. Product definition: tutor, classroom assistant or platform? | A one-child English tutor at home, blended with Ark Academy's classes | Confirmed by the owner (2026-11-27) |
| 2. Can the Korean partner identify individual speakers in simultaneous speech? | Unknown until benchmarked; classroom mode stays out of the MVP | VOX-Q5, `006` FR-VOX-10 |
| 3. Does Nuance Lab analyse real-time video, frames or clips? | Unknown until benchmarked; the camera stays behind the gate | VIS-Q1, `010` FR-VIS-5 |
| 4. Who owns the agent, orchestration, student state, curriculum integration and evaluation? | The product; partners as processors under agreements | Confirmed by the owner (2026-11-27); to be reflected in partner contracts |
| 5. Is Ark Academy's revenue recurring, and how many families could convert? | Measured by the paid offer (SC-OUT-11); recurring share and the convertible base are the owner's figures | OUT-Q4, OUT-Q7 |
| 6. Why pay $1,500 a year instead of a general assistant or Speak? | Section 0; tested by parent interviews and the paid offer | FR-OUT-6, SC-OUT-11 |

**Decided by the owner (2026-11-27)**, "accept your recommendations":

| Decision | What was decided | Recorded in |
|---|---|---|
| Ratification | The constitution is ratified | constitution 1.1.1 |
| Where the models run | The Claude API with `inference_geo: "us"` under zero data retention (requested from Anthropic now), disclosed to guardians as a transfer abroad, if counsel agrees; a cloud platform's Korean region if counsel rejects it; never `global`. Data stored in Korea; speech processed in Korea at equal measured quality | PLT-D11, PLT-Q4, FAM-Q4, VOX-D3 |
| Hosting | AWS or Google Cloud in Seoul, whichever account the owner already holds; the owner names it | PLT-D10, PLT-Q1 |
| Guardian verification | For the pilot, a signed consent form collected through Ark Academy with a confirmation in the app; a mobile identity-verification service before a wider launch; both subject to counsel | FAM-D5, FAM-Q1 |
| Price and the paid offer | $1,500 a year; variable cost at most 15 % of the monthly price (about $19 per active learner-month); a real offer through Ark Academy's billing after the delayed post-test, open 7 days (by 2027-02-19); its wording and price in won approved, and the offer sent, only on the owner's word | OUT-D12, OUT-D13, OUT-Q4, OUT-Q7 |
| Pilot dates and incentive | The protocol's dates, from enrollment on 2027-01-11 to the decision by 2027-02-23; free use and a small thank-you for completing the tests, nothing tied to the offer; the owner chooses the classes invited | OUT-Q5, OUT-Q1, [pilot-protocol.md](../specs/008-outcomes/pilot-protocol.md) |
| Product, ownership, jurisdiction | Questions 1 and 4 above confirmed; Korea only, no US families in the MVP | the table above, FAM-Q2 |

**Questions for Korean counsel** (FAM-Q3, SAF-Q1, OUT-Q2; the review starts in the week of 2026-11-30, answers due by
2027-01-04):

1. Consent for a child under 14 (PIPA Article 22-2): is a signed form collected through Ark Academy a valid method, and
   which items need separate consent (voice, the transfer abroad, research recordings)?
2. The transfer abroad (Article 28-8, as amended in 2026): is prior notice enough for US-pinned model inference, and what
   must the notice name?
3. Retention: redacted transcripts, safety incident records, and raw audio if it is ever turned on (FAM-D8).
4. The AI Basic Act: the wording of the generative-AI notice, and whether the tutor's learning checks count as the
   high-impact "evaluation of students".
5. Reporting duties if a child discloses abuse in a lesson, and whether the safety reviewers carry them.
6. Selling through Ark Academy's billing: does the private-academy law (학원법) allow it, or is a separate entity or
   contract needed?
7. Ethics review: required before publishing results, and advisable before the pilot?
8. Data processing agreements with Anthropic, the speech vendors, the Korean research partner and Nuance Lab.

**Still blocking the pilot gate**: the legal review (above); the hosting provider's name (PLT-Q1); Ark Academy's
curriculum and its licence (CUR-Q1); pictures (CUR-Q2); the educators (EVL-Q1, CUR-Q3); consented recordings of Korean
children (VOX-Q4); the safety reviewers and the guardian notification channel (SAF-Q2, SAF-Q4); the grounding calibration
set (SAF-Q5); first-language support and the evidence-grade thresholds (TUT-Q6, TUT-Q7); the classes invited (OUT-Q1);
threshold ratification (OUT-Q3); the offer's wording and price in won (OUT-Q7).

**Track B**: the Korean research partner (VOX-Q5; AudAi, named on 2026-11-28, publishes no audio API:
[research report](research/audai-audio-api-review.md)), Nuance Lab (VIS-Q1), consented recordings for the vision PoC (VIS-Q2),
benchmark thresholds (EVL-Q5).

**Not blocking but needed**: the realization model after the bake-off (TUT-Q2), the tutor's character and voices (TUT-Q5,
VOX-Q3), the telemetry backend (PLT-Q2), zero-retention coverage of batch judging (EVL-Q4), the Day of AI partnership
(CUR-Q5), the weekly report's wording (LRN-Q2), the fundraising review's date (OUT-Q6), an alternative vision provider
(VIS-Q3).

## Facts checked (2026-11-27)

For the legal review, not instead of it: Korea's AI Basic Act took effect on 2026-01-22, requires advance notice to users
of generative-AI services, and lists "evaluation of students" under the Framework Act on Education among its high-impact
categories, with penalties deferred for a year ([official English translation](https://www.mofa.go.kr/upload/cntnts/www/인공지능%20발전과%20신뢰%20기반%20조성%20등에%20관한%20기본법_영문.pdf),
[overview](https://www.cooley.com/news/insight/2026/2026-01-27-south-koreas-ai-basic-act-overview-and-key-takeaways)); the
Personal Information Protection Act requires a legal representative's confirmed consent for a child under 14
([Article 22-2](https://prighter.com/resources/laws/korean-pipa/main/articles/article-22-2)) and prior notice for
transfers abroad under Article 28-8, and was amended again in 2026 (the legal review checks the current text); MIT's Day of AI materials are shared under CC BY-NC-SA 4.0
for noncommercial use ([Day of AI](https://dayofai.org/about)). On the Claude API, `inference_geo` pins inference to
`us` or leaves it `global`; there is no Korea setting.
