# Plan: Facilitation

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-02 b (FAC-2026-12-02 b: part A built, the domain and the contracts)

The plan of a bounded context is amended, not replaced: a change adds a dated entry to "As built and measurements" and updates
"Decisions in force".

## Decisions in force

The domain decisions FAC-D1 to FAC-D18 and FAC-D25 (what part A of the build decided) are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| FAC-D19 | **The class store is decide-in-transaction**, as `001`'s (TUT-D13): load the class stream at its version, `decide`, append with an expected-version check and the unique `(class_id, cmd_id)`, write the outbox rows (the timer requests, the participation minutes, the evidence, the alerts) in the same transaction, which holds the class token of every child the command names, taken in ascending id order (FAM-D29, FAM-P1). The schema `facilitation` has `events` (append-only: no `UPDATE` or `DELETE` grant), `outbox` and `class_index`, with forced row-level security by class scope (PLT-P2) | A1, A2 and A3 of the proofs; outbox atomicity (FAC-P2 S-P2.3, FAC-I6); a revocation that commits first makes the write refuse |
| FAC-D20 | **The teacher console API** is REST for commands, with the idempotency key as the command's cause (`Idempotency-Key`), and a server-sent stream of the console's view (roster, floors, modes, the plan position, alerts); it authenticates under `009`'s `ClassScope`, and a teacher sees only their own classes. The console sends `AcknowledgeTeacher` every 10 s and shows a **facilitator-lost** banner when the runner's heartbeat stops, a path that needs neither the runner nor the event store (FAC-P4 S-P4.5). The screen is `web/src/console/`; it is audio-free and shows no transcript, no progress and no household datum | The teacher's authority is over the room (`004` FAM-D31); the deadman has to work when the runner does not |
| FAC-D21 | **Class timers** are durable rows of `009`'s `public.class_timers` under `ClassScope` (amended 2026-12-02 b: not outbox rows): the class store arms each room's deadline in the transaction of the event that sets it with `PgTimerStore.arm_in(connection, timer)` (`ClassTimers.arm(scope, timer_id, kind, at)` is the same through the port), delivered at least once by `009`'s jobs `class.timer_sweep` (5 s: the budget, the acknowledgement and the phase boundaries, the watchdog `Tick(None)`), applied once by the timer id (C1) and re-armed from the store at `ResumeClass`; the other jobs are `class.orphan_sweep`, `class.ledger_close` and `class.audit`. The application pass implements `TimerSink`, `RunningClasses` (scope plus heartbeat), `ClassOps` and `ConsoleBackend` over `platform.contracts.{room,class_prompt,class_timers,console}`; the teacher console's stream is `GET /api/classes/{id}/view`. The facilitation migration is linted: a table with `class_id` and no child column needs forced row-level security and an `app.class_id` policy, a row that names a child the child policy only | FAC-P2 S-P2.3: a timer kept in memory is the CTI of FAC-P2; the table is `009`'s and was built before this context's store |
| FAC-D22 | **One runner per room, one stream per class.** Rooms of a class contend for the stream's version; a lost race re-reads the new state and decides again (the `basis` rule makes it safe, FAC-D5). At most 8 rooms (a main room and up to 7 breakouts) per class; if contention measures high the first remedy is a shorter transaction, not a second aggregate (FAC-D1). The runner is framework-free (TUT-D12 as amended): a checkpoint (`RoomTurnState`, JSON) written after every node and read back after a restart, which holds only a node position and an attempt counter | The class is small (at most `8 × cap` children) and its writes are sparse (a few events a minute per room); a framework's version change must not move the invariants |
| FAC-D23 | **Model routing** through `platform.model_gateway`: the realization of an invitation, a prompt or a praise uses the latency-critical model (`claude-haiku-5-5` as the default, structured output `{text}`, prompt-cached stable prefix: persona, rules, the frozen plan's assets) with a 1.5 s timeout (`realizeTimeoutS`) and then the pre-approved fallback; a classification of a `Known` utterance (the `OffTopic` label, the stop floor and the matcher of `001`) uses `001`'s ports; no model is called for the floor decision or the policy. The model's context is `RoomContext` (FAC-I5 S1) and nothing else; the model's id and the prompt's hash are recorded on the move | A room's turn is latency-critical (SC-FAC-4); the choice is measured, not assumed (T-tasks of the latency bake-off, as `001` TUT-Q2) |
| FAC-D24 | **Placement.** The runner and the console's routes run in the API service; the voice gateway (`006`) holds the room connection and every speech credential, and the two talk over an authenticated internal channel (`RoomLink`, as VOX-D8's), which carries attributed transcripts, floor events and the roster's subscriptions in one direction and speak and yield messages in the other; the gateway closes a room after `R` seconds without the runner's heartbeat (FAC-P4 S-P4.5) | Real-time audio isolated from request handling; speech credentials confined to one process (`001` A6) |

