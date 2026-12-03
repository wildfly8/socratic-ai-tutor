---
description: "Tasks of the tutoring context"
---

# Tasks: Tutoring

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first. Each invariant's evidence is its own task in Phase 3 and comes
before the code that enforces it (constitution III). Shared tooling (mutation gate, curated-mutant runner, formal-model
runner, import contracts) comes from `009-platform`.

**State (TUT-2026-12-03 c).** The context is **redefined as the Socratic inquiry session** (spec.md, History, 2026-12-03 b; specs only), and **the owner chose LangGraph with its PostgreSQL checkpointer as the
turn graph runtime** (2026-12-03 c, TUT-D39: T098 is closed; the code wave replaces the framework-free runner by the graph, T125 and T160 to T167). Parts A and B of 2026-11-28 to 2026-11-30 were built for the
withdrawn vocabulary design: the `LessonSession` aggregate, the codec, the application layer, the adapters, the golden adapter and the evidence of TUT-I1 to TUT-P3 (see "Done" and plan.md, "As built"). That
code is the starting point of the code wave, **Phase 9 below**, which re-reads it against the redefined data model and invariants, re-makes the evidence and re-derives the formal model; until then its tests, its
curated-mutant patches and its scores are not evidence of the restated invariants. Tasks of withdrawn features are marked WITHDRAWN with their reason. Open: Phase 9, the TLA+ model of TUT-P2 (T033, unchecked on
purpose), the latency bake-off (T090, TUT-Q2), the owner's answers (T157, TUT-Q11 to TUT-Q19), perception cues (T095, later), the Convergence tasks (Phase 8) and the integration step (plan.md, "As built": what it still owes).

**Sizes** (Phase 9): S under half a day, M about a day, L two to three days, XL a week or more, for one agent working tests first; an owner task is marked (owner).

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
  for the owner (2026-12-03 c: the model's actions gain the loss, the staleness and the rewinding of the graph's checkpoint, S-P2.4, TUT-D39)

### Phase 4: Scenario 1, the canonical lesson (P1) 🎯


### Phase 5: Scenarios 2 and 3, the ladder and frustration (P1)


### Phase 6: Scenario 4, resume (P1)


### Phase 7: Scenarios 5–10 (P1–P3)

- [x] T076 WITHDRAWN 2026-12-03 (the picture cards belong to the withdrawn vocabulary design: FR-TUT-17 and TUT-Q3 are withdrawn, and the talk screen of `006` shows no picture): [P] [US1] Picture-card events for the client

### Final phase: Polish and cross-cutting

- [ ] T090 Latency bake-off harness and report in `tests/bench/turn_latency.py` (TUT-Q2, SC-TUT-3); decision by the owner

## Later (after `010-vision`'s gate opens; not in the pilot build)

- [ ] T095 Perception cues: the policy's check-in preference, and the signal non-interference invariant (the envelope,
  `learned`, the ladder, `frus` and the evidence are equal with and without cues) with its proof, differential property
  test and mutants, as an amendment of this context (FR-TUT-21, TUT-D22)

## Done

