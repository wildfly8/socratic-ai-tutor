---
description: "Tasks of the tutoring context"
---

# Tasks: Tutoring

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first. Each invariant's evidence is its own task in Phase 3 and comes
before the code that enforces it (constitution III). Shared tooling (mutation gate, curated-mutant runner, formal-model
runner, import contracts) comes from `009-platform`.

## Format: `- [ ] T### [P?] [US?] Description with file path`

## Open tasks

### Phase 1: Setup

- [ ] T001 Package skeleton `src/arkacademy/tutoring/{domain,application,adapters,contracts}/__init__.py`; import-linter
  entries (domain imports only the standard library and `arkacademy.shared`) in `pyproject.toml` (`009-platform` T005)
- [ ] T002 [P] Migration `src/arkacademy/tutoring/adapters/migrations/0001_tutoring.sql`: `events` (unique
  `(session_id, version)` and `(session_id, cmd_id)`), `outbox`, `session_index`; grants without `UPDATE`/`DELETE` on
  `events` (A1, A2, TUT-D13)
- [ ] T003 [P] `PostgresSaver` setup on schema `tutoring_cp` in `src/arkacademy/tutoring/adapters/checkpointer.py`
  (TUT-D12)

### Phase 2: Foundational (blocks every scenario)

- [ ] T010 Values, commands and events of data-model §1 and §4 in `src/arkacademy/tutoring/domain/{commands,events}.py`
- [ ] T011 `SessionPlan`, `Step` and WF1–WF5 in `src/arkacademy/tutoring/domain/plan.py`
- [ ] T012 Hypothesis strategies: plans, J-state generators per invariant, commands (valid and invalid) in
  `tests/property/tutoring/strategies.py`
- [ ] T013 Stateful machine over `decide`/`evolve` with every J as an `@invariant()` in
  `tests/property/tutoring/machine.py`
- [ ] T014 [P] `IT-TUT-RH` rehydration round trip (random traces through the PostgreSQL repository, every J on the
  rehydrated state) in `tests/integration/tutoring/test_rehydration.py`

### Phase 3: Invariant evidence (tests first)

Each task writes `pt-init`, `pt-step`, `pt-trace` in `tests/property/tutoring/`, the curated mutants as patches in
`tests/mutants/<ID>/mu-n.patch`, the unit tests in `tests/unit/tutoring/` and the integration tests in
`tests/integration/tutoring/` listed under the invariant, all marked `@pytest.mark.invariant("<ID>", "<kind>")`.

- [ ] T020 [P] TUT-I1 evidence (lifecycle): property suite, mutants `mu-1`…`mu-3`, unit and integration tests in
  `tests/property/tutoring/test_lifecycle.py`
- [ ] T021 [P] TUT-I2 evidence (command identity, fencing, time): property suite, mutants `mu-1`…`mu-4`, concurrent
  same-id commit test in `tests/integration/tutoring/test_command_identity.py`
- [ ] T022 [P] TUT-I3 evidence (one open question, attribution): property suite, mutants `mu-1`…`mu-4` in
  `tests/property/tutoring/test_attribution.py`
- [ ] T023 [P] TUT-I4 evidence (hint ladder): property suite, mutants `mu-1`…`mu-4` in
  `tests/property/tutoring/test_hint_ladder.py`
- [ ] T024 [P] TUT-I5 evidence (hint versus answer): property suite over the full grid, mutants `mu-1`…`mu-4` in
  `tests/property/tutoring/test_reveal_discipline.py`
- [ ] T025 [P] TUT-I6 evidence (concealment): property suite, metamorphic properties of `leaks` (including Hangul
  transliterations followed by particles), mutants `mu-1`…`mu-5`, WF5 over the seed plans in
  `tests/property/tutoring/test_concealment.py`
- [ ] T026 [P] TUT-I7 evidence (learned-set soundness and the evidence grade): property suite with responses of both
  grades, mutants `mu-1`…`mu-6`, outbox-equals-log test with grades, the upcaster of pre-grade events in
  `tests/property/tutoring/test_learned.py`
- [ ] T027 [P] TUT-I8 evidence (five recovery items): property suite checking `resume(s)` after every step, mutants
  `mu-1`…`mu-4`, stored-projection test in `tests/property/tutoring/test_resume_context.py`
- [ ] T028 [P] TUT-I9 evidence (stop and budget): property suite with random clock advances, mutants `mu-1`…`mu-4` in
  `tests/property/tutoring/test_stop_budget.py`
