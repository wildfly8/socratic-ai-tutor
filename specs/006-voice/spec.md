# Context: Voice

**Spec**: `specs/006-voice` · **Code**: VOX · **Kind**: bounded context (generic) · **Status**: Draft · **Last amended**: 2026-12-02 (VOX-2026-12-02: the room, `RoomConnection`, attribution, floor and yield, echo exclusion, VOX-I4 to VOX-I6, VOX-D11 superseded; before: 2026-11-29, VOX-2026-11-29: `004`'s real gate and types, a permit for each call, the audio in the deletion manifest; 2026-11-28 d: the talk screen; c: a close that can be cancelled; b: the gateway core; Azure AI Speech wired first)

## 1. Boundary

- **Purpose**: The child's voice channel: capture the child's speech on the tablet, decide when the child has finished,
  transcribe it (Korean-accented English, with Korean words mixed in), and speak the tutor's committed utterances;
  turn-taking and barge-in; audio privacy. One child per `VoiceConnection` (the 1:1 tablet tutor), and, since VOX-2026-12-02,
  a multi-participant `RoomConnection` for live group classes that Lumi facilitates (`011-facilitation`, the owner's decision of
  2026-12-02; VOX-D22): per-participant tracks, attribution of every utterance with a confidence and an honest "unknown", overlap,
  one outbound voice that yields to the teacher, and the exclusion of Lumi's own echo. The strategy's Korean research partner,
  whose group-audio processing targets classrooms, is a candidate of the mixed-track path, measured by the group-audio harness as
  a capability benchmark before any real class (VOX-D27). Users: the child (the talk screen), `001-tutoring` (transcripts in, utterances out), `011-facilitation` (attributed
  transcripts and floor events in, speech and yields out), `007-evaluation` (the voice tier T3 and the capability benchmarks).
- **In scope**: the talk screen of the web client (microphone with echo cancellation, the character's listening, thinking
  and speaking states, a tap-to-talk fallback, the picture card area); the WebSocket audio transport; the voice gateway
  process (a Pipecat pipeline: voice activity detection with child-tuned endpointing, streaming speech recognition with
  keyterm biasing, the edge redaction of `005`'s rules, streaming speech synthesis, barge-in); the internal channel to
  `001`; the `VoiceConnection` aggregate (in memory); audio retention under the `audio` scope; the speech bake-off on
  Korean children's English; anti-corruption layers to the recognition and synthesis vendors and to the Korean research
  partner's group-audio service (the benchmark harness and a candidate of the mixed-track path, VOX-D27). Since VOX-2026-12-02 also: the
  `RoomConnection` aggregate (in memory); the `RoomTransport` port and its conference adapter (audio only, FAC-P3); per-track endpointing
  and attribution; the `Diarizer` and `EchoReference` ports; the outbound voice's pacing and yield; room audio retention (the null store
  in the January build, VOX-D28).
- **Out of scope**: what the tutor says → `001-tutoring`; safety classification → `005-safety` (the gateway applies only
  its deterministic redaction); consent → `004-family`; latency targets of the whole turn → `001-tutoring` (this context
  owns its stages of the budget); who speaks when in a class (the floor policy, fairness, the plan, the teacher's commands) →
  `011-facilitation`; which conference platform Ark's classes run on → the owner (VOX-Q13).
- **Owns**: code `src/arkacademy/voice/{domain,application,adapters}` (the gateway process) and the talk screen in `web/`;
  data: none, except encrypted audio segments under the `audio` scope (object storage, 30 days); supporting files
  [invariants.md](./invariants.md), [contracts/voice-protocol.md](./contracts/voice-protocol.md), [plan.md](./plan.md),
  [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Connection | One live WebSocket from a tablet to the gateway: a `connectionId`, bound to a session and the session's epoch |
| End of speech | The voice activity detector's decision that the child has finished (silence after speech, tuned for children) |
| Final transcript | The recognizer's final text for one utterance, with its `utteranceId`, its n-best hypotheses and their calibrated confidences (VOX-D10) |
| Group audio | Several speakers in one room (a classroom): one track per participant, or one mixed track with diarization (who spoke when), speaker attribution, overlapping speech. Since VOX-2026-12-02 the classroom is a deployment mode (VOX-D22), gated before a real class by its capability benchmark (VOX-D27) |
| Room connection | One live connection of the facilitator's agent to one room of a class: a `roomConnectionId`, bound to a class room and the runner's epoch, with many inbound tracks and one outbound voice (`RoomConnection`, VOX-D22) |
| Track | One stream of audio of the room: `Own` (a participant joined from their own device: the platform tags it with that participant), `Shared` (one microphone for several children: no owner, a mixed track) or `Teacher` (activity only: no recognition, no retention) |
| Attribution | `Known(participant, source, confidence)` or `Unattributed(reason)`, assigned once to every final utterance of a room; `source ∈ {Track, Diarization}`; below the class's threshold `τ` it is unattributed, never credited to another child (VOX-I4, VOX-D23) |
| Binding | A session-local, in-memory link from a diarizer's anonymous cluster to a participant, made only from an anchored observation (the response to an invitation); never persisted, no voiceprint (VOX-D24) |
| Floor, yield | Who may speak now is `011`'s decision; the voice side's duty is that Lumi, the one outbound voice, stops within a bounded time when the teacher speaks or the runner asks, and is never resumed (VOX-I5, VOX-D25) |
| Echo window | The interval in which Lumi's own output may return through a room microphone: from a stream's first chunk to its end plus a tail; speech overlapping it is excluded unless the reference-signal score says it is not an echo (VOX-I6, VOX-D26) |
| Keyterms | The target word, its variants and distractors of the open question, sent to the recognizer as biasing |
| Barge-in | The child speaking while the tutor speaks: synthesis stops and the gateway listens |
| Speak message | A committed utterance from `001` (`SpeakableUtterance`: event id, text, verdict hash) |
| Fenced | A connection whose epoch is no longer the session's; it is closed |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Partnership on the turn protocol: this context supplies final transcripts and connection events, `001` supplies speak messages and fencing | [contracts/voice-protocol.md](./contracts/voice-protocol.md) |
| `004-family` | Customer of the `audio` scope check for every audio write, and of the child gate's token for every call to a speech vendor (a permit for each call, VOX-D20; each adapter built for one registry entry, FAM-P2); supplier of the audio's entry in the deletion manifest (FAM-D10, FR-VOX-12); since VOX-2026-12-02 also customer of the class purposes' token for every child a room track may carry (`permits_all`, FAM-D32) and of the class gate for room audio's `audio` scope (VOX-I3) | `family.contracts` (`AudioGate`, `GateToken`, `ProcessorEntry`, `ProcessorGuard`, `PurgeTarget`) |
| `005-safety` | Customer of the deterministic redaction rules | `safety.contracts.Redaction` |
| `007-evaluation` | Upstream: the voice tier T3 drives the gateway with synthetic child voices | [contracts/voice-protocol.md](./contracts/voice-protocol.md) |
| `011-facilitation` | Supplier of attributed final transcripts per participant, floor and overlap events (echo already excluded) and of the eligible roster's subscriptions' inputs; customer of the room's speech, the floor yield and the room's connection state; the attribution's shape is pinned by a contract test on both sides (VOX-I4, FAC-I6) | [contracts/room-protocol.md](./contracts/room-protocol.md); `011`'s [contracts/ports.md](../011-facilitation/contracts/ports.md) |
| `010-vision` | None, by design: the room adapter subscribes to audio tracks only (FAC-P3) and `010`'s tripwire scans `voice/adapters` for a video subscription | `tests/unit/vision/test_gate_closed.py` |
| `009-platform` | Customer of deploy, secrets (speech credentials live only here), telemetry, and (VOX-2026-12-02) the audio-only room credential | `platform.telemetry`, `platform.rooms` |
| Speech vendors (outside) | Anti-corruption layers for recognition and synthesis; each a processor of the registry (FAM-P2); Azure AI Speech in Korea Central wired first (VOX-D13) | `voice.adapters.azure_speech`, `voice.adapters.asr_*`, `voice.adapters.tts_*` |
| Korean research partner (outside) | Anti-corruption layer for group-audio processing: the benchmark harness on consented recordings and, if it passes, a candidate of the mixed-track path (VOX-D27); a candidate in the single-child recognition bake-off if it offers one; no partner with a published API identified yet (VOX-Q5) | `voice.adapters.group_audio_kr`, `voice.adapters.asr_kr` (candidate) |
| Conference platform (outside, FAC-Q1) | Anti-corruption layer: the room's participants and tracks, audio only (VOX-D29); each a processor of the registry under the purpose `class-transport` (FAM-D32); none chosen yet | `voice.adapters.room_*` behind `RoomTransport` |

## 3. Current model (as of 2026-12-02)

**Amendment VOX-2026-12-02, built over fakes in VOX-2026-12-02 b** (the room: `RoomConnection`, `011-facilitation`, `docs/group-facilitation-analysis.md`
section 2.1): a second aggregate beside `VoiceConnection` with per-participant tracks, attribution, overlap, floor and yield and echo
exclusion (VOX-I4 to VOX-I6, VOX-D22 to VOX-D29), the diarization and echo-reference ports and the mixed-track path, the group-audio
harness as the capability benchmark, and VOX-I1 restated per connection and VOX-I3 extended to room audio. VOX-D11 is superseded (History).
Built (b): `RoomConnection` with the evidence of VOX-I1 (room), VOX-I3 (room audio, in memory), VOX-I4, VOX-I5 and VOX-I6, the room runner, the ports with fakes, the codecs, the group-audio harness over synthetic fixtures. Not built: a real conference or diarization adapter (the owner's decisions, VOX-Q12, VOX-Q13), VOX-I3 for rooms against `004`'s real class gate on PostgreSQL (`004` has not built it), the benchmark on real recordings (owner-only).

Proposed. Since VOX-2026-11-29 (INTEGRATION 1) the processor and gate types are `004`'s own (`family.contracts`: `ProcessorEntry`, `ProcessorPermit`, `GateToken`, `AudioGate`; the stand-ins of `application/ports.py` are gone): every call to a speech vendor takes a permit from the child's gate for the length of that call (`PermitSource`, `adapters/family_gate.py`'s `GatePermits`; VOX-D20), the Azure adapters are built for one registry entry through a `ProcessorGuard` and ask the token for the purpose `lesson` before any request is made, VOX-I3 is tested against the real gate on PostgreSQL (T022b), and a child's retained audio lies under the child's own prefix and is removed by the audio's entry in the deletion manifest (FR-VOX-12, VOX-D21; the gateway's composition root, which registers it, is T047). Built (VOX-2026-11-28): the `VoiceConnection` aggregate with the evidence of VOX-I1 to VOX-I3, the connection
runner that performs its effects, the audio store, the Azure AI Speech adapters (VOX-D13), and the gateway core without a
framework (VOX-D15): the endpointer (VOX-D14), the wire codecs, the hub that authenticates, opens, routes, retries and
fences, a development detector, and the FastAPI WebSocket endpoint. Built (VOX-2026-11-28 d): the talk screen in `web/`
(states, the microphone and its indicator, tap-to-talk, barge-in, the picture card, reconnection, fencing, Korean and English)
and the gateway's serving of its build with the page's policy; tested in headless Chromium with a fake microphone, not yet
on a tablet. Not built: the Pipecat and Silero adapters, the internal channel's real transport, the talk screen's credential
and picture sources (VOX-Q8, VOX-Q9), and its test on real tablets (VOX-Q2).

### The talk screen (VOX-2026-11-28 d)

What the child's tablet shows and does, as built in `web/` (a React and TypeScript client; vitest and Chromium tests):

| Phase | When | Microphone | The screen |
|---|---|---|---|
| `idle` | before the child's tap, and after the page was in the background | closed | the character asleep, one big start button |
| `connecting` | after the tap, until the gateway's first `state` | closed | awake, looking about |
| `listening`, `thinking`, `speaking` | the gateway's `state`, with the exceptions of VOX-D17 | open | the character's pose; the tap-to-talk button; the picture card when `display` names one |
| `offline` | the connection was lost; the tablet retries by itself, or has given up | closed | grey, a grown-up's notice, a retry button only after it has given up |
| `blocked` | the microphone was refused or went away | closed | a grown-up's notice and a retry button |
| `fenced` | the gateway closed the connection with reason `fenced` | closed | "this lesson is continuing on another tablet", final |
| `ended` | the gateway closed it with reason `ended` | closed | "the lesson is over", final |

The microphone indicator is lit exactly while the microphone is open and shows its level; the child's buttons carry no text (a
start button, a hold-to-talk button, a retry button), their targets are at least 96 px, and no string is written in a component:
every word is in the Korean and English catalog, and the words are for a grown-up. The screen makes no request but to its own
gateway and keeps nothing (VOX-D18). The reducer behind it (`web/src/screen/state.ts`) is pure; its guarantees are listed at its head
and checked for every sequence of events by a model of its effects (plan, "As built and measurements").

### The room (VOX-2026-12-02, proposed)

What a class needs from the voice context. There are two situations and they are very different:

| Situation | What the audio looks like | Attribution |
|---|---|---|
| **Own device**: each child joins from a device | One audio track per participant, tagged by the conference platform | By **track**: the speaker is the participant that owns it; no diarization. Identity is certain (A4), but a track is a household, not a person (a sibling or a parent may speak beside the child), so the confidence is capped (`c_track`, proposed 0.90) and falls below the threshold when a second voice is detected on the track |
| **Shared microphone**: several children in one room (a classroom, siblings on one tablet, a breakout of two on one device) | One mixed track | By **diarization** (a partner capability, benchmarked) and an **invitation-anchored binding** of its anonymous cluster to the child just invited; with a confidence; below the threshold, or with two clusters at once, the utterance is **unattributed** |

A `RoomConnection` (VOX-D22) does this, all in a pure state machine:
- **Subscriptions**: only the audio tracks of the participants that `011` reports eligible; Lumi's own track and every video or
  unknown-kind track are never subscribed (VOX-I4 S6, FAC-P3, VOX-D29). An ineligible participant's voice is dropped at the edge.
- **Per-track endpointing**: each track has its own voice-activity state and its own endpointer (VOX-D14's values by default); a
  `Teacher` track is activity only (VOX-D28).
- **Attribution** of every final utterance, once, with its confidence and the class's threshold `τ` (VOX-I4); overlap on a shared track
  is unattributed.
- **Floor and yield**: one outbound voice per room, paced at about real time with a lead of at most 250 ms; the teacher's onset, the
  runner's yield or an eligible child's sustained speech (when the plan says so) stops it within a bound and it is never resumed
  (VOX-I5).
- **Echo exclusion**: Lumi's own voice returning through the room is excluded by track identity, by the reference-signal score over the
  overlap and by a match with Lumi's recent text (VOX-I6).
- **Processors**: a room track is sent to recognition or diarization only under the tokens of every child it may carry (`permits_all`,
  FAM-D32); a track that may carry a guest's voice or a non-permitting child's is not sent (FR-VOX-11).

Proposed parameters, all configuration and all set by the benchmark (VOX-Q11): `τ` (set by the class, `011` FAC-Q11), `c_track` 0.90,
the second-voice rule (confidence × (1 − p), below `τ` when `p` is high), the pacer's lead `L` 250 ms, the yield bounds (teacher 300 ms,
child barge-in after 300 ms of speech), `T_tail` 400 ms, the echo score threshold `ε` 0.30, the text-match threshold `θ` 0.60.

### User scenarios and acceptance

1. **The child talks, the tutor answers (P1).** The child answers "Brave!"; the gateway decides the end of speech, sends
   one final transcript with its `utteranceId`, and plays the tutor's reply. Golden T3; VOX latency spans.
2. **The child interrupts the tutor (P1).** The child starts talking while the tutor speaks; the tutor stops at once and
   listens; the tutor's voice does not leak into the transcript. `VOX-I1`.
3. **A flaky network does not double an answer (P1).** An acknowledgement from `001` is lost and the transcript is sent
   again: same `utteranceId`, applied once. `VOX-I2`; GS-RES-04.
4. **A second tablet takes over (P1).** The lesson is resumed on another tablet; the first connection is fenced and closed.
   `VOX-I2`; GS-RES-07.
5. **No audio is kept without consent (P1).** With the `audio` scope off, no audio segment is written; when the guardian
   turns it off mid-lesson, writing stops at once. `VOX-I3`.
6. **Noisy room (P2).** The child taps and holds the talk button when automatic detection struggles.
7. **A Korean child's English is recognized (P1).** "브레이브!" (*brave* with an added vowel) and "용감한, brave!" (Korean and
   English mixed) come out as transcripts whose hypotheses carry calibrated confidences, so `001` can grade the answer.
   Golden T3 with Korean-accented synthetic voices; GS-EFL-02, GS-EFL-03.
8. **The classroom capability is measured, not assumed (P1, amended VOX-2026-12-02).** The group-audio harness replays consented classroom
   recordings and synthetic classes through the mixed-track path and the partner candidates and reports diarization error, speaker-attributed
   word error, overlap handling, echo leakage and floor latency as capability benchmarks (`007` EVL-I6); a configuration that does not pass
   is not used for a real class.
9. **Each child on their own device is attributed by track (P1).** Two children answer in turn: each utterance is `Known` to the owner of
   the track it came from, with a confidence below 1 because a track is a household; a sibling's voice on the track lowers it below the
   threshold and the utterance is unattributed. `VOX-I4`; GS-GRP-01, GS-GRP-09.
10. **Two children share a microphone (P1).** The child just invited answers and the cluster is bound; later answers of that cluster are
    `Known`; two children at once credit nobody. `VOX-I4`; GS-GRP-03, GS-GRP-09.
11. **The teacher speaks over Lumi (P1).** Lumi stops within the bound, drops its queue and is not resumed; it starts nothing while the
    teacher speaks. `VOX-I5`; GS-GRP-03, GS-GRP-04.
12. **Lumi's voice comes back through the room (P1).** The echo is never transcribed as a child, never credited and never triggers a
    barge-in. `VOX-I6`; GS-GRP-12.
13. **Room audio is kept only with every holder's scope (P2).** With the January build's null store nothing is kept; when the owner
    allows retention, a mixed segment is written only if every child present has the scope. `VOX-I3`; GS-GRP-06, GS-GRP-09.

### Requirements

- **FR-VOX-1**: WebSocket audio over TLS (16 kHz mono) with browser echo cancellation; WebRTC only if the measured jitter or
  latency misses the budget (VOX-D1).
- **FR-VOX-2**: end-of-speech detection tuned for children (a longer silence threshold than adult defaults, measured in the
  bake-off), with a tap-to-talk fallback (VOX-D2, VOX-D7).
- **FR-VOX-3**: streaming recognition of English with Korean code-switching, biased with the open question's keyterms
  (target, variants, Korean-transfer pronunciations, distractors, VOX-D4); the final transcript carries its n-best
  hypotheses with calibrated confidences (VOX-D10) and is redacted by `005`'s deterministic rules (Korean patterns
  included) before it leaves the gateway; each final transcript gets one `utteranceId` at finalization.
- **FR-VOX-4**: synthesis only of speak messages that pass the hash check, one stream at a time; further speak messages
  queue (VOX-I1).
- **FR-VOX-5**: barge-in stops synthesis before audio is forwarded to recognition (VOX-D5).
- **FR-VOX-6**: deliveries to `001` are at least once with the connection's epoch until acknowledged; a fenced connection
  delivers nothing more and closes (VOX-I2).
- **FR-VOX-7**: audio segments are written only with the `audio` scope, checked in each write's transaction; encrypted;
  deleted after 30 days (VOX-D6, VOX-I3).
- **FR-VOX-8**: the gateway's stages of `001`'s latency budget: final transcript ≤ 250 ms after end of speech and first
  synthesized audio ≤ 200 ms after a speak message (p50).
- **FR-VOX-9**: two synthesis voices: a child-friendly English voice for the tutor and a Korean voice for approved Korean
  lines (`001` TUT-D19), both chosen in the bake-off (TUT-Q5, VOX-Q3).
- **FR-VOX-10** (amended VOX-2026-12-02): the group-audio harness, the capability benchmark of the mixed-track path (VOX-D27): an
  offline runner over consented classroom recordings and synthetic classes (VOX-Q4, VOX-Q5) through `voice.adapters.group_audio_kr`
  and the other diarization candidates; it records diarization error rate, speaker-attributed word error rate on children's speech,
  overlap handling, attribution confidence calibration, echo leakage and latency as capability benchmarks (`007` EVL-I6); it is
  not part of any child's path, and a configuration that does not pass its benchmark is not used for a real class.
- **FR-VOX-11**: audio and transcripts go only to recognition and synthesis processors disclosed in the guardian's consent
  (`004` FAM-P2); a vendor processing in Korea is preferred at equal measured quality (VOX-D3); a room's track goes to a processor only under the
  tokens of every child it may carry (`permits_all`, `004` FAM-D32), and a track that may carry a guest's voice or a non-permitting
  child's is not sent (VOX-2026-12-02).
- **FR-VOX-12**: a deleted child's retained audio is removed with the rest of the child's data: every object is written under the
  child's own prefix, and the audio's entry in the deletion manifest of `004`'s purge job removes that prefix, idempotently and
  only when the child's gate says `Deleted` (`004` FR-FAM-7, FAM-D10; SC-FAM-2); a deleted child's audio is not kept again, because
  the gate refuses the write (VOX-I3) (VOX-D21).
- **FR-VOX-13** (VOX-2026-12-02): a `RoomConnection` joins one class room through the `RoomTransport` port, with one inbound track per
  subscribed participant and one outbound voice; it subscribes only to the audio tracks of the participants `011` reports eligible and
  to no video, screen-share or unknown-kind track (VOX-D22, VOX-D29, FAC-P3).
- **FR-VOX-14**: every final utterance of a room is delivered to `011` with one `Attribution`, assigned once at finalization: `Known`
  only at or above the class's threshold `τ` and only to the participant its own evidence names, otherwise `Unattributed` with a reason;
  the confidence and `τ` are recorded (VOX-I4, VOX-D23).
- **FR-VOX-15**: per-track endpointing: each track has its own voice-activity state and endpointer; a `Teacher` track is activity only
  and is neither recognized nor retained (VOX-D14, VOX-D28).
- **FR-VOX-16**: overlapping speech on a shared track is unattributed and credits nobody; on own-device tracks each track is attributed
  by itself, and a second voice detected on a track lowers its confidence (VOX-I4, VOX-D24).
- **FR-VOX-17**: the floor and yield: Lumi's one outbound voice is paced with a lead of at most 250 ms (proposed), starts nothing while the
  teacher speaks, stops within the bound on a teacher's onset or the runner's yield, drops its queue and is never resumed; the end-to-end
  latency is a measurement (SC-VOX-7; VOX-I5, VOX-D25).
- **FR-VOX-18**: echo exclusion: Lumi's own track is never subscribed; a segment overlapping an echo window is delivered only if the
  `EchoReference` score of the overlap is below `ε` and its text does not match Lumi's recent speech; a dropped echo triggers no floor
  event and no barge-in (VOX-I6, VOX-D26).
- **FR-VOX-19**: the `Diarizer` port and the mixed-track path: a shared track's anonymous clusters are bound to participants only by an
  anchored observation, in memory, for the class; no voiceprint, no enrolment and no template is created or stored (VOX-D24, VOX-D27).
- **FR-VOX-20**: room audio is retained only with the `audio` scope of every child the segment may carry, never from a `Teacher` track, and
  the January build wires the null store for rooms; the unattributed utterance's text is not persisted (VOX-I3, VOX-D28).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `VoiceConnection`, `RoomConnection` | VOX-I1 | One speaker at a time per connection: one synthesis stream; on a `VoiceConnection` the tutor's voice never overlaps what is sent to recognition (on a room that is VOX-I5 and VOX-I6); only verified speak messages are synthesized |
| `VoiceConnection` | VOX-I2 | Each final transcript has one stable `utteranceId`, is delivered with the connection's epoch, and nothing is delivered after fencing |
| `VoiceConnection`, `RoomConnection` | VOX-I3 | Audio is written only under the `audio` scope as it stands at the time of the write; room audio only under the scope of every child the segment may carry, never a teacher's |
| `RoomConnection` | VOX-I4 | Attribution confidence: an utterance is credited to a child only at or above the threshold and only on that child's own evidence, never to another child; overlap and unbound clusters are unattributed |
| `RoomConnection` | VOX-I5 | Floor and yield: the one outbound voice stops, in the same step, when the teacher speaks or a yield is asked, is never resumed, and is paced within a bounded lead |
| `RoomConnection` | VOX-I6 | Echo exclusion: Lumi's own voice is never an utterance, never credited, and never a barge-in |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| VOX-D1 | WebSocket audio for the MVP | Works behind home NATs without TURN servers or a media partner; WebRTC (a managed media server) only if measurements require it (constitution IX) |
| VOX-D2 | Pipecat pipeline with Silero voice activity detection, endpointing tuned for children | Open source, Python, built for cascaded voice agents; children pause mid-sentence, so adult defaults cut them off |
| VOX-D3 | Two recognition and two synthesis vendors in a bake-off (the Korean research partner as a candidate if it offers single-speaker recognition): target-word accuracy on consented recordings of Korean four-to-six-year-olds speaking English (Korean-transfer pronunciations and code-switching included) and a licensed children's corpus, confidence calibration, latency, processing region, zero-retention and DPA terms, cost; at equal measured quality, a vendor processing in Korea is preferred (amended VOX-2026-11-27 b, c: the owner's decision of 2026-11-27) | Children's speech is the weakest point of recognition, and Korean-accented children's English more so (`001` research R5, R10); the choice is measured |
| VOX-D4 | Keyterm or phrase biasing with the open question's target, variants and distractors | Raises target-word accuracy where it matters most |
| VOX-D5 | Barge-in on, with echo cancellation | Children interrupt; a tutor that keeps talking over them is frustrating |
| VOX-D6 | No raw audio kept unless the `audio` scope is granted; then encrypted for 30 days for quality review | Minimization (constitution I) |
| VOX-D7 | Tap-to-talk fallback button | Noisy homes defeat automatic detection |
| VOX-D10 | The recognition port returns n-best hypotheses with confidences calibrated on the bake-off's test set (reliability curve per vendor); `001`'s grade thresholds are set from that calibration (TUT-Q7) | The evidence grade (`001` TUT-D18) is only as honest as the confidence it reads |
| VOX-D11 | **Superseded by VOX-D22 to VOX-D28 (2026-12-02, VOX-2026-12-02); the row stays because other documents cite it.** It said: group audio (classrooms) is a capability of the Korean research partner evaluated in the technical PoC track, offline, on consented recordings; the product stays one child per connection (VOX-I1 unchanged); a classroom mode would need a new amendment with invariants of its own, starting with speaker attribution (a response is credited to a child only above a confidence threshold, otherwise unattributed, never to another child). What survives: the attribution rule is VOX-I4, the PoC harness is now the capability benchmark (VOX-D27), and the gate is the owner's (VOX-D22, FAC-D18) | The owner's decision of 2026-12-02 made the classroom the January deployment mode (constitution VII, 1.2.0); "Do not let the multimodal technology determine the product scope" (2026-11-27) still holds: the capability is proven by the benchmark before a real class, not assumed |
| VOX-D12 | Two synthesis voices (English tutor voice, Korean voice for approved lines); Korean is never synthesized from generated text | `001` TUT-D19 |
| VOX-D14 | Endpointing is a pure state machine with provisional defaults for four-to-six-year-olds: speech starts after 120 ms of speech, or 300 ms while the tutor speaks (so that the tutor's own voice leaking through the microphone does not cut it off); an utterance ends after 1200 ms of silence (adult defaults are about 700 to 800 ms: children pause mid-sentence), or at once when the tap-to-talk button is released, and never later than 60 seconds; the button starts an utterance whatever the detector says. The values are measured in the bake-off and set by the owner with the educators (VOX-Q7); they are configuration, never code | Children pause mid-sentence and interrupt (VOX-D2, VOX-D5); a fixed, tested policy with measured numbers beats a detector's defaults |
| VOX-D13 | Azure AI Speech in Korea Central is the first recognition and synthesis vendor wired (owner's decision 2026-11-28), behind `voice.adapters.azure_speech`: recognition through the REST API for short audio with `format=detailed` (final results, at most 60 seconds, every alternative with the vendor's confidence; an alternative without a valid confidence is dropped and counted, never given a default); synthesis through the REST text-to-speech API with SSML, streamed as 16 kHz 16-bit PCM; the synthesizer accepts only `VerifiedSpeech`, the gateway-side form of `001`'s `SpeakableUtterance`, built only from a `speak` message whose text matches its verdict hash, with Korean only from pre-approved lines; every call checks the consent permit first (FAM-P2); the free F0 tier serves development and synthetic voices only; before any child's audio: a paid tier under Microsoft's data protection terms, the processor entry and its disclosure, and the owner's word (T037); keyterm biasing and streaming need another route, because the REST API for short audio has no phrase lists and the Python Speech SDK is proprietary (Microsoft Software License Terms, not on the constitution's permissive list), so the choice among the Fast transcription REST API, a WebSocket client and an SDK exception is the owner's (VOX-Q6, T036); until then recognition runs without biasing, which the bake-off measures as its own configuration (plan); Azure stays one candidate of the bake-off (VOX-D3) | AudAi, named first on 2026-11-28, publishes no audio API ([research report](../../docs/research/audai-audio-api-review.md)); Azure offers a permanent free tier in both directions, a Korea Central region with data processed in the resource's region, n-best confidences (VOX-D10), pronunciation assessment, and English and Korean voices; speech-to-speech services were rejected because their spoken words would bypass the output guard (`001` TUT-P1), and an archived (May 2024) version of the Gemini API's additional terms barred services directed at or likely to be accessed by people under 18 (the current text is to be checked) |
| VOX-D16 | The talk screen has nine phases (idle, connecting, listening, thinking, speaking, offline, blocked, fenced, ended). The microphone is acquired only when the gateway has answered (its first `state`) and is open exactly in the three live phases: never before the child's tap and the gateway's answer, while offline, after a fence or the end, when the microphone is refused, or while the page is in the background (the lesson stops, and the child taps to come back). The indicator shows exactly this. Tap to talk is a hold-to-talk button: `talk_button` down on the press, up on the release, and up again if the pointer is cancelled or lost or the focus goes; it is there in the live phases. A fenced or ended screen is final | The microphone is the child's most sensitive input (constitution I): it opens when the lesson is live and for no longer, and what the screen says about it is what the browser does. The screen is reduced to states that a five-year-old and a grown-up can read from pictures. A fenced tablet that came back would fence the other in turn |
| VOX-D17 | Turn-taking on the tablet. The gateway decides the turns (VOX-D14); the tablet decides what its speaker and microphone do. It streams the microphone continuously while live, so that the gateway can hear a barge-in. The gateway says `listening` both when it has stopped the tutor because the child spoke and when it has finished sending the sentence, and a streaming vendor sends faster than real time, so the tablet may still hold seconds of audio: it tells the two apart by hearing the child itself (loudness and a minimum stretch, `web/src/audio/voice.ts`) and by the button. `listening` or `thinking` with audio queued, and the child's voice heard since the sentence began and within a second of the gateway's word, or the button held, is a barge-in: the queue is stopped on the spot. Otherwise it is the natural end: the sentence is played out, the screen keeps speaking, and the microphone's frames are replaced by silence of the same length until the audio has played out, so that the tutor's own voice cannot reach recognition (VOX-I1 at the tablet's edge); a child who speaks over that tail stops it. The button is immediate and explicit: it stops the audio, tells the gateway, and drops the audio already on its way. The tablet never stops the tutor on its own detection alone while the gateway says the tutor is speaking | Flushing at every `listening` would cut every sentence that a fast vendor sends (Azure streams faster than real time); playing out always would leave the tutor talking after the child interrupts (scenario 2); stopping on the tablet's own detection would let a cough or an echo cut a sentence that the gateway believes is being heard, and the two would disagree; the one signal that is certain, a press, is used at once. The latency of a barge-in by voice is the gateway's (VOX-D14: 300 ms of speech); a faster stop needs a message that the contract does not have (T041) |
| VOX-D22 | **A `RoomConnection` is a second aggregate beside `VoiceConnection`** (supersedes VOX-D11): one per class room, a pure in-memory state machine in `voice/domain/room.py`, driven by an adapter over the conference platform behind the `RoomTransport` port (VOX-D9's pattern); `VoiceConnection` is unchanged for the 1:1 tablet, and VOX-I1 is restated per connection. A class room's connection is fenced by the facilitation runner's epoch | The classroom is the January deployment mode (constitution VII, 1.2.0); a room needs invariants of its own (VOX-I4 to VOX-I6) and the 1:1 evidence must stay as built. Rejected: generalising `VoiceConnection` to N speakers (VOX-I1's proof is about one child and would have to be redone) |
| VOX-D23 | **Attribution is first-class.** Every final utterance of a room carries `Attribution = Known(participant, source, confidence) | Unattributed(reason)`, assigned once at finalization (`source ∈ {Track, Diarization}`; `reason ∈ {LowConfidence, Overlap, UnknownSpeaker, MixedTrackUnbound}`); `Known` only at or above `τ`, which the class freezes at `Opened` and each utterance records; the confidence is the minimum of every component of the evidence. `011` re-tests the threshold itself (FAC-I6), and a contract test pins that the two contexts' `Attribution` has one shape. The threshold's value is configuration set by the benchmark (VOX-Q11) | Misattribution is both a privacy leak and fabricated progress (constitution X, PLT-P2); the rule VOX-D11 stated becomes an aggregate invariant |
| VOX-D24 | **Two attribution paths, no biometrics.** *Own device*: the platform tags each track with the identity of the participant that joined with it (our API mints it), so no diarization; the confidence is capped at `c_track` (a track is a household, not a person) and falls below `τ` when a second voice is detected on it. *Shared microphone*: the `Diarizer` port gives anonymous clusters with confidences; a cluster is bound to a participant only by an anchored observation (a single cluster speaking in the response window of an invitation addressed to that participant, no overlap), the binding is held in memory for the class with its own confidence and dropped at `Closed`; no voiceprint, no speaker enrolment, no template and no vendor-side speaker profile is created or stored (a change is the owner's, with counsel, VOX-Q12) | Voice templates are biometric data and need their own consent; the invitation already tells us who is expected to answer, which is enough to name a cluster without enrolling anyone |
| VOX-D25 | **Floor and yield.** Lumi is one outbound voice per room, paced at about real time with a lead of at most 250 ms (the pacing that T041 asks for the tablet is mandatory in a room); a teacher's onset stops it in the same step (the teacher always wins), as does the runner's `Yield` and, when the plan says Lumi yields to children, an eligible child's speech sustained for 300 ms; the stopped stream is never resumed (the runner decides again) and nothing starts while a teacher speaks. The floor policy itself (who is invited, when) is `011`'s | The audible overrun after a stop is bounded by the lead plus the transport's delay, so the bound is checkable; a yield that resumed would talk over the teacher the moment she paused |
| VOX-D26 | **Echo exclusion in three layers**: Lumi's own track is never subscribed; every stream records an echo window (first chunk to end plus `T_tail`), and a segment overlapping one is delivered only if the `EchoReference` score over exactly that overlap (computed from the PCM we sent) is below `ε`; and a transcript that matches Lumi's recent text above `θ` is dropped; a dropped echo triggers no floor event and no barge-in. The platform's own echo cancellation is assumed to help and is not relied on | A shared microphone returns Lumi's voice; transcribing it as a child is a fabricated utterance and a false barge-in. We know exactly what we sent, which makes the reference score a measurement |
| VOX-D27 | **The `Diarizer` port, the mixed-track path and the group-audio harness as the benchmark.** The shared-microphone path calls the `Diarizer` port (`voice.adapters.group_audio_kr` and the other candidates: the Azure conversation-transcription configuration and the Korean research partner are measured, VOX-Q5) behind an anti-corruption layer with a configuration hash and a typed failure, and a fallback of all-unattributed; the group-audio PoC harness (FR-VOX-10, T092) becomes the benchmark harness of attribution, echo and floor latency, run offline on consented recordings (VOX-Q4) and synthetic classes; a configuration that does not pass its benchmark (`007` EVL-I6, SC-VOX-7 to SC-VOX-9) is not used for a real class. Track-based attribution needs no vendor | The partner choice is empirical (the analysis' section 6); an unavailable diarizer must degrade to "unattributed", never to a guess |
| VOX-D28 | **Room audio retention and the teacher's voice.** VOX-I3 is extended to room audio (every holder's scope, never a teacher's), but the January build wires the null store for rooms: retaining room audio is the owner's decision (VOX-Q14, `011` FAC-Q7); a `Teacher` track is activity only (no recognition, no retention: `011` FAC-D13); the text of an unattributed utterance is not persisted (FAC-I6) and, if a safety flag needs it, goes only to the incident record of `005` | Minimization (constitution I); the processing of a staff member's voice needs an employment notice that is the owner's with counsel (FAC-Q3) |
| VOX-D30 | **Holders, devices and subscriptions come from the roster** (VOX-2026-12-02 b): a roster entry names, for a child at a shared microphone, the `device` (the shared track's name, which the room connection takes from the device's identity); a shared track's holders are the children whose entry names it, an own track's holder is its owner, a teacher's and Lumi's tracks have none. A track is subscribed iff its owner (an own track) or **every** child seated at it (a shared one) is an eligible child, so a track that may carry a non-eligible child's voice is not received at all (FR-VOX-11); a teacher's track is subscribed for activity only; Lumi's never. An invitation and a binding survive only for a child still seated at that live device (VOX-I4 S7). The identity that the platform tags a track with decides its kind: Lumi's identity is Lumi's own track, a teacher in the roster a `Teacher` track, an identity that is a child's `device` a `Shared` track, any other an `Own` track of that identity | A binding for a child who moved to a device of their own would credit a voice that is no longer on that track (found by the trace test); the holders of a mixed segment are the children present, not the child who happens to be named by its attribution (VOX-I3 S3) |
| VOX-D31 | **A teacher's onset beats the echo rule**: it yields Lumi in the same step even inside an echo window, without a reference score (VOX-I5 (a) over VOX-I6 (c), which governs child tracks only). The cost: a teacher's microphone that hears Lumi would make Lumi yield to itself; the platform's echo cancellation on the teacher's own device is assumed, and measured by the echo benchmark (VOX-Q15). A child's speech inside an echo window is announced and yields Lumi only after its running reference score over the elapsed part is below `ε` (the runner asks every 50 ms once the speech has lasted `barge_ms`) | The teacher always wins (FAC-D18); a silence that is wrong is cheap, a Lumi that talks over the teacher is not |
| VOX-D32 | **A missing reference score is an echo**: a segment that overlaps an echo window and has no `EchoReference` score for exactly each overlapping interval is dropped as echo (it is not known to be clean), so a run with no reference signal delivers no echo, and also hears no child who speaks over Lumi and cannot be yielded to by one; the text match against Lumi's recent lines (the last five) applies only to segments that overlap a window (a child may repeat Lumi's words afterwards). The score of an interval is the reference's over exactly that interval; the largest over the overlap decides | VOX-I6 (a): delivered only if below `ε` is a statement about a measurement, and an unmeasured stretch is not below anything; the safe default for a room without a reference is silence |
| VOX-D33 | **The anchored binding in detail** (VOX-I4 S3): an invitation names a participant, a shared track and a half-open response window `[from, until)`; one invitation per track (a new one replaces it); it is anchored when the segment is on that track, starts inside the window, has exactly one cluster that has an id, and no overlap flag; it creates or refreshes the binding `cluster → participant` with confidence `min(diarizer's, c_anchor)` (0.85) and is used once. A cluster that is already bound to another participant is unbound and the segment credits nobody (`MixedTrackUnbound`). A later unanchored segment never changes a binding. **Residual risk, stated**: if a child other than the invited one answers, the answer is credited to the invited child with a confidence of at most 0.85 (the rule cannot know); the frozen benchmark measures it (SC-VOX-8, VOX-Q16), and `tau` above `c_anchor` would make every diarization-attributed utterance unattributed (the strictest setting) | The invitation is the only evidence of who is expected to speak (VOX-D24); no voiceprint, no enrolment |
| VOX-D34 | **The room runner is synchronous and call-driven**: `RoomRunner` (`application/room_runner.py`) is driven by `on_event` (the transport's events), `pump` (the outbound pacer, 20 ms chunks within the lead) and the runner's commands, with every time passed in; it holds the per-track endpointer and voice detector (VOX-D14's values), assembles each segment's evidence through the ports (recognizer, second-voice check, diarizer, echo reference, with the exact PCM it sent logged for the reference), and decides nothing about attribution, floor or echo. The real conference adapter and an asynchronous driver are an adapter's job (T061); the codecs of the runner's channel are `application/room_protocol.py` (total, never quoting) | The invariants are proved on the state machine and tested on the runner over a fake conference with no sockets and no clock (VOX-D9, VOX-D15) |

Technical decisions VOX-D8, VOX-D9, VOX-D15, VOX-D18, VOX-D19, VOX-D20, VOX-D21 and VOX-D29 are in [plan.md](./plan.md).

### Success criteria and measurements

- **SC-VOX-1**: target-word recognition accuracy ≥ 90 % on the bake-off's test set of Korean children's English for the
  chosen vendor (proposed).
- **SC-VOX-5**: confidence calibration: among answers the matcher grades `Confident`, at most 2 % are wrong by educator
  labels, with at most 15 % of correct answers graded `Doubtful` (proposed; sets TUT-Q7).
- **SC-VOX-6**: the group-audio PoC report (capability benchmarks with go or no-go for a classroom roadmap) by the
  fundraising review (`008` OUT-Q6); since VOX-2026-12-02 it is the report of the benchmarks that gate a real class (SC-VOX-7 to SC-VOX-9).
- **SC-VOX-7** (proposed): floor and yield: Lumi's audible output stops within 400 ms at p95, and within 600 ms at worst, of a teacher's
  onset, measured end to end through the room transport; the pacer's lead never exceeds 250 ms.
- **SC-VOX-8** (proposed): attribution, on the frozen benchmark set of the exact configuration: at most 1 % of `Known` utterances
  are credited to a child other than the true speaker (and at most 0.5 % of all utterances); the diarization error rate and the
  speaker-attributed word error rate are reported with a calibration curve of the confidence; the shares of utterances attributed
  by track and by diarization are reported.
- **SC-VOX-9** (proposed): echo: at most 0.5 % of Lumi's output seconds return as a delivered utterance, with and without a reference
  signal, and no echo triggers a yield.
- **SC-VOX-2**: gateway stages within FR-VOX-8 (p50) and their sum ≤ 900 ms at p95 in the pilot.
- **SC-VOX-3**: zero audio segments stored for children without the `audio` scope (audit).
- **SC-VOX-4**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `voice/domain`.

## 4. Open questions and pending owner decisions

- **VOX-Q15** (VOX-2026-12-02 b): a teacher's own microphone that hears Lumi would make Lumi yield to itself, because a teacher's onset beats the echo rule (VOX-D31) · owner, with the educators and the platform's echo cancellation · measured by the echo benchmark on the real conference (T061, T092); blocks nothing in the build. Safe default: the teacher's track yields Lumi unconditionally.
- **VOX-Q16** (VOX-2026-12-02 b): the wrong responder: a child other than the invited one answers an invitation on a shared microphone and is credited to the invited child at a confidence of at most `c_anchor` (VOX-D33) · owner, with `011` (who is invited, how an invitation is worded) · measured by SC-VOX-8 on the frozen set; may lead to a higher `tau`, to a second anchor (a confirmation) or to dropping the diarization path. Safe default: `c_anchor` 0.85 against `tau` 0.8.
- **VOX-Q11**: the numbers of the room: `τ`, `c_track`, the second-voice rule, the pacer's lead, the yield bounds, `T_tail`, `ε`, `θ`;
  set from the benchmark of the exact configuration, with the educators · owner · blocks the ratification of SC-VOX-7 to SC-VOX-9, not
  the build. Safe default: the proposed values of "The room".
- **VOX-Q12**: the diarization route and whether any speaker enrolment or voice profile may ever be used (the default is none: VOX-D24),
  and the candidates (the Azure conversation-transcription configuration, the Korean research partner, VOX-Q5) · owner with counsel ·
  blocks the mixed-track adapter (T062), not the build. Safe default: the mixed-track path degrades to all-unattributed.
- **VOX-Q13**: the conference platform and the per-participant audio it gives (`011` FAC-Q1), and its processor entry under the purpose
  `class-transport` (`004` FAM-D32) · owner · blocks the real conference adapter (T061). Safe default: the build runs on `RoomTransport`
  and a fake room.
- **VOX-Q14**: room audio retention and the teacher's audio (`011` FAC-Q7, FAC-Q3) · owner with counsel · blocks any retention of room
  audio. Safe default: the null store for rooms, nothing of the teacher's voice kept or transcribed (VOX-D28).
- **VOX-Q10**: the object store of the retained audio (`009`, with PLT-Q1's hosting): the provider and region, encryption at rest, the
  30-day expiry of VOX-D6, and deletion by prefix within the week that SC-FAM-2 asks for (VOX-D21: `ObjectDeleter.delete_prefix`) · owner,
  with `009` · blocks audio retention in the pilot (T047), not the build. Safe default, which needs no store: the `audio` scope is off
  unless a guardian grants it (`004`), a connection without it gets the null store, and no store exists to write to until `009`
  builds one.
- **VOX-Q8**: how the talk screen gets its session credential and renews it: the API's start or resume (`001`, `004`) mints it,
  and the tablet must be handed it without a request to another origin (its policy allows none) · owner, with `001` and `004` ·
  blocks the launch of the screen, not its build. Safe default, a setting of the client: the credential arrives once in the
  page's address fragment (`#token=…`, which the browser never sends to a server), is removed from the address at once and
  lives in memory only; there is no renewal, and a tablet that cannot connect within its budget (10 attempts, about a minute)
  asks a grown-up to start the lesson again (T042).
- **VOX-Q9**: where the picture card's pictures are served from: the protocol's `display` names an asset id and no address, and
  `001` TUT-Q3 (picture cards in the MVP) is open · owner, with `003` (teaching assets) · blocks the picture card in the pilot,
  not the build. Safe default, a constant of the client: `/pictures/<asset id>` on the page's own origin (the only origin its
  policy allows); a picture that cannot be loaded leaves an empty frame, and the card never shows a caption (FR-TUT-17) (T043).
- **VOX-Q7**: the endpointing numbers of VOX-D14 (start, barge-in start, end silence), set from the bake-off's recordings of
  four-to-six-year-olds in noisy rooms, with the educators · owner · blocks SC-VOX-2's latency target only, not the build.
- **VOX-Q6**: the route to keyterm biasing and streaming recognition on Azure (T036), since the Python Speech SDK's
  licence is proprietary and Dependency Rule 4 allows only permissive licences: (a) the Fast transcription REST API (plain
  HTTPS, phrase lists; to verify in the bake-off: availability in Korea Central, whether it returns n-best hypotheses,
  latency), recommended first; (b) a Python WebSocket client written against the MIT-licensed JavaScript SDK's source;
  (c) a constitution amendment allowing the SDK (its terms add an arbitration clause and indemnification duties on
  redistribution) · owner · blocks FR-VOX-3's biasing and FR-VOX-8 on Azure.
- **VOX-Q1**: recognition and synthesis vendors, after the bake-off (a vendor processing in Korea preferred at equal
  quality, VOX-D3); Azure AI Speech is the first candidate wired (VOX-D13), the second candidate of each direction is
  open · owner · blocks SC-VOX-1, SC-TUT-3.
- **VOX-Q2**: target tablets and browsers for the pilot (iPad Safari, Android Chrome) · owner · blocks client testing: the talk
  screen is tested in headless Chromium only (T040).
- **VOX-Q3**: the tutor's voice (with `001` TUT-Q5) · owner and educators · blocks the synthesis configuration.
- **VOX-Q4**: consented recordings of Korean children speaking English for the bake-off and T3, and of classroom sessions
  for the group-audio PoC, collected through Ark Academy with guardians' research consent (consent scope, storage in
  Korea outside the repository) · owner with legal advice · blocks VOX-D3 and FR-VOX-10.
- **VOX-Q5**: the Korean research partner: what it actually provides (diarization only, speaker identification,
  single-speaker recognition), its API, latency, processing region and data terms (a data processing agreement before any
  recording is shared) · owner · blocks FR-VOX-10 and the partner's place in the bake-off. The owner named AudAi Inc.
  (㈜오드아이, audai.co) on 2026-11-28: its public products are singing-voice synthesis and voice editing, with no
  published audio API and no published recognition, diarization or classroom capability
  ([research report](../../docs/research/audai-audio-api-review.md)); its fit stays unknown until it answers the report's
  questions in writing.

## 5. History (newest first)

- **2026-12-02 b** · VOX-2026-12-02 b the room built over fakes · the owner's standing instruction · `domain/room.py`, `attribution.py`, `echo.py`; `application/room_ports.py`, `room_protocol.py`, `room_runner.py`; `adapters/room_fake.py`, `room_audio_store.py`, `group_audio_bench.py`. Evidence: VOX-I1 (room), I4, I5, I6 with pt-init, pt-step (states that satisfy J and nothing else, an oracle that recomputes each attribution from the segment's evidence), pt-trace, unit and integration tests; VOX-I3 for room audio; curated mutants `VOX-I1/mu-4`, `VOX-I3/mu-4`, `VOX-I4/mu-1..6`, `VOX-I5/mu-1..5`, `VOX-I6/mu-1..5` all killed; mutmut on `voice/domain` 97.3 % and `voice/application` 94.2 % (the 1:1 evidence is untouched). **Defects found by the evidence**: a binding or invitation outlived its child's seat at the device (S7, added); the runner unsubscribed a shared track under the wrong name (fixed, tested); the segment start `0` was read as absent. **Clarifications** (nothing weakened): VOX-I1 S4 gains `speechQueue ≠ ∅ ⇒ out ≠ ⊥`; `VOX-I4/mu-4` is reworded (a binding from outside the response window); decisions VOX-D30 to VOX-D34; questions VOX-Q15, VOX-Q16; the room protocol gains `invite`, the roster's `device`, and the codecs. Needed from others: `004`'s `ClassAudioGate` (T054b), `011`'s pin of `Attribution` (T063).
- **2026-12-02** · VOX-2026-12-02 the room: `RoomConnection`, attribution, floor and yield, echo exclusion · the owner's instruction of
  2026-12-02 ("draft that analysis and implement ALL autonomously"), recorded in `docs/group-facilitation-analysis.md` (section 11) as the
  approval of `011-facilitation` and of the amendments of its section 4; the Ark Academy side's input of 2026-12-02 (Lumi as a facilitator
  inside live group classes, multi-speaker voice among the hardest problems) · **VOX-D11 is superseded**: its rule that the product stays
  one child per connection and that a classroom mode needs an amendment with invariants of its own, starting with speaker attribution, is
  answered by this amendment (the row stays in "Decisions in force", marked, because other documents cite it; its attribution rule is now
  VOX-I4 and its PoC harness the benchmark of VOX-D27) · this context: `RoomConnection` beside `VoiceConnection`, with VOX-I1 restated per
  connection (clause (b) is replaced for a room by VOX-I5 and VOX-I6) and VOX-I3 extended to room audio (every holder's scope, never a
  teacher's, the null store in the January build); new invariants VOX-I4 (attribution confidence: never credit another child), VOX-I5 (floor
  and yield) and VOX-I6 (echo exclusion) with proofs, CTIs and evidence plans; decisions VOX-D22 to VOX-D29; FR-VOX-10 amended and FR-VOX-13 to
  FR-VOX-20; scenarios 8 (amended) to 13; SC-VOX-7 to SC-VOX-9; questions VOX-Q11 to VOX-Q14; the contract
  [room-protocol.md](./contracts/room-protocol.md); tasks T050 to T062 and T092 amended; relations with `011-facilitation` and `010-vision`.
  The gate stays the owner's: a real class (real children, a real conference, real audio) needs the benchmark (EVL-I6), the experiment
  (OUT-D6) and the owner's word (constitution VII, 1.2.0) · proposed (no code)
- **2026-11-29** · VOX-2026-11-29 `004`'s real gate and types · INTEGRATION 1, the coordinating session's brief (no new owner decision; no
  invariant weakened; `specs/004-family/contracts/gate-port.md`, "Replacing the stand-ins") · the stand-ins `ProcessorEntry`,
  `ProcessorPermit`, `GateToken` and `AudioGate` of `application/ports.py` are replaced by `family.contracts`' own (the names stay
  importable from the ports); voice keeps its typed failures (`ProcessorNotPermitted` and the new `GateUnavailable` are `SpeechError`s,
  which the runner handles like any failure of the vendor); VOX-D20 (a permit for each call, held for the length of that call: the
  token is the gate's, bound to a transaction that holds the child's gate row shared, so a revocation waits for the call and the call
  after it is refused; `PermitSource` replaces the per-connection `permit_for` permit) and the Azure adapters built for one registry
  entry through a `ProcessorGuard` (`EndpointMismatch` when the configuration is not the entry's, the purpose `lesson` asked of the
  token before any request, FAM-P2 S3 to S5); VOX-D21 and FR-VOX-12 (the audio under the child's prefix and its entry in the deletion
  manifest: FAM-D10 lists `006` audio and voice had no manifest); T022b done (VOX-I3 against the real gate in memory and on
  PostgreSQL) and a third curated mutant of VOX-I3 (the object written after the gate's transaction); the cross-context scenarios
  (revocation, re-consent, deletion: `tests/integration/cross`) run the real hub, the real Azure adapters over a recording vendor and the
  real gate; T037 split (the gate token and the guard are T037a, done; the registry entry, the disclosure and the paid tier stay), T047 added;
  VOX-Q10 (the object store of the retained audio, with `009`); `tests/contract/family/test_voice_stand_ins.py`, which pinned the stand-ins, now pins the
  family's types and the audio store on the family gate (rewritten on the coordinating session's word: the file is `004`'s).
  *Defects found by the swap, fixed, each with a test*: (1) a permit that the hub took once for a connection (`permit_for`) cannot be
  the gate's token, which is bound to its transaction and permits nothing once it has ended (FAM-P1 S2): a connection-long permit would
  have refused every call, or held the gate row for the whole lesson (VOX-D20); (2) `ProcessorGuard.call` asks `token.permits(entry,
  purpose)` with two arguments, which the family's one-argument `ProcessorPermit` protocol does not declare (found by `010-vision`,
  still open in `004`'s contract): the fakes of the Azure contract tests became real tokens; (3) the family's refusal
  (`ProcessorNotPermitted`) is an `Exception`, not a `SpeechError`: the adapters translate it, so that a refused call is one more
  failure of the vendor to the runner; (4) `AudioGate.transaction()` waits for the gate row without a limit, so a permit would wait
  for ever for a gate that a guardian's change holds: `GatePermits` gives up after `acquire_timeout_s` (`GateUnavailable`, nothing is
  sent) and the thread that went on waiting lets the row go the moment it gets it; (5) the audio's keys named a session and a
  connection and no child, so a deletion could not have found a child's audio (FR-VOX-12), found by writing the deletion scenario ·
  implemented (the swap, the real-gate evidence and the manifest's entry; the composition root that wires them is T047)
- **2026-11-28** · VOX-2026-11-28 d the talk screen · owner's brief for T035 (the web client that a five-year-old uses on a
  tablet browser, in TypeScript and React) · `web/`: the protocol layer (total decoders and the frame codec, tested against the
  bytes that the Python codecs generate), the reconnecting session with fencing, the audio chain (capture with the browser's echo
  cancellation, an AudioWorklet that resamples to 16 kHz and frames, one output queue), the pure screen reducer, the components
  and the Korean and English catalog; the gateway serves the build with the page's Content-Security-Policy, Permissions-Policy
  and cache headers (`create_app(hub, static_dir)`); an end-to-end test in headless Chromium with a fake microphone; VOX-D16 to
  VOX-D19, VOX-Q8, VOX-Q9; the contract gains the tablet's rules, and the gaps that the build found are closed or listed there
  (voice-protocol.md); the tablet's edge of VOX-I1 is recorded in invariants.md (no invariant changed); T035 done, T040 to T046
  added · implemented (in headless Chromium; real tablets are VOX-Q2)
- **2026-11-28** · VOX-2026-11-28 c a close that can be cancelled · found by a flaky endpoint test (about one run in eight hung
  until its limit) and by the vision build's report · defect in the gateway's close, no invariant weakened: a handler cancelled
  as the tablet goes (a server shutting down; Starlette's test client cancels the handler right after it queues the disconnect)
  interrupted `TabletConnection._finish` after it had set `phase = CLOSED` and before it unregistered the connection and told
  the tutoring service, leaving a closed connection registered and the service never told (it pauses a lesson on that notice, FR-TUT-11) · `_finish` unregisters in a `finally`; the endpoint runs `on_close` shielded from
  cancellation and bounded by `cleanup_timeout_s` (5 s); a test cancels the handler in the same breath as the disconnect
  (`tests/integration/voice/test_fastapi_gateway.py`, red before the fix, 0 failures in 30 separate runs after) · done
- **2026-11-28** · VOX-2026-11-28 b the gateway core without a framework · owner request (2026-11-28): "proceed as much
  as possible autonomously without" the Azure key · VOX-D14 (endpointing defaults for four-to-six-year-olds, provisional,
  VOX-Q7), VOX-D15 (framework-free core; Pipecat, FastAPI and Silero are adapters behind ports); the contract's encoding,
  `opened` and `display` messages and routing rules; keyterms reach the recognizer and `Recognition.biased` says whether the
  vendor applied them; the code: `Endpointer`, the codecs, `GatewayHub` and `TabletConnection`, `EnergyVad`, with an
  end-to-end test on fake vendors, a fake tablet and a loopback tutoring service, and the FastAPI endpoint · implemented (the
  logic and the endpoint; the Pipecat and Silero adapters and the real internal channel are not)
- **2026-11-28** · VOX-2026-11-28 Azure AI Speech wired first · owner requests (2026-11-28): "Wire its audio API to this
  MVP first" (AudAi), then, once the research found no AudAi API, "choose the best free-tier voice API similar to
  ChatGPT's voice communication capability" and "wire Azure Speech" · VOX-D13 and VOX-Q6; the first product code: the package
  skeleton and `pyproject.toml`, `voice.domain` (`Recognition`, `VerifiedSpeech`, `VoiceConnection`, `AudioSegment`),
  `voice.application` (ports, `ConnectionRunner`), `voice.adapters` (`azure_speech`, `audio_store`) with unit, property,
  integration and contract tests, the curated mutants of VOX-I1 to VOX-I3 (all killed) and a live smoke test on
  synthetic speech; invariants.md records the refinements of the build and two clarified mutants (no invariant
  weakened); relations, VOX-Q1 and VOX-Q5 amended; the AudAi research report in `docs/research/` · implemented (the
  aggregate, runner, audio store and adapters; the pipeline, transport and talk screen are not)
- **2026-11-27** · VOX-2026-11-27 c the owner's decision · owner's decision (2026-11-27): "accept your recommendations",
  for speech "prefer a vendor that processes in Korea; the bake-off decides" · VOX-D3 amended, FR-VOX-11, VOX-Q1 ·
  proposed (no code)
- **2026-11-27** · VOX-2026-11-27 b the owner's strategy analysis · owner request (2026-11-27): "improve ALL your SpecKit
  artifacts and analysis accordingly", with "Voice: A Korean research partner provides group audio processing for
  classroom use" and the analysis' question whether it "can actually identify individual speakers in simultaneous
  classroom conversations" · the bake-off moves to Korean children's English (VOX-D3 amended); calibrated n-best
  confidences (VOX-D10); the group-audio partner as a PoC capability only (VOX-D11); two synthesis voices (VOX-D12);
  FR-VOX-9 to FR-VOX-11, SC-VOX-5, SC-VOX-6, VOX-Q4, VOX-Q5; VOX-I1 unchanged · proposed (no code)
- **2026-11-27** · VOX-2026-11-27 context created · owner request (2026-11-27): "Start with voice", "external partner
  adapters" · boundary, model, invariants VOX-I1 to VOX-I3 with their proofs and evidence, decisions VOX-D1 to VOX-D9 ·
  proposed (no code)
