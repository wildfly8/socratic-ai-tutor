---
description: "Tasks of the tutoring context"
---

# Tasks: Tutoring

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first. Each invariant's evidence is its own task in Phase 3 and comes
before the code that enforces it (constitution III). Shared tooling (mutation gate, curated-mutant runner, formal-model
runner, import contracts) comes from `009-platform`.

**State (TUT-2026-11-30).** Parts A and B are built and measured: the `LessonSession` aggregate, the codec and the evidence of TUT-I1 to TUT-I10 (part A, TUT-2026-11-28 b and
TUT-2026-11-29), and the application layer, the adapters, the golden adapter and the process invariants' evidence over the real turn graph, repository and speech check (part B,
TUT-2026-11-30); see "Done" and plan.md ("As built"). Open: the TLA+ model of TUT-P2 (T033, unchecked on purpose), picture cards (T076, TUT-Q3), the latency bake-off (T090, TUT-Q2),
perception cues (T095, later), and the integration step (plan.md, "As built": what it still owes).

## Format: `- [ ] T### [P?] [US?] Description with file path`

## Open tasks

### Phase 1: Setup


### Phase 2: Foundational (blocks every scenario)


### Phase 3: Invariant evidence (tests first)

Each task writes `pt-init`, `pt-step`, `pt-trace` in `tests/property/tutoring/`, the curated mutants as patches in
`tests/mutants/<ID>/mu-n.patch`, the unit tests in `tests/unit/tutoring/` and the integration tests in
`tests/integration/tutoring/` listed under the invariant, all marked `@pytest.mark.invariant("<ID>", "<kind>")`. T020 to T029
(the aggregate invariants) are Done. T030 to T032 are the process invariants: part A (T030a to T032a, Done) proved what is a
statement about the domain's functions, and what remains needs the turn graph, the repository or the speech gateway.

- [ ] T033 TUT-P2 formal model `formal/tutoring/ResumeProtocol.tla` and `.cfg` with `IndInv`; Apalache inductiveness and
  TLC bounded runs through `formal/tutoring/run.sh` (MUST before the pilot). Not started, on purpose (TUT-2026-11-29): neither
  Apalache nor TLC can run in the build environment, and a TLA+ file that nobody has checked would be false comfort; it stays open
  for the owner

### Phase 4: Scenario 1, the canonical lesson (P1) 🎯


### Phase 5: Scenarios 2 and 3, the ladder and frustration (P1)


### Phase 6: Scenario 4, resume (P1)


### Phase 7: Scenarios 5–10 (P1–P3)

- [ ] T076 [P] [US1] Picture-card events for the client (FR-TUT-17); blocked on TUT-Q3 (owner)

### Final phase: Polish and cross-cutting

- [ ] T090 Latency bake-off harness and report in `tests/bench/turn_latency.py` (TUT-Q2, SC-TUT-3); decision by the owner

## Later (after `010-vision`'s gate opens; not in the pilot build)

- [ ] T095 Perception cues: the policy's check-in preference, and the signal non-interference invariant (the envelope,
  `learned`, the ladder, `frus` and the evidence are equal with and without cues) with its proof, differential property
  test and mutants, as an amendment of this context (FR-TUT-21, TUT-D22)

## Done

- [x] 2026-11-28 T001 Package skeleton `src/socratic_ai_tutor/tutoring/{domain,contracts}/__init__.py`, the domain's public API
  re-exported by `domain/__init__.py` (the names and signatures part B uses are the ones of its `__all__`); `application/` and
  `adapters/` have their `__init__.py` and nothing else (part B); the import contracts of `.importlinter` already cover
  `socratic_ai_tutor.tutoring` (layers, contracts only, the domain imports the standard library and `socratic_ai_tutor.shared` only) and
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
- [x] 2026-11-28 T015 The published-language codec of the session events in `src/socratic_ai_tutor/tutoring/contracts/events.py`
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
  (the three survivors are `<=` for `<` where the operands cannot be equal); the codec measured by hand, its 24 survivors triaged and pinned by
  tests, and all 707 mutants of the final codec detected (plan.md, "As built"); `tests/unit/tutoring/test_public_api.py`, which pins the names, parameters and fields of the interface that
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

- [x] 2026-11-30 T002 Migration `src/socratic_ai_tutor/tutoring/adapters/migrations/0001_tutoring.sql`: `events` (primary key `(session_id, version)`; the command id unique on the first event of
  each command, TUT-D30), `session_index`, `checkpoints`, `outbox` (no child column); no `UPDATE` or `DELETE` grant on `events` and a trigger against `UPDATE` (A1, A2); forced row-level
  security by `app.child_id` on the three child-data tables, the purge role reading and deleting across children; applied by the platform's migrator on PostgreSQL 16
  (`tests/integration/tutoring/test_postgres_store.py`, as a login that is no superuser); mutant `TUT-P2/mu-2`
