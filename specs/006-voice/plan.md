# Plan: Voice

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-03 (VOX-2026-12-03 b: the redefinition for the Socratic AI Tutor, an "As planned" section for the code wave; before: VOX-2026-12-03, the group program and the Azure adapter removed; VOX-2026-11-29, `004`'s real gate and types)

## Decisions in force

Domain decisions VOX-D1 to VOX-D7, VOX-D10 to VOX-D14, VOX-D16, VOX-D17 and VOX-D22 to VOX-D25 (VOX-D11, VOX-D12 and VOX-D13 are withdrawn, 2026-12-03) are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| VOX-D8 | The gateway is a separate process (Pipecat over a FastAPI WebSocket transport, or the platform's agent worker if the owner chooses one, VOX-Q17) with an authenticated internal WebSocket per session to the tutoring service | Real-time audio isolated from the API's request handling; speech and platform credentials confined to one process (`001` A6) |
| VOX-D15 | The gateway's logic is framework-free: the endpointer (`domain`), the wire codecs, the connection runner and the gateway hub (`application`) know nothing of Pipecat, FastAPI, Silero or an audio platform; those are adapters behind the ports `Vad`, `ClientTransport` (`TabletTransport` in code until the `tablet` rename, VOX-D22) and `TutoringLink` (a Pipecat frame processor, a FastAPI WebSocket endpoint, a platform room and Silero's analyzer each call or implement one port), and a development detector (energy-based) serves the tests | The invariants are proved and tested on the logic; a framework's or a platform's version change must not move them, and the whole gateway runs in a test with fake providers and no sockets |
| VOX-D9 | `VoiceConnection` is a pure state machine in `voice/domain`, driven by frame processors in `voice/application` | The invariants are proved and tested on the state machine; the pipeline framework stays an adapter |
| VOX-D18 | The talk screen's connection, credential and serving. One WebSocket, to `/voice` of the origin that served the page (the address is derived from the page's location and from nothing else), or, once a platform adapter exists and only then, that platform's origin as the one addition (VOX-D22); `hello` first, and a new UUIDv7 connection id for every connection; a lost connection is retried after half to all of `min(10 s, 500 ms × 2ⁿ⁻¹)`, ten attempts counted since the last open, then the learner is asked; `fenced` and `ended` are final; the credential is read once from the address fragment, removed from the address at once and kept in memory only. The page makes no other request, keeps nothing (no storage, cache or cookie) and writes nothing to a console. The gateway serves the build (`create_app(hub, static_dir)`) with `Content-Security-Policy` (`default-src 'none'`; `script-src`, `style-src`, `img-src`, `connect-src` and `worker-src` all `'self'`: no inline script or style, no eval, no other origin), `Permissions-Policy: microphone=(self), camera=()`, `Cache-Control: no-store` for the index (`immutable` for the build's hashed assets), `nosniff` and `no-referrer` | The learner's audio and words must not be sendable anywhere else by a link, a script or a mistake: the policy says so to the browser, the address says so to the code, and tests say so to both (`web/tests/ui/hygiene.test.ts`, `tests/integration/voice/test_static_client.py`, the end-to-end request log). The backoff's numbers and the credential's delivery are settings of the client until VOX-Q8 is answered |
| VOX-D19 | Audio in the browser. The microphone is requested as audio only, `{ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } }`, a literal in one module (`web/src/audio/microphone.ts`; the camera is never asked for, and the vision gate's tripwire scans `web/`). An AudioWorklet (a file of the page) resamples the context's rate (44 100 or 48 000 Hz on most devices) to 16 kHz with a Kaiser-windowed sinc filter (speech to 7 kHz passes; nothing above 9 kHz folds back at better than 46 dB, measured) and cuts frames of 20 ms. The tutor's audio is joined (a half sample carried to the next frame), made one Web Audio buffer per chunk and scheduled back to back on the audio clock after a 60 ms lead, in one queue that a flush stops at once and that says when it has played out. A platform adapter replaces the transport module and the capture and playback path with the platform's client SDK and leaves the reducer and its guarantees as they are (VOX-D22) | The gateway accepts only whole 10 ms frames of 16 kHz PCM16; an audio context runs at the device's rate; a worklet keeps capture off the page's thread; one scheduled queue is the only way to stop a sentence at once and to know when it has really ended (VOX-D17) |
| VOX-D20 | A call to a speech provider or to the platform takes its permit from the gate, for the length of that call. The runner asks a `PermitSource` (`permit()`, an async context manager) around each recognition and around each synthesis stream and passes the token to the adapter; `GatePermits` (`adapters/family_gate.py`) gives the gate's own `GateToken` of `AudioGate.transaction()` for the block: the transaction stays open, holding the learner's gate row shared, until the block ends, in a thread of its own so that the event loop never waits for a lock and a block that is cancelled (the tutor is stopped in the middle of a sentence) lets the row go. It gives up after `acquire_timeout_s` (5 s; `GateUnavailable`, nothing is sent), a permit that is never given back is let go after `max_hold_s` (15 s), and the end of a block waits at most `release_wait_s` (1 s) for the gate's transaction to end (the barge-in stops the tutor through this block, while the connection's lock is held: a database that is slow to commit must not hold the learner's voice on). A refusal (`ProcessorNotPermitted`) and a gate that cannot be read (`GateUnavailable`) are `SpeechError`s: the runner counts a failed recognition or synthesis and sends nothing. An adapter is built for one registry entry through a `ProcessorGuard` (the configured host and region must be the entry's: `EndpointMismatch`) and asks the token for the purpose `lesson` before any request is made (FAM-P2 S3 to S5); the Azure adapter that did so was removed on 2026-12-03 (VOX-D13 withdrawn), and the rule binds every adapter of the providers and the platform that VOX-Q17 chooses | A `GateToken` is bound to the transaction that read it and permits nothing once it has ended (FAM-P1 S2), so a permit that was one object for a connection cannot be the gate's token; holding the share lock from one call to the next, or for a connection, would keep every `FOR UPDATE` writer of the gate (the session's close, an unsafe response) waiting for a browser; a check followed by a request outside the transaction leaves a call in flight after the revocation (the reasoning of `010-vision` VIS-D11). The hold is the call's: a recognition is bounded by the provider's timeouts and a stream by `max_hold_s`, so a revocation waits for the calls in flight and for no longer |
| VOX-D21 | A learner's retained audio lies under the learner's own prefix of the object store (`learners/<learner id>/audio/<session>/<connection>/<n>`, `LearnerObjectStore`; formerly `children/<child id>/…` and `ChildObjectStore`, renamed 2026-12-06; the id obeys the rule of every id, which has no `/`, so no prefix begins another), and the audio's entry in `004`'s deletion manifest (`AudioPurgeTarget`, the schema `audio`, FAM-D10) removes that prefix: idempotent (`delete_prefix` says how many objects it removed, zero the second time) and refused unless the learner's gate says `Deleted`, as `002`'s purge target is (a purge on the word of a message alone would destroy a learner's audio; a revocation purges nothing). `AudioStore` and VOX-I3 are unchanged | FAM-D10 lists `006` audio in the manifest and SC-FAM-2 asks for every schema within seven days; the keys named a session and a connection and no learner, and voice cannot find a learner's sessions (they are `001`'s). The 30-day expiry of VOX-D6 is not the week. The object store itself, with its `delete_prefix`, is `009`'s and does not exist yet (`ObjectDeleter` is the port) |

## How the code realises the spec

```text
src/socratic_ai_tutor/voice/
├── domain/connection.py     # VoiceConnection (the model of invariants.md; gains Type and Control, T104)
├── domain/endpointer.py     # Endpointer: end of speech for adult speech and thinking pauses, barge-in start, hold-to-talk (VOX-D14, VOX-D23)
├── domain/recognition.py    # Recognition, Hypothesis: provider-neutral results with the provider's confidences (built)
├── domain/speech.py         # SpeakMessage, VerifiedSpeech: the only input a synthesizer accepts (built; TUT-P1)
├── application/ports.py     # Recognizer, Synthesizer, PermitSource, Vad, ClientTransport (TabletTransport), TutoringLink, ObjectStore, ObjectDeleter, typed failures; the processor and gate types are family.contracts' (built; PLT-D15, VOX-D20)
├── application/protocol.py  # total codecs of contracts/voice-protocol.md (client and tutoring messages; gains text, stop, caption and modality, T103)
├── application/gateway.py   # GatewayHub and the client connection: hello, audio, endpointing, routing, retries (VOX-D15)
├── application/pipeline.py  # the pipeline framework (Pipecat or the platform's agent framework, VOX-Q17): transport → VAD → ASR (keyterms) → redaction (005 rules) → contribution delivery; speak → TTS → transport
├── application/channel.py   # internal channel to 001 (voice-protocol.md)
├── adapters/family_gate.py  # GatePermits: the PermitSource over family.contracts.AudioGate, a permit for each call (built; VOX-D20)
├── adapters/energy_vad.py   # an energy-based detector for development and tests (Silero comes through Pipecat or its own package)
├── adapters/fastapi_gateway.py  # create_app(hub, static_dir): /voice, /healthz and the talk screen's build with its policy (built; VOX-D8, VOX-D15, VOX-D18)
├── adapters/asr_*.py, tts_*.py   # provider anti-corruption layers (two each until the bake-off, VOX-Q1), each with its processor entry (FAM-P2); none built
├── adapters/transport_platform.py # RoomBridge over a PlatformRoom port: the rules of a room transport (built, T107a)
├── adapters/transport_livekit.py  # LiveKitRoom: PlatformRoom over the LiveKit rtc SDK (built, T107b, the gateway's side); the WebSocket baseline is fastapi_gateway.py
├── adapters/livekit_tokens.py     # the learner's audio-only, short-lived token and the session's room, after the gate (built, T112)
├── adapters/asr_faster_whisper.py # Recognizer over faster-whisper, hotwords, a permit for each call (built, T111, T033, T036)
├── adapters/tts_kokoro.py         # Synthesizer over Kokoro-82M, streaming, 24 to 16 kHz, a permit for each chunk (built, T111, T033)
├── adapters/vad_silero.py         # Vad over the Silero ONNX model, one stream for each connection (built, T031)
├── adapters/model_pin.py          # ModelPin: a model is read from a pinned local directory by digest and never downloaded (built, T111)
├── adapters/speech_processors.py  # the self-hosted registry entries (ROWS, data only) and the permit check every adapter makes (built, T037 in part)
└── adapters/audio_store.py  # AudioStore with the gate's token (VOX-I3); LearnerObjectStore and AudioPurgeTarget, the audio's deletion manifest (built; VOX-D21)
web/                         # the talk screen: React and TypeScript, built with Vite, tested with Vitest
├── src/protocol/            # the client's side of voice-protocol.md: total decoders, hello, talk_button, text and stop, PCM16 and frame codecs, UUIDv7, the gateway's address
├── src/client/              # GatewaySession: hello, reconnection and backoff, fencing, audio, typed and button sends; the browser's environment
├── src/audio/               # the microphone (the one audio-only request), the capture worklet, the resampler, the voice detector, the player
├── src/screen/              # state.ts (the pure reducer and its guarantees), controller.ts (its effects, the microphone, the view)
├── src/ui/, src/i18n/       # components (state indicator, microphone indicator, hold-to-talk, transcript, typed input, Stop) and the English catalog; the character and the picture card of the earlier design are removed (T105)
├── tests/                   # vitest: protocol, client, audio, screen, ui (jsdom), tools
└── tools/check-licences.mjs # Dependency Rule 4 for the npm closure
tests/integration/voice/web_protocol_fixtures.py   # the bytes that both languages are tested against (tests/fixtures/voice/web_protocol.json)
tests/integration/voice/test_static_client.py      # the gateway serves the build with the page's policy
tests/e2e/                   # headless Chromium with a fake microphone against the real gateway: server.py, talk_screen.cjs, test_talk_screen.py
```

**Speech bake-off** (before the release gate; the platform and the providers are VOX-Q17, compared in
[docs/voice-platform-comparison.md](../../docs/voice-platform-comparison.md)): English utterances of adult and teenage speakers (synthetic voices, or
volunteers who consented, VOX-Q4) answering questions of the inquiries, with thinking pauses, interruptions and background noise, and a licensed corpus; the candidates include open-source
models and hosted providers; metrics: word error rate and accuracy on the inquiries' rubric terms, confidence calibration (reliability curve and the
`Confident`/`Doubtful` trade-off of SC-VOX-5), final-transcript latency p50/p95, synthesis first-audio latency, naturalness of the voice rated by two reviewers, processing
region, zero-retention and data-processing terms, cost per session minute. Each candidate's result is a capability benchmark of `007-evaluation` (EVL-I6). Report in this plan's "As built
and measurements".

## Technical context

**Language/runtime**: Python 3.12 (Pipecat or the platform's agent framework, VOX-Q17; httpx for HTTP adapters); TypeScript for the talk screen (React 19, Vite 8, Vitest 5, fast-check; exact versions in `web/package-lock.json`) · **Storage**: none; encrypted object storage
for audio under the `audio` scope · **Testing**: pytest, Hypothesis state machine of `VoiceConnection`, pipeline tests with
fake providers, mutmut (≥ 90 % on `voice/domain`); golden T3 with synthetic adult voices; vitest and fast-check for the talk screen, and headless Chromium with a fake microphone for it end to end · **Constraints**: latency stages
of FR-VOX-8; no audio or transcript in telemetry

### Dependencies of the speech adapters (the optional group `voice-speech`, 2026-12-06)

The group is outside `[project] dependencies`: Dependency Rule 4's walk (`platform/domain/licences.py`) reads that closure and skips `extra ==` requirements, so
the gate is not weakened and not changed, and `uv lock --check` passes. The adapters import the engines inside functions, and `.importlinter` lets exactly one
module import each (four contracts, each shown BROKEN on a planted import in `tests/architecture/test_speech_import_contracts.py`). Licences below are read from
the **installed packages' metadata** (a scratch environment with the group installed), not from memory; "weights" are not packages and are not covered.

| Package (pinned) | Metadata licence | Where used | Status |
|---|---|---|---|
| faster-whisper 1.2.1 | MIT | recognition | accepted |
| ctranslate2 4.9.2 | MIT | the engine under faster-whisper | accepted |
| onnxruntime 1.32.0 | MIT | Silero VAD | accepted |
| numpy 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | PCM to float | accepted |
| livekit 1.3.0, livekit-api 2.0.1, livekit-protocol 2.0.1 | Apache-2.0 | the room wrapper and the tokens | accepted |
| silero-vad 6.3 (not installed; its model file is read) | MIT (classifier) | the model `silero_vad.onnx`, SHA-256 `f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31` | the file is pinned by the deployment, not by this repository |
| kokoro 0.9.4, misaki 0.9.4 | Apache-2.0 (the full text is in the metadata; it contains "commercial", which Dependency Rule 4's pattern would refuse in the core) | synthesis | accepted in the group |
| spacy 3.8.18, triton 3.9.0 | MIT | G2P, PyTorch | accepted in the group |
| torch 2.15.0 | Apache-2.0 AND BSD-3-Clause AND MIT and others | Kokoro's model | accepted in the group; the default Linux wheel pulls the CUDA libraries below: use the CPU-only wheel on a server |
| **phonemizer-fork 3.3.2** | **GPL-3.0-or-later** | Kokoro's English G2P | **OWNER DECISION PENDING** |
| **espeakng-loader 0.2.4** | **no licence in the metadata**; it bundles the espeak-ng library, GPL-3.0 upstream | Kokoro's English G2P | **OWNER DECISION PENDING** |
| **num2words 0.5.14** | LGPL | misaki's English | **OWNER DECISION PENDING** (the decision of 2026-12-03 covered LGPL for `psycopg` only) |
| nvidia-* (CUDA wheels of torch) | LicenseRef-NVIDIA-Proprietary | only if the CUDA wheel is installed | avoided by the CPU-only wheel |
| Whisper weights (`small.en`, `distil-small.en`) | **not verified**: no weights could be fetched here | recognition | confirm at the source before the first deployment (T110) |

Of the 131 distributions in the group's closure, 21 are not permitted by the rule as written; none of them is in the core. If the owner accepts the GPL-3.0
phonemizer for a service that is not distributed, the way the LGPL `psycopg` family was accepted, the group needs named exceptions of the gate (PLT-D38); if not,
the English G2P of Kokoro is replaced (a different phonemizer, or another voice).

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| VOX-I1 | `connection.py` (`Speak`, `BargeIn`, `TtsDone`, and `Type` and `Control` while speaking) | every mode × stream × queue, with typed messages and controls | `mu-1`…`mu-3` (unchanged in meaning) | pipeline with fake synthesizer and scripted VAD; a typed message and Stop while the tutor speaks; the platform adapter repeats it (T107) | — |
| VOX-I2 | `connection.py` (`Finalize`, `Deliver`, `Fence`) | pending queues of every modality, lost acks, fences | `mu-1`…`mu-3` (unchanged in meaning) | gateway + tutoring in process, two connections | — |
| VOX-I3 | `audio_store.py` | scope changes between writes | `mu-1`…`mu-3` (unchanged in meaning) | revocation racing an audio write: a fake gate, `004`'s real gate in memory and on PostgreSQL (T022b), and through the voice gateway (`tests/integration/cross`) | — |

## Constitution check

- [x] Audio kept only with the learner's `audio` scope; edge redaction of spoken and typed text; only verified utterances spoken (I)
- [x] Context created on the owner's request of 2026-11-27, amended on the owner's scope change of 2026-12-03 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] No model decides here; recognition, synthesis and the transport are behind ports with timeouts (IV)
- [x] Stable contribution ids and fencing make resume exact (V)
- [x] Golden T3 voice tier, with thinking pauses and interruptions (VI)
- [x] Voice first, with text as the fallback, one learner per connection (VII); no audio or text in telemetry (VIII); the WebSocket baseline before a platform (IX)
- [x] Confidences are calibrated and carried to `001`, so a doubtful transcript is never recorded as a confident articulation; provider and platform capabilities are claimed only from benchmarks (X)

## As planned (2026-12-03): the redefinition for the Socratic AI Tutor

*What the code wave changes, in order. Each step is spec first and test first, and each is its own change; the evidence of VOX-I1 to VOX-I3 is re-run at the steps that touch the aggregate. Nothing here is built; the tasks are T101 to T109 in [tasks.md](./tasks.md).*

1. **The mechanical rename** (a later change, not this context's): `child_*` and `ChildGate` to the learner names (done 2026-12-06), `tablet` to `client` (`TabletTransport`, `TabletConnection`; not done), the object prefix `children/<child id>/audio/…` to `learners/<learner id>/audio/…` (done 2026-12-06). The patches of the nine curated mutants are re-checked afterwards (T109).
2. **Remove the earlier design from the code and the client** (T101): the Korean-transfer and distractor keyterms (the `keyterms` message carries the open question's concept names and rubric terms), `languages_detected`, the second synthesis voice, the Korean strings (one English catalog), the five-year-old comments and tests.
3. **The endpointer for adult speech and thinking pauses** (T102): the silence window `end_silence_ms` as configuration with the provisional default of 2000 ms and bounds of 800 to 6000 ms, the start thresholds, the 60-second cap, hold-to-talk; property tests that a silence shorter than the window never ends an utterance, that a longer one ends it exactly once, and that a change of window applies from the next utterance; the gateway's configuration. The owner's numbers wait for VOX-Q18.
4. **The protocol** (T103): `text`, `stop`, `caption` and `modality` added, `display` removed, `languages_detected` removed, in the codecs of both languages and the shared fixtures ([contracts/voice-protocol.md](./contracts/voice-protocol.md)).
5. **The aggregate and its evidence** (T104): `Type` and `Control` in `VoiceConnection` (barge-in, then finalize), the generators and oracles of `pt-step` extended, the unit tests, the three curated mutants of VOX-I1 and of VOX-I2 re-checked.
6. **The talk screen for adults** (T105): the calm layout in English, no `Character.tsx` and no `PictureCard.tsx`, text labels, the transcript option, typed input, the Stop control, the silence-window selector when the account holds the choice (VOX-Q18), keyboard and screen-reader operation, reduced motion; the reducer's guarantees restated for the new inputs; vitest, jsdom and the end-to-end test in Chromium.
7. **The transport as a port** (T106): `TabletTransport` becomes `ClientTransport`, the WebSocket endpoint is its first adapter, and a contract test that every adapter passes states A4 (one learner, the token's session, hello first, fencing).
8. **The platform adapter** (T107, blocked on VOX-Q17): the agent worker around the existing gateway core, one room per session with the learner and the tutor only, the product's backend issues the audio-only short-lived token after the learner's gate says yes, the platform's own recording, egress and observability off and its turn detection advice only, the platform's client SDK in `web/` behind the same reducer, the page's policy gaining exactly that origin, `010`'s tripwire re-run, and T3 through it.
9. **The speech adapters and the bake-off** (T033, T036, T090, blocked on VOX-Q17 and VOX-Q4): recognition and synthesis in English, each a processor of the registry under a permit for each call.
10. **The voice tier's gateway side** (T108): a loopback client that plays a synthetic adult voice through the gateway with scripted pauses, interruptions and noise, and the measurements of FR-VOX-8, SC-VOX-7 and SC-VOX-8 (the rig and the voices are `007`'s T3).
11. **The gate** (T109): mutation testing on `voice/domain` and `voice/application`, the nine curated mutants, `python3 tools/check_invariants.py --code --only VOX`, and the gate's records of `ruff` and `mypy` (T096).

## As built and measurements (newest first)

- **2026-12-06** (VOX-2026-12-06 the speech adapters, T031, T033, T036, T110, T111 and the gateway's side of T107b and T112; T037 in part). Built, in `voice/adapters/`:
  `model_pin.py` (a model directory and the SHA-256 of each file read from it, taken from configuration; `verify()` fails closed, with a typed `ModelPinError`, on a
  missing directory, a missing file, a changed file, a path that leaves the directory), `speech_processors.py` (three registry entries of kind self-hosted, as data:
  `ProcessorEntry` has no kind field and adding one would change every hash, so the kind is the `region` text and the operator is the legal entity; `ROWS` with scope
  `core`; `authorize` asks the permit for the purpose `lesson` through a `ProcessorGuard` built for one entry), `asr_faster_whisper.py`, `tts_kokoro.py`,
  `vad_silero.py`, `livekit_tokens.py`, `transport_livekit.py`; `PlatformRoom` gained `interrupt_audio`, and `RoomBridge` gained `admitted` and `drop_foreign`.
  Decisions: (1) **no download at run time**: the engines are loaded from the pin with `local_files_only=True`; two hidden downloads were found and closed:
  faster-whisper fetches a tokenizer when `tokenizer.json` is not in the model directory (the pin must name it), and Kokoro's G2P runs `spacy.cli.download`
  when `en_core_web_sm` is missing (the adapter refuses to start unless it is installed; that model is not on PyPI, so the deployment supplies it).
  (2) **A permit for each call**, and for each chunk of speech. (3) Recognition: silence (peak of 16 or less) is not sent to the model, noise-like segments
  are dropped and counted, the confidence is the exponential of the token-weighted mean log-probability, and there is **one hypothesis**: no n-best (VOX-D10) is
  claimed. (4) Synthesis: sentence by sentence, a 3:2 polyphase resampler (24 to 16 kHz, pure Python), chunks of at most 100 ms that are whole 10 ms frames.
  (5) Silero: the `silero_vad.onnx` of the silero-vad package (inputs `input`, `state`, `sr`), not the file that faster-whisper bundles (another export);
  32 ms windows, hysteresis of 0.15, a lag of at most one window. (6) LiveKit: the gateway joins with its own token and subscribes to nothing by itself; a learner
  is read from the token's signed metadata (role, room, session, life), which the room repeats; one track for each learner and track permissions that let a
  learner subscribe to its own; data is waited for and given `remove_grace_s` before a removal; a token is audio only, short-lived, with every power written as off;
  the room is made with no egress and no agents and a cap on participants. **Not run against a real LiveKit server** and **no real Whisper or Kokoro model was run**
  (the weights' host is not reachable from the build environment); the real Silero ONNX file was run through the adapter on silence and on a tone, and a real
  `livekit-api` token was signed and its claims read. The fake SDK is compared with the installed SDK's signatures in `tests/unit/voice/test_livekit_surface.py`
  (it runs only where the group is installed). Evidence: 1254 voice tests collected (unit 736, property 86, contract 128, integration 304) plus 25 architecture tests of
  the four speech import contracts; the three transport adapters pass the same contract tests and VOX-I1 and VOX-I2 through each. Not measured: latency (FR-VOX-8) on any
  engine (T113). **One test of `010`'s tripwire fails**: `tests/unit/vision/test_gate_closed.py::test_the_voice_context_has_no_way_to_a_camera_a_screen_or_an_automatic_subscription` scans
  the voice context for the text `auto_subscribe`, which `transport_livekit.py` has once, as `RoomOptions(auto_subscribe=False)` (the SDK's own keyword: without it the SDK
  subscribes to every published track, a stranger's camera included). The scan is blunt and the gate is the owner's, so the test was not edited; the owner's choice is to let
  the tripwire allow that one literal with the value `False`, or to say how else the room is joined. Open: the hub does not yet call `interrupt_audio` (`ClientTransport` has no barge-in method; the change is in `application/`); the web client's
  LiveKit SDK and the page's policy for the platform's origin; the LiveKit server's own configuration (`auto_create` off, recording and egress off), in `infra/`.

- **2026-12-05** (VOX-2026-12-03 c), the code wave, T101 to T109 (T107 split: T107a built, T107b waits on VOX-Q17). Measured on the code of today: 927 voice tests (unit 509, property 86, contract 48, integration 284; 926 passed, 1 skipped (a live test without a key)), plus the talk screen's vitest and Chromium tests of the earlier segments and `tests/unit/vision/test_gate_closed.py` (28 passed, the T065 tripwire after the redesigned screen). `mutmut` on `voice/domain` and `voice/application`: domain 709 of 713 detected, 99.4 % (threshold 90); application 1071 of 1116, 96.0 % (threshold 80); the 49 survivors are equivalent or cosmetic mutants of identifier checks, log text and endpointer reset values. The nine curated mutants are killed by `tools/run_mutants.py` (VOX-I1/mu-1 and mu-3 and VOX-I2/mu-2 re-made against the new `speak` and `deliver`); VOX-I3's three were killed with the evidence of the voice directories only, because `tests/integration/cross/rig.py` does not import at the moment (it imports `LessonFact` from `progress.domain.evidence`, which `002` removed), so the official run of VOX-I3 stops at its baseline until the cross rig is fixed. Lint: voice source and the voice test directories are ruff- and mypy-clean and joined `strict` in `pyproject.toml`. The loopback client (T108, `tests/integration/voice/loopback.py`) measures SC-VOX-7, SC-VOX-8 and FR-VOX-8 in the learner's audio clock; the platform adapter (T107a) is behind `ClientTransport` and its contract test, with no vendor SDK, dependency or key. A mutation run copies only `src`, `tests` and `pyproject.toml`, so the scan of `web/` and `specs/` in `test_english_only.py` skips its sanity check there.
- **2026-12-03** (VOX-2026-12-03 b), the redefinition: specification only. No code, test or measurement changed. The figures below were measured on the code of the earlier design (the endpointer with the defaults for four-to-six-year-olds, the character screen, the Azure adapters until their removal); the mutation figures cover the aggregate, the runner and the gateway, whose meaning does not change, and are to be taken again after steps 2 to 7 of "As planned" (T109).
- **2026-12-03** (VOX-2026-12-03), removal: the room and group-audio program of 2026-12-02 and the Azure adapter are deleted on the owner's
  decisions of 2026-12-03 (one-on-one only; "instead of previous Azure voice API"; the partner removed). Deleted: `domain/room.py`,
  `domain/attribution.py`, `domain/echo.py`, `RoomAudioSegment` and `RoomAudioSink`, `application/room_{ports,protocol,runner}.py`,
  `adapters/room_fake.py`, `adapters/room_audio_store.py`, `adapters/group_audio_bench.py`, `adapters/azure_speech.py`, `tests/fakes_room.py`, the room
  tests (unit, property, integration), the group-audio fixtures, the Azure contract and live tests and fixtures, `contracts/room-protocol.md`, the
  mutants of the three room invariants (I4 to I6) and the group mutants of VOX-I1 and VOX-I3. What remains is the single-learner gateway, the ports and fakes, the
  endpointer, the audio store and the talk screen; the tests of those pass (see tasks.md). The recorded mutation figures below were measured before
  the removal and cover the code that remains.
- **2026-11-29** (VOX-2026-11-29), `004`'s real gate and types (INTEGRATION 1, T037a, T022b, T048): `application/ports.py` has no stand-in
  left (`ProcessorEntry`, `ProcessorPermit`, `GateToken` and `AudioGate` are `family.contracts`' own and stay importable from it; new: `PermitSource`,
  `GateUnavailable`, `ObjectDeleter`); `adapters/family_gate.py` (new: `GatePermits`, the permit source over `AudioGate.transaction()`: a thread holds
  the gate's transaction, and so the learner's gate row shared, for the length of one call; it gives up after 5 s of waiting for the row, lets a
  permit that is never given back go after 15 s, and the end of a block waits at most 1 s for the transaction to end); `adapters/azure_speech.py` (since removed, 2026-12-03: `AzureRecognizer` and `AzureSynthesizer` were built for one registry
  entry through a `ProcessorGuard` and asked the token for the purpose `lesson` before any request; a refusal is voice's own `ProcessorNotPermitted`
  with the family's as its cause); `adapters/audio_store.py` (`LearnerObjectStore`, `AudioPurgeTarget`, `PurgeRefused`: the audio's entry in
  the deletion manifest); `application/runner.py` and `gateway.py` (a permit for each recognition and each synthesis stream). **571 tests** in
  `tests/{unit,property,integration,contract}/voice` (305, 57, 166 and 43; 504 before), 20 in `tests/integration/cross` (the voice gateway
  joined the revocation, re-consent, scope and deletion scenarios, and a vendor that moves) and the 25 end-to-end tests, which stay green on the
  same server and rig with a permit source in place of a permit; the tests that meet the real gate run in memory and on a throwaway PostgreSQL 16
  (skipped where it is not installed and in mutation runs); the tests marked as evidence: VOX-I1 20, VOX-I2 33, VOX-I3 26 (voice and cross).
  `tools/run_mutants.py`: the 9 curated mutants of VOX-I1 to VOX-I3 (`VOX-I3/mu-3` added) are all KILLED, `mu-3` by the real-gate tests alone as
  well. `mutmut` on `voice/domain` and `voice/application` (the working copy kept since the first run, resumed after a restart of the machine; the
  26 earlier survivors were tested again): **domain 530 of 534 (99.3 %), application 965 of 987 (97.8 %)**; the survivors are those of
  2026-11-28 b (equivalent mutants: defaults, unused values) and of the cancel-safe close of 2026-11-28 c, and none lies in this change: every mutant of
  the two functions that take a permit (`on_end_of_speech` 33, `_play` 12) and of `_keep_audio` (19) is detected. `ruff` and `mypy` keep voice at
  its recorded debt (9 and 30). **Measured** (a throwaway script, 60 permits, the machine busy with other work): a permit costs 0.1 ms to take in memory and 1.0 ms on a local PostgreSQL over a Unix socket (p50; p95 6.0 and 4.1 ms), 1.6 ms with its release (p95 8.4 ms), against the 250 ms of the recognition stage (FR-VOX-8); the round trips over a network to the deployment's database are to be measured with the stages' spans (T091). *Defects found by the swap, fixed, each with a test*: see the History entry of the same date (a permit that cannot be
  one object for a connection, the contract's one-argument `ProcessorPermit`, a refusal that was not a `SpeechError`, a gate row waited for
  without a limit, the audio's keys with no learner). *Not built, and why*: the composition root's gate parts (T047, with T001: it needs `009`'s
  container, the object store with its `delete_prefix` and the learner of a session from `001` and `004`), the registry entry, the disclosure and the
  paid tier (T037: the owner's word), and, as before, the Pipecat and Silero adapters, the internal channel's transport and the tablet tests.
  *Reported, not changed*: `family.contracts.ProcessorPermit` declares `permits(entry)` and `ProcessorGuard.call` asks `permits(entry, purpose)`
  (found by `010-vision`, still open in `004`); `tests/contract/family/test_voice_stand_ins.py`, which pinned the stand-ins, was rewritten to pin
  the family's types and the audio store on the family gate (on the coordinator's word, the file being `004`'s).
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
  phases in order (idle, connecting, listening, thinking, speaking, listening); the learner's audio reaching the gateway in frames it
  accepts (640 bytes, 50 a second, no protocol error); the tutor's audio scheduled whole (600 ms of tone cut into chunks of odd
  sizes, all of it queued, back to back); barge-in by voice (the screen follows the gateway's word within 150 ms and the
  synthesis is cancelled) and by the button (the screen listens within 300 ms of the press, measured at about 20 ms); the tail of
  a sentence that the gateway sent at once (held for about two seconds, the test accepts 0.6 to 4 s, and cut when the learner spoke over it); tap to talk; the picture card
  (and an empty frame for a picture that is missing); a dropped connection (offline, then back with a new UUIDv7); a second
  tablet that fences the first (the notice in Korean, no reconnection in 2.5 s, the first's socket closed); reduced motion
  (the mouth's animation is `talk` normally and `none` when the browser asks for less, the pose stays); the page in the background;
  buttons of at least 96 px, and everything inside the window with no scrolling, in both orientations, with and without a picture; and that nothing but synthetic audio left the browser: the fake-device flags, the
  audio-only request with echo cancellation reported on by the browser, every utterance that the recognizer received a window of
  the generated loop (envelope correlation 0.83 to 0.998), every request to the page's own origin, empty storage, no console
  message but the browser's own note on the picture that was missing on purpose, no policy violation. **Found by running it**: a
  locator click waits for a button to hold still, and the start button pulses (the driver taps by position); the scripted tutor
  answered every delivery of a transcript, retries included, until it applied an utterance once as `001` does (TUT-D3; the gateway
  does retry before the acknowledgement arrives, which is VOX-I2 at work); the voice that the learner had made before a sentence began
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
  audio: a whole lesson turn (hello, the wait for the epoch, a greeting, keyterms, the learner's answer cut by 1.2 s of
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
  Not yet done: the Pipecat and Silero adapters (T031), the internal channel's real transport (T032), measuring the endpointing numbers on real learners' speech (VOX-Q7), and the
  recognition loop pausing the audio loop while a vendor answers (recognition runs inline for now; a worker per
  connection is the next step if the bake-off shows it matters).
- **2026-11-28** (VOX-2026-11-28), the aggregate and its evidence: `voice/domain/connection.py` (`VoiceConnection`, a pure
  state machine returning effects), `voice/domain/audio.py`, `voice/application/runner.py` (`ConnectionRunner`),
  `voice/adapters/audio_store.py`. 258 tests pass in about 6 s (1 skipped: the live Azure test): unit, Hypothesis
  properties (`pt-init`, `pt-step` over states that satisfy J and nothing else, `pt-trace` state machines with ghost
  records of the streams and the ids), integration (the runner with a fake synthesizer that takes 30 ms to stop, a scripted
  microphone, a fake tutoring service that drops acknowledgements and fences a first connection, a fake learner gate with
  share and exclusive locks), contract tests of the Azure adapter, and architecture tests (import-linter contracts, a
  stdlib-only domain, vendor clients only in adapters, permissive dependency licences). `tools/run_mutants.py`: the 8
  curated mutants of VOX-I1 to VOX-I3 are all killed by their own invariant's tests. `mutmut run` on `voice/domain` and
  `voice/application`: 545 of 545 mutants killed (385 in the domain, 160 in the application), against the constitution's
  90 % and 80 %; the first run killed 70 % of the domain (error messages unpinned, the closing of a queue, the mode after a
  first answer), and the tests added for those survivors are `tests/unit/voice/test_domain_edges.py` and
  `tests/integration/voice/test_runner_edges.py`. A value object's `repr` never shows a learner's words or the tutor's text (a test pins it). `tools/check_invariants.py --code --only VOX` passes. Not yet measured:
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