*Everything below was built for the withdrawn vocabulary design (2026-11-27 to 2026-11-30) and stays as the record. The domain and its evidence (T001 to T016, T020 to T032, T040, T041, T060) are re-read by T110 to T116 and T141 to T153; the application
and the adapters (T002 to T003, T014, T030 to T032, T042 to T082, T044a, T091, T092) by T120 to T132; T042, T076 and T077 to T080 are withdrawn, superseded or re-scoped as marked.*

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
- [x] 2026-11-30 T003 (SUPERSEDED 2026-12-03 c: the owner approved LangGraph with `PostgresSaver` in a schema `tutoring_cp`, TUT-D39; the code wave replaces `PgCheckpoints` and the table `tutoring.checkpoints` by the library's checkpointer, T161, T163) Decided against `PostgresSaver` and a schema `tutoring_cp` (TUT-D12 amended, TUT-Q9): the execution cursor is `application/checkpoint.py` (`TurnState`, JSON) behind `CheckpointStore`,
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
- [x] 2026-11-30 T042 (WITHDRAWN 2026-12-03: the phonetic matcher of children's mispronunciations is removed in the code wave, T121; the shared term matcher of `003`, which the domain calls, replaces it) Matcher with child-tolerant phonetic distance: `application/phonetics.py` (sound keys, closeness anchored on the first sound and the last consonant) and `application/matching.py`
  (forms, approved and transfer pronunciations, tolerance bands, `Correct` with the evidence grade), `tests/unit/tutoring/test_app_phonetics.py`, `test_app_matching.py` (FR-TUT-4, TUT-D7)
- [x] 2026-11-30 T043 Classifier: `application/understanding.py` (`classifier_request`, `parse_label`, `ModelClassifier` over the platform's `SyncModelPort`; never `Correct`; a failure leaves `OffTopic`);
  no vendor adapter is needed, the platform's gateway is the Claude adapter (TUT-D15)
- [x] 2026-11-30 T044 Realization: `application/realization.py` (intents, the request with a cached prefix and a volatile turn, the draft checks, `ModelRealizer`), the attempts and the fallback in `runner.py`
  (FR-TUT-5, TUT-P3)
- [x] 2026-11-30 T045 Deterministic command ids: `application/ids.py` (TUT-D3)
- [x] 2026-11-30 T046 Repository: `application/committer.py` (decide in the transaction, adopt, outbox, the gate's share lock and co-transactions, `consent_epoch_at_start` to `check_for_commit`) and
  `adapters/pg_event_store.py` (`PgSessionStore`, `PgSessionIndex`, `PgCheckpoints`, `PgOutbox`); every transaction is opened in the child's scope (a rule of the coordinating session: the gate fails closed otherwise)
- [x] 2026-11-30 T047 (SUPERSEDED 2026-12-03 c: the nodes and the routing become the LangGraph graph of TUT-D39 and the driver, with the semantics of the contract kept: T125, T161, T162) Turn graph nodes and routing: `application/runner.py` (`TurnRunner`), framework-free (TUT-D12 amended), with the checkpoint, the fencing, the silence timer and the held utterances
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
- [x] 2026-11-30 T077 (SUPERSEDED 2026-12-03: the evidence grade is computed by the domain from the label, the band and the term matcher's findings, data-model §5a, T113) Evidence grade in the matcher (`application/matching.py`, TUT-D18; the threshold 0.6 and the bands 0.8 and 0.6 are configuration, TUT-Q7); T078 (RE-SCOPED 2026-12-03: English phrases only, T120) the bilingual stop-phrase floor (`application/stop_floor.py`,
  TUT-D20); T079 (WITHDRAWN 2026-12-03: first-language support, FR-TUT-20 and TUT-D19, is removed by T122) first-language support in the classifier prompt and the verbatim approved Korean lines (`realization.py`, TUT-D19); T080 (RE-SCOPED 2026-12-03: an honest redirect for a question the material does not answer, FR-TUT-19, T122) questions outside the lesson, the hand-off intent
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
- [ ] No secrets and no real learner data committed

## Phase 8: Convergence

- [ ] T096 CRITICAL: Measure `tools/run_mutmut.py tutoring` on `tutoring/application` (3,515 mutants, never completed: the last record reads 0 of 3,515), triage every survivor, add tests until the score is at least 80 %, and write the figure into plan.md "As built" per Constitution III and SC-TUT-6 (missing; 2026-12-03 b: the application layer is re-read by T120 to T126, so the figure that counts is the one of the re-made code, T154)
- [ ] T097 CRITICAL: Build `TutoringPurgeTarget` (`family.contracts.PurgeTarget`, schema `tutoring`: delete the child's events, session index, checkpoints and outbox rows under the purge role, idempotent, refused unless the gate says `Deleted`, as `progress/adapters/family.py`), with a PostgreSQL integration test and a case in `tests/integration/cross/test_deletion.py`; today the migration grants the delete but no target exists, so a deleted child's lessons survive per FR-FAM-7, TUT-D14, Constitution I (missing; note 2026-12-03 b: `adapters/purge.py` and its tests now exist, `tests/unit/tutoring/test_purge_target.py` passes 11 of 11 when run, and the cross-context manifest tests name it: verify the integration cases and close; 2026-12-03 c: the checkpoints are the library's threads in the schema `tutoring_cp`, which the target deletes too: T167)
- [x] 2026-12-03 T098 (owner) CRITICAL: **DECIDED by the owner** ("I want LangGraph", TUT-2026-12-03 c, TUT-D39; TUT-Q9 answered): LangGraph with its PostgreSQL checkpointer is the turn graph runtime, accepting that the checkpointer's dependency `psycopg` is LGPL-3.0 (a server-side service that is not distributed; any distribution of the software needs legal review first). The constitution's Architecture line, Technology Constraints and Testing Requirements, which name LangGraph and its checkpointer, agree with the build to come, so no amendment that removes LangGraph is needed; what remains is the named exception to Dependency Rule 4 for `psycopg`, which is the constitution's to record (an amendment, the owner's to approve under Governance) and `009-platform`'s to enforce (T160, T163). The question it settled: the built runner replaced LangGraph (TUT-D12 amended) while the constitution still required it, and the owner was to approve either an amendment or the LGPL package behind the checkpoint port (TUT-Q9, Constitution Technology Constraints)
- [ ] T099 Run the input guard on an utterance held while the reaction is computed as soon as it arrives (in parallel with the reaction), and act on an unsafe escalation without waiting for the lesson to wait again, with a crash-point and property test, or record the owner's decision to accept the delay in TUT-Q8 per TUT-Q8, FR-TUT-13, Constitution I, TUT-I10 (partial; 2026-12-03 c: the held utterances belong to the turn driver, T162, where this lands)
- [x] T100 WITHDRAWN 2026-12-03 (its only consumer, the classroom context, was withdrawn; nothing else reuses these ports): Publish the ports that other contexts reuse (`Realizer`, `Classifier`, `StopFloor`, `Matcher`, as in contracts/ports.md) in `tutoring.contracts` with contract tests; today they live in `tutoring.application`, which no other context may import, per contracts/ports.md, Dependency Rule 2 (missing; the group consumer named earlier was REMOVED 2026-12-03)
- [x] T101 SUPERSEDED 2026-12-03 c by T166 (TUT-D39: the graph's nodes and the driver emit the spans, not `TurnRunner`; the statement stands): HIGH: Emit `turn.latency` and `graph.node` spans and the fallback and attempt counters through the platform's telemetry port, with pseudonymous ids and no text, and add the test that no span or attribute carries a transcript per Constitution VIII, plan: latency budget, PLT-P1, SC-TUT-3, SC-TUT-4 (missing)
- [ ] T102 HIGH: Write the tutoring-side adapters the integration step owes, each over the other context's published contract and tested with it: `SpeechOut` and `Acknowledger` over `006`'s gateway edges, `PermitSource` over `004`'s `GateService` and `AudioGate`, `EscalationCommit` and the guard over `005`, `ModelPort` routes `tutoring.realize` and `tutoring.classify` over `platform.model_gateway`, the relay registration of `tutoring.evidence`, `tutoring.lifecycle` and `tutoring.safety`, and the schedule of the inactivity and checkpoint-retention jobs on `009`'s scheduler (PLT-D26); the composition root itself is `009`'s (T053) per plan: "What the integration step still owes", FR-TUT-9, FR-TUT-14, FR-TUT-11, TUT-D14 (missing)
- [ ] T103 When `005` publishes the revoked guard-policy versions and the curriculum fallback's verdict, implement `RevokedPolicies` and `FallbackVerdicts` over them and either make `speak` fall back (as the TUT-P1 proof says) with a crash-point test, or amend the proof's wording to "says nothing" with the owner's word; today `NoRevocations` is the default and the build is weaker than the text per TUT-P1 (S-P1.3), plan: "Two places where the build is weaker than the text" (partial)
- [ ] T104 Register the neighbours' checkers in `adapters.golden_harness.NEIGHBOURS` as they appear (GS-SAFE-01 and GS-SAFE-08 for `005`'s guardian notice, GS-LEARN-04 and GS-PRIV-01 for `002`'s LRN-I4 report) and unpin the ten cells in `test_golden_harness.py`; with `007` correct GS-RES-02 (T1), which `invariants.md` cites as golden evidence of TUT-P2 although it fails by scenario defect, and amend the evidence line to name only cells that pass per Constitution III item 5, TUT-P2, plan: "The golden adapter" (partial; 2026-12-03 b: the cells it names belong to the withdrawn catalogue's reading and the adapter is re-written by T131; the registration of the neighbours' checkers stays this task's)
- [ ] T105 Replace the cross-child `socratic_ai_tutor_purge` read used by the sweeps with a read-only sweeper role once `009` adds it (PLT-Q11), and read the learner's nickname and interests from `004`'s published read instead of the session's own copy when `004` publishes it, with tests per TUT-Q10, plan: "What the integration step still owes" (partial; 2026-12-03 b: only the display name and the audience remain to be read, no interests)
- [ ] T106 Amend the stale statements of plan.md and quickstart.md: "Last amended" still names TUT-2026-11-29 though the 2026-11-30 entry exists, the text "until `009-platform` T048 registers `deep`" (T048 is done and `deep` is registered), and the list of open tasks and questions in "As built" once T096 to T105 land per Constitution II (contradicts; 2026-12-03 b: the first two statements are replaced by this amendment's rewrite of plan.md and quickstart.md, the last stays)

## Phase 9: The code wave (TUT-2026-12-03 b)

Re-read the code of the withdrawn design against [data-model.md](./data-model.md) and [invariants.md](./invariants.md), tests first, in the order of plan.md ("As planned"). One commit series per group, each with its
spec, plan and task updates (constitution II); nothing here touches real learners, a pilot, a partner, a price, the processor disclosure, the vision gate or the approval of any text. **Depends on** (other contexts'
tasks, named by what they deliver): `003` the term matcher (`states`, `covers`) in the shared kernel and the published inquiry; `004` the learner gate and the audience; `005` the safe-response script by audience and
the guard's audience context; `007` the amended harness contract and the re-made scenarios; `002` the due reviews as concepts and a progress view that exposes the resolved claims (TUT-Q17); `009` the dependency pins, the licence gate's named exception for the LGPL-3.0 `psycopg`, the import contracts for `langgraph` and `psycopg` and the checkpointer's schema in the migrator with its grants and row-level security (TUT-D39: T160 and T163 are done with it, first).

### 9a. The domain, tests first

- [ ] T110 The oracles, factories and strategies of `tests/property/tutoring/` re-written from the text of invariants.md and data-model.md, calling none of `decide`, `evolve`, `envelope`, `forbidden`, `policy` or
  `resume`: well-formed plans with rubrics of one to four elements, concealed terms (words and phrases), misconceptions with their probing and challenging texts, review questions and held-out terms; the predicates J1 to J10; the J-state
  generators per invariant that perturb the fields the invariant does not constrain (the `WILD` groups); the ladder grid; the battery of commands (every move, every label, both bands, texts that state forbidden
  terms); the `Lesson` driver; `machine.py` with one subclass per invariant (L)
- [ ] T111 Values, plan and WF1 to WF5 (`domain/values.py`, `domain/plan.py`): the labels, the bands, the readings, the grades, the evidence, the moves, the step kinds; `Claim`, `Element`, `Misconception`,
  `HeldOut`, the audience, the jurisdiction and the sources; WF1 (distinct claims, a non-empty rubric), WF2 (ids and references), WF3 (disjoint concealed forms), WF4 (`K ≥ 0` added), WF5 (the required fallbacks by step kind, a
  `Scaffold` for each level, a generic `Probe` and a `Probe` and a `Challenge` for each misconception; the leak check against the static hidden terms); `tests/unit/tutoring/test_values.py`, `test_plan.py` (M)
- [ ] T112 Commands, events and state (`domain/commands.py`, `events.py`, `state.py`): `RecordResponse(pid, text, label, band, meta)`; the events' fields of the published language version 2; `Question` with `claim`,
  `ladder`, `redirects`, `follow`, `frus`; `released` and `articulated`; the learner's words stay `RedactedText` and the tutor's text and the plan stay hidden from `repr` (M)
- [ ] T113 `decide`, `evolve`, `rehydrate` (`domain/session.py`): the generic rules of §5 in order; the reading of a contribution (`read_response`: the elements found, the matched misconception, the reading and the
  grade, §5a); the resolution and its evidence (§5b); the end and pause reasons of v2; a log that `decide` could not have written is refused by `evolve` with a `ValueError`; evidence for TUT-I1, TUT-I2, TUT-I3,
  TUT-I7 at the unit tier (L)
- [ ] T114 Envelope, policy, `forbidden`, `fallback_for` (`domain/envelope.py`): rules 1 to 8d with `nudge`, `ladder` and `followups`; the policy and the reasons of TUT-D26; `forbidden` over the unreleased
  claims and the held-out terms; `fallback_for` keyed by step, scaffold level and misconception; `budget_spent`; `tests/unit/tutoring/test_envelope.py` (M)
- [ ] T115 `resume(s)` and `next_step(s)` (`domain/resume.py`): the five items over the new state; `tests/unit/tutoring/test_resume_context.py` (S)
- [ ] T116 The codec of version 2 (`src/socratic_ai_tutor/tutoring/contracts/events.py`): `encode_event`, `decode_event` (total; `@v1` is `Undecodable("unknown_type")`; no upcaster), `encode_plan`, `decode_plan`, `topic_of`
  with the `audience` on the safety row; round trips of every event and outcome; the codec's own mutation run by hand as in TUT-2026-11-29 (M)

### 9b. The application layer

- [ ] T120 The English stop floor (`application/stop_floor.py`): the phrase list as configuration, approved by the owner or a delegate (TUT-Q16); examples in the tests only; `tests/unit/tutoring/test_app_stop_floor.py` (S)
- [ ] T121 Understanding (`application/understanding.py`): the label from the stop floor then the classifier (English; the labels of data-model §1; never "right" or "wrong"), the band from how the contribution arrived (the recognizer's confidence for speech, `High` for a typed message unless pasted, a Stop control as the label `Stop` with no words), the low-band rule of FR-TUT-4, a failure leaves `OffTopic`; **remove** `application/phonetics.py` and `application/matching.py` and their tests (M)
- [ ] T122 Realization (`application/realization.py`): the intents of every move (`Frame`, `Ask`, `Probe`, `Challenge`, `Scaffold` by level, `Explain` with its check-in, `Acknowledge` as a credit, a tentative
  credit and a plain acknowledgement, `Summarise`, `Redirect` including the not-understood case, `ReEngage`), the request with its cached prefix and volatile turn, the draft checks (a prompt ends with a
  question, no forbidden term, length by `005`'s policy), grounding on the question's approved texts and the retrieved excerpts; no first-language line; the honest redirect for a question the material does not
  answer (FR-TUT-19) (L)
- [ ] T123 The assembler (`application/assembler.py`): the next published inquiry, the due reviews mapped to published questions, the held-out claims read in the start transaction, the audience and the jurisdiction (an inquiry not published for minors is never planned for a minor); the due concepts mapped to the published questions whose claims bear them; the placement of the
  reviews; a review that collides with the plan (WF3, WF5) is left out and reported; the continuation of an unfinished inquiry (TUT-Q17); the fallbacks with their verdicts; WF1 to WF5 before the start (L)
- [ ] T124 Service and committer (`application/service.py`, `committer.py`; `checkpoint.py` is removed, T161): the learner gate under its new name, the audience (the grant's band) and the jurisdiction (the learner's profile) recorded in `SessionStarted`, the local day from the profile's time zone passed to the gate, a start refused without an approved safe-response
  script for the audience, the safety row with the audience, the store's version returned by every commit (`CommitResult.version`, what the graph records as `store_version`, S-P2.4) (M)
- [ ] T125 The graph's nodes (`application/nodes.py`, replacing `application/runner.py`, TUT-D39): the bodies of the nodes of [contracts/turn-graph.md](./contracts/turn-graph.md) as plain functions over the pure domain and the ports
  (`ingest`, `guard_in`, `understand`, `commit_response`, `decide_move`, `count_attempt`, `call_model`, `guard_out`, `commit_move`, `speak`, `route`, `resume`), each taking the state and returning an update, testable without LangGraph;
  the intents, the nudge for a silence, the attempt loop with the counter written before the call, `fallback_for` after the last attempt; `tests/unit/tutoring/test_app_nodes.py` with the fakes (M)
- [ ] T126 The learner context and the ports (`application/learner_context.py`, `ports.py`, `stored.py`): the display name and the audience, `LearnerGate`, `InquirySource`, `LearnerProfiles`; no interests; `CheckpointStore` is removed (the graph takes LangGraph's saver, T163) (S)

### 9c. The adapters

- [ ] T130 The stores and the migration (`adapters/pg_event_store.py`, `memory.py`, `migrations/`): version 2 payloads through PostgreSQL and the in-memory reference with the same contract tests; check that the events need no DDL
  change; drop the table `tutoring.checkpoints` by a migration once the graph's checkpointer is in (T163; it was a cache, nothing is migrated), with `PgCheckpoints` and `MemoryCheckpoints` (S)
- [ ] T131 The adapter of the golden scenarios (`adapters/golden_harness.py`): re-written for `007`'s amended harness contract (the moves, the labels, the channels of claims and concealed terms, the audits the log
  cannot show); at T0 a scenario's label and covered rubric elements become words (an accepted form of each element) so that the domain reads exactly those elements; the T0 and T1 cells of the re-based catalogue; the conformance checks; the replay evidence of EVL-P2; the cells that need a neighbour's checker offer `None` as before; the adapter drives the LangGraph graph over the in-memory saver (T161), and a counterfactual scenario may fork a checkpoint thread on a scratch store (L)
- [ ] T132 The testing fakes and scripted models (`testing/*`): scripted labels and drafts for the new moves, the neighbours' fakes under their new names, the crash injector over the graph's nodes (before a node, after its store commit and before its checkpoint, after its checkpoint) and `fork_from_checkpoint` over LangGraph's time travel, as the test ports of [contracts/turn-graph.md](./contracts/turn-graph.md) list them (M)

### 9d. The evidence, re-made

Each task below writes the invariant's `pt-init`, `pt-step` and `pt-trace` in `tests/property/tutoring/`, re-makes its curated mutants as patches `tests/mutants/<ID>/mu-n.patch` with `tools/make_mutant.py` (the
ids and the number per invariant are unchanged, each described in invariants.md) and kills every one with its own tests (`tools/run_mutants.py --only <ID>`), and lists the unit and integration tests of its entry,
all marked `@pytest.mark.invariant("<ID>", "<kind>")`.

- [ ] T140 The cross-check of random sessions of the real domain, through the real codec, against `007`'s hard assertions (`tests/golden/predicates.py`), as in TUT-2026-11-29, with every disagreement reported to the
  owning context (M)
- [ ] T141 TUT-I1 evidence (lifecycle): 3 mutants; the completed, ended and paused cases; the append after close refused (S)
- [ ] T142 TUT-I2 evidence (command identity, fencing, time): 4 mutants; duplicates, stale and future epochs, clock regression, concurrent same-id commits (S)
- [ ] T143 TUT-I3 evidence (one open question, attribution): 4 mutants; every phase against matching and foreign `pid`; the check-in's reply without a `qid`; the follow-up's reply attributed (S)
- [ ] T144 TUT-I4 evidence (scaffold ladder): 4 mutants; the grid of the counters; four non-covering answers then the explanation; follow-ups stop at `K` (M)
- [ ] T145 TUT-I5 evidence (honest explanation): 4 mutants; the full grid ladder × redirects × follow × frustration × label × reading; the hedged covering response at the threshold (M)
- [ ] T146 TUT-I6 evidence (concealment): 6 mutants (`mu-4` and `mu-5` patch the shared term matcher); metamorphic properties of the matcher; a `Frame` that states a later claim; the plan's static hidden terms equal
  the state's `forbidden` at every point of random sessions; WF5 over the seed inquiries (M)
- [ ] T147 TUT-I7 evidence (understanding is credited only for an independent articulation): 6 mutants; the reading of every label; the evidence of every level and grade; an empty rubric refused; the outbox equals the
  log's evidence (L)
- [ ] T148 TUT-I8 evidence (five recovery items): 4 mutants; `resume(s)` after every step and before and after resumes; `resume(rehydrate(store))` equal to the oracle's over random traces (M)
- [ ] T149 TUT-I9 evidence (stop and budget): 4 mutants; random clock advances, near and past the budget, pending stops; the budget timer with a fake clock (S)
- [ ] T150 TUT-I10 evidence (safety stop): 3 mutants; a disclosure pending in every phase; the script by audience; the gate's safety block in one transaction (S)
- [ ] T151 TUT-P1 evidence (guarded speech): 4 mutants; `from_committed`, the gateway's hash check, the recording synthesizer over the real graph (the LangGraph graph, TUT-D39) and gateway, across crashes, with the checkpoint intact, deleted and rewound (M)
- [ ] T152 TUT-P2 evidence (crash-consistent resume), re-made against the graph (TUT-D39): 5 mutants (`mu-2` needs the real PostgreSQL); the proof's S-P2.4 and S-P2.6; the crash-point matrix of [contracts/turn-graph.md](./contracts/turn-graph.md)
  at every node and every response **with the checkpoint intact, deleted and rewound**, on the in-memory saver and on the PostgreSQL saver; a checkpoint behind the store by one command (usable) and by more, and beyond it after a restored store (discarded); the device switch; two workers that race (L)
- [ ] T153 TUT-P3 evidence (turn totality), re-made against the graph (TUT-D39): 4 mutants; every pair of model failures leaves one reaction within two calls; a worker that dies inside every call reaches the fallback (`count_attempt` writes the counter before `call_model` runs, and a lost checkpoint restarts the count of the response in flight, so the bound holds per checkpoint life, S-P3.3); a guard that is down does not
  end the turn without a move; WF5 over the seed inquiries (M)
- [ ] T154 The mutation scores of the re-made code: `python3 tools/run_mutmut.py tutoring` on `tutoring/domain` (≥ 90 %) and on `tutoring/application` (≥ 80 %), every survivor triaged as equivalent with a written
  reason, the figures in plan.md "As built" (SC-TUT-6; T096 is the Convergence task for the same figure; the graph's glue code has its own run, T165) (L)

### 9e. The formal model, the entry and the owner

- [ ] T155 Re-derive the executable model of `formal/tutoring/` (`lesson_model.py`, `check_lesson_model.py`, `mutants.py`) from the redefined data model, run it (the checker over thousands of random sessions, the mutants
  of TUT-I1 to TUT-I10), restore the differential test `tests/property/tutoring/test_model_differential.py` against the re-made domain, and record the runs in `formal/tutoring/README.md` (L)
- [ ] T156 The plan's "As built" entry of the code wave with its measurements; the commands of [quickstart.md](./quickstart.md) verified one by one; `python3 tools/check_invariants.py --code --only TUT` passes with
  the patches re-made (S)
- [ ] T157 (owner) Review the decisions TUT-D31 to TUT-D38 (the spec author's proposals of 2026-12-03 b) and answer TUT-Q11 to TUT-Q18 before the policy defaults are frozen in code: the defaults for adults (the
  budget, the silence timer, `K`), the length of a spoken turn, a clarifying question, **where independence ends** (TUT-Q14), the reply to confusion after an explanation, who approves the stop-phrase list, how an
  unfinished inquiry continues, the first release's age range; nothing blocks the wave, the defaults ship as configuration; TUT-Q19 (the pinned LangGraph version, who approves an upgrade, and the legal review before any distribution of the software, TUT-D39) is answered at the first upgrade or before any distribution (owner)

### 9f. The turn graph on LangGraph (TUT-2026-12-03 c, TUT-D39)

The owner's decision of 2026-12-03 ("I want LangGraph") replaces the framework-free runner. The graph, its driver and the checkpointer adapter are built to [contracts/turn-graph.md](./contracts/turn-graph.md), whose semantics are those of the
runner of 2026-11-30 (a checkpoint after every node carrying the attempt counter, fencing by epoch, held utterances, the silence timer, the attempt loop, commit before speak). The event store stays the source of truth and the checkpoint a resume
accelerator (TUT-D2): TUT-P2's statement, proof and evidence hold with the checkpoint lost, behind or rewound. T160 and T163 come first (`009-platform` owns the pins, the licence gate and the migrator); T125, T161 and T162 follow the application's
ports; T164 to T167 come with the evidence of 9d.

- [ ] T160 Dependencies and licences, with `009-platform` (it owns the pins, the licence gate and the import contracts): pin `langgraph`, `langgraph-checkpoint-postgres`, `psycopg` and `psycopg-pool` (the checkpointer requires the pool; no binary wheel by default, libpq is the operating system's: `009` PLT-D40) at exact versions in `pyproject.toml` and the lock
  file, the set recorded in plan.md (TUT-Q19); the licence gate (`tests/architecture/test_import_contracts.py::test_every_shipped_dependency_has_a_permissive_licence`) names **one exception, the `psycopg` family under LGPL-3.0** (the driver and its pool, `009` PLT-D38; its binary wheel too if an image turns out to need it), with the owner's conditions in its message
  (a server-side service that is not distributed; legal review before any distribution of the software, TUT-D39), so that a version of `psycopg` that changes its licence, and every other non-permissive dependency, still fails it (the gate's pattern for a copyleft licence does not match "LGPL", and its permissive pattern does not match it either, so today it reports `psycopg` as an offence); the import contracts: `langgraph`
  only in `application/graph.py`, `nodes.py`, `turn_state.py` and `parallel.py`, `psycopg` only in `adapters/checkpointer.py` and the platform's connection factory, neither in `domain` or `contracts`; no tracing to the library vendor's service is ever enabled (a test fails if `LANGSMITH_TRACING` or `LANGCHAIN_TRACING_V2` is set), because nothing of a learner may reach a processor that the registry does not list (FAM-P2, Dependency Rule 3); the constitution's wording of the exception and the comment on `asyncpg` in
  `pyproject.toml` are the coordinating session's and `009`'s (S)
- [ ] T161 The graph (`application/turn_state.py`, `graph.py`, `parallel.py`, replacing `application/runner.py` and `checkpoint.py`): the state of [contracts/turn-graph.md](./contracts/turn-graph.md) with its reducers and `store_version`; `build_turn_graph(ports, saver)` wiring the nodes
  of T125 as the contract's edges, with `interrupt()` in `ingest`; the `entry` node that validates a checkpoint against the store (usable when its version is the store's, or the store is one command ahead by the checkpoint's own node; otherwise discarded) and routes by `next(s)` (S-P2.4);
  the pair `guard_in` and `understand` as two parallel branches that write disjoint keys, with the order-independent join and the shuffle hook (EVL-P2); compiled with the checkpointer and durability `sync`; unit tests over the in-memory saver, tests first (L)
- [ ] T162 The turn driver (`application/turn_driver.py`): the held utterances (three at most, in arrival order, TUT-Q8) offered to `ingest`, with the input guard run when one is taken; the silence timer and its default (TUT-Q11), which resumes `ingest` with a `Silence` whose id derives from the prompt's id, and the pause after two
  consecutive silences (`NoResponse`); **the configuration check that the silence timer is longer than the voice gateway's largest silence window** (`end_silence_ms`, 6,000 ms, `006` VOX-D23, VOX-Q18: a shorter value is refused at start); the budget timer; the fencing by epoch (no model call, no write and no speech from a driver whose epoch
  is not the store's); feeding the graph (`invoke` and `Command(resume=...)`); the entry on a connection (`resume`, then the first move `ReEngage`); re-arming the timers from `next(rehydrate(store))` after a restart; `tests/unit/tutoring/test_turn_driver.py` with a fake clock (M)
- [ ] T163 The checkpointer adapter and its migration (`adapters/checkpointer.py`, `009`'s migrator): `make_checkpointer` returns LangGraph's `PostgresSaver` over a psycopg connection opened in the learner's scope, the connection's `search_path` set to the schema `tutoring_cp` (the library's table names are unqualified in the version pinned); the schema and the library's tables are
  created by the platform's migrator from the library's own DDL, never by the library at run time, with a test that the migrated tables equal the pinned version's; the grants (the application role reads and writes them and has no DDL; the purge role deletes by the learner column that `009` adds, PLT-D39); the isolation of the library's tables, which are keyed by `thread_id` (the session id) and carry no learner column of their own:
  forced row-level security by the learner's scope, through the column that `009`'s migration adds with a default from the transaction's scope setting (PLT-D39: decided; the policy that reads `tutoring.session_index` is not used), accepted by `009`'s row-level-security lint (rule `no-learner-column`); the checkpointer takes its connection from the platform's scoped-connection module (`009` T133: a lease held around each operation, with the gate token); a test, as a login that is no superuser, that another learner's thread is neither read nor written (PLT-P2);
  `delete_thread(session_id)` for the retention (M)
- [ ] T164 The contract test that the graph and the domain agree (`tests/contract/tutoring/test_graph_domain_agreement.py`, `tests/property/tutoring/test_graph_agreement.py`): for scripted sessions and Hypothesis-drawn ones (the battery of T110), the commands the graph commits equal those of a reference loop that calls `rehydrate`, `next_step`, `decide` and the policy directly over the same scripted ports; at every node the state's
  `allowed`, `chosen_move` and route equal the domain's `envelope`, `policy` and `next`; the graph never writes an event of its own and never takes a decision that `decide` refuses; a mutant of the routing table or of the checkpoint validation is caught; the same test on the in-memory saver and, in the integration tier, on the PostgreSQL saver (M)
- [ ] T165 Mutation on the graph's glue code: `tools/run_mutmut.py` configured for `application/graph.py`, `nodes.py`, `turn_state.py`, `parallel.py`, `turn_driver.py` and `adapters/checkpointer.py` (the wiring of the edges, the checkpoint validation, the counter, the fencing check and the timers are what a mutation can change without failing a test of the domain): at least 80 % killed on these modules, every survivor
  triaged as equivalent with a written reason, the figure in plan.md "As built" beside T154's (SC-TUT-6) (M)
- [ ] T166 The telemetry spans (supersedes T101): a `graph.node` span per node (the node, the attempt, the outcome, the duration) and a `turn.latency` span per turn (the end-of-speech decision to the first audio), with the attempt and fallback counters, emitted by the graph's nodes and the driver through `platform.telemetry`; pseudonymous ids and timings only; the test that no span or attribute carries a transcript, a draft or a name, with sentinel strings seeded into a scripted session
  (Constitution VIII, PLT-P1); the latency budget (SC-TUT-3) is read from the spans, which the bake-off harness of T090 reuses (M)
- [ ] T167 The checkpoint threads' lifecycle and the version pin: the retention job (`application/inactivity.py`, T063's) deletes the thread of a session closed or abandoned beyond the retention (`delete_thread`); `TutoringPurgeTarget` (T097) deletes the threads of a learner's sessions with the rest, and `tests/integration/cross/test_deletion.py` finds none left; `tests/unit/tutoring/test_graph_pins.py`, a test that fails when the installed `langgraph`, `langgraph-checkpoint-postgres` or `psycopg` differs from the versions recorded for the crash matrix, so that
  an upgrade re-runs the matrix with the checkpoint intact, deleted and rewound (TUT-Q19) (M)
