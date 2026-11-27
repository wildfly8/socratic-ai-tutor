# Research: Tutoring

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Last amended**: 2026-11-27 (TUT-2026-11-27 c)

Each entry: the question, the decision, the alternatives and why they lost. Decisions are cited by label in spec.md and
plan.md.

## R1. Cascaded pipeline or speech-to-speech model? → cascaded (TUT-D1)

A speech-to-speech model has lower latency and more natural prosody, but its audio is generated before any text guard
can see it, its turns are opaque to the event store, and resumption needs its internal state. For children the deciding
requirement is TUT-P1: every utterance passes a guard as text before synthesis. A cascade (recognition → text → model →
guard → synthesis) satisfies it, produces transcripts for resume and evaluation, and lets each stage be swapped behind a
port. Its latency cost is held by short utterances, a fast classifier path and streaming synthesis (plan, latency
budget). Revisit when a speech model offers a text-level guard hook before playback.

## R2. Orchestration: LangGraph, a hand-written loop, or a workflow engine? → LangGraph in the application layer (TUT-D12)

The turn is a small graph with an interrupt (waiting for the child), retries (realization attempts), and a need to
survive crashes at any node. LangGraph provides PostgreSQL checkpointing, `interrupt()` and resume, re-execution of the
node running at a crash, and time travel: forking a thread from any checkpoint. Time travel is also an evaluation tool:
`007-evaluation` forks a recorded lesson at a checkpoint and injects a different child answer (counterfactual golden
scenarios). A hand-written loop would re-implement checkpointing; a workflow engine (Temporal) brings a cluster to operate
for one graph (constitution IX). LangGraph stays out of the domain (constitution IV), so replacing it later touches only
`application/` and `adapters/`.

## R3. What is the source of truth when a lesson resumes? → the event store; the checkpoint is a cursor (TUT-D2, TUT-D3)

Two candidates: the LangGraph checkpoint (state saved after every node) and a domain event store. Using the checkpoint as
the truth puts domain state inside a framework's tables, makes cross-context publication (outbox) a dual write, and ties
the proofs to LangGraph's internals. Using the event store as the truth leaves one window: a node commits to the store and
crashes before its checkpoint is written, so after restart the node runs again. That window is closed by making every
command idempotent with an id derived from its causing input (TUT-D3) and by deciding on state rehydrated inside the
commit transaction. The CTIs of TUT-P2 show the two designs that fail: counter-based ids and decisions on a cached
snapshot. Durability `sync` narrows the window but cannot close it, so the proof does not depend on it.

## R4. Transport → see `006-voice` (VOX-D1)

WebSocket audio for the MVP; WebRTC only if measured jitter or latency requires it.

## R5. Recognizing five-year-olds' speech → bias, tolerate, give the benefit of the doubt (TUT-D7)

Speech recognition is markedly less accurate on young children than on adults, and errors cluster on the short, single
word answers a vocabulary lesson depends on. Mitigations, in order: phrase or keyterm biasing toward the target word and
its distractors (`006-voice`); a deterministic matcher over the item's variants and a child-tolerant phonetic distance
(common substitutions such as /r/ → /w/: "bwave" for "brave"); for a low-confidence transcript, "Correct" within a wider
tolerance and "re-ask" otherwise, never "wrong". The speech bake-off (`006-voice` VOX-Q1) measures target-word accuracy on
consented recordings of four-to-six-year-olds and on a licensed children's speech corpus. The cost of a false "Correct"
(a word not yet learned is confirmed) is lower than that of a false "wrong" (a child is discouraged after a right answer),
and the later independent check (TUT-D8) catches the former. Amended (TUT-2026-11-27 c): the benefit of the doubt applies
to the conversation, not to the record. A near match on a doubtful transcript is confirmed, but graded `Doubtful` and
never counted as learned (R11). For the Korean pilot the recognizer and the matcher must also handle Korean-accented
English (R10), so the bake-off's test set is Korean four-to-six-year-olds speaking English (`006-voice` VOX-D10).

## R6. Which model writes the words, and how fast? → `claude-opus-5-5` at low effort, measured (TUT-D15, TUT-Q2)

The constitution's default model is `claude-opus-5-5`. A tutor turn is two short sentences, so the realization runs at
effort `low` with a structured output and a prompt-cached session prefix (persona, rules and the frozen plan's assets are
stable for a session, so most of the input is a cache read). Thinking cannot be disabled on that model, and sampling
parameters are not available on current models, which matters for evaluation (judges are repeated, not set to
temperature 0: `007-evaluation`). Classifiers in the latency path (understanding, guards) use `claude-haiku-5-5` with
thinking disabled. The bake-off measures time to first token and rubric scores for Opus at low effort, with and without
fast mode, against the latency budget; changing the realization model is the owner's decision on those numbers.

## R7. Pedagogy → dialogic, scaffolded, retrieval-checked (TUT-D6, TUT-D8, TUT-D9)

- *Scaffolding* (Wood, Bruner and Ross, 1976): support that is withdrawn as the learner succeeds. The hint ladder gives
  the least help first (story cue, then meaning cue, then first sound), and the reveal is the full model.
