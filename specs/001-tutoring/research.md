# Research: Tutoring

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Last amended**: 2026-12-03 (TUT-2026-12-03 c: R2 and R3 restated for LangGraph, TUT-D39; TUT-2026-12-03 b: rewritten for the Socratic inquiry session; R5, R7 and R10 replaced or withdrawn, R12 and R13 added; before: TUT-2026-11-27 c)

Each entry: the question, the decision, the alternatives and why they lost. Decisions are cited by label in spec.md and plan.md.

## R1. Cascaded pipeline or speech-to-speech model? → cascaded (TUT-D1)

A speech-to-speech model has lower latency and more natural prosody, but its audio is generated before any text guard can see it, its turns are opaque to the event store, and resumption needs its internal
state. For a tutor the deciding requirement is TUT-P1: every utterance passes a guard as text before synthesis. A cascade (recognition → text → model → guard → synthesis) satisfies it, produces transcripts for
resume and evaluation, and lets each stage be swapped behind a port. Its latency cost is held by short utterances, a fast classifier path and streaming synthesis (plan, latency budget). Revisit when a speech
model offers a text-level guard hook before playback.

## R2. Orchestration: a framework, a hand-written loop, or a workflow engine? → LangGraph with its PostgreSQL checkpointer (TUT-D12 restored, TUT-D39)

The turn is a small graph with a wait (for the learner), retries (realization attempts), and a need to survive crashes at any node. LangGraph provides PostgreSQL checkpointing, `interrupt()` and resume,
re-execution of the node running at a crash, and time travel (a fork of a checkpoint thread, for counterfactual scenarios). On 2026-11-30 the build wrote the nodes, the deterministic ids and a JSON checkpoint itself
(a hundred lines once the ids derive from the input, TUT-D3) because Dependency Rule 4 excludes copyleft licences and the checkpointer was thought to be LGPL. The precise fact, which the owner's decision of 2026-12-03 names, is that
the LGPL-3.0 component is the checkpointer's dependency `psycopg` (the PostgreSQL driver the checkpointer needs, beside the `asyncpg` the repository otherwise uses); the licence of every shipped package is checked by the gate (T160).

