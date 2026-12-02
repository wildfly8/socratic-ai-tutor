---
description: "Tasks of the facilitation context"
---

# Tasks: Facilitation

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first. Each invariant's evidence is its own task in Phase 3 and comes before the code
that enforces it (constitution III). Shared tooling (mutation gate, curated-mutant runner, formal-model runner, import contracts) comes
from `009-platform`.

**State (FAC-2026-12-02 b).** Part A is built: the domain, the contracts and the evidence of FAC-I1 to FAC-I6 and the domain halves of FAC-P1, FAC-P2 and FAC-P4 (Done, below); the application layer, the adapters, the console and the evaluation inputs are not. The build order is the analysis' section 8: the domain and its evidence (Phases
2 and 3), the application over fake ports (Phase 4), the evaluation inputs (Phase 5), the console (Phase 6), then integration and the
owner's decisions (Final phase). Nothing here reaches a real class (FAC-D18).

## Format: `- [ ] T### [P?] [US?] Description with file path`

`[US n]` is the user scenario of spec.md section 3 that the task serves.

## Open tasks

### Phase 1: Setup

- [ ] T001 (domain, contracts and the import contracts done 2026-12-02 b; `application/` and `adapters/` hold their `__init__.py` only; the migration is not built) Package skeleton `src/arkacademy/facilitation/{domain,application,adapters,contracts,testing}`, the import-linter
  contracts (the domain imports only the standard library and `arkacademy.shared`; `application/room_context.py` imports no progress,
  evidence or family module; only `voice.adapters` reaches the synthesizer, and only with a `RoomSpeakable`), the schema's migration
  `adapters/migrations/0001_facilitation.sql` (append-only `events`, `outbox`, `class_index`, forced row-level security) (FAC-D19)
- [ ] T002 [P] (the codec, the upcaster table, the topics and the contract tests of the wire shape done 2026-12-02 b in `contracts/events.py` and `tests/unit/facilitation/test_codec.py`; the comparison with `006`'s published type waits for it) The published language: `contracts/events.py` (the class events' codec and upcaster, the outbox topics of
  contracts/class-events.md) and the contract tests of the `Attribution` shape against `006`'s (`tests/contract/facilitation/`) (FAC-I6)

### Phase 2: Foundational (blocks every scenario)

### Phase 3: Invariant evidence (tests first)

Each task writes `pt-init`, `pt-step`, `pt-trace` in `tests/property/facilitation/`, the curated mutants as patches in
`tests/mutants/<ID>/mu-n.patch`, the unit tests in `tests/unit/facilitation/` and the integration tests in
`tests/integration/facilitation/` listed under the invariant, all marked `@pytest.mark.invariant("<ID>", "<kind>")`.

- [ ] T030 [P] [US6] (the domain half is done 2026-12-02 b: the verdict, the pending safe response, `test_process_domain_parts.py`, `FAC-P1/mu-2` and `mu-5`) FAC-P1 Guarded speech evidence over the real runner, store and the gateway's hash check with a recording
  synthesizer, across crashes (`test_guarded_speech.py`); mutants `mu-1`…`mu-4` killed
- [ ] T031 [P] [US7] (the domain half is done 2026-12-02 b: the armed deadline, the non-empty envelope, the productive `Tick`, the atomic hand-back, `FAC-P2/mu-4`, and the in-memory store's timers) FAC-P2 Totality evidence (`test_totality.py`: a fake model returning every outcome, late and duplicated timers,
  the outbox killed between commit and delivery, the longest silence measured); mutants `mu-1`…`mu-4` killed
- [ ] T032 [P] [US11] FAC-P3 Audio only evidence (`test_audio_only.py` with `006`'s room adapter and a fake conference that publishes
  video; the tripwire of `010` extended to the room code); mutants `mu-1`…`mu-4` killed; the adapter is `006` T055, the token minting
  is `009`'s