- [x] 2026-11-30 T003 Decided against `PostgresSaver` and a schema `tutoring_cp` (TUT-D12 amended, TUT-Q9): the execution cursor is `application/checkpoint.py` (`TurnState`, JSON) behind `CheckpointStore`,
  in `adapters/pg_event_store.py` (`PgCheckpoints`, the table `tutoring.checkpoints`) and `adapters/memory.py` (`MemoryCheckpoints`)
- [x] 2026-11-30 T014 `IT-TUT-RH` on the PostgreSQL repository: random traces through the real `SessionCommitter` over `PgSessionStore`, every J on the rehydrated state, the resume context equal to the
  reference fold's (`tests/integration/tutoring/test_postgres_rehydration.py`), and the storage ports' contract in memory and on PostgreSQL (`tests/contract/tutoring/test_session_store_contract.py`)
- [x] 2026-11-30 T030 TUT-P1 evidence, the rest: `speak` takes only `SpeakableUtterance.from_committed(event)` (`application/speakable.py`, unit tests); the real gateway's hash check refuses a tampered text
  (`VerifiedSpeech`, `tests/integration/tutoring/test_turn_graph_guarantees.py`); the recording synthesizer over the real gateway in a Hypothesis state machine over the real graph
  (`tests/property/tutoring/test_turn_graph.py`, `pt-trace`); end to end across crashes and restarts (`test_turn_graph_guarantees.py`); mutants `mu-1`, `mu-3`, `mu-4`, killed. S-P1.4 is the integration step's:
  speech credentials exist only in the gateway, which this context never holds
- [x] 2026-11-30 T031 TUT-P2 evidence, the rest: ids (`application/ids.py`, stable across processes), decide-in-the-transaction (`application/committer.py`), the checkpoint after every node
  (`application/checkpoint.py`), the adopt path; the crash-point matrix over every point of the graph at each of four responses, the unsafe path at every point, a worker that dies at every point in turn, the
  device switch, two workers that race and the one that lost speaks what was committed, the same on PostgreSQL with the real child gate (`test_turn_graph_guarantees.py`, `test_postgres_store.py`); the Hypothesis
  state machine over the real graph; mutants `mu-1`, `mu-2`, `mu-3`, `mu-5`, killed. The formal model (T033) stays open
