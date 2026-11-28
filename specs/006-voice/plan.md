# Plan: Voice

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-28 (VOX-2026-11-28)

## Decisions in force

Domain decisions VOX-D1 to VOX-D7 and VOX-D10 to VOX-D14 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| VOX-D8 | The gateway is a separate process (Pipecat over a FastAPI WebSocket transport) with an authenticated internal WebSocket per session to the tutoring service | Real-time audio isolated from the API's request handling; speech credentials confined to one process (`001` A6) |
| VOX-D15 | The gateway's logic is framework-free: the endpointer (`domain`), the wire codecs, the connection runner and the gateway hub (`application`) know nothing of Pipecat, FastAPI or Silero; those are adapters behind the ports `Vad`, `TabletTransport` and `TutoringLink` (a Pipecat frame processor, a FastAPI WebSocket endpoint and Silero's analyzer each call or implement one port), and a development detector (energy-based) serves the tests | The invariants are proved and tested on the logic; a framework's version change must not move them, and the whole gateway runs in a test with fake vendors and no sockets |
| VOX-D9 | `VoiceConnection` is a pure state machine in `voice/domain`, driven by Pipecat frame processors in `voice/application` | The invariants are proved and tested on the state machine; Pipecat stays an adapter |

## How the code realises the spec

```text
src/arkacademy/voice/
├── domain/connection.py     # VoiceConnection (the model of invariants.md)
├── domain/endpointer.py     # Endpointer: child-tuned end of speech, barge-in start, tap-to-talk (VOX-D14)
├── domain/recognition.py    # Recognition, Hypothesis: vendor-neutral results with the vendor's confidences (built)
├── domain/speech.py         # SpeakMessage, VerifiedSpeech: the only input a synthesizer accepts (built; TUT-P1)
├── application/ports.py     # Recognizer, Synthesizer, ProcessorPermit, Vad, TabletTransport, TutoringLink, typed failures (built; PLT-D15)
├── application/protocol.py  # total codecs of contracts/voice-protocol.md (tablet and tutoring messages)
├── application/gateway.py   # GatewayHub and TabletConnection: hello, audio, endpointing, routing, retries (VOX-D15)
├── application/pipeline.py  # Pipecat: transport → VAD → ASR (keyterms) → redaction (005 rules) → turn delivery; speak → TTS → transport
├── application/channel.py   # internal channel to 001 (voice-protocol.md)
├── adapters/azure_speech.py # Azure AI Speech: REST short-audio recognition, REST synthesis (built; VOX-D13)
├── adapters/energy_vad.py   # an energy-based detector for development and tests (Silero comes through Pipecat or its own package)
├── adapters/fastapi_gateway.py  # create_app(hub): /voice for tablets, /healthz (built; VOX-D8, VOX-D15)
├── adapters/asr_*.py, tts_*.py   # vendor anti-corruption layers (two each until the bake-off, VOX-Q1), each with its processor entry (FAM-P2)
├── adapters/group_audio_kr.py    # the Korean research partner's group-audio service (PoC harness only, VOX-D11)
└── adapters/audio_store.py  # AudioStore with GateToken (VOX-I3)
web/                         # the talk screen (character states, tap-to-talk, picture card)
```

**Speech bake-off** (before the release gate; Azure's REST short-audio recognition runs without keyterm biasing, a
configuration of its own, until VOX-Q6 is decided): 300 consented utterances of Korean four-to-six-year-olds speaking English,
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

