# Contract: the turn graph

**Owner**: `001-tutoring` · **Users**: `006-voice` (input and speech), `007-evaluation` (test ports) · **Last amended**: 2026-11-27 (TUT-2026-11-27 c)

The LangGraph graph that runs a lesson's turns (TUT-D12). It is the subject of TUT-P1, TUT-P2 and TUT-P3.

## Configuration

- One thread per session: `thread_id = session_id`; `PostgresSaver` on schema `tutoring_cp`; durability `sync`.
- The graph never holds domain truth: every decision rehydrates the session inside the commit transaction (S-P2.3).

## State (checkpointed)

| Field | Meaning |
|---|---|
| `session_id`, `epoch`, `connection_id` | The writer's identity (epoch fencing) |
| `pending_input` | `{utterance_id, text (redacted), hypotheses with confidences, at}` or none |
| `input_verdict`, `classification`, `grade` | Results of `guard_in` and `understand` (the grade exactly for `Correct`) |
| `cause_cmd_id`, `move_ordinal` | The command that caused the next move and the move's ordinal (TUT-D3) |
| `allowed`, `chosen_move`, `intent` | Envelope, policy choice, realization intent |
| `draft`, `attempts`, `in_flight`, `output_verdict` | Realization in progress; `attempts` is checkpointed (S-P3.3) **before** the model is called, with `in_flight` set, so that a worker that finds the mark after a restart counts that attempt as failed (TUT-D28, amended TUT-2026-11-30) |
| `committed` | `{event_id, version, text, verdict}` of the last committed move |

## Nodes and durable effects

| Node | Does | Durable effect |
|---|---|---|
| `ingest` | `interrupt()` until `006` resumes the thread with a final transcript | checkpoint |
| `guard_in` ∥ `understand` | input guard; stop floor, then matcher (with the evidence grade), then classifier (never `Correct`) | checkpoint |
| `commit_response` | `RecordResponse`, id `H(session, "resp", utterance_id)` | store commit, then checkpoint |
| `decide_move` | rehydrate, `allowed`, policy; id `H(session, "move", cause_cmd_id, ordinal)` | checkpoint |
| `realize` | writes the checkpoint with `attempts + 1` and `in_flight`, then calls the realizer (`k = 2` calls at most; a failure that asking again cannot cure, a refusal or a refusal to permit, goes to the fallback at once); an approved Korean line is the whole text and no call is made | checkpoint |
| `guard_out` | output guard; on `Block` back to `realize` while `attempts < 2`, else the step's fallback | checkpoint |
| `commit_move` | `CommitMove`; adopt the stored events if the id was applied | store commit, then checkpoint |
| `speak` | `SpeechOut.speak(SpeakableUtterance.from_committed(committed))` | none (re-speaking is harmless) |
| `route` | awaits an answer → `ingest`; closing move → end; otherwise → `decide_move` with `cause = this move`, `ordinal + 1` | checkpoint |
| `resume` (entry on reconnection) | `ResumeSession`, id `H(session, "resume", connection_id)`, then → `decide_move` | store commit, then checkpoint |

`H` is SHA-256 over the concatenated fields. `PauseSession` and `EndSession` are committed by the application service;
the thread stays at its interrupt or ends.

## Crash-point matrix (TUT-P2 integration test)

For every node above and every point (before the node starts; after its durable store commit and before its checkpoint;
after its checkpoint), the test kills the worker process, restarts it, finishes the scripted lesson, and asserts: the
store holds the same commands as the run without a crash (with the first committed text of any adopted move), each
command id once, and `resume(rehydrate(store))` equals the context the graph used. The same matrix runs with a second
connection reconnecting at each point (the first connection's later commands must be rejected).

## Test ports (for `007-evaluation`)

`FakeRealizer` (scripted or random, different on every call), `FakeClassifier`, `ScriptedChild` (transcripts with
`utterance_id`s, silences, redeliveries), `CrashInjector(node, point)`, `RecordingSpeechOut`, an in-memory or PostgreSQL
store, and `fork_from_checkpoint(thread_id, checkpoint_id, injected_input)` for counterfactual scenarios (LangGraph time
travel).
