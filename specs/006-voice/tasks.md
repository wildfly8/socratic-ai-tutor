---
description: "Tasks of the voice context"
---

# Tasks: Voice

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T001 Gateway entry point and container (`009-platform`); the package skeleton exists (T001a); the entry point passes
  `web/dist` to `create_app(hub, static_dir)`, which serves it with the page's headers (T035)

### Phase 2: Foundational

None open (T010 is done).

### Phase 3: Invariant evidence (tests first)

None open (T022 and T022b are done).

### Phase 4: Scenarios

- [ ] T031 [US1] [US2] The Pipecat and Silero adapters behind the `Vad` port (FR-VOX-2, FR-VOX-5, VOX-D15); the logic they
  drive and the FastAPI endpoint are built (T039)
- [ ] T031b The Pipecat pipeline repeats the integration tests of VOX-I1 (T020) with its own VAD and frame processors
- [ ] T032 [US3] [US4] The internal channel's real transport (an authenticated WebSocket client behind `TutoringLink`) against
  the tutoring service (FR-VOX-6); the codecs, routing, retries and fencing are built (T039)
- [ ] T033 [P] [US1] Recognition and synthesis adapters for the second vendor of each direction in
  `src/arkacademy/voice/adapters/` (FR-VOX-3, VOX-D3); the first is Azure AI Speech (T033a)
- [ ] T036 [US1] Keyterm biasing and low-latency recognition on Azure by the route the owner chooses (VOX-Q6; the Fast
  transcription REST API first): phrase lists from the `keyterms` message, language identification or both locales for
  Korean code-switching, the final transcript within 250 ms of the end of speech (FR-VOX-3, FR-VOX-8, VOX-D13); blocked
  on VOX-Q6
- [ ] T040 [P] [US1] [US2] [US6] Test the talk screen on the pilot's tablets (iPad Safari, Android Chrome) and note what differs: the
  AudioWorklet and `connect-src 'self'` for the WebSocket under Safari, the audio context's resume, the browser's echo
  cancellation against the Web Audio output, the voice detector's threshold on a real microphone (`web/src/audio/voice.ts`), the
  lead before the first chunk; blocked on VOX-Q2 (a tablet and a browser to test on)
- [ ] T041 [US2] Measure barge-in on those tablets, then decide whether the gateway paces `audio_out` at about real time (a lead of
  at most 250 ms, so that `listening` and the end of the audible sentence coincide) and whether a tablet-side hint shortens the
  300 ms decision (VOX-D17, voice-protocol.md); needs T040
- [ ] T042 [US1] The talk screen's credential: how the API's start or resume hands the tablet its token, and renewal (VOX-Q8);
  blocked on `001` and `004`'s API and the owner
- [ ] T043 [US1] The picture card's pictures: where they are served and how an asset id maps to an address (VOX-Q9); blocked on
  `001` TUT-Q3 and T076, and `003`'s assets
- [ ] T044 The tutor's character replaces the placeholder drawing in `web/src/ui/Character.tsx` (`001` TUT-Q5); blocked on the owner
  and the educators
- [ ] T045 [P] The build gate of `009-platform` runs the client: `npm ci`, `npm run check` (typecheck, vitest, licences), the build,
  and the end-to-end test (`tests/e2e/test_talk_screen.py`, which needs Node, Playwright and Chromium)
- [ ] T046 [US1] Keep the tablet's screen awake during a lesson: a lesson of twelve minutes in which the child talks and does not
  touch the screen would reach a tablet's screen timeout (30 seconds to a few minutes), and the page, hidden, would stop the lesson by its
  own rule (VOX-D16); request the Screen Wake Lock in the live phases, release it outside them, ask for it again when the page is
  visible; needs T040 to see what each browser does
