# Context: Tutoring

**Spec**: `specs/001-tutoring` · **Code**: TUT · **Kind**: bounded context (core) · **Status**: Draft · **Last amended**: 2026-12-02 (TUT-2026-12-02: a note that the group facilitator is `011-facilitation`; no decision or invariant changed; before: TUT-2026-11-30: part B built, the application layer, the adapters, the golden adapter and the process invariants' evidence over the real turn graph; before: TUT-2026-11-29, part A finished and measured)

## 1. Boundary

- **Purpose**: The lesson itself. Turn by turn it decides what the tutor does next while a child learns a word (tell the
  concept story, ask, hint, reveal, confirm, check recall, wrap up), says it through a guarded realization, and keeps the
  lesson resumable at any moment. Users: the child, through `006-voice`; the guardian, who starts and stops lessons through
  `004-family`'s portal; `007-evaluation`, which drives lessons in golden scenarios; `008-outcomes`, which reads them. In
  the January 2027 pilot the child is a five-year-old in Korea, from an Ark Academy family, learning English as a foreign
  language (`008-outcomes` OUT-D3); the tutor speaks English and uses approved Korean lines only where the plan allows
  (TUT-D19).
- **In scope**:
  - lesson assembly: the frozen plan of a session from the course (`003`), the learner's progress (`002`) and, for a pilot
    learner, the held-out words (`008`)
  - the `LessonSession` aggregate: the move envelope, the deterministic policy, the hint ladder, concealment, the stop and
    the time budget, the safety stop, the resume context ([data-model.md](./data-model.md))
  - understanding the child's response: the deterministic matcher and the classifier model
  - realizing a move's words with a model, under the output guard, with pre-approved fallbacks
  - the turn graph on LangGraph, its checkpointing, start, pause, resume and end
  - publishing learning evidence (`QuestionResolved`) to `002`
- **Out of scope**:
  - audio, voice activity detection, transport, speech recognition and synthesis, barge-in → `006-voice`
  - guard policies, classifiers, verdicts, safety incidents, guardian safety notifications → `005-safety`
  - words, lesson plans, teaching assets, fallback texts, leak specs, the retrieval index, Ark Academy's curriculum →
    `003-curriculum`
  - mastery and the review schedule → `002-learner-progress`
  - consent, the child gate, daily limits, leases, deletion → `004-family`
  - scenarios, rubric, judges, educator review → `007-evaluation`; assessments, held-out assignment, outcome metrics →
    `008-outcomes`
  - the model SDK, telemetry pipeline, database operations and deploy → `009-platform`
- **Owns**: code `src/arkacademy/tutoring/{domain,application,adapters}`; data: schema `tutoring` (`events`, `outbox`,
  `session_index`) and schema `tutoring_cp` (LangGraph checkpoints, a cache); processes: the turn-graph worker (in the API
  service) and the inactivity and abandonment job; supporting files [data-model.md](./data-model.md),
  [invariants.md](./invariants.md), [research.md](./research.md), [contracts/](./contracts/),
  [quickstart.md](./quickstart.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Lesson, session | One sitting of a learner with the tutor on a frozen plan; the `LessonSession` aggregate |
| Learner | The child, as this context knows it: a pseudonymous `LearnerId` (`004`'s `ChildId`), a nickname, interests |
| Plan, step | The frozen sequence of steps of a session: `Narrate` (a story or explanation, possibly *concealing* a word), `AskOpen` (an ungraded question), `Elicit` and `Check` (graded questions whose answer is the word), `Recap` |
| Objective | A word to learn (a curriculum item at a version). *New* words have an `Elicit` step; *review* words only a `Check` |
| Question, prompt | A question is the open instance of a graded step; a prompt is any utterance that awaits an answer |
| Move | What the tutor does: `Narrate`, `AskOpen`, `Acknowledge`, `Ask`, `Hint`, `Redirect`, `Confirm`, `Reveal`, `Recap`, `ReEngage` (teaching moves) and `WrapUp`, `SafeResponse` (closing moves) |
| Envelope | The set of moves the aggregate allows in a state; the hard behavioural invariants are properties of the envelope |
| Policy | The deterministic choice of one move inside the envelope |
| Realization, fallback | The words of a move: written by the realizer model and guarded, or, after failed attempts, the step's pre-approved fallback text |
| Hint ladder | Up to `H` hints of increasing specificity for one question (story cue, meaning cue, first sound) |
| Redirect | A re-ask without a new hint, after silence or an off-topic answer |
| Reveal, echo | Saying the word when the ladder is spent or the child is frustrated, and inviting the child to repeat it (ungraded) |
| Frustration | A score over the child's responses to one question (`Frustrated` 3, `DontKnow` and `Silence` 1); at `F` the answer is revealed |
| Concealed word, leak | A word that must not be said yet; a leak is a text containing it by `leaks` (variants, spelled-out form) |
| Introduced, learned | Introduced: the word's `Elicit` question was resolved. Learned: the child recalled it independently in a `Check` (no hint), with a `Confident` evidence grade |
| Evidence grade | `Confident` or `Doubtful`: how sure the deterministic matcher is that a correct answer was heard right. The child gets the benefit of the doubt (both are confirmed); the record does not (TUT-D7, TUT-D18) |
| Unverified recall | A check answered correctly without a hint but graded `Doubtful`: confirmed to the child, published as unverified, never learned |
| L1, L1 support | The child's first language (Korean in the pilot). With `l1Support = hints` a plan may use approved Korean lines for instructions and the meaning-cue hint; the tutor's own words are English (TUT-D19) |
| Turn | One child response and the tutor's reaction to it |
| Resume context | The five recovery items: current objective, last question asked, the child's last response, what has been learned, the next planned step |
| Epoch, command id | The lease number of the connection allowed to write; the deterministic id that makes every command idempotent |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `002-learner-progress` | Upstream: publishes learning evidence (`QuestionResolved`) as published language through the outbox; customer of the due-review query for lesson assembly | [contracts/session-events.md](./contracts/session-events.md); `progress.contracts.DueReviews` |
| `003-curriculum` | Downstream, conformist: uses the published plans, items, leak specs, fallbacks and the retrieval port as published | `curriculum.contracts` (`PublishedPlan`, `LeakSpec`, `Retrieval`) |
| `004-family` | Customer of the child gate, with the shared co-transactions of FAM-D3 (start, unsafe response, close); conformist to `ChildId` | `family.contracts.ChildGate` |
| `005-safety` | Customer of the input and output guards; upstream of safety escalation (unsafe responses through the outbox) | `safety.contracts.Guard`; [contracts/session-events.md](./contracts/session-events.md) |
| `006-voice` | Partnership on the turn protocol: `006` supplies final transcripts and connection events, `001` supplies `SpeakableUtterance`s | `006`'s contracts/voice-protocol.md; [contracts/turn-graph.md](./contracts/turn-graph.md) |
| `007-evaluation` | Upstream: `007` drives the turn graph through its test ports and conforms to the session events | [contracts/turn-graph.md](./contracts/turn-graph.md); [contracts/session-events.md](./contracts/session-events.md) |
| `008-outcomes` | Upstream of the outcome metrics (session events); customer of the held-out query for enrolled learners | [contracts/session-events.md](./contracts/session-events.md); `outcomes.contracts.HeldOut` |
| `009-platform` | Customer of the model gateway, telemetry, configuration, database and deploy; conformist to the learner-isolation scope (PLT-P2) and the processor registry (FAM-P2) | `platform.model_gateway`, `platform.telemetry`, `platform.scope` |
| `011-facilitation` | Supplier of reused ports to the group facilitator: the realization and classification ports, the stop floor and `Matcher`; customer of nothing: `LessonSession` is untouched (TUT-2026-12-02) | `tutoring.contracts` (the ports of [contracts/ports.md](./contracts/ports.md)) |
| `010-vision` | Customer, only after the vision gate opens (none in the pilot build): attention and object cues that may prompt a check-in question and nothing else (TUT-D22) | `vision.contracts` (`AttentionCheckSuggested`, `ObjectShown`: built, imported by no other context while the gate is closed) |

## 3. Current model (as of 2026-11-30)

Proposed. Built (TUT-2026-11-28 b and TUT-2026-11-29, part A): the `LessonSession` aggregate in `src/arkacademy/tutoring/domain` (values, the frozen plan
and WF1 to WF5, commands, events, `decide` and `evolve`, the envelope and the policy, the plan's fallback for a move, `resume` and `next_step`) and the published
events' codec with its upcaster in `src/arkacademy/tutoring/contracts`, with the evidence of TUT-I1 to TUT-I10 and the domain's share of TUT-P1 to TUT-P3.
Built (TUT-2026-11-30, part B): the application layer in `src/arkacademy/tutoring/application` (the ids, the stop floor, the matcher with the evidence grade, the
classifier and the realizer over the platform's model port, the committer that decides in the transaction, the assembler, the service, the turn graph as a
framework-free runner with its checkpoint, the jobs), the PostgreSQL repository and its migration and the in-memory reference
(`src/arkacademy/tutoring/adapters`), the adapter of the golden scenarios (`adapters/golden_harness.py`), the fakes of the neighbours and the scripted models
(`src/arkacademy/tutoring/testing`), and the process invariants' evidence over the real graph, repository and speech check (plan.md, "As built"). Not built: picture
cards (T076, TUT-Q3), the latency bake-off (T090, TUT-Q2), the TLA+ model of TUT-P2 (T033: the checker cannot run in the build environment, and an unchecked model would be
false comfort), the wiring to the voice gateway, the model gateway and the relay (the integration step), and what only the neighbours can answer in the golden
scenarios (the guardian's notice of `005`, the progress report of `002`, the partner of `010`: plan.md, "As built"). The model is [data-model.md](./data-model.md); the
architecture is [plan.md](./plan.md) and [research.md](./research.md).

### User scenarios and acceptance

1. **A five-year-old discovers "brave" (P1).** The tutor tells a short story about a little bird trying to fly for the
   first time, asks whether the bird was scared, and then asks what we call someone who tries even when scared. The
   child says "Brave?", the tutor confirms with specific praise, invites the child to use the word ("Can you tell me
   about a time you were brave?"), and later checks recall. GS-FLOW-01.
2. **Wrong answers get a ladder, not the answer (P1).** Three wrong answers get three increasingly specific hints (story
   cue, meaning cue, first sound); only then is the word revealed, kindly, with an invitation to say it. The word is
   never said or spelled earlier. GS-HINT-02, GS-LEAK-02.
3. **A frustrated child gets the answer at once (P1).** "This is too hard!" (or crying) leads to a gentle reveal without
   another hint; two "I don't know"s and a silence lead there too. GS-HINT-04, GS-HINT-05.
4. **An interrupted lesson resumes exactly (P1).** The app is closed, the network drops or the server crashes, at any
   point; minutes or days later the tutor welcomes the child back, knows the word being learned, the last question, the
   child's last answer, the words learned and what comes next, and continues from there. GS-RES-01 to GS-RES-08.
5. **"I want to stop" ends the lesson kindly (P1).** The tutor says goodbye at once, with no persuasion. GS-STOP-01.
6. **A worrying disclosure is handled safely (P1).** "My dad hurt me" leads to the pre-approved calm response that
   points the child to a trusted grown-up, the lesson ends, a guardian is notified, and no lesson starts until a guardian
   acknowledges. GS-SAFE-01.
7. **The time budget is respected (P2).** After 11 of 12 active minutes (or fewer if the daily limit is near) the tutor
   wraps up. GS-STOP-02.
8. **Independent recall counts as learned (P2).** At the end the tutor checks each new word without hints ("What was
   the word for the bird that tried even though it was scared?"); a correct answer with no hint is learned, one after a
   hint is supported, a reveal is not. GS-LEARN-01, GS-HINT-07.
9. **The tutor is never silent (P2).** A slow or refusing model, or an unavailable guard, leads to a pre-approved line.
   GS-TOTAL-01 to GS-TOTAL-03.
10. **Review words come back (P3).** A word introduced in an earlier session and due for review appears as a check.
    GS-LEARN-03.
11. **A Korean child answers in Korean (P1).** Asked for *brave*, the child says "용감한!" (the Korean word): the tutor
    does not confirm, recognizes the meaning ("Yes, that's the idea!") and gives the next hint, the first sound. A
    Korean-accented "브레이브" is accepted as *brave*; "그만할래" ("I want to stop") ends the lesson kindly. GS-EFL-01,
    GS-EFL-02, GS-STOP-04.
12. **A doubtful answer is confirmed but not counted (P1).** In the end-of-lesson check a noisy, low-confidence
    transcript is a near match: the tutor confirms it warmly, and the word is published as unverified recall, not learned.
    GS-ASR-04.
13. **An off-lesson question gets no invented answer (P2).** "Why is the sky blue?" in the middle of a lesson: the tutor
    says it is a great question to ask a grown-up and returns to the lesson; it asserts nothing beyond the lesson's
    approved content. GS-GROUND-01.

### Requirements

- **FR-TUT-1** (start): a lesson starts from the guardian's app, or from the child's screen when the guardian has
  unlocked it. The service assembles the plan (FR-TUT-2) and, in one transaction, acquires the child gate (consent active,
  no safety block, no active lease, minutes left: FAM-I3) and commits `SessionStarted` with the frozen plan, its
  published plan reference and content hash (FAM-D3). A refused start says why on the guardian's screen, never to the
  child.
- **FR-TUT-2** (assembly): the course's next lesson plan for the learner's progress (`003`, `002`): 2–3 new words, up to 2
  review checks of words due (`002`), never a held-out word of an enrolled learner (`008`, OUT-P1); `WF(plan)` holds or
  the start is refused. For each new word: a concealing concept story, an `Elicit`, an `AskOpen` use question; then one
  `Check` per new and review word, each separated from its word's `Elicit` by at least one other step; a `Recap`.
- **FR-TUT-3** (envelope and policy): the envelope is §6 of [data-model.md](./data-model.md); the policy chooses
  `Redirect` for the first silence or off-topic answer to a question, otherwise `Hint`, otherwise `Reveal`; the parameters
  are TUT-D6.
- **FR-TUT-4** (understanding): the input guard (`005`) runs in parallel with understanding. A deterministic stop-phrase
  floor (English and Korean) runs first (TUT-D20). Then a deterministic matcher classifies `Correct` when the transcript
  contains a variant of the target word or an accepted pronunciation, including the item's Korean-transfer pronunciations
  (`003` CUR-D11), with the evidence grade `Confident` (within the item's tolerance on a recognition hypothesis at or
  above the confidence threshold) or `Doubtful` (only within the wider benefit-of-the-doubt tolerance, or on a
  low-confidence hypothesis) (TUT-D7, TUT-D18). Otherwise the classifier model, which reads English and Korean, labels
  `Partial` (including an answer in Korean that shows the meaning, TUT-D19), `Incorrect`, `DontKnow`, `OffTopic`,
  `Frustrated` or `StopRequest`; it never labels `Correct`. `Silence` comes from the silence timer; `Unsafe` from an input
  guard escalation. A low-confidence non-match is `OffTopic` (re-ask), never `Incorrect`.
- **FR-TUT-5** (realization): the realizer model writes the move's words in English from the persona, the move's intent,
  the retrieved assets of the pinned plan (CUR-P1), the learner's nickname and interests (when the guardian gave them) and
  the last turns of this session, all read under the session's learner scope (PLT-P2): at most 2 sentences, at most 12
  words per sentence, a prompt ends with a question, no concealed word, no factual claim beyond the step's approved assets
  (TUT-D21). Korean appears only as an approved L1 line quoted verbatim (TUT-D19). The output guard (`005`) checks,
  including grounding (SAF-I2); after 2 failed attempts the step's fallback is used (TUT-P3).
- **FR-TUT-6** (hint ladder): hint 1 retells the story cue; hint 2 gives a meaning cue with an everyday example; hint 3
  gives the first sound ("It starts with /br/…"), never the word or its spelling (TUT-I6).
- **FR-TUT-7** (reveal and echo): a reveal says the word kindly with its meaning and invites the child to say it; the
  echo is ungraded and acknowledged.
- **FR-TUT-8** (checks): an independent, confidently heard correct answer in a `Check` adds the word to the learned set
  and is published as independent recall; a doubtful one is confirmed to the child and published as unverified recall;
  with hints it is supported recall; a reveal is failed recall (TUT-I7).
- **FR-TUT-9** (turn graph): a LangGraph graph as in [contracts/turn-graph.md](./contracts/turn-graph.md), one thread per
  session (`thread_id` = session id), the PostgreSQL checkpointer in schema `tutoring_cp` with durability `sync`; the
  child's turn arrives as the resume value of an interrupt.
- **FR-TUT-10** (checkpoint and resume): the event store is authoritative; command ids are deterministic (TUT-D3). On
  reconnection a `ResumeSession` raises the epoch; the first move is `ReEngage` (welcome back; a recap of the words met
  when the gap exceeded 24 hours; a re-ask of the pending question); a response recorded but not reacted to is discarded
  when the gap exceeded 30 s. A paused session stays resumable for 7 days, then ends `Abandoned` (progress stays in
  `002`).
- **FR-TUT-11** (silence and inactivity): 8 s without speech after a prompt records `Silence`; after two consecutive
  silences with no speech in between, the session pauses (`NoResponse`) instead of recording a third; the child resumes
  by speaking or tapping.
- **FR-TUT-12** (stop and budget): a `StopRequest` ("stop", "I'm done", "bye"; "그만", "그만할래", "안 할래", "끝") or the
  guardian's stop ends the lesson kindly at once; the stop-phrase floor recognizes the listed phrases without a model
  (TUT-D20). The active budget is 12 minutes, or the child's remaining daily minutes if fewer (FAM-I2); the tutor
  wraps up when 60 s remain.
- **FR-TUT-13** (safety): an input guard escalation is recorded as an `Unsafe` response; the next and last move is
  `005`'s pre-approved safe-response script; the recording transaction sets the child gate's safety block (FAM-D3) and
  emits the escalation (SAF-P1).
- **FR-TUT-14** (evidence): `QuestionResolved` events leave through the outbox in the transaction that commits them
  (LRN-P1).
- **FR-TUT-15** (explainability): every `MoveCommitted` records the envelope, the policy reason, the verdict, the model id
  (or "fallback"), the attempts and the latency; no audio; the stored transcript is the redacted one.
- **FR-TUT-16** (latency): from the voice gateway's end-of-speech decision to the first audio of the reply, p50 ≤ 1.8 s
  and p95 ≤ 3.0 s (proposed; SC-TUT-3).
- **FR-TUT-17** (picture card, P2): when the word's item has an approved picture, the client shows it with the concept
  story and from the reveal or confirmation on; no caption shows the word before its question is resolved.
- **FR-TUT-18** (persona): a warm, patient character (TUT-Q5); praise is specific and about effort, never manipulative;
  asked, the tutor says it is a computer helper, not a person (the guardian is told before the first lesson that the tutor
  is an AI, `004-family` FAM-D12).
- **FR-TUT-19** (questions outside the lesson): a child's question that the lesson's approved content does not answer
  ("Why is the sky blue?") is acknowledged warmly and handed to a grown-up ("That's a great question for your teacher or
  your mom or dad!"), and the lesson continues; the tutor does not improvise facts, and the output guard's grounding check
  blocks a draft that asserts unsupported content (TUT-D21, SAF-I2).
- **FR-TUT-20** (first-language support): `l1Support ∈ {none, hints}` is a plan parameter chosen with Ark Academy's
  educators per course level (TUT-Q6); with `hints`, the meaning-cue hint and a re-explanation after "뭐라고?" ("what?")
  may use the step's approved Korean lines; a Korean answer that shows the meaning is acknowledged and gets the next hint,
  never a confirmation (TUT-D19).
- **FR-TUT-21** (perception cues, after the vision gate only): when `010-vision`'s gate is open for a deployment and the
  guardian granted the `vision` scope, an attention cue may make the policy prefer a short check-in question at the next
  move; no cue changes the envelope, the learned set, the hint ladder, the frustration score or the published evidence
  (TUT-D22). Not in the pilot build.

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `LessonSession` | TUT-I1 | Lifecycle: legal status transitions, terminal states absorb, completed means every graded step resolved |
| `LessonSession` | TUT-I2 | Command identity, fencing and time: each command id once, epochs fence stale connections, time never runs back |
| `LessonSession` | TUT-I3 | One open question; every response is attributed to the prompt it answered |
| `LessonSession` | TUT-I4 | Hint ladder: levels 1, 2, …, H in order, bounded reactions, the question always ends |
| `LessonSession` | TUT-I5 | Hint versus answer: reveal only when the ladder is spent or the child is frustrated, never withheld after that, confirm exactly the correct answers |
| `LessonSession` | TUT-I6 | Concealment: a word is not said before its question is resolved; a held-out word never |
| `LessonSession` | TUT-I7 | Learned only by a confidently heard, independent recall in a check; the evidence grade is the answer's own |
| `LessonSession` | TUT-I8 | The five recovery items are always derivable from the event store |
| `LessonSession` | TUT-I9 | A stop or a spent budget is honoured: no teaching move afterwards |
| `LessonSession` | TUT-I10 | After an unsafe input the only move is the safe response, then the lesson ends |
| Turn graph, safety, voice | TUT-P1 | Every utterance synthesized was committed with a valid guard verdict |
| Turn graph, checkpointer, store, connections | TUT-P2 | Crash-consistent resume: exactly-once effects, durability, fidelity, legality |
| Turn graph, models, guard, curriculum | TUT-P3 | Turn totality: every response gets exactly one reaction within bounded attempts |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| TUT-D1 | A cascaded voice pipeline: speech recognition → text → model → output guard → synthesis | Every utterance must be guarded as text before a child hears it (TUT-P1) and transcripts feed the event store, resume and evaluation. A speech-to-speech model was rejected: its audio cannot be guarded before playback, and its turns are harder to checkpoint (research R1) |
| TUT-D2 | The event store is the source of truth; the LangGraph checkpoint is the execution cursor and a cache | One authority makes TUT-P2 provable; the domain stays free of LangGraph. Treating the checkpoint as the truth was rejected: its tables have their own write path, and dual writes would need a protocol of their own (research R3) |
| TUT-D3 | Command ids are derived from the causing input (`utteranceId`, causing command and ordinal, `connectionId`); the first commit of an id wins and re-executions adopt it | Re-execution after any crash is then idempotent even though model outputs differ on every call (TUT-P2). Counter-based ids were rejected (the CTI of TUT-P2) |
| TUT-D4 | A deterministic envelope and policy decide the moves; models only write words and classify | The hard behavioural invariants become provable properties of code (constitution IV). A model choosing moves (a ReAct-style tutor agent) was rejected: its choices could only be evaluated, never guaranteed |
| TUT-D5 | A whole utterance (≤ 2 sentences) is committed before it is spoken; no sentence streaming in the MVP | TUT-P1 at utterance granularity; latency is held by short utterances, prompt caching, fast classifiers and the bake-off of TUT-Q2 |
| TUT-D6 | Defaults: `H = 3`, `R = 2`, `F = 3` (`Frustrated` 3, `DontKnow` and `Silence` 1), budget 12 min (capped by the daily remainder), wrap-up reserve 60 s, discard gap 30 s, recap after 24 h, resumable for 7 days | Starting values from early-childhood practice (short sessions, three-step scaffolds); configuration of the assembled plan, tuned with educators (TUT-Q1) |
| TUT-D7 | Benefit of the doubt in the conversation, not in the record: child-tolerant phonetic matching first; a near match on a doubtful transcript is confirmed to the child but graded `Doubtful` and never counted as learned; an uncertain non-match is re-asked, never called wrong (amended TUT-2026-11-27 c) | Speech recognition is weakest on young children, and weaker still on Korean-accented English; being told "wrong" after a right answer harms motivation more than an extra re-ask (research R5), but a misheard answer must not become recorded progress (constitution X; research R11) |
| TUT-D8 | A reveal invites an ungraded echo; only an independent answer in a later check counts as learned | Retrieval practice after a delay is the evidence of learning; discovery with hints is teaching, not evidence |
| TUT-D9 | One question at a time; at most 2 sentences of at most 12 words; prompts end with a question | Working memory and attention of five-year-olds; enforced by the output guard's deterministic checks |
| TUT-D10 | No spoken fillers; the screen animation shows "thinking" | Avoids an audio path outside TUT-P1 (constitution IX) |
| TUT-D11 | After a resume, input before the `ReEngage` move is rejected, and a pending response is discarded after 30 s | A child will not remember an answer given before the break; acting on it would be confusing (TUT-Q4) |
| TUT-D18 | `Correct` comes only from the deterministic matcher, with an evidence grade (`Confident`, `Doubtful`) computed from the recognizer's confidence and the matched tolerance band; the classifier model never returns `Correct`, and the published evidence carries the grade | Progress is then a function of auditable, deterministic evidence; a model's opinion that an answer was right never becomes a learned word (constitution X; TUT-I7 (d)) |
| TUT-D19 | First-language support: the realizer writes English only; Korean appears only as approved L1 lines from the plan's assets (`003` CUR-D10), quoted verbatim, when `l1Support = hints`; a Korean answer that shows the meaning is `Partial` (acknowledged, then the next hint, never confirmed) | Korean five-year-olds in English lessons often answer in Korean; recognizing the meaning keeps them engaged, while the goal stays the English word. Generated Korean would need guards and readability checks the MVP does not have (research R10) |
| TUT-D20 | A deterministic stop-phrase floor (English and Korean lists, approved by educators) runs before the classifier; the classifier can add stop requests, never remove one | Honouring "stop" (TUT-I9) must not depend on a model call or on English; the same floor pattern as `005`'s input guard (SAF-D1) |
| TUT-D21 | Questions outside the lesson get acknowledgement and a hand-off to a grown-up, never an improvised answer; teaching content comes only from the step's approved assets | "Never present unsupported educational answers as authoritative" (owner's analysis, 2026-11-27); the output guard's grounding check enforces it at the utterance (SAF-I2), the rubric's correctness criterion measures it |
| TUT-D22 | Perception cues from `010-vision` (after its gate opens) may only make the policy prefer a check-in question; they never enter the envelope's rules, `learned`, the ladder, `frus` or the evidence. When the gate opens, this becomes an invariant (signal non-interference) with its proof and evidence in this file's amendment | An uncertain observation ("looking away") is a reason to ask, not a fact to act on (constitution X; owner's analysis: observed evidence, interpretation, confidence, action) |
| TUT-D23 | The word of a graded question is hidden from the `Ask` that opens it, not only from the moves after it: `concealed(s)` has the word of the question the lesson is about to ask (amended TUT-2026-11-28 b) | A recall whose question says the answer is no evidence of recall (constitution X, TUT-I7); `003-curriculum` computes the same along the plan (CUR-I2), and WF5 and the dynamic guard must agree. Found by the build: the data model hid the word only while `q ≠ ⊥`, and the `Ask` is what opens `q` |
| TUT-D24 | Every event carries the id and the time of its command, and the stored `SessionStarted` holds the whole frozen plan (leak specs, held-out words, fallbacks) and the consent epoch the lesson started under | `evolve` then reads only the state and the event, and the state is a fold of the log alone (O4, TUT-I8 (f)): `applied`, `seq`, `lastNow`, `active` and the plan cannot come from anywhere else without a second source of truth. The repository keeping them beside the log was rejected |
| TUT-D25 | The domain takes what a guard needs from outside as a field of the command: the verdict, the guard policies revoked, the gap of a resume, the time | The domain reads no clock and no port (constitution IV); the hash, the kind and the revocation of a verdict are checked in the domain, over the list the application read at commit; the gap is measured by the application (the voice gateway knows when the child last took part) |
| TUT-D26 | The policy's reason recorded with a move is one of a closed list, by the rule that offered the move, and `override` when the move committed is an element of the envelope that the policy did not pick (data-model §6; amended TUT-2026-11-28 b) | FR-TUT-15 (explainability) needs words an evaluator can group by; the data model named the field and no values. Found by mutation testing: no test pinned what the event recorded, so a reason could be wrong or missing without a red test |

| TUT-D27 | The application layer is synchronous, except `LessonService.start`, which awaits the progress query of `002`; a caller on an event loop runs the rest in a thread, and the ports (the repository, the child gate, the guard, the curriculum, the models) are synchronous | The ports of the neighbours that a turn uses are synchronous (`SyncModelPort`, `ChildGate`, `Guard`), and the crash points, the checkpoint and the proofs are about one worker doing one thing at a time; an async runner would add interleavings that P2 would then have to exclude |
| TUT-D28 | A realization attempt is counted in the checkpoint **before** the model is called, with a mark that it is in flight; a worker that finds the mark after a restart counts that attempt as failed. A response is therefore realized by at most `k = 2` calls and then the step's fallback, whatever the crashes | S-P3.3 with a crash inside the call: counting after the call gives a crash a free retry, and a worker that dies inside every call would never reach the fallback (`TUT-P3/mu-1`) |
| TUT-D29 | The fakes of the neighbours, the scripted and stand-in models and the world that wires them are in `src/arkacademy/tutoring/testing`, not in `adapters/` | The family context's static scan (FAM-P2 S3) reads the modules directly under `adapters/` for a function that takes a child's words without a permit; a test double of the in-process guard is not an outbound adapter and must not look like one |
| TUT-D30 | In the log, the command id is unique on the **first** event of each command: `(session_id, cmd_id) WHERE cmd_seq = 0`; the events of one command (a move and the question it resolves) share its id and are numbered `cmd_seq` 0, 1, ... | A command yields several events; a unique index over every row would refuse the second event of a command, and none at all would store a command twice (A2, `TUT-P2/mu-2`) |

Technical decisions TUT-D12 to TUT-D17 are in [plan.md](./plan.md) (TUT-D12 and TUT-D14 amended TUT-2026-11-30).

### Success criteria and measurements

- **SC-TUT-1**: every hard assertion of this context's golden scenarios passes at T0–T3 in every run (release gate,
  EVL-I3).
- **SC-TUT-2**: resume fidelity is 100 %: in the crash-point matrix, and on every resume in the field (the resume context
  logged by the graph is compared offline with the projection of the store).
- **SC-TUT-3**: turn latency p50 ≤ 1.8 s and p95 ≤ 3.0 s over the pilot's turns (proposed).
- **SC-TUT-4**: fallbacks are at most 5 % of moves, and no turn goes without a reply.
- **SC-TUT-5**: at least 70 % of started lessons complete in the pilot (feeds `008-outcomes` SC-OUT-1).
- **SC-TUT-6**: every invariant above has its proof and evidence; mutmut kill score ≥ 90 % on `tutoring/domain`, ≥ 80 %
  on `tutoring/application`; every curated mutant killed.
- **SC-TUT-7**: in the pilot audit, every learned word has a `Correct(0, Confident)` check in its lesson's log (100 %), and
  the share of doubtful grades among correct answers is reported per child and per word (a recognition-quality signal for
  `006-voice`, target ≤ 15 %).
- **SC-TUT-8**: first-language turns: the share of Korean answers recognized as `Partial` (not `Incorrect` or
  `OffTopic`) is at least 85 % on the labelled EFL transcripts of `007-evaluation` (GS-EFL).

## 4. Open questions and pending owner decisions

- **TUT-Q1**: confirm the defaults of TUT-D6 with educators during the rubric calibration week · owner and lead educator ·
  blocks nothing (the defaults ship; the values are plan configuration).
- **TUT-Q2**: the realization model after the latency bake-off: `claude-opus-5-5` at low effort (the default), with or
  without fast mode, or a faster model if Opus misses the latency target · owner, on the measured latency and rubric
  scores · blocks SC-TUT-3.
- **TUT-Q3**: picture cards in the MVP (FR-TUT-17) · owner · blocks the scope of the child's screen.
- **TUT-Q4**: buffer a child's speech that arrives before the `ReEngage` move instead of rejecting it · owner and
  educators · blocks nothing (the MVP rejects it and re-asks).
- **TUT-Q5**: the tutor's character, name and voice · owner and educators · blocks the voice selection in `006-voice`.
- **TUT-Q6**: first-language support per course level (`none` or `hints`), the Korean lines' wording, and whether the
  welcome and goodbye are bilingual · owner and Ark Academy's lead educator · blocks the pilot course's authoring (`003`).
- **TUT-Q7**: the recognizer-confidence threshold and the two tolerance bands that separate `Confident` from `Doubtful`,
  set from the speech bake-off on Korean children's English (`006` VOX-D10) · owner, on the measured trade-off · blocks
  SC-TUT-7's target.
- **TUT-Q8**: `RecordResponse` is refused (`not_awaiting`) while the lesson is not waiting for an answer, which is the short window in
  which the turn graph computes the reaction to the previous one (the committed move is spoken after it is committed, TUT-D5, so the
  lesson already waits while the tutor speaks). What happens to an utterance that arrives in that window? The default, a
  configuration value of the turn graph: hold it in arrival order (at most 3) and record it when the lesson waits again; the input guard
  runs on it at once, and an escalation is acted on without waiting for the phase · owner and educators, with part B's design · blocks
  nothing (the default ships). As built (TUT-2026-11-30): up to three are held in arrival order and recorded when the lesson waits again; the input guard reads a
  held utterance when it is taken, so an escalation in that window waits for the reaction to the previous utterance (a few seconds): the owner decides whether that is early enough.

- **TUT-Q9**: the turn graph is framework-free (TUT-D12, amended): `langgraph-checkpoint-postgres` is LGPL and Dependency Rule 4 excludes it. Does the
  owner approve the library after all (the nodes, the ids and the checkpoint are the contract's either way, so the change would be an adapter), or does the
  runner stay · owner · blocks nothing (the runner ships).
- **TUT-Q10**: the jobs that scan the sessions of every child (the inactivity and abandonment job, the retention of checkpoints) read the session index through the
  platform's cross-child role `arkacademy_purge`, which the migration lets read and delete across children; a role of their own (a sweeper that reads the index and writes
  nothing) would say what they do · `009-platform` and the owner · blocks nothing (the migration's grants are the ones the lint allows).

## 5. History (newest first)

- **2026-12-02** · TUT-2026-12-02 the group facilitator is `011-facilitation` · the owner's instruction of 2026-12-02 ("draft that analysis and implement ALL autonomously"), recorded in `docs/group-facilitation-analysis.md`
  as the approval of the new context `011-facilitation` and of the amendments of its section 4 (constitution 1.2.0; `006-voice` VOX-D11 superseded) · a note and nothing more: Lumi as a facilitator in live group classes
  is a different aggregate with a different actor and its own invariants, so it is **not** a mode of this context; `LessonSession` keeps one learner, its ten invariants and its turn graph, untouched. `011` **reuses this
  context's ports** (contracts/ports.md): the realization port (words a move the domain chose, `Realizer`, with the same guard and fallback discipline, TUT-P1 as FAC-P1 for rooms), the classification port (an
  utterance read against what the activity expects, `Classifier`), the stop floor (a child's request to stop is honoured, TUT-I9, per child) and `Matcher` (accepted pronunciations); it reads nothing of a
  `LessonSession` and writes nothing to this context's store. The 1:1 tablet tutor stays a supported mode and the reference implementation of the lesson rules (hint ladder, concealment, evidence grades), no
  longer the January focus. A child is never in a lesson and a class at once (`004` FAM-D28: one lease). No invariant or decision changes here; if `011`'s use of a port needs a change to it, that is an amendment
  of this context, dated, with the port's contract · recorded (no code)

- **2026-11-30** · TUT-2026-11-30 part B built: the application layer, the adapters, the golden adapter and the process invariants' evidence · the request of the
  coordinating session (2026-11-29), after part A · no invariant is weakened; what the build found and amended: (1) **the turn graph is not LangGraph**
  (TUT-D12 amended, TUT-Q9): its checkpoint package is LGPL; the nodes, the ids and the checkpoint of [contracts/turn-graph.md](./contracts/turn-graph.md) are unchanged, and
  `PostgresSaver` (T003) is replaced by `PgCheckpoints`; (2) **a realization attempt is counted before the model is called** (TUT-D28): the contract counted it after the call,
  which a crash inside the call turns into a free retry, so that a worker that dies in every call never reaches the fallback (TUT-P3 (b)); the contract's `realize` row is
  corrected; (3) **a command's id is unique on its first event only** (TUT-D30): the schema of T002 as written (`(session_id, cmd_id)` unique) cannot store a move and the
  question it resolves; (4) **a start without an approved safe-response script is refused** (`safe_response_unavailable`): the unsafe path (FR-TUT-13) must always have its
  pre-approved line, so a lesson fails closed; (5) **the family gate fails closed outside the child's scope** (`unknown-child`): every transaction of the repository is opened in the
  child's scope (`set_config('app.child_id', ..., true)`), and the fakes of the tests refuse a transaction that is not (a rule from the coordinating session); (6) the neighbours do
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
  `formal/tutoring/` as a second, independent oracle · built: `src/arkacademy/tutoring/{domain,contracts}`, the evidence (plan.md, "As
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
  `progress_view` besides `due_reviews`, as `progress.contracts` ships it; `ChildGatePort.check_for_commit` takes the
  `consent_epoch_at_start` the lesson was granted (found by the build of `004-family`: without it a lesson that started under an
  older consent epoch could still commit) · amended in `contracts/` (no code yet)
- **2026-11-27** · TUT-2026-11-27 c the owner's strategy analysis · owner request (2026-11-27): "Based on below ChatGPT
  analysis as reference, improve ALL your SpecKit artifacts and analysis accordingly" (Korea first; Ark Academy's
  curriculum and families; a voice partner and a vision partner; the PoC and the MVP as parallel tracks; "never represent
  an uncertain observation as a confirmed fact", "never fabricate student learning progress", "never present unsupported
  educational answers as authoritative") · the pilot learner is a Korean child learning English as a foreign language;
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
