# Contract: the turn graph

**Owner**: `001-tutoring` · **Users**: `006-voice` (input and speech), `007-evaluation` (test ports) · **Last amended**: 2026-12-03 (TUT-2026-12-03 c: the graph is a LangGraph `StateGraph`, TUT-D39, and the contract of the framework-free runner of 2026-11-30 is kept as the graph's; before: TUT-2026-12-03 b, the nodes restated for the inquiry session)

The graph that runs a session's turns (TUT-D12, restored by TUT-D39). It is the subject of TUT-P1, TUT-P2 and TUT-P3. It is a **LangGraph `StateGraph`** whose nodes are the application's steps (observe, decide,
realize, guard, commit, speak) over the pure domain and the existing ports. The owner approved the library on 2026-12-03 ("I want LangGraph"). What this file fixes is the **semantics** that the framework-free `TurnRunner`
of 2026-11-30 implemented and the graph preserves: a checkpoint after every node carrying the attempt counter, fencing by epoch, held utterances, the silence timer, the attempt loop, commit before speak.

## Configuration

- One thread per session: `thread_id = session_id`; the PostgreSQL checkpointer `langgraph-checkpoint-postgres` (`PostgresSaver`) in schema `tutoring_cp`; durability `sync` (the checkpoint of a node is persisted before the
  next node starts); the graph is compiled once per process, one run per connection.
- The graph never holds domain truth: every decision rehydrates the session inside the commit transaction (S-P2.3). **The checkpoint is a resume accelerator** (TUT-D2, TUT-D39): lost, behind the store or rewound, the
  graph resumes from the event store (S-P2.4, below).
- No tracing to the library vendor's service is enabled, and nothing of a learner leaves the service through the library: the graph's only external effects are the ports' (FAM-P2).
- Only `application/graph.py`, `nodes.py`, `turn_state.py` and `parallel.py` import `langgraph`, and only `adapters/checkpointer.py` (and the platform's connection factory) import `psycopg`; no domain or contracts module imports
  either (import contracts, constitution IV).

## State (checkpointed)

| Field | Meaning |
|---|---|
| `session_id`, `epoch`, `connection_id` | The writer's identity (epoch fencing) |
| `pending_input` | `{utterance_id, modality (voice, typed or control), text (redacted; empty for a control), hypotheses with confidences (voice) or pasted (typed), at}` or none |
| `input_verdict`, `label`, `band` | Results of `guard_in` and `understand`: the label (the stop floor's, else the classifier's, `OffTopic` for a low-confidence transcript that matches nothing) and the recognition band; the findings and the grade are not here: the aggregate computes them from the words (TUT-D32) |
| `cause_cmd_id`, `move_ordinal` | The command that caused the next move and the move's ordinal: the last command of the log and 0 (S-P2.6, TUT-D3) |
| `allowed`, `chosen_move`, `intent` | Envelope, policy choice, realization intent (the move, the question's approved text, the scaffold level or the follow-up's misconception, the reason, the terms to avoid) |
| `draft`, `attempts`, `in_flight`, `output_verdict` | Realization in progress; `attempts` is checkpointed (S-P3.3) **before** the model is called, with `in_flight` set, so that a worker that finds the mark after a restart counts that attempt as failed (TUT-D28) |
| `committed` | `{event_id, version, text, verdict}` of the last committed move |
| `store_version` | The version of the event store when the node that wrote this checkpoint last committed: what the graph validates a checkpoint by (S-P2.4) |

## Nodes and edges

The six families are the steps of the application: **observe** (what the learner did), **decide** (what the tutor does next, on the rehydrated state), **realize** (the words), **guard** (the output guard), **commit** (the
event store) and **speak**. `entry`, `resume` and `route` are control nodes. Each node is a super-step: its update is applied and its checkpoint written before the next node starts.

| Node | Family | Does | Durable effect |
|---|---|---|---|
| `entry` | control | at the start of every run: rehydrates the session, validates the checkpoint against the store (S-P2.4), and routes by `next(s)`: a closed session → end; a session waiting for the learner → `ingest`; a reaction, a presentation or a pending `reengage` → `decide_move` | none |
| `resume` | control | entry on a reconnection: `ResumeSession`, id `H(session, "resume", connection_id)`, then → `entry` | store commit, then checkpoint |
| `ingest` | observe | `interrupt()` until the driver resumes the thread with a final contribution (spoken, typed or a Stop control) or with the silence timer's `Silence` | checkpoint |
| `guard_in` ∥ `understand` | observe | two parallel branches that write disjoint state keys, joined order-independently (EVL-P2): the input guard; the stop floor (a Stop control is the label `Stop` with no words), then the classifier (a label, never "right" or "wrong"); the band from how the contribution arrived (a spoken one by the recognizer's confidence, a typed one `High` unless pasted); for a low-band transcript, the term matcher over the open question to choose `OffTopic` (FR-TUT-4) | checkpoint after the join |
| `commit_response` | decide | `RecordResponse(pid, text, label, band, meta)`, id `H(session, "resp", utterance_id)`; the aggregate reads the words against the rubric and records `found`, `misconception`, `reading` and `grade` | store commit, then checkpoint |
| `decide_move` | decide | rehydrate, `allowed`, policy; id `H(session, "move", cause_cmd_id, 0)` with the cause the last command of the log (S-P2.6) | checkpoint |
| `count_attempt` | realize | the first half of an attempt: re-reads the store's epoch (a fenced session ends the run here), then sets `attempts + 1` and `in_flight`; its checkpoint is written before `call_model` runs (TUT-D28) | checkpoint |
| `call_model` | realize | calls the realizer (`k = 2` calls at most; a failure that asking again cannot cure, a refusal or a refusal to permit, goes to the fallback at once) | checkpoint |
| `guard_out` | guard | output guard; on `Block` back to `count_attempt` while `attempts < 2`, else the plan's fallback for the move (`fallback_for`) | checkpoint |
| `commit_move` | commit | `CommitMove`; adopt the stored events if the id was applied | store commit, then checkpoint |
| `speak` | speak | `SpeechOut.speak(SpeakableUtterance.from_committed(committed))` | none (re-speaking is harmless) |
| `route` | control | awaits an answer → `ingest`; closing move → end; otherwise (a `Frame`, a `Summarise`, an `Acknowledge` that goes on to the next step) → `decide_move` with the cause this move | checkpoint |

Edges: `start → entry` or `start → resume` (the graph is compiled once for each start place, over the same nodes, saver and thread: a run starts at `resume` on a reconnection and at `entry` otherwise; a run that resumes from a usable checkpoint is delivered with the checkpoint's own cursor, and the input never carries `goto`, which the run input would overwrite) (2026-12-05 W1-001B2); `resume → entry`; `entry → ingest | decide_move | end`; `ingest → guard_in, understand → commit_response → decide_move`; `decide_move → count_attempt` (a move that needs words) `| commit_move` (a move
with a pre-approved text, or after the last attempt); `count_attempt → call_model → guard_out → count_attempt | commit_move`; `commit_move → speak → route`; `route → ingest | decide_move | end`.

`H` is SHA-256 over the concatenated fields. `PauseSession` and `EndSession` are committed by the application service, not by a node; the thread stays at its `interrupt` or ends.

## The driver (not a node)

`TurnDriver` does what is not a step of the turn:

- the **held utterances** (at most three, in arrival order, TUT-Q8) offered to `ingest` when the session waits;
- the **silence timer**, armed after each spoken prompt, which resumes `ingest` with a `Silence` whose id derives from the prompt's id, and after two consecutive silences with no speech in between the pause
  (`NoResponse`). Its wait is configuration (20 s proposed, TUT-D6, TUT-Q11) and **must be longer than the voice gateway's silence window** (`end_silence_ms`, 800 to 6,000 ms, `006` VOX-D23, VOX-Q18): the driver
  refuses a value that is not longer than the window's upper bound;
- the **budget timer**;
- the **fencing**: a driver whose epoch is no longer the store's stops, and a session the connection has left calls no model, writes nothing and speaks nothing;
- feeding the graph (`invoke`, and `Command(resume=...)` for an interrupt);
- after a restart, re-arming the timers from `next(rehydrate(store))`.

## The checkpoint is an accelerator (TUT-P2 S-P2.4)

The graph reads from a checkpoint only where to resume, the attempt counter with its mark, the pending input and a draft. At every entry it validates the checkpoint against the store: it is **usable** when its
`store_version` is the store's, or when the store is exactly one command ahead and that command is the one the checkpoint's next node commits (re-executing that node is a no-op: the id is applied). A checkpoint that is
missing, behind by more, beyond the store's version (a restored store) or at a node the rehydrated state cannot be at is **discarded**, and the graph resumes from `next(rehydrate(store))` through `entry`: the ids it
derives are the same (they come from the redelivered input and the last command of the log), a command already stored is found applied, and a re-asking `ReEngage` follows a reconnection. The only thing a lost
checkpoint costs is the attempt count of a response being realized, which restarts (TUT-P3, bounded).

## Crash-point matrix (TUT-P2 integration test)

For every node above and every point (before the node starts; after its durable store commit and before its checkpoint; after its checkpoint), the test kills the worker process, restarts it, finishes the scripted
session, and asserts: the store holds the same commands as the run without a crash (with the first committed text of any adopted move), each command id once, and `resume(rehydrate(store))` equals the context the graph
used. **The same matrix runs with the checkpoint deleted, and with it rewound to an earlier checkpoint of the thread, at every point**, and with a second connection reconnecting at each point (the first connection's
later commands must be rejected).

## Telemetry

Each node emits a `graph.node` span (the node, the attempt, the outcome and the duration) and each turn a `turn.latency` span (the end-of-speech decision to the first audio), with the attempt and fallback counters,
through `platform.telemetry`: pseudonymous ids and timings only, no transcript, text or personal information (`009-platform` PLT-P1).

## Test ports (for `007-evaluation`)

`FakeRealizer` (scripted or random, different on every call), `FakeClassifier` (scripted labels), `ScriptedLearner` (transcripts with `utterance_id`s, confidences, typed and pasted messages, the Stop control, silences,
redeliveries; at T0 the adapter turns a scenario's label and covered rubric elements into words, an accepted form of each element, so that the domain reads exactly those elements), `CrashInjector(node, point)` (wraps a
node: before it starts, after its store commit and before its checkpoint, after its checkpoint), `RecordingSpeechOut`, an in-memory (`InMemorySaver`) or PostgreSQL checkpointer, an in-memory or PostgreSQL store, and
`fork_from_checkpoint(thread_id, checkpoint_id, injected_input)` for counterfactual scenarios (`007` EVL-D7; LangGraph time travel). A fork copies **both** the session's events up to the checkpoint's `store_version` and the checkpoint's thread up to that
checkpoint into a scratch store, then runs the graph from there with the input injected; it never touches a real session's event store or thread. (A checkpoint rewound without its events is a checkpoint behind the store, which the graph discards, S-P2.4: the
event store, not the checkpoint, is the history.)