- [ ] T029 [P] TUT-I10 evidence (safety stop): property suite, mutants `mu-1`…`mu-3` in
  `tests/property/tutoring/test_safety_stop.py`
- [ ] T030 [P] TUT-P1 evidence (guarded speech): protocol property suite with a recording synthesizer, mutants
  `mu-1`…`mu-4`, end-to-end integration across crashes in `tests/integration/tutoring/test_guarded_speech.py`
- [ ] T031 [P] TUT-P2 evidence (crash-consistent resume): Hypothesis state machine over the real turn graph with crash
  injection, mutants `mu-1`…`mu-5`, the crash-point matrix and the device-switch test in
  `tests/integration/tutoring/test_crash_matrix.py`
- [ ] T032 [P] TUT-P3 evidence (turn totality): property suite with a random fake model, mutants `mu-1`…`mu-4`,
  record/replay integration in `tests/integration/tutoring/test_turn_totality.py`
- [ ] T033 TUT-P2 formal model `formal/tutoring/ResumeProtocol.tla` and `.cfg` with `IndInv`; Apalache inductiveness and
  TLC bounded runs through `formal/tutoring/run.sh` (MUST before the pilot)

### Phase 4: Scenario 1, the canonical lesson (P1) 🎯

- [ ] T040 [US1] `LessonSession` `decide`/`evolve` (§5, §7) in `src/arkacademy/tutoring/domain/session.py` (TUT-I1–I10)
- [ ] T041 [US1] Envelope, `forbidden`, policy (§6) in `src/arkacademy/tutoring/domain/envelope.py` (FR-TUT-3)
- [ ] T042 [US1] Matcher with child-tolerant phonetic distance in `src/arkacademy/tutoring/application/understanding.py`
  (FR-TUT-4, TUT-D7)
- [ ] T043 [P] [US1] Classifier adapter over the model gateway in `src/arkacademy/tutoring/adapters/classifier_claude.py`
  (TUT-D15)
- [ ] T044 [US1] Realization intents, prompt assembly with cached prefix, attempts and fallback selection in
  `src/arkacademy/tutoring/application/realization.py` and `adapters/realizer_claude.py` (FR-TUT-5, TUT-P3)
- [ ] T045 [US1] Deterministic command ids in `src/arkacademy/tutoring/application/ids.py` (TUT-D3)
- [ ] T046 [US1] Repository (decide-in-transaction, adopt, outbox, gate share lock) in
  `src/arkacademy/tutoring/adapters/pg_event_store.py` (TUT-D13)
- [ ] T047 [US1] Turn graph nodes and routing of [contracts/turn-graph.md](./contracts/turn-graph.md) in
  `src/arkacademy/tutoring/application/turn_graph.py` (FR-TUT-9)
- [ ] T048 [US1] Lesson assembler (course, due reviews, held-out, WF) in
  `src/arkacademy/tutoring/application/assembler.py` (FR-TUT-2)
- [ ] T049 [US1] Application service start with the child-gate co-transaction in
  `src/arkacademy/tutoring/application/service.py` (FR-TUT-1, FAM-D3)

### Phase 5: Scenarios 2 and 3, the ladder and frustration (P1)

- [ ] T050 [US2] Hint-level intents (story cue, meaning cue, first sound) and their fallbacks in
  `src/arkacademy/tutoring/application/realization.py` (FR-TUT-6)
- [ ] T051 [US3] Reveal and echo intents (FR-TUT-7); frustration weights as plan parameters (TUT-D6)

### Phase 6: Scenario 4, resume (P1)

- [ ] T060 [US4] `resume(s)` and `next(s)` in `src/arkacademy/tutoring/domain/resume.py` (§8)
- [ ] T061 [US4] `service.resume` (epoch, `ReEngage`, recap after 24 h, discard after 30 s) (FR-TUT-10, TUT-D11)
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

### Final phase: Polish and cross-cutting

- [ ] T090 Latency bake-off harness and report in `tests/bench/turn_latency.py` (TUT-Q2, SC-TUT-3); decision by the owner
- [ ] T091 Explainability fields of FR-TUT-15 asserted in golden T1
- [ ] T092 Plan "As built and measurements" entry and quickstart numbers after the first end-to-end run

## Later (after `010-vision`'s gate opens; not in the pilot build)

- [ ] T095 Perception cues: the policy's check-in preference, and the signal non-interference invariant (the envelope,
  `learned`, the ladder, `frus` and the evidence are equal with and without cues) with its proof, differential property
  test and mutants, as an amendment of this context (FR-TUT-21, TUT-D22)

## Done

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
