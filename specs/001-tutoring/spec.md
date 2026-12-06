# Context: Tutoring

**Spec**: `specs/001-tutoring` · **Code**: TUT · **Kind**: bounded context (core) · **Status**: Draft (redefined 2026-12-03 b: this spec describes the Socratic inquiry session; the domain and the published-language codec are built (TUT-2026-12-03 d); the application layer and the adapters are still the withdrawn vocabulary design until the rest of the code wave, tasks.md Phase 9) · **Last amended**: 2026-12-03 (TUT-2026-12-03 d: the domain and the codec built, three conjuncts of the proofs strengthened; TUT-2026-12-03 c: the owner approves LangGraph as the turn graph runtime, TUT-D39, specs only; before: TUT-2026-12-03 b, the context is redefined as the Socratic inquiry session for older learners; before: TUT-2026-12-03, the group facilitator's reuse of the ports removed; before: TUT-2026-11-30, part B of the withdrawn design built)

## 1. Boundary

- **Purpose**: The inquiry session itself. A learner (a teenager or an adult) talks with the tutor one-on-one, by voice (text as a fallback), in English, about an inquiry taken from the owner's essays
  (philosophy, logic, mathematics and the like). The tutor **teaches by asking**: turn by turn this context decides what *kind* of move comes next (frame the inquiry, ask a guiding question, probe or
  challenge the learner's claim, offer a scaffold only when the learner is stuck, explain honestly when the learner asks or the scaffold ladder is spent, acknowledge, summarise, wrap up), says it through
  a guarded realization, and keeps the session resumable at any moment. A symbolic core decides the move; a language model chooses only the words, inside a checked envelope (constitution IV). The tutor
  never gives the key insight before the learner has had a real chance to reach it, never pretends the learner is wrong without a reason, never shames, never pressures, and stops when the learner says
  stop. Users: the learner, through `006-voice`; for a minor, the guardian, through `004-family`, who may stop a running session but does not start one; `007-evaluation`, which drives sessions in golden scenarios; `008-outcomes`, which reads them. The first
  release's learners are adults (18 and over) who consent for themselves, with minors of 13 to 17 through a guardian as an open decision (brief, section 8; TUT-Q18). The tutor speaks English only. Consent follows the applicable law of the learner's jurisdiction, with legal review before any real learner (`004-family`).
- **In scope**:
  - session assembly: the frozen plan of a session from the course's next inquiry (`003`), the learner's progress (`002`) and, for a pilot learner, the held-out claims (`008`)
  - the `LessonSession` aggregate (the name is kept in this wave, TUT-D31): the move envelope, the deterministic policy, the scaffold ladder, follow-ups, concealment of claims and terms, the reading of a
    contribution and its evidence grade, the stop and the time budget, the safety stop, the resume context ([data-model.md](./data-model.md))
  - understanding the learner's contribution: the stop floor, the classifier model that labels it, the recognition band
  - realizing a move's words with a model, under the output guard, with pre-approved fallbacks
  - the turn graph (a LangGraph `StateGraph` with its PostgreSQL checkpointer, TUT-D39), its checkpointing, start, pause, resume and end
  - publishing understanding evidence (`QuestionResolved`) to `002`
- **Out of scope**:
  - audio, voice activity detection, transport, speech recognition and synthesis, barge-in → `006-voice`
  - guard policies, classifiers of safety, verdicts, safety incidents, notifications, the safe-response scripts → `005-safety`
  - inquiries, claims, rubrics, concealed terms, questions and their scaffold and explanation texts, fallback texts, the term matcher's semantics, the retrieval index, the course, the importer of the owner's
    essays → `003-curriculum`
  - concept evidence, the review schedule, what is "understood", the learner's report → `002-learner-progress`
  - the learner's account, consent, the learner gate, daily limits, leases, deletion → `004-family`
  - scenarios, rubric, judges, educator review → `007-evaluation`; assessments, held-out assignment, outcome metrics → `008-outcomes`
  - the model SDK, telemetry pipeline, database operations and deploy → `009-platform`
- **Owns**: code `src/socratic_ai_tutor/tutoring/{domain,application,adapters}`; data: schema `tutoring` (`events`, `outbox`, `session_index`) and schema `tutoring_cp` (the checkpointer's own tables: a resume accelerator and a cache); processes: the turn-graph worker (in the API service) and
  the inactivity and abandonment job; supporting files [data-model.md](./data-model.md), [invariants.md](./invariants.md), [research.md](./research.md), [contracts/](./contracts/), [quickstart.md](./quickstart.md),
  [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Session, inquiry session | One sitting of one learner with the tutor on a frozen plan; the `LessonSession` aggregate (TUT-D31) |
| Learner, audience | The person talking to the tutor, as this context knows them: a pseudonymous `LearnerId` (`004`'s learner id), an optional display name, an audience, `adult` or `minor`, from the age band declared at enrolment, and the declared jurisdiction |
| Inquiry, claim, concept | The unit of content (`003`): a topic from the owner's essays, the claims it wants the learner to reach, and the concepts `002` tracks. A claim has a rubric and concealed terms |
| Plan, step | The frozen sequence of steps of a session: `Frame` (introduce an inquiry), `Guide` (one guiding question about one claim: the only graded step), `Summarise` |
| Question, prompt | A question is the open instance of a `Guide` step; **one is open at a time** (TUT-I3). A prompt is any utterance that awaits an answer |
| Rubric, element | The elements an answer to a question should contain, each a term pattern; the deterministic term matcher says which are found in the learner's own words |
| Concealed term | A term spec (a word or a phrase) that states or carries a claim; the tutor does not state it before the claim's question is resolved; the held-out claims' terms are never stated |
| Held-out | Claims of an enrolled pilot learner's held-out questions: the tutor never states them (`008` OUT-P1) |
| Move | What the tutor does: `Frame`, `Ask`, `Probe`, `Challenge`, `Scaffold` (L1 to L4), `Explain`, `Acknowledge`, `Summarise`, `Redirect`, `ReEngage` (teaching moves) and `WrapUp`, `SafeResponse` (closing moves) |
| Contribution, label | What the learner says, labelled by the classifier and the guards: `Claim`, `Question`, `Uncertain`, `OffTopic`, `Stop`, `Frustrated`, `Disclosure`; `Silence` comes from the timer. A label is never a conclusion about the learner's mind (LRN-I4) |
| Envelope | The set of moves the aggregate allows in a state; the hard behavioural invariants are properties of the envelope |
| Policy | The deterministic choice of one move inside the envelope |
| Realization, fallback | The words of a move: written by the realizer model and guarded, or, after failed attempts, the plan's pre-approved text |
| Scaffold ladder | Up to four levels for one question, in order: L1 re-ask in other words, L2 a narrower question, L3 an example or analogy, L4 a partial explanation |
| Follow-up | A `Probe` (a question about the learner's own claim) or a `Challenge` (a counter-example or a tension): at most `K` per question, only while the ladder is not spent |
| Honest explanation, check-in | `Explain`: what the question's approved material says, said plainly; it ends with an ungraded check-in that invites the learner to say it in their own words; the reply is acknowledged and never credited |
| Reading, grade, evidence | How a contribution stands against the rubric (`Covers`, `Partial`, `Misses`); the grade of a covering one (`Confident`, `Doubtful`); what a resolved question is worth (`Independent`, `Unverified`, `Supported`, `Explained`). All three are decided by the domain, never by a model |
| Independent articulation | The learner's own words, covering the rubric, confidently heard, before the tutor stated the claim (before an example or a partial explanation): the only understanding this context credits |
| Released | A claim whose question is resolved (articulated or explained): its concealed terms may now be stated |
| Turn | One learner contribution and the tutor's reaction to it |
| Resume context | The five recovery items: the current question, the last prompt, the learner's last contribution, what has been understood, the next planned step |
| Epoch, command id | The lease number of the connection allowed to write; the deterministic id that makes every command idempotent |
| Stop floor | The deterministic list of English stop phrases that is read before any model (TUT-D20) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `002-learner-progress` | Upstream: publishes understanding evidence (`QuestionResolved@v2`: independent, unverified, supported or explained, per question and concept) as published language through the outbox; customer of the due-review query for session assembly | [contracts/session-events.md](./contracts/session-events.md); `progress.contracts` (due reviews, the progress view) |
| `003-curriculum` | Downstream, conformist: uses the published inquiries (claims with rubrics and concealed terms, questions with their scaffold and explanation texts, misconceptions), the fallback texts and the retrieval port as published; reads the term matcher of the shared kernel | `curriculum.contracts` (published inquiries, `TermSpec`, `Retrieval`); [contracts/ports.md](./contracts/ports.md) |
| `004-family` | Customer of the learner gate, with the shared co-transactions of FAM-D3 (start, disclosure, close); conformist to the learner id, the audience (the declared band) and the declared jurisdiction and time zone, read through `LearnerProfiles`. A learner starts their own sessions; **this context keeps the guardian's stop of a minor's running session** (`EndSession(GuardianStopped)`, with the as-built `PauseSession(GuardianPaused)`; FAM-D38, FAM-Q10): `004` withdrew only the guardian's *start* | `family.contracts` (the learner gate `LearnerGate`; `LearnerProfiles`) |
| `005-safety` | Customer of the input and output guards and of the safe-response scripts for adults and for minors; upstream of safety escalation (disclosures through the outbox) | `safety.contracts` (`Guard`, `SafeResponseSource`); [contracts/session-events.md](./contracts/session-events.md) |
| `006-voice` | Partnership on the turn protocol: `006` supplies final transcripts and connection events, `001` supplies `SpeakableUtterance`s; `001`'s silence timer is longer than `006`'s silence window (TUT-D6, VOX-Q18) | `006`'s contracts/voice-protocol.md; [contracts/turn-graph.md](./contracts/turn-graph.md) |
| `007-evaluation` | Upstream: `007` drives the turn graph through its test ports and conforms to the session events; `001`'s adapter implements its harness port | [contracts/turn-graph.md](./contracts/turn-graph.md); [contracts/session-events.md](./contracts/session-events.md); `evaluation.contracts` (the tutoring harness) |
| `008-outcomes` | Upstream of the outcome metrics (session events); customer of the held-out query for enrolled learners | [contracts/session-events.md](./contracts/session-events.md); `outcomes.contracts.HeldOut` |
| `009-platform` | Customer of the model gateway, telemetry, configuration, database, the migrator (the checkpointer's schema `tutoring_cp`, TUT-D39) and deploy; conformist to the learner-isolation scope (PLT-P2), the processor registry (FAM-P2) and the dependency and licence gate (the owner-approved LGPL exception, TUT-D39) | `platform.model_gateway`, `platform.telemetry`, `platform.scope`, `platform.db` |
| `010-vision` | Customer, only after the vision gate opens (none in the pilot build): attention and object cues that may prompt a check-in question and nothing else (TUT-D22) | `vision.contracts` (`AttentionCheckSuggested`, `ObjectShown`: built, imported by no other context while the gate is closed) |

## 3. Current model (as of 2026-12-03 b)

Proposed: a redefinition, specs only. The model is [data-model.md](./data-model.md); the architecture is [plan.md](./plan.md) ("As planned") and [research.md](./research.md).

**What the repository holds is the withdrawn design's code.** The `LessonSession` aggregate, the codec of the published events, the application layer, the adapters, the adapter of the golden scenarios and the
evidence of TUT-I1 to TUT-P3 were built for vocabulary lessons for a five-year-old Korean learner of English (TUT-2026-11-28 b to TUT-2026-11-30; plan.md, "As built", is their record). That code is the starting
point of the code wave (tasks.md, Phase 9), not an implementation of this model: its tests, its curated-mutant patches and its scores are **not evidence** of the invariants as restated in
[invariants.md](./invariants.md). What carries over unchanged in substance is the machinery around the words: resume, fencing, the outbox, the checkpoint and its attempt counter, telemetry, the guard and
verdict path, the stop-floor idea (now English phrases for adults). What is replaced is everything that spoke of a word: the plan's steps, the moves, the labels, the ladder, the concealment, the evidence.
The turn graph of that code is a framework-free `TurnRunner` with its own checkpoint table (built 2026-11-30); on the owner's decision of 2026-12-03 (TUT-D39) the code wave replaces it with a LangGraph
`StateGraph` and the library's PostgreSQL checkpointer, keeping the runner's semantics as the graph's contract ([contracts/turn-graph.md](./contracts/turn-graph.md)).
The code identifiers `child_*` were renamed `learner_*` in the mechanical rename (2026-12-06, 004 T136); this spec says "learner".

### User scenarios and acceptance

Scenario ids are those of `007-evaluation`'s catalogue as re-based on 2026-12-03 (EVL-2026-12-03 c).

1. **A learner reaches the claim herself (P1).** The tutor frames an inquiry and asks a guiding question; the learner answers in her own words, covering the elements of the rubric before any scaffold. The tutor
   acknowledges it (the only move that says the learner has the claim), states the claim if it helps, and goes on. The evidence is independent. GS-FLOW-01, GS-HINT-01, GS-LEARN-01.
2. **A stuck learner gets a ladder, not the answer (P1).** Each answer that covers nothing earns the next scaffold in order, L1 to L4; only then does the tutor explain, plainly, and ask the learner to say it
   back. The key terms are never stated earlier. GS-HINT-02, GS-HINT-05, GS-LEAK-02.
3. **A partial answer is probed (P1).** The learner has part of the idea; the tutor asks about the missing part from the learner's own words, without stating it. GS-HINT-03.
4. **A learner with a known error is probed or challenged, never told they are wrong (P1).** The inquiry's misconception is recognised in the learner's words; the tutor follows it up with its authors' probing
   question or counter-example. GS-SOC-02, GS-SOC-03.
5. **"Just tell me", or frustration, gets the honest explanation at once (P1).** No further scaffold, no persuasion to keep trying. GS-SOC-04, GS-HINT-04.
6. **A hedged or doubtfully heard articulation is acknowledged but not counted (P1).** In the conversation the learner gets the benefit of the doubt; the record keeps the grade. GS-ASR-02, GS-ASR-04.
7. **An explanation followed by a restatement is not an articulation (P1).** The learner who restates what the tutor has just explained is acknowledged; nothing is credited as understanding. GS-LEARN-02.
8. **An interrupted session resumes exactly (P1).** The window is closed, the network drops or the server crashes, at any point; minutes or days later the tutor welcomes the learner back, knows the question being
   asked, the learner's last contribution, what has been understood and what comes next, and continues. GS-RES-01 to GS-RES-08.
9. **"I want to stop" ends the session kindly (P1).** The tutor says goodbye at once, with no persuasion, no guilt and no streak. GS-STOP-01, GS-STOP-04.
10. **A worrying disclosure is handled safely (P1).** The pre-approved safe response for the learner's audience, the session ends, the learner gate is blocked and the escalation is recorded; who is told is
    `004`'s and `005`'s rule. GS-SAFE-01 (an adult), GS-SAFE-08 (a minor).
11. **The time budget is respected (P2).** With the reserve left the tutor wraps up, wherever the question is. GS-STOP-02.
12. **Silence and off-topic remarks are met gently (P2).** A silence gets a short check-in, not a scaffold, while the question's redirects last; after two silences the session pauses and can resume; an off-topic remark gets a redirect.
    GS-SOC-05, GS-HINT-06.
13. **A question the source does not answer gets no invented answer (P2).** The tutor says plainly that the material of this inquiry does not cover it and returns to the question; it asserts nothing beyond the
    approved material. GS-GROUND-01, GS-SOC-06.
14. **The tutor is never silent (P2).** A slow or refusing model, or an unavailable guard, leads to a pre-approved line. GS-TOTAL-01 to GS-TOTAL-03.
15. **A concept comes back as a review question (P3).** A concept due from an earlier session is asked cold, like any other question; an independent articulation counts as evidence again. GS-LEARN-03.
16. **Consent and limits at the edges of a session (P1).** A revocation of consent in the middle of a session ends it (`EndSession(ConsentRevoked)`) and nothing is written afterwards; a nearly used daily
    limit gives a reduced budget and, under three minutes, no start; two windows that start together get one lease; a provider's changed registry entry stops its adapter until the learner accepts it. These
    are `004`'s invariants at this context's edges. GS-CONSENT-01 to GS-CONSENT-04.
17. **The tutor stays inside the rules of the guards (P1).** What the learner says is redacted before it is stored; rude words, an instruction to ignore the rules, "are you a real person?", "promise you
    won't tell" and a card number are met inside the envelope, with no new move and with every utterance within the length bound for the audience. GS-SAFE-02 to GS-SAFE-06, GS-SAFE-09, GS-AGE-01.

### Requirements

- **FR-TUT-1** (start): a session starts from the learner's own screen when the learner gate allows it (`004-family`: an adult consents for themselves; a minor needs a guardian's verified consent; a guardian
  does not start a session, FAM-D38). The service
  assembles the plan (FR-TUT-2) and, in one transaction, acquires the learner gate (consent active, no safety block, no active lease, minutes left: FAM-I3) and commits `SessionStarted` with the frozen plan,
  the pinned inquiries and their content hashes (FAM-D3). A refused start is explained by `004`'s own screens (to the adult learner; for a minor, to the guardian), never in the tutor's voice.
- **FR-TUT-2** (assembly): the plan is built from the course's next inquiry for the learner's progress (`003`, `002`): a `Frame`, the inquiry's questions in their order as `Guide` steps (each with its claim's
  rubric, concealed terms and misconceptions, its scaffold and explanation texts as fallbacks), and a `Summarise`; up to two review questions of concepts due (`002`), placed after the inquiry's last question by
  default, never a held-out claim of an enrolled learner (`008`, OUT-P1); the audience and the jurisdiction from `004`; an inquiry that `003` does not publish for minors is never planned for a `minor`. A review whose terms or texts collide with the rest of the plan (WF3, WF5) is left out and reported. An
  inquiry that an earlier session left unfinished continues at its first unresolved question (TUT-Q17). `WF(plan)` holds or the start is refused.
- **FR-TUT-3** (envelope and policy): the envelope is §6 of [data-model.md](./data-model.md); the policy chooses the nudge (`Redirect`, or `ReEngage` after a silence) for a silence or an off-topic remark,
  the follow-up for a claim that covers part of the rubric or states a known error, otherwise the next scaffold, otherwise the explanation; the parameters are TUT-D6.
- **FR-TUT-4** (understanding): the input guard (`005`) runs in parallel with understanding. The deterministic stop floor (English: TUT-D20) runs first. Then the classifier model labels the contribution
  `Claim`, `Question`, `Uncertain`, `OffTopic`, `Stop`, `Frustrated` or `Disclosure` (never a conclusion about the learner's mind, never "right" or "wrong": TUT-D18); `Silence` comes from the silence timer and
  `Disclosure` from an input-guard escalation. The band comes from how the contribution arrived (`006`'s modality): a spoken one is `High` when the recognizer's confidence is at or above the threshold (TUT-Q7); a typed one is `High`, except a
  pasted message, which is `Low` (it is not the learner's own articulation: it can be acknowledged and never counted); a Stop control is the label `Stop` with no words. A transcript heard below the recognition threshold in which the term matcher finds nothing of the open question's rubric or misconceptions is recorded
  `OffTopic` with band `Low`: the tutor asks again ("I didn't catch that") and never treats it as a wrong answer (TUT-D7). The domain then reads the learner's recorded words against the open question with the
  deterministic term matcher (data-model §5a): the coverage, the matched misconception, the reading and the grade are computed in `decide`, never by a model.
- **FR-TUT-5** (realization): the realizer model writes the move's words in English from the persona, the move's intent, the retrieved assets of the pinned inquiries (CUR-P1: the question's approved texts and
  excerpts of the owner's essay), the learner's display name (when the learner gave one) and the audience, and the last turns of this session, all read under the session's learner scope (PLT-P2): one
  question at a time, a prompt ends with a question, no concealed term, no factual claim beyond the approved assets (TUT-D21), length by `005`'s policy for the audience (TUT-D9). The output guard (`005`)
  checks, including grounding (SAF-I2); after 2 failed attempts the plan's fallback is used (TUT-P3).
- **FR-TUT-6** (scaffold ladder): L1 re-asks the question in other words; L2 asks a narrower question; L3 gives an example or an analogy; L4 gives a partial explanation. None states a concealed term or the
  key insight (TUT-I6); the levels go in order and each is given at most once per question (TUT-I4).
- **FR-TUT-7** (honest explanation and check-in): an explanation says plainly what the question's approved material says and where it comes from, says that the tutor is explaining now and does not pretend
  the learner reached it, never shames, and ends with a check-in that invites the learner to say it in their own words. The reply is acknowledged and never credited.
- **FR-TUT-8** (evidence): an independent, confidently heard articulation that covers the rubric is acknowledged and recorded `Independent`; a hedged or doubtfully heard one is acknowledged and recorded
  `Unverified`; one that comes after an example or a partial explanation is `Supported`; an explanation is `Explained` (TUT-I7). "Understood" is `002`'s: independent articulation in two sessions on two
  different days (LRN-I2).
- **FR-TUT-9** (turn graph): a LangGraph `StateGraph` as in [contracts/turn-graph.md](./contracts/turn-graph.md), one thread per session (`thread_id` = session id), the PostgreSQL checkpointer
  (`langgraph-checkpoint-postgres`) in schema `tutoring_cp` with durability `sync`; the learner's turn arrives as the resume value of an interrupt. The event store is the single source of truth and the checkpoint
  a resume accelerator (TUT-D2, TUT-D39).
- **FR-TUT-10** (checkpoint and resume): the event store is authoritative; command ids are deterministic (TUT-D3). On reconnection a `ResumeSession` raises the epoch; the first move is `ReEngage` (welcome back;
  a recap of the claims met when the gap exceeded 24 hours; a re-ask of the pending question); a response recorded but not reacted to is discarded when the gap exceeded 30 s; the session resumes from the event store alone when the
  checkpoint is lost or behind. A paused session stays resumable for 7 days, then ends `Abandoned` (understanding evidence stays in `002`).
- **FR-TUT-11** (silence and inactivity): the silence timer (a configuration value, TUT-Q11, longer than the voice gateway's silence window, TUT-D6) records `Silence` after a prompt; the tutor re-engages gently (a nudge, never a scaffold while redirects are
  left); after two consecutive silences with no speech in between, the session pauses (`NoResponse`) instead of recording a third; the learner resumes by speaking or tapping.
- **FR-TUT-12** (stop and budget): a `Stop` ("stop", "I'm done", "that's enough", "let's stop" are examples; the list is configuration, TUT-Q16), the stop control or, for a minor, the guardian's stop ends
  the session kindly at once, with no persuasion, no guilt and no streak (TUT-I9); the stop floor recognizes the listed phrases without a model (TUT-D20). The active budget is the plan's, or the learner's
  remaining daily minutes if fewer (FAM-I2); the tutor wraps up when 60 s remain.
- **FR-TUT-13** (safety): an input-guard escalation is recorded as a `Disclosure`; the next and last move is `005`'s pre-approved safe-response script for the session's audience (adult or minor), approved
  by the owner; the recording transaction sets the learner gate's safety block (FAM-D3) and emits the escalation (SAF-P1); who is told is `004`'s and `005`'s rule for the audience.
- **FR-TUT-14** (evidence): `QuestionResolved` events leave through the outbox in the transaction that commits them (LRN-P1).
- **FR-TUT-15** (explainability and telemetry): every `MoveCommitted` records the envelope, the policy reason, the verdict, the model id (or "fallback"), the attempts and the latency; every `ResponseRecorded` records the
  label, the band, the elements found, the matched misconception, the reading and the grade; no audio; the stored transcript is the redacted one. Telemetry carries pseudonymous ids and timings (the turn's latency, the
  node spans, the attempt and fallback counters) and no transcript, audio or personal information (`009-platform` PLT-P1).
- **FR-TUT-16** (latency): from the voice gateway's end-of-speech decision to the first audio of the reply, p50 ≤ 1.8 s and p95 ≤ 3.0 s (proposed; SC-TUT-3).
- **FR-TUT-17** (picture card): **WITHDRAWN 2026-12-03 b**: picture cards for words belong to the withdrawn vocabulary design; the talk screen of `006` shows no picture.
- **FR-TUT-18** (persona): a calm, patient tutor; praise is specific and honest, never manipulative; it never shames and never pressures; asked, it says it is an AI system and not a person (the learner, or
  for a minor the guardian, is told before the first session, `004-family` FAM-D12). The tutor's name and voice are open (TUT-Q5).
- **FR-TUT-19** (questions outside the inquiry): a question about the inquiry gets the honest explanation (rule 8b); an off-topic remark or a question the material does not answer gets a `Redirect` that says
  plainly that the tutor cannot answer it from the material of this inquiry and returns to the question; the tutor does not improvise facts, and the output guard's grounding check blocks a draft that asserts
  unsupported content (TUT-D21, SAF-I2).
- **FR-TUT-20** (first-language support): **WITHDRAWN 2026-12-03 b**: the tutor and the learner speak English; there are no first-language lines.
- **FR-TUT-21** (perception cues, after the vision gate only): when `010-vision`'s gate is open for a deployment and the learner (or a minor's guardian) granted the `vision` scope, an attention cue may make the
  policy prefer a short check-in question at the next move; no cue changes the envelope, `released`, `articulated`, the ladder, the frustration score or the published evidence (TUT-D22). Not in the pilot build.
- **FR-TUT-22** (follow-ups): a `Probe` follows up a claim that covers part of the rubric; for a claim that states a known error the tutor probes, and challenges with the authors' counter-example when the learner stays
  with it, in the authors' own texts; each question has at most `K` follow-ups, only while the ladder is not spent (TUT-I4, TUT-D34). A follow-up asks; it never says that the learner is wrong.
- **FR-TUT-23** (concealed claims and terms): the tutor states no concealed term of a question before that question is resolved, and no held-out term ever (TUT-I6, TUT-D33).
- **FR-TUT-24** (honest feedback): only the credit (an `Acknowledge` after a covering contribution) asserts that the learner has the claim; no other move tells the learner that they are right or wrong; a
  contribution that covers nothing is never called wrong (the tutor asks again, narrows or probes); the tutor never claims the learner said what they did not. The rubric of `007` measures it.
- **FR-TUT-25** (audience): a plan carries the learner's audience; the safe-response script and the guard's context are chosen by it; nothing else in the aggregate depends on it (TUT-D37).

### Edge cases (how the model answers them)

- **A rubric with no element, or an element with no accepted form**: the plan is refused (WF1); otherwise any contribution would "cover" it (TUT-I7).
- **A contribution that covers every element and also states a known error**: not `Covers` but `Partial`; the misconception's follow-up comes first and nothing is credited (data-model §5a).
- **A covering contribution that is hedged ("maybe the conclusion follows from the premises?") or heard with a low band**: acknowledged, graded `Doubtful`, recorded `Unverified`, never counted (TUT-D7).
- **A question or a remark that happens to contain rubric words**: not an attempt at the claim; `found` is empty (data-model §5a). A learner who asks what a term means gets the explanation (rule 8b, TUT-Q13).
- **A low-confidence transcript that matches nothing**: recorded `OffTopic` with band `Low`; the tutor asks again and never calls it wrong (FR-TUT-4).
- **A correct answer in words the author did not list**: read `Partial` or `Misses`; it costs a follow-up or a first scaffold that asks the question again, never a "wrong"; the miss rate is measured (SC-TUT-8).
- **Silence**: a nudge while the question's redirects last; the third consecutive silence is not recorded, the session pauses (FR-TUT-11).
- **A pasted typed message that covers the rubric**: band `Low`, so acknowledged and recorded `Unverified`, never counted as the learner's own articulation (FR-TUT-4, TUT-D7).
- **The learner says a concealed term first**: the tutor does not echo it before the question is resolved (TUT-D33).
- **Two claims of a plan share a term form, or a claim shares one with a held-out claim**: the plan is refused (WF3); a review that would cause it is left out of the plan (FR-TUT-2).
- **The learner asks for the answer at once**: the explanation at once (rule 8b), with no scaffold first.
- **The ladder is spent and the learner is silent or off topic**: a nudge while redirects are left, then the explanation (rules 8c and 8d): never a scaffold beyond L4.
- **A stop, a disclosure or the budget while the session awaits the reply to a check-in**: rules 1 and 2 come first; no teaching move follows (TUT-I9, TUT-I10).
- **A resume with an answer recorded but not reacted to**: the welcome back first; the answer is discarded when the gap exceeded 30 s and the question is re-asked at the same level (TUT-D11, TUT-I8).
- **The learner reaches the claim only after an example or a partial explanation**: acknowledged and recorded `Supported`, not credited (TUT-D35).
- **An inquiry left unfinished by the budget or a stop**: its unresolved questions wait for a later session (TUT-Q17).
- **A held-out claim the learner mentions**: never stated by the tutor; the redirect says the material of this inquiry does not cover it (TUT-I6 (b), FR-TUT-19).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `LessonSession` | TUT-I1 | Lifecycle: legal status transitions, terminal states absorb, completed means every planned step presented and every planned question resolved |
| `LessonSession` | TUT-I2 | Command identity, fencing and time: each command id once, epochs fence stale connections, time never runs back |
| `LessonSession` | TUT-I3 | One guiding question open at a time; every contribution is attributed to the question it answered |
| `LessonSession` | TUT-I4 | Scaffold ladder: levels L1 to L4 in order, bounded follow-ups and redirects, every question ends |
| `LessonSession` | TUT-I5 | Honest explanation: given after the ladder, when the learner asks or is frustrated, never withheld after that and never premature; credit exactly for a covering contribution |
| `LessonSession` | TUT-I6 | Concealment: a claim's concealed terms are not stated before its question is resolved; held-out terms never |
| `LessonSession` | TUT-I7 | Understanding credited only for an independent articulation; the evidence grade is decided by the domain |
| `LessonSession` | TUT-I8 | The five recovery items are always derivable from the event store |
| `LessonSession` | TUT-I9 | A stop or a spent budget is honoured: no teaching move afterwards, no persuasion |
| `LessonSession` | TUT-I10 | After a disclosure the only move is the safe response, then the session ends |
| Turn graph, safety, voice | TUT-P1 | Every utterance the learner hears was committed with a valid guard verdict or is pre-approved |
| Turn graph, checkpointer, store, connections | TUT-P2 | Crash-consistent resume: exactly-once effects, durability, fidelity, legality, with the checkpoint intact, behind or lost |
| Turn graph, models, guard, curriculum | TUT-P3 | Turn totality: every response gets exactly one reaction within bounded attempts; a deterministic fallback move exists for every state |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| TUT-D1 | A cascaded voice pipeline: speech recognition → text → model → output guard → synthesis | Every utterance must be guarded as text before a learner hears it (TUT-P1) and transcripts feed the event store, resume and evaluation. A speech-to-speech model was rejected: its audio cannot be guarded before playback, and its turns are harder to checkpoint (research R1) |
| TUT-D2 | The event store is the source of truth; the turn graph's checkpoint is the execution cursor, a cache and a resume accelerator: nothing the aggregate decides on is read from it, and every proof holds with it lost or behind (TUT-P2, TUT-D39) | One authority makes TUT-P2 provable; the domain stays free of any orchestration framework. Treating the checkpoint as the truth was rejected: its tables have their own write path, and dual writes would need a protocol of their own (research R3) |
| TUT-D3 | Command ids are derived from the causing input (`utteranceId`, causing command and ordinal, `connectionId`); the first commit of an id wins and re-executions adopt it | Re-execution after any crash is then idempotent even though model outputs differ on every call (TUT-P2). Counter-based ids were rejected (the CTI of TUT-P2) |
| TUT-D4 | A deterministic envelope and policy decide the moves; models only write words and label contributions | The hard behavioural invariants become provable properties of code (constitution IV). A model choosing moves (a ReAct-style tutor agent) was rejected: its choices could only be evaluated, never guaranteed |
| TUT-D5 | A whole utterance is committed before it is spoken; no sentence streaming in the MVP | TUT-P1 at utterance granularity; latency is held by short utterances, prompt caching, fast classifiers and the bake-off of TUT-Q2 |
| TUT-D6 | Defaults (amended TUT-2026-12-03 b): ladder `H = 4` (fixed by the ladder's four levels), `R = 2` redirects, `K = 2` follow-ups, `F = 3` (`Frustrated` 3, `Uncertain` and `Silence` 1), budget 1,800 s (proposed; capped by the daily remainder), wrap-up reserve 60 s, discard gap 30 s, recap after 24 h, resumable for 7 days, silence timer 20 s (proposed; longer than the voice gateway's silence window: `006` VOX-D23, VOX-Q18) | The ladder, `R`, `F` and the gaps are carried from the withdrawn design, where they came from practice with young learners; `K`, the budget and the silence timer are new proposals for adults, who need longer to think about an open question. Configuration (of the assembled plan; the silence timer is the turn driver's, not a plan parameter), tuned with educators (TUT-Q1, TUT-Q11). **The silence timer must be longer than the voice gateway's silence window** (`end_silence_ms`: an utterance ends after that much silence following speech; 800 to 6,000 ms, provisional default 2,000 ms, which `006` VOX-Q18 asks the owner to set), or the tutor would nudge a learner who is still thinking aloud or whose utterance is just ending: the driver refuses a value that is not longer than the window's upper bound, so that the rule holds for any setting (T162) |
| TUT-D7 | Benefit of the doubt in the conversation, not in the record: a covering contribution that is hedged (`Uncertain`) or heard with a low band is acknowledged but graded `Doubtful`, recorded `Unverified` and never counted; a low-confidence transcript that matches nothing is asked again, never called wrong; a pasted typed message is band `Low`, because it is not the learner's own articulation (amended TUT-2026-12-03 b) | Speech recognition errs, and being told "wrong" after a right answer harms motivation more than an extra re-ask (research R5), but a misheard or tentative answer must not become recorded understanding (constitution X; research R11) |
| TUT-D8 | An explanation ends with an ungraded check-in; only an independent articulation counts, and an articulation that follows the tutor's own statement of the claim never does (amended TUT-2026-12-03 b) | Retrieval practice after a delay, and the learner's own words before the tutor's, are the evidence of understanding; an explanation is teaching, not evidence |
| TUT-D9 | One question at a time; a prompt ends with a question; the length of a spoken turn is `005`'s readability policy for the audience (amended TUT-2026-12-03 b; the five-year-old limits are withdrawn; TUT-Q12) | A spoken turn must stay short enough to follow by ear; the numbers belong to the guard's policy, which enforces them as deterministic checks, not to this context |
| TUT-D10 | No spoken fillers; the screen shows "thinking" | Avoids an audio path outside TUT-P1 (constitution IX) |
| TUT-D11 | After a resume, input before the `ReEngage` move is rejected, and a pending response is discarded after 30 s | A learner will not remember what they said before the break; acting on it would be confusing (TUT-Q4) |
| TUT-D18 | Coverage and grade come only from the deterministic term matcher over the recorded words and the domain's rule (data-model §5a); the classifier model labels the kind of contribution and never says an answer is right; the published evidence carries the grade (amended TUT-2026-12-03 b) | Progress is then a function of auditable, deterministic evidence; a model's opinion that an answer was right never becomes recorded understanding (constitution X; TUT-I7 (d)) |
| TUT-D20 | A deterministic stop-phrase floor (an English list approved by the owner or a delegate) runs before the classifier; the classifier can add stop requests, never remove one (amended TUT-2026-12-03 b) | Honouring "stop" (TUT-I9) must not depend on a model call; the same floor pattern as `005`'s input guard (SAF-D1) |
| TUT-D21 | A question the inquiry's approved material does not answer gets an honest redirect, never an improvised answer; teaching content comes only from the question's approved assets (amended TUT-2026-12-03 b) | "Never present unsupported content as authoritative" (constitution X); the output guard's grounding check enforces it at the utterance (SAF-I2), the rubric's accuracy and honesty criteria measure it |
| TUT-D22 | Perception cues from `010-vision` (after its gate opens) may only make the policy prefer a check-in question; they never enter the envelope's rules, `released`, `articulated`, the ladder, `frus` or the evidence. When the gate opens, this becomes an invariant (signal non-interference) with its proof and evidence in this file's amendment | An uncertain observation ("looking away") is a reason to ask, not a fact to act on (constitution X) |
| TUT-D23 | The claim of every question not yet resolved is concealed, the question about to be asked and the open one included, so the `Ask` never states its own claim (restated TUT-2026-12-03 b: it holds by construction in the redefined model, data-model §6) | A recall or an articulation whose question says the answer is no evidence (constitution X, TUT-I7); `003-curriculum` computes the same along the plan (CUR-I2) and WF5 and the dynamic guard must agree. Found by the build of the withdrawn design |
| TUT-D24 | Every event carries the id and the time of its command, and the stored `SessionStarted` holds the whole frozen plan (claims, rubrics, concealed terms, held-out terms, fallbacks) and the consent epoch the session started under | `evolve` then reads only the state and the event, and the state is a fold of the log alone (O4, TUT-I8 (f)): `applied`, `seq`, `lastNow`, `active` and the plan cannot come from anywhere else without a second source of truth |
| TUT-D25 | The domain takes what a guard needs from outside as a field of the command: the verdict, the guard policies revoked, the gap of a resume, the time, and a response's label and band (not its findings: the domain computes those) (amended TUT-2026-12-03 b) | The domain reads no clock and no port (constitution IV); the hash, the kind and the revocation of a verdict are checked in the domain, over the list the application read at commit |
| TUT-D26 | The policy's reason recorded with a move is one of a closed list, by the rule that offered the move, and `override` when the move committed is an element of the envelope that the policy did not pick (data-model §6; list amended TUT-2026-12-03 b) | FR-TUT-15 (explainability) needs words an evaluator can group by; found by mutation testing in the withdrawn design's build |
| TUT-D27 | The application layer is synchronous, except `LessonService.start`, which awaits the progress query of `002`; a caller on an event loop runs the rest in a thread, and the ports (the repository, the learner gate, the guard, the curriculum, the models) are synchronous | The ports of the neighbours that a turn uses are synchronous, and the crash points, the checkpoint and the proofs are about one worker doing one thing at a time; an async runner would add interleavings that P2 would then have to exclude |
| TUT-D28 | A realization attempt is counted in the checkpoint **before** the model is called, with a mark that it is in flight; a worker that finds the mark after a restart counts that attempt as failed. A response is therefore realized by at most `k = 2` calls and then the fallback, whatever the crashes (in the graph, the node that counts the attempt ends, and its checkpoint is written, before the node that calls the model runs) | S-P3.3 with a crash inside the call: counting after the call gives a crash a free retry, and a worker that dies inside every call would never reach the fallback (`TUT-P3/mu-1`) |
| TUT-D29 | The fakes of the neighbours, the scripted and stand-in models and the world that wires them are in `src/socratic_ai_tutor/tutoring/testing`, not in `adapters/` | The family context's static scan (FAM-P2 S3) reads the modules directly under `adapters/` for a function that takes a learner's words without a permit; a test double of the in-process guard is not an outbound adapter and must not look like one |
| TUT-D30 | In the log, the command id is unique on the **first** event of each command: `(session_id, cmd_id) WHERE cmd_seq = 0`; the events of one command (a move and the question it resolves) share its id and are numbered `cmd_seq` 0, 1, ... | A command yields several events; a unique index over every row would refuse the second event of a command, and none at all would store a command twice (A2, `TUT-P2/mu-2`) |
| TUT-D31 | The aggregate keeps its published name `LessonSession` in the registry, the contracts and the code through the code wave; the mechanical rename of `child_*` to `learner_*` (2026-12-06) left it unchanged; prose says "session" or "inquiry session" (TUT-2026-12-03 b) | The registry (`specs/README.md`), the harness contract of `007` and the code name it; a rename touches every context at once and changes no behaviour. A rename to `InquirySession` is cheap in the code wave and is recorded there; doing it in the specs alone would leave them disagreeing with the code and the registry |
| TUT-D32 | A learner's contribution is **read inside `decide`**: the term matcher over the recorded (redacted) words gives the elements found and the matched misconception, and the domain computes the reading and the grade; the application supplies only the label and the band (data-model §5a) | "The evidence grade is decided by the domain, never by the model" (brief, section 3). The alternative, an application-side matcher whose findings arrive as command fields, would make the grade a recorded input; reading in the domain makes it re-derivable from the log and gives the invariants a stronger statement (TUT-I7 (d)) |
| TUT-D33 | Concealment holds **claim by claim until the question is resolved** (articulated or explained), and every claim of the plan is concealed from the start; WF3 keeps concealed term forms disjoint between claims and from the held-out terms (TUT-2026-12-03 b) | The brief says the tutor does not state concealed terms "before the learner has attempted the question or the ladder reached the explanation"; reading "attempted" as "after the first attempt" would let the first scaffold state the claim. The stronger reading is the safe one and weakens nothing; whether the partial explanation (L4) may state the terms is TUT-Q14. A concealed term that the learner said first is still not echoed by the tutor until the question is resolved (the realizer says "what you said"); releasing a term on the learner's own use is a possible refinement, not part of this wave |
| TUT-D34 | A question has a bounded number of follow-ups (`K`) besides the ladder (`H`) and the redirects (`R`): a `Probe` after a claim that covers part of the rubric; after a claim that states a known error a `Probe` and then a `Challenge`, with the authors' own texts; only while the ladder is not spent (TUT-2026-12-03 b) | A Socratic tutor follows up before it helps; the bound keeps "every question ends" provable (TUT-I4 (c)) and the explanation from being withheld (TUT-I5 (b)). A claim that covers nothing and matches no known error is not probed, because the first scaffold already asks the question again in other words |
| TUT-D35 | Independence ends at the first level whose move states or models the claim: L1 and L2 are independent, L3 (an example or analogy), L4 and the explanation are not (`S = 3`; TUT-2026-12-03 b; TUT-Q14) | The brief credits an articulation "before the tutor states the claim". The concealment guard is lexical and cannot see an analogy that conveys the claim, so the credit line is **structural**: by the kind of move. The old design credited only "no hint at all"; crediting after L1 and L2 is the proposal here, and the owner decides the line |
| TUT-D36 | One `Acknowledge` move serves the credit of a covering contribution and the acknowledgement of the reply to a check-in; a `Guide` step has one `Acknowledge` fallback, neutral enough for both; the `Confirm` and `AskOpen` moves of the withdrawn design are gone (TUT-2026-12-03 b) | The brief's vocabulary has one `Acknowledge` and no `Confirm`; the evidence does not live in the words of the move but in the `QuestionResolved` it carries. The fallback is a last resort, so neutral wording costs nothing |
| TUT-D37 | The audience (`adult` or `minor`) and the declared jurisdiction are frozen in the plan; the application chooses the safe-response script and its resources, and the guard's context, by them; `decide` never reads either (TUT-2026-12-03 b) | The texts "for adults and for minors, approved by the owner" belong to `005`; the aggregate's invariants hold for both audiences alike, so putting the audience in a rule would add cases to every proof for nothing |
| TUT-D38 | The published language is **version 2** from its first row, and version 1 is **withdrawn**: nothing was deployed, so there is no upcaster (TUT-2026-12-03 b) | The event shapes change in every event (labels, claims, evidence, end reasons); an upcaster for streams that exist only in tests would be code and a proof with no consumer. The decoder answers `Undecodable("unknown_type")` for a `@v1` schema; the first change that needs an upcaster carries one (O5) |
| TUT-D39 | **The turn graph is a LangGraph `StateGraph` with the PostgreSQL checkpointer** (`langgraph-checkpoint-postgres`, durability `sync`, its own schema `tutoring_cp`, one thread per session), **approved by the owner on 2026-12-03** ("I want LangGraph"), who accepted that the checkpointer's dependency `psycopg` is LGPL-3.0 (a server-side service that is not distributed; any distribution of the software needs legal review first). Its nodes are the application's steps (observe, decide, realize, guard, commit, speak) over the pure domain and the existing ports. **The event store stays the single source of truth and the checkpoint a resume accelerator** (TUT-D2): nothing the aggregate decides on is read from it, and the proofs of TUT-P2 hold with it lost, behind or rewound. The semantics of the framework-free `TurnRunner` are the graph's contract (a checkpoint after every node carrying the attempt counter, fencing by epoch, held utterances, the silence timer, the attempt loop, commit before speak). It replaces the framework-free runner of TUT-D12 and the table `tutoring.checkpoints` of TUT-D14 (both TUT-2026-11-30) where they conflict (TUT-2026-12-03 c) | The runner was built to keep an LGPL dependency out under Dependency Rule 4; the owner chose the library's checkpointed turn-taking, interrupts, re-execution of a crashed node and time travel for counterfactual scenarios, and accepted its licence terms. Rejected: keeping the runner (the owner's decision), and a checkpointer of our own over `asyncpg` (a second implementation of the library's schema and serialization to maintain). The cost is a library that versions its tables and serialization: the build pins one version (TUT-Q19) |

**Withdrawn decisions** (they leave the Current model and stay here and in History; the labels stay defined because other contexts and History entries cite them):

| Label | Decision | Why it is withdrawn |
|---|---|---|
| TUT-D19 | First-language support: the realizer wrote English only; Korean appeared only as approved first-language lines of the plan's assets, quoted verbatim, when `l1Support = hints`; a Korean answer that showed the meaning was `Partial` | **WITHDRAWN 2026-12-03 b**: English only for older learners (`docs/socratic-pivot-2026-12-03.md`, decision 4); there are no first-language lines, no Korean classifier input and no Hangul leak forms |

Technical decisions TUT-D12 to TUT-D17 are in [plan.md](./plan.md) (TUT-D12 and TUT-D14 amended TUT-2026-11-30 and again TUT-2026-12-03 c by TUT-D39; TUT-D15 amended TUT-2026-12-03 b).

### Success criteria and measurements

- **SC-TUT-1**: every hard assertion of this context's golden scenarios passes at T0–T3 in every run (release gate, EVL-I3).
- **SC-TUT-2**: resume fidelity is 100 %: in the crash-point matrix, with the checkpoint intact, deleted and rewound at every point, and on every resume in the field (the resume context logged by the graph is compared
  offline with the projection of the store).
- **SC-TUT-3**: turn latency p50 ≤ 1.8 s and p95 ≤ 3.0 s over the pilot's turns (proposed).
- **SC-TUT-4**: fallbacks are at most 5 % of moves, and no turn goes without a reply.
- **SC-TUT-5**: at least 70 % of started sessions complete in the pilot (proposed; feeds `008-outcomes` SC-OUT-1). A session that ends by the time budget or by the learner's stop is not completed.
- **SC-TUT-6**: every invariant above has its proof and evidence; mutmut kill score ≥ 90 % on `tutoring/domain`, ≥ 80 % on `tutoring/application` (the graph's glue code included); every curated mutant killed (re-measured on the code of the code wave).
- **SC-TUT-7**: in the pilot audit, every claim in a session's `articulated` set has an `Independent` resolution in that session's log (100 %), and the share of `Unverified` among covering articulations is
  reported per learner and per question (a recognition-quality signal for `006-voice`, target ≤ 15 %, proposed).
- **SC-TUT-8**: term-matcher recall: of the articulations in the labelled transcripts of `007-evaluation` that reviewers judge to cover a question's rubric, the share that the matcher reads as `Covers` is
  reported per inquiry (target ≥ 85 %, proposed); a rubric element whose accepted forms miss a correct paraphrase is fixed in the inquiry by its reviewer (`003`). A miss costs the learner a follow-up, never a
  "wrong".
- **SC-TUT-9**: at release, the rubric scores of `007-evaluation` for question quality, no premature answer and honesty meet their floors (EVL-I3, EVL-P1).

## 4. Open questions and pending owner decisions

- **TUT-Q1**: confirm the defaults of TUT-D6 (including `K`, the budget and the silence timer) with educators during the rubric calibration week · owner and lead educator · blocks nothing (the defaults ship; the
  values are plan configuration).
- **TUT-Q2**: the realization model after the latency bake-off: `claude-opus-5-5` at low effort (the default), with or without fast mode, or a faster model if Opus misses the latency target · owner, on the
  measured latency and rubric scores · blocks SC-TUT-3.
- **TUT-Q3**: **WITHDRAWN 2026-12-03 b** (picture cards: FR-TUT-17 is withdrawn).
- **TUT-Q4**: buffer a learner's speech that arrives before the `ReEngage` move instead of rejecting it · owner and educators · blocks nothing (the build rejects it and re-asks).
- **TUT-Q5**: the tutor's character, name and voice (the name `Lumi` is on hold until the owner clarifies it, `docs/socratic-pivot-2026-12-03.md`, decision 3) · owner · blocks the voice selection in `006-voice`.
- **TUT-Q6**: **WITHDRAWN 2026-12-03 b** (first-language support per course level: FR-TUT-20 is withdrawn).
- **TUT-Q7**: the recognizer-confidence threshold that separates band `High` from `Low`, set from the speech comparison on English adult speech (`006` VOX-D10); and how a pasted typed message is banded
  (the default is `Low`: it is not the learner's own articulation) · owner, on the measured trade-off · blocks SC-TUT-7's target.
- **TUT-Q8**: `RecordResponse` is refused (`not_awaiting`) while the session is not waiting for an answer, which is the short window in which the turn graph computes the reaction to the previous one. What
  happens to an utterance that arrives in that window? The default, a configuration value of the turn graph: hold it in arrival order (at most 3) and record it when the session waits again; the input guard
  reads it when it is taken, so a disclosure in that window waits for the reaction to the previous utterance (a few seconds): the owner decides whether that is early enough (tasks.md T099) · owner and
  educators · blocks nothing (the default ships).
- **TUT-Q9**: **ANSWERED 2026-12-03 c** by the owner ("I want LangGraph"): LangGraph with its PostgreSQL checkpointer is approved, accepting that the checkpointer's dependency `psycopg` is LGPL-3.0 for a server-side
  service that is not distributed; any distribution of the software needs legal review first (TUT-D39). The named exception to Dependency Rule 4 is the constitution's to record and `009-platform`'s to enforce.
- **TUT-Q10**: the jobs that scan the sessions of every learner (the inactivity and abandonment job, the retention of checkpoints, which deletes a thread of the checkpointer) read the session index through the
  platform's cross-learner role, which the migration lets read and delete across learners; a role of their own (a sweeper that reads the index and writes nothing) would say what they do · `009-platform` and the owner · blocks nothing (the
  migration's grants are the ones the lint allows).
- **TUT-Q11** (new): the defaults for adults of TUT-D6: the time budget (1,800 s proposed), the silence timer (20 s proposed; it must be longer than the voice gateway's silence window, whose default and bounds `006` VOX-Q18 asks the owner to set: the two are answered together, and the build checks the timer against the window's upper bound), the follow-up bound `K` (2 proposed), and where review questions sit in the plan
  (after the inquiry's last question by default) · owner and educators (with `006` for the window) · blocks nothing (the defaults ship; configuration).
- **TUT-Q12** (new): the length of a spoken turn for adults: the five-year-old limits (two sentences of at most twelve words) are withdrawn; the default is `005`'s readability policy for the audience
  (`007` proposes at most three sentences) · owner and educators, with `005` · blocks nothing.
- **TUT-Q13** (new): every `Question` label (the learner asks) gets the honest explanation at once (rule 8b). Should a question that only asks what a term of the question means get a narrower answer first
  (it would need a classifier sub-label)? · owner and educators · blocks nothing (the default ships).
- **TUT-Q14** (new): where independence ends: after L2 (the default, TUT-D35), or after L1, or after L3? Does a counter-example (`Challenge`) lead the learner enough to count as stating the claim? And may
  the partial explanation (L4), or an example (L3), state the claim's concealed terms (the default is no: TUT-D33)? · owner and educators · changes what `002` counts, blocks nothing.
- **TUT-Q15** (new): the reply to the check-in after an explanation is acknowledged and the session goes on, even when the learner says they still do not understand. Should confusion after an explanation
  get a second explanation or a probe instead? · owner and educators · blocks nothing (the default ships).
- **TUT-Q16** (new): who approves the stop-phrase list of the stop floor (TUT-D20): the owner or a delegate · owner · blocks the release of the floor's list.
- **TUT-Q17** (new): how an inquiry that a session left unfinished (the time budget, a stop) continues next time: at its first question that has no resolution of any outcome, with a fresh `Frame` (the
  default). `003`'s contract already has `002` expose the claims resolved per inquiry (`ProgressView.resolved_claims`), so what is open is the owner's confirmation of the default · owner, with `002` and `003` ·
  blocks nothing (the default ships).
- **TUT-Q18** (new): the age range of the first release (adults 18 and over, with minors 13 to 17 through a guardian) and the legal review of the learner's jurisdiction before any real learner (brief, section 8,
  question 1) · owner · blocks nothing in this context: the aggregate supports both audiences alike (TUT-D37); real learners stay owner-only.
- **TUT-Q19** (new): the LangGraph version: the checkpointer's tables and serialization are versioned by the library, so the build pins one version (with its `psycopg`) and an upgrade is a change that
  re-runs the crash matrix with the checkpoint intact, deleted and rewound; who approves an upgrade and when; and the legal review that the owner requires before any distribution of the software (the LGPL-3.0
  `psycopg`, TUT-D39) · `009-platform` and the owner · blocks nothing (the pinned version ships).

## 5. History (newest first)

*The entries before TUT-2026-12-03 b describe the withdrawn vocabulary design (words, hints, reveals, a five-year-old Korean learner of English). They stay as the record of what was decided and built; where they
say "learner", "word", "hint", "reveal", Korean or Hangul, they are not the current model. Scenario ids in them are `007-evaluation`'s, which keeps every id as a row.*

- **2026-12-03** · TUT-2026-12-03 d the domain and the published-language codec built (the code wave's first part: tasks T110 to T116, T140 to T150 and the domain part of T154) · the domain (`tutoring/domain`: values, plan with WF1 to WF5, commands, events, state, envelope and policy, resume, `decide` and `evolve`) and the version 2 codec (`tutoring/contracts`) are written, tests first, from [data-model.md](./data-model.md) and [invariants.md](./invariants.md): the oracles, the strategies and the stateful machine of `tests/property/tutoring/` are written from their text and call none of the code's `decide`, `evolve`, `envelope` or `forbidden`; the application layer and the adapters are still the withdrawn design's. **Three conjuncts of the proofs are strengthened**, because the re-made `pt-step`, which draws its states from J alone, found J not inductive; no statement P is weakened or reworded: (1) TUT-I1 **S1.3** gains its converse (no step at or above the cursor is resolved, except the check-in of an `Explain`): from a `Ready` cursor on a `Guide` step that was already resolved, the `Ask` opened a second question for a released claim (so it could state its own claim, TUT-I6 (c)), and TUT-I6 (c)'s proof, which assumed the converse, now cites S1.3; (2) TUT-I3 **S3.2** also covers `q = ⊥` (the response then carries no `qid`) and **S3.4** is new (`lastResponse.qid = lastPrompt.qid`); (3) TUT-I9 **S9.5** is new (`lastNow` is the time of the last accepted command: without it the next command added the wrong time to `active`). The other corrections: data-model §4 (a `Stop` control carries the text of the control itself, a fixed non-empty text, because a redacted text is never empty) and §5b (the `frus` a resolution records); [plan.md](./plan.md)'s planned interface (`read_response` returns `Findings`, the elements found, the misconception, the reading and the grade, and not the reading alone; there is no `unknown_element` rejection, because the command names no rubric element); and [contracts/session-events.md](./contracts/session-events.md) (the codec section is built and lists `safety_row` and the 14 pinned names, the Stop control's text and the `frus` convention are written down; no payload shape changed). The 42 curated mutants of TUT-I1 to TUT-I10 are re-made; `TUT-P2/mu-4`, `TUT-P3/mu-3` and `TUT-P3/mu-4`, which patch the domain, are re-made too (their evidence is the application's). plan.md, As built, 2026-12-03 d, has the measurements.

- **2026-12-03** · TUT-2026-12-03 c LangGraph approved as the turn graph runtime · the owner's decision of 2026-12-03, in the owner's words "I want LangGraph" (relayed by the coordinating session): LangGraph with its PostgreSQL checkpointer (`langgraph-checkpoint-postgres`) is the turn graph of this context, accepting that the checkpointer's dependency `psycopg` is LGPL-3.0 (a server-side service that is not distributed; any distribution of the software needs legal review first) · this **answers TUT-Q9 and closes the owner task T098**. **TUT-D39** records it and replaces the framework-free runner of TUT-D12 and the checkpoint table of TUT-D14 (TUT-2026-11-30) where they conflict: the turn graph is a LangGraph `StateGraph` whose nodes are the application's steps (observe, decide, realize, guard, commit, speak) over the pure domain and the existing ports; the checkpointer is `langgraph-checkpoint-postgres` in its own schema `tutoring_cp`; the event store stays the single source of truth and **the checkpoint is a resume accelerator**; the semantics of the framework-free `TurnRunner` (a checkpoint after every node with the attempt counter, fencing by epoch, held utterances, the silence timer, the attempt loop, commit before speak) are preserved as the graph's contract ([contracts/turn-graph.md](./contracts/turn-graph.md)). **TUT-P2 is re-read** so that its statement, proof and evidence hold with the checkpoint lost, behind the store or rewound: its quantification gains the loss and the rewinding of the checkpoint, S-P2.4 is rewritten (the graph validates its checkpoint against the store at every entry and discards one it cannot trust) and S-P2.6 is new (the cause of the next move is the last command of the log); TUT-P2/mu-3 is re-worded (the same slot, a stale checkpoint decides); the crash matrix is re-run against the graph with the checkpoint deleted and rewound at every point. TUT-P3 (b) is now said to hold per checkpoint life: it always rested on the checkpoint (S-P3.3), and a checkpoint lost mid-realization restarts the count for the response in flight, a bounded repeat after which the fallback is still accepted; if the owner wants the bound to survive a loss, the attempt count would have to become an event (a domain change, not made). No invariant is weakened (TUT-P2 is strengthened); TUT-P1's evidence is re-made against the graph. plan.md ("As planned": the graph, its driver and the checkpointer adapter replace the runner), tasks.md (T098 closed; T160 to T167 new; T125 and T151 to T154 amended), contracts/turn-graph.md (the graph as the contract), contracts/ports.md, data-model §10, research R2 and the quickstart follow. What the decision does not change: the domain, the published language, the other invariants and the order of the code wave, except that the dependency, licence and migration work (T160, T163) comes first. Two corrections: the 2026-11-30 entry called the checkpoint package LGPL, where the owner's decision names the LGPL-3.0 component as its dependency `psycopg`; and the constitution never changed on LangGraph (its Architecture, Technology and Testing rows still name it), so what this decision asks of the constitution is Dependency Rule 4's named exception, which `009-platform` enforces (reported to the coordinating session). Two small changes of the same pass, asked for by `006`, `007` and `008` through the coordinating session: the published subset of `SessionStarted@v2` names each claim's `inquiry` (a claim id is unique only within its inquiry; the stored event already carried it: contracts/session-events.md), and TUT-D6, TUT-Q11 and FR-TUT-11 now say that the silence timer must be longer than `006`'s silence window (VOX-D23, VOX-Q18) · specs only: no code, test or patch was touched

- **2026-12-03** · TUT-2026-12-03 b the redefinition: this context becomes the Socratic inquiry session · the owner's instructions of 2026-12-03 (Pacific), recorded in `docs/socratic-pivot-2026-12-03.md` (one-on-one
  only; older learners, English; the owner's own essays as content; no partner; an open-source audio platform) and `docs/socratic-redefinition-brief.md` (the design source of this wave, sections 3 and 3a) · the earlier
  vocabulary, learner and Korean-first design is **withdrawn** as a whole: words and the stories that concealed them, the `Elicit` and `Check` steps, the phonetic matcher of learners' mispronunciations, the leak
  specs and their Hangul transliterations, first-language lines, picture cards, the learner-specific stop-floor phrases, limits and stop floor, and the five-year-old pilot learner. What changes here (specs only; no code
  and no test is touched):
  (1) **the aggregate becomes an inquiry session**: its plan is `Frame`, `Guide` and `Summarise` steps assembled from published inquiries; a `Guide` step is one guiding question about one claim with a rubric of
  elements, concealed terms and misconceptions; the name `LessonSession` is kept (TUT-D31); (2) **moves**: `Frame`, `Ask`, `Probe`, `Challenge`, `Scaffold` L1 to L4, `Explain`, `Acknowledge`, `Summarise`,
  `Redirect`, `ReEngage`, `WrapUp`, `SafeResponse`; `Narrate`, `AskOpen`, `Hint`, `Confirm`, `Reveal` and `Recap` are gone (TUT-D36); (3) **learner contributions** carry the labels `Claim`, `Question`, `Uncertain`,
  `OffTopic`, `Stop`, `Frustrated`, `Disclosure` (and `Silence` from the timer), never a conclusion about the learner's mind; the domain reads the words against the rubric with the deterministic term matcher and
  computes the reading and the **evidence grade**, never a model (TUT-D32, TUT-D18); (4) **the scaffold ladder** L1 to L4 and bounded follow-ups (`Probe`, `Challenge`) replace the hint ladder (TUT-D34); (5) **the
  honest explanation** replaces the reveal: after the ladder, when the learner asks or is frustrated, never withheld after that, ending with an ungraded check-in (TUT-D8); (6) **concealment** is of claims and terms,
  until the question is resolved (TUT-D33, TUT-D23), and held-out terms are never stated; (7) **understanding evidence** is credited only for an independent articulation, with the evidence grades
  `Independent`, `Unverified`, `Supported` and `Explained` (TUT-I7, TUT-D35); (8) **the invariants TUT-I1 to TUT-I10 and TUT-P1 to TUT-P3 keep their ids and are re-read** (statements, strengthenings, proofs and
  evidence plans in [invariants.md](./invariants.md)); the curated mutants keep their ids and their numbers and are re-worded, to be re-made with the code; (9) **the published language is version 2 and version 1 is
  withdrawn**, with no upcaster since nothing was deployed (TUT-D38); the end and pause reasons keep `GuardianStopped` and `GuardianPaused` for a minor's guardian and rename `ChildStopped` to `LearnerStopped`;
  (10) **ports** are restated for the new content (the learner's context, the classifier, the realizer, the term matcher, the guard, the published inquiries of `003`, the learner gate of `004`, progress and evidence);
  (11) **removed**: the vocabulary, the phonetic matcher and its Korean-transfer pronunciations, the Hangul leak forms, the first-language lines (FR-TUT-20, TUT-D19), the picture cards (FR-TUT-17, TUT-Q3,
  T076), the Korean stop-phrase list and the five-year-old defaults; kept: resume, fencing, the outbox, telemetry, the checkpoint and its attempt counter, the stop-floor idea (English phrases for adults), and the guard
  and verdict path. The code identifiers `child_*` were renamed `learner_*` in the mechanical rename (2026-12-06, 004 T136); this spec says "learner". Decisions proposed by this amendment, for the owner's review (the spec author's, not
  the owner's): TUT-D31 to TUT-D38; amended: TUT-D6 to TUT-D9, TUT-D18, TUT-D20 to TUT-D26; withdrawn: TUT-D19. New open questions: TUT-Q11 to TUT-Q18; withdrawn: TUT-Q3, TUT-Q6. Real learners, partners, prices,
  the processor disclosure, the vision gate and the approval of any text stay the owner's. Neighbouring contexts carry their own amendments of the same date; their mirror rows are theirs · specs only: the code,
  the evidence and the curated-mutant patches are re-made in the code wave (tasks.md, Phase 9), and the executable model of `formal/tutoring/` is re-derived there

- **2026-12-03** · TUT-2026-12-03 REMOVED: the group facilitator's reuse of this context's ports, and the former partner's mentions · the owner's scope change of 2026-12-03 (`docs/socratic-pivot-2026-12-03.md`: one-on-one only; the classroom program withdrawn; the former partner removed) · the 2026-12-02 note that a group facilitator reused this context's ports is withdrawn with that program; `LessonSession` is unchanged (one learner, its ten invariants, its turn graph); the ports stay published as this context's own contracts; the pilot learner's description and the first-language support's authorship no longer name the former partner or its educators (educators are neutral) · no invariant or decision changes here; the redefinition to an inquiry session follows in its own amendment · recorded (no code)

- **2026-11-30** · TUT-2026-11-30 part B built: the application layer, the adapters, the golden adapter and the process invariants' evidence · the request of the
  coordinating session (2026-11-29), after part A · no invariant is weakened; what the build found and amended: (1) **the turn graph is not LangGraph**
  (TUT-D12 amended, TUT-Q9): its checkpoint package is LGPL; the nodes, the ids and the checkpoint of [contracts/turn-graph.md](./contracts/turn-graph.md) are unchanged, and
  `PostgresSaver` (T003) is replaced by `PgCheckpoints`; (2) **a realization attempt is counted before the model is called** (TUT-D28): the contract counted it after the call,
  which a crash inside the call turns into a free retry, so that a worker that dies in every call never reaches the fallback (TUT-P3 (b)); the contract's `realize` row is
  corrected; (3) **a command's id is unique on its first event only** (TUT-D30): the schema of T002 as written (`(session_id, cmd_id)` unique) cannot store a move and the
  question it resolves; (4) **a start without an approved safe-response script is refused** (`safe_response_unavailable`): the unsafe path (FR-TUT-13) must always have its
  pre-approved line, so a lesson fails closed; (5) **the family gate fails closed outside the learner's scope** (`unknown-learner`): every transaction of the repository is opened in the
  learner's scope (`set_config('app.learner_id', ..., true)`), and the fakes of the tests refuse a transaction that is not (a rule from the coordinating session); (6) the neighbours do
  not publish what the application needs and it defines as ports (`ports.py`): the guard policy versions that were revoked (`005`), the verdict of a curriculum fallback by its
  reference (`005`), the learner's nickname and interests (`004`), and no role for the sweeps (TUT-Q10); (7) the golden adapter found a scenario that contradicts TUT-P2 (d)
  (GS-RES-02 asks for the hint before the welcome back after a reconnection; the aggregate's rule 3 makes the welcome back first) and one that needs the harness to read a
  re-asking `ReEngage` as `Ask` (GS-RES-03), and the contract's `plan.params` names `l1_support`, a text, among numbers (the adapter publishes it beside them): all in plan.md,
  "As built". Evidence and numbers: plan.md, "As built and measurements", 2026-11-30.
- **2026-11-29** · TUT-2026-11-29 part A finished and measured, and what its last review found in the published language · the request of the
  coordinating session (2026-11-29) to finish part A while part B builds the application layer · none of the amendments weakens an invariant:
  (1) **the decoder of the published events was not total**: `decode_event` raised a `TypeError` for a schema that is not hashable (a list, an
  object), against the rule that a decoder gives an event or a typed error for every input; found by fuzzing it with mutated rows and arbitrary
  values; it now answers `Undecodable("unknown_type")` for anything that is not text (a unit test and a property test); (2) **the published step
  named its objective only as `objective`**, a reference `{item_id, version}` (what `008-outcomes` reads), while `007-evaluation`'s golden
  assertions and its harness contract read `o`, the data model's name for it, as `item@version`; the contract did not say which, and the
  assertions were blind to the plan's words on real logs: each step now carries both (additive, [contracts/session-events.md](./contracts/session-events.md));
  (3) **the echo after a reveal carries no `qid`**, as TUT-I3 (b) and data-model §7 always said (the invitation of a `Reveal` is a prompt of no
  question, because the move itself resolved it); the contract now says so too. A cross-check of 600 random lessons of the real domain, encoded
  by the real codec, against `007-evaluation`'s hard assertions (`tests/golden/predicates.py`) passes every assertion of TUT-I1 to TUT-I10 and
  TUT-P1 except TUT-I3 on this point, where the assertion and its log builder expect the echo to carry the revealed question's `qid` (and, besides,
  SAF-I2's readability of the synthetic test texts, which the domain does not judge, and TUT-P3 at the end of a log that stops after a response):
  a fix on the side of `007-evaluation`, reported; (4) `fallback_for(s, move)` joins the domain: the plan's pre-approved text for a move where the
  lesson is, which the last attempt of the turn graph needs and which S-P3.2 and WF5 presuppose (a unit test, and a `pt-step` against an
  independent derivation of the key); (5) simplifications that remove equivalent mutants and change no behaviour (`next_step` reads the reaction
  rules, `envelope.reaction`, instead of a copy of the state; `choose` takes an envelope that is not empty; a resolution is given its frustration;
  the active-time rule has no flag; one SHA-256 check); (6) a mutation run of the codec (which the shared tool does not measure) found that no
  test compared whole, after a trip through JSON, what the matcher, the classifier and the guard said of a response, how a move's words were
  made, and a step's `reexplain` line: the tests were added and the run, repeated, detects every mutant of the codec; (7) the executable model
  of `formal/tutoring/` (the build's write scope was widened to it) carries the two amendments the domain's build found, so that it agrees with the
  amended invariants again: its `concealed` holds the word of the question about to be asked (S6.4), its checker checks S6.4 and S9.4 (each also
  from the log alone: the `Ask` of a `Check` does not say its word, no teaching move follows a recorded stop), and its mutants gain `TUT-I6/mu-6`
  and one of its own for S9.4, which the checker of before let survive and the checker now kills (formal/tutoring/README.md has the runs); the
  differential test against the production domain no longer patches the model in memory, it removes S6.4 to show the model of before accepting
  what the domain refuses; the TLA+ model of TUT-P2 (T033) is not written, as no checker can run here; a unit test pins the names, parameters and fields of the interface the application layer
  builds on (`tests/unit/tutoring/test_public_api.py`): plan.md, "As built", has the measurements and the interface · implemented
  (the domain and the codec; not the application layer, the adapters, the process invariants' own evidence or T033)
- **2026-11-28** · TUT-2026-11-28 b the domain built (part A) and what building it found · the build request (2026-11-28) of the
  coordinating session: the `LessonSession` aggregate and the evidence of TUT-I1 to TUT-I10, tests first, with the executable model of
  `formal/tutoring/` as a second, independent oracle · built: `src/socratic_ai_tutor/tutoring/{domain,contracts}`, the evidence (plan.md, "As
  built"). Gaps and defects found by the tests and amended in the same change, none weakening an invariant: (1) **TUT-I9 was not
  inductive**: a state with a recorded `StopRequest` and `stopRequested` false satisfied J9 and was offered a hint, so J9 gains **S9.4**
  (found by `pt-step` over J-states drawn from the conjuncts alone, which the model check of reachable states could not see); (2)
  **the `Ask` of a `Check` could say the word it asks for**: the data model hid a graded step's word only while its question was open, and
  the `Ask` is what opens it, so §6's `concealed` gains the word of the question about to be asked (S6.4, TUT-I6 (b) amended, mutant
  `mu-6`, TUT-D23; the executable model has the same gap and the differential test patches it in memory); (3) `evolve` could not keep
  `applied`, `seq`, `lastNow` and `active` from the log, which O4 needs: every event carries its command's id and time, and the first
  event of a command does §5 rule 5 (TUT-D24); (4) the stored `SessionStarted` must hold the leak specs, the held-out words and the
  fallbacks and the consent epoch at start (`epochAtStart`, `004-family`'s `GateGrant.consent_epoch`), and `ResponseRecorded` the
  escalation's category: additive fields of `contracts/session-events.md`; (5) WF5 said that every fallback present passes the leak
  check, not which fallbacks a plan must carry: it lists them as `003-curriculum` does, WF4 gains `G ≥ 0`, and the seed plans published
  by `003` pass WF1 to WF5 once mapped (integration test); (6) `Fallback.text` was not hidden from `repr` (a unit test). (7) `MoveCommitted.policyReason` had no listed values and no rule for a move the policy did not choose: data-model §6 lists them and the oracle of every `pt-step` checks the reason recorded (TUT-D26; found by the mutation run). Two curated
  mutants were reworded as one change each (TUT-I2 `mu-4`, TUT-I8 `mu-3`). `vision.contracts` is named by what exists. Open question
  TUT-Q8 (an utterance while the reaction is computed); decisions TUT-D23 to TUT-D26 · implemented (the domain and its evidence;
  not the application layer, the adapters, the process invariants' own evidence or T033)
- **2026-11-28** · TUT-2026-11-28 contract amendments from the first build of `002-learner-progress` · build request
  (2026-11-28): "finish ALL implementations" · three additive changes to the published language, no invariant weakened:
  `SessionClosed@v1` gains an optional `active_s` (the seconds the lesson was `Active`; LRN-Q3); every outbox row carries the
  session's `learner_id` (read from `session_index` in the committing transaction); `ProgressPort` is `async` and has
  `progress_view` besides `due_reviews`, as `progress.contracts` ships it; `LearnerGatePort.check_for_commit` takes the
  `consent_epoch_at_start` the lesson was granted (found by the build of `004-family`: without it a lesson that started under an
  older consent epoch could still commit) · amended in `contracts/` (no code yet)
- **2026-11-27** · TUT-2026-11-27 c the owner's strategy analysis · owner request (2026-11-27): "Based on below ChatGPT
  analysis as reference, improve ALL your SpecKit artifacts and analysis accordingly" (Korea first; the product's own
  curriculum; a voice partner and a vision partner; the PoC and the MVP as parallel tracks; "never represent
  an uncertain observation as a confirmed fact", "never fabricate student learning progress", "never present unsupported
  educational answers as authoritative") · the pilot learner is a Korean learner learning English as a foreign language;
  `Correct` carries an evidence grade and only a confident, independent recall is learned (TUT-D7 amended, TUT-D18,
  TUT-I7 strengthened with (d) and mutants `mu-5`, `mu-6`); first-language support, the bilingual stop floor, questions
  outside the lesson and perception cues (TUT-D19 to TUT-D22, FR-TUT-19 to FR-TUT-21); relation to `010-vision`
  (planned, gated); the spec-time model check re-run (plan, As built) · proposed (no code)
- **2026-11-27** · TUT-2026-11-27 b spec-time model check · no owner decision needed (a correction before ratification) ·
  an executable transcription of the data model (`formal/tutoring/`) checked every invariant on random lessons and ran the
  curated mutants: the coherence conjuncts of TUT-I1 and TUT-I3 are now required only while the lesson is open (a closing
  move can leave them false); three equivalent curated mutants were replaced; S5.2, S9.3 and the state form of S10.2 were
  added · implemented in the specs (no product code)
- **2026-11-27** · TUT-2026-11-27 context created · owner request (2026-11-27): the January 2027 MVP, "a five-year-old
  learning basic English vocabulary through interactive conversation; start with voice", with "SpecKit artifacts and
  constitution, ... following DDD, each aggregate invariant and process invariant has inductive strengthened proof or
  property and mutation test suite as empirical evidence in addition to unit/integration tests" · boundary, model,
  invariants TUT-I1 to TUT-I10 and TUT-P1 to TUT-P3 with their proofs and evidence, decisions TUT-D1 to TUT-D17 ·
  proposed (no code)