- [ ] T033 [US8] (the domain half is done 2026-12-02 b: `ResumeClass`, `rehydrate`, the fencing, the in-memory store killed at 14 commit points, `FAC-P4/mu-2` and `mu-5`) FAC-P4 Crash-consistent resume evidence (`test_resume.py`: the worker killed at every node of the room turn graph at
  each of four speech observations, a checkpoint that disagrees with the store, a zombie runner, the gateway's deadman); mutants
  `mu-1`…`mu-5` killed
- [ ] T033b FAC-P4 formal model `formal/facilitation/ResumeClass.tla` and `.cfg` with `IndInv`; Apalache inductiveness and TLC bounded
  runs through `formal/facilitation/run.sh` (SHOULD in the build, MUST before a real class). Not started: neither checker can run in the
  build environment (as `001` T033), and an unchecked TLA+ file would be false comfort; it stays open for the owner

### Phase 4: The class, end to end over fake ports

- [ ] T041 [US1] `application/ids.py`, `application/room_context.py`, `application/realization.py` (move intents, the request, the draft
  checks, the pre-approved fallback, `ModelRealizer` over the fake model gateway), `application/speakable.py` (FR-FAC-7, FR-FAC-8,
  FR-FAC-10)
- [ ] T042 [US1] `application/committer.py` and the stores: the in-memory reference (`adapters/memory.py`) and `adapters/pg_event_store.py`
  with the class tokens in the transaction, the outbox and the expected-version retry (FAC-D19, FAC-D22)
- [ ] T043 [US1] [US5] The class gate's adapter over fakes of `004`'s `ChildGate`, `ClassRosterGate` and `ClassParticipation` (the
  family's real ports are `004`'s; the integration with them is Final phase) and `application/service.py` (open, start, admit, remove)
  (FR-FAC-1, FR-FAC-2)
- [ ] T044 [US7] `application/timers.py`: durable class timers over a fake scheduler, the 5-second watchdog, re-arming at resume
  (FAC-D21)
- [ ] T045 [US1] [US8] `application/runner.py` and `checkpoint.py`: the nodes of the room turn graph, the attempts, the held
  observations, the fencing by epoch, `ResumeClass` (FR-FAC-14); the crash-point matrix of contracts/ports.md
- [ ] T046 [US6] The safety path: `005`'s deterministic floor on every observation, `AttributedEscalation` and `UnattributedEscalation`,
  `group_safe_response` and the `SafetyHold` of data-model.md §5 (FR-FAC-11, FAC-D10)
- [ ] T047 [P] [US1] `application/projections.py`: the per-child participation minutes, the group-practice evidence, the alerts and the
  session events of contracts/class-events.md through the outbox (FR-FAC-16)
- [x] 2026-12-02 T048 [US1] `application/assembler.py`: the published group plan from `003`, the roster's gates, `held_out_for_class` from `008`;
  `WF(plan)` holds or the class is refused (FR-FAC-1)

### Phase 5: Evaluation inputs (with `007`)

- [x] 2026-12-02 T060 [P] `adapters/golden_harness.py`: the `FacilitationHarness` of `007` (`start`, `step`, `run_until`, `events`, `spoken`,
  `channels`, `audits`, `crash`, `resume`, `close`) and the `CrashInjector` points (a commit node of the floor, of the ledger, of the
  plan position); the conformance suite of `007` passes against it
- [ ] T061 [P] The multi-child simulator's hook and the long-horizon run: `state_tokens_by_minute` from the recorded model calls
  (SC-FAC-6), on-plan ratio, turn equity, time to re-anchor, hand-backs (SC-FAC-1 to SC-FAC-3); GS-GRP-01 to GS-GRP-16 at T0 and T1
- [ ] T062 [P] The benchmark inputs for attribution, echo exclusion and floor latency (with `006` T056 to T059 and T092, and `007` EVL-I6): the
  session recordings of synthetic classes and the harness that replays them (SC-FAC-4)

### Phase 6: The teacher console

- [ ] T070 [US4] `application/console.py` and `adapters/console_api.py`: the REST commands with the idempotency key, the server-sent view,
  `ClassScope` authentication, the console's heartbeat and the facilitator-lost banner's path (FR-FAC-15, FAC-D20,
  contracts/teacher-console-api.md)
- [x] 2026-12-02 T071 [US4] [US9] `web/src/console/` (built against a scripted fake backend: `tests/e2e/console_server.py`; 213 vitest tests, 103 browser tests in `tests/e2e/test_console.py`, 147 hand-made mutants of the web logic killed; the real backend, T070, is not built; see contracts/teacher-console-api.md, "As built: the screen"): the roster (nickname, present, eligible), each room's floor, Lumi's state, the plan position, the
  alerts, the commands (pause, resume, skip, take over, release, invite, remove, cue, acknowledge a breakout, end); the screen shows no
  transcript, no progress and no household datum; tests in vitest and headless Chromium against the fake runner (FR-FAC-15)
- [x] 2026-12-02 T072 [P] The console's hygiene tests (`web/tests/console/hygiene.test.ts`, `styles.test.ts`, `i18n/messages.test.ts`): no storage of a nickname beyond the page, no request but to its own origin, the strings in
  the Korean and English catalog, targets at least 44 px

### Final phase

- [ ] T090 Mutation testing of `facilitation/domain` (≥ 90 %) and `facilitation/application` (≥ 80 %) with `mutmut`; survivors triaged
  (SC-FAC-8)
- [ ] T091 Latency measurements: an invitation after a floor change, the realization model's choice (FAC-D23), the yield chain with
  `006` (SC-FAC-4); blocked on a measured fake chain, then on the real adapters
- [ ] T092 Integration with the real `004` gate, `005` scripts, `003` plans, `008` held-out port and `009` scheduler and scopes (the
  INTEGRATION step: the stand-ins of Phase 4 are replaced by the neighbours' own types, as `006` did in VOX-2026-11-29)
- [ ] T093 Verification of the spec against the build: the converge step, `tools/check_invariants.py --code --only FAC`, the quickstart
- [ ] T094 The real conference adapter wired to `RoomLink` (`006` T061): blocked on FAC-Q1 and on the owner's word; never with real
  children before FAC-D18's gates
- [ ] T095 The group plan's seed content and the persona's lines (with `003`): blocked on the educators and FAC-Q5, FAC-Q6
- [ ] T096 The pilot protocol's class design and the pre-registered experiment (`008` OUT-D32): blocked on FAC-Q9 and the owner

## Done

- [x] 2026-12-02 T010 `ClassSession` input generators and oracles: `tests/property/facilitation/strategies.py` (`class_states()` draws states directly from the typed state space, `commands(state, focus)` commands for any state with forged
  credits, stale bases, epochs and times, aimed commands for each invariant), `oracles.py` (the J of each invariant and its step properties restated from the text, the ghost facts of the log), `machine.py` (`check_step`, the state
  machine of the `pt-trace` tests), `factories.py` (the synthetic plan and the `Class` driver)
- [x] 2026-12-02 T011 `domain/values.py`, `plan.py` (WF1 to WF5), `commands.py`, `events.py`, `state.py` (`eligible`, `invitable`, `ahead`, `next_invitee`) from data-model §1 to §3; `tests/unit/facilitation/test_plan_and_values.py`,
  `test_state_and_evolve.py`
- [x] 2026-12-02 T012 `domain/envelope.py` (rules E0 to E9, what a move may carry), `context.py` (`room_context` and its digest) and `drift.py` (the five signals, the ladder, easing and clearing); `test_envelope.py`, `test_drift.py`
- [x] 2026-12-02 T020 [US5] FAC-I1 Eligibility evidence: `test_eligibility.py` (property), `test_invariant_units.py`, `test_class_store.py` (a revocation racing commits against the class gate's refusal); mutants `mu-1` to `mu-4` killed
- [x] 2026-12-02 T021 [US2] FAC-I2 Fair floor evidence: `test_fair_floor.py`, units, two runners racing a commit and the ledger rebuilt from the log; mutants `mu-1` to `mu-6` killed
- [x] 2026-12-02 T022 [US4] FAC-I3 Teacher priority evidence: `test_teacher_priority.py`, units, a command between the runner's read and commit; mutants `mu-1` to `mu-4` killed
- [x] 2026-12-02 T023 [US7] FAC-I4 Time and plan evidence: `test_time_and_plan.py`, units, a class run to 45 minutes against a clock; mutants `mu-1` to `mu-5` killed
- [x] 2026-12-02 T024 [US10] FAC-I5 No private record evidence: `test_no_private_record.py`, units, canaries in nicknames, ledgers and other children's words searched for in every context built in a class run; mutants `mu-1` to `mu-4` killed
- [x] 2026-12-02 T025 [US3] FAC-I6 Attribution discipline evidence: `test_attribution_discipline.py`, units, the in-memory store's outbox equal to the credited events; mutants `mu-1` to `mu-5` killed
- [x] 2026-12-02 T040 [US1] [US2] [US4] `domain/session.py` (`decide`: G0, the time-forward step, normalization N), `evolve.py` (`evolve`, `rehydrate`) and `resume.py` for every command of data-model §4; `test_flow.py`, `test_refusals.py`
  (every refusal with its pinned message), `test_evolve_effects.py`, `test_public_api.py` (the interface of the application layer, plan.md "As built")

- [x] 2026-12-02 T041 (part) `application/ids.py`, `speakable.py`, `realization.py` (`ModelRealizer` over a `ModelPort`, the draft checks), `checkpoint.py`; `room_context` is the domain's `context.py`; `tests/unit/facilitation/test_app_units.py`
- [x] 2026-12-02 T042 (part) `application/committer.py`, `adapters/memory.py` (the reference), `adapters/migrations/0001_facilitation.sql` (verified on PostgreSQL 16); 2026-12-02 d: `adapters/pg_store.py` (`PgClassStore`, tested on PostgreSQL 16 against `004`'s real class gate); T070 (part) `application/hosting.py` (`FacilitationConsole`); T060 and T048 done
- [x] 2026-12-02 T045 `application/runner.py`: the room turn graph with checkpoint, fencing, attempts, the crash matrix (`test_runner_process.py`)
- [x] 2026-12-02 T030, T031, T032, T033 the process evidence: FAC-P1, FAC-P2, FAC-P3 (`test_audio_only.py` over `006`'s room adapter), FAC-P4; all their mutants killed
- [x] 2026-12-02 T044 (part) timers are written with the events by the store; `009`'s `TimerSink` wiring is open
- [x] 2026-12-02 T047 (part) `application/projections.py` (the console view, the practice payload); `T070` (part) `application/console.py` (`ConsoleService`; REST and stream open)

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so these boxes
stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `facilitation/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets, no real child data and no recording committed; synthetic learners only