**The owner chose the library on 2026-12-03** ("I want LangGraph"; TUT-Q9 answered), accepting the LGPL-3.0 `psycopg` for a server-side service that is not distributed; any distribution of the software needs legal review first. What it
costs: a library that versions its checkpoint tables and serialization (the build pins one version, TUT-Q19), a second PostgreSQL driver, and one named exception to Dependency Rule 4. What it gives: a maintained checkpointer, `interrupt()`,
node re-execution and time travel, without a hundred lines of our own to keep right. **The semantics of the framework-free runner are the graph's contract** ([contracts/turn-graph.md](./contracts/turn-graph.md): a checkpoint after every node
carrying the attempt counter, fencing by epoch, held utterances, the silence timer, the attempt loop, commit before speak), the nodes are the application's steps over the pure domain and the existing ports, and no framework enters the
domain (constitution IV): LangGraph is imported only by the application's graph modules and `psycopg` only by the checkpointer adapter. Rejected: a checkpointer of our own over `asyncpg` (a second implementation of the library's
schema and serialization to maintain); a workflow engine such as Temporal (a cluster to operate for one graph, constitution IX); keeping the framework-free runner (it was the owner's to keep, and the owner chose the library).

## R3. What is the source of truth when a session resumes? → the event store; the checkpoint is a resume accelerator (TUT-D2, TUT-D3, TUT-D39)

Two candidates: the checkpoint (state saved after every node) and a domain event store. Using the checkpoint as the truth puts domain state inside the checkpointer's tables (which the library versions and serializes in its own way),
makes cross-context publication (outbox) a dual write, and ties the proofs to the library's internals. Using the event store as the truth leaves two windows. **One**: a node commits to the store and crashes before its checkpoint is written,
so after restart the node runs again. That window is closed by making every command idempotent with an id derived from its causing input (TUT-D3) and by deciding on state rehydrated inside the commit transaction. **The other**, which a
library-kept checkpoint makes plain: the checkpoint may be lost, behind the store or rewound (a deleted thread, a restored database, a fork made on the wrong thread). The graph validates a checkpoint against the store at every entry and discards
one that does not fit, resuming from `next(rehydrate(store))` (TUT-P2 S-P2.4); the ids it derives are the same, because they come from the redelivered input and the last command of the log (S-P2.6). What a lost checkpoint costs is only the
attempt count of the response being realized, which restarts (TUT-P3 (b), per checkpoint life). The CTIs of TUT-P2 show the designs that fail: counter-based ids, decisions on a cached snapshot, and a checkpoint trusted over the log. Durability
`sync` narrows the first window but cannot close it, so the proof does not depend on it.

## R4. Transport → see `006-voice` (VOX-D1)

WebSocket audio for the MVP; WebRTC, or the open-source audio platform the owner chooses (`docs/voice-platform-comparison.md`), only behind the voice ports.

## R5. Recognizing adult speech → record the band, give the benefit of the doubt in the conversation only (TUT-D7)

Recognition of adult speech is far more accurate than of young children's, but not perfect: accents, technical and philosophical vocabulary, noise, and the hesitations and self-corrections of someone thinking
aloud all cause errors, and the errors cluster on the short phrases an inquiry's rubric looks for. Mitigations, in order: phrase biasing toward the question's rubric terms (`006-voice`); a recognizer confidence
that the domain receives as a band, `High` or `Low`, never as a number it interprets; and the rule that decides what an uncertain transcript may do. A covering contribution heard with a low band, or hedged by
the learner, is acknowledged (the cost of a false acknowledgement is small and the learner is told what the tutor understood) but graded `Doubtful` and recorded `Unverified`, never counted; a low-confidence
transcript in which the term matcher finds nothing is asked again ("I didn't catch that"), never answered as a wrong claim, because being told "wrong" after a right answer harms motivation more than an extra
re-ask. The speech comparison (`006-voice` VOX-D10) measures target-term accuracy on adult English with technical vocabulary and sets the threshold (TUT-Q7).

## R6. Which model writes the words, and how fast? → `claude-opus-5-5` at low effort, measured (TUT-D15, TUT-Q2)

The constitution's default model is `claude-opus-5-5`. A tutor turn is a short spoken utterance, so the realization runs at effort `low` with a structured output and a prompt-cached session prefix (persona, rules
and the plan's approved assets are stable for a session, so most of the input is a cache read). Thinking cannot be disabled on that model, and sampling parameters are not available on current models, which matters
for evaluation (judges are repeated, not set to temperature 0: `007-evaluation`). Classifiers in the latency path (labelling a contribution, the guards) use `claude-haiku-5-5` with thinking disabled. The bake-off
measures time to first token and rubric scores for Opus at low effort, with and without fast mode, against the latency budget; changing the realization model is the owner's decision on those numbers.

## R7. Pedagogy → Socratic, scaffolded, evidence only from the learner's own words (TUT-D6, TUT-D8, TUT-D34, TUT-D35)

- *Expectation and misconception tutoring.* Dialogue tutors in the AutoTutor tradition (Graesser and colleagues, 2004) keep, for each question, the elements the answer should contain and the errors learners
  commonly make, and answer a contribution by what it covers, with moves of increasing support (a pump, a hint, a prompt, an assertion). The rubric elements, the misconceptions, the follow-ups, the scaffold ladder
  and the explanation of this context have that structure; the difference is that a deterministic domain decides the move and a model only chooses the words (R9).
- *Scaffolding* (Wood, Bruner and Ross, 1976): support that is withdrawn as the learner succeeds. The ladder gives the least help first (re-ask in other words, a narrower question), then an example or analogy,
  then a partial explanation, and the explanation is the full model.
- *Self-explanation* (Chi and colleagues, 1994): learners who put an idea in their own words understand it better than those who read it. Hence the credit goes to the learner's own articulation before the tutor has
  stated the claim, and to nothing the tutor said for them (TUT-I7).
- *Retrieval practice and spacing* (Karpicke and Roediger, 2008; Cepeda and colleagues, 2006): recalling an idea later, and on separate days, strengthens retention more than re-exposure. Hence the review questions
  asked cold, and `002-learner-progress`'s rule that "understood" needs independent articulation in two sessions on two different days (LRN-I2).
- *Expected effect*: reviews of tutoring report large gains for human tutoring and for step-based tutoring systems over no tutoring (VanLehn, 2011, about 0.79 and 0.76 standard deviations). That is the case for
  trying a Socratic tutor, not a claim about this one: `008-outcomes` measures learning gains against held-out questions that the tutor never states.

## R8. Vision → not in the MVP core; behind a gate (`010-vision`, `008-outcomes` OUT-D6)

A camera adds privacy exposure (images of the learner and their room), latency and consent scope, and its plausible value for a conversation about abstract ideas is unclear. The MVP is voice-only, and
`008-outcomes` defines the experiment and the thresholds that would admit camera input. The owner's strategy (2026-11-27) names a vision partner (Nuance Lab) for visual context such as body language. Body language
is ambiguous: looking away does not mean confusion. So a visual signal is an *observation* with a confidence, never an *interpretation* recorded as fact; at most it prompts the tutor to ask (TUT-D22).
`010-vision` holds the partner's anti-corruption layer, the observation language without mental-state labels (VIS-I1), and the capability benchmark that must pass before any use (`007-evaluation` EVL-I6).

## R9. Why not let the model decide when to scaffold or explain? → because then it could only be evaluated, never guaranteed (TUT-D4)

An agentic tutor (the model chooses its next action from tools such as scaffold and explain) is simpler to write and more flexible. But "never explain before the ladder is spent unless the learner asks or is
frustrated" would then be a tendency measured by golden scenarios, not a property of the code. With the envelope in the domain, the model decides only the wording, and the hard invariants are proved once and
tested by property and mutation suites. Flexibility lives inside the envelope: the policy can grow (and later be learned) without touching the guarantees.

## R10. Korean children learning English (EFL) → withdrawn 2026-12-03 b (TUT-D19)

The research behind first-language support, Korean-transfer pronunciations, Hangul leak forms and a bilingual stop floor served the five-year-old Korean learners of the withdrawn design. The product is now an
English tutor for older learners (`docs/socratic-pivot-2026-12-03.md`, decision 4), so none of it is carried forward; the text is in the repository history (commit `71239ce`). The label stays so that the
withdrawn decision TUT-D19 still points at something.

## R11. Evidence under uncertainty → observations carry their confidence; facts need evidence (TUT-D7, TUT-D18, constitution X)

A recognizer's transcript, a classifier's label and a camera's cue are observations, each with a confidence. Pedagogical *actions* may act on uncertain observations when acting wrongly is cheap (acknowledging a
probably-right answer, a follow-up question, asking "are you still there?"). *Records* (what a learner is credited with, understanding, reports, outcome metrics) are claims of fact, and a claim needs evidence that
is good enough. Hence the split: the learner gets the benefit of the doubt in the conversation, while the record keeps the grade and counts only confident, independent articulation. The cost is that some genuine
understanding is counted later, after a confident articulation in a later session or review; that delay is the price of a report that never claims progress the evidence does not show (`002-learner-progress`
LRN-I4).

