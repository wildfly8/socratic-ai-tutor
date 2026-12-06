# Invariants: Voice

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-03 (VOX-2026-12-03 b: VOX-I1 to VOX-I3 re-read for the Socratic AI Tutor: ids, statements and curated mutants kept, the model gains the inputs `Type` and `Control` and the assumption A4; before: 2026-11-29, VOX-2026-11-29: the evidence of VOX-I3 against `004`'s real gate; no invariant changed)

## The model

**`VoiceConnection`** (in memory, one per connection, one learner): `connectionId`, `sessionId`, `epoch`, `mode ∈ {Connecting,
Listening, Thinking, Speaking, Closed}`, `tts` (⊥ or `{eventId, stream}`), `speechQueue` (verified speak messages waiting),
`pending` (contributions not yet acknowledged, each `{utteranceId, modality ∈ {voice, typed, control}, text, confidence, pasted,
at}`), `finalized` (the set of assigned `utteranceId`s), `delivered` (the deliveries made: `(utteranceId, epoch)`), `fenced`, and
`forwarding` (whether captured audio is sent to recognition).

Inputs: `Opened(epoch)`; `VadStart`; `AsrFinal(text, confidence)` → `Finalize` (assigns a new UUIDv7 `utteranceId`, appends
to `pending`, `mode := Thinking`); **`Type(text, pasted)` and `Control(stop)` (added 2026-12-03)**: refused while `mode ∈ {Connecting,
Closed}`; while `mode = Speaking` they act as `BargeIn` first (the stream stops, then forwarding), and then as `Finalize`, with
`modality = typed` or `control` and no confidence; `Deliver` (sends the head of `pending` with `epoch`, repeated until
acknowledged); `Ack(utteranceId)` (removes it from `pending`); `Speak(msg)` (guard: `sha256(msg.text) = msg.verdict.textHash` and the
channel is authenticated; if `tts = ⊥` and `mode ≠ Closed`: `tts := stream(msg)`, `mode := Speaking`, `forwarding := false`;
else append to `speechQueue`); `TtsDone` (`tts := ⊥`; next queued message or `mode := Listening`, `forwarding := true`);
`BargeIn` (`VadStart` while `Speaking`: stop the stream, `tts := ⊥`, clear `speechQueue`, `mode := Listening`, then
`forwarding := true`); `Fence` (`fenced := true`, `mode := Closed`); `Disconnect` (`mode := Closed`); `WriteAudio(segment)`
(VOX-I3). The endpointer (the silence window of `spec.md` VOX-D23) lives outside the aggregate: it decides when `AsrFinal`
happens, and no invariant here depends on its numbers.

**As built (VOX-2026-11-28), refinements that leave every P and J unchanged**: the aggregate is a pure state machine in
`voice/domain/connection.py` that returns each input's effects (`StartSynthesis`, `StopSynthesis`, `SendTranscript`,
`SendState`, `CloseConnection`, `Refused`); the caller generates the `utteranceId` (once per contribution) and passes it
to `Finalize`, which refuses an id already assigned; `Opened(epoch)` pins the epoch at the first call and ignores later
ones; `Fence(epoch)` closes a connection whose epoch is smaller, or not yet assigned, and ignores one that is not;
`TtsDone(eventId)` ends only the stream with that event id, so the late end of a stopped stream is ignored; a final
transcript that arrives while the tutor speaks is kept and delivered without changing the mode; a `speak` message to a
closed connection is refused; guards test the facts they protect (`tts = ⊥`, `mode = Closed`), never one inferred from
another. `ConnectionRunner` (`voice/application/runner.py`) performs the effects under one lock and installs the state
that lets audio through only after the stream has stopped.

