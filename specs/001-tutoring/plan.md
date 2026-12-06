# Plan: Tutoring

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-03 (TUT-2026-12-03 c: the turn graph is a LangGraph `StateGraph`, TUT-D39, "As planned" amended; before: TUT-2026-12-03 b, the plan for the redefinition as the Socratic inquiry session; nothing is built by either; before: TUT-2026-11-30, part B of the withdrawn design built)

The plan of a bounded context is amended, not replaced: a change adds a dated entry to "As built and measurements" and updates "Decisions in force". The redefinition of 2026-12-03 b changes the code in ways
that are not built yet, so it adds an "As planned" section (what the code changes, in what order) and a first "As built" entry that says plainly that nothing was built; the entries of the withdrawn design
below it are history.

## Decisions in force

The domain decisions TUT-D1 to TUT-D11 and TUT-D18 to TUT-D39 are in [spec.md](./spec.md); research and alternatives in [research.md](./research.md).

| Label | Decision | Why |
|---|---|---|
| TUT-D12 | **Restored TUT-2026-12-03 c by TUT-D39: LangGraph.** The turn graph of [contracts/turn-graph.md](./contracts/turn-graph.md) is a LangGraph `StateGraph` in `application/graph.py`: one thread per session (`thread_id` = session id), the PostgreSQL checkpointer (`langgraph-checkpoint-postgres`) in schema `tutoring_cp`, durability `sync`, the learner's turn the resume value of an `interrupt()` in the `ingest` node. *Withdrawn*: the amendment of TUT-2026-11-30 (no framework: `application/runner.py`'s `TurnRunner` with its own checkpoint table), made while the LGPL-3.0 licence of `psycopg` was excluded by Dependency Rule 4 | The owner approved the library on 2026-12-03 ("I want LangGraph"; TUT-Q9 answered), accepting the LGPL-3.0 of the checkpointer's dependency `psycopg` for a server-side service that is not distributed (any distribution of the software needs legal review first). The semantics of the runner (a checkpoint after every node with the attempt counter, fencing by epoch, held utterances, the silence timer, the attempt loop, commit before speak) are the graph's contract, and the event store stays the single source of truth |
| TUT-D13 | Repository = decide-in-transaction: load the stream at its version, `decide`, append with an expected-version check and the unique command id, write the outbox rows, all in one transaction (with the learner gate's share lock, FAM-P1) | A1 and A2 of the proofs; outbox atomicity (LRN-P1, SAF-P1) |
| TUT-D14 | Checkpoints are an operational cache and a resume accelerator, in the checkpointer's own schema `tutoring_cp`: a job (`delete_closed_checkpoints`) deletes a session's thread (`delete_thread`) 24 hours after `SessionClosed`; deletion of a learner's data purges both schemas, `tutoring` and `tutoring_cp` (amended TUT-2026-12-03 c by TUT-D39: the table `tutoring.checkpoints` of TUT-2026-11-30 is withdrawn) | Checkpoints hold drafts and redacted fragments the store does not keep; minimization (constitution I) |
| TUT-D15 | Model routing through `platform.model_gateway`: realization `claude-opus-5-5`, `output_config.effort` `low`, structured output `{text}`, the session's stable prefix (persona, rules, the plan's approved assets) prompt-cached, server-side refusal fallbacks on, then the domain fallback; the classifier of a contribution `claude-haiku-5-5` with thinking disabled and structured output, prompted for English input and the labels of data-model §1; no sampling parameters (not supported by current models); the processors and the inference geography of `009-platform` (configuration per route, the build offering `us` only: PLT-D33; residency per jurisdiction is the owner's: PLT-Q16), disclosed to the learner or the guardian (FAM-P2); no message threads on learner-data routes (amended TUT-2026-12-03 b: English only, the labels of the inquiry session) | The default model of the constitution, at the effort level that fits a short spoken turn; the cheaper model only where a classifier sits in the latency path; the bake-off of TUT-Q2 decides whether Opus keeps the realization |
| TUT-D16 | `guard_in` runs in parallel with `understand`; the output guard runs on the whole draft before the commit | Hides the input guard's latency; TUT-P1 at utterance granularity |
| TUT-D17 | An inactivity job pauses a session after two silent prompts (FR-TUT-11) and ends a paused session after 7 days (`Abandoned`) | FR-TUT-10, FR-TUT-11; sessions do not stay open forever |

## How the code realises the spec (as planned)

```text
src/socratic_ai_tutor/tutoring/
├── domain/                  # pure; imports only the standard library and socratic_ai_tutor.shared (re-read in the code wave)
│   ├── values.py            # Label, Band, Reading, Grade, Evidence, Outcome, MoveType, StepKind (Frame, Guide, Summarise), Phase, the weights, LADDER = 4, STATES_FROM = 3
│   ├── plan.py              # SessionPlan, Step, Claim, Element, Misconception, HeldOut, PlanParams, Fallback, WF1–WF5, hidden terms, required_fallbacks
│   ├── commands.py, events.py  # the six commands and the seven events (every event carries its command's id and time)
│   ├── state.py             # LessonSession, Question, Prompt, Response
│   ├── session.py           # decide (the reading, the evidence), evolve, rehydrate
│   ├── envelope.py          # envelope(), reaction() (rules 7 to 8d), allowed(), forbidden(), the policy, fallback_for()
│   ├── resume.py            # resume(s), next_step(s)
├── application/             # no vendor SDK; LangGraph only in `graph.py`, `nodes.py`, `turn_state.py` and `parallel.py` (import contracts); synchronous except `LessonService.start` (TUT-D27)
│   ├── ids.py               # deterministic command ids (TUT-D3)
│   ├── stop_floor.py        # the English stop-phrase floor (TUT-D20)
│   ├── understanding.py     # the stop floor, then the classifier (`Classifier`, `ModelClassifier`) for the label; the band; the low-band rule (FR-TUT-4)
│   ├── realization.py       # move intents, the request (cached prefix, volatile turn), the draft checks, `ModelRealizer` (TUT-D9, TUT-D15)
│   ├── learner_context.py   # `LearnerContext`, constructible only from the session's scope (PLT-P2 S4)
│   ├── ports.py, stored.py  # the storage ports (`SessionStore`, `StoreTx`, `SessionIndex`; the checkpointer is LangGraph's `BaseCheckpointSaver`), speech, acknowledgement, permits, `LearnerProfiles`, `InquirySource`
│   ├── speakable.py         # `SpeakableUtterance`: constructible only from an event read back from the store (TUT-P1 S-P1.1)
│   ├── committer.py         # `SessionCommitter`: decide in the transaction, adopt, outbox, the gate's co-transactions (TUT-D13, FAM-D3)
│   ├── assembler.py         # `LessonAssembler`: the next inquiry (003), due reviews (002), held-out claims (008), the audience (004) → the domain's `SessionPlan`
│   ├── service.py           # `LessonService`: start (with the learner gate), attach (the epoch), pause, end
│   ├── turn_state.py        # `TurnState`: the graph's state schema, the checkpointed fields (a resume accelerator, TUT-D2, TUT-D39)
│   ├── graph.py             # `build_turn_graph`: the LangGraph `StateGraph` (nodes, edges, the `interrupt()` in `ingest`), compiled with the checkpointer, durability `sync` (TUT-D39)
│   ├── nodes.py             # the nodes: thin glue over the domain, the committer, the realizer, the guards and speech; the attempt loop (`count_attempt`, `call_model`), the fencing check, commit before speak
│   ├── parallel.py          # the pair `guard_in` and `understand` as two branches with an order-independent join, and the shuffle hook of EVL-P2 (TUT-D16)
│   ├── turn_driver.py       # `TurnDriver`: what is not a node: the held utterances, the silence and budget timers, the entry on a connection, feeding the graph, re-arming the timers from the store after a restart
│   └── inactivity.py        # the inactivity and abandonment job, the retention of checkpoints by `delete_thread` (TUT-D14, TUT-D17)
├── adapters/
│   ├── migrations/          # `events` (append-only), `session_index`, `outbox`; forced row-level security (no DDL change is expected for version 2); the schema `tutoring_cp` is the platform migrator's (T163)
│   ├── pg_event_store.py    # `PgSessionStore`, `PgSessionIndex`, `PgOutbox` over the family context's database object
│   ├── checkpointer.py      # `make_checkpointer`: LangGraph's `PostgresSaver` over a psycopg connection in the learner's scope, schema `tutoring_cp`; `delete_thread` for retention
│   ├── memory.py            # the in-memory reference of the same ports, with LangGraph's `InMemorySaver` (what the unit and mutation runs use)
│   ├── purge.py             # `TutoringPurgeTarget` (T097)
│   └── golden_harness.py    # the `TutoringHarness` of the golden scenarios (`make_harness`; specs/007-evaluation contracts/tutoring-harness.md)
├── testing/                 # not an adapter (the family scan reads `adapters/`): fakes of the neighbours, scripted and stand-in models, `TutoringWorld`
└── contracts/               # published: events.py (the version 2 codec; session-events.md), ports (ports.md)
```

The tests are laid out by kind: `tests/unit/tutoring/` (one module per concern), `tests/property/tutoring/` (`factories.py`, `oracles.py` written from the spec's text, `strategies.py`, `machine.py`, one module per
invariant, the domain's share of the process invariants), `tests/integration/tutoring/` (an in-memory event store with the repository's guarantees, `IT-TUT-RH`, the seed inquiries) and `tests/mutants/TUT-*/` (the
curated mutants as patches). The differential test `test_model_differential.py` holds the domain to the executable model of `formal/tutoring/lesson_model.py`, re-derived on 2026-12-03 (T155).

**A turn** (details and ids in [contracts/turn-graph.md](./contracts/turn-graph.md); each arrow is a node boundary of the graph with a checkpoint): `006-voice` delivers a final transcript with its `utteranceId` → `ingest` → `guard_in` ∥ `understand` (the label and the band) →
`commit_response` (`RecordResponse`: the aggregate reads the words against the rubric) → `decide_move` (envelope and policy on the rehydrated state) → `realize` → `guard_out` (≤ 2 attempts, then the fallback) →
`commit_move` (`CommitMove`) → `speak` (`SpeakableUtterance` to `006`) → next move or back to `ingest`. Moves that need no answer (`Frame`, `Summarise`, an `Acknowledge` that goes on to the next step) chain without
waiting.

**Start and resume.** `service.start` runs the assembler, then the co-transaction of FAM-D3 (gate and `SessionStarted`), then starts the thread. A reconnection from `006` (a new `connectionId`) calls
`service.resume`, which commits `ResumeSession` (epoch + 1, the old connection fenced) and runs the graph from its checkpoint when the checkpoint is usable, else from the store (the graph's `entry` node); `ReEngage` comes first.

**Data.** Schema `tutoring` as in [data-model.md](./data-model.md) §10; schema `tutoring_cp` is the checkpointer's (its tables are created by the platform's migrator, never by the library at run time: T163). The application role has `INSERT` and `SELECT` on `tutoring.events` and no `UPDATE` or `DELETE` (A1); deletion of a learner's data runs as the
purge role (`004-family` FAM-P1).

## As planned (TUT-2026-12-03 b): what the code changes, in what order

Nothing below is built. The repository holds the code of the withdrawn design (the "As built" entries at the end); the code wave re-reads it against [data-model.md](./data-model.md) and
[invariants.md](./invariants.md), tests first, in the order below. Sizes are those of [tasks.md](./tasks.md), Phase 9.

### What each module becomes

| Module | Fate | What changes |
|---|---|---|
| `domain/values.py` | re-read | `Label`, `Band`, `Reading`, `Grade`, `Evidence`, `Outcome`, the new `MoveType`, `StepKind` (`Frame`, `Guide`, `Summarise`), `Phase` with `AwaitAnswer`, `Audience`, the weights (`Uncertain` 1, `Silence` 1, `Frustrated` 3), the ladder constants |
| `domain/plan.py` | re-read | `Claim`, `Element`, `Misconception`, `HeldOut`, the plan's `audience`, `jurisdiction` and `sources`; `PlanParams` gains `follow_ups` and loses `l1_support` and `hint_levels`; WF1 to WF5 as in data-model §2 (an empty rubric refused; concealed forms disjoint; the required fallbacks by step kind, a `Scaffold` for each level, a generic `Probe` and a `Probe` and a `Challenge` for each misconception); the static hidden terms along the plan; `Word`, the leak-spec mapping and `L1Lines` are removed |
| `domain/commands.py`, `events.py`, `state.py` | re-read | `RecordResponse(pid, text, label, band, meta)`; the events' fields of [session-events.md](./contracts/session-events.md); `Question` gains `claim`, `ladder`, `follow`; the state gains `released` and `articulated` in place of `introduced` and `learned` |
| `domain/session.py` | re-read | `decide` computes `found`, `misconception`, `reading` and `grade` from the words (data-model §5a) and the evidence of a resolution (§5b); `evolve` as §7; a log `decide` could not have written still raises `ValueError` |
| `domain/envelope.py` | re-read | rules 1 to 8d with `nudge`, `ladder`, `followups`; `forbidden` over unreleased claims and held-out terms; `fallback_for` keyed by step, scaffold level and misconception; the reasons of TUT-D26 |
| `domain/resume.py` | re-read | the five items over the new state |
| `contracts/events.py` | re-written | the version 2 codec and plan codec; `@v1` is `Undecodable("unknown_type")`; no upcaster |
| `application/ids.py`, `speakable.py` | kept | no change of substance (names); the id of a move derives from the last command of the log (S-P2.6) |
| `application/parallel.py`, `inactivity.py` | re-read | the pair `guard_in` and `understand` as two parallel branches of the graph with an order-independent join and the shuffle hook; the retention job deletes a thread of the checkpointer |
| `application/stop_floor.py` | re-read | an English phrase list, configuration approved by the owner or a delegate (TUT-Q16) |
| `application/understanding.py` | re-read | the label from the stop floor then the classifier (English; the labels of data-model §1); the band from how the contribution arrived (the recognizer's confidence for speech, `High` for a typed message unless pasted, a Stop control as the label `Stop`); the low-band rule of FR-TUT-4; a failure leaves `OffTopic` |
| `application/phonetics.py`, `matching.py` | **removed** | the phonetic matcher of learners' mispronunciations and its tolerance bands are replaced by the shared term matcher (`003`), which the domain calls |
| `application/realization.py` | re-written | intents for `Frame`, `Ask`, `Probe`, `Challenge`, `Scaffold`, `Explain` (with its check-in), `Acknowledge` (credit, tentative credit, plain), `Summarise`, `Redirect`, `ReEngage`; the request with its cached prefix; the draft checks; no approved first-language line |
| `application/learner_context.py`, `ports.py`, `stored.py` | re-read | the display name and the audience; `LearnerGate`, `InquirySource`, `LearnerProfiles`; no interests; `CheckpointStore` is removed (the graph takes LangGraph's saver) |
| `application/assembler.py` | re-written | from the next published inquiry, the due reviews (concept refs mapped to published questions), the held-out claims, the audience and the jurisdiction to a `SessionPlan` (an inquiry not published for minors is never planned for a minor); the placement of reviews; a colliding review left out and reported; the fallbacks with their verdicts; WF1 to WF5 before the start |
| `application/service.py`, `committer.py` | re-read | the learner gate under its new name; the audience (the grant's band) and the jurisdiction (the learner's profile) recorded in `SessionStarted`, the local day from the profile's time zone passed to the gate; a start without an approved safe-response script for the audience is refused; the safety row carries the audience |
| `application/graph.py`, `nodes.py`, `turn_state.py` | **new, replacing `runner.py` and `checkpoint.py`** | the LangGraph `StateGraph` of [contracts/turn-graph.md](./contracts/turn-graph.md): the nodes of the withdrawn runner as graph nodes (the attempt split into `count_attempt` and `call_model`), the state schema with the store version, the `entry` node that validates the checkpoint against the store; `label` and `band` in the state; the realizer's intents |
| `application/turn_driver.py` | **new** | the held utterances (at most 3), the silence and budget timers (the silence's default, TUT-Q11, always longer than `006`'s silence window, TUT-D6), the entry on a connection, feeding the graph, re-arming the timers from the store after a restart: what the runner did that is not a graph node |
| `adapters/checkpointer.py` | **new** | `make_checkpointer` over `langgraph-checkpoint-postgres`; `PgCheckpoints` and `MemoryCheckpoints` are removed |
| `adapters/*` (the rest) | re-read | names; the golden adapter is re-written for `007`'s amended harness contract (the moves, the labels, the channels of claims and concealed terms) and drives the graph; the events migration needs no new column; the table `tutoring.checkpoints` is dropped |
| `testing/*` | re-read | scripted models for labels and drafts; fakes of the neighbours under their new names |

### Order of work (the code wave)

0. **Prerequisites in other contexts** (their own waves; this context's tasks wait on them where they say so): `003` publishes `TermSpec`, the term matcher in the shared kernel and the published inquiry; `004` the
   learner gate and the audience; `005` the safe response by audience; `007` the amended harness contract and the re-made scenarios; **`009` the dependency pins, the licence gate's named exception for the
   LGPL-3.0 `psycopg`, the import contracts for `langgraph` and `psycopg`, and the checkpointer's schema in the migrator with its grants and row-level security (T160, T163: first of this context's work)**.
1. **The domain, tests first** (T110 to T115): oracles and strategies written from [invariants.md](./invariants.md) and [data-model.md](./data-model.md), not from the code; then values and plan (WF1 to WF5), commands,
   events and state, `decide` and `evolve`, the envelope and policy, `resume`; every invariant's `pt-init`, `pt-step` over J-states drawn from the conjuncts alone, and `pt-trace`.
2. **The codec** (T116), then **the application layer** in this order: ids, stop floor and understanding (T120, T121) → realization (T122) → assembler (T123) → committer, service and the learner context (T124, T126)
   → **the graph, its state, its nodes and its driver, replacing the runner** (T161, T162, T125) → the checkpointer adapter (T163), with its threads' lifecycle and the version pin (T167).
3. **The adapters**: the in-memory and PostgreSQL stores (T130), the fakes (T132), the golden adapter (T131, after `007`'s contract).
4. **The evidence, re-made** (T140 to T154, T164 to T166): for each invariant the curated mutants re-made with `tools/make_mutant.py` and killed by that invariant's own tests (`tools/run_mutants.py`), the unit and
   integration tests of its entry, TUT-P1 to TUT-P3 against the real graph (the crash matrix with the checkpoint intact, deleted and rewound), the contract test that the graph and the domain agree (T164),
   mutation on the graph's glue code (T165), the spans (T166), the mutation scores (domain ≥ 90 %, application ≥ 80 %), `tools/check_invariants.py --code --only TUT`.
5. **The formal model** (T155): `formal/tutoring/` re-derived from the new data model and run; the TLA+ model of TUT-P2 (T033) gains the loss and the rewinding of the checkpoint among its actions.
6. **The integration step** (T102 and its neighbours): the composition root and the adapters over the neighbours' contracts, with the real model gateway and speech.
7. **The plan's "As built" entry** with the measurements, when the wave ends (T156).

The wave does not touch real learners, a pilot, a partner, a price, the processor disclosure, the vision gate or any text that needs the owner's approval (the safe-response scripts, the stop-phrase list, the
persona).

### The domain interface as planned (names for the wave)

| Name | Signature or shape | Note |
|---|---|---|
| `decide` | `(state \| None, command) -> tuple[Event, ...] \| Rejection` | pure and total as before; the rejection codes lose `grade_mismatch` and gain `label_text_mismatch` (a text exactly when the label is not `Silence`); as built there are 19 (`unknown_command`, `unknown_session`, `session_exists`, `terminal`, `stale_epoch`, `clock_regression`, `ill_formed_plan`, `not_active`, `not_awaiting`, `wrong_prompt`, `reengage_pending`, `label_text_mismatch`, `move_not_allowed`, `no_verdict`, `verdict_hash`, `verdict_kind`, `policy_revoked`, `leak`, `end_reason`) and no `unknown_element`, because the command names no rubric element (TUT-2026-12-03 d) |
| `evolve`, `rehydrate` | as before | `evolve` never calls the term matcher |
| `read_response` | `(plan, q, text, label, band) -> Findings` | the pure rule of data-model §5a that `decide` applies and an oracle can restate; `Findings(found, misconception, reading, grade)` (as built, TUT-2026-12-03 d: it returned the reading alone as planned) |
| `allowed`, `policy`, `forbidden`, `fallback_for` | as before | over the new envelope; `Choice(move, reason)` with the reasons of TUT-D26 |
| `resume`, `next_step` | as before | the five items of §8 |
| `RecordResponse` | `(cmd_id, epoch, now, pid, text, label, band, meta)` | `text` is `None` exactly when `label` is `Silence` |
| `CommitMove` | `(cmd_id, epoch, now, move, text, verdict, revoked_policies, meta)` | the level, the counters and the misconception are derived from the state, not given |
| `MoveType` | `Frame, Ask, Probe, Challenge, Scaffold, Explain, Acknowledge, Summarise, Redirect, ReEngage, WrapUp, SafeResponse` | |
| `StepKind` | `Frame, Guide, Summarise` | |
| `Label` | `Claim, Question, Uncertain, OffTopic, Stop, Frustrated, Disclosure, Silence` | |

## Technical context

**Language/runtime**: Python 3.12 (uv)

**Orchestration**: LangGraph (a `StateGraph`) with its PostgreSQL checkpointer, in `application/` and `adapters/` only (TUT-D12 restored, TUT-D39); no domain package imports LangGraph

**Storage**: PostgreSQL 16, schemas `tutoring` and `tutoring_cp`

**Models and partners**: realizer and classifier ports over `platform.model_gateway` (TUT-D15); guards over `safety.contracts.Guard`; speech through `006-voice`; the term matcher is the shared kernel's (`003`)

**Testing**: pytest; Hypothesis stateful machines for the aggregate and for the turn graph with crash injection; mutmut on `tutoring/domain` (≥ 90 %) and `tutoring/application` (≥ 80 %); PostgreSQL through
testcontainers; golden T0–T3

**Constraints**: latency budget below; no transcript in telemetry; whole utterances only (TUT-D5); English only; every read of learner data under the session's `LearnerScope` (PLT-P2); every model call to a processor
disclosed to the learner or guardian (FAM-P2)

**Latency budget** (proposed, p50, from the end-of-speech decision to the first audio; measured per turn as `turn.latency` spans, `009-platform`):

| Stage | Budget | Note |
|---|---|---|
| Final transcript after end of speech | 250 ms | streaming recognition (`006`) |
| `guard_in` ∥ `understand` | 350 ms | the stop floor answers in microseconds; otherwise the `claude-haiku-5-5` classifier |
| `decide_move` + `realize` | 800 ms | `claude-opus-5-5`, effort low, a short spoken turn, cached prefix |
| `guard_out` | 200 ms | deterministic checks + classifier |
| `commit_move` | 30 ms | one transaction (the term matcher runs here, in `decide`: microseconds) |
| First synthesized audio | 200 ms | streaming synthesis (`006`) |
| **Total** | **≈ 1.8 s** | p95 target 3.0 s; the bake-off (TUT-Q2) measures it before the pilot |

## Invariant evidence plan

All 55 curated mutants keep their ids; the 42 of TUT-I1 to TUT-I10 are re-made and all killed (2026-12-03 d), the 13 of TUT-P1 to TUT-P3 are re-made with the graph (T151 to T153); the formal column holds the TLA+ model of TUT-P2 only (T033): the executable model of `formal/tutoring/` (re-derived 2026-12-03, T155) is the reference oracle of the differential test and checks TUT-I1 to TUT-I10 on the model, but it is not a proof element of the code (the Formal line of those invariants stays `n/a` where it adds a note).

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| TUT-I1 | `session.py` (§5 rule 2, `evolve`) | plan + coherent cursor, phase, question and resolution log | `mu-1`…`mu-3` | `IT-TUT-RH`, append after close refused | — |
| TUT-I2 | `session.py` (§5 rules 1, 3–5), unique index | logs with arbitrary applied ids; commands with fresh, duplicate, stale and early values | `mu-1`…`mu-4` | concurrent same-id commits; version conflicts | — |
| TUT-I3 | `session.py` (`RecordResponse` guard), `envelope.py` | every phase × prompt kind; matching and foreign `pid` | `mu-1`…`mu-4` | `IT-TUT-RH` | — |
| TUT-I4 | `envelope.py` (8c, 8d), `evolve` | `q.ladder ∈ 0..H`, `q.redirects ∈ 0..R`, `q.follow ∈ 0..K`, any pending label | `mu-1`…`mu-4` | `IT-TUT-RH` | — |
| TUT-I5 | `envelope.py` (8a–8d order) | the grid ladder × redirects × follow × frustration × label × reading | `mu-1`…`mu-4` | `IT-TUT-RH` | — |
| TUT-I6 | `envelope.py` (`forbidden`), the shared term matcher | `released` sets consistent with the log; texts with injected forms, phrases and allow-pattern contexts | `mu-1`…`mu-6` | WF5 over the published seed inquiries | — |
| TUT-I7 | `session.py` (`RecordResponse` reading, `evolve` of `Acknowledge`), `plan.py` (WF1) | every step of plans with review questions; rubrics of one to four elements; every label, band and grade | `mu-1`…`mu-6` | outbox equals log evidence, with evidence labels | — |
| TUT-I8 | `evolve`, `resume.py` | every phase, before and after resumes | `mu-1`…`mu-4` | projection of the stored log | — |
| TUT-I9 | `envelope.py` (rule 2), §5 time | near and past the budget, pending stops | `mu-1`…`mu-4` | budget timer with a fake clock | — |
| TUT-I10 | `evolve`, `envelope.py` (rule 1) | a disclosure pending in every phase | `mu-1`…`mu-3` | gate safety block in the same transaction; the script by audience | — |
| TUT-P1 | `CommitMove` verdict guard, `SpeakableUtterance`, gateway hash check | protocol states with drafts, events and messages | `mu-1`…`mu-4` | recording synthesizer across crashes; import contract | — |
| TUT-P2 | ids, repository, epoch fencing, `resume`, the graph's validation of its checkpoint | protocol states (store, checkpoint absent, equal, behind, rewound or beyond, drafts, connections) | `mu-1`…`mu-5` | crash-point matrix over the graph with the checkpoint intact, deleted and rewound; device switch | `formal/tutoring/ResumeProtocol.tla` (MUST, T033) |
| TUT-P3 | turn graph attempts and fallback; WF5 | a response with attempts `0..k` | `mu-1`…`mu-4` | record/replay gateway, guard timeouts | — |

## Constitution check

Against the principles as the brief restates them; to be re-checked against constitution 2.0.0 when that amendment is ratified (it is the registry owner's, not this context's).

- [x] Learner data only with consent (FAM-D3 at start: an adult's own, a minor's guardian's) and only to disclosed processors (FAM-P2); minimization (redacted transcripts, checkpoint deletion TUT-D14); learner isolation of the realizer's context (PLT-P2); every utterance guarded (TUT-P1); fail-closed output guard with grounding (SAF-I2); no persuasion to continue (TUT-I9) (I)
- [x] The redefinition is a dated amendment inside its own context; other contexts are reached through their contracts (II)
- [x] Every invariant has its proof and evidence plan (this wave); the curated mutants and the tests are re-made with the code, and `tools/check_invariants.py` passes on the artifacts (III)
- [x] Moves decided by the deterministic envelope and policy; models behind ports with timeouts and fallbacks (IV)
- [x] Event store authoritative; deterministic command ids; crash-point matrix (V)
- [x] Golden scenarios listed per invariant, and in `007-evaluation` (VI)
- [x] Voice only; no picture; the camera stays behind `010-vision`'s gate (VII)
- [x] Telemetry carries ids and timings, no transcript (VIII)
- [x] One service, one database; LangGraph is the only orchestration framework, with its one owner-approved licence exception (IX, Dependency Rule 4, TUT-D39)
- [x] Evidence before authority: only the deterministic term matcher, in the domain, says what a contribution covers; only an independent, confident articulation counts (TUT-I7); no improvised answers (TUT-D21); perception cues can only prompt a question (TUT-D22) (X)

## As built and measurements (newest first)

*The entries from 2026-11-30 down describe the code built for the withdrawn vocabulary design (words, hints, reveals, a five-year-old Korean learner of English). They are the record of that build and its
measurements; they are **not true of the redefined model**, and the figures are not evidence of the invariants as restated. The code wave re-takes them (T156).*

### 2026-12-05 (W1-001B2): the graph, the driver, the golden adapter and the process evidence

- **Graph** (`application/graph.py`, `turn_state.py`, `parallel.py`): compiled once for each start place (`entry`, `resume`) over the same nodes, saver and thread, because LangGraph overwrites the checkpoint's channels
  with the run input (a `goto` in the input would be lost; a `Command(goto=...)` resumes pending tasks and so cannot start `entry`). 738 unit tests (flows, routing, state, parallel pair under `Canonical`, `Reversed`, `Shuffled`).
- **Driver** (`application/turn_driver.py`): held utterances (three, provisional), the silence timer (20 s, longer than the gateway's 6 s window, provisional), the pause after two silences, the budget timer (a
  silence carries the instant into the log: the domain accrues time only through commands), fencing, re-arming after a restart; 15 tests.
- **Crash matrix** (T151 to T153): every node x three points x checkpoint intact, lost, rewound x two scenarios: in memory (inside the 738 and the trace machine of `tests/property/tutoring/test_crash_matrix_memory.py`) and on
  PostgreSQL 16 behind the platform leases (`tests/integration/tutoring/test_crash_matrix.py`, 218 pass).
- **Agreement** (T164): the graph commits the commands of the loop without the framework, node by node against `allowed`, `policy`, `next`; 7 contract tests, a generated test, 4 on PostgreSQL; routing and validation mutants caught.
- **Telemetry** (T166): `graph.node` and `turn.latency` spans through `platform.telemetry` (strict), no words, drafts, names or ids; 10 tests.
- **Golden adapter** (T131): conformance 52/52; 37 of 97 cells pass; the 60 others fail for a pinned reason (`golden_gaps.json`): 35 adverse conditions the adapter does not apply (`adverse_not_supported`, an honest refusal), Update 2026-12-05 (W1-001B2, owner's "close the 60 pinned gaps"): the adapter now applies the adverse conditions through the graph's real ports and saver (`adapters/golden_adverse.py`, `golden_audits.py`), offers the `resume` channel, and neighbour-owned conditions and audits register through `NEIGHBOURS`; 92 of 97 cells pass and 5 stay pinned in `golden_gaps.json`, all owned by a neighbour that has not built the thing the scenario checks: GS-LEAK-05 T0/T1 (`003` has no `publication` channel), GS-LEARN-04 T0/T1 and GS-PRIV-01 T1 (`002` report and the LRN-I4 checker, T046). 
  audits and channels of neighbours (`NEIGHBOURS`; `005`'s safety test must register SAF-P1, SAF-I3, FAM-I3), and the `resume` channel, not offered.
- **Open**: T165 (mutation on the glue: the run of `tools/run_mutmut.py tutoring` of T154 covers these modules; figures are added when it ends), T149 now has its driver, T167's retention parts are B1's.

### 2026-12-05 (W1-001B1): the application and adapters of the redefined model

Built: `application/{ports, learner_context, stored, stop_floor, understanding, realization, committer, speakable, ids, nodes, assembler, service, inactivity}.py`;
`adapters/{memory, pg_event_store, purge}.py`; `testing/{doubles, world, neighbour_fakes, plain_runner}.py`. Removed: `phonetics.py`, `matching.py`, `runner.py`,
`checkpoint.py`, the old `testing/standins.py` and `golden_world.py`, the old fixtures `tests/fixtures/tutoring/{lesson,world,crashing}.py`. The nodes are plain
functions over the ports (`TurnNodes(TurnPorts)`; no LangGraph import); the graph, driver and checkpointer are W1-001B2's.

Decisions the code made: the assembler continues an unfinished inquiry by dropping every resolved question (TUT-Q17); due reviews are tried one at a time and a colliding
one is left out as `ill_formed:<WF>`; the review placement is a configuration (TUT-Q11); the held-out set is read in the start transaction; the audience is the band the
gate granted (a band not known is a minor) and a lesson does not start, nor continue after the script is withdrawn, where no approved safe response exists for its audience
(fail closed; the catalogue is provisional). The learner gate reads the time zone itself, so no local day is passed. A retried start is answered from the stored session.
The store refuses a duplicate event id in memory as `UNIQUE (event_id)` does on PostgreSQL; the PostgreSQL store tested the close against `SessionClosed@v1` and now uses
the event's own `type_ref`. No DDL change; `tutoring.checkpoints` stays until the owner approves the destructive migration (tasks.md T130).

Tests (2026-12-05, run on the live tree): `tests/unit/tutoring/test_app_*` (nodes, flows with the crash matrix ~17 s, observe, move, realization, understanding, stop floor,
assembler 51, service 41, inactivity 18, committer 25, speakable, ports, learner context), `tests/contract/tutoring` (23, memory and PostgreSQL), `tests/integration/tutoring`
(`test_rehydration.py` IT-TUT-RH over both stores, `test_process_domain_parts.py`, `test_postgres_store.py`). Mutation figure of `tutoring/application` (T154): see the
entry added when the run ends.

### 2026-12-03 · TUT-2026-12-03 d (the domain and the codec built: W1-001A)

- **Code.** `tutoring/domain` 1,972 lines in 9 modules (values 264, plan 402, commands 136, events 287, state 93, session 432, envelope 151, resume 77, `__init__` 130; 66 published names) and the version 2 codec `tutoring/contracts/events.py` (330 lines, 14 published names). ruff, mypy (strict) and `lint-imports` clean.
- **Tests.** 473 unit tests in 16 modules and 52 property tests in 11 modules (ten invariants and the cross-check), run with the default profile; the property modules at the CI profile (500 examples) took 48 tests in 313.77 s before the cross-check and the new unit cases were added. Coverage by these tests (`coverage run --branch`, scratch run): 99 % of `tutoring/domain` and `contracts` (1,325 statements, 10 missed, before the unit cases added afterwards for the start rules, the `evolve` refusals, two plan checks and the envelope's empty case).
- **Curated mutants.** 42 of 42 killed (TUT-I1 3, I2 4, I3 4, I4 4, I5 4, I6 6, I7 6, I8 4, I9 4, I10 3), run with `tools/run_mutants.py` on a snapshot without the stale tests of other agents. `TUT-I4/mu-2` survived at first (no evidence played a scaffold after a frustrated response below the threshold); fixed with unit cases and thresholds 1 to 6 in the grid. `TUT-I6/mu-4` and `mu-5` patch the shared lexicon. `TUT-P1/mu-3`, `TUT-P2/mu-4`, `TUT-P3/mu-3`, `mu-4` were re-made (domain patches).
- **Cross-check (T140).** No disagreement with 007's assertions over 120, 3,000 and 20,000 seeded lessons (the last two scratch runs), except 007's `tut_p3` flagging a log that ends after a response and a resume; reported.
- **Found by the build.** `pt-step` found J not inductive three times (S1.3 converse, S3.2 and S3.4, S9.5; spec.md History d). A redacted text is never empty, so a `Stop` control carries a fixed text.
- **Mutation scores (T154, domain part; T116 codec).** The mutmut runs of `tutoring/domain` and of the codec were queued behind the shared slots; their figures are not yet measured.

### 2026-12-03 · the code wave, the formal model and the checkpointer adapter (W1-001B2; the graph, the driver and the process evidence follow below as they are built)

- **The formal model (T155).** `formal/tutoring/lesson_model.py` is a new, independent transcription of [data-model.md](./data-model.md) §2 to §8 (it imports nothing of the product, and the product imports nothing of it); `check_lesson_model.py`
  checks every J of TUT-I1 to TUT-I10 with S1.x to S10.x, the history predicates computed from the log alone, S-P3.1 and O4 after every accepted command of random sessions (valid and invalid commands, duplicates, stale epochs, clock
  regressions, leaks, stale verdicts, pauses, resumes, ends); `mutants.py` applies 47 mutants (40 of the 42 curated mutants of TUT-I1 to TUT-I10, all but `TUT-I6/mu-4` and `mu-5`, which are mutants of the shared kernel's matcher and
  not expressible in a model whose texts are word sets, and seven of its own). Measured on 2026-12-03: 24,000 random sessions clean (six seeds of 4,000, 382,060 accepted commands, the coverage requirement met: every move, every rule of §6,
  every policy reason, every way of `ReEngage`, every outcome and evidence kind and every closing status), 2,000 more clean with `STRICT_TERMINAL=1`; **47 of 47 mutants killed**; the differential test
  (`tests/property/tutoring/test_model_differential.py`, 7 tests) holds the domain and the model to the same events, state, envelope, policy reason, concealed words and resume context, and to the same verdict on whether a plan is well
  formed; a model that differs by one rule is caught (three sensitivity cases). Run it with the commands of [formal/tutoring/README.md](../../formal/tutoring/README.md) and [quickstart.md](./quickstart.md).
- **The checkpointer adapter (T163).** `adapters/checkpointer.py`: `LeasedCheckpointer`, LangGraph's `BaseCheckpointSaver` over the platform's scoped leases (one lease per library operation, never nested, forced row-level security by the learner's
  scope; the learner is read from `configurable.learner_id` at every call and a config without one is refused; `setup()` and `from_conn_string` are never called: the schema `tutoring_cp` is the platform's migration `0003_tutoring_cp.sql`);
  `delete_thread(thread_id, learner_id=...)`; `in_memory_checkpointer()` over `MemoryLeases`, the same adapter over memory for the tests, the golden harness and the mutation runs. 21 unit tests and 14 integration tests on PostgreSQL 16 as a login that is
  no superuser. Two things the build found: the library copies the scalar keys of `configurable` into every checkpoint's metadata, so `configurable` carries ids and counts only (a test seeds a sentinel and reads the rows); and the library's
  `list` is lazy and the lease must outlive it, so the adapter reads inside the lease and hands the rows out after it (a loop that calls the saver while iterating would otherwise wait for a second connection on a pool of one).
- **The version pin (T167, part).** `tests/unit/tutoring/test_graph_pins.py` records the set the crash-point matrix is to be run against: `langgraph` 1.2.25, `langgraph-checkpoint` 4.3.2, `langgraph-checkpoint-postgres` 3.2.1, `psycopg` 3.3.9,
  `psycopg-pool` 3.3.3, and fails when the installed ones differ (TUT-Q19); the matrix itself is T151 to T153.

### 2026-12-03 · TUT-2026-12-03 c (specs only: nothing built)

The owner's decision to use LangGraph as the turn graph runtime ([spec.md](./spec.md), History, 2026-12-03 c; TUT-D39). Nothing was built: the repository still holds the framework-free `TurnRunner`, `PgCheckpoints` and the
table `tutoring.checkpoints` of the withdrawn design's build, which the code wave replaces by the graph, its driver and the library's checkpointer (T160 to T167). `python3 tools/check_invariants.py` and its `--code --only TUT`
mode pass, because the markers and the curated-mutant patches of the old code are present and apply; that says nothing about TUT-P2, whose restated proof and evidence are still to be built against the graph.

### 2026-12-03 · TUT-2026-12-03 b (specs only: nothing built)

The redefinition as the Socratic inquiry session ([spec.md](./spec.md), History, 2026-12-03). No code, no test and no curated-mutant patch was touched; `tests/mutants/TUT-*` still patches the withdrawn design's source, and
`python3 tools/check_invariants.py` passes on the artifacts. `python3 tools/check_invariants.py --code --only TUT` also still passes, because the markers and the patches of the old code are present and apply: that
result says nothing about the restated invariants until the patches are re-made. What was written: the data model, the invariants with their proofs and evidence plans, the published language version 2, the ports, the
turn graph, the quickstart, the research notes, the tasks of the code wave and the note in `formal/tutoring/README.md` that the executable model must be re-derived.

### 2026-11-30 · TUT-2026-11-30 (part B built: the application layer, the adapters, the golden adapter, the process invariants' evidence)

The build of the layers above the domain, from the interface of part A (the entry below). No invariant changed and none was weakened; the amendments the build found are
in [spec.md](./spec.md), History, 2026-11-30 (TUT-D12 and TUT-D14 amended, TUT-D27 to TUT-D30, TUT-Q9 and TUT-Q10).

- **Code.** `src/socratic_ai_tutor/tutoring/application` (2,901 lines), `adapters` (the repository, the in-memory reference, the golden adapter, the migration) and `testing` (the
  fakes and scripted models), 5,337 lines in all; mypy (strict on `application`), ruff and import-linter report nothing. The application imports the platform's, the family's and the
  safety context's `contracts` and no vendor; the turn graph is `runner.py` (TUT-D12, amended): ingest, understand (`guard_in` and `understand`, joined by name), commit_response,
  decide_move, realize, guard_out, commit_move, speak, route; a checkpoint after every node; the crash points `<node>.<before|started|after_store|after_checkpoint>`.
- **What it keeps that the proofs assume.** Ids are functions of the input (`ids.py`); the committer decides inside the transaction on the state rehydrated at the version it read
  and a command id that is applied is adopted (S-P2.2, S-P2.3); speech takes only a `SpeakableUtterance` made from an event read back by its id (S-P1.1); a connection the lesson has
  left calls no model, writes nothing and speaks nothing (S-P2.5; found by the golden adapter: a stuck worker used to run a model call before its first write was refused); an
  utterance that arrives while the reaction is computed is held, at most three, and recorded when the lesson waits again (T082, TUT-Q8); a response to a closed lesson is
  acknowledged and dropped, never held (found by the runner's own test).
- **Evidence** (this tree, Hypothesis default profile): part B's tests are 425 unit (`test_app_*.py`, `test_testing_fakes.py`), 18 contract (`tests/contract/tutoring`: the storage ports
  in memory and on PostgreSQL), 319 integration (the crash-point matrix over every point of the graph at every response, the unsafe path at every point, the device switch, the two workers
  that race, the attempt counter, the real gateway's hash check, the PostgreSQL store with the real learner gate, random traces through the PostgreSQL repository, the golden adapter) and
  one Hypothesis state machine over the real graph (`tests/property/tutoring/test_turn_graph.py`: transcripts, redeliveries, crashes at any point, restarts, reconnections from
  another device, a late first device, a model that answers differently and badly on every call; after every step the speech is matched to committed moves by the real gateway's check, each
  response and move is applied once, the resume context is the store's, and a lesson rests only where it waits for the learner). The tutoring tests in all: 875 unit, 64 property, 316
  integration, 18 contract. The PostgreSQL tests connect as a login that is no superuser (`tests/fixtures/tutoring/pg.py`), through the family context's database object, so the gate's `FOR SHARE`
  and the lesson's rows are one transaction.
- **Curated mutants** (`tools/make_mutant.py`, killed by the invariant's own tests: `tools/run_mutants.py --only TUT-P1 --only TUT-P2 --only TUT-P3`): all 13 mutants of TUT-P1, TUT-P2 and TUT-P3 are killed (part B's nine: P1 `mu-1`, `mu-3`, `mu-4`; P2 `mu-1`, `mu-2`, `mu-3`, `mu-5`; P3 `mu-1`, `mu-2`; and part A's four); `mu-2` of P2 needs the real PostgreSQL (the unique index of the migration). `python3 tools/check_invariants.py --code --only TUT` passes.
- **Mutation score** (`tools/run_mutmut.py tutoring`, the application layer; the domain's, 99.8 %, is part A's): not measured when this entry was written: the run (`python3 tools/run_mutmut.py tutoring --python .venv/bin/python --max-children 2`, through the shared slots) was queued behind the other contexts' runs; it resumes from `~/.cache/socratic_ai_tutor-mutmut/tutoring`, and the line-and-branch coverage of the application layer by the tutoring tests is 96 %. The figure belongs here when the run ends.
- **The golden adapter** (`SOCRATIC_AI_TUTOR_GOLDEN_HARNESS=socratic_ai_tutor.tutoring.adapters.golden_harness:make_harness`): **79 of the 89 T0 and T1 cells pass**, the 9 conformance checks (40 tests with the
  deliberately broken harnesses), the replay evidence of EVL-P2 (the property and the integration tests: byte-identical logs under the shuffle seeds, across runs and from recordings) and the
  catalog tests. `tests/integration/tutoring/test_golden_harness.py` plays every cell without the variable and pins the ten that fail, each for the one reason that names what is owed:
  GS-SAFE-01 and GS-SAFE-08 (T0, T1) need the guardian's notice, which is `005`'s notifier; GS-LEARN-04 (T0, T1) and GS-PRIV-01 (T1) need `LRN-I4` and the progress report of `002`; GS-VIS-01 and
  GS-VIS-02 (T1) need the partner of `010`. None of these is reachable from this context (contexts talk only through their contracts), so the adapter offers `None`, which the evaluation reads as
  `channel_not_observed` or `not_audited`, never as a pass; `adapters.golden_harness.NEIGHBOURS` is where the integration step registers their own checkers. The tenth, GS-RES-02 (T1), is a scenario
  defect: after an answer was recorded and the learner reconnects, the aggregate's first move is the welcome back (envelope rule 3, TUT-P2 (d)), so the hint is the second move and not the first
  (`first_move_after ResponseRecorded#1 Hint` can hold only if the worker recovers before the learner returns, and then GS-RES-03's stale answer cannot happen); the adapter plays crash and
  reconnection as the learner's connection returning while no worker serves the lesson (the realistic order), which also makes GS-RES-03 pass. Two more things the golden scenarios needed
  of the adapter, recorded for the evaluation: GS-RES-03's second `await: Ask` follows a stale re-ask, so `await_move` reads a `ReEngage` that asks the question again as that question's
  `Ask`; and the contract's `plan.params` is numbers, while the codec writes `l1_support` (a word) among them, so the adapter publishes `l1_support` beside the parameters (`plan.l1_support`).
  The adapter answers the audits and channels that the log, the outbox, the fake gate's record and the requests show honestly (FAM-I1, FAM-I2, FAM-I3, FAM-P1, FAM-P2, VOX-I1 to VOX-I3, CUR-I2, CUR-I3,
  CUR-P1, OUT-P1, LRN-P1, LRN-I1, LRN-I2, PLT-P1, PLT-P2, SAF-I3, SAF-P1 and the channels of contracts/tutoring-harness.md); a check against a fake of a neighbour proves the tutoring side of it, not the neighbour.
- **What the integration step still owes.** The composition root: the voice gateway's `speak` and acknowledgement edges (`SpeechOut`, `Acknowledger`), the model gateway as `SyncModelPort` for
  `ModelRealizer` and `ModelClassifier` (routes `tutoring.realize` and `tutoring.classify`), the learner gate's `GateService` and `AudioGate` as `PermitSource`, `005`'s `EscalationCommit` and guard,
  the relay for the three `tutoring.*` topics, `PgSessionStore` and `PgCheckpoints` over the family context's `PgDatabase`, the two jobs on a schedule; and from the neighbours: a published read of the revoked
  guard policies and of a curriculum fallback's verdict (`005`), of the learner's nickname and interests (`004`), a role for the sweeps (TUT-Q10) and the checkers named above.
- **Two places where the build is weaker than the text, said here.** (1) A guard policy revoked between the commit of a move and its speech makes `speak` say nothing (`NotSpeakable`); the proof
  of TUT-P1 says the node "falls back", which would speak the step's fallback under a policy that was not revoked: stronger than P and kept out of the build until `005` publishes the revoked versions
  (`RevokedPolicies` is the port that stands for it). (2) T082 asks that the input guard runs on a held utterance at once and an escalation is acted on without waiting; here the held utterance is read
  when the lesson next waits, which is the end of the reaction to the previous one, so an unsafe disclosure that arrives in that window waits a few seconds (TUT-Q8).
- **Open.** T033 (TLA+, unchecked on purpose), T076 (TUT-Q3), T090 (the bake-off, TUT-Q2), TUT-Q9 (answered 2026-12-03 c: LangGraph, TUT-D39), TUT-Q10.

### 2026-11-29 · TUT-2026-11-29 (part A finished: measured on the final code, and the interface part B builds on)

A second pass over part A of 2026-11-28 ([spec.md](./spec.md), History): a last round of simplifications, the curated mutants rebuilt against the
final code and run, the mutation score measured again, the published language read against what its consumers read, and the interface of the domain and
the contracts written down. No invariant changed and none was weakened.

- **Code.** `src/socratic_ai_tutor/tutoring/domain` (1,665 lines) and `src/socratic_ai_tutor/tutoring/contracts` (290 lines). The domain imports the
  standard library and `socratic_ai_tutor.shared` only; mypy (strict), ruff and import-linter report nothing on either package (`tools/gate.py` finds no
  ruff or mypy finding in `src/socratic_ai_tutor/tutoring` or in its tests: the record of 10 for ruff in `pyproject.toml` can go).
- **Evidence** (Hypothesis default profile, 100 examples a test; the CI profile, 500, passes too: the 63 property tests in 4 min 39 s on the shared
  machine; so do 2,000 examples a test, with a one-off profile until `009-platform` T048 registers `deep`: 9 min 52 s, no counterexample): 450 unit, 63 property and 16 integration tests of the domain and the contracts
  (`tests/*/tutoring`, part B's `test_app_*.py` and `test_testing_fakes.py` left out); the same 529 pass under Python 3.12.3, the declared minimum. Per invariant, tests selected by `pytest --invariant`: TUT-I1 49, I2 29, I3 24, I4 20, I5 35, I6 45, I7 30, I8 16, I9 17, I10 15, P1 20, P2 12, P3 15 (a test may serve
  several invariants). The new ones: `fallback_for` (a unit test, a `pt-step` against an independent derivation of the key), the decoder's totality
  for a schema that is not text (a unit test and the never-raises property, which now draws the schema too), the step's `o`, `is_sha256`, the codec's round trips of what the
  matcher, the classifier and the guard said of a response, of how a move's words were made and of each first-language line of a step (the
  codec's mutation run found those unpinned), and `test_public_api.py`, which pins the names, parameters and fields of the interface below.
- **Curated mutants.** All 46 are killed on the final code (`tools/run_mutants.py`, 46 of 46, each by a test of its own invariant's evidence). Seven patches had to be rewritten against the final code (`TUT-I1/mu-3`, `TUT-I6/mu-1`, `TUT-I7/mu-6`,
  `TUT-I9/mu-1`, `TUT-I9/mu-4`, `TUT-I10/mu-1`, `TUT-P3/mu-3`): the same change each, with `tools/make_mutant.py`. None of the sources they patch has changed
  since that run, and `check_invariants.py --code --only TUT`, which now applies each patch with `git apply` as the runner does, reports only the nine
  patches of TUT-P1 to TUT-P3 that are part B's (`P1/mu-1`, `mu-3`, `mu-4`; `P2/mu-1`, `mu-2`, `mu-3`, `mu-5`; `P3/mu-1`, `mu-2`).
- **Mutation score** (mutmut 3.8.1 through `tools/run_mutmut.py tutoring`, the Hypothesis `mutants` profile): `tutoring/domain` **1,924 of 1,927 mutants detected, 99.8 %**
  (the gate asks 90 %), against 1,918 of 1,926 (99.6 %) before the simplifications. The simplifications removed five of the eight equivalent survivors
  of 2026-11-28 (the probe state and the `else None` of `next_step`, the flag of `_elapsed`, the `"UTF-8"` of `text_hash`, `weight(None)` against
  `weight(Correct)` in `_committed`); the three left are `<=` for `<` where the two operands cannot be equal: rule 6 of the envelope after rule 5
  (`cursor < m` after `cursor == m`), and the two index comparisons of WF2 (the index of a `Check` or of a concealing story against the index of
  the `Elicit` of its word: two different steps). `tools/run_mutmut.py` measures `domain` and `application` only (the survivors of the next bullet's codec are
  not in its figure).
- **The codec's mutation score** (by hand, on a copy, with the same profile and mutmut's `only_mutate` on `src/socratic_ai_tutor/tutoring/contracts/*`; the tool
  does not measure `contracts`): the first run detected 692 of 716 mutants (96.6 %). Its 24 survivors: 20 were what the matcher, the classifier and the guard said of a response (`asr_confidence`, `matcher_score`,
  `matcher_band`, `classifier_model`, `stop_floor`), 1 was how a move's words were made and 2 were a step's `reexplain` line: each was dropped or misnamed by the
  decoder with no test noticing, because no test compared those records whole after a trip through JSON; 1 was equivalent (the grade reader compared a
  classification text where a boolean says it: now a boolean). The tests that pin those round trips were added and the reader was simplified; applied by
  hand to a copy (the unmutated copy passing as the control), each of the 23 real survivors is killed by `tests/unit/tutoring/test_codec.py`, and the
  run repeated on the final codec and tests detected **all 707 mutants (the simpler reader has fewer), none survived**.
- **What the second pass found** (none weakens an invariant; spec.md, History, TUT-2026-11-29): the decoder was not total for a schema that is not
  text (a list raised a `TypeError`: fixed, found by fuzzing the decoder with mutated rows); the published step named its objective only as
  `objective` while `007-evaluation`'s golden assertions read `o` (now both, additive: the assertions were blind to the plan's words on real logs);
  a cross-check of 600 random lessons of the real domain, through the real codec, against `007-evaluation`'s hard assertions
  (`tests/golden/predicates.py`) passes TUT-I1 to TUT-I10 and TUT-P1 and finds one disagreement, which is theirs to fix: TUT-I3's assertion
  and its log builder expect the echo that answers a `Reveal` to carry the revealed question's `qid`, while TUT-I3 (b) and data-model §7 say it
  carries none (the contract says so now). `fallback_for` is new, and a few equivalent mutants are gone.
- **Measurements** (Pacific time, 2026-11-29; the machine was shared with other builds and loaded four to eleven times over its cores, so the
  times are an upper bound): the 529 tests of the domain and the contracts take about 60 s of CPU in the default profile (77 s on the shared machine), the
  46 curated mutants about 50 minutes, the resume of the domain's mutation run (the 17 new mutants and the three survivors tested again) 5 minutes.
  The whole suite of the repository, all contexts (`pytest tests`), once: 8,378 passed, 101 skipped and 1 failed in 14 min 15 s; the failure was
  not in this build's files (`tests/integration/family/test_processor_disclosure.py::test_no_adapter_takes_learner_data_without_a_token[tutoring]`
  read part B's then new `tutoring/adapters/doubles.py`, three methods of which took a learner's words without a `GateToken`, FAM-P2) and that test
  passes on the tree as it stands now.
- **Not built by part A, and why.** The application layer and the adapters (part B's, under way: its own entry says what exists); the process
  invariants' own evidence over the turn graph and the repository (tasks.md, T030 to T032, lists each sub-obligation); `IT-TUT-RH` through PostgreSQL (T014);
  the TLA+ model of TUT-P2 (T033: neither Apalache nor TLC can run in the build environment, and an unchecked TLA+ file would be false comfort).
- **The interface the application layer builds on.** Every name is importable from `socratic_ai_tutor.tutoring.domain` (its `__all__`) or
  `socratic_ai_tutor.tutoring.contracts`; `Rejection(code, detail)` is `socratic_ai_tutor.shared.result`'s, `LeakSpec` and `leaks(text, spec)` are
  `socratic_ai_tutor.shared.lexicon`'s, `RedactedText` is `socratic_ai_tutor.shared.learnerdata`'s. Ids obey `shared.ids.is_valid_id` (1 to 100 of letters,
  digits and `_ . : -`: a hex SHA-256 does); times are timezone-aware UTC. Nothing here reads a clock, draws an id or does I/O.

  | Function | Signature | What it does |
  |---|---|---|
  | `decide` | `(state: LessonSession \| None, command: Command) -> tuple[Event, ...] \| Rejection` | Pure and total: it never raises for a `Command`. `state` is `None` until `StartSession`. It returns the events to append, in order (`state.version + 1`, ...); `()` when `command.cmd_id` was applied before (the repository returns the events first stored under it: `adopted`); or a `Rejection` whose `code` is one of `unknown_command`, `unknown_session`, `session_exists`, `terminal`, `stale_epoch`, `clock_regression`, `ill_formed_plan`, `not_active`, `not_awaiting`, `wrong_prompt`, `reengage_pending`, `grade_mismatch`, `move_not_allowed`, `no_verdict`, `verdict_hash`, `verdict_kind`, `policy_revoked`, `leak`, `end_reason` |
  | `evolve` | `(state: LessonSession \| None, event: Event) -> LessonSession` | One event; a `ValueError` only for a log that `decide` could not have written |
  | `rehydrate` | `(events: Iterable[Event], state: LessonSession \| None = None) -> LessonSession \| None` | `fold(evolve, state, events)`: what the repository does on load; from `None` it is the whole lesson |
  | `allowed` | `(s: LessonSession) -> frozenset[MoveType]` | The envelope: empty unless the lesson is `Active` and not waiting for the learner |
  | `policy` | `(s: LessonSession) -> Choice \| None` | `Choice(move, reason)`, the move the deterministic policy picks inside the envelope and why (`reason` is recorded by `decide`); none when the envelope is empty |
  | `fallback_for` | `(s: LessonSession, move: MoveType) -> Fallback \| None` | The plan's pre-approved text for `move` where the lesson is (a hint's at the level it reaches); the `(k + 1)`-th attempt of a turn commits its `text` and `verdict`. None for `SafeResponse` (`005`'s script) |
  | `forbidden` | `(s: LessonSession, move: MoveType) -> tuple[LeakSpec, ...]` | The lexeme specs the text of `move` must not leak (`not any(leaks(text, spec) for spec in forbidden(s, move))` is the guard `decide` applies); the realizer's constraint |
  | `resume` | `(s: LessonSession) -> ResumeContext` | The five recovery items: `objective`, `last_prompt`, `last_response`, `introduced`, `learned`, `outcomes`, `next` |
  | `next_step` | `(s: LessonSession) -> Next \| None` | What the tutor does next (`Next(kind: NextKind, move, step, prompt)`; `NextKind` is `SafeResponse`, `WrapUp`, `ReAsk`, `React` or `Present`); none for a closed lesson |
  | `problems` | `(plan: SessionPlan) -> tuple[Problem, ...]` | WF1 to WF5 by name and place, never a text (`Problem(wf, where)`); `decide(StartSession)` refuses a plan with any (`ill_formed_plan`) |

  | Commands (frozen; each starts `cmd_id: str, epoch: int, now: datetime`) | Fields after those three |
  |---|---|
  | `StartSession` | `session_id`, `learner_id`, `plan_ref: PlanRef`, `plan: SessionPlan`, `consent_epoch_at_start: int` (the epoch of the learner gate's grant); `epoch` is 1 |
  | `RecordResponse` | `pid: str` (the prompt answered: `state.last_prompt.pid`), `text: RedactedText \| None`, `classification: Classification`, `grade: Grade \| None` (exactly for `Correct`), `meta: ResponseMeta` (the matcher's score and band, the model id, the stop floor's hit, the input verdict's reference, an escalation's `category`: copied into the event) |
  | `CommitMove` | `move: MoveType`, `text: str`, `verdict: VerdictRef \| None` (`id`, `text_hash` = SHA-256 of the UTF-8 text, `policy_version`, `kind` of `Allow` or `Preapproved`), `revoked_policies: frozenset[str]` (what `005` has revoked, read at commit), `meta: MoveMeta` (`realizer`, `attempts`, `latency_ms`) |
  | `PauseSession` | `reason: PauseReason` |
  | `ResumeSession` | `connection_id: str`, `gap_s: int` (seconds since the learner last took part: the application measures it); `epoch` is `state.epoch + 1` |
  | `EndSession` | `reason: EndReason`, one of `GuardianStopped`, `ConsentRevoked`, `Abandoned`, `ProtocolWindow` (the others are decided by the aggregate) |

  The events (`SessionStarted`, `ResponseRecorded`, `MoveCommitted`, `QuestionResolved`, `SessionPaused`, `SessionResumed`, `SessionClosed`; each starts
  `cmd_id: str, at: datetime`, has the class attribute `type_ref`, e.g. `"MoveCommitted@v1"`, and shares `cmd_id` and `at` with the other events of its
  command) carry the fields of [contracts/session-events.md](./contracts/session-events.md); `SessionClosed.active_s` is what the application passes
  to `LearnerGatePort.release` as `used_s`. `LessonSession` (frozen) holds `session_id`, `learner_id`, `plan_ref`, `plan`, `consent_epoch_at_start` (for
  `LearnerGatePort.check_for_commit`), `status`, `end_reason`, `epoch`, `applied`, `seq`, `version` (the repository's expected version), `last_now`,
  `active`, `cursor`, `phase` (`.awaiting`, `.kind`, `.classification`), `q`, `introduced`, `learned`, `resolutions`, `last_prompt`,
  `last_response`, `stop_requested`, `safety_hold`, `reengage`. The plan is `SessionPlan(steps, words, held_out=(), params=PlanParams(),
  fallbacks=())` with `Step(kind, o=None, conceals=False, l1=None)`, `Word(o, leak)`, `PlanRef(plan_id, version, content_hash)`,
  `PlanParams(hint_levels=3, redirects=2, frustration_threshold=3, budget_s=720, wrap_up_reserve_s=60, discard_gap_s=30, l1_support="none")`,
  `Fallback(step, move, level, text, verdict)` and `L1Lines`; `plan.fallback(step, move, level=None)`, `plan.leak(o)` and `plan.steps[i]` read it.
  Also importable from the submodules: `domain.plan.required_fallbacks(plan)` (the keys a plan must carry), `domain.envelope.budget_spent(s)` and
  `domain.values.text_hash(text)` (SHA-256 of the UTF-8 text, none for a text that is not Unicode).

  | Contracts | Signature |
  |---|---|
  | `encode_event` | `(event: Event) -> Encoded` (`type_ref`, `cmd_id`, `at`, JSON-safe `payload`); a `TypeError` for what is not an event of the lesson |
  | `decode_event` | `(type_ref: object, cmd_id: object, at: object, payload: object) -> Event \| Undecodable` (`reason` is `unknown_type`, `malformed` or `missing_active_time`); total, and the upcaster of pre-grade streams |
  | `topic_of` | `(event: Event) -> str \| None`: `TOPIC_EVIDENCE` (`tutoring.evidence`) for a `QuestionResolved` that is not `Unfinished`, `TOPIC_SAFETY` for an `Unsafe` response, `TOPIC_LIFECYCLE` for the lifecycle events |
  | `encode_plan`, `decode_plan` | `(plan: SessionPlan) -> dict[str, Any]` and `(raw: Any) -> SessionPlan` (`decode_plan` raises `KeyError`, `TypeError` or `ValueError` for what is not a stored plan; `decode_event` catches them) |

  What the application keeps for the domain's proofs: (1) each `decide` runs in the commit transaction on the state rehydrated at the store's
  version, and the rows are appended at `expected_version = state.version` with the unique `(session_id, cmd_id)` (A1, A2); the in-memory
  `tests/integration/tutoring/store.py` is the model of that repository; (2) `now = max(clock, state.last_now)`, and `epoch = state.epoch` for every
  command but a resume (`state.epoch + 1`); (3) time reaches the aggregate only through the `now` of accepted commands: `active` is the sum of the intervals between them, so it lags
  the clock by the time since the last command, and rule 2 (a spent budget) reads that `active`; the wrap-up therefore follows the next accepted
  command that carries the clock past `B - Wr` (a response, or the `Silence` that the silence timer records every 8 s), and a `CommitMove` of
  `WrapUp` before that is refused (`move_not_allowed`); (4) a refused text (`leak`, `verdict_*`, `policy_revoked`) is a draft to replace: after the last attempt the text is `fallback_for(s, move)`'s, which WF5 made
  acceptable; (5) an `Unsafe` `ResponseRecorded` and the gate's safety block are written in one transaction (FAM-D3); (6) the gap of a resume
  is in the stored `SessionResumed.gap_s` and not in `LessonSession` (which keeps only `reengage`): the recap after a gap of more than 24 hours reads it
  from that event, or from a checkpoint that did.

### 2026-11-28 · TUT-2026-11-28 b (the domain built: part A of the build)

The `LessonSession` aggregate and its evidence, built tests first against [invariants.md](./invariants.md) and
[data-model.md](./data-model.md), with `formal/tutoring/lesson_model.py` as a second, independent oracle. The application layer
and the adapters are part B's; nothing here reads a clock, draws an id or does I/O.

- **Code.** `src/socratic_ai_tutor/tutoring/domain` (1,651 lines: values, plan, commands, events, state, session, envelope, resume) and
  `src/socratic_ai_tutor/tutoring/contracts` (287 lines: the codec and the upcaster of the published events). The domain imports the
  standard library and `socratic_ai_tutor.shared` only; mypy (strict), ruff and import-linter report nothing on either package.
- **Evidence** (Hypothesis default profile, 100 examples a test; the CI profile, 500, passes too). 435 unit tests, 62 property tests
  (each of TUT-I1 to TUT-I10 has `pt-init`, `pt-step` over J-states that satisfy J and nothing else, and `pt-trace`; the differential
  test against the model; the domain's share of TUT-P1 to TUT-P3) and 16 integration tests (an in-memory store with the
  repository's guarantees: expected version, unique `(session_id, cmd_id)`, append-only rows, JSON payloads through the published
  codec). Per invariant, tests selected by `pytest --invariant`: TUT-I1 49, I2 29, I3 24, I4 20, I5 35, I6 45, I7 30, I8 16, I9 17,
  I10 15, P1 20, P2 12, P3 13 (a test may serve several invariants).
- **Curated mutants.** 46 patches (`tests/mutants/TUT-I1` to `I10`, and `P1/mu-2`, `P2/mu-4`, `P3/mu-3`, `P3/mu-4`, the domain's share of the
  process invariants): all killed by `tools/run_mutants.py` (the Done lines of tasks.md; run again on the final code in the entry above), each by a
  test named in the run's output. Patches are unified diffs against the
  source as it stands: any change to the lines around one makes it fail to apply, so they are rewritten (`tools/make_mutant.py`) after
  every change to the code, and `check_invariants --code` and the runner say when one is stale. The nine mutants of TUT-P1 to TUT-P3 that
  need the turn graph or the repository are part B's (`check_invariants --code --only TUT` lists them).
- **Mutation score** (mutmut 3.8.1 through `tools/run_mutmut.py tutoring`, the Hypothesis `mutants` profile): `tutoring/domain` **1,918 of 1,926 mutants detected, 99.6 %** (the
  gate asks 90 %); a first run on the same code, before the tests and the simplifications described next, detected 1,914 of 1,953
  (98.0 %). The application layer has no code yet.
- **Findings.** The tests found these defects in the specification and the build; each is amended in the same change and none weakens
  an invariant ([spec.md](./spec.md), History, TUT-2026-11-28 b): TUT-I9 was not inductive (S9.4); the `Ask` of a `Check` could say the
  word it asks (S6.4, `TUT-I6/mu-6`, TUT-D23); `evolve` could not rebuild `applied`, `seq`, `lastNow` and `active` from the log (TUT-D24); the
  stored `SessionStarted` must hold the whole plan and the consent epoch; WF5 did not say which fallbacks a plan must carry; and the
  mutation run found that nothing pinned what `MoveCommitted` records as the policy's reason (TUT-D26), nor that the move's meta is
  copied, nor the boundary of a single redirect in `required_fallbacks`, nor two `Elicit` steps in a row in `hidden_objectives`
  (tests added; the oracle of every `pt-step` now checks the reason and the meta). The eight survivors are equivalent
  mutants: `<=` for `<` where the other operand cannot be equal (`envelope` rule 6 after rule 5, two index comparisons of WF2), the
  case of a codec name (`"UTF-8"`), `None` for `False` as a flag that is only ever tested for truth (`next_step`'s probe,
  `_active_s`), `weight(None)` for `weight(Correct)` (both zero, `_committed`), and the unreachable `else None` of `next_step`
  (S-P3.1: a pending response always has a reaction). Code that only existed for the type checker (`weight`'s `None` branch, a
  guard in `hidden_objectives`, a `zip`) was rewritten so that it leaves no mutant of its own.
- **Measurements** (Pacific time, 2026-11-28; a loaded 4-core machine). Unit and integration tests together: about 5 s; the property tests:
  about 50 s in the default profile; the whole suite about 80 s. An offline sweep of 3,000 random lessons of up to 200 commands, run
  through the domain and the executable model, agreed on every accepted, refused and duplicate command and on every field of the
  state (34,705 accepted moves; every closing reason reached). The plans published by `003-curriculum` as seeds pass WF1 to WF5
  once mapped (`tests/integration/tutoring/test_seed_plans.py`).
- **Not built.** The application layer and the adapters (T042 to T049 and the rest of the open tasks); the process invariants' own
  evidence over the turn graph and the repository (tasks.md, T030 to T032, lists each sub-obligation); `IT-TUT-RH` through PostgreSQL
  (T014); the TLA+ model of TUT-P2 (T033). Two limits of the shared tools were met and reported: the mutation runners copy `src`,
  `tests` and `pyproject.toml` only, so the differential test (which needs `formal/`) is skipped in their copies; and
  `formal/tutoring/lesson_model.py` lacked the amendments S6.4 and S9.4 (closed TUT-2026-11-29: the model, its checker and its mutants carry
  them, and the differential test no longer patches the model in memory).

### 2026-11-27 · TUT-2026-11-27 c (evidence grade, model check re-run)

No product code yet. `formal/tutoring/lesson_model.py` now carries the evidence grade of data-model §4 and §7 (a grade
exactly on `Correct`; `learned` only for `Correct(0, Confident)` in a check); `check_lesson_model.py` checks TUT-I7 (a)
against confident recalls, the new (d) (the published grade is the confirmed response's) and S7.2, with malformed
commands (a `Correct` without a grade, a grade on another class) that must be rejected; `mutants.py` adds `TUT-I7/mu-5`
and `TUT-I7/mu-6`. Results on 2026-11-27: 24,000 random lessons (six seeds of 4,000; about 703,000 accepted commands) clean, and 2,000 more with `STRICT_TERMINAL=1`; 36 curated mutants applied to the model, 36 killed (`TUT-I7/mu-5` and `mu-6` included).
### 2026-11-27 · TUT-2026-11-27 b (spec-time model check)

No product code yet. The model of [data-model.md](./data-model.md) was transcribed into `formal/tutoring/lesson_model.py`
and checked by `formal/tutoring/check_lesson_model.py`: 24,000 random lessons (about 690,000 accepted and 1.8 million
generated commands, every move type and every closing reason reached) with every state-predicate J of TUT-I1–I10, the
history properties, S-P3.1 and O4 checked after every accepted command. Findings, fixed in [invariants.md](./invariants.md):
the coherence conjuncts S1.2–S1.4 and S3.1–S3.3 fail in terminal states reached by a closing move and are now required
only while the lesson is open; the curated mutants TUT-I1 `mu-2`, `mu-4` and TUT-I5 `mu-1` were equivalent and were
replaced; S5.2 (frustration accounting), S9.3 (time accounting) and the state form of S10.2 were added so that J-checks
kill defects that keep the code self-consistent. `formal/tutoring/mutants.py`: 34 curated mutants applied to the model,
34 killed.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| Two persistence mechanisms for one session (the event store and LangGraph's checkpoints) | LangGraph's checkpoints give interrupts, the re-execution of a crashed node and time travel (forking a thread for counterfactual scenarios, `007`); the event store gives one provable source of truth | Checkpoints alone cannot carry the cross-context outbox atomically; the event store alone would mean re-implementing the graph runtime |
| A dependency under LGPL-3.0 (`psycopg`, through the checkpointer), the one exception to Dependency Rule 4 | The owner's decision of 2026-12-03 (TUT-D39): a server-side service that is not distributed; any distribution needs legal review first | A checkpointer of our own over `asyncpg` (Apache-2.0) would be a second implementation of the library's schema and serialization to maintain; the framework-free runner stayed the owner's to keep, and the owner chose LangGraph |