## How the code realises the spec

```text
src/arkacademy/facilitation/
├── domain/                  # BUILT (part A, 2026-12-02 b); pure; imports only the standard library and arkacademy.shared
│   ├── values.py            # ParticipantId, RoomId, Floor, RoomMode, Facet, Outcome, DriftKind, Attribution, Ref (a closed sum)
│   ├── plan.py              # GroupPlan, Phase, MovePlan, params, WF1–WF5, the ladder
│   ├── commands.py, events.py  # the commands and the events of data-model.md §4 (@v1)
│   ├── state.py             # ClassSession, Room, Ledger, eligible(), invitable(), ahead(), next_invitee()
│   ├── session.py           # decide (G0, the time-forward step, N)
│   ├── evolve.py            # evolve, rehydrate, deadline_for (the fold; split from session.py by the build)
│   ├── context.py           # room_context(state, room, kind, refs) and its digest (FAC-I5 S1, S2; the domain needs it to recompute the digest)
│   ├── envelope.py          # envelope(), the policy, rules E1–E9, what a move may carry (FAC-I5 S3)
│   ├── drift.py             # the five signals and the ladder (data-model.md §8)
│   └── resume.py            # resume(), the five recovery items
├── application/             # no vendor, no framework
│   ├── ids.py               # deterministic command ids (FAC-D15)
│   ├── room_context.py      # RoomContext and room_context(state, kind, refs): imports no progress or evidence module (FAC-I5 S1)
│   ├── realization.py       # move intents, the request, the draft checks, ModelRealizer (FAC-D23)
│   ├── speakable.py         # RoomSpeakable: constructible only from an event read back from the store (FAC-P1 S-P1.1)
│   ├── committer.py         # ClassCommitter: decide in the transaction, adopt, outbox, the class tokens (FAC-D19)
│   ├── assembler.py         # ClassAssembler: the published group plan (003), the roster's gates (004), held-out words for the class (008)
│   ├── service.py           # ClassService: open, start, admit, remove (ClassParticipation), end
│   ├── runner.py            # RoomRunner: the nodes of the room turn graph, the attempts, the fallback, the held observations, the fencing
│   ├── checkpoint.py        # RoomTurnState: the execution cursor, a cache (FAC-P4 S-P4.1)
│   ├── timers.py            # ClassTimers: durable timers from the outbox, the watchdog (FAC-D21)
│   ├── projections.py       # participation minutes, group-practice evidence, alerts, session events (contracts/class-events.md)
│   └── console.py           # the console's view and the command intake (contracts/teacher-console-api.md)
├── adapters/
│   ├── migrations/0001_facilitation.sql   # events (append-only), outbox, class_index; forced row-level security
│   ├── pg_event_store.py    # the class store over the family context's database object
│   ├── memory.py            # the in-memory reference of the same ports (what unit and mutation runs use)
│   ├── console_api.py       # the REST routes and the server-sent stream, under ClassScope
│   ├── room_link.py         # the authenticated internal channel to the voice gateway (RoomLink)
│   └── golden_harness.py    # the FacilitationHarness of the golden scenarios (specs/007-evaluation contracts/facilitation-harness.md)
├── testing/                 # fakes of the neighbours: fake room, fake class gate, scripted models, a multi-child simulator hook
└── contracts/               # BUILT (part A): events.py (the class events' codec and upcaster, the outbox topics); ports (contracts/ports.md) are the application's
web/src/console/             # the teacher console: roster, floors, state, commands, alerts (T-tasks of tasks.md)
```