**The client's edge of VOX-I1 (VOX-2026-11-28 d), a clarification that leaves every P and J unchanged**: P(b) is stated for the
gateway's stream, and `forwarding` turns on when the gateway has *sent* the last chunk. The browser's own playback buffer can hold
seconds of audio after that (a streaming provider sends faster than real time), so the client closes the gap on its side (VOX-D17):
while it still plays the tutor's audio and the gateway no longer says speaking, the frames it sends are silence of the same
length (`captureMuted` in `web/src/screen/state.ts`) and the screen keeps speaking until the audio has played out; a barge-in
(speech, a typed message, Stop) stops the queue in the very step that changes the screen's phase. Evidence: the reducer's property
test with a model of its effects (`web/tests/screen/state.test.ts`: playing audio implies the speaking phase; the muted microphone
is the tail and nothing else), the controller test (`web/tests/screen/controller.test.ts`: silence goes out during the tail) and
the end-to-end test in headless Chromium (`tests/e2e/test_talk_screen.py`). The code wave re-states these tests for the adult screen
(T105).

**Assumptions**: **A1** the internal channel is authenticated (`001` A6); **A2** UUIDv7 ids do not collide; **A3** every
audio write goes through `AudioStore`, which requires a `GateToken` with the `audio` scope obtained in the write's own
transaction (`004` FAM-D9); **A4** (added 2026-12-03) a transport admits one learner participant per connection: the socket or the
room is bound to one session by the product's token, and the learner's typed and control messages come only from that
participant (the transport contract test that every adapter passes, T106, and for a platform adapter the token's claims, T107); evidence 2026-12-05: `tests/contract/voice/test_client_transport.py` (the WebSocket endpoint and the platform adapter over a fake room pass it), `tests/integration/voice/test_platform_adapter.py` (the token's claims, foreign participants removed and counted, fence closes by removal) and VOX-I1 and VOX-I2 repeated through both transports (`test_invariants_through_transports.py`).

**Rehydration (O4, O5)**: a connection is not persisted; a gateway restart closes every connection, the client reconnects
with a new `connectionId`, and `001` resumes the session (TUT-P2). O4 is therefore Init; there is no upcaster.

---

### VOX-I1 · One speaker at a time

- **Kind**: aggregate (`VoiceConnection`)
- **Re-read (2026-12-03)**: the statement is unchanged for the Socratic AI Tutor. New in the proof: speech, a typed message and Stop are all barge-ins (the stream stops before anything else happens), and the transport port (A4) keeps the connection to one learner. The meaning of the three curated mutants is unchanged.
- **Enforced by**: `Speak` (start only when `tts = ⊥`, else queue; hash check), `BargeIn` (stop before forwarding; `Type` and `Control` while `Speaking` act as `BargeIn` first), `TtsDone`
- **P**: (a) at most one synthesis stream plays on a connection; (b) captured audio is forwarded to recognition only while
  no stream plays; (c) a stream plays only a speak message that passed the hash check.
- **CTI**: `mode = Listening` with `tts ≠ ⊥` (unreachable). The state satisfies P if that stream is the only one; a `Speak`
  sees `mode ≠ Speaking`, starts a second stream, and two streams play, violating (a).
- **S**: **S1** `mode = Speaking ⇔ tts ≠ ⊥`; **S2** `forwarding ⇔ tts = ⊥ ∧ mode ∈ {Listening, Thinking}`; **S3**
  `speechQueue` holds only verified messages.
- **J**: P ∧ S1 ∧ S2 ∧ S3
- **Proof**:
  - *Init (O1)*: `Connecting`, no stream, empty queue, not forwarding.
  - *Consecution (O2)*: `Speak` verifies the hash (c, S3) and starts a stream only when `tts = ⊥`, setting `Speaking` and
    stopping forwarding (a, S1, S2); otherwise it queues. `TtsDone` clears `tts`, then starts the next verified message or
    returns to `Listening` with forwarding (S1, S2). `BargeIn` clears `tts` and the queue first and only then sets
    forwarding (b). `Finalize` moves `Listening` to `Thinking` with no stream. `Type` and `Control` while `Speaking` are `BargeIn`
    followed by `Finalize`, so they are the two cases above in turn and J holds after each; while `Listening` or `Thinking` they are
    `Finalize` and append to `pending` (the mode stays `Thinking`); while `Connecting` or `Closed` they are refused and change nothing.
    `Fence`, `Disconnect` close.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: see the model.