- *Dialogic reading* (Whitehurst et al., 1988): the adult prompts, evaluates, expands and asks the child to repeat (the
  PEER sequence). The lesson's steps follow it: elicit (prompt), confirm or hint (evaluate), use question (expand), echo
  (repeat).
- *Robust vocabulary instruction* (Beck, McKeown and Kucan, *Bringing Words to Life*): child-friendly explanations, words
  met in context, many encounters, and "Tier Two" words (useful, general words such as *brave*, *gentle*, *curious*) as the
  target set. `003-curriculum` selects the MVP words this way.
- *Retrieval practice and spacing* (Karpicke and Roediger, 2008; Cepeda et al., 2006): recalling a word later, and on
  separate days, strengthens retention more than re-exposure. Hence the end-of-lesson checks, the rule that only an
  independent check counts as learned (TUT-D8), and `002-learner-progress`'s spaced review and two-day mastery rule.
- *Expected effect*: vocabulary interventions for young children show substantial average effects (Marulis and Neuman,
  2010, a meta-analysis), which is why `008-outcomes` can test learning against held-out words in a short pilot.

## R8. Vision → not in the MVP core; behind a gate (`010-vision`, `008-outcomes` OUT-D6)

A camera adds privacy exposure for children (images of the child and the home), latency, and consent scope. Its plausible
value for vocabulary is narrow (concrete nouns: "show me something red"). The MVP is voice-only, with at most a curated
picture shown, and `008-outcomes` defines the experiment and the thresholds that would admit camera input. The owner's
strategy (2026-11-27) names a vision partner (Nuance Lab) for visual context such as body language. Body language is
ambiguous: looking away does not mean confusion. So a visual signal is an *observation* with a confidence, never an
*interpretation* recorded as fact; at most it prompts the tutor to ask (TUT-D22). `010-vision` holds the partner's
anti-corruption layer, the observation language without mental-state labels (VIS-I1), and the capability benchmark that
must pass before any use (`007-evaluation` EVL-I6).

## R9. Why not let the model decide when to hint or reveal? → because then it could only be evaluated, never guaranteed (TUT-D4)

An agentic tutor (the model chooses its next action from tools such as hint and reveal) is simpler to write and more
flexible. But "never reveal before the ladder is spent unless the child is frustrated" would then be a tendency measured
by golden scenarios, not a property of the code. With the envelope in the domain, the model decides only the wording, and
the hard invariants are proved once and tested by property and mutation suites. Flexibility lives inside the envelope:
the policy can grow (and later be learned) without touching the guarantees.

## R10. Korean children learning English (EFL) → English tutor, Korean only where it helps (TUT-D19, TUT-D20)

The pilot's learners are Korean five-year-olds in Ark Academy's English programme (`008-outcomes` OUT-D3). Three things
follow. *Pronunciation*: Korean speakers transfer their phonology to English: an epenthetic vowel after final consonants
("브레이브" /beureibeu/ for *brave*), /r/–/l/ and /f/–/p/ merges, /v/ → /b/, /z/ → /dʒ/. The matcher needs these as
accepted pronunciations per item, approved by educators (`003-curriculum` CUR-D11), on top of child substitutions.
*First language*: young EFL learners answer in their first language when they know the meaning but not the English word;
recognizing that ("용감한" for *brave*) as partial understanding, rather than a wrong answer, keeps the child engaged, and
an approved Korean meaning cue can be the second hint. Generated Korean is avoided: the guards' readability checks and
the rubric are calibrated for English, and educators approve every Korean line. *Code-switching and stopping*: answers
mix languages ("용감한, brave!"), and "stop" may come in Korean ("그만할래"), so the stop floor and the classifier handle
both. Concealment must also cover Hangul transliterations and loanwords ("바나나" is *banana*), which say the word.

## R11. Evidence under uncertainty → observations carry their confidence; facts need evidence (TUT-D7, TUT-D18, constitution X)

A recognizer's transcript, a classifier's label and a camera's cue are observations, each with a confidence. Pedagogical
*actions* may act on uncertain observations when acting wrongly is cheap (confirming a probably-right answer, giving a
hint, asking "are you still there?"). *Records* (learned words, mastery, guardian reports, outcome metrics) are claims of
fact, and a claim needs evidence that is good enough. Hence the split: the child gets the benefit of the doubt in the
conversation, while the record keeps the grade and counts only confident, independent recall. The cost is that some
genuinely learned words are counted later, after a confident recall in a later check or review; that delay is the
price of a report that never claims progress the evidence does not show (`002-learner-progress` LRN-I4).

## Accepted limitations

- A review word may be said by the tutor before its check in the same lesson (it is concealed only while its check is
  open); cueing is possible but rare, and the cost of tracking it was judged higher than its value.
- Concealment is lexical: a synonym, or a Korean gloss of the word, is not a leak by design (a Hangul transliteration
  is).
- Doubtful recalls are not counted, so the learned set can lag behind what the child knows when recognition is poor; the
  share of doubtful grades is reported (SC-TUT-7) and tracked as a recognition problem, not hidden.
- Invariants hold relative to the recorded classification; the classifier's accuracy is measured by `007-evaluation`
  (understanding accuracy on GS-ASR and labelled transcripts), not proved.
