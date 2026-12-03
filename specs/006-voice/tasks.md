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
- [ ] T033 [P] [US1] Recognition and synthesis adapters for the vendors of the platform that VOX-Q17 chooses, in
  `src/socratic_ai_tutor/voice/adapters/` (FR-VOX-3, VOX-D3); the Azure adapter (T033a) was removed 2026-12-03; blocked on VOX-Q17
- [ ] T036 [US1] Keyterm biasing and low-latency recognition on the vendor that VOX-Q17 chooses: phrase lists from the `keyterms` message, the final transcript within 250 ms of the end of speech (FR-VOX-3, FR-VOX-8); blocked on VOX-Q17 (the Azure route of VOX-Q6 is withdrawn)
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
- [ ] T037 Before any learner's audio reaches a speech vendor: its processor entry in the registry (`009` T015; the registry holds a generic placeholder row marked open until VOX-Q17 is decided) and the disclosure (`004` FAM-D11, on the owner's word), and the vendor's data protection terms (VOX-Q17); the gate token in place of `ProcessorPermit` and the guard are done (T037a)
- [ ] T047 The gateway's gate parts in the composition root (with T001, `009`): `permit_for(session)` is `GatePermits(GateService.audio_gate(child
  of the session))`, `audio_for(session, connection)` is `audio_store_for(gate, ChildObjectStore(objects, child), granted_at_connect=
  <the gate's answer at connect>)`, and `AudioPurgeTarget(objects, GateService.audio_gate)` is registered with `PurgeService`; the
  object store's real `put` and `delete_prefix` (`009`, VOX-Q10); `acquire_timeout_s`, `max_hold_s` and `release_wait_s` of `GatePermits` from configuration; the
  child of a session comes from the API that minted the tablet's credential (`001`, `004`; VOX-Q8). The tests of these parts run
  today with the family's in-memory and PostgreSQL storage (`tests/integration/cross`), not with the platform's unit of work

### Final phase

- [ ] T090 Speech bake-off on the target learners' English and report, with calibration curves (VOX-D3, VOX-D10, SC-VOX-1,
  SC-VOX-5); blocked on VOX-Q4 (consented recordings)
- [ ] T093 Korean synthesis voice for approved lines (FR-VOX-9, VOX-D12)
- [ ] T091 Latency spans for the gateway's stages (FR-VOX-8, SC-VOX-2)

## Done

- [x] T022b VOX-I3 against `004`'s real child gate (VOX-2026-11-29): `tests/integration/voice/test_audio_scope_real_gate.py` runs the audio
  store over `GateService.audio_gate` in memory and on a throwaway PostgreSQL 16 with an object store that records what the gate said at
  each write: the write is made inside the gate's transaction (a change of consent that may not wait is refused for the lock), each write
  gets its own token that has ended after it, a revocation, a deletion, a consent without the scope and a child without a gate refuse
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
- [ ] No secrets and no real child data committed

## Phase 6: Convergence

*Convergence of 2026-12-02 (speckit-converge, constitution 1.2.0), amended 2026-12-03 (T094 and T098 removed with the room program): what is not yet a task, found by reading spec.md, plan.md, invariants.md and tasks.md against `src/socratic_ai_tutor/voice`, `web/`, `tests/*/voice` and `pyproject.toml`. Tasks marked `(owner)` are the owner's words and are not work for an agent.*

- [ ] T095 MEDIUM Make the gateway's static handler serve only the talk screen: `_ClientFiles` in `adapters/fastapi_gateway.py` serves everything in the build directory with the page's headers on `index.html` alone, so a shared `web/dist` (which holds `portal.html`, built by the same Vite config) would serve the portal from the voice origin without their own policy; restrict it to an allowlist (`index.html`, `assets/`, `favicon.svg`, `/pictures/`), refuse the other pages with 404, add a test over a directory that holds both pages, and note in the entry point (T001) that each server has its own page plus the assets per VOX-D18, FR-VOX-1 (partial)
- [ ] T096 MEDIUM Bring the context back to the gate's records: `ruff` on `src/socratic_ai_tutor/voice` reports 10 findings against a record of 9 (`gateway.py` E501, RUF009, B008, SIM102, BLE001, `runner.py` BLE001, `domain/connection.py` RUF005) and `mypy` 32 errors against a record of 30 (`application/gateway.py` 13, `domain/speech.py` 12, `protocol.py` 5, `fastapi_gateway.py` 1; `azure_speech.py` is removed, 2026-12-03); fix them (the `Exception` catches get a `noqa: BLE001` with their reason as `safety` does) and lower the records in `[tool.socratic_ai_tutor.gate]` (`tests/integration/voice` is at 6 against 10, `tests/unit/voice` 1, `tests/property/voice` 1), then add the context to `strict` per `009` PLT-D3, constitution Quality Gates (partial)
- [ ] T097 MEDIUM Record the owner's open decisions that no task carries, with the build's safe default: `(owner)` VOX-Q7 (the endpointing numbers), VOX-Q3 (the tutor's voice), VOX-Q1 and VOX-Q17 (the vendors and the platform), VOX-Q10 (the object store); none is work for an agent per spec 4 (open questions) (missing)

## Phase 7: Removal of 2026-12-03

- [x] T099 Remove the room and group-audio program (`RoomConnection`, attribution, floor and yield, echo exclusion, the room runner, protocol, ports, store and fakes, the group-audio benchmark and its fixtures, `contracts/room-protocol.md`, the room invariants and the group mutants of VOX-I1 and VOX-I3), restore VOX-I1 and VOX-I3 to their statements of 2026-11-29, and withdraw VOX-D11, FR-VOX-10 and SC-VOX-6 (owner's decision of 2026-12-03) (done)
- [x] T100 Remove the Azure AI Speech adapter, its contract and live tests and its fixtures; the speech vendor becomes the open decision VOX-Q17 (owner's decision of 2026-12-03; `docs/voice-platform-comparison.md`) (done)
