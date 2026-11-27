# Plan: Voice

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-27 (VOX-2026-11-27 b)

## Decisions in force

Domain decisions VOX-D1 to VOX-D7 and VOX-D10 to VOX-D12 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| VOX-D8 | The gateway is a separate process (Pipecat over a FastAPI WebSocket transport) with an authenticated internal WebSocket per session to the tutoring service | Real-time audio isolated from the API's request handling; speech credentials confined to one process (`001` A6) |
| VOX-D9 | `VoiceConnection` is a pure state machine in `voice/domain`, driven by Pipecat frame processors in `voice/application` | The invariants are proved and tested on the state machine; Pipecat stays an adapter |

## How the code realises the spec

```text
src/arkacademy/voice/
├── domain/connection.py     # VoiceConnection (the model of invariants.md)
├── application/pipeline.py  # Pipecat: transport → VAD → ASR (keyterms) → redaction (005 rules) → turn delivery; speak → TTS → transport
├── application/channel.py   # internal channel to 001 (voice-protocol.md)
├── adapters/asr_*.py, tts_*.py   # vendor anti-corruption layers (two each until the bake-off, VOX-Q1), each with its processor entry (FAM-P2)
├── adapters/group_audio_kr.py    # the Korean research partner's group-audio service (PoC harness only, VOX-D11)
└── adapters/audio_store.py  # AudioStore with GateToken (VOX-I3)
web/                         # the talk screen (character states, tap-to-talk, picture card)
```

**Speech bake-off** (before the release gate): 300 consented utterances of Korean four-to-six-year-olds speaking English,
including Korean-transfer pronunciations and code-switched answers (VOX-Q4), and a licensed children's corpus; metrics:
target-word accuracy with and without keyterm biasing, word error rate, confidence calibration (reliability curve and the
`Confident`/`Doubtful` trade-off of SC-VOX-5), final-transcript latency p50/p95, synthesis first-audio latency, naturalness
of both voices rated by two educators (one bilingual), processing region, zero-retention and DPA terms, cost per lesson
minute. Each candidate's result is a capability benchmark of `007-evaluation` (EVL-I6). Report in this plan's "As built
and measurements".

**Group-audio PoC** (technical track, December–January): consented classroom recordings at Ark Academy (VOX-Q4) through
the Korean partner's service (VOX-Q5); metrics: diarization error rate, speaker-attributed word error rate on children,
overlap handling, attribution confidence calibration, latency; result: capability benchmarks and a go or no-go note for a
classroom roadmap (SC-VOX-6).

## Technical context

**Language/runtime**: Python 3.12 (Pipecat); TypeScript for the talk screen · **Storage**: none; encrypted object storage
for audio under the `audio` scope · **Testing**: pytest, Hypothesis state machine of `VoiceConnection`, pipeline tests with
fake vendors, mutmut (≥ 90 % on `voice/domain`); golden T3 with synthetic child voices · **Constraints**: latency stages
of FR-VOX-8; no audio or transcript in telemetry

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| VOX-I1 | `connection.py` (`Speak`, `BargeIn`, `TtsDone`) | every mode × stream × queue | `mu-1`…`mu-3` | pipeline with fake synthesizer and scripted VAD | — |
| VOX-I2 | `connection.py` (`Finalize`, `Deliver`, `Fence`) | pending queues, lost acks, fences | `mu-1`…`mu-3` | gateway + tutoring in process, two connections | — |
| VOX-I3 | `audio_store.py` | scope changes between writes | `mu-1`…`mu-2` | revocation racing an audio write | — |

## Constitution check

- [x] Audio kept only with the `audio` scope; edge redaction; only verified utterances spoken (I)
- [x] Context created on the owner's request of 2026-11-27 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] No model decides here; recognition and synthesis are behind ports with timeouts (IV)
- [x] Stable utterance ids and fencing make resume exact (V)
- [x] Golden T3 voice tier (VI)
- [x] Voice only (VII; group audio stays a PoC); no audio or text in telemetry (VIII); WebSocket before WebRTC (IX)
- [x] Confidences are calibrated and carried to `001`, so a doubtful transcript is never recorded as a confident answer; partner capabilities are claimed only from benchmarks (X)

## As built and measurements (newest first)

Nothing is built yet.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| A second process (the gateway) | Real-time audio and speech credentials isolated | Running audio pipelines inside the API process couples request latency to audio processing |
