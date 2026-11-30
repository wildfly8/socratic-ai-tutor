---
description: "Tasks of the tutoring context"
---

# Tasks: Tutoring

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first. Each invariant's evidence is its own task in Phase 3 and comes
before the code that enforces it (constitution III). Shared tooling (mutation gate, curated-mutant runner, formal-model
runner, import contracts) comes from `009-platform`.

**State (TUT-2026-11-29).** Part A is built and measured (TUT-2026-11-28 b, T016): the `LessonSession` aggregate
(`src/arkacademy/tutoring/domain`), the codec of its published events (`src/arkacademy/tutoring/contracts`) and the evidence of
TUT-I1 to TUT-I10, with the domain's share of TUT-P1 to TUT-P3; see "Done" and plan.md ("As built") for the interface part B builds on. Open: the application layer, the adapters, and the process invariants' own evidence over the turn
graph and the repository (T030 to T032 name exactly what is left of each), and the TLA+ model (T033).

## Format: `- [ ] T### [P?] [US?] Description with file path`

## Open tasks

### Phase 1: Setup

- [ ] T002 [P] Migration `src/arkacademy/tutoring/adapters/migrations/0001_tutoring.sql`: `events` (unique
  `(session_id, version)` and `(session_id, cmd_id)`), `outbox`, `session_index`; grants without `UPDATE`/`DELETE` on
  `events` (A1, A2, TUT-D13)
- [ ] T003 [P] `PostgresSaver` setup on schema `tutoring_cp` in `src/arkacademy/tutoring/adapters/checkpointer.py`
  (TUT-D12)

### Phase 2: Foundational (blocks every scenario)

- [ ] T014 [P] `IT-TUT-RH` rehydration round trip through the PostgreSQL repository (random traces through the repository,
  every J on the rehydrated state) in `tests/integration/tutoring/test_rehydration.py`: the same tests, run on the
  repository of T046 beside the in-memory store of T014a (`store.py` has the interface the repository must meet: `load`,
  `append(expected_version, hook)`, `commit`; the `(session_id, cmd_id)` and `(session_id, version)` uniqueness, nothing after
  `SessionClosed`, the hook inside the appending call)

### Phase 3: Invariant evidence (tests first)

Each task writes `pt-init`, `pt-step`, `pt-trace` in `tests/property/tutoring/`, the curated mutants as patches in
`tests/mutants/<ID>/mu-n.patch`, the unit tests in `tests/unit/tutoring/` and the integration tests in
`tests/integration/tutoring/` listed under the invariant, all marked `@pytest.mark.invariant("<ID>", "<kind>")`. T020 to T029
(the aggregate invariants) are Done. T030 to T032 are the process invariants: part A (T030a to T032a, Done) proved what is a
statement about the domain's functions, and what remains needs the turn graph, the repository or the speech gateway.

