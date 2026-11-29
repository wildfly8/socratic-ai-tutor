# Plan: Tutoring

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-28 (TUT-2026-11-28 b: the domain built)

The plan of a bounded context is amended, not replaced: a change adds a dated entry to "As built and measurements" and
updates "Decisions in force".

## Decisions in force

The domain decisions TUT-D1 to TUT-D11 are in [spec.md](./spec.md); research and alternatives in [research.md](./research.md).

| Label | Decision | Why |
|---|---|---|
| TUT-D12 | LangGraph `StateGraph`, one thread per session (`thread_id` = session id), `PostgresSaver` (`langgraph-checkpoint-postgres`) on schema `tutoring_cp`, durability `sync`; the child's turn is the resume value of an `interrupt()` in the `ingest` node | Checkpointed turn-taking with the library's own interrupt mechanism; `sync` narrows the window between a node's effects and its checkpoint (the proofs do not rely on it: TUT-P2 holds with any durability) |
| TUT-D13 | Repository = decide-in-transaction: load the stream at its version, `decide`, append with an expected-version check and the unique `(session_id, cmd_id)`, write the outbox rows, all in one transaction (with the child gate's share lock, FAM-P1) | A1 and A2 of the proofs; outbox atomicity (LRN-P1, SAF-P1) |
| TUT-D14 | Checkpoints are an operational cache: a job deletes a session's thread (`delete_thread`) 24 hours after `SessionClosed`; deletion of a child's data purges `tutoring` and `tutoring_cp` | Checkpoints hold drafts and unredacted fragments the store does not keep; minimization (constitution I) |
| TUT-D15 | Model routing through `platform.model_gateway`: realization `claude-opus-5-5`, `output_config.effort` `low`, structured output `{text}`, the session's stable prefix (persona, rules, frozen plan assets) prompt-cached, server-side refusal fallbacks on, then the domain fallback; understanding and its classifiers `claude-haiku-5-5` with thinking disabled and structured output, prompted for English and Korean input; no sampling parameters (not supported by current models); the inference geography and processor of `009-platform` PLT-D11 (US-pinned on the Claude API with zero data retention by default, disclosed to Korean guardians as a transfer abroad, FAM-P2); no message threads on child-data routes | The default model of the constitution, at the effort level that fits a two-sentence turn; the cheaper model only where a classifier sits in the latency path; the bake-off of TUT-Q2 decides whether Opus keeps the realization |
| TUT-D16 | `guard_in` runs in parallel with `understand`; the output guard runs on the whole draft before the commit | Hides the input guard's latency; TUT-P1 at utterance granularity |
| TUT-D17 | An inactivity job pauses a lesson after two silent prompts (FR-TUT-11) and ends a paused lesson after 7 days (`Abandoned`) | FR-TUT-10, FR-TUT-11; lessons do not stay open forever |

## How the code realises the spec

```text
src/arkacademy/tutoring/
├── domain/                  # pure; imports only the standard library and arkacademy.shared (built, TUT-2026-11-28 b)
│   ├── values.py            # enumerations (wire words), Phase, ObjectiveId, VerdictRef, the frustration weights
│   ├── plan.py              # SessionPlan, Step, Word, PlanParams, Fallback, WF1–WF5, hidden_objectives, required_fallbacks
│   ├── commands.py, events.py  # the six commands and the seven events (every event carries its command's id and time)
│   ├── state.py             # LessonSession, Question, Prompt, Response
│   ├── session.py           # decide, evolve, rehydrate
│   ├── envelope.py          # envelope(), allowed(), forbidden(), the policy
│   ├── resume.py            # resume(s), next_step(s)
├── application/
│   ├── service.py           # start, pause, resume, end (child-gate co-transactions, FAM-D3)
│   ├── assembler.py         # LessonAssembler: course (003), due reviews (002), held-out (008) → SessionPlan
│   ├── ids.py               # deterministic command ids (TUT-D3)
│   ├── stop_floor.py        # the bilingual stop-phrase floor (TUT-D20)
│   ├── turn_graph.py        # the LangGraph graph of contracts/turn-graph.md
│   ├── understanding.py     # matcher (lexeme variants, child and Korean-transfer pronunciations, evidence grade) + classifier port
│   └── realization.py       # move intents, prompt assembly, schema, attempts, fallback selection
├── adapters/
│   ├── pg_event_store.py    # TUT-D13
│   ├── pg_outbox.py
│   ├── checkpointer.py      # PostgresSaver on tutoring_cp (TUT-D12), thread deletion job (TUT-D14)
│   ├── realizer_claude.py   # Realizer port over platform.model_gateway
│   └── classifier_claude.py # Classifier port over platform.model_gateway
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

### 2026-11-28 · TUT-2026-11-28 b (the domain built: part A of the build)

The `LessonSession` aggregate and its evidence, built tests first against [invariants.md](./invariants.md) and
[data-model.md](./data-model.md), with `formal/tutoring/lesson_model.py` as a second, independent oracle. The application layer
and the adapters are part B's; nothing here reads a clock, draws an id or does I/O.

- **Code.** `src/arkacademy/tutoring/domain` (1,651 lines: values, plan, commands, events, state, session, envelope, resume) and
  `src/arkacademy/tutoring/contracts` (287 lines: the codec and the upcaster of the published events). The domain imports the
  standard library and `arkacademy.shared` only; mypy (strict), ruff and import-linter report nothing on either package.
- **Evidence** (Hypothesis default profile, 100 examples a test; the CI profile, 500, passes too). 435 unit tests, 62 property tests
  (each of TUT-I1 to TUT-I10 has `pt-init`, `pt-step` over J-states that satisfy J and nothing else, and `pt-trace`; the differential
  test against the model; the domain's share of TUT-P1 to TUT-P3) and 16 integration tests (an in-memory store with the
  repository's guarantees: expected version, unique `(session_id, cmd_id)`, append-only rows, JSON payloads through the published
  codec). Per invariant, tests selected by `pytest --invariant`: TUT-I1 49, I2 29, I3 24, I4 20, I5 35, I6 45, I7 30, I8 16, I9 17,
  I10 15, P1 20, P2 12, P3 13 (a test may serve several invariants).
- **Curated mutants.** 46 patches (`tests/mutants/TUT-I1` to `I10`, and `P1/mu-2`, `P2/mu-4`, `P3/mu-3`, `P3/mu-4`, the domain's share of the
  process invariants): @CURATED@ killed by `tools/run_mutants.py`, each by a test named in the run's output. Patches are unified diffs against the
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
  `formal/tutoring/lesson_model.py` lacks the amendments S6.4 and S9.4 (the differential test patches the first in memory).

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
