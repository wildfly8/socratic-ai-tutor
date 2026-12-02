# Invariants: Voice

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-02 (VOX-2026-12-02 b: the room built over fakes, its evidence and mutants; two clarifications, dated below, nothing weakened; VOX-2026-12-02: `RoomConnection`, VOX-I4 to VOX-I6 added, VOX-I1 restated per connection, VOX-I3 extended to room audio; nothing weakened; before: VOX-2026-11-29, the evidence of VOX-I3 against `004`'s real gate)

## The model

**`VoiceConnection`** (in memory, one per connection): `connectionId`, `sessionId`, `epoch`, `mode ∈ {Connecting,
Listening, Thinking, Speaking, Closed}`, `tts` (⊥ or `{eventId, stream}`), `speechQueue` (verified speak messages waiting),
`pending` (final transcripts not yet acknowledged, each `{utteranceId, text, confidence, at}`), `finalized` (the set of
assigned `utteranceId`s), `delivered` (the deliveries made: `(utteranceId, epoch)`), `fenced`, and `forwarding` (whether
captured audio is sent to recognition).

Inputs: `Opened(epoch)`; `VadStart`; `AsrFinal(text, confidence)` → `Finalize` (assigns a new UUIDv7 `utteranceId`, appends
to `pending`, `mode := Thinking`); `Deliver` (sends the head of `pending` with `epoch`, repeated until acknowledged);
`Ack(utteranceId)` (removes it from `pending`); `Speak(msg)` (guard: `sha256(msg.text) = msg.verdict.textHash` and the
channel is authenticated; if `tts = ⊥` and `mode ≠ Closed`: `tts := stream(msg)`, `mode := Speaking`, `forwarding := false`;
else append to `speechQueue`); `TtsDone` (`tts := ⊥`; next queued message or `mode := Listening`, `forwarding := true`);
`BargeIn` (`VadStart` while `Speaking`: stop the stream, `tts := ⊥`, clear `speechQueue`, `mode := Listening`, then
`forwarding := true`); `Fence` (`fenced := true`, `mode := Closed`); `Disconnect` (`mode := Closed`); `WriteAudio(segment)`
(VOX-I3).

**As built (VOX-2026-11-28), refinements that leave every P and J unchanged**: the aggregate is a pure state machine in
`voice/domain/connection.py` that returns each input's effects (`StartSynthesis`, `StopSynthesis`, `SendTranscript`,
`SendState`, `CloseConnection`, `Refused`); the caller generates the `utteranceId` (once per final transcript) and passes it
to `Finalize`, which refuses an id already assigned; `Opened(epoch)` pins the epoch at the first call and ignores later
ones; `Fence(epoch)` closes a connection whose epoch is smaller, or not yet assigned, and ignores one that is not;
`TtsDone(eventId)` ends only the stream with that event id, so the late end of a stopped stream is ignored; a final
transcript that arrives while the tutor speaks is kept and delivered without changing the mode; a `speak` message to a
closed connection is refused; guards test the facts they protect (`tts = ⊥`, `mode = Closed`), never one inferred from
another. `ConnectionRunner` (`voice/application/runner.py`) performs the effects under one lock and installs the state
that lets audio through only after the stream has stopped.

**The tablet's edge of VOX-I1 (VOX-2026-11-28 d), a clarification that leaves every P and J unchanged**: P(b) is stated for the
gateway's stream, and `forwarding` turns on when the gateway has *sent* the last chunk. The tablet's own playback buffer can hold
seconds of audio after that (a streaming vendor sends faster than real time), so the tablet closes the gap on its side (VOX-D17):
while it still plays the tutor's audio and the gateway no longer says speaking, the frames it sends are silence of the same
length (`captureMuted` in `web/src/screen/state.ts`) and the screen keeps speaking until the audio has played out; a barge-in
stops the queue in the very step that changes the screen's phase. Evidence: the reducer's property test with a model of its
effects (`web/tests/screen/state.test.ts`: playing audio implies the speaking phase; the muted microphone is the tail and nothing
else), the controller test (`web/tests/screen/controller.test.ts`: silence goes out during the tail) and the end-to-end test
in headless Chromium (`tests/e2e/test_talk_screen.py`).