- [ ] T030 [P] TUT-P1 evidence (guarded speech), the rest: protocol property suite with a recording synthesizer, mutants
  `mu-1`, `mu-3` and `mu-4` (`mu-2`, the domain's, is Done), end-to-end integration across crashes in
  `tests/integration/tutoring/test_guarded_speech.py`. Left to part B:
  - **S-P1.1** the `speak` node's input type `SpeakableUtterance`, constructible only by `from_committed(event)` from an
    event read back from the store (import contract and type check); unit test: `from_committed` refuses an uncommitted move
  - **S-P1.2** the gateway's hash check (`sha256(text) = verdict.textHash`) and the channel's source check; unit test: the
    gateway refuses a hash mismatch; **S-P1.4** speech credentials only in the gateway (A6)
  - `mu-1` (`speak` uses the local draft when the commit was adopted), `mu-3` (the gateway skips its hash check), `mu-4` (the
    fallback path synthesizes a canned string that bypasses `CommitMove`)
  - the `pt-step` and `pt-trace` over protocol states (drafts, in-flight messages, crashes) and the recording synthesizer
- [ ] T031 [P] TUT-P2 evidence (crash-consistent resume), the rest: Hypothesis state machine over the real turn graph with
  crash injection, mutants `mu-1`, `mu-2`, `mu-3` and `mu-5` (`mu-4`, the domain's, is Done), the crash-point matrix and the
  device-switch test in `tests/integration/tutoring/test_crash_matrix.py`. Left to part B:
  - **S-P2.1** id determinism (`application/ids.py`: the id of a command is a function of the `utteranceId`, the causing
    command's id, the ordinal and the `connectionId`); unit test: stable across processes; `mu-1` (the response id from
    `store.seq + 1`)
  - **S-P2.3** every `decide` inside the commit transaction on the state rehydrated at the store's version, never on a cached
    snapshot (repository); `mu-3` (`decide` reads the checkpoint snapshot); `mu-2` (the unique `(session_id, cmd_id)` missing
    from the migration of T002)
  - **S-P2.4** checkpoint lag (a checkpoint is written only after its node's commit returned); (a) exactly once and (b)
    durability at the graph level; the adopt path returns the first events; `mu-5` (`speak` uses the local draft after an
    adopted commit)
  - the crash-point matrix on PostgreSQL with `PostgresSaver` and a device switch with two live connections; the liveness
    check (a reconnecting child receives `ReEngage`)
- [ ] T032 [P] TUT-P3 evidence (turn totality), the rest: property suite with a random fake model, mutants `mu-1` and `mu-2`
  (`mu-3` and `mu-4`, the domain's, are Done), record/replay integration in
  `tests/integration/tutoring/test_turn_totality.py`. Left to part B:
  - **(a)** at most one reaction per response (**S-P3.4**, the deterministic id of the reaction, with T031's ids)
  - **(b)** at most `k + 1 = 3` realization attempts, the `(k + 1)`-th with the fallback (the attempt loop of the turn graph);
    **S-P3.3** the attempt counter is in the checkpoint; `mu-1` (the counter in volatile state), `mu-2` (the fallback skipped
    when the guard times out); unit tests: a refusal leads to the fallback, two timeouts lead to the fallback
  - the record/replay gateway with an output-guard stub that times out, and WF5 over the published seed plans loaded from
    PostgreSQL (the in-memory seed-plan test is Done)
- [ ] T033 TUT-P2 formal model `formal/tutoring/ResumeProtocol.tla` and `.cfg` with `IndInv`; Apalache inductiveness and
  TLC bounded runs through `formal/tutoring/run.sh` (MUST before the pilot). Not started by the domain build: the files
  live in `formal/`, outside that build's write scope, and the checker cannot run in the build environment

### Phase 4: Scenario 1, the canonical lesson (P1) 🎯

- [ ] T042 [US1] Matcher with child-tolerant phonetic distance in `src/arkacademy/tutoring/application/understanding.py`
  (FR-TUT-4, TUT-D7)
- [ ] T043 [P] [US1] Classifier adapter over the model gateway in `src/arkacademy/tutoring/adapters/classifier_claude.py`
  (TUT-D15)
- [ ] T044 [US1] Realization intents, prompt assembly with cached prefix, attempts and fallback selection in
  `src/arkacademy/tutoring/application/realization.py` and `adapters/realizer_claude.py` (FR-TUT-5, TUT-P3)
- [ ] T045 [US1] Deterministic command ids in `src/arkacademy/tutoring/application/ids.py` (TUT-D3)
- [ ] T046 [US1] Repository (decide-in-transaction, adopt, outbox, gate share lock) in
  `src/arkacademy/tutoring/adapters/pg_event_store.py` (TUT-D13); it passes `consent_epoch_at_start` (`epochAtStart` of the
  stored `SessionStarted`) to `ChildGatePort.check_for_commit` (`contracts/ports.md`) and encodes and decodes events with
  `tutoring.contracts` (`encode_event`, `decode_event`, `topic_of`)
- [ ] T047 [US1] Turn graph nodes and routing of [contracts/turn-graph.md](./contracts/turn-graph.md) in
  `src/arkacademy/tutoring/application/turn_graph.py` (FR-TUT-9)
- [ ] T048 [US1] Lesson assembler (course, due reviews, held-out, WF) in
  `src/arkacademy/tutoring/application/assembler.py` (FR-TUT-2); it builds the domain's `SessionPlan` (frozen leak specs,
  held-out words, the fallbacks WF5 lists) and refuses what `problems(plan)` names
- [ ] T049 [US1] Application service start with the child-gate co-transaction in
  `src/arkacademy/tutoring/application/service.py` (FR-TUT-1, FAM-D3)

### Phase 5: Scenarios 2 and 3, the ladder and frustration (P1)

- [ ] T050 [US2] Hint-level intents (story cue, meaning cue, first sound) and their fallbacks in
  `src/arkacademy/tutoring/application/realization.py` (FR-TUT-6)
- [ ] T051 [US3] Reveal and echo intents (FR-TUT-7); frustration weights as plan parameters (TUT-D6)

### Phase 6: Scenario 4, resume (P1)

- [ ] T061 [US4] `service.resume` (epoch, `ReEngage`, recap after 24 h, discard after 30 s) (FR-TUT-10, TUT-D11); it measures
  the gap (`ResumeSession.gap_s`) and takes the epoch to command with from the rehydrated state
- [ ] T062 [P] [US4] Inactivity and abandonment job in `src/arkacademy/tutoring/application/inactivity.py` (FR-TUT-11,
  TUT-D17)
- [ ] T063 [P] [US4] Checkpoint deletion job in `src/arkacademy/tutoring/adapters/checkpointer.py` (TUT-D14)

### Phase 7: Scenarios 5–10 (P1–P3)

- [ ] T070 [US5] `StopRequest` classification and `WrapUp` intents (FR-TUT-12)
- [ ] T071 [US6] Unsafe path: `SafeResponse` script from `005`, safety-block co-transaction (FR-TUT-13, TUT-I10, SAF-P1)
- [ ] T072 [US7] Budget timer in the turn graph (FR-TUT-12, TUT-I9)
- [ ] T073 [US8] Check steps and the evidence outbox topic (FR-TUT-8, FR-TUT-14)
- [ ] T074 [US9] Timeouts, refusals and guard failures routed to the fallback (TUT-P3)
- [ ] T075 [US10] Due reviews in the assembler (FR-TUT-2)
- [ ] T076 [P] [US1] Picture-card events for the client (FR-TUT-17); blocked on TUT-Q3 (owner)
- [ ] T077 [US11] Evidence grade in the matcher (`Confident`, `Doubtful`) from the recognizer's confidence and tolerance
  bands, the item's Korean-transfer pronunciations (`003` CUR-D11), the grade on `ResponseRecorded` and `QuestionResolved`
  in `src/arkacademy/tutoring/application/understanding.py` (FR-TUT-4, TUT-D7, TUT-D18; thresholds TUT-Q7)
- [ ] T078 [P] [US11] The bilingual stop-phrase floor in `src/arkacademy/tutoring/application/stop_floor.py` with the
  educators' English and Korean lists (FR-TUT-12, TUT-D20)
- [ ] T079 [US11] First-language support: the classifier prompt for Korean and code-switched answers (Korean meaning →
  `Partial`), approved L1 lines quoted verbatim in hint and re-explanation intents, `l1Support` plan parameter
  (FR-TUT-20, TUT-D19; TUT-Q6)
- [ ] T080 [US13] Questions outside the lesson: the acknowledgement-and-hand-off intent and its fallback texts; the
  grounding check consumed from `005` (FR-TUT-19, TUT-D21, SAF-I2)
- [ ] T081 [P] The realizer's `LearnerContext` built only from the session's `LearnerScope` (PLT-P2), with the canary sweep
  of `009` T021
- [ ] T082 [US1] An utterance that arrives while the reaction to the previous one is computed (the lesson is not awaiting, so
  `RecordResponse` is refused with `not_awaiting`): the turn graph holds it in arrival order, at most 3, and records it when
  the lesson waits again; the input guard runs on it at once and an escalation is acted on without waiting (TUT-Q8, a
  configuration value of the graph)

### Final phase: Polish and cross-cutting

- [ ] T090 Latency bake-off harness and report in `tests/bench/turn_latency.py` (TUT-Q2, SC-TUT-3); decision by the owner
- [ ] T091 Explainability fields of FR-TUT-15 asserted in golden T1
- [ ] T092 Plan "As built and measurements" entry and quickstart numbers after the first end-to-end run

## Later (after `010-vision`'s gate opens; not in the pilot build)

- [ ] T095 Perception cues: the policy's check-in preference, and the signal non-interference invariant (the envelope,
  `learned`, the ladder, `frus` and the evidence are equal with and without cues) with its proof, differential property
  test and mutants, as an amendment of this context (FR-TUT-21, TUT-D22)

## Done

- [x] 2026-11-28 T001 Package skeleton `src/arkacademy/tutoring/{domain,contracts}/__init__.py`, the domain's public API
  re-exported by `domain/__init__.py` (the names and signatures part B uses are the ones of its `__all__`); `application/` and
  `adapters/` have their `__init__.py` and nothing else (part B); the import contracts of `.importlinter` already cover
  `arkacademy.tutoring` (layers, contracts only, the domain imports the standard library and `arkacademy.shared` only) and
  `lint-imports` keeps them
- [x] 2026-11-28 T010 Values, commands and events of data-model §1 and §4: `domain/values.py` (the enumerations with the wire
  words, `Phase`, `ObjectiveId`, `VerdictRef`, the frustration weights), `domain/commands.py` (the six commands; the epoch,
  the time and the ids are checked when one is built), `domain/events.py` (the seven events, each carrying the id and the time
  of its command; the child's words are `RedactedText`, the tutor's text and the plan are hidden from `repr`),
  `domain/state.py` (`LessonSession`, `Question`, `Prompt`, `Response`); `tests/unit/tutoring/test_values.py`,
  `test_commands_events.py`
- [x] 2026-11-28 T011 `SessionPlan`, `Step`, `Word`, `PlanParams`, `Fallback` and WF1 to WF5 in `domain/plan.py`:
  `problems(plan)` names the rule and where (an objective, a step, a fallback), never a text; `hidden_objectives` and
  `static_forbidden` compute along the plan what the dynamic `forbidden` must equal (WF5, `003-curriculum` CUR-I2);
  `required_fallbacks` lists what a plan must carry (TUT-2026-11-28 b: WF5 did not say, WF4 gained `G ≥ 0`);
  `tests/unit/tutoring/test_plan.py`, and the plans `003` publishes as seeds, mapped to a `SessionPlan`, pass WF1 to WF5
  (`tests/integration/tutoring/test_seed_plans.py`)
- [x] 2026-11-28 T012 Hypothesis strategies in `tests/property/tutoring/strategies.py`, with `factories.py` (synthetic words,
  plans and the `Lesson` driver) and `oracles.py` (the predicates J1 to J10, the envelope, the fold, the policy, the decision
  and the events, written from the text of `invariants.md` and `data-model.md`, calling none of `decide`, `evolve`,
  `envelope`, `forbidden`, `policy` or `resume`): well-formed plans, histories built from a script and folded by the
  oracles' reference fold, J-state generators per invariant that perturb the fields the invariant does not constrain (the
  `WILD` groups: states that satisfy J and nothing else), the hint-ladder grid, and commands, valid and invalid (`battery`:
  every move, every classification, the other commands, leaking texts); every `pt-step` first asserts that the generator drew
  a J-state
- [x] 2026-11-28 T013 Stateful machine in `tests/property/tutoring/machine.py`: `check_step` (the inductiveness check every
  `pt-step` shares: the command is decided as the spec says, produces the events the spec lists, reaches the state the
  reference fold reaches, keeps J and the invariant's step properties), `check_all`, `init_state`, `LessonMachine` (random
  commands from Init, with productive rules and the log kept as a ghost record outside the aggregate, every J an
  `@invariant()`; one subclass per invariant, so that each invariant has its own `pt-trace`; the events an accepted command
  produces are checked field by field, including the policy's reason, TUT-D26, and the opaque meta of a move and of a response,
  which the commands of the battery and of the random strategy carry in a non-default form); the differential test
  `tests/property/tutoring/test_model_differential.py` runs the same random command sequences through the domain and through
  `formal/tutoring/lesson_model.py` (a second, independent oracle; neither imports the other; the model is patched in memory
  with the TUT-D23 amendment and the unpatched model is shown accepting what the domain refuses; it is skipped where `formal/`
  is not copied, as in the mutation runners' copies)
- [x] 2026-11-28 T014a `IT-TUT-RH` against an in-memory event store: `tests/integration/tutoring/store.py`
  (`MemoryEventStore`: append-only rows written only by `decide` inside the appending call on the state rehydrated at the
  current version, the expected-version check, the unique `(session_id, cmd_id)`, nothing after `SessionClosed`, a hook inside
  the appending call as the child gate's co-transaction, every payload JSON text through the published codec) and
  `test_rehydration.py` (random traces committed through the store, rehydrated from the rows, every J on the rehydrated
  state; same-id commits and version conflicts; the outbox rows equal the log's evidence, with grades; streams written before
  the grade existed); the PostgreSQL run of the same tests is T014
- [x] 2026-11-28 T015 The published-language codec of the session events in `src/arkacademy/tutoring/contracts/events.py`
  (added by the build; T046 uses it): `encode_event` and `decode_event` (total: an unknown type, a malformed row or a
  `SessionClosed` without `active_s` is an `Undecodable` with a code, never an exception and never a quote of the row), the
  upcaster of events stored before the grade existed (`Correct` without a grade reads as `Doubtful`, TUT-I7 O5),
  `encode_plan` and `decode_plan` (the stored `SessionStarted` holds the whole frozen plan, TUT-D24), and `topic_of` (the
  outbox topic of an event: the evidence, not an unfinished question; an unsafe response; the lifecycle);
  `tests/unit/tutoring/test_codec.py`, round-trip properties in `tests/property/tutoring/test_learned.py`; TUT-2026-11-29: the
  decoder is total for a schema that is not text too (a list raised a `TypeError`; the never-raises property draws the schema as
  well), and each published step carries its objective as `o` (`item@version`, what `007-evaluation` reads) beside `objective` (a
  reference, what `008-outcomes` reads)
- [x] 2026-11-29 T016 Part A finished and measured (TUT-2026-11-29): the simplifications that remove equivalent mutants (`envelope.reaction`
  read by `next_step`, `choose` over an envelope that is not empty, `_elapsed` without a flag, one `is_sha256`); `fallback_for(s, move)` in
  `domain/envelope.py` (the plan's text for a move where the lesson is; the application layer's runner already uses it); the decoder total for a
  schema that is not text, and each published step carrying `o` beside `objective` (T015); the curated mutants rebuilt against the final code
  (seven patches rewritten with `tools/make_mutant.py`) and run: 46 of 46 killed; `tutoring/domain` 1,924 of 1,927 mutants detected, 99.8 %
  (the three survivors are `<=` for `<` where the operands cannot be equal); the codec measured by hand, its survivors triaged and pinned by
  tests (plan.md, "As built"); `tests/unit/tutoring/test_public_api.py`, which pins the names, parameters and fields of the interface that
  plan.md documents for the application layer; a cross-check of the real domain's logs against `007-evaluation`'s golden assertions (one
  disagreement, theirs: the echo after a reveal carries no `qid`)
- [x] 2026-11-28 T020 TUT-I1 evidence (lifecycle): `pt-init`, `pt-step`, `pt-trace` in
  `tests/property/tutoring/test_lifecycle.py`, unit tests (`tests/unit/tutoring/test_lifecycle.py`, with the start of a
  session and the commands that end one), the append-after-close refusal and the rehydration of random traces in the
  integration tests (`tests/integration/tutoring/test_rehydration.py`), mutants `mu-1` to `mu-3` (killed: {I1})
- [x] 2026-11-28 T021 TUT-I2 evidence (command identity, fencing, time): `tests/property/tutoring/test_command_identity.py`,
  unit tests of the duplicate (`()`, first writer wins), the epoch, the clock and the time accounting
  (`tests/unit/tutoring/test_command_identity.py`), the concurrent same-id commits and the version conflicts on the in-memory
  store (`tests/integration/tutoring/test_rehydration.py`), mutants `mu-1` to `mu-4` (killed: {I2}; `mu-4` reworded as one
  change, TUT-2026-11-28 b)
- [x] 2026-11-28 T022 TUT-I3 evidence (one open question, attribution): `tests/property/tutoring/test_attribution.py`, unit
  tests of every phase against matching and foreign `pid` (`tests/unit/tutoring/test_attribution.py`), mutants `mu-1` to
  `mu-4` (killed: {I3})
- [x] 2026-11-28 T023 TUT-I4 evidence (hint ladder): `tests/property/tutoring/test_hint_ladder.py` (with the ladder grid as a
  `pt-step`), unit tests of the levels, the redirects, the bound `H + R` and the restart at level 0
  (`tests/unit/tutoring/test_hint_ladder.py`), mutants `mu-1` to `mu-4` (killed: {I4})
- [x] 2026-11-28 T024 TUT-I5 evidence (hint versus answer): `tests/property/tutoring/test_reveal_discipline.py` over the
  full grid hint × redirects × frustration × classification, unit tests of rules 8a to 8d and their order
  (`tests/unit/tutoring/test_reveal_discipline.py`, `test_envelope.py`), mutants `mu-1` to `mu-4` (killed: {I5})
- [x] 2026-11-28 T025 TUT-I6 evidence (concealment): `tests/property/tutoring/test_concealment.py` with metamorphic
  properties of `leaks` (variants, spelled-out forms, Hangul transliterations followed by particles), unit tests of
  `forbidden` and of the word of the question about to be asked, TUT-D23 (`tests/unit/tutoring/test_concealment.py`), the
  plan's static computation equal to the state's `forbidden` at every point of random lessons, WF5 over the seed plans, mutants `mu-1` to `mu-6` (killed: {I6}; `mu-6` added by the build for the amendment; `mu-4` and
  `mu-5` patch the shared kernel's `leaks`)
- [x] 2026-11-28 T026 TUT-I7 evidence (learned-set soundness, the evidence grade): `tests/property/tutoring/test_learned.py`
  with responses of both grades, plans with review words, the upcaster and codec round trips, unit tests
  (`tests/unit/tutoring/test_learned.py`, `test_codec.py`), the outbox-equals-log test with grades and the streams written
  before the grade existed in the integration tests, mutants `mu-1` to `mu-6` (killed: {I7})
- [x] 2026-11-28 T027 TUT-I8 evidence (five recovery items): `tests/property/tutoring/test_resume_context.py` checking
  `resume(s)` after every step and before and after resumes, unit tests (`tests/unit/tutoring/test_resume_context.py`),
  `resume(rehydrate(store))` equal to the oracle's after every command of random traces through the in-memory store, mutants
  `mu-1` to `mu-4` (killed: {I8}; `mu-3` reworded as one change)
- [x] 2026-11-28 T028 TUT-I9 evidence (stop and budget): `tests/property/tutoring/test_stop_budget.py` with random clock
  advances, near and past the budget, pending stops, unit tests (`tests/unit/tutoring/test_stop_budget.py`), the budget timer
  with a fake clock in the integration tests, mutants `mu-1` to `mu-4` (killed: {I9}; `S9.4` added to J9, found by this
  `pt-step`)
- [x] 2026-11-28 T029 TUT-I10 evidence (safety stop): `tests/property/tutoring/test_safety_stop.py` with an unsafe response
  pending in every phase, unit tests (`tests/unit/tutoring/test_safety_stop.py`), the unsafe response and the gate's safety
  block in one transaction (in the in-memory store), mutants `mu-1` to `mu-3` (killed: {I10})
- [x] 2026-11-28 T030a TUT-P1, the domain's share (S-P1.3, the verdict guard of `CommitMove`): `pt-init`, `pt-step`,
  `pt-trace` (`SpeechTrace`: every committed move carries a verdict that was valid for its text when it was committed) in
  `tests/property/tutoring/test_process_domain_parts.py`, unit tests (a verdict of the wrong text, the wrong kind, no verdict,
  a revoked policy, a text that is not Unicode; the order of the guards), the stored rows hold a text and a verdict bound to
  it (`tests/integration/tutoring/test_process_domain_parts.py`), mutant `mu-2` (killed: {P1})
- [x] 2026-11-28 T031a TUT-P2, the domain's share ((c) fidelity as a function of the log, (d) legality, S-P2.2 and S-P2.5):
  `ResumeTrace` and the `pt-step` in `tests/property/tutoring/test_process_domain_parts.py` (`resume(rehydrate(log))` is the
  context of the kept state; the first move after a resume is `ReEngage` unless a hold, a stop or the budget comes first;
  every move is in `allowed(rehydrate(log))`), unit tests (a second connection fences the first; a redelivered resume is a
  no-op), a device switch with two live connections and a session rebuilt in another process on the in-memory store, mutant
  `mu-4` (killed: {P2})
- [x] 2026-11-28 T032a TUT-P3, the domain's share (S-P3.1 and S-P3.2, `decide` never raises): `TurnTrace` and the `pt-step` in
  `tests/property/tutoring/test_process_domain_parts.py` (a non-empty envelope in every active state that is not waiting; the
  fallback of the step for the move the policy chooses is accepted by `decide`, all the way to the end of every plan; `decide`
  returns a `Rejection` and never raises), unit tests (a plan whose fallback says a hidden word, or lacks one, or is not
  pre-approved, does not start), WF5 over the seed plans, mutants `mu-3` and `mu-4` (killed: {P3}); TUT-2026-11-29:
  `fallback_for(s, move)`, the text the last attempt of a turn commits, found by a unit test and by a `pt-step` that compares it with
  an independent derivation of the key (data-model §2)
- [x] 2026-11-28 T040 `LessonSession` `decide`/`evolve` (§5, §7) in `domain/session.py`: `decide(state | None, command)` is pure
  and total (the generic rules of §5 in order: a command of the lesson, the start, a duplicate id (`()`), the terminal state,
  the epoch, the clock, then the command's own guard), `evolve(state | None, event)` reads only the state and the event and
  keeps `applied`, `seq`, `lastNow` and `active` from the log (TUT-D24), `rehydrate(events, state=None)`; a log that `decide`
  could not have written (a move without the fields it always carries) is refused by `evolve` with a `ValueError`
  (TUT-I1 to TUT-I10, O4)
- [x] 2026-11-28 T041 Envelope, `forbidden`, policy (§6) in `domain/envelope.py` (FR-TUT-3): `envelope(s)` returns the moves
  and the rule (1 to 8d), `reaction` (rules 7 to 8d, which `next_step` reads too), `allowed`, `policy` and `choose` (over an
  envelope that is not empty: the `Redirect` first, then the ladder; the reason words of TUT-D26, recorded with every move,
  `override` for a move the policy did not pick), `fallback_for` (the plan's text for a move where the lesson is, TUT-2026-11-29),
  `pending_objective` and
  `forbidden` (the held-out words always, the words not introduced yet, the word of the open question and of the question
  about to be asked: TUT-D23), `budget_spent`; `tests/unit/tutoring/test_envelope.py`
- [x] 2026-11-28 T060 `resume(s)` and `next(s)` in `domain/resume.py` (§8): `ResumeContext` (the objective, the last prompt and
  response, `introduced`, `learned`, the outcomes, the next step), `current_objective`, `next_step` (the name `next` is the
  built-in's), `NextKind`; `tests/unit/tutoring/test_resume_context.py`, TUT-I8's `pt-step` and the domain's share of TUT-P2
- [x] 2026-11-27 T000 Spec-time model check of data-model §2–§8 in `formal/tutoring/` (TUT-I1–I10, S-P3.1, O4):
  24,000 random lessons clean; 34 curated mutants applied to the model, all killed (TUT-2026-11-27 b)
- [x] 2026-11-27 T000b Model check re-run with the evidence grade (TUT-I7 (a), (d), S7.2; mutants `TUT-I7/mu-5`,
  `mu-6`): 24,000 random lessons (six seeds of 4,000; about 703,000 accepted commands) clean, and 2,000 more with `STRICT_TERMINAL=1`; 36 curated mutants applied to the model, 36 killed (`TUT-I7/mu-5` and `mu-6` included) (TUT-2026-11-27 c)

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property (CI profile), integration and golden T0/T1 green; mutmut ≥ 90 % on `tutoring/domain`, ≥ 80 % on `tutoring/application`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended; contracts and quickstart updated
- [ ] No secrets and no real child data committed
