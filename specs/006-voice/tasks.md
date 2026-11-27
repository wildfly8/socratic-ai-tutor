---
description: "Tasks of the voice context"
---

# Tasks: Voice

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T001 Package skeleton `src/arkacademy/voice/{domain,application,adapters}/__init__.py`; gateway entry point and
  container (`009-platform`)

### Phase 2: Foundational

- [ ] T010 `VoiceConnection` input generators in `tests/property/voice/strategies.py`

### Phase 3: Invariant evidence (tests first)

- [ ] T020 [P] VOX-I1 evidence: property suite, mutants `mu-1`…`mu-3`, pipeline integration test with a fake synthesizer in
  `tests/property/voice/test_single_speaker.py`
- [ ] T021 [P] VOX-I2 evidence: property suite, mutants `mu-1`…`mu-3`, in-process gateway-and-tutoring integration test in
  `tests/integration/voice/test_transcript_identity.py`
- [ ] T022 [P] VOX-I3 evidence: property suite, mutants `mu-1`…`mu-2`, revocation-race integration test in
  `tests/integration/voice/test_audio_scope.py`

### Phase 4: Scenarios

- [ ] T030 [US1] `VoiceConnection` in `src/arkacademy/voice/domain/connection.py`
- [ ] T031 [US1] [US2] Pipecat pipeline with child-tuned endpointing and barge-in in
  `src/arkacademy/voice/application/pipeline.py` (FR-VOX-2, FR-VOX-5)
- [ ] T032 [US3] [US4] Internal channel with acks and fencing in `src/arkacademy/voice/application/channel.py` (FR-VOX-6)
- [ ] T033 [P] [US1] Recognition and synthesis adapters for two vendors each in `src/arkacademy/voice/adapters/`
  (FR-VOX-3, VOX-D3)
- [ ] T034 [US5] `AudioStore` with gate tokens and 30-day expiry (FR-VOX-7)
- [ ] T035 [US1] [US6] Talk screen in `web/` (states, tap-to-talk, picture card)

### Final phase

- [ ] T090 Speech bake-off on Korean children's English and report, with calibration curves (VOX-D3, VOX-D10, SC-VOX-1,
  SC-VOX-5); blocked on VOX-Q4 (consented recordings)
- [ ] T092 [P] Group-audio PoC harness and report (FR-VOX-10, VOX-D11, SC-VOX-6); blocked on VOX-Q4, VOX-Q5
- [ ] T093 Korean synthesis voice for approved lines (FR-VOX-9, VOX-D12)
- [ ] T091 Latency spans for the gateway's stages (FR-VOX-8, SC-VOX-2)

## Done

Nothing yet.

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `voice/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