**Language/runtime**: Python 3.12 (Pipecat; httpx for the vendors' REST APIs); TypeScript for the talk screen · **Storage**: none; encrypted object storage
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

- **2026-11-28 b** (VOX-2026-11-28 b), the gateway core: `voice/domain/endpointer.py`, `voice/application/protocol.py`,
  `voice/application/gateway.py`, `voice/adapters/energy_vad.py`, keyterms through the runner and the recognizer port.
  461 tests pass in about 6 s (1 skipped: the live Azure test). The gateway tests run a hub against a fake tablet socket,
  fake vendors and a loopback tutoring service that speaks the JSON contract on its own, with synthetic tone-and-silence
  audio: a whole lesson turn (hello, the wait for the epoch, a greeting, keyterms, the child's answer cut by 1.2 s of
  silence with the pre-roll kept, delivery, acknowledgement, the tutor's reply), a barge-in that needs 300 ms of speech
  while the tutor talks, tap-to-talk in a room the detector cannot hear, retries with one id until acknowledged, fencing
  by a newer connection, a fence that arrives before the new connection's epoch, routing by epoch, protocol errors,
  authentication failures, a silent tutoring service, a socket that has gone. `mutmut run` on `voice/domain` and
  `voice/application`: 1496 of 1521 mutants killed and two timed out (domain 530 of 534, 99.3 %; application 966 of 987,
  97.9 %; the survivors are equivalent mutants: defaults, unused values, a JSON option that changes nothing). Two defects
  were found by the tests and fixed: a `display` message without its field cleared the picture, and a keyterm list was
  kept in a dictionary used as a set. The FastAPI endpoint (`adapters/fastapi_gateway.py`: `/voice` and `/healthz`) is
  tested through Starlette's test client with a real WebSocket protocol in front of the hub (a whole turn, a bad frame, a
  fence, a tablet that never says hello). The hub asks for one tutoring link per session (VOX-D8). New dependencies, all
  permissive and checked by the licence test: fastapi (MIT), uvicorn and websockets (BSD-3-Clause) and what they bring.
  Not yet done: the Pipecat and Silero adapters (T031), the internal channel's real transport (T032), measuring the endpointing numbers on real children's speech (VOX-Q7), and the
  recognition loop pausing the audio loop while a vendor answers (recognition runs inline for now; a worker per
  connection is the next step if the bake-off shows it matters).
- **2026-11-28** (VOX-2026-11-28), the aggregate and its evidence: `voice/domain/connection.py` (`VoiceConnection`, a pure
  state machine returning effects), `voice/domain/audio.py`, `voice/application/runner.py` (`ConnectionRunner`),
  `voice/adapters/audio_store.py`. 258 tests pass in about 6 s (1 skipped: the live Azure test): unit, Hypothesis
  properties (`pt-init`, `pt-step` over states that satisfy J and nothing else, `pt-trace` state machines with ghost
  records of the streams and the ids), integration (the runner with a fake synthesizer that takes 30 ms to stop, a scripted
  microphone, a fake tutoring service that drops acknowledgements and fences a first connection, a fake child gate with
  share and exclusive locks), contract tests of the Azure adapter, and architecture tests (import-linter contracts, a
  stdlib-only domain, vendor clients only in adapters, permissive dependency licences). `tools/run_mutants.py`: the 8
  curated mutants of VOX-I1 to VOX-I3 are all killed by their own invariant's tests. `mutmut run` on `voice/domain` and
  `voice/application`: 545 of 545 mutants killed (385 in the domain, 160 in the application), against the constitution's
  90 % and 80 %; the first run killed 70 % of the domain (error messages unpinned, the closing of a queue, the mode after a
  first answer), and the tests added for those survivors are `tests/unit/voice/test_domain_edges.py` and
  `tests/integration/voice/test_runner_edges.py`. A value object's `repr` never shows a child's words or the tutor's text (a test pins it). `tools/check_invariants.py --code --only VOX` passes. Not yet measured:
  mutmut on `voice/adapters` (no kill score is required of adapters, whose evidence is contract tests and the capability
  benchmark), the barge-in latency against the real pipeline, and the PostgreSQL variant of the VOX-I3 race (T022b).
- **2026-11-28** (VOX-2026-11-28): `pyproject.toml` (Python ≥ 3.12; httpx; pytest and Hypothesis for development);
  `voice.domain.recognition`, `voice.domain.speech`, `voice.application.ports`, `voice.adapters.azure_speech`. Tests: 89
  pass (unit; Hypothesis properties: no published confidence that the vendor did not report, SSML round trip of any
  speakable text, verification accepts exactly the hashed text; contract tests against documented response shapes
  through a mock transport: requests, typed failures, nothing sent without the permit, the key in no error message). The
  live smoke test (`tests/contract/voice/test_azure_speech_live.py`, synthetic speech only) runs with
  `AZURE_SPEECH_LIVE=1`. Checked on 2026-11-28 from the package metadata: the Python Speech SDK
  (azure-cognitiveservices-speech 1.53.1) is classified "License :: Other/Proprietary License" (Microsoft Software
  License Terms), which Dependency Rule 4 excludes (VOX-Q6); the adapters therefore use plain HTTPS. Not yet verified:
  neural voice availability for the two default voices in Korea Central, whether the free tier's concurrency limit
  suffices for the bake-off, and the Fast transcription API's availability and output in Korea Central; the live smoke
  test and the bake-off settle them.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| A second process (the gateway) | Real-time audio and speech credentials isolated | Running audio pipelines inside the API process couples request latency to audio processing |
