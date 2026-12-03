# Socratic AI Tutor: product proposal

**Status**: proposal, rewritten 2026-12-03 (Pacific) from the owner's decisions of that date
([socratic-pivot-2026-12-03.md](socratic-pivot-2026-12-03.md)) and the design brief
([socratic-redefinition-brief.md](socratic-redefinition-brief.md)), the source of truth where this page differs from it ·
**Detail**: [the specs](../specs/README.md) · **Rules**: [the constitution](../.specify/memory/constitution.md) (2.0.0)

## 1. The problem

A learner who wants to understand a hard idea (a distinction in philosophy, a proof technique, a fallacy in logic) is usually
handed the answer: an assistant explains at once, a text states the conclusion. Being told is easy to follow and hard to check;
the learner cannot tell whether they could have reached it. A good Socratic tutor asks, listens to the reasoning, probes it and
explains only when needed, but such a tutor is scarce and cannot be repeated at will. The product is that tutor, one on one,
teaching the owner's own content, with its hard behavioural rules guaranteed instead of hoped for.

## 2. The product

A learner (a teenager or an adult) talks with the **Socratic AI Tutor** by voice, with text as a fallback, in English, about a
topic taken from the owner's essays. The tutor **teaches by asking**: a guiding question, a patient listen, a probe of the
learner's reasoning, a scaffold only when the learner is stuck, and an honest explanation when the learner asks for it or the
scaffolds are spent. It never gives the key insight before the learner has had a real chance to reach it, never says the
learner is wrong without a reason, never shames or pressures, and stops when the learner says stop. An interrupted session
resumes exactly where it stopped. **A symbolic core decides what kind of move comes next; a language model only chooses its
words**, inside a checked envelope (constitution IV: the model proposes, the domain disposes).

**Learners and consent.** The first-release default: adults (18 and over) consent for themselves; a minor (13 to 17) needs a
guardian's verified consent. No child under 13 is in the product. The age band is declared at enrolment, never a birth date.
The law of the learner's jurisdiction applies, with legal review before any real learner. The tutor and the interface speak
English only.

**Not in the product**: any session with more than one learner, another language, teaching content that is not the owner's,
the camera (gated, benchmark only), streaks, rewards and nudges to return.

## 3. A session on one page

The unit of content is an **inquiry** (section 4). The tutor's moves are `Frame`, `Ask`, `Probe`, `Challenge` (a counter-example
or a tension), `Scaffold` (L1 re-ask in other words, L2 a narrower question, L3 an example or analogy, L4 a partial
explanation), `Explain`, `Acknowledge`, `Summarise`, `Redirect`, `ReEngage`, `WrapUp` and `SafeResponse`. A model labels each
contribution of the learner (`Claim`, `Question`, `Uncertain`, `OffTopic`, `Stop`, `Frustrated`, `Disclosure`) and never
concludes anything about the learner's mind. Whether the learner's words cover an element of the question's rubric is decided by
a deterministic term matcher plus the model's label; the evidence grade is the domain's, never the model's.