## R12. How a deterministic matcher reads free speech, and where it fails (TUT-D18, TUT-D32, SC-TUT-8)

The rubric asks what a contribution contains; the cheapest reading that a guarantee can rest on is lexical: a form of a term (a word or a phrase, with the inflections and aliases its author lists) occurs as
whole words, outside an allow-pattern. It is pure and deterministic, so the evidence grade is a function of the recorded words and can be recomputed from the log. Its failure is the paraphrase: a learner who
says the right thing in words the author did not list is read as `Partial` or `Misses`. The design makes that failure cheap and visible: a `Partial` reading earns a follow-up, never a "wrong"; a claim that covers
nothing earns a first scaffold that asks the question again in other words, which is a second chance to be matched; the matcher's recall is measured per inquiry on labelled articulations (SC-TUT-8) and a
missing form is fixed in the inquiry by its reviewer (`003`). The alternative, a model that judges whether the answer is right, would be more forgiving and impossible to prove: its opinion would become the
record (constitution X). The classifier therefore labels the *kind* of contribution and never its correctness (TUT-D18).

## R13. Where "independent" ends (TUT-D35, TUT-Q14)

The brief credits an articulation "before the tutor states the claim". The concealment guard is lexical (R12) and cannot see an example or analogy that conveys the claim without its terms, so the line for credit
cannot be "the tutor did not say the words": it is structural, by the kind of move. L1 (re-ask in other words) and L2 (a narrower question) ask and tell nothing; L3 (an example or analogy) and L4 (a partial
explanation) model or state part of the claim; the explanation states all of it. The proposal is therefore that an articulation after L1 or L2 is independent and one after L3, L4 or the explanation is not.
A narrower question can lead the learner a long way, so a stricter line (independent only after L1, or only with no scaffold at all, as the withdrawn design required for a word) is a defensible alternative;
which line is right is a question about what `002` should count, and it is the owner's with the educators (TUT-Q14).

## Accepted limitations

- The term matcher misses a correct paraphrase that no listed form covers (R12). The cost is a follow-up, never a "wrong"; the rate is measured (SC-TUT-8) and the forms are fixed in the inquiry.
- A contribution that lists the rubric's terms without meaning them (keyword stuffing), or that states them with the opposite polarity ("the conclusion does *not* follow from the premises"), is read as covering when
  the classifier labels it a `Claim` and the matcher finds the forms: a lexical matcher sees neither. The defences are the accepted forms (an author writes phrases that carry the polarity and a misconception
  trigger for the common negation), the grade (`Confident` also needs a high band), the label's measured accuracy (`007`), and the later review question asked cold, which `002`'s rule of two sessions on two days
  makes decisive. A single credited articulation is therefore evidence, not proof, of understanding.
- Concealment is lexical: a paraphrase, an analogy or an example that conveys a claim without its terms is not a leak by design. The credit line (R13) is structural so that the evidence does not depend on it,
  and the output guard's grounding check and the rubric's honesty criterion look at the rest.
- A hedged or not confidently heard articulation is acknowledged and not counted, so the credited set can lag behind what the learner understands when recognition is poor; the share of `Unverified` articulations
  is reported (SC-TUT-7) and tracked as a recognition problem, not hidden.
- Invariants hold relative to the recorded label and band; the classifier's and the recognizer's accuracy are measured by `007-evaluation` (labelled transcripts, the speech comparison), not proved.
- After an explanation the reply to the check-in is acknowledged and the session goes on, whatever the reply says (TUT-Q15): a learner who is still confused meets the next question, and the explanation is not
  repeated.
