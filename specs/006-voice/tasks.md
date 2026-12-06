---
description: "Tasks of the voice context"
---

# Tasks: Voice

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

*Last amended 2026-12-03 (VOX-2026-12-03 b: the redefinition for the Socratic AI Tutor; the code wave is Phase 8, T101 to T109; tasks of withdrawn features are listed under "Withdrawn tasks"; before: VOX-2026-12-03, the group program and the Azure adapter removed, T099 and T100).*

## Open tasks

### Phase 1: Setup

- [ ] T001 Gateway entry point and container (`009-platform`); the package skeleton exists (T001a); the entry point passes
  `web/dist` to `create_app(hub, static_dir)`, which serves it with the page's headers (T035)

### Phase 2: Foundational

None open (T010 is done).

### Phase 3: Invariant evidence (tests first)

None open (T022 and T022b are done). The redefinition re-runs the evidence of VOX-I1 and VOX-I2 for the new inputs (T104) and re-checks all nine patches (T109).

### Phase 4: Scenarios

- [x] T031 [US1] [US3] (done 2026-12-06 as `vad_silero.py`, with no Pipecat: VOX-D26) The Silero adapter behind the `Vad` port (the Pipecat adapter is not needed) (FR-VOX-2, FR-VOX-5, VOX-D15), or the platform's agent framework in their place if the owner chooses one (VOX-Q17); the logic they
  drive and the FastAPI endpoint are built (T039)
- [ ] T031b The pipeline framework's adapter (Pipecat, or the platform's) repeats the integration tests of VOX-I1 (T020) with its own VAD and frame processors
- [ ] T032 [US4] [US5] The internal channel's real transport (an authenticated WebSocket client behind `TutoringLink`) against
  the tutoring service (FR-VOX-6); the codecs, routing, retries and fencing are built (T039)
- [x] T033 [P] [US1] Recognition and synthesis adapters in English, in
  `src/socratic_ai_tutor/voice/adapters/` (FR-VOX-3, VOX-D3): done 2026-12-06 as T111 (faster-whisper and Kokoro-82M, VOX-D26); the Azure adapter (T033a) was removed 2026-12-03
- [x] T036 [US1] Keyterm biasing: phrase lists from the `keyterms` message go to faster-whisper's `hotwords` (FR-VOX-3), done 2026-12-06 in `asr_faster_whisper.py`; **the final transcript within 250 ms of the end of speech (FR-VOX-8) is not measured and is not claimed**: it is T113's, on a CPU, with its remedy
- [ ] T040 [P] [US1] [US3] [US9] Test the talk screen on the devices and browsers of the first release (VOX-Q2, VOX-Q19: laptop and phone browsers, tablets if named) and note what differs: the
  AudioWorklet and `connect-src 'self'` for the WebSocket under WebKit, the audio context's resume, the browser's echo
  cancellation against the Web Audio output, the voice detector's threshold on a real microphone (`web/src/audio/voice.ts`), the
  lead before the first chunk; blocked on VOX-Q2 and VOX-Q19 (a device and a browser to test on)
- [ ] T041 [US3] Measure barge-in on those devices, then decide whether the gateway paces `audio_out` at about real time (a lead of
  at most 250 ms, so that `listening` and the end of the audible sentence coincide) and whether a client-side hint shortens the
  300 ms decision (VOX-D17, voice-protocol.md); needs T040
- [ ] T042 [US1] The talk screen's credential: how the API's start or resume hands the browser its token, and renewal (VOX-Q8);
  blocked on `001` and `004`'s API and the owner
- [ ] T045 [P] The build gate of `009-platform` runs the client: `npm ci`, `npm run check` (typecheck, vitest, licences), the build,
  and the end-to-end test (`tests/e2e/test_talk_screen.py`, which needs Node, Playwright and Chromium)