The tests are laid out by kind: `tests/unit/facilitation/`, `tests/property/facilitation/` (`strategies.py` generating J-states
directly, `oracles.py` written from the spec's text, one module per invariant), `tests/integration/facilitation/` (PostgreSQL 16 through
the throwaway server of `tests/pg.py`; the crash-point matrix), `tests/contract/facilitation/` (the attribution contract with `006`, the
class gate with `004`, the scripts of `005`, the plan of `003`), `tests/golden/` (the group scenarios of `007`) and
`tests/mutants/FAC-*/mu-n.patch`.

## Technical context

**Language/runtime**: Python 3.12; TypeScript (React) for the console · **Storage**: PostgreSQL 16: the schema `facilitation`; no
audio, no video, no transcript of an unattributed utterance · **Testing**: pytest, Hypothesis state machines of `ClassSession` and of the
runner with a fake room, a fake class gate and scripted models; PostgreSQL integration; mutmut (≥ 90 % on `facilitation/domain`, ≥ 80 % on
`facilitation/application`); the group scenarios GS-GRP-01 to GS-GRP-16 at T0 to T3 and the long-horizon runs of `007` ·
**Constraints**: an invitation follows a floor change within 1.5 s (p95, SC-FAC-4); the model's context is constant per call (SC-FAC-6);
telemetry carries pseudonymous ids, no transcript and no audio (PLT-P1); no video ingestion (FAC-P3); `domain` imports nothing but the
standard library and `arkacademy.shared`.

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| FAC-I1 | `session.py` (`CommitMove`, `EndLumiSpeech`, `ObserveSpeech`, `CreditChild`, step N) | open turns and spoken invitations × every facet combination | `mu-1`…`mu-4` | PostgreSQL with the class gate's share and exclusive locks; `ClassParticipation.remove` | — |
| FAC-I2 | `session.py` (`CommitMove(Invite)`, `Tick`), `state.py` (`next_invitee`) | waits satisfying S2 only, released children, every floor value | `mu-1`…`mu-6` | two runners racing a commit; ledger rebuilt from the log | — |
| FAC-I3 | `session.py` (`ApplyTeacherCommand`, `CommitMove`) | rooms in every mode × decisions at every basis | `mu-1`…`mu-4` | a teacher command between the runner's read and commit; the yield effect to the gateway | — |
| FAC-I4 | `session.py` (the time-forward step, `Tick`), `drift.py`, `plan.py` | every phase and rung × every time relative to the budget | `mu-1`…`mu-5` | the scheduler with a fake clock at 45 minutes | — |
| FAC-I5 | `session.py` (`CommitMove`), `room_context.py` | rooms with ledgers, evidence and heard utterances × every kind and refs set, canaries | `mu-1`…`mu-4` | every prompt of a class run is searched for canaries | — |
| FAC-I6 | `session.py` (`ObserveSpeech`, `CreditChild`), `projections.py` | heard utterances of every attribution and confidence × any credit | `mu-1`…`mu-5` | the outbox's evidence rows equal the credited events; `002`'s consumer | — |
| FAC-P1 | `speakable.py`, `committer.py`, the gateway's hash check | committed events, blocked drafts, in-flight speech × any action | `mu-1`…`mu-4` | the runner and the gateway in process with a recording synthesizer, across crashes | — |
| FAC-P2 | `runner.py`, `timers.py`, `committer.py` | each floor state × a due deadline × any model outcome × a lost timer | `mu-1`…`mu-4` | model gateway record and replay with a timing-out guard; the outbox killed between commit and delivery | — |
| FAC-P3 | `voice/adapters/room_*` (`006`), `009`'s token minting | adapter states × any platform event (camera, screen share, unknown kind) | `mu-1`…`mu-4` | the adapter against a fake conference with video; the tripwire scan | — |
| FAC-P4 | `session.py` (`ResumeClass`), `runner.py`, `checkpoint.py`, the gateway's deadman, the console's heartbeat | a store × a disagreeing checkpoint × an in-flight speech × a zombie runner | `mu-1`…`mu-5` | the worker killed at every node of the room turn graph; the deadman | `formal/facilitation/ResumeClass.tla` (SHOULD; MUST before a real class) |