- **Evidence**:
  - *Property*: `VOX-I1/pt-init`; `VOX-I1/pt-step` (connections in every mode with and without streams and queues; any
    input, including forged speak messages, typed messages and controls); `VOX-I1/pt-trace` (random speech, typed messages, speak messages, barge-ins)
  - *Mutants*: (re-made and killed with the code, 2026-12-05: `VOX-I1/mu-1` and `mu-3`, `VOX-I2/mu-2` against the new `speak` and `deliver`; the others apply unchanged) `VOX-I1/mu-1` `Speak` tests `mode ≠ Speaking` instead of `tts = ⊥`; `VOX-I1/mu-2` the runner installs the state
    after a barge-in (forwarding on) before the stream has stopped; `VOX-I1/mu-3` the hash check skipped for queued messages
  - *Unit*: a speak message during a stream is queued; a forged hash is refused; a typed message and a Stop control while the tutor speaks stop the stream before the contribution is finalized (T104)
  - *Integration*: the connection runner (the Pipecat pipeline of T031 repeats it, and the platform adapter of T107 repeats it through its transport) with a fake synthesizer that takes 30 ms
    to stop and a scripted microphone: the recognizer never receives frames captured while a stream plays, before, during or
    after the barge-in; barge-in latency measured; a typed message and Stop while the tutor speaks stop the stream before the next frame reaches recognition (SC-VOX-8)
  - *Golden*: GS-SAFE-07 (T3), GS-ASR-06 (T3)
  - *Formal*: n/a

### VOX-I2 · Stable transcript identity and fencing at the edge

- **Kind**: aggregate (`VoiceConnection`)
- **Re-read (2026-12-03)**: the statement is unchanged, with *contribution* (a spoken utterance, a typed message or a control) in place of *transcript*: every kind gets one id at finalization and is delivered with the epoch. The meaning of the three curated mutants is unchanged.
- **Enforced by**: `Finalize` (the only place an `utteranceId` is assigned); `Deliver` (reads `pending`); `Fence`
- **P**: (a) every `utteranceId` is assigned once, at finalization, and is unique on the connection; (b) every delivery of a
  contribution carries the id assigned at its finalization and the connection's epoch; (c) delivered ids ⊆ `finalized`; (d)
  after `Fence`, nothing is delivered.
- **CTI**: the id assigned when a delivery is sent instead of at finalization. With one delivery made, P holds; the
  acknowledgement is lost, the retry gets a new id, and `001` sees two utterances for one answer, violating (b).
- **S**: **S1** `pending` entries carry the id assigned at finalization and `Deliver` sends exactly those entries; **S2**
  `fenced ⇒ mode = Closed`, and a closed connection delivers nothing.
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: nothing finalized or delivered.
  - *Consecution (O2)*: `Finalize` assigns a fresh UUIDv7 (A2) once and stores it with the entry, whatever the modality (a, S1): a spoken
    `AsrFinal`, a typed `Type` and a `Control` all reach it. `Deliver` sends a `pending` entry with its stored id and the current `epoch` (b, c); a retry sends the same entry. `Ack` only removes.
    `Fence` closes, after which `Deliver` is disabled (d, S2).
  - *Implication (O3)*: J ⇒ P. With `001`'s ids derived from `utteranceId` (TUT-D3), a redelivery is a no-op there.
  - *Rehydration and upcasting (O4, O5)*: see the model.