- [ ] T046 [US1] Keep the learner's screen awake during a session on a phone or a tablet: a session in which the learner talks and does not
  touch the screen would reach the device's screen timeout (30 seconds to a few minutes), and the page, hidden, would stop the session by its
  own rule (VOX-D16); request the Screen Wake Lock in the live phases, release it outside them, ask for it again when the page is
  visible; needs T040 to see what each browser does
- [ ] T037 (**partly done 2026-12-06**: the three entries of the self-hosted stack are written as data and checked against the registry's startup check in `voice/adapters/speech_processors.py`, `ROWS`, scopes `core`; no migration and no row in any store, and the disclosure text is the owner's, FAM-D11) Before any learner's audio reaches a speech provider or the platform: its processor entry in the registry (`009` T015; the registry holds a generic placeholder row marked open until VOX-Q17 is decided) and the disclosure (`004` FAM-D11, on the owner's word), and the provider's data protection terms (VOX-Q17); the gate token in place of `ProcessorPermit` and the guard are done (T037a)
- [ ] T047 The gateway's gate parts in the composition root (with T001, `009`): `permit_for(session)` is `GatePermits(GateService.audio_gate(learner
  of the session))`, `audio_for(session, connection)` is `audio_store_for(gate, LearnerObjectStore(objects, learner), granted_at_connect=
  <the gate's answer at connect>)`, and `AudioPurgeTarget(objects, GateService.audio_gate)` is registered with `PurgeService`; the
  object store's real `put` and `delete_prefix` (`009`, VOX-Q10); `acquire_timeout_s`, `max_hold_s` and `release_wait_s` of `GatePermits` from configuration; the
  learner of a session comes from the API that minted the browser's credential (`001`, `004`; VOX-Q8). The tests of these parts run
  today with the family's in-memory and PostgreSQL storage (`tests/integration/cross`), not with the platform's unit of work

### Final phase

- [ ] T090 Speech bake-off on adult and teenage English speech, with thinking pauses, interruptions and noise, and report, with calibration curves (VOX-D3, VOX-D10, SC-VOX-1,
  SC-VOX-5); blocked on VOX-Q4 (consented recordings; synthetic voices until then) and VOX-Q17
- [ ] T091 Latency spans for the gateway's stages (FR-VOX-8, SC-VOX-2)

## Withdrawn tasks (2026-12-03)

*Tasks of features that the owner's scope change withdrew. They stay listed so that nothing is silently dropped; none is work.*

- T043 (the picture card's pictures: where they are served and how an asset id maps to an address, VOX-Q9) · withdrawn: the product has no picture cards (the `display` message and VOX-Q9 are withdrawn).
- T044 (the tutor's character replaces the placeholder drawing in `web/src/ui/Character.tsx`) · withdrawn: the talk screen for adults has no character (VOX-D25); the file is removed by T105.
- T093 (a Korean synthesis voice for approved lines, FR-VOX-9 as written, VOX-D12) · withdrawn: English only, one voice (VOX-D12 withdrawn, FR-VOX-9 rewritten).

## Done

*The scenario labels [US1] to [US6] in the entries below are those of the earlier spec (US1 the learner talks, US2 a barge-in, US3 a flaky network, US4 a second window, US5 audio consent, US6 a noisy room); they are scenarios 1, 3, 4, 5, 6 and 9 of the spec of 2026-12-03.*

- [x] T022b VOX-I3 against `004`'s real learner gate (VOX-2026-11-29): `tests/integration/voice/test_audio_scope_real_gate.py` runs the audio
  store over `GateService.audio_gate` in memory and on a throwaway PostgreSQL 16 with an object store that records what the gate said at
  each write: the write is made inside the gate's transaction (a change of consent that may not wait is refused for the lock), each write
  gets its own token that has ended after it, a revocation, a deletion, a consent without the scope and a learner without a gate refuse
  every write, and threads writing while a revocation commits leave no write ordered after it; `VOX-I3/mu-3` (the write after the
  transaction) added and killed by these tests alone as well as by the fake-gate ones
- [x] T037a The gate token in place of `ProcessorPermit` (VOX-2026-11-29, VOX-D20, FAM-P2 S3 to S5): `application/ports.py`'s stand-ins
  (`ProcessorEntry`, `ProcessorPermit`, `GateToken`, `AudioGate`) are `family.contracts`' own; `PermitSource` and `GatePermits`
  (`adapters/family_gate.py`) give each recognition and each synthesis stream the gate's token for the length of the call; the runner
  and the hub take a permit source; the Azure adapters (removed 2026-12-03) were built for one registry entry through a `ProcessorGuard`
  (`EndpointMismatch`) and ask the token for the purpose `lesson` before any request; a refusal and a gate that cannot be read are
  `SpeechError`s (`ProcessorNotPermitted`, `GateUnavailable`). Tests: `tests/contract/voice/test_family_types.py` (and, until 2026-12-03, the Azure contract tests),
  `tests/integration/voice/{test_family_gate_permits,test_runner_permits}.py` (in memory and on PostgreSQL), the speech-adapter scan of
  `tests/integration/family/test_processor_disclosure.py`, and the voice gateway in `tests/integration/cross`
- [x] T048 The audio in the deletion manifest (VOX-2026-11-29, FR-VOX-12, VOX-D21, `004` FAM-D10): `LearnerObjectStore` (every key under
  `learners/<learner id>/`), `AudioPurgeTarget` (the schema `audio`: idempotent, refused unless the gate says `Deleted`) and the
  `ObjectDeleter` port in `adapters/audio_store.py` and `application/ports.py`; tests `tests/integration/voice/test_audio_purge.py` (in
  memory and on PostgreSQL) and the deletion scenario of `tests/integration/cross` (the learner's audio is gone, the sibling's stays, nothing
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
- [x] T030 [US1] `VoiceConnection` in `src/socratic_ai_tutor/voice/domain/connection.py` and `ConnectionRunner` in
  `src/socratic_ai_tutor/voice/application/runner.py`, which performs its effects (stops a stream before audio may flow again)
- [x] T034 [US5] `AudioStore` with a fresh gate transaction per write, the null store and 30-day expiry in
  `src/socratic_ai_tutor/voice/adapters/audio_store.py` (FR-VOX-7); the gate is `004`'s `AudioGate` (T037a, T022b)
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
- [x] T001a Package skeleton `src/socratic_ai_tutor/voice/{domain,application,adapters}` and `pyproject.toml` (VOX-2026-11-28)
- [x] T033a [US1] (removed 2026-12-03, VOX-D13 withdrawn: the adapter, its tests and fixtures are deleted) Azure AI Speech adapters in `src/socratic_ai_tutor/voice/adapters/azure_speech.py`: REST short-audio
  recognition with the vendor's n-best confidences, REST synthesis of `VerifiedSpeech` only, typed failures, the consent
  permit checked before any request, the configuration hash and the processor entry; tests in `tests/unit/voice/` and
  `tests/contract/voice/` (VOX-D13)

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `voice/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real learner data committed

## Phase 6: Convergence

*Convergence of 2026-12-02 (speckit-converge, constitution 1.2.0), amended 2026-12-03 (T094 and T098 removed with the room program): what is not yet a task, found by reading spec.md, plan.md, invariants.md and tasks.md against `src/socratic_ai_tutor/voice`, `web/`, `tests/*/voice` and `pyproject.toml`. Tasks marked `(owner)` are the owner's words and are not work for an agent.*

- [ ] T095 MEDIUM Make the gateway's static handler serve only the talk screen: `_ClientFiles` in `adapters/fastapi_gateway.py` serves everything in the build directory with the page's headers on `index.html` alone, so a shared `web/dist` (which holds `portal.html`, built by the same Vite config) would serve the portal from the voice origin without their own policy; restrict it to an allowlist (`index.html`, `assets/`, `favicon.svg`, `/pictures/`), refuse the other pages with 404, add a test over a directory that holds both pages, and note in the entry point (T001) that each server has its own page plus the assets per VOX-D18, FR-VOX-1 (partial)
- [ ] T096 MEDIUM Bring the context back to the gate's records: `ruff` on `src/socratic_ai_tutor/voice` reports 10 findings against a record of 9 (`gateway.py` E501, RUF009, B008, SIM102, BLE001, `runner.py` BLE001, `domain/connection.py` RUF005) and `mypy` 32 errors against a record of 30 (`application/gateway.py` 13, `domain/speech.py` 12, `protocol.py` 5, `fastapi_gateway.py` 1; `azure_speech.py` is removed, 2026-12-03); fix them (the `Exception` catches get a `noqa: BLE001` with their reason as `safety` does) and lower the records in `[tool.socratic_ai_tutor.gate]` (`tests/integration/voice` is at 6 against 10, `tests/unit/voice` 1, `tests/property/voice` 1), then add the context to `strict` per `009` PLT-D3, constitution Quality Gates (partial)
- [ ] T097 MEDIUM Record the owner's open decisions that no task carries, with the build's safe default (amended 2026-12-03): `(owner)` VOX-Q7 (the endpointing numbers), VOX-Q18 (the endpointing policy of VOX-D23 and the learner's choice), VOX-Q19 (the browser client's scope), VOX-Q20 (a transcript the learner can keep), VOX-Q3 (the tutor's voice and name), VOX-Q1 and VOX-Q17 (the providers and the platform), VOX-Q10 (the object store); none is work for an agent per spec 4 (open questions) (missing)

## Phase 7: Removal of 2026-12-03

- [x] T099 Remove the room and group-audio program (`RoomConnection`, attribution, floor and yield, echo exclusion, the room runner, protocol, ports, store and fakes, the group-audio benchmark and its fixtures, `contracts/room-protocol.md`, the room invariants and the group mutants of VOX-I1 and VOX-I3), restore VOX-I1 and VOX-I3 to their statements of 2026-11-29, and withdraw VOX-D11, FR-VOX-10 and SC-VOX-6 (owner's decision of 2026-12-03) (done)
- [x] T100 Remove the Azure AI Speech adapter, its contract and live tests and its fixtures; the speech vendor becomes the open decision VOX-Q17 (owner's decision of 2026-12-03; `docs/voice-platform-comparison.md`) (done)

## Phase 8: The redefinition of 2026-12-03 (code wave)

*VOX-2026-12-03 b: what the code, the client and the tests change for the Socratic AI Tutor, in the order of plan.md "As planned". Spec first and test first; nothing here runs before the owner has the answers that a task names. The mechanical rename (`child_*` to learner names, done 2026-12-06; `tablet` to `client`) is a later change of its own and these tasks assume it.*

- [x] T101 [P] Remove the earlier design from the voice code and the client: the Korean-transfer and distractor keyterms (the `keyterms` message carries the open question's concept names and rubric terms, VOX-D4), `languages_detected` and the language fields of `Recognition`, the second synthesis voice and its configuration, the Korean strings of `web/src/i18n/messages.ts` (one English catalog), the five-year-old comments, fixtures and tests; the architecture tests still pass (FR-VOX-3, FR-VOX-9, VOX-D3, VOX-D4; VOX-D12 and T093 withdrawn) (done 2026-12-05)
- [x] T102 [US1] [US2] The endpointer for adult speech and thinking pauses: `end_silence_ms` as configuration (provisional default 2000 ms, bounds 800 to 6000 ms, VOX-D23), the start thresholds of VOX-D14, the 60-second cap, hold-to-talk; property tests in `tests/property/voice/` that a silence shorter than the window never ends an utterance, that a longer one ends it exactly once, that a change of window applies from the next utterance and that the tutor never speaks between the last word and the decision; the gateway's configuration; unit and integration tests with scripted audio that includes a three-second thinking pause (FR-VOX-2, VOX-D14, VOX-D23, SC-VOX-7); the owner's numbers wait for VOX-Q7 and VOX-Q18 (done 2026-12-05)
- [x] T103 [US1] [US7] [US8] The protocol of 2026-12-03 in both languages ([contracts/voice-protocol.md](./contracts/voice-protocol.md)): `text`, `stop` and `caption` messages, `modality` and `pasted` on a contribution, `display` and `languages_detected` removed; the codecs of `application/protocol.py` and `web/src/protocol/`, the shared fixtures (`tests/fixtures/voice/web_protocol.json`), the hub's routing and the internal channel's `transcript_final` (FR-VOX-13, FR-VOX-14, FR-VOX-16, VOX-D24; the internal channel is shared with `001`) (done 2026-12-05)
- [x] T104 [US2] [US3] `VoiceConnection`'s inputs `Type` and `Control` (barge-in, then finalize, VOX-D24) and the evidence of VOX-I1 and VOX-I2 for them: the generators and oracles of `tests/property/voice/strategies.py` and `oracles.py` extended, `pt-step` over every new input, unit tests (a typed message and Stop while the tutor speaks stop the stream before the contribution is finalized; a typed message and a control keep their ids on retry), the integration test of the runner, and the three curated mutants of each invariant re-checked (FR-VOX-5, FR-VOX-13, VOX-I1, VOX-I2, SC-VOX-8) (done 2026-12-05)
- [x] T105 [US1] [US7] [US8] The talk screen for adults in `web/`: the calm layout in English with text labels, `Character.tsx` and `PictureCard.tsx` removed, the transcript option (a live region), typed input, the Stop control, the silence-window selector when the account holds the choice (VOX-Q18), hold-to-talk with a key, keyboard and screen-reader operation, reduced motion; the reducer's guarantees and its model restated for the new inputs and the `blocked` phase that offers typed input; vitest (reducer, controller, components, hygiene), the end-to-end test in Chromium (FR-VOX-14, FR-VOX-15, VOX-D16, VOX-D25) (done 2026-12-05)
- [x] T106 The transport as a port: `TabletTransport` becomes `ClientTransport`, the FastAPI WebSocket endpoint is its first adapter, and a contract test that every adapter passes states the assumption A4 of invariants.md (one learner per connection, the token's session, `hello` or the room token first, typed and control messages only from that participant, fencing closes it) (FR-VOX-1, VOX-D22, VOX-I1) (done 2026-12-05)
- [x] T107a The platform adapter against a port: `voice/adapters/transport_platform.py` (`RoomBridge` over a `PlatformRoom` protocol, audio-only short-lived grants, one learner per connection, foreign participants removed and counted, fence by removal, a room bound to one session), `tests/fakes_platform.py`, the contract test that every `ClientTransport` adapter passes, VOX-I1 and VOX-I2 repeated through it; no platform SDK, no dependency, no key (done 2026-12-05)
- [ ] T107b (**the gateway's side is done 2026-12-06**: `transport_livekit.py` and `livekit_tokens.py`, tested against a fake of the SDK that is compared with the installed one; **open**: the owner's decision on `010`'s tripwire (`test_gate_closed.py` names `auto_subscribe`, which the wrapper sets to `False`, and so that one test fails: plan.md "As built"), the web client's LiveKit SDK and the page's policy for the platform's origin (VOX-D18), `010`'s tripwire re-run, a test against a real LiveKit server (`infra/`, T112), T3 through it, the hub calling `interrupt_audio` (it needs a barge-in method on `ClientTransport`), and the registry migration) The platform adapter behind `ClientTransport`: the real room wrapper with the platform's SDK around `RoomBridge` (it re-chunks the platform's audio into whole 10 ms frames, never reports the gateway's own participant, flushes data before `remove`, and can interrupt the published audio), one room per session with the learner and the tutor only, the product's backend issuing the audio-only, short-lived token after the learner's gate says yes, the platform's own recording, egress and observability off and its turn detection advice only (it may extend a hold, never end an utterance early, VOX-D23), the platform's client SDK in `web/` behind the same reducer, the page's policy gaining exactly that origin (VOX-D18), `010`'s tripwire re-run, the integration tests of VOX-I1 and VOX-I2 repeated through it, a registry entry for the platform (T037), and T3 through it; blocked on VOX-Q17 (FR-VOX-1, VOX-D22)
- [x] T108 [US2] [US3] The voice tier's gateway side, with `007`'s T3 rig: a loopback client that plays a synthetic adult voice through the gateway with scripted thinking pauses, interruptions and noise, and measures FR-VOX-8, SC-VOX-7 and SC-VOX-8 (GS-ASR-05, GS-ASR-06, GS-STOP-01 at T3); the synthetic voices are `007`'s (EVL-Q3 until consented recordings exist) (done 2026-12-05)
- [x] T109 The gate for the redefinition: mutation testing on `voice/domain` and `voice/application` with `mutmut` (≥ 90 % and ≥ 80 %), the nine curated mutants of VOX-I1, VOX-I2 and VOX-I3 re-checked with `git apply --check` and killed by `tools/run_mutants.py`, `python3 tools/check_invariants.py --code --only VOX`, and the figures recorded in plan.md "As built and measurements" (SC-VOX-4) (done 2026-12-05: domain 99.4 %, application 96.0 %; nine of nine killed)

## Phase 9: The voice stack of 2026-12-05 (VOX-D26)

- [x] T110 [P] (done 2026-12-06, from the installed packages' metadata; the Whisper weights and Silero's model could not be fetched or read from a source here, so their licences are those of the projects' published terms and are not verified from the files: confirm before the first deployment) Licences of faster-whisper, the Whisper weights, Silero VAD, Moonshine and the LiveKit Python SDK, recorded in `docs/voice-stack-decision.md` and the dependency table of the plan; **the GPL-3.0 phonemizer and `espeak-ng` of Kokoro's English path are OWNER DECISION PENDING** (VOX-D26), isolated in the optional group `voice-speech`; Moonshine is not installed
- [x] T111 [US1] (done 2026-12-06: `asr_faster_whisper.py`, `tts_kokoro.py`, `vad_silero.py`, `model_pin.py`, `speech_processors.py`; unit and contract tests over fake models, no real model run: the weights could not be fetched, `tests/contract/voice/test_speech_live.py` runs them with `VOX_LIVE=1`) Recognition and synthesis adapters behind the existing ports: `asr_faster_whisper.py` (hotwords from the `keyterms` message, T036) and `tts_kokoro.py`, each under a permit of the gate (VOX-D20), with contract tests that the fakes already pass; models are loaded from a pinned local directory, never downloaded at run time (supersedes the open parts of T033 and T036)
- [ ] T112 [US1] (**the code is done 2026-12-06**: tokens, room and Silero; **open**: `infra/` runs the LiveKit server with `auto_create` off, the pinned model directories and the `en_core_web_sm` wheel (not on PyPI), a CPU-only PyTorch wheel, and the registry migration) The platform adapter on the real LiveKit SDK (T107b) with Silero behind `Vad` (T031): audio-only short-lived tokens issued by the backend after the gate says yes, one room per session, the platform's recording, egress and observability off; `infra/` runs the LiveKit server (self-hosted); the processor registry rows are `self-hosted` (`009`)
- [x] T114 The Socratic mark and the welcome on the talk screen (VOX-D27, FR-VOX-15 amended): `web/src/ui/SocratesMark.tsx`, the welcome before the start, the presence ring in the live phases, the catalog messages, the tests · done 2026-12-06
- [ ] T113 The bake-off of VOX-D3 on synthetic voices only: faster-whisper against Moonshine and Vosk (word error on the inquiries' domain terms, final-transcript latency against 250 ms on CPU), Kokoro naturalness; the result and the remedy for latency recorded in the History