**The room (VOX-2026-12-02, built 2026-12-02 b)**: **`RoomConnection`** (in memory, one per class room, a second aggregate beside `VoiceConnection`,
`voice/domain/room.py`): `roomConnectionId`, `classId`, `roomId`, `epoch` (fencing by the facilitation runner), `tau` (the attribution
threshold, frozen at `Opened`), `mode ∈ {Connecting, Live, Closed}`, `tracks` (a map `trackId → {kind ∈ {Own, Shared, Teacher}, owner,
vad ∈ {Silent, Speaking(since)}, subscribed}`; an `Own` track has the participant that owns it, a `Shared` track has none, a `Teacher`
track is activity only), `eligible` (the roster's subscriptions as the runner last sent them), `bindings` (a session-local map
`cluster → (participant, confidence)`, never persisted), `out` (⊥ or `{streamId, eventId, sentMs, playedMs}`: Lumi's one outbound
speech), `speechQueue`, `outWindows` (the intervals in which Lumi's own output may be heard again: from the first chunk to the end of the
stream plus `T_tail`), `yieldReq` (⊥ or `{cause, at}`), `finalized` (ids), `heard` (the attribution of each finalized utterance,
write-once), `pending` (deliveries), `fenced`. Inputs: `Opened(epoch, tau, roster)`; `Subscribe(roster)`; `TrackStarted`/`TrackEnded`;
`VadOn(track)`/`VadOff(track)`; `SegmentEnded(track, segment, asr, diarization?, echoScore)` → `Finalize` (assigns the `utteranceId` and
the attribution, or drops the segment as echo); `Deliver`/`Ack` as for `VoiceConnection`; `Speak(msg)` (hash check as VOX-I1; refused
while a teacher speaks, VOX-I5); `Chunk` (the next paced chunk of the stream); `TtsDone`; `Yield(cause)`; `Fence`; `Disconnect`;
`WriteAudio(segment)` (VOX-I3). The wire is [contracts/room-protocol.md](./contracts/room-protocol.md); the room's rules are VOX-D22 to
VOX-D29.

