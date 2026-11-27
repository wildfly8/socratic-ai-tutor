# Context: Voice

**Spec**: `specs/006-voice` · **Code**: VOX · **Kind**: bounded context (generic) · **Status**: Draft · **Last amended**: 2026-11-27 (VOX-2026-11-27: context created for the January 2027 MVP proposal)

## 1. Boundary

- **Purpose**: The child's voice channel: capture the child's speech on the tablet, decide when the child has finished,
  transcribe it, and speak the tutor's committed utterances; turn-taking and barge-in; audio privacy. Users: the child
  (the talk screen), `001-tutoring` (transcripts in, utterances out), `007-evaluation` (the voice tier T3).
- **In scope**: the talk screen of the web client (microphone with echo cancellation, the character's listening, thinking
  and speaking states, a tap-to-talk fallback, the picture card area); the WebSocket audio transport; the voice gateway
  process (a Pipecat pipeline: voice activity detection with child-tuned endpointing, streaming speech recognition with
  keyterm biasing, the edge redaction of `005`'s rules, streaming speech synthesis, barge-in); the internal channel to
  `001`; the `VoiceConnection` aggregate (in memory); audio retention under the `audio` scope; the speech bake-off;
  anti-corruption layers to the recognition and synthesis vendors.
- **Out of scope**: what the tutor says → `001-tutoring`; safety classification → `005-safety` (the gateway applies only
  its deterministic redaction); consent → `004-family`; latency targets of the whole turn → `001-tutoring` (this context
  owns its stages of the budget).
- **Owns**: code `src/arkacademy/voice/{domain,application,adapters}` (the gateway process) and the talk screen in `web/`;
  data: none, except encrypted audio segments under the `audio` scope (object storage, 30 days); supporting files
  [invariants.md](./invariants.md), [contracts/voice-protocol.md](./contracts/voice-protocol.md), [plan.md](./plan.md),
  [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Connection | One live WebSocket from a tablet to the gateway: a `connectionId`, bound to a session and the session's epoch |
| End of speech | The voice activity detector's decision that the child has finished (silence after speech, tuned for children) |
| Final transcript | The recognizer's final text for one utterance, with its `utteranceId` and confidence |
| Keyterms | The target word, its variants and distractors of the open question, sent to the recognizer as biasing |
| Barge-in | The child speaking while the tutor speaks: synthesis stops and the gateway listens |
| Speak message | A committed utterance from `001` (`SpeakableUtterance`: event id, text, verdict hash) |
| Fenced | A connection whose epoch is no longer the session's; it is closed |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Partnership on the turn protocol: this context supplies final transcripts and connection events, `001` supplies speak messages and fencing | [contracts/voice-protocol.md](./contracts/voice-protocol.md) |
| `004-family` | Customer of the `audio` scope check for every audio write | `family.contracts.ChildGate` |
| `005-safety` | Customer of the deterministic redaction rules | `safety.contracts.Redaction` |
| `007-evaluation` | Upstream: the voice tier T3 drives the gateway with synthetic child voices | [contracts/voice-protocol.md](./contracts/voice-protocol.md) |
| `009-platform` | Customer of deploy, secrets (speech credentials live only here), telemetry | `platform.telemetry` |
| Speech vendors (outside) | Anti-corruption layers for recognition and synthesis | `voice.adapters.asr_*`, `voice.adapters.tts_*` |

## 3. Current model (as of 2026-11-27)

Proposed; nothing is built.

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

### Requirements

- **FR-VOX-1**: WebSocket audio over TLS (16 kHz mono) with browser echo cancellation; WebRTC only if the measured jitter or
  latency misses the budget (VOX-D1).
- **FR-VOX-2**: end-of-speech detection tuned for children (a longer silence threshold than adult defaults, measured in the
  bake-off), with a tap-to-talk fallback (VOX-D2, VOX-D7).
- **FR-VOX-3**: streaming recognition biased with the open question's keyterms (VOX-D4); the final transcript is redacted by
  `005`'s deterministic rules before it leaves the gateway; each final transcript gets one `utteranceId` at finalization.
- **FR-VOX-4**: synthesis only of speak messages that pass the hash check, one stream at a time; further speak messages
  queue (VOX-I1).
- **FR-VOX-5**: barge-in stops synthesis before audio is forwarded to recognition (VOX-D5).
- **FR-VOX-6**: deliveries to `001` are at least once with the connection's epoch until acknowledged; a fenced connection
  delivers nothing more and closes (VOX-I2).
- **FR-VOX-7**: audio segments are written only with the `audio` scope, checked in each write's transaction; encrypted;
  deleted after 30 days (VOX-D6, VOX-I3).
- **FR-VOX-8**: the gateway's stages of `001`'s latency budget: final transcript ≤ 250 ms after end of speech and first
  synthesized audio ≤ 200 ms after a speak message (p50).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `VoiceConnection` | VOX-I1 | One synthesis stream at a time; the tutor's voice never overlaps what is sent to recognition; only verified speak messages are synthesized |
| `VoiceConnection` | VOX-I2 | Each final transcript has one stable `utteranceId`, is delivered with the connection's epoch, and nothing is delivered after fencing |
| `VoiceConnection` | VOX-I3 | Audio is written only under the `audio` scope as it stands at the time of the write |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| VOX-D1 | WebSocket audio for the MVP | Works behind home NATs without TURN servers or a media partner; WebRTC (a managed media server) only if measurements require it (constitution IX) |
| VOX-D2 | Pipecat pipeline with Silero voice activity detection, endpointing tuned for children | Open source, Python, built for cascaded voice agents; children pause mid-sentence, so adult defaults cut them off |
| VOX-D3 | Two recognition and two synthesis vendors in a bake-off: target-word accuracy on consented recordings of four-to-six-year-olds and a licensed children's corpus, latency, zero-retention and DPA terms, cost | Children's speech is the weakest point of recognition (`001` research R5); the choice is measured |
| VOX-D4 | Keyterm or phrase biasing with the open question's target, variants and distractors | Raises target-word accuracy where it matters most |
| VOX-D5 | Barge-in on, with echo cancellation | Children interrupt; a tutor that keeps talking over them is frustrating |
| VOX-D6 | No raw audio kept unless the `audio` scope is granted; then encrypted for 30 days for quality review | Minimization (constitution I) |
| VOX-D7 | Tap-to-talk fallback button | Noisy homes defeat automatic detection |

Technical decisions VOX-D8 to VOX-D9 are in [plan.md](./plan.md).

### Success criteria and measurements

- **SC-VOX-1**: target-word recognition accuracy ≥ 90 % on the bake-off's child test set for the chosen vendor (proposed).
- **SC-VOX-2**: gateway stages within FR-VOX-8 (p50) and their sum ≤ 900 ms at p95 in the pilot.
- **SC-VOX-3**: zero audio segments stored for children without the `audio` scope (audit).
- **SC-VOX-4**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `voice/domain`.

## 4. Open questions and pending owner decisions

- **VOX-Q1**: recognition and synthesis vendors, after the bake-off · owner · blocks SC-VOX-1, SC-TUT-3.
- **VOX-Q2**: target tablets and browsers for the pilot (iPad Safari, Android Chrome) · owner · blocks client testing.
- **VOX-Q3**: the tutor's voice (with `001` TUT-Q5) · owner and educators · blocks the synthesis configuration.
- **VOX-Q4**: consented child recordings for the bake-off and T3 (consent scope, storage outside the repository) · owner
  with legal advice · blocks VOX-D3.

## 5. History (newest first)

- **2026-11-27** · VOX-2026-11-27 context created · owner request (2026-11-27): "Start with voice", "external partner
  adapters" · boundary, model, invariants VOX-I1 to VOX-I3 with their proofs and evidence, decisions VOX-D1 to VOX-D9 ·
  proposed (no code)