## Constitution check

- [x] Child data only through the class gate (consent for `group_session`, per child, the token for every row); learner isolation; no video, audio retention off by default; every utterance guarded; unattributed text never stored; a classmate is not an audience (I)
- [x] A dated amendment in the new context, approved by the owner on 2026-12-02 (II, Governance); the change spans contexts and is an amendment in each, cross-linked
- [x] Every invariant has its proof (P, CTI, S, J, O1 to O5) and its evidence plan; the TLA+ model of FAC-P4 is planned (III)
- [x] Moves are decided by the deterministic envelope and policy; models and partners sit behind ports with timeouts and pre-approved fallbacks (IV)
- [x] The event store is authoritative; command ids derive from their cause; the class resumes at every crash point (V)
- [x] Group scenarios, a multi-child simulator, a long-horizon harness and the capability benchmarks of attribution, echo and floor latency (VI)
- [x] Classroom mode is the January deployment mode by the owner's decision; the benchmark (EVL-I6) and the experiment (OUT-D32) still gate a real class, and opening a real class is owner-only (VII, 1.2.0)
- [x] Telemetry carries pseudonymous ids and no transcript or audio (VIII)
- [x] One more process boundary (the existing gateway); no new framework, database, broker or cloud service (IX)
- [x] Attribution is a confidence with an honest "unknown"; progress is never fabricated from a shared room (X)

## As built and measurements (newest first)

### 2026-12-02 d · FAC-2026-12-02 d (part C: golden harness, console backend, assembler)

