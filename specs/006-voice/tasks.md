---
description: "Tasks of the voice context"
---

# Tasks: Voice

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T001 Gateway entry point and container (`009-platform`); the package skeleton exists (T001a)

### Phase 2: Foundational

None open (T010 is done).

### Phase 3: Invariant evidence (tests first)

- [ ] T022b VOX-I3 revocation race against PostgreSQL and the object store stub, with `004`'s real child gate (T022 ran it
  against a fake gate with the same lock semantics); blocked on `004` T030

### Phase 4: Scenarios

- [ ] T031 [US1] [US2] The Pipecat and Silero adapters behind the `Vad` port (FR-VOX-2, FR-VOX-5, VOX-D15); the logic they
  drive and the FastAPI endpoint are built (T039)
- [ ] T031b The Pipecat pipeline repeats the integration tests of VOX-I1 (T020) with its own VAD and frame processors
- [ ] T032 [US3] [US4] The internal channel's real transport (an authenticated WebSocket client behind `TutoringLink`) against
  the tutoring service (FR-VOX-6); the codecs, routing, retries and fencing are built (T039)
- [ ] T033 [P] [US1] Recognition and synthesis adapters for the second vendor of each direction in
  `src/arkacademy/voice/adapters/` (FR-VOX-3, VOX-D3); the first is Azure AI Speech (T033a)
- [ ] T035 [US1] [US6] Talk screen in `web/` (states, tap-to-talk, picture card)
- [ ] T036 [US1] Keyterm biasing and low-latency recognition on Azure by the route the owner chooses (VOX-Q6; the Fast
  transcription REST API first): phrase lists from the `keyterms` message, language identification or both locales for
  Korean code-switching, the final transcript within 250 ms of the end of speech (FR-VOX-3, FR-VOX-8, VOX-D13); blocked
  on VOX-Q6
- [ ] T037 Before any child's audio reaches Azure: its processor entry in the registry (`009` T015) and the guardian
  disclosure (`004` FAM-D11, on the owner's word), the gate token in place of `ProcessorPermit`, a paid tier under
  Microsoft's data protection terms (VOX-D13)

### Final phase

- [ ] T090 Speech bake-off on Korean children's English and report, with calibration curves (VOX-D3, VOX-D10, SC-VOX-1,
  SC-VOX-5); blocked on VOX-Q4 (consented recordings)
- [ ] T092 [P] Group-audio PoC harness and report (FR-VOX-10, VOX-D11, SC-VOX-6); blocked on VOX-Q4, VOX-Q5
- [ ] T093 Korean synthesis voice for approved lines (FR-VOX-9, VOX-D12)
- [ ] T091 Latency spans for the gateway's stages (FR-VOX-8, SC-VOX-2)

## Done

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
  `src/arkacademy/voice/adapters/audio_store.py` (FR-VOX-7); the gate is the `AudioGate` port until `004` exists
- [x] T038 Mutation testing of `voice/domain` and `voice/application` with `mutmut` (`pyproject.toml`, `[tool.mutmut]`):
  545 of 545 mutants killed; architecture tests and `.importlinter` contracts (VOX-2026-11-28)
- [x] T039 [US1] [US2] [US3] [US4] The gateway core without a framework (VOX-D15): `Endpointer` (VOX-D14),
  `application/protocol.py` (total codecs), `application/gateway.py` (hello and authentication, the wait for the epoch,
  pre-roll, endpointing, barge-in, tap-to-talk, routing by epoch, retries every second, fencing), keyterms to the
  recognizer (`Recognition.biased` says whether the vendor applied them), `adapters/energy_vad.py`; an end-to-end test
  with fake vendors, a fake tablet and a loopback tutoring service; the FastAPI WebSocket endpoint
  `adapters/fastapi_gateway.py` (`/voice`, `/healthz`); one tutoring link per session (VOX-2026-11-28 b)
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