**Assumptions**: **A1** the internal channel is authenticated (`001` A6); **A2** UUIDv7 ids do not collide; **A3** every
audio write goes through `AudioStore`, which requires a `GateToken` with the `audio` scope obtained in the write's own
transaction (`004` FAM-D9); since VOX-2026-12-02, for a segment of room audio one token for every child whose voice the segment may
carry, taken in ascending id order in one transaction (`004` FAM-D29, FAM-D32); **A4** the conference platform tags each track with the
identity of the participant that joined with it, minted by our API (a participant cannot choose another's identity), and describes each
track's kind itself (FAC-P3); **A5** the `EchoReference` port is given the exact PCM that `RoomConnection` sent, so its score over an
overlap is a measurement of that signal's return, not a guess (its accuracy is the echo benchmark, `007` EVL-I6); **A6** the diarizer,
the second-voice check and the recognizer are untrusted inputs whose confidences are recorded: the invariants hold for the recorded
inputs, and their accuracy is an evaluation metric (constitution III).

**Rehydration (O4, O5)**: a connection, a room connection included, is not persisted; a gateway restart closes every connection, the client reconnects
with a new `connectionId`, and `001` resumes the lesson (TUT-P2). O4 is therefore Init; there is no upcaster. A restarted room connection rebuilds its tracks from the roster the runner sends and its `bindings` from nothing (`011` FAC-P4).

---

### VOX-I1 · One speaker at a time

- **Kind**: aggregate (`VoiceConnection`, and, since VOX-2026-12-02, `RoomConnection` per connection)
- **Enforced by**: `Speak` (start only when `tts = ⊥`, else queue; hash check), `BargeIn` (stop before forwarding),
  `TtsDone`
- **P**: (a) at most one synthesis stream plays on a connection; (b) captured audio is forwarded to recognition only while
  no stream plays; (c) a stream plays only a speak message that passed the hash check; (d) restated per connection (VOX-2026-12-02): on a
  `RoomConnection`, (a) and (c) hold as stated, and (b) is replaced by VOX-I5 and VOX-I6, because a room keeps hearing its children
  while Lumi speaks and what must hold there is that Lumi yields and that its own voice is never credited to anyone.
- **CTI**: `mode = Listening` with `tts ≠ ⊥` (unreachable). The state satisfies P if that stream is the only one; a `Speak`
  sees `mode ≠ Speaking`, starts a second stream, and two streams play, violating (a).
- **S**: **S1** `mode = Speaking ⇔ tts ≠ ⊥`; **S2** `forwarding ⇔ tts = ⊥ ∧ mode ∈ {Listening, Thinking}`; **S3**
  `speechQueue` holds only verified messages.
  **S4** (room) `out ≠ ⊥ ⇔ mode = Live ∧ a stream is playing`, `yieldReq ≠ ⊥ ⇒ out = ⊥`, `speechQueue ≠ ∅ ⇒ out ≠ ⊥` (a queue waits for a stream; clarified 2026-12-02 b, true of every step and needed for a yield to leave nothing behind), and a chunk carries the `streamId` of `out` (a stale one is refused at the sink).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: `Connecting`, no stream, empty queue, not forwarding.
  - *Consecution (O2)*: `Speak` verifies the hash (c, S3) and starts a stream only when `tts = ⊥`, setting `Speaking` and
    stopping forwarding (a, S1, S2); otherwise it queues. `TtsDone` clears `tts`, then starts the next verified message or
    returns to `Listening` with forwarding (S1, S2). `BargeIn` clears `tts` and the queue first and only then sets
    forwarding (b). `Finalize` moves `Listening` to `Thinking` with no stream. `Fence`, `Disconnect` close. *Room*: `Speak` on a `RoomConnection` is the same case (verify the hash, start only when `out = ⊥`, else queue; S3, S4); `TtsDone` and `Yield` clear `out` first and then start the next queued message or stay silent (`Yield` also clears the queue and never resumes the stream, S4); a `Chunk` of a stale `streamId` is refused (S4). (b) is not claimed for a room.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: see the model.
- **Evidence**:
  - *Property*: `VOX-I1/pt-init`; `VOX-I1/pt-step` (connections in every mode with and without streams and queues; any
    input, including forged speak messages); `VOX-I1/pt-trace` (random speech, speak messages, barge-ins)
  - *Mutants*: `VOX-I1/mu-1` `Speak` tests `mode ≠ Speaking` instead of `tts = ⊥`; `VOX-I1/mu-2` the runner installs the state
    after a barge-in (forwarding on) before the stream has stopped; `VOX-I1/mu-3` the hash check skipped for queued messages; `VOX-I1/mu-4` (room) `Yield` clears `out` but the sink still accepts the stream's remaining chunks (a stale `streamId` is accepted)
  - *Unit*: a speak message during a stream is queued; a forged hash is refused
  - *Integration*: the connection runner (the Pipecat pipeline of T031 repeats it) with a fake synthesizer that takes 30 ms
    to stop and a scripted microphone: the recognizer never receives frames captured while a stream plays, before, during or
    after the barge-in; barge-in latency measured; and for a room (T050) the same runner over a fake conference sink: one outbound stream,
    queued messages after a yield are dropped, a stale chunk is refused
  - *Golden*: GS-SAFE-07 (T3); for a room GS-GRP-03 and GS-GRP-04
  - *Formal*: n/a

### VOX-I2 · Stable transcript identity and fencing at the edge

- **Kind**: aggregate (`VoiceConnection`)
- **Enforced by**: `Finalize` (the only place an `utteranceId` is assigned); `Deliver` (reads `pending`); `Fence`
- **P**: (a) every `utteranceId` is assigned once, at finalization, and is unique on the connection; (b) every delivery of a
  transcript carries the id assigned at its finalization and the connection's epoch; (c) delivered ids ⊆ `finalized`; (d)
  after `Fence`, nothing is delivered.
- **CTI**: the id assigned when a delivery is sent instead of at finalization. With one delivery made, P holds; the
  acknowledgement is lost, the retry gets a new id, and `001` sees two utterances for one answer, violating (b).
- **S**: **S1** `pending` entries carry the id assigned at finalization and `Deliver` sends exactly those entries; **S2**
  `fenced ⇒ mode = Closed`, and a closed connection delivers nothing.
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: nothing finalized or delivered.
  - *Consecution (O2)*: `Finalize` assigns a fresh UUIDv7 (A2) once and stores it with the entry (a, S1). `Deliver` sends a
    `pending` entry with its stored id and the current `epoch` (b, c); a retry sends the same entry. `Ack` only removes.
    `Fence` closes, after which `Deliver` is disabled (d, S2).
  - *Implication (O3)*: J ⇒ P. With `001`'s ids derived from `utteranceId` (TUT-D3), a redelivery is a no-op there.
  - *Rehydration and upcasting (O4, O5)*: see the model.
- **Evidence**:
  - *Property*: `VOX-I2/pt-init`; `VOX-I2/pt-step` (connections with pending queues, lost and duplicated acks, fence
    signals); `VOX-I2/pt-trace`
  - *Mutants*: `VOX-I2/mu-1` the id assigned at send time; `VOX-I2/mu-2` deliveries continue after `Fence`; `VOX-I2/mu-3`
    the epoch re-read on every `Opened` (the session's current epoch) instead of pinned at the connection's first
  - *Unit*: a lost ack leads to a retry with the same id
  - *Integration*: gateway and tutoring service in process: dropped acks and a second connection; `001` records one
    response per utterance and the first connection is closed
  - *Golden*: GS-RES-04, GS-RES-07
  - *Formal*: n/a

### VOX-I3 · Audio retention follows the current scope

- **Kind**: aggregate (`VoiceConnection` and `RoomConnection`, with `004`'s child gate)
- **Enforced by**: `AudioStore.write(segment, token)`, which takes a `GateToken` with the `audio` scope obtained in the
  write's own transaction (A3)
- **P**: an audio segment is written to durable storage only if the child's `audio` scope is granted at the time of the
  write; and (VOX-2026-12-02) a segment of room audio only if the `audio` scope is granted at the time of the write for **every** child
  whose voice the segment may carry (the owner of an `Own` track; every child present at a `Shared` track's device), and never for a
  `Teacher` track.
- **CTI**: the scope read once at connection time and reused. With the scope granted at connect, P holds; the guardian
  revokes the `audio` scope mid-lesson, and the gateway keeps writing under the snapshot, violating P. For a room: a `Shared` track's
  segment written under the scope of the child who owns the device while another child present has the scope off.
- **S**: **S1** every write obtains its token in its own transaction and the token is valid only there (`004` FAM-D9);
  **S2** the default store is a null store, replaced by the real one only for a connection whose scope was granted at
  connect (an optimization; S1 alone carries P); **S3** (room) the holders of a segment are computed from the track's roster and not
  from its attribution (an unattributed or overlapped segment still has holders); one token per holder, taken in ascending id order in the
  write's own transaction, and the write needs all of them; a `Teacher` track has no store (the null store). The January build wires the
  null store for rooms (VOX-D28).
- **J**: P ∧ S1 ∧ S2 ∧ S3
- **Proof**:
  - *Init (O1)*: nothing written.
  - *Consecution (O2)*: `WriteAudio` obtains a token under the gate's share lock; with the scope granted it writes in that
    transaction, otherwise it refuses (S1). A revocation takes the gate's exclusive lock, so a write either commits before
    it or sees the revoked scope (`004` FAM-P1). Other inputs write nothing. *Room*: `WriteAudio(segment)` obtains the tokens of every holder (S3) under the gates' share locks in one transaction and writes only if all grant the scope; one revocation among them refuses the write.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: see the model.
- **Evidence**:
  - *Property*: `VOX-I3/pt-init`; `VOX-I3/pt-step` (connections with and without the scope; scope changes between writes);
    `VOX-I3/pt-trace`
  - *Mutants*: `VOX-I3/mu-1` the scope snapshot from connect used for every write; `VOX-I3/mu-2` the null store bypassed
    when a debug flag is set; `VOX-I3/mu-3` the object written after the gate's transaction has ended, so that the check and
    the write are no longer one step (added VOX-2026-11-29, with the evidence against the real gate); `VOX-I3/mu-4` (room) a `Shared` segment written under the scope of the device owner alone, in place of every holder (added VOX-2026-12-02)
  - *Unit*: a connection without the scope never constructs the real store
  - *Integration*: a scope revocation racing audio writes, in process, against a fake gate with the share and exclusive
    lock semantics of `004` FAM-P1 and an object-store stub, and the runner's own use of the store; and, since VOX-2026-11-29
    (T022b), against `004`'s real gate (`GateService.audio_gate`) in memory and on a throwaway PostgreSQL 16, with an object
    store that records what the gate said at the moment of each write: the write is made inside the gate's transaction (a
    change of consent that may not wait is refused for the lock), every write asks again and gets its own token, a revocation, a
    deletion and a consent without the scope refuse every write, and threads writing while a revocation commits leave no write
    ordered after it (`tests/integration/voice/test_audio_scope_real_gate.py`); and through the voice gateway beside the other
    contexts (`tests/integration/cross`: revocation, re-consent, a scope taken away and given back, deletion); and for room audio (T054) a `Shared`
    segment racing the revocation of one of its holders against `004`'s class gate, in memory and on PostgreSQL
  - *Golden*: GS-GRP-06, GS-GRP-09 (for room audio)
  - *Formal*: n/a

### VOX-I4 · Attribution confidence: never credit another child

- **Kind**: aggregate (`RoomConnection`)
- **Enforced by**: `Finalize` (the only place an attribution is assigned), the binding rule of the shared-microphone path, `Subscribe`
  (the edge of eligibility)
- **P**: (a) every final utterance of a room carries one `Attribution`, assigned once at finalization: `Known(participant, source,
  confidence)` or `Unattributed(reason)`; (b) `Known` only if `confidence ≥ τ` (the threshold frozen at `Opened` and recorded on the
  utterance), where for `source = Track` the participant is the owner of the track the audio came from, and for `source = Diarization` the
  participant is the binding of the segment's cluster and `confidence ≤ min(the diarizer's, the binding's)`; (c) an utterance is never
  attributed to a participant other than the one its own evidence names: audio captured on a track is never credited to another track's
  owner, and a `Shared` track has no owner, so it is never `Known` by `Track`; (d) overlapping speech on a `Shared` track (two clusters
  in one segment) is `Unattributed(Overlap)`, with no split credit; (e) the audio of a participant who is not eligible is not subscribed
  and so produces no utterance at all.
- **CTI**: a `Shared` track whose diarizer returns cluster `c3` with confidence 0.92, bound to child `A` from an invitation whose
  response window was entered by a different child, with binding confidence 0.55 (below `τ = 0.80`). Nothing has been attributed, so
  P holds; the segment is finalized with the diarizer's confidence alone, `Known(A, Diarization, 0.92)` is delivered, and a child's
  words are credited to `A` on evidence that was never above the threshold, violating (b). Alone, P is not inductive: the confidence
  must be the minimum of every piece of evidence, and the binding must be anchored.
- **S**: **S1** the attribution is computed in `Finalize` only, from the segment's own evidence (its track, its clusters, its scores)
  and written once into `heard` (a redelivery changes nothing); **S2** `confidence` is the minimum of every component (the track's
  ceiling and its second-voice check, the diarizer's, the binding's): more evidence never raises it above a component; **S3** a binding
  `cluster → participant` is created only from an *anchored* observation (a single cluster speaking within the response window of an
  invitation addressed to that participant, with no overlap), only for an eligible participant, with its own confidence, held in memory
  for the class and dropped at `Closed` (no voiceprint, no template: VOX-D24); **S4** `τ` is frozen at `Opened`; **S5** a `Shared`
  track has no owner and an `Own` track has exactly one (the platform's tag, A4); **S6** the subscriptions are exactly the tracks of the
  eligible roster the runner last sent (FAC-P3's edge), so an ineligible participant's audio never reaches `Finalize`; **S7** (clarified 2026-12-02 b, found by the trace test) a binding or an invitation survives a `Subscribe` or a `TrackEnded` only for a child who is still seated at that live shared device (the roster's `device`), so a child who moved to a device of their own, or whose device is no longer subscribed, takes their bindings with them.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5 ∧ S6 ∧ S7
- **Proof**:
  - *Init (O1)*: nothing finalized, no binding, no subscription.
  - *Consecution (O2)*: `Opened` sets `τ` (S4) and the roster. `Subscribe(roster)` subscribes exactly the eligible tracks and drops the
    others (S6, e). `Finalize` on an `Own` track: the participant is the track's owner (S5), `confidence = min(c_track, 1 − p_second_voice)`
    (S2) and is `Known` only at or above `τ`, else `Unattributed(LowConfidence)` (a, b, c). On a `Shared` track: one cluster with a
    binding above `τ` gives `Known(binding, Diarization, min(diarizer, binding))`; no binding, `Unattributed(MixedTrackUnbound)`; two
    clusters, `Unattributed(Overlap)` (d); an unknown speaker, `Unattributed(UnknownSpeaker)`. A binding is created or refreshed only by an
    anchored observation (S3) and is never raised by a later unanchored one. `Deliver`, `Ack` and the others assign nothing (S1).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: see the model (a room connection is not persisted).
- **Evidence**:
  - *Property*: `VOX-I4/pt-init`; `VOX-I4/pt-step` (room connections with tracks of every kind, bindings of every confidence, segments with any
    scores, overlaps and second voices; any input including forged owner tags); `VOX-I4/pt-trace` (random classes with children
    joining, leaving, sharing a device and speaking over each other; an oracle written from the text recomputes every attribution
    from the segment's evidence)
  - *Mutants*: `VOX-I4/mu-1` a `Shared` segment is credited to the device's owner by the `Track` rule; `VOX-I4/mu-2` the confidence
    is the diarizer's alone (the binding's ignored, the CTI); `VOX-I4/mu-3` an overlap on a `Shared` track is attributed to the louder
    cluster; `VOX-I4/mu-4` a binding is made from a segment outside the invitation's response window, not an anchored one (reworded 2026-12-02 b: an invitation-less binding names no child, so the window is the part of the anchor that a mutant can drop); `VOX-I4/mu-5` a later finalization of the same
    `utteranceId` overwrites `heard` (an upgrade by repetition); `VOX-I4/mu-6` `Subscribe` keeps the track of a child who stopped being eligible
  - *Unit*: a sibling's voice on a child's own track lowers the confidence below `τ`; the confidence just below and just at `τ`; two
    children at once on one microphone credit nobody; a binding is dropped at `Closed`; an unknown participant's track is not subscribed
  - *Integration*: the room connection over a fake conference with own-device tracks and a fake diarizer, replaying synthetic classes
    with known speakers: the attribution of every utterance is compared with the truth (a benchmark input, `007` EVL-I6); the contract
    test with `011` pins that its `Attribution` has the same shape (FAC-I6)
  - *Golden*: GS-GRP-03, GS-GRP-09
  - *Formal*: n/a

### VOX-I5 · Floor and yield

- **Kind**: aggregate (`RoomConnection`)
- **Enforced by**: `Speak` (refused while a teacher speaks), `TeacherOnset` and `Yield` (stop in the same step), `Chunk` (the pacer's
  lead and the stream's identity)
- **P**: (a) while a `Teacher` track is speaking, no outbound stream plays and none starts (`Speak` is refused with `TeacherSpeaking`);
  (b) a yield (a teacher's onset, the runner's `Yield(cause)`, or an eligible child's sustained speech when the plan says Lumi yields to
  children) stops the stream in the same step, drops its queued messages and its remaining chunks, and the stream is never resumed: the
  runner decides again; (c) the outbound audio is paced so that the audio sent but not yet played never exceeds the lead `L` (250 ms,
  proposed), hence the audible overrun after a yield is at most `L` plus the transport's delay; (d) one outbound stream per room
  connection (VOX-I1 (a)).
- **CTI**: a room connection with `out = {streamId: 7}` and a `Teacher` track silent. A `TeacherOnset` arrives; the handler records the
  track as speaking and sets `yieldReq` but leaves `out` for the next tick. P holds before the onset; after it the stream plays on while
  the teacher speaks, violating (a). Alone, P is not inductive: the onset and the stop must be one step, and the chunks of the stopped
  stream must be refused.
- **S**: **S1** `teacherSpeaking ⇒ out = ⊥ ∧ speechQueue = ∅` (the onset's handler stops, drops and records in one step); **S2** `yieldReq ≠
  ⊥ ⇒ out = ⊥`, and every chunk carries the `streamId` of `out`, a stale one being refused at the sink; **S3** the pacer sends a chunk
  only if `sentMs − playedMs + chunkMs ≤ L`; **S4** a stopped stream is never restarted by the connection (only a new `Speak` starts one, after
  the runner's new decision); **S5** `Speak` is accepted only in `mode = Live` and with `out = ⊥`, else it queues or is refused.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5
- **Proof**:
  - *Init (O1)*: no stream, no teacher speaking, nothing sent.
  - *Consecution (O2)*: `TeacherOnset`: set the track speaking, clear `out`, the queue and the unsent chunks, emit `FloorYielded`, in one step
    (S1, a, b). `Speak`: refused while `teacherSpeaking` (a); otherwise as VOX-I1 (d, S5). `Yield(cause)`: the same stop (S2, b); the
    stream is not restarted (S4). `Chunk`: accepted only for the current `streamId` and within the lead (S2, S3, c). `TeacherOffset`:
    nothing starts by itself (S4). `TtsDone`: clears `out`. A child's sustained speech while Lumi speaks and the plan says yield: the
    same stop with cause `ChildSpoke`.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: see the model.
- **Evidence**:
  - *Property*: `VOX-I5/pt-init`; `VOX-I5/pt-step` (room connections with streams, queues, speaking teachers, pending yields, any input);
    `VOX-I5/pt-trace` (random speech, teacher onsets and offsets, yields, chunks; the model records every chunk sent after a yield and
    after a teacher's onset: none)
  - *Mutants*: `VOX-I5/mu-1` the onset sets `yieldReq` and leaves `out` for the next tick (the CTI); `VOX-I5/mu-2` the sink accepts a stale
    `streamId`; `VOX-I5/mu-3` `Speak` starts while a teacher speaks; `VOX-I5/mu-4` the pacer's lead check removed (the whole sentence sent at
    once); `VOX-I5/mu-5` a yield leaves the queue, so the next message starts at once
  - *Unit*: a teacher's onset in the middle of a sentence; a `Speak` during a teacher's speech is refused; a yield followed by a late
    chunk; the lead at its limit; two yields in a row
  - *Integration*: the room connection over a fake conference sink with a measured delay: the time from a teacher's onset to the last
    audible sample of Lumi is within `L` plus the delay, over many runs; the runner's yield command through `RoomLink` (the floor chain of
    `011` FAC-I3)
  - *Golden*: GS-GRP-03, GS-GRP-04
  - *Formal*: n/a

### VOX-I6 · Echo exclusion

- **Kind**: aggregate (`RoomConnection`)
- **Enforced by**: `Finalize` (the echo test over the segment's overlap with the echo windows), `Subscribe` (Lumi's own track is never
  subscribed), the yield decision (an echo is no barge-in)
- **P**: (a) Lumi's own voice is never an utterance: its own track is never a source, and a segment whose audio overlaps an echo window
  (the interval in which Lumi's output may return through a room microphone: from the first chunk of a stream to its end plus `T_tail`) is
  delivered, as a child's or as unattributed, only if the `EchoReference` score of the overlap is below `ε` and the transcript does not
  match Lumi's recent text; otherwise it is dropped and counted; (b) a dropped echo is credited to no one, triggers no invitation and no
  floor event; (c) a sustained speech that overlaps an echo window yields Lumi (a barge-in) only if its running echo score is below `ε`.
- **CTI**: Lumi speaks (`out ≠ ⊥`), a `Shared` track hears it faintly and a child begins to speak half a second after the stream began.
  The echo score is read once, at the start of the segment, when the child had not yet spoken and the return was weak: below `ε`. The
  segment, which in fact overlaps the whole stream, is finalized as a child's utterance with the tutor's words mixed in, violating (a).
  Alone, P is not inductive: the score must cover the whole overlap, and the windows must be recorded.
- **S**: **S1** Lumi's own track is `subscribed = false` and has no owner (A4); **S2** `outWindows` holds an interval for every stream from its
  first chunk to its end plus `T_tail`, appended in the step that starts the stream (never reconstructed); **S3** a finalized segment records
  `overlap = segment ∩ outWindows` and its score is the `EchoReference` score over exactly that overlap (A5); a segment with `overlap ≠ ∅` and
  a score at or above `ε`, or a transcript matching Lumi's recent text above `θ`, is dropped; **S4** a drop emits no utterance, no floor event
  and no yield; **S5** a barge-in candidate during a window is held until its running score over the elapsed part is known, below `ε`.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4 ∧ S5
- **Proof**:
  - *Init (O1)*: no stream, no window, nothing delivered.
  - *Consecution (O2)*: `Speak` starting a stream appends its window (S2); `TtsDone` and `Yield` close the window's end at the stop time plus
    `T_tail`. `Subscribe` never subscribes Lumi's track (S1). `SegmentEnded` → `Finalize`: computes `overlap`, the score over it and the text
    match (S3); drops and counts, or delivers with the attribution of VOX-I4 (a, b, S4). `VadOn` during a window: no yield until the
    running score is below `ε` (c, S5). Other inputs deliver no utterance.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: see the model (windows are not persisted; a restarted connection has none and no stream).
- **Evidence**:
  - *Property*: `VOX-I6/pt-init`; `VOX-I6/pt-step` (room connections with streams, windows and segments of every overlap and score, tails,
    any input); `VOX-I6/pt-trace` (random speech with Lumi's own output fed back into shared tracks at random gains and delays; the
    oracle knows what was echo and checks that none is delivered as an utterance, with the reference signal present and absent from the
    run's configuration)
  - *Mutants*: `VOX-I6/mu-1` the score is read at the start of the segment, not over the overlap (the CTI); `VOX-I6/mu-2` `T_tail` is 0 (the
    room's reverberation counted as speech); `VOX-I6/mu-3` Lumi's own track is subscribed and filtered by a name; `VOX-I6/mu-4` a dropped echo
    still emits a floor event (an invitation answered to nobody); `VOX-I6/mu-5` the text match against Lumi's recent text is removed
  - *Unit*: Lumi's words returning through a shared microphone; a child speaking over the tail of a sentence; a short echo below the
    energy gate; a text match; a barge-in candidate that is an echo
  - *Integration*: the room connection with a fake room whose microphone returns Lumi's PCM at a gain and delay, with and without the
    reference signal: no echo is delivered; the echo benchmark's harness (T059, `007` EVL-I6) measures the residual leak rate
  - *Golden*: GS-GRP-12
  - *Formal*: n/a