- [ ] T037 Before any child's audio reaches Azure: its processor entry in the registry (`009` T015: it must be the entry that
  `AzureSpeechConfig.processor_entry` declares, which the family fixtures already list for `core`) and the guardian disclosure
  (`004` FAM-D11, on the owner's word), and a paid tier under Microsoft's data protection terms (VOX-D13); the gate token in place of
  `ProcessorPermit` and the guard are done (T037a)
- [ ] T047 The gateway's gate parts in the composition root (with T001, `009`): `permit_for(session)` is `GatePermits(GateService.audio_gate(child
  of the session))`, `audio_for(session, connection)` is `audio_store_for(gate, ChildObjectStore(objects, child), granted_at_connect=
  <the gate's answer at connect>)`, and `AudioPurgeTarget(objects, GateService.audio_gate)` is registered with `PurgeService`; the
  object store's real `put` and `delete_prefix` (`009`, VOX-Q10); `acquire_timeout_s`, `max_hold_s` and `release_wait_s` of `GatePermits` from configuration; the
  child of a session comes from the API that minted the tablet's credential (`001`, `004`; VOX-Q8). The tests of these parts run
  today with the family's in-memory and PostgreSQL storage (`tests/integration/cross`), not with the platform's unit of work

### Phase 5: The room (VOX-2026-12-02 b: built over fakes; what is open needs 004, the owner or a vendor)

- [x] T054b (done 2026-12-02 by 004's `GateService.class_audio_gate()` and tests/integration/voice/test_room_audio_real_gate.py, memory and PostgreSQL) VOX-I3 for room audio against `004`'s real class audio gate on PostgreSQL (the in-memory variant is built, T054): blocked on `004` T102 (`ClassAudioGate`, the multi-child variant of `AudioGate`: one transaction, every holder's share lock in ascending id order; `application/room_ports.py` defines the port this code uses)
- [ ] T063 `011`'s side of the contract test that pins `Attribution`'s shape (`attribution_to_wire` in `application/room_protocol.py` is this side's pin); the wire shape of `speech_observed` is `011`'s to test (FAC-I6)
- [ ] T061 The real conference adapter behind `RoomTransport`: blocked on VOX-Q13 and the owner's word, never with real children before `011` FAC-D18's gates
- [ ] T062 The real diarizer adapters (the partner, Azure conversation transcription) and their benchmark: blocked on VOX-Q4, VOX-Q5, VOX-Q12

### Final phase

- [ ] T090 Speech bake-off on Korean children's English and report, with calibration curves (VOX-D3, VOX-D10, SC-VOX-1,
  SC-VOX-5); blocked on VOX-Q4 (consented recordings)
- [ ] T092 [P] The group-audio benchmark on consented recordings and the real diarization candidates, and its report (FR-VOX-10, VOX-D27, SC-VOX-6 to SC-VOX-9; VOX-D11 superseded); the harness, its synthetic fixtures and its thresholds are built (T092a); blocked on VOX-Q4 and VOX-Q5 and the owner (real recordings are owner-only)
- [ ] T093 Korean synthesis voice for approved lines (FR-VOX-9, VOX-D12)
- [ ] T091 Latency spans for the gateway's stages (FR-VOX-8, SC-VOX-2)

## Done

- [x] T050 `RoomConnection` (`domain/room.py`, with `domain/attribution.py` and `domain/echo.py`) as a pure state machine, and VOX-I1's room clauses: generators and oracles in `tests/property/voice/room_strategies.py` and `room_oracles.py` (states that satisfy J and nothing else, forged owner tags, stale streams, unknown tracks), `test_room_one_speaker.py` (pt-init, pt-step, a burst, pt-trace with a ghost record of the streams, unit), the integration test of the runner over a fake conference sink; `VOX-I1/mu-4` killed (VOX-2026-12-02 b)
- [x] T051 VOX-I4 evidence: `tests/property/voice/test_attribution.py` (pt-init, pt-step against an oracle that recomputes the attribution from the segment's evidence, pt-trace over random classes against a ghost record of who spoke, unit) and the integration test of a synthetic class with known speakers over the fake conference and a fake diarizer (`tests/integration/voice/test_room_runner.py`); `VOX-I4/mu-1`…`mu-6` killed. **Found by the trace test**: a binding and an invitation outlived the child's seat at the device (S7 added)
- [x] T052 VOX-I5 evidence: `test_floor_yield.py` (the trace keeps its own clock and counts the audio that has played; no chunk after a stop or while a teacher speaks) and the floor chain through `RoomLink` over a fake sink with a measured delay (the time from a teacher's onset to the last audible sample is within the endpointer's 120 ms plus the lead plus the delay, over many runs); `VOX-I5/mu-1`…`mu-5` killed
- [x] T053 VOX-I6 evidence: `test_echo_exclusion.py` (pt-trace: Lumi speaks, a shared microphone hears it again, the oracle knows what was echo) and the integration test with a fake room that returns Lumi's PCM at a gain and delay, with and without the reference signal: no echo is delivered, no echo is a barge-in, no echo makes a floor event; a child speaking over Lumi is heard and Lumi yields; `VOX-I6/mu-1`…`mu-5` killed
- [x] T054 VOX-I3 for room audio, in memory: `RoomAudioSegment` (`domain/audio.py`), `RoomAudioStore` and the null store (`adapters/room_audio_store.py`, the January build's `retention_allowed=False`), the `ClassAudioGate` port and a fake with the lock semantics of `004` FAM-P1 (`tests/fakes_room.py`), `tests/property/voice/test_room_audio_scope.py`, `tests/integration/voice/test_room_audio_scope.py` (a revocation by one holder racing shared writes, no deadlock); `VOX-I3/mu-4` killed. The PostgreSQL variant is T054b
- [x] T055 `RoomTransport` and the other ports (`application/room_ports.py`), `TrackSubscription` (only for a track the platform itself calls audio), the fake conference (`adapters/room_fake.py`: publishes tracks of any kind, records what is subscribed, refuses a stale stream's chunk at its sink, returns Lumi's PCM at a gain and delay) and the audio-only tripwire (`tests/unit/vision/test_gate_closed.py`: no way to a camera, a screen or an automatic subscription in the voice context's Python); the real adapter is T061
- [x] T056 Per-track endpointing (`RoomRunner`: one voice detector and endpointer per track, pre-roll, a teacher's track activity only) and the `Track` attribution path with the second-voice check (`FakeSecondVoice`)
- [x] T057 The `Diarizer` port with a configuration hash and a typed failure, the mixed-track path, the invitation-anchored bindings in memory (VOX-D33), a scripted fake and all-unattributed on failure
- [x] T058 The outbound voice's pacing (20 ms chunks within the lead, `RoomRunner.pump`) and the yield chain: the runner's `yield`, the teacher's onset, an eligible child's sustained speech, the deadman (`check_deadman`, FAC-P4), fence and close
- [x] T059 The `EchoReference` port, echo windows, the text match and the echo benchmark's inputs (`EnvelopeEchoReference`, the exact PCM sent is logged for it)
- [x] T060 The codecs of `contracts/room-protocol.md` (`application/room_protocol.py`: total decoders that never quote their input, the one `Attribution` shape, no text for an unattributed utterance or a floor event) and their tests (`tests/unit/voice/test_room_protocol.py`); `011`'s side is T063
- [x] T092a The group-audio benchmark harness (`adapters/group_audio_bench.py`): an offline runner over synthetic fixtures (`tests/fixtures/voice/group_audio/`, generated by `build SEED`; a class script with the truth of every utterance and its tones), a toy diarizer and a deliberately confused one, the metrics of SC-VOX-7 to SC-VOX-9 (misattribution, calibration, echo leakage, floor latency) and `evaluate` against the proposed thresholds; tests in `tests/integration/voice/test_group_audio_bench.py`; no recording is read or written, real ones are owner-only (T092)

- [x] T022b VOX-I3 against `004`'s real child gate (VOX-2026-11-29): `tests/integration/voice/test_audio_scope_real_gate.py` runs the audio
  store over `GateService.audio_gate` in memory and on a throwaway PostgreSQL 16 with an object store that records what the gate said at
  each write: the write is made inside the gate's transaction (a change of consent that may not wait is refused for the lock), each write
  gets its own token that has ended after it, a revocation, a deletion, a consent without the scope and a child without a gate refuse
  every write, and threads writing while a revocation commits leave no write ordered after it; `VOX-I3/mu-3` (the write after the
  transaction) added and killed by these tests alone as well as by the fake-gate ones
- [x] T037a The gate token in place of `ProcessorPermit` (VOX-2026-11-29, VOX-D20, FAM-P2 S3 to S5): `application/ports.py`'s stand-ins
  (`ProcessorEntry`, `ProcessorPermit`, `GateToken`, `AudioGate`) are `family.contracts`' own; `PermitSource` and `GatePermits`
  (`adapters/family_gate.py`) give each recognition and each synthesis stream the gate's token for the length of the call; the runner
  and the hub take a permit source; `AzureRecognizer` and `AzureSynthesizer` are built for one registry entry through a `ProcessorGuard`
  (`EndpointMismatch`) and ask the token for the purpose `lesson` before any request; a refusal and a gate that cannot be read are
  `SpeechError`s (`ProcessorNotPermitted`, `GateUnavailable`). Tests: `tests/contract/voice/{test_azure_speech_contract,test_family_types}.py`,
  `tests/integration/voice/{test_family_gate_permits,test_runner_permits}.py` (in memory and on PostgreSQL), the speech-adapter scan of
  `tests/integration/family/test_processor_disclosure.py`, and the voice gateway in `tests/integration/cross`
- [x] T048 The audio in the deletion manifest (VOX-2026-11-29, FR-VOX-12, VOX-D21, `004` FAM-D10): `ChildObjectStore` (every key under
  `children/<child id>/`), `AudioPurgeTarget` (the schema `audio`: idempotent, refused unless the gate says `Deleted`) and the
  `ObjectDeleter` port in `adapters/audio_store.py` and `application/ports.py`; tests `tests/integration/voice/test_audio_purge.py` (in
  memory and on PostgreSQL) and the deletion scenario of `tests/integration/cross` (the child's audio is gone, the sibling's stays, nothing
  comes back)
- [x] T010 `VoiceConnection` input generators and oracles in `tests/property/voice/strategies.py` and `oracles.py`:
  states satisfying J1 and J2 and nothing else (inductiveness, not replay), forged messages, stale stream ends (VOX-2026-11-28)
- [x] T020 [P] VOX-I1 evidence: `pt-init`, `pt-step`, `pt-trace`, unit tests (`tests/property/voice/test_single_speaker.py`),
  integration test of the connection runner with a fake synthesizer and a scripted microphone
  (`tests/integration/voice/test_single_speaker_pipeline.py`); mutants `mu-1`…`mu-3` killed (`tools/run_mutants.py`)
- [x] T021 [P] VOX-I2 evidence: the same kinds (`test_transcript_identity.py` under `property` and `integration`: dropped
  acks, a second connection fencing the first); mutants `mu-1`…`mu-3` killed
- [x] T022 [P] VOX-I3 evidence: the same kinds (`test_audio_scope.py` under `property` and `integration`: a revocation
  racing writes in two threads); mutants `mu-1`…`mu-2` killed; the PostgreSQL variant is T022b
- [x] T030 [US1] `VoiceConnection` in `src/arkacademy/voice/domain/connection.py` and `ConnectionRunner` in
  `src/arkacademy/voice/application/runner.py`, which performs its effects (stops a stream before audio may flow again)
- [x] T034 [US5] `AudioStore` with a fresh gate transaction per write, the null store and 30-day expiry in
  `src/arkacademy/voice/adapters/audio_store.py` (FR-VOX-7); the gate is `004`'s `AudioGate` (T037a, T022b)
- [x] T038 Mutation testing of `voice/domain` and `voice/application` with `mutmut` (`pyproject.toml`, `[tool.mutmut]`):
  545 of 545 mutants killed; architecture tests and `.importlinter` contracts (VOX-2026-11-28)
- [x] T039 [US1] [US2] [US3] [US4] The gateway core without a framework (VOX-D15): `Endpointer` (VOX-D14),
  `application/protocol.py` (total codecs), `application/gateway.py` (hello and authentication, the wait for the epoch,
  pre-roll, endpointing, barge-in, tap-to-talk, routing by epoch, retries every second, fencing), keyterms to the
  recognizer (`Recognition.biased` says whether the vendor applied them), `adapters/energy_vad.py`; an end-to-end test
  with fake vendors, a fake tablet and a loopback tutoring service; the FastAPI WebSocket endpoint
  `adapters/fastapi_gateway.py` (`/voice`, `/healthz`); one tutoring link per session (VOX-2026-11-28 b)
- [x] T035 [US1] [US6] The talk screen in `web/` (VOX-2026-11-28 d; React and TypeScript, exact versions in `package-lock.json`): the
  protocol layer (`src/protocol/`: total decoders that never quote their input, the PCM16 and frame codecs, UUIDv7, the gateway's
  address), the reconnecting session with fencing and the backoff (`src/client/`), the audio chain (`src/audio/`: capture with the
  browser's echo cancellation, an AudioWorklet that resamples to 16 kHz and cuts frames, one output queue, barge-in), the pure
  screen reducer and its controller (`src/screen/`), the components with the character in inline SVG (`src/ui/`), the Korean and
  English catalog (`src/i18n/`); the gateway serves the build with the page's headers (`create_app(hub, static_dir)`, VOX-D18);
  tests: vitest (unit, property tests with fast-check, jsdom components), the fixtures that the Python codecs generate and both
  languages are tested against (`tests/integration/voice/web_protocol_fixtures.py`, `tests/fixtures/voice/web_protocol.json`), the
  serving tests (`tests/integration/voice/test_static_client.py`), the licence check (`web/tools/check-licences.mjs`,
  `tests/architecture/test_web_licences.py`), and the end-to-end test in headless Chromium with a fake microphone
  (`tests/e2e/test_talk_screen.py`); the picture card is built to what the protocol defines (an asset id, no address: T043)
- [x] T001a Package skeleton `src/arkacademy/voice/{domain,application,adapters}` and `pyproject.toml` (VOX-2026-11-28)
- [x] T033a [US1] Azure AI Speech adapters in `src/arkacademy/voice/adapters/azure_speech.py`: REST short-audio
  recognition with the vendor's n-best confidences, REST synthesis of `VerifiedSpeech` only, typed failures, the consent
  permit checked before any request, the configuration hash and the processor entry; tests in `tests/unit/voice/` and
  `tests/contract/voice/` (VOX-D13)

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `voice/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