- [x] 2026-11-30 T032 TUT-P3 evidence, the rest: the attempt loop (`application/runner.py`: at most `k = 2` calls, then the step's fallback; a failure that asking again cannot cure goes to the fallback at once),
  the counter in the checkpoint before the call (TUT-D28); every pair of model failures (a timeout, a refusal, a leaking, a blocked, a too long, an empty draft) leaves one reaction within two calls and
  the lesson waiting; a worker that dies inside every call reaches the fallback; a guard that is down does not end the turn without a move (`test_turn_graph_guarantees.py`); mutants `mu-1`, `mu-2`, killed.
  The record/replay gateway with a guard that times out is the integration step's (the stand-in models record and replay through `recording_port`)
- [x] 2026-11-30 T042 Matcher with child-tolerant phonetic distance: `application/phonetics.py` (sound keys, closeness anchored on the first sound and the last consonant) and `application/matching.py`
  (forms, approved and transfer pronunciations, tolerance bands, `Correct` with the evidence grade), `tests/unit/tutoring/test_app_phonetics.py`, `test_app_matching.py` (FR-TUT-4, TUT-D7)
- [x] 2026-11-30 T043 Classifier: `application/understanding.py` (`classifier_request`, `parse_label`, `ModelClassifier` over the platform's `SyncModelPort`; never `Correct`; a failure leaves `OffTopic`);
  no vendor adapter is needed, the platform's gateway is the Claude adapter (TUT-D15)
- [x] 2026-11-30 T044 Realization: `application/realization.py` (intents, the request with a cached prefix and a volatile turn, the draft checks, `ModelRealizer`), the attempts and the fallback in `runner.py`
  (FR-TUT-5, TUT-P3)
- [x] 2026-11-30 T045 Deterministic command ids: `application/ids.py` (TUT-D3)
- [x] 2026-11-30 T046 Repository: `application/committer.py` (decide in the transaction, adopt, outbox, the gate's share lock and co-transactions, `consent_epoch_at_start` to `check_for_commit`) and
  `adapters/pg_event_store.py` (`PgSessionStore`, `PgSessionIndex`, `PgCheckpoints`, `PgOutbox`); every transaction is opened in the child's scope (a rule of the coordinating session: the gate fails closed otherwise)
- [x] 2026-11-30 T047 Turn graph nodes and routing: `application/runner.py` (`TurnRunner`), framework-free (TUT-D12 amended), with the checkpoint, the fencing, the silence timer and the held utterances
  (FR-TUT-9); the graph's contract ([contracts/turn-graph.md](./contracts/turn-graph.md)) is unchanged but for the attempt counted before the call
- [x] 2026-11-30 T048 Lesson assembler: `application/assembler.py` (course, due reviews inserted before the last recap, held-out words, WF1 to WF5, the fallbacks' verdicts), `test_app_assembler.py` (FR-TUT-2)
- [x] 2026-11-30 T049 Start with the child-gate co-transaction: `application/service.py` (`LessonService.start`: idempotent, the budget capped by the gate's grant, refused without an approved safe response)
- [x] 2026-11-30 T050 Hint-level intents and their fallbacks (`realization.py`, `build_intent`); T051 Reveal and echo intents (the echo carries no question, TUT-I3 (b))
- [x] 2026-11-30 T061 `LessonService.attach` (epoch, `ResumeSession` with the measured gap, its id derived from the `connectionId`; the first connection of a new lesson takes epoch 1 with no command) and
  the first move `ReEngage` after a reconnection (`runner.begin`); T062 the inactivity and abandonment job and T063 the checkpoint retention (`application/inactivity.py`, `PgCheckpoints.delete`; the jobs read the index through
  the purge role, TUT-Q10), `test_app_inactivity.py`
- [x] 2026-11-30 T070 to T075 Stop and wrap-up (the floor, then the classifier), the unsafe path (`SafeResponse` from `005`'s script in the child's language, the safety block and the `tutoring.safety` row in the
  transaction of the event), the budget timer (`TurnRunner.deadline` and `silence`), the check steps and the evidence outbox, timeouts, refusals and a guard that fails routed to the fallback, due reviews in the assembler
  (`runner.py`, `committer.py`, `assembler.py`; the golden scenarios GS-STOP, GS-SAFE, GS-TOTAL, GS-LEARN pass at T0 and T1 where the tutoring side can answer)
- [x] 2026-11-30 T077 Evidence grade in the matcher (`application/matching.py`, TUT-D18; the threshold 0.6 and the bands 0.8 and 0.6 are configuration, TUT-Q7); T078 the bilingual stop-phrase floor (`application/stop_floor.py`,
  TUT-D20); T079 first-language support in the classifier prompt and the verbatim approved Korean lines (`realization.py`, TUT-D19); T080 questions outside the lesson, the hand-off intent
  (`realization.py`, TUT-D21); T081 `LearnerContext` from the session's scope only (`application/learner_context.py`; the isolation sweeps in `test_app_realization.py` and the golden adapter's PLT-P2 audit)
- [x] 2026-11-30 T082 An utterance that arrives while the reaction is computed is held, in arrival order, at most three, and recorded when the lesson waits again; the same utterance again is `in_progress`,
  a fourth is `busy` and not acknowledged (the gateway delivers it again); a closed lesson drops it (TUT-Q8's default, `RunnerConfig.held_max`); the input guard runs when the utterance is taken, not on arrival
  (the escalation is acted on when the lesson next waits: noted for the owner, TUT-Q8)
- [x] 2026-11-30 T044a The adapter of the golden scenarios `adapters/golden_harness.py` (T044 of `007-evaluation`'s task list): `make_harness`, 79 of the 89 T0 and T1 cells, the 9 conformance checks, the
  replay evidence; the ten cells that fail and why: plan.md, "As built"; `tests/integration/tutoring/test_golden_harness.py`
- [x] 2026-11-30 T091 Explainability fields of FR-TUT-15 asserted in golden T0 and T1 (`test_golden_harness.py`); T092 the plan's "As built and measurements" entry

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property (CI profile), integration and golden T0/T1 green; mutmut ≥ 90 % on `tutoring/domain`, ≥ 80 % on `tutoring/application`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended; contracts and quickstart updated
- [ ] No secrets and no real child data committed

## Phase 8: Convergence

- [ ] T096 CRITICAL: Measure `tools/run_mutmut.py tutoring` on `tutoring/application` (3,515 mutants, never completed: the last record reads 0 of 3,515), triage every survivor, add tests until the score is at least 80 %, and write the figure into plan.md "As built" per Constitution III and SC-TUT-6 (missing)
- [ ] T097 CRITICAL: Build `TutoringPurgeTarget` (`family.contracts.PurgeTarget`, schema `tutoring`: delete the child's events, session index, checkpoints and outbox rows under the purge role, idempotent, refused unless the gate says `Deleted`, as `progress/adapters/family.py`), with a PostgreSQL integration test and a case in `tests/integration/cross/test_deletion.py`; today the migration grants the delete but no target exists, so a deleted child's lessons survive per FR-FAM-7, TUT-D14, Constitution I (missing)
- [ ] T098 (owner) CRITICAL: Decide TUT-Q9 as a constitution amendment (Governance): the built runner replaces LangGraph (TUT-D12 amended), while the constitution's Architecture line, Technology Constraints (LangGraph with `langgraph-checkpoint-postgres`) and Testing Requirements (the LangGraph checkpointer) still require it; either approve the amendment or approve the LGPL package behind the checkpoint port per TUT-Q9, TUT-D12, Constitution Technology Constraints (contradicts)
- [ ] T099 Run the input guard on an utterance held while the reaction is computed as soon as it arrives (in parallel with the reaction), and act on an unsafe escalation without waiting for the lesson to wait again, with a crash-point and property test, or record the owner's decision to accept the delay in TUT-Q8 per TUT-Q8, FR-TUT-13, Constitution I, TUT-I10 (partial)
- [x] T100 WITHDRAWN 2026-12-03 (its only consumer, the classroom context, was withdrawn; nothing else reuses these ports): Publish the ports that other contexts reuse (`Realizer`, `Classifier`, `StopFloor`, `Matcher`, as in contracts/ports.md) in `tutoring.contracts` with contract tests; today they live in `tutoring.application`, which no other context may import, per contracts/ports.md, Dependency Rule 2 (missing; the group consumer named earlier was REMOVED 2026-12-03)
- [ ] T101 HIGH: Emit `turn.latency` and `graph.node` spans and the fallback and attempt counters from `TurnRunner` through the platform's telemetry port, with pseudonymous ids and no text (`application/runner.py` emits none), and add the test that no span or attribute carries a transcript per Constitution VIII, plan: latency budget, PLT-P1, SC-TUT-3, SC-TUT-4 (missing)
- [ ] T102 HIGH: Write the tutoring-side adapters the integration step owes, each over the other context's published contract and tested with it: `SpeechOut` and `Acknowledger` over `006`'s gateway edges, `PermitSource` over `004`'s `GateService` and `AudioGate`, `EscalationCommit` and the guard over `005`, `ModelPort` routes `tutoring.realize` and `tutoring.classify` over `platform.model_gateway`, the relay registration of `tutoring.evidence`, `tutoring.lifecycle` and `tutoring.safety`, and the schedule of the inactivity and checkpoint-retention jobs on `009`'s scheduler (PLT-D26); the composition root itself is `009`'s (T053) per plan: "What the integration step still owes", FR-TUT-9, FR-TUT-14, FR-TUT-11, TUT-D14 (missing)
- [ ] T103 When `005` publishes the revoked guard-policy versions and the curriculum fallback's verdict, implement `RevokedPolicies` and `FallbackVerdicts` over them and either make `speak` fall back (as the TUT-P1 proof says) with a crash-point test, or amend the proof's wording to "says nothing" with the owner's word; today `NoRevocations` is the default and the build is weaker than the text per TUT-P1 (S-P1.3), plan: "Two places where the build is weaker than the text" (partial)
- [ ] T104 Register the neighbours' checkers in `adapters.golden_harness.NEIGHBOURS` as they appear (GS-SAFE-01 and GS-SAFE-08 for `005`'s guardian notice, GS-LEARN-04 and GS-PRIV-01 for `002`'s LRN-I4 report) and unpin the ten cells in `test_golden_harness.py`; with `007` correct GS-RES-02 (T1), which `invariants.md` cites as golden evidence of TUT-P2 although it fails by scenario defect, and amend the evidence line to name only cells that pass per Constitution III item 5, TUT-P2, plan: "The golden adapter" (partial)
- [ ] T105 Replace the cross-child `socratic_ai_tutor_purge` read used by the sweeps with a read-only sweeper role once `009` adds it (PLT-Q11), and read the learner's nickname and interests from `004`'s published read instead of the session's own copy when `004` publishes it, with tests per TUT-Q10, plan: "What the integration step still owes" (partial)
- [ ] T106 Amend the stale statements of plan.md and quickstart.md: "Last amended" still names TUT-2026-11-29 though the 2026-11-30 entry exists, the text "until `009-platform` T048 registers `deep`" (T048 is done and `deep` is registered), and the list of open tasks and questions in "As built" once T096 to T105 land per Constitution II (contradicts)