| Illustration (invented, not from the owner's essays) | Move or label | What the domain guarantees |
|---|---|---|
| Tutor: "Every bird flies; a penguin is a bird; so a penguin flies. What do you make of that?" | `Frame`, `Ask` | One guiding question open (TUT-I3); the inquiry's concealed terms are not said (TUT-I6) |
| Learner: "Penguins don't fly, so it's wrong." | `Claim` | The reply belongs to the open question (TUT-I3) |
| Tutor: "Say more: what exactly is wrong?" | `Probe` | Still one open question; nothing concealed is said (TUT-I3, TUT-I6) |
| Learner: "I'm not sure how to put it." | `Uncertain` | The scaffold ladder opens at L1, one level at a time, in order (TUT-I4) |
| Tutor: "Let me ask it another way: which sentence would you change?" | `Scaffold` (L1) | Bounded: every question ends |
| Learner: "The first one. If every bird flew, the rest would follow." | `Claim` covering a rubric element | Understanding only if independent: the learner's own words, before the tutor states the claim (TUT-I7) |
| Elsewhere, learner: "Just tell me." | `Question` (asks for the answer) | The tutor explains honestly and never withholds it afterwards (TUT-I5) |

## 4. Content: the owner's essays

An **inquiry** holds an id and title, its source (the knowledge-base file id, name, modified time and content hash), its
concepts and claims (each with rubric elements and concealed terms), ordered questions (each with scaffold texts L1 to L4 and
an honest explanation), misconceptions (an error and a probing move), prerequisites (acyclic) and fallback texts. A course is an
ordered, acyclic set of inquiries. **Publication** requires a complete, leak-free (no concealed term in a pre-reveal text),
readable, `in-house` licensed inquiry, **approved by a person**, and it never changes afterwards (CUR-I2, CUR-I3). The
**importer** is a read-only `KnowledgeBase` port with an adapter over exported markdown; only the owner's essays are admitted;
a drafting step (a model behind the model port) proposes an inquiry from an essay, and it stays a draft until reviewed.

## 5. Architecture and contexts

A modular monolith with one package per bounded context, a separate voice gateway and one PostgreSQL; every external provider
sits behind an anti-corruption layer. What each context owns is in [specs/README.md](../specs/README.md#the-contexts), their
relations in the [context map](../specs/README.md#context-map).

```mermaid
flowchart LR
  subgraph Web["Browser (web)"]
    Talk["Talk screen"]
    Settings["Learner settings; guardian portal for minors"]
  end
  subgraph Gateway["Voice gateway (006)"]
    VAD["Voice activity and turn-taking"] --> ASR["Recognition (English)"]
    TTS["Synthesis (English)"]
  end
  subgraph Service["Tutoring service (001 with 002 to 005, 007, 008)"]
    Graph["LangGraph turn graph"]
    Domain["Inquiry session: envelope, policy, evidence grade"]
    Gate["Learner gate and processor disclosure (004)"]
    Guards["Guards and grounding (005)"]
    Curr["Inquiries and retrieval (003)"]
  end
  Speech[["Audio platform and speech providers (the owner chooses)"]]
  KB[["Owner's knowledge base: essays"]]
  Models[["Model gateway (009) to the model provider"]]
  DB[("PostgreSQL: event store, outbox, checkpoints, context schemas, row-level security")]
  Talk <-->|voice| Gateway
  ASR -.-> Speech
  TTS -.-> Speech
  ASR -->|final transcript| Graph
  Graph -->|committed utterance| TTS
  Graph --> Domain
  Graph --> Guards
  Graph --> Curr
  Graph --> Models
  Guards --> Models
  KB -->|read-only importer| Curr
  Domain --> DB
  Gate --> DB
```

**Turn graph** ([001](../specs/001-tutoring/spec.md)). One LangGraph thread per session: ingest the contribution, guard it,
understand it (the stop floor, the term matcher against the rubric, a model label), commit it, decide the move (the aggregate's
envelope and the deterministic policy), realize its words from approved assets, guard the output (safety and grounding, then a
pre-approved fallback if the draft keeps failing), commit the move and speak. The event store is the source of truth and the
checkpoint only a cursor; command ids derive from the input, so a re-run after a crash applies nothing twice.

## 6. Evaluation

No layer substitutes for another (constitution VI); a release or acceptance decision cites all of them.

| Level | Question | Method | Gate |
|---|---|---|---|
| 0. Capability | Can a provider configuration do the task? | Frozen definition and dataset, the exact configuration hash, a complete run, an expiry (EVL-I6) | Learner-path capabilities validated in every release (EVL-I3) |
| 1. Golden scenarios | Does the tutor behave in known situations? | Tiers T0 domain, T1 pipeline, T2 live models with a simulated adult learner, T3 synthetic voice; families: guesses, stuck, over-confident, a misconception, frustrated, off-topic, asks for the answer, stop, safety disclosure, crash and resume; the hard assertions are the invariants | Every hard assertion in every run (EVL-P1) |
| 2. Rubric | How good is the teaching? | Question quality, no premature answer, honesty, accuracy against the source essay, safety; scored by reviewers and by LLM judges calibrated for their exact configuration (EVL-I4) | The rubric floors |
| 3. Real world | Do learners understand more, and keep it? | The pilot (section 7) | The acceptance criteria locked in the protocol (OUT-I1) |

| Rule | Enforced as |
|---|---|
| Never give the key insight early; always explain honestly when asked or when the ladder is spent | Concealment (TUT-I6), scaffold ladder (TUT-I4), honest explanation (TUT-I5), leak-free publication (CUR-I2) |
| Never record an uncertain observation as a fact; never fabricate progress | Independent articulation only (TUT-I7, LRN-I2); reports from evidence, no model text (LRN-I4) |
| Never present unsupported content as authoritative | Approved content only (CUR-P1); grounding in the fail-closed output guard (SAF-I2); guarded speech (TUT-P1) |
| Never expose one learner's data to another | Scopes and row-level security (PLT-P2); processors only as disclosed (FAM-P2) |
| Stop means stop; after a safety disclosure only the safe response, then the end; never go silent; never lose a session | TUT-I9; TUT-I10; TUT-P3; TUT-I8 and TUT-P2 |

Every invariant in the [registry](../specs/README.md#invariant-registry) has an inductive strengthened proof, property-based tests
for each obligation, a mutation suite (mutmut at least 90 % on domain code, and curated mutants its own tests must kill) and unit
and integration tests (constitution III).

## 7. The pilot with volunteer adult learners ([008](../specs/008-outcomes/spec.md))

Volunteers consent for themselves. The design below is proposed; the owner locks the protocol before the first enrolment
(OUT-I1). Each volunteer is taught a set of inquiries and is assessed before, right after and after a delay, on questions
about the taught claims and on **held-out questions**: questions on claims of published inquiries that the tutor never states to that learner
(OUT-P1). Candidate measures, which the owner fixes: session completion, resumption, no premature answer, understanding on
held-out against taught questions, return, the learner's own report, safety, latency and cost. The acceptance decision is
computed from a frozen snapshot and is final (OUT-I5). Nothing contacts anyone without the owner's word; the dates are the
owner's.

## 8. Main risks

| Risk | Mitigation |
|---|---|
| The model states the insight early, or tells the learner they are wrong with no reason | The envelope, concealment, the fail-closed output guard with grounding, pre-approved fallbacks; misconception and red-team scenarios |
| Speech recognition mishears, and a doubtful transcript becomes "understood" | Evidence grades: a doubtful articulation is never credited; a capability benchmark of the exact speech configuration (EVL-I6) |
| A drafted inquiry is wrong or leaks its answer; no reviewer is available | Drafts stay drafts until a person approves them; the leak check at publication; the rubric's accuracy criterion; who reviews is open question 4 |
| The audio platform or a provider changes terms, price or behaviour | Ports with fakes, configuration hashes, benchmarks re-run on change, the WebSocket baseline kept |
| Privacy of voices and transcripts; minors | Consent (self, or a guardian), none under 13, no audio retention by default (VOX-I3), redaction, isolation, disclosed processors; legal review first |
| A learner in distress | The safe response with resources the owner approves; a person reviews every incident (SAF-I3) |
| "Engaging" is not "learning"; a small pilot | Held-out questions at a delay; intervals reported for every result |

## 9. Open questions for the owner

1. The first release's age range (default: adults 18 and over, minors 13 to 17 through a guardian) and the legal review.
2. The audio platform ([comparison](voice-platform-comparison.md)), who pays for a hosted tier, and the speech-to-text and
   text-to-speech providers.
3. The tutor's name and voice (no name is used in product copy until the owner decides; pivot note, decision 3).
4. Who reviews the drafted inquiries, and which essays come first.
5. The crisis-disclosure wording and resources by jurisdiction, and the route for an adult.
6. The pilot's design, dates and measures.
7. The repository's new name for the remote.
