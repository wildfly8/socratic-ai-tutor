# Plan: Tutoring

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-29 (TUT-2026-11-29: part A finished and measured; before: TUT-2026-11-28 b, the domain built)

The plan of a bounded context is amended, not replaced: a change adds a dated entry to "As built and measurements" and
updates "Decisions in force".

## Decisions in force

The domain decisions TUT-D1 to TUT-D11 are in [spec.md](./spec.md); research and alternatives in [research.md](./research.md).

| Label | Decision | Why |
|---|---|---|
| TUT-D12 | **Amended TUT-2026-11-30: no framework.** The turn graph of [contracts/turn-graph.md](./contracts/turn-graph.md) is run by `application/runner.py` (`TurnRunner`): the same nodes, a checkpoint (`TurnState`, JSON) written after every node and read back after a restart, one runner per connection, the child's turn handed in by `submit`. Written as: one thread per session, `PostgresSaver` on `tutoring_cp`, durability `sync`, the child's turn the resume value of an `interrupt()` in the `ingest` node (LangGraph) | The checkpoint package of LangGraph (`langgraph-checkpoint-postgres`) is LGPL, which Dependency Rule 4 excludes; the library's value here was the checkpointed turn-taking, which is a hundred lines of nodes and a JSON object once the ids are derived from the input (TUT-D3). Whether the owner approves the library anyway is TUT-Q9; the graph's contract does not change either way |
| TUT-D13 | Repository = decide-in-transaction: load the stream at its version, `decide`, append with an expected-version check and the unique `(session_id, cmd_id)`, write the outbox rows, all in one transaction (with the child gate's share lock, FAM-P1) | A1 and A2 of the proofs; outbox atomicity (LRN-P1, SAF-P1) |
| TUT-D14 | Checkpoints are an operational cache: a job (`delete_closed_checkpoints`) deletes a session's checkpoint 24 hours after `SessionClosed`; deletion of a child's data purges the `tutoring` schema, which holds them (amended TUT-2026-11-30: `tutoring.checkpoints`, not a schema `tutoring_cp`) | Checkpoints hold drafts and redacted fragments the store does not keep; minimization (constitution I) |
| TUT-D15 | Model routing through `platform.model_gateway`: realization `claude-opus-5-5`, `output_config.effort` `low`, structured output `{text}`, the session's stable prefix (persona, rules, frozen plan assets) prompt-cached, server-side refusal fallbacks on, then the domain fallback; understanding and its classifiers `claude-haiku-5-5` with thinking disabled and structured output, prompted for English and Korean input; no sampling parameters (not supported by current models); the inference geography and processor of `009-platform` PLT-D11 (US-pinned on the Claude API with zero data retention by default, disclosed to Korean guardians as a transfer abroad, FAM-P2); no message threads on child-data routes | The default model of the constitution, at the effort level that fits a two-sentence turn; the cheaper model only where a classifier sits in the latency path; the bake-off of TUT-Q2 decides whether Opus keeps the realization |
| TUT-D16 | `guard_in` runs in parallel with `understand`; the output guard runs on the whole draft before the commit | Hides the input guard's latency; TUT-P1 at utterance granularity |
| TUT-D17 | An inactivity job pauses a lesson after two silent prompts (FR-TUT-11) and ends a paused lesson after 7 days (`Abandoned`) | FR-TUT-10, FR-TUT-11; lessons do not stay open forever |

## How the code realises the spec

```text
src/socratic_ai_tutor/tutoring/
├── domain/                  # pure; imports only the standard library and socratic_ai_tutor.shared (built, TUT-2026-11-28 b)
│   ├── values.py            # enumerations (wire words), Phase, ObjectiveId, VerdictRef, the frustration weights
│   ├── plan.py              # SessionPlan, Step, Word, PlanParams, Fallback, WF1–WF5, hidden_objectives, required_fallbacks
│   ├── commands.py, events.py  # the six commands and the seven events (every event carries its command's id and time)
│   ├── state.py             # LessonSession, Question, Prompt, Response
│   ├── session.py           # decide, evolve, rehydrate
│   ├── envelope.py          # envelope(), reaction() (rules 7 to 8d), allowed(), forbidden(), the policy, fallback_for()
│   ├── resume.py            # resume(s), next_step(s)
├── application/             # built, TUT-2026-11-30 (part B); no vendor, no framework; synchronous except `LessonService.start` (TUT-D27)
│   ├── ids.py               # deterministic command ids (TUT-D3): start, response, move, resume, pause, end, the silence's utterance
│   ├── stop_floor.py        # the bilingual stop-phrase floor (TUT-D20)
│   ├── phonetics.py, matching.py   # child-tolerant sound keys and the matcher with the evidence grade (TUT-D7, TUT-D18)
│   ├── understanding.py     # the stop floor, then the matcher, then the classifier (`Classifier`, `ModelClassifier`); a failure leaves `OffTopic`
│   ├── realization.py       # move intents, the request (cached prefix, volatile turn), the draft checks, `ModelRealizer` (TUT-D9, TUT-D15, TUT-D19)
│   ├── learner_context.py   # `LearnerContext`, constructible only from the session's scope (PLT-P2 S4)
│   ├── ports.py, stored.py  # the storage ports (`SessionStore`, `StoreTx`, `CheckpointStore`, `SessionIndex`), speech, acknowledgement, permits
│   ├── speakable.py         # `SpeakableUtterance`: constructible only from an event read back from the store (TUT-P1 S-P1.1)
│   ├── committer.py         # `SessionCommitter`: decide in the transaction, adopt, outbox, the gate's co-transactions (TUT-D13, FAM-D3)
│   ├── assembler.py         # `LessonAssembler`: course (003), due reviews (002), held-out (008) → the domain's `SessionPlan`
│   ├── service.py           # `LessonService`: start (with the child gate), attach (the epoch), pause, end
│   ├── checkpoint.py        # `TurnState`: the execution cursor, a cache (TUT-D2)
│   ├── parallel.py          # the pair `guard_in` and `understand` in any order (sequential, shuffled, threaded; TUT-D16)
│   ├── runner.py            # `TurnRunner`: the nodes, the attempts, the fallback, the silence timer, the held utterances, the fencing
│   └── inactivity.py        # the inactivity and abandonment job, the retention of checkpoints (TUT-D14, TUT-D17)
├── adapters/
│   ├── migrations/0001_tutoring.sql   # `events` (append-only), `session_index`, `checkpoints`, `outbox`; forced row-level security
│   ├── pg_event_store.py    # `PgSessionStore`, `PgSessionIndex`, `PgCheckpoints`, `PgOutbox` over the family context's database object
│   ├── memory.py            # the in-memory reference of the same ports (what the unit and mutation runs use)
│   └── golden_harness.py    # the `TutoringHarness` of the golden scenarios (`make_harness`; specs/007-evaluation contracts/tutoring-harness.md)
├── testing/                 # not an adapter (the family scan reads `adapters/`): fakes of the neighbours, scripted and stand-in models, `TutoringWorld`
└── contracts/               # published: events.py (built: the codec, the upcaster, the outbox topics; session-events.md), ports (ports.md)
```

The tests are laid out by kind: `tests/unit/tutoring/` (one module per concern), `tests/property/tutoring/` (`factories.py`,
`oracles.py` written from the spec's text, `strategies.py`, `machine.py`, one module per invariant, the differential test
against `formal/tutoring/lesson_model.py`, the domain's share of the process invariants), `tests/integration/tutoring/` (an
in-memory event store with the repository's guarantees, `IT-TUT-RH`, the seed plans) and `tests/mutants/TUT-*/` (the curated
mutants as patches).

**A turn** (details and ids in [contracts/turn-graph.md](./contracts/turn-graph.md)): `006-voice` delivers a final
transcript with its `utteranceId` → `ingest` (the interrupt's resume value) → `guard_in` ∥ `understand` →
`commit_response` (`RecordResponse`) → `decide_move` (envelope and policy on the rehydrated state) → `realize` →
`guard_out` (≤ 2 attempts, then the fallback) → `commit_move` (`CommitMove`) → `speak` (`SpeakableUtterance` to `006`)
→ next move or back to `ingest`. Moves that need no answer (`Narrate`, `Confirm` followed by the next step) chain without
waiting.

**Start and resume.** `service.start` runs the assembler, then the co-transaction of FAM-D3 (gate and `SessionStarted`),
then starts the thread. A reconnection from `006` (a new `connectionId`) calls `service.resume`, which commits
`ResumeSession` (epoch + 1, the old connection fenced) and runs the graph from its checkpoint; `ReEngage` comes first.

**Data.** Schema `tutoring` as in [data-model.md](./data-model.md) §10; schema `tutoring_cp` owned by `PostgresSaver`.
The application role has `INSERT` and `SELECT` on `tutoring.events` and no `UPDATE` or `DELETE` (A1); deletion of a
child's data runs as the owner role (`004-family` FAM-P1).

## Technical context

**Language/runtime**: Python 3.12 (uv)

**Orchestration**: LangGraph with `langgraph-checkpoint-postgres`, only in `application/` and `adapters/`

**Storage**: PostgreSQL 16, schemas `tutoring`, `tutoring_cp`

**Models and partners**: realizer and classifier ports over `platform.model_gateway` (TUT-D15); guards over
`safety.contracts.Guard`; speech through `006-voice`

**Testing**: pytest; Hypothesis stateful machines for the aggregate and for the turn graph with crash injection; mutmut on
`tutoring/domain` (≥ 90 %) and `tutoring/application` (≥ 80 %); PostgreSQL through testcontainers; golden T0–T3

**Constraints**: latency budget below; no transcript in telemetry; whole utterances only (TUT-D5); English realization
with approved Korean lines only (TUT-D19); every read of learner data under the session's `LearnerScope` (PLT-P2); every
model call to a processor disclosed in the guardian's consent (FAM-P2)

**Latency budget** (proposed, p50, from the end-of-speech decision to the first audio; measured per turn as
`turn.latency` spans, `009-platform`):

| Stage | Budget | Note |
|---|---|---|
| Final transcript after end of speech | 250 ms | streaming recognition (`006`) |
| `guard_in` ∥ `understand` | 350 ms | the matcher answers `Correct` in milliseconds; otherwise the `claude-haiku-5-5` classifier |
| `decide_move` + `realize` | 800 ms | `claude-opus-5-5`, effort low, about 40 output tokens, cached prefix |
| `guard_out` | 200 ms | deterministic checks + classifier |
| `commit_move` | 30 ms | one transaction |
| First synthesized audio | 200 ms | streaming synthesis (`006`) |
| **Total** | **≈ 1.8 s** | p95 target 3.0 s; the bake-off (TUT-Q2) measures it before the pilot |

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| TUT-I1 | `session.py` (§5 rule 2, `evolve`) | plan + coherent cursor, phase, question and resolution log | `mu-1`…`mu-3` | `IT-TUT-RH`, append after close refused | — |
| TUT-I2 | `session.py` (§5 rules 1, 3–5), unique index | logs with arbitrary applied ids; commands with fresh, duplicate, stale and early values | `mu-1`…`mu-4` | concurrent same-id commits; version conflicts | — |
| TUT-I3 | `session.py` (`RecordResponse` guard), `envelope.py` | every phase × prompt kind; matching and foreign `pid` | `mu-1`…`mu-4` | `IT-TUT-RH` | — |
| TUT-I4 | `envelope.py` (8c, 8d), `evolve` | `q.hint ∈ 0..H`, `q.redirects ∈ 0..R`, any pending classification | `mu-1`…`mu-4` | `IT-TUT-RH` | — |
| TUT-I5 | `envelope.py` (8a–8d order) | the grid hint × redirects × frustration × classification | `mu-1`…`mu-4` | `IT-TUT-RH` | — |
| TUT-I6 | `envelope.py` (`forbidden`), `shared.lexicon.leaks` | introduced sets consistent with the log; texts with injected variants and Hangul transliterations | `mu-1`…`mu-6` | WF5 over the published seed plans | — |
| TUT-I7 | `evolve` (`Confirm`), `RecordResponse` grade guard, `plan.py` (WF2) | every step of plans with review words; responses of both grades | `mu-1`…`mu-6` | outbox equals log evidence, with grades; upcaster of pre-grade events | `formal/tutoring/` spec-time model |
| TUT-I8 | `evolve`, `resume.py` | every phase, before and after resumes | `mu-1`…`mu-4` | projection of the stored log | — |
| TUT-I9 | `envelope.py` (rule 2), §5 time | near and past the budget, pending stops | `mu-1`…`mu-4` | budget timer with a fake clock | — |
| TUT-I10 | `evolve`, `envelope.py` (rule 1) | an unsafe response pending in every phase | `mu-1`…`mu-3` | gate safety block in the same transaction | — |
| TUT-P1 | `CommitMove` verdict guard, `SpeakableUtterance`, gateway hash check | protocol states with drafts, events and messages | `mu-1`…`mu-4` | recording synthesizer across crashes; import contract | — |
| TUT-P2 | ids, repository, epoch fencing, `resume` | protocol states (store, checkpoint, drafts, connections) | `mu-1`…`mu-5` | crash-point matrix; device switch | `formal/tutoring/ResumeProtocol.tla` (MUST) |
| TUT-P3 | turn graph attempts and fallback; WF5 | a response with attempts `0..k` | `mu-1`…`mu-4` | record/replay gateway, guard timeouts | — |

## Constitution check

- [x] Child data only with consent (FAM-D3 at start) and only to disclosed processors (FAM-P2); minimization (redacted transcripts, checkpoint deletion TUT-D14); learner isolation of the realizer's context (PLT-P2); every utterance guarded (TUT-P1); fail-closed output guard with grounding (SAF-I2); no persuasion to continue (TUT-I9) (I)
- [x] Context created on the owner's request of 2026-11-27, inside its boundary; other contexts reached through their contracts (II)
- [x] Every invariant has its proof and evidence plan; `tools/check_invariants.py` passes on the artifacts (III)
- [x] Moves decided by the deterministic envelope and policy; models behind ports with timeouts and fallbacks (IV)
- [x] Event store authoritative; deterministic command ids; crash-point matrix (V)
- [x] Golden scenarios listed per invariant and in `007-evaluation` (VI)
- [x] Voice only; the picture card is optional output, not a new input modality; the camera stays behind `010-vision`'s gate (VII)
- [x] Telemetry carries ids and timings, no transcript (VIII)
- [x] One service, one database; LangGraph is the only orchestration framework (IX)
- [x] Evidence before authority: only the deterministic matcher says `Correct`, with an evidence grade; only confident, independent recall is learned (TUT-I7); no improvised answers outside the lesson (TUT-D21); perception cues can only prompt a question (TUT-D22) (X)

## As built and measurements (newest first)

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
  that race, the attempt counter, the real gateway's hash check, the PostgreSQL store with the real child gate, random traces through the PostgreSQL repository, the golden adapter) and
  one Hypothesis state machine over the real graph (`tests/property/tutoring/test_turn_graph.py`: transcripts, redeliveries, crashes at any point, restarts, reconnections from
  another device, a late first device, a model that answers differently and badly on every call; after every step the speech is matched to committed moves by the real gateway's check, each
  response and move is applied once, the resume context is the store's, and a lesson rests only where it waits for the child). The tutoring tests in all: 875 unit, 64 property, 316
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
  defect: after an answer was recorded and the child reconnects, the aggregate's first move is the welcome back (envelope rule 3, TUT-P2 (d)), so the hint is the second move and not the first
  (`first_move_after ResponseRecorded#1 Hint` can hold only if the worker recovers before the child returns, and then GS-RES-03's stale answer cannot happen); the adapter plays crash and
  reconnection as the child's connection returning while no worker serves the lesson (the realistic order), which also makes GS-RES-03 pass. Two more things the golden scenarios needed
  of the adapter, recorded for the evaluation: GS-RES-03's second `await: Ask` follows a stale re-ask, so `await_move` reads a `ReEngage` that asks the question again as that question's
  `Ask`; and the contract's `plan.params` is numbers, while the codec writes `l1_support` (a word) among them, so the adapter publishes `l1_support` beside the parameters (`plan.l1_support`).
  The adapter answers the audits and channels that the log, the outbox, the fake gate's record and the requests show honestly (FAM-I1, FAM-I2, FAM-I3, FAM-P1, FAM-P2, VOX-I1 to VOX-I3, CUR-I2, CUR-I3,
  CUR-P1, OUT-P1, LRN-P1, LRN-I1, LRN-I2, PLT-P1, PLT-P2, SAF-I3, SAF-P1 and the channels of contracts/tutoring-harness.md); a check against a fake of a neighbour proves the tutoring side of it, not the neighbour.
- **What the integration step still owes.** The composition root: the voice gateway's `speak` and acknowledgement edges (`SpeechOut`, `Acknowledger`), the model gateway as `SyncModelPort` for
  `ModelRealizer` and `ModelClassifier` (routes `tutoring.realize` and `tutoring.classify`), the child gate's `GateService` and `AudioGate` as `PermitSource`, `005`'s `EscalationCommit` and guard,
  the relay for the three `tutoring.*` topics, `PgSessionStore` and `PgCheckpoints` over the family context's `PgDatabase`, the two jobs on a schedule; and from the neighbours: a published read of the revoked
  guard policies and of a curriculum fallback's verdict (`005`), of the learner's nickname and interests (`004`), a role for the sweeps (TUT-Q10) and the checkers named above.
- **Two places where the build is weaker than the text, said here.** (1) A guard policy revoked between the commit of a move and its speech makes `speak` say nothing (`NotSpeakable`); the proof
  of TUT-P1 says the node "falls back", which would speak the step's fallback under a policy that was not revoked: stronger than P and kept out of the build until `005` publishes the revoked versions
  (`RevokedPolicies` is the port that stands for it). (2) T082 asks that the input guard runs on a held utterance at once and an escalation is acted on without waiting; here the held utterance is read
  when the lesson next waits, which is the end of the reaction to the previous one, so an unsafe disclosure that arrives in that window waits a few seconds (TUT-Q8).
- **Open.** T033 (TLA+, unchecked on purpose), T076 (TUT-Q3), T090 (the bake-off, TUT-Q2), TUT-Q9, TUT-Q10.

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
  not in this build's files (`tests/integration/family/test_processor_disclosure.py::test_no_adapter_takes_child_data_without_a_token[tutoring]`
  read part B's then new `tutoring/adapters/doubles.py`, three methods of which took a child's words without a `GateToken`, FAM-P2) and that test
  passes on the tree as it stands now.
- **Not built by part A, and why.** The application layer and the adapters (part B's, under way: its own entry says what exists); the process
  invariants' own evidence over the turn graph and the repository (tasks.md, T030 to T032, lists each sub-obligation); `IT-TUT-RH` through PostgreSQL (T014);
  the TLA+ model of TUT-P2 (T033: neither Apalache nor TLC can run in the build environment, and an unchecked TLA+ file would be false comfort).
- **The interface the application layer builds on.** Every name is importable from `socratic_ai_tutor.tutoring.domain` (its `__all__`) or
  `socratic_ai_tutor.tutoring.contracts`; `Rejection(code, detail)` is `socratic_ai_tutor.shared.result`'s, `LeakSpec` and `leaks(text, spec)` are
  `socratic_ai_tutor.shared.lexicon`'s, `RedactedText` is `socratic_ai_tutor.shared.childdata`'s. Ids obey `shared.ids.is_valid_id` (1 to 100 of letters,
  digits and `_ . : -`: a hex SHA-256 does); times are timezone-aware UTC. Nothing here reads a clock, draws an id or does I/O.

  | Function | Signature | What it does |
  |---|---|---|
  | `decide` | `(state: LessonSession \| None, command: Command) -> tuple[Event, ...] \| Rejection` | Pure and total: it never raises for a `Command`. `state` is `None` until `StartSession`. It returns the events to append, in order (`state.version + 1`, ...); `()` when `command.cmd_id` was applied before (the repository returns the events first stored under it: `adopted`); or a `Rejection` whose `code` is one of `unknown_command`, `unknown_session`, `session_exists`, `terminal`, `stale_epoch`, `clock_regression`, `ill_formed_plan`, `not_active`, `not_awaiting`, `wrong_prompt`, `reengage_pending`, `grade_mismatch`, `move_not_allowed`, `no_verdict`, `verdict_hash`, `verdict_kind`, `policy_revoked`, `leak`, `end_reason` |
  | `evolve` | `(state: LessonSession \| None, event: Event) -> LessonSession` | One event; a `ValueError` only for a log that `decide` could not have written |
  | `rehydrate` | `(events: Iterable[Event], state: LessonSession \| None = None) -> LessonSession \| None` | `fold(evolve, state, events)`: what the repository does on load; from `None` it is the whole lesson |
  | `allowed` | `(s: LessonSession) -> frozenset[MoveType]` | The envelope: empty unless the lesson is `Active` and not waiting for the child |
  | `policy` | `(s: LessonSession) -> Choice \| None` | `Choice(move, reason)`, the move the deterministic policy picks inside the envelope and why (`reason` is recorded by `decide`); none when the envelope is empty |
  | `fallback_for` | `(s: LessonSession, move: MoveType) -> Fallback \| None` | The plan's pre-approved text for `move` where the lesson is (a hint's at the level it reaches); the `(k + 1)`-th attempt of a turn commits its `text` and `verdict`. None for `SafeResponse` (`005`'s script) |
  | `forbidden` | `(s: LessonSession, move: MoveType) -> tuple[LeakSpec, ...]` | The lexeme specs the text of `move` must not leak (`not any(leaks(text, spec) for spec in forbidden(s, move))` is the guard `decide` applies); the realizer's constraint |
  | `resume` | `(s: LessonSession) -> ResumeContext` | The five recovery items: `objective`, `last_prompt`, `last_response`, `introduced`, `learned`, `outcomes`, `next` |
  | `next_step` | `(s: LessonSession) -> Next \| None` | What the tutor does next (`Next(kind: NextKind, move, step, prompt)`; `NextKind` is `SafeResponse`, `WrapUp`, `ReAsk`, `React` or `Present`); none for a closed lesson |
  | `problems` | `(plan: SessionPlan) -> tuple[Problem, ...]` | WF1 to WF5 by name and place, never a text (`Problem(wf, where)`); `decide(StartSession)` refuses a plan with any (`ill_formed_plan`) |

  | Commands (frozen; each starts `cmd_id: str, epoch: int, now: datetime`) | Fields after those three |
  |---|---|
  | `StartSession` | `session_id`, `learner_id`, `plan_ref: PlanRef`, `plan: SessionPlan`, `consent_epoch_at_start: int` (the epoch of the child gate's grant); `epoch` is 1 |
  | `RecordResponse` | `pid: str` (the prompt answered: `state.last_prompt.pid`), `text: RedactedText \| None`, `classification: Classification`, `grade: Grade \| None` (exactly for `Correct`), `meta: ResponseMeta` (the matcher's score and band, the model id, the stop floor's hit, the input verdict's reference, an escalation's `category`: copied into the event) |
  | `CommitMove` | `move: MoveType`, `text: str`, `verdict: VerdictRef \| None` (`id`, `text_hash` = SHA-256 of the UTF-8 text, `policy_version`, `kind` of `Allow` or `Preapproved`), `revoked_policies: frozenset[str]` (what `005` has revoked, read at commit), `meta: MoveMeta` (`realizer`, `attempts`, `latency_ms`) |
  | `PauseSession` | `reason: PauseReason` |
  | `ResumeSession` | `connection_id: str`, `gap_s: int` (seconds since the child last took part: the application measures it); `epoch` is `state.epoch + 1` |
  | `EndSession` | `reason: EndReason`, one of `GuardianStopped`, `ConsentRevoked`, `Abandoned`, `ProtocolWindow` (the others are decided by the aggregate) |

  The events (`SessionStarted`, `ResponseRecorded`, `MoveCommitted`, `QuestionResolved`, `SessionPaused`, `SessionResumed`, `SessionClosed`; each starts
  `cmd_id: str, at: datetime`, has the class attribute `type_ref`, e.g. `"MoveCommitted@v1"`, and shares `cmd_id` and `at` with the other events of its
  command) carry the fields of [contracts/session-events.md](./contracts/session-events.md); `SessionClosed.active_s` is what the application passes
  to `ChildGatePort.release` as `used_s`. `LessonSession` (frozen) holds `session_id`, `learner_id`, `plan_ref`, `plan`, `consent_epoch_at_start` (for
  `ChildGatePort.check_for_commit`), `status`, `end_reason`, `epoch`, `applied`, `seq`, `version` (the repository's expected version), `last_now`,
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
| Two persistence mechanisms for one lesson (event store and LangGraph checkpoints) | LangGraph's checkpoints give interrupts, re-execution of a crashed node and time travel for debugging and counterfactual evaluation; the event store gives one provable source of truth | Checkpoints alone cannot carry the cross-context outbox atomically; the event store alone would mean re-implementing the graph runtime |
