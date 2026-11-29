# Plan: Voice

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-28 (VOX-2026-11-28 d)

## Decisions in force

Domain decisions VOX-D1 to VOX-D7, VOX-D10 to VOX-D14, VOX-D16 and VOX-D17 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| VOX-D8 | The gateway is a separate process (Pipecat over a FastAPI WebSocket transport) with an authenticated internal WebSocket per session to the tutoring service | Real-time audio isolated from the API's request handling; speech credentials confined to one process (`001` A6) |
| VOX-D15 | The gateway's logic is framework-free: the endpointer (`domain`), the wire codecs, the connection runner and the gateway hub (`application`) know nothing of Pipecat, FastAPI or Silero; those are adapters behind the ports `Vad`, `TabletTransport` and `TutoringLink` (a Pipecat frame processor, a FastAPI WebSocket endpoint and Silero's analyzer each call or implement one port), and a development detector (energy-based) serves the tests | The invariants are proved and tested on the logic; a framework's version change must not move them, and the whole gateway runs in a test with fake vendors and no sockets |
| VOX-D9 | `VoiceConnection` is a pure state machine in `voice/domain`, driven by Pipecat frame processors in `voice/application` | The invariants are proved and tested on the state machine; Pipecat stays an adapter |
| VOX-D18 | The talk screen's connection, credential and serving. One WebSocket, to `/voice` of the origin that served the page (the address is derived from the page's location and from nothing else); `hello` first, and a new UUIDv7 connection id for every connection; a lost connection is retried after half to all of `min(10 s, 500 ms × 2ⁿ⁻¹)`, ten attempts counted since the last open, then a grown-up is asked; `fenced` and `ended` are final; the credential is read once from the address fragment, removed from the address at once and kept in memory only. The page makes no other request, keeps nothing (no storage, cache or cookie) and writes nothing to a console. The gateway serves the build (`create_app(hub, static_dir)`) with `Content-Security-Policy` (`default-src 'none'`; `script-src`, `style-src`, `img-src`, `connect-src` and `worker-src` all `'self'`: no inline script or style, no eval, no other origin), `Permissions-Policy: microphone=(self), camera=()`, `Cache-Control: no-store` for the index (`immutable` for the build's hashed assets), `nosniff` and `no-referrer` | The child's audio must not be sendable anywhere else by a link, a script or a mistake: the policy says so to the browser, the address says so to the code, and tests say so to both (`web/tests/ui/hygiene.test.ts`, `tests/integration/voice/test_static_client.py`, the end-to-end request log). The backoff's numbers and the credential's delivery are settings of the client until VOX-Q8 is answered |
| VOX-D19 | Audio on the tablet. The microphone is requested as audio only, `{ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } }`, a literal in one module (`web/src/audio/microphone.ts`; the camera is never asked for, and the vision gate's tripwire scans `web/`). An AudioWorklet (a file of the page) resamples the context's rate (44 100 or 48 000 Hz on most tablets) to 16 kHz with a Kaiser-windowed sinc filter (speech to 7 kHz passes; nothing above 9 kHz folds back at better than 46 dB, measured) and cuts frames of 20 ms. The tutor's audio is joined (a half sample carried to the next frame), made one Web Audio buffer per chunk and scheduled back to back on the audio clock after a 60 ms lead, in one queue that a flush stops at once and that says when it has played out | The gateway accepts only whole 10 ms frames of 16 kHz PCM16; a tablet's audio context runs at the device's rate; a worklet keeps capture off the page's thread; one scheduled queue is the only way to stop a sentence at once and to know when it has really ended (VOX-D17) |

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
├── adapters/fastapi_gateway.py  # create_app(hub, static_dir): /voice, /healthz and the talk screen's build with its policy (built; VOX-D8, VOX-D15, VOX-D18)
├── adapters/asr_*.py, tts_*.py   # vendor anti-corruption layers (two each until the bake-off, VOX-Q1), each with its processor entry (FAM-P2)
├── adapters/group_audio_kr.py    # the Korean research partner's group-audio service (PoC harness only, VOX-D11)
└── adapters/audio_store.py  # AudioStore with GateToken (VOX-I3)
web/                         # the talk screen (T035): React and TypeScript, built with Vite, tested with Vitest
├── src/protocol/            # the tablet's side of voice-protocol.md: total decoders, hello and talk_button, PCM16 and frame codecs, UUIDv7, the gateway's address
├── src/client/              # GatewaySession: hello, reconnection and backoff, fencing, audio and button sends; the browser's environment
├── src/audio/               # the microphone (the one audio-only request), the capture worklet, the resampler, the voice detector, the player
├── src/screen/              # state.ts (the pure reducer and its guarantees), controller.ts (its effects, the microphone, the view)
├── src/ui/, src/i18n/       # components (the character in SVG, the indicator, the talk button, the picture card), the Korean and English catalog
├── tests/                   # vitest: protocol, client, audio, screen, ui (jsdom), tools
└── tools/check-licences.mjs # Dependency Rule 4 for the npm closure
tests/integration/voice/web_protocol_fixtures.py   # the bytes that both languages are tested against (tests/fixtures/voice/web_protocol.json)
tests/integration/voice/test_static_client.py      # the gateway serves the build with the page's policy
tests/e2e/                   # headless Chromium with a fake microphone against the real gateway: server.py, talk_screen.cjs, test_talk_screen.py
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

**Language/runtime**: Python 3.12 (Pipecat; httpx for the vendors' REST APIs); TypeScript for the talk screen (React 19, Vite 8, Vitest 5, fast-check; exact versions in `web/package-lock.json`) · **Storage**: none; encrypted object storage
for audio under the `audio` scope · **Testing**: pytest, Hypothesis state machine of `VoiceConnection`, pipeline tests with
fake vendors, mutmut (≥ 90 % on `voice/domain`); golden T3 with synthetic child voices; vitest and fast-check for the talk screen, and headless Chromium with a fake microphone for it end to end · **Constraints**: latency stages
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

- **2026-11-28 d** (VOX-2026-11-28 d), the talk screen: `web/` (React 19.3.1, TypeScript 6.0.3, Vite 8.4.0, Vitest 5.1.2, jsdom,
  Testing Library, fast-check 4.11.0: 12 declared dependencies, 89 installed packages, every licence on the list of
  `web/tools/check-licences.mjs`), `voice/adapters/fastapi_gateway.py` (`create_app(hub, static_dir)`: the build and the page's
  policy), the end-to-end test. **Tests**: vitest 387 in 23 files, about 6 s (17 s with the property tests at fifteen times their
  default depth, `FC_NUM_RUNS=3000`): the decoders and encoders against the bytes that the
  Python codecs generate and against arbitrary strings, bytes and JSON (a decoder never throws and never quotes its input);
  the PCM16 and frame codecs (round trips, any cutting of the bytes gives the same frames and samples); the session (29 tests, among
  them a property over random operations of the network and the gateway: one socket at a time, a new connection id for every
  socket, `hello` first, no audio before the gateway has answered, nothing opened after `fenced` or `ended`, the retry budget; and a
  storm of failures that must give up exactly after the tenth); the resampler (passband, 46 dB of rejection, independence of the
  blocks' sizes), the capture chain, the worklet, the player, the microphone request; the reducer (48 tests and a property over
  every sequence of events, checked against a model that does what the effects say: nine guarantees, among them that the
  microphone is open exactly in the live phases, that playing audio implies the speaking phase, that a barge-in flushes in the step
  that changes the phase, that fenced and ended ignore everything, and that a session starts only when none runs; the test asserts
  that every situation it speaks about was reached); the controller (26); the components in jsdom; and the sources' hygiene
  (one WebSocket in one module, no other network call, no storage, no console, no string in a component, one audio-only microphone
  request, no address, no inline script). Python: 16 serving tests (headers, hashed assets, traversal, symbolic links, an
  unknown WebSocket path), 31 fixture tests (the committed fixtures are what the Python codecs build today; the real hub accepts
  exactly the frame sizes the fixtures list), 6 licence tests (the checker refuses invented GPL, nested and scoped packages),
  25 end-to-end tests. **Deliberate mutations**: 7 of the session and 12 of the reducer, every one caught (a check of the tests,
  not part of the repository's mutation gate, which is for the Python domain and application packages). **End to end**:
  headless Chromium 1243 through the Playwright 1.63.0 library that the environment provides (not a dependency of `web/`), a fake
  microphone playing a synthetic loop (a speech-like burst every 2.6 s); the pytest module takes about 16 s (the build 0.4 s, the
  browser half about 13 s); the final scenario passed all 8 runs made of it (3 inside whole-suite runs, 5 alone, 4 of these
  beside a whole-suite run), and the version before its last two steps passed 7 more, 4 of them with two processes burning CPU. It judges: the screen's
  phases in order (idle, connecting, listening, thinking, speaking, listening); the child's audio reaching the gateway in frames it
  accepts (640 bytes, 50 a second, no protocol error); the tutor's audio scheduled whole (600 ms of tone cut into chunks of odd
  sizes, all of it queued, back to back); barge-in by voice (the screen follows the gateway's word within 150 ms and the
  synthesis is cancelled) and by the button (the screen listens within 300 ms of the press, measured at about 20 ms); the tail of
  a sentence that the gateway sent at once (held for about two seconds, the test accepts 0.6 to 4 s, and cut when the child spoke over it); tap to talk; the picture card
  (and an empty frame for a picture that is missing); a dropped connection (offline, then back with a new UUIDv7); a second
  tablet that fences the first (the notice in Korean, no reconnection in 2.5 s, the first's socket closed); reduced motion
  (the mouth's animation is `talk` normally and `none` when the browser asks for less, the pose stays); the page in the background;
  buttons of at least 96 px, and everything inside the window with no scrolling, in both orientations, with and without a picture; and that nothing but synthetic audio left the browser: the fake-device flags, the
  audio-only request with echo cancellation reported on by the browser, every utterance that the recognizer received a window of
  the generated loop (envelope correlation 0.83 to 0.998), every request to the page's own origin, empty storage, no console
  message but the browser's own note on the picture that was missing on purpose, no policy violation. **Found by running it**: a
  locator click waits for a button to hold still, and the start button pulses (the driver taps by position); the scripted tutor
  answered every delivery of a transcript, retries included, until it applied an utterance once as `001` does (TUT-D3; the gateway
  does retry before the acknowledgement arrives, which is VOX-I2 at work); the voice that the child had made before a sentence began
  made the natural end of a fast sentence look like a barge-in and cut it after 60 ms, so the evidence of a barge-in now counts only
  from the start of the sentence (a reducer test); a report written to a pipe was cut at 64 KB (a file now); looking at screenshots of every
  state, the layout was taller than a tablet (the main button was cut off at the bottom, in portrait too), the closed eyes read as boxes,
  the thought dots collided with the ears and a Korean notice broke one syllable onto a line of its own (all fixed, and the end-to-end
  test now measures that everything fits in both orientations, with and without a picture); a deep property run showed that the
  resampler's output can reach twice its input for an input made of the filter's own signs (the sum of the absolute values of its
  weights, measured 1.7 to 2.04), so the test's bound was wrong and the filter was not (speech overshoots by a few percent, and the
  PCM16 conversion clamps). **Measured**: the
  capture chain costs 35 to 58 µs per block of 128 samples at 48 000 and 44 100 Hz, 1.3 to 2 % of the audio thread's budget; the
  build is 245 kB of script (77 kB compressed), 2.4 kB of worklet and 7.5 kB of style. **Not built**: a test on real tablets
  (T040, VOX-Q2: only headless Chromium was available), the credential's source and renewal (T042, VOX-Q8), the picture assets
  (T043, VOX-Q9: the card is built to what the protocol defines, an asset id), the tutor's character (T044: the drawing is a
  placeholder), the pacing of `audio_out` and a tablet-side hint (T041), keeping the screen awake during a lesson (T046), the build gate
  (T045), and the parent portal's screens (`004`). **To know**: the vision tripwire (`tests/unit/vision/test_gate_closed.py`) scans every file of `web/`, a built
  `web/dist` included; React's production code contains the element name `video`, which today's minifier writes as a template literal
  that the scan does not match; another minifier would trip it, so the end-to-end test builds into a temporary directory and the scan
  should skip build output.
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