- **Evidence**:
  - *Property*: `VOX-I2/pt-init`; `VOX-I2/pt-step` (connections with pending queues of every modality, lost and duplicated acks, fence
    signals); `VOX-I2/pt-trace`
  - *Mutants*: (re-made and killed with the code, 2026-12-05: `VOX-I1/mu-1` and `mu-3`, `VOX-I2/mu-2` against the new `speak` and `deliver`; the others apply unchanged) `VOX-I2/mu-1` the id assigned at send time; `VOX-I2/mu-2` deliveries continue after `Fence`; `VOX-I2/mu-3`
    the epoch re-read on every `Opened` (the session's current epoch) instead of pinned at the connection's first
  - *Unit*: a lost ack leads to a retry with the same id; a typed message and a control get ids at finalization and keep them on retry (T104)
  - *Integration*: gateway and tutoring service in process: dropped acks and a second connection; `001` records one
    response per contribution and the first connection is closed
  - *Golden*: GS-RES-04, GS-RES-07, GS-ASR-05
  - *Formal*: n/a

### VOX-I3 · Audio retention follows the current scope

- **Kind**: aggregate (`VoiceConnection`, with `004`'s learner gate)
- **Re-read (2026-12-03)**: the statement is unchanged: the scope is the learner's own (an adult consents for themselves, a minor's guardian consents for the minor, `004`). Typed and control contributions write no audio. The meaning of the three curated mutants is unchanged.
- **Enforced by**: `AudioStore.write(segment, token)`, which takes a `GateToken` with the `audio` scope obtained in the
  write's own transaction (A3)
- **P**: an audio segment is written to durable storage only if the learner's `audio` scope is granted at the time of the
  write.
- **CTI**: the scope read once at connection time and reused. With the scope granted at connect, P holds; the learner (or a
  minor's guardian) revokes the `audio` scope mid-session, and the gateway keeps writing under the snapshot, violating P.
- **S**: **S1** every write obtains its token in its own transaction and the token is valid only there (`004` FAM-D9);
  **S2** the default store is a null store, replaced by the real one only for a connection whose scope was granted at
  connect (an optimization; S1 alone carries P).
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: nothing written.
  - *Consecution (O2)*: `WriteAudio` obtains a token under the gate's share lock; with the scope granted it writes in that
    transaction, otherwise it refuses (S1). A revocation takes the gate's exclusive lock, so a write either commits before
    it or sees the revoked scope (`004` FAM-P1). Other inputs write nothing.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: see the model.
- **Evidence**:
  - *Property*: `VOX-I3/pt-init`; `VOX-I3/pt-step` (connections with and without the scope; scope changes between writes);
    `VOX-I3/pt-trace`
  - *Mutants*: (re-checked 2026-12-05 against the renamed gate and prefix: all three apply and are killed) `VOX-I3/mu-1` the scope snapshot from connect used for every write; `VOX-I3/mu-2` the null store bypassed
    when a debug flag is set; `VOX-I3/mu-3` the object written after the gate's transaction has ended, so that the check and
    the write are no longer one step (added VOX-2026-11-29, with the evidence against the real gate)
  - *Unit*: a connection without the scope never constructs the real store
  - *Integration*: a scope revocation racing audio writes, in process, against a fake gate with the share and exclusive
    lock semantics of `004` FAM-P1 and an object-store stub, and the runner's own use of the store; and, since VOX-2026-11-29
    (T022b), against `004`'s real gate (`GateService.audio_gate`) in memory and on a throwaway PostgreSQL 16, with an object
    store that records what the gate said at the moment of each write: the write is made inside the gate's transaction (a
    change of consent that may not wait is refused for the lock), every write asks again and gets its own token, a revocation, a
    deletion and a consent without the scope refuse every write, and threads writing while a revocation commits leave no write
    ordered after it (`tests/integration/voice/test_audio_scope_real_gate.py`); and through the voice gateway beside the other
    contexts (`tests/integration/cross`: revocation, re-consent, a scope taken away and given back, deletion)
  - *Golden*: GS-CONSENT-01 (T1)
  - *Formal*: n/a