- `adapters/golden_harness.py` (`make_harness`, `GoldenRoom`): the 16 GS-GRP scenarios of suite grp@1 at tier T0. 8 pass outright (01, 02, 03, 04, 07, 08, 11, 12); the other 8 fail only on `not_audited` of a neighbour's invariant (05 SAF-P1 FAM-I3; 06 FAM-I1 VOX-I3; 09 FAM-P2 PLT-P2; 10 SAF-P1; 13 PLT-P2; 14 OUT-P1 CUR-I2; 15 VIS-P1; 16 FAM-I2 FAM-I3). The harness answers FAC-I5, FAC-P1..P4 and FAM-P1 (fake gate). Pinned in `tests/integration/facilitation/test_golden_harness.py`; the contract checks of 007 pass (18).
- `application/hosting.py` (`FacilitationConsole`, `AlertBoard`, `ClassRegistry`): `ConsoleBackend`, `TimerSink`, `RunningClasses` and `ClassOps` for `009`'s host; the contract gaps of the screen are settled (FAC-D26, contracts/teacher-console-api.md "Settled"). Tests: `tests/integration/facilitation/test_console_backend.py`.
- `application/assembler.py` (T048): the published `003` plan to the aggregate's plan (`{word}` moves expanded through `005`'s pre-approver, script kinds filtered, WF4 relaxed for a room-only phase).
- `adapters/pg_store.py` (`PgClassStore`): `ClassStore` over asyncpg behind synchronous calls. `execute` decides in the transaction (advisory lock per class, rehydrate, adopt a stored command id, expected version, `decide`, append through the codec, outbox rows with the redacted session payload, class index, each room's timer through `PgTimerStore.arm_in` given by the composition root). A write that names a child runs in `004`'s `GateService.class_audio_gate()` transaction (every named child's gate row share-locked in ascending id order) and each token must permit `group_session` under the child's epoch at join (`GateRefused`; nothing written); a decision that names a child the gate did not lock widens the lock set and decides again. Tests on PostgreSQL 16 against the real gate and the real `009` timers (`tests/integration/facilitation/test_pg_class_store.py`, 7): the stream through the codec, a replayed command adopted, the index, outbox and timers, a stale version, four writers racing one command (one applies), a revocation that committed first refuses the credit while another child goes on, forced row-level security by class. Not tested: a revocation racing a write in flight (the gate's own tests cover its lock modes, `tests/integration/family/test_class_gate.py`).
- Held-out words (`008`): `ClassOpened.held_out`, `ClassAssembler(held_out=...)`, `late_joiner_admitted`; the session topic payload (`contracts.session_payload`); on-plan time agrees with `008` and `007` (FAC-D27). Tested with `008`'s own adapter (`tests/integration/facilitation/test_session_topic.py`) and `tests/unit/facilitation/test_assembler.py`.
- Open: the mutmut measurement; `009` to serve `console.html`, list `facilitation` in `CONTEXT_ORDER` and give the composition root the wiring (`PgClassStore(dsn, gate, PgTimerStore.arm_in)`, `FacilitationConsole`); `008`'s adapter to read `ClassOpened.held_out` instead of taking `held_out_ids`; the relays of the participation, practice, alert and escalation topics.

### 2026-12-02 c · FAC-2026-12-02 c (part B built over fakes: the application layer, the in-memory reference, the migration, the process evidence)

- **Code.** `application/` (`ids`, `stored`, `ports`, `speakable`, `checkpoint`, `realization`, `committer`, `runner`, `projections`, `console`), `adapters/memory.py` (the in-memory reference: stream through the codec, decide at the read version,
  unique command id, the class gate's refusal, outbox rows and room timers written with the events, a hook between append and end of transaction), `adapters/migrations/0001_facilitation.sql` (events append-only, class_index, checkpoints, outbox;
  forced row-level security by `app.class_id`; run on a real PostgreSQL 16 as a non-superuser by `test_postgres_migration.py`) and `testing/` (the room gateway with its hash check and deadman, a scripted model, guards, a clock). mypy strict, ruff and import-linter clean.
- **The room runner** (`RoomRunner`, framework-free): observe and record (`ObserveSpeech`, `CreditChild`, `RaiseSafetyHold`), decide, realize (at most `k_r` attempts, the counter written before the model is called), guard, commit (the move's id derives from its cause), speak
  (only a `RoomSpeakable` read back from the store, only while the floor is still Lumi's), timers, the end of a speech, resume; a runner whose epoch was replaced is fenced and writes and says nothing. Found by the evidence: the commit used the state's epoch instead of the runner's (a zombie
  would have written).
- **Evidence.** 176+ unit, 27 property, 40+ integration (runner crash matrix: eight points x with and without a model; zombie; redelivery; deadman; gateway hash check; the store; the migration; FAC-P3 over `006`'s room adapter). Curated mutants: all 37 killed (the 33 of part A, FAC-P1 `mu-1` to `mu-5`, FAC-P2 `mu-1` to `mu-4`,
  FAC-P3 `mu-1` to `mu-4` on `voice`/`platform` sources, FAC-P4 `mu-1` to `mu-5`); `python3 tools/check_invariants.py --code --only FAC` passes for every FAC invariant.
- **Mutation score**: `tools/run_mutmut.py facilitation` (domain and application) restarted through the slots; not measured when written; the figure (domain at least 90 %, application at least 80 %) belongs here when it ends.
- **Not built, and why.** `PgClassStore` over asyncpg and its tests with the family's gate (the schema is built and verified; the in-memory reference keeps the same guarantees); the console's REST routes and server-sent stream (`ConsoleService` is built behind them) and the wiring to `009`'s
  `ConsoleHost`, `TimerSink`, `RunningClasses`, `ClassOps` (the store's timers are the in-memory stand-in of `PgTimerStore.arm_in`); the model gateway, `005`'s `RoomGuard` and `003`'s `GroupPlanPort` as real neighbours (fakes and ports only; the assembler from the published plan is T048);
  the golden harness (T060): `007`'s `FacilitationHarness` types do not exist yet (`evaluation.contracts` has none); the long-horizon and simulator hooks; the console UI. `009`'s `CONTEXT_ORDER` lacks `facilitation`: the migrator refuses the context until it is added (the migration test passes the order itself).

### 2026-12-02 · FAC-2026-12-02 b (part A built: the domain, the contracts and the evidence of the aggregate's invariants)

The first build of the context: `ClassSession` and the published language of its events, from the specs of the same day. The amendments the build found are in
[spec.md](./spec.md) (History, FAC-D25, FAC-Q14), [data-model.md](./data-model.md) §11 and [invariants.md](./invariants.md) (FAC-I3 S2 and P (b), FAC-I2 S1, ten mutants reworded). No
vendor is called and nothing here reaches a real class (FAC-D18).

- **Code.** `src/arkacademy/facilitation/domain` (`values`, `plan`, `commands`, `events`, `state`, `evolve`, `session`, `envelope`, `context`, `drift`, `resume`: 3,149 lines, mypy strict, ruff
  and import-linter clean; the domain imports the standard library and `arkacademy.shared` only) and `contracts/events.py` (the codec, the upcaster table, the topics). `application/` and
  `adapters/` have their `__init__.py` and nothing else (the later pass); `.importlinter` lists `arkacademy.facilitation` and keeps its five contracts.
- **What the application layer must keep** (the rules the proofs assume of it): a command id is derived from its cause and `decide` runs on the state rehydrated at the version the caller read
  (`CommitMove.basis` is that version, never invented); an id already applied returns the events stored under it (C1: `decide` returns `()`); the `epoch` of a runner is the state's, and only
  `ResumeClass(epoch + 1)` raises it (C2); `now` never goes back (`max(clock, state.last_now)`, C3); the timer of each room is written with the events that set its `deadline`
  (`room.deadline` is the armed time: after every accepted command, `deadline_for` of its floor state); a `Tick(None)` is delivered every 5 s and a `Tick(room)` at each deadline: late and
  duplicated ones are safe (`not_due` is a refusal to ignore, `()` a no-op); a `MoveCommitted` is spoken only from the event read back (its `move.text`, whose verdict binds the plan's line:
  for a line with the `{nickname}` slot the hash the gateway checks is the template's, FAC-D25 (6)); the model's words for `Invite`, `PromptRoom` and `PraiseGroup` are built from
  `room_context(state, room, kind, refs)` (its `ContextView` plus the checkpoint's node and attempt counter are all a realizer sees, and `view.digest()` goes in `Move.ctx_digest`), and
  after `k_r` failed attempts the runner commits `preapproved_move(state, room, choice, move_id)`; an utterance is recorded with `ObserveSpeech` exactly as `006` attributed it (the runner
  sends no attribution to `CreditChild`); the runner never commits a move while `envelope(state, room)` is empty; a refusal changes nothing and appends nothing.
- **The interface** (pinned by `tests/unit/facilitation/test_public_api.py`; a change to a row below is a change for the application layer and amends this table):

| Module | Names the application builds on |
|---|---|
| `domain` (the package) | `decide(state, command)`, `evolve(state, event)`, `rehydrate(events, state)`, `resume(s)`, `envelope(s, room)`, `policy(s, room)`, `preapproved_move(s, room, choice, move_id)`, `refs_problem(...)`, `room_context(s, room, kind, refs)`, `context_digest(view)`, `problems(plan)`, `eligible`, `invitable`, `invitables`, `ahead`, `next_invitee`, `room_of`, `active_signals(s, room, now)`, `drift_events(s, room, cmd_id, now)`, `clear_floor(s, room, cid, now, cause)`, `deadline_for(p, mode, floor, since)` |
| commands | `OpenClass` (with `held_out`), `AdmitChild`, `ChangeEligibility`, `RemoveParticipant`, `StartClass`, `OpenBreakout`, `CloseBreakout`, `AcknowledgeTeacher`, `ObserveSpeech`, `CommitMove`, `EndLumiSpeech`, `YieldFloor`, `CreditChild`, `ApplyTeacherCommand`, `RaiseSafetyHold`, `Tick`, `EndClass`, `ResumeClass` (each: `cmd_id`, `epoch`, `now`, then its own fields in the order of the test) |
| events | the 29 events of the class stream, each `cmd_id`, `at`, then its own fields; `type_ref` is `Name@v1` |
| state | `ClassSession` (fields in the test), `Room`, `Participant`, `Teacher`, `Ledger`, `Ladder`, `Hold`, `Heard`; the values `Floor`, `Facets`, `Known`, `Unattributed`, `Move`, `VerdictRef`, `Choice`, `TeacherAction`, `GroupPlan`, `Phase`, `MovePlan`, `Line`, `GroupParams`, `PlanRef`, `ContextView`, `Recovery` |
| `contracts` | `encode_event`, `decode_event`, `upcast`, `topics_of`, `session_row`, `session_payload`, `encode_plan`, `decode_plan`, `encode_attribution`, `decode_attribution`, the topics, `Encoded`, `Undecodable`, `Attribution`, `Known`, `Unattributed` |

- **Rejection codes** are stable words the application matches (the list is in `session.py`'s docstring and each message is pinned by `test_refusals.py`): the benign ones for a runner are
  `not_due` (a timer that fired early), `stale_basis` and `basis_future` (decide again), `floor_not_free`, `room_not_live`, `move_not_allowed` and `safe_response_pending` (a race lost: re-read), `stale_epoch`
  (a zombie runner: stop), `terminal` (the class is over).
- **Evidence** (this tree, Hypothesis default profile): 176 unit, 27 property (each invariant: `pt-init`, `pt-step`, `pt-trace`; the domain halves of FAC-P1, FAC-P2, FAC-P4 likewise), 22 integration (the in-memory store). Property tests draw states directly (`tests/property/facilitation/strategies.py`: `class_states()` fills a room's floor, ledger, ladder,
  hold and heard utterances, and may break every invariant but the one filtered for), commands aimed at the state (`commands(state, focus)`) and the oracles are written from the text
  (`oracles.py`, `ghost` rebuilds the log's facts: facets, `tseq`, credits). The integration tests run the aggregate through `tests/integration/facilitation/memory_store.py` (the stream through the codec,
  decide in the transaction at the read version, a unique command id, the class gate checked for each child named, the outbox and the timers written with the events): racing runners, a teacher command between read
  and commit, a revocation racing commits, a class run to 45 minutes, the worker killed at every one of 14 commit points and resumed with the epoch fencing the old one.
- **Curated mutants** (`tools/run_mutants.py --only FAC-I1 ... --only FAC-P4`): all 33 killed by the invariant's own tests: FAC-I1 `mu-1` to `mu-4`, FAC-I2 `mu-1` to `mu-6`, FAC-I3 `mu-1` to `mu-4`, FAC-I4 `mu-1` to `mu-5`, FAC-I5 `mu-1` to `mu-4`, FAC-I6 `mu-1` to `mu-5`, and the domain-side mutants FAC-P1 `mu-2`, `mu-5`, FAC-P2 `mu-4`, FAC-P4 `mu-2`, `mu-5`. The first run left seven alive (FAC-I3 `mu-3`, FAC-I4 `mu-2` and `mu-3`, FAC-I5 `mu-2` and `mu-4`, FAC-I6 `mu-1`, FAC-P1 `mu-2`): the property tests now aim commands at what each invariant guards (`FOCUS`, forged commits) and units were added; one real hole turned up (an echo of a teacher-kind utterance attributed to a child was offered). `python3 tools/check_invariants.py --code --only FAC` passes for FAC-I1 to FAC-I6; the remaining errors are the runner's, the gateway's and the application's (FAC-P1 `mu-1`, `mu-3`, `mu-4` and its integration marker, FAC-P2 `mu-1` to `mu-3`, FAC-P3 whole, FAC-P4 `mu-1`, `mu-3`, `mu-4`).
- **Mutation score** (`tools/run_mutmut.py facilitation`, the domain): not measured when this entry was written: `python3 tools/run_mutmut.py facilitation --python .venv/bin/python --max-children 2` was started through the shared slots and resumes from `~/.cache/arkacademy-mutmut/facilitation`; the figure (target at least 90 %, aim 99 %) belongs here when the run ends, and survivors are then triaged (usually unpinned messages, which `test_refusals.py` pins, and equivalent second-line guards).
- **Defects the evidence found in the build**: the model's safe response and hand-back line against FAC-I3 S2 (FAC-D25 (1)); a closing breakout taking `main` over `cap` (FAC-I2 S1 strengthened, FAC-Q14); rule E1
  silencing E2; a second `ObserveSpeech` delivered at the clock's boundary; the script not advancing when a model worded the prompt; a rung's window running from its opening and not from its saying;
  ten second-line guards that made curated mutants equivalent (removed from the code or the mutant reworded).
- **Not built, and why.** Everything of T040 to T048 above the domain (the application layer, the committer, the runner, the realizer, the timers, the projections, the console API): the later pass; the PostgreSQL
  store and its migration (T042; the in-memory store is the reference); the golden harness, the benchmark inputs and the multi-child simulator (T060 to T062; `007`'s); the console (T070 to T072); the formal model of
  FAC-P4 (T033b: neither checker runs here); FAC-P3 (the room adapter is `006`'s, T032); the integration tests of FAC-P1, FAC-P2 and FAC-P4 that need the runner and the gateway; the contract test that compares `Attribution`
  with `006`'s published type (skips until `arkacademy.voice.contracts` has it; the wire shape is pinned meanwhile); the mutants of FAC-P1 (`mu-1`, `mu-3`, `mu-4`), FAC-P2 (`mu-1` to `mu-3`) and FAC-P4 (`mu-1`, `mu-3`,
  `mu-4`), which are the runner's, the gateway's and the application's.

- **Amendments received from the neighbours while building**: `003` allows `{nickname}` only in `Invite` and `ReleaseTurn` and an echo uses `{own}` (WF5 amended, built); the attribution agrees with `005`'s and `006`'s (`test_the_attribution_has_the_shape_005_and_006_publish`); `009` built the class timers as `public.class_timers` (FAC-D21 amended); `006`'s `invite` and roster `device` are the application's reading of `TurnOpened` (contracts/ports.md). For the application pass: `safety.contracts` (`ClassEscalationRecording`, `RoomGuard` with `RoomGuardContext`, `TeacherConsole`, `ClassRoster`, `group_safe_response`, `template_context` for slot texts with `slots_allowed`), `curriculum.contracts` (`well_formed`, `GroupPlanPort.published_plan(plan_id, version, content_hash)` and `next_plan(course_id, roster_size)`: the mapping from the published plan to `GroupPlan` is the assembler's), `platform.contracts` (`TimerSink`, `RunningClasses`, `ClassOps`, `ConsoleBackend`). One `ruff --fix` over `src/` (import order and unused imports only) was run once by mistake early in the build, and a `pkill -f "mutmut run"` restarted other contexts' resumable runs.


## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| Rooms inside one aggregate, contending for one stream | The class budget, the phase, the teacher's class-wide commands and the hand-back must stay consistent in one transaction | One aggregate per room would spread the budget and a class-wide pause over several streams and need a process to keep them agreeing |
| A second inbound audio path in `006` (shared microphone, diarization) | Classrooms and siblings share devices | Own-device only would exclude the Korean classroom the owner named; the path is benchmarked and gated before use |
| A durable timer through the outbox | A timer held in memory is lost by a crash and the room goes silent (FAC-P2's CTI) | An in-memory timer with a periodic scan would leave a window in which a room is silent past its bound |
