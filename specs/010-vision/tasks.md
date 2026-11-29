---
description: "Tasks of the vision context (gated)"
---

# Tasks: Vision

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III). Nothing here is in the pilot build; the PoC
tasks belong to the parallel technical track. Running anything that sends a frame or a recording to a partner is the
owner's word only (AGENTS.md).

## Open tasks

### Phase 1: Setup (technical PoC track)

- [ ] T002 [P] Processor entry for Nuance Lab in the registry (`009-platform` T015); a data processing agreement before any
  recording is sent (VIS-Q1). `adapters/nuance.py` carries a stand-in entry whose details all say "to be confirmed (VIS-Q1)",
  so that no consent can cover it

### Phase 4: The PoC (technical track, December–January)

- [ ] T030b [US1] Map Nuance Lab's real response shape into the neutral payload in `adapters/nuance.py` and
  `adapters/nuance_client.py` (endpoint, protocol, authentication, region), with contract tests against recorded fixtures of
  the real shape and one live smoke test on synthetic images only; blocked on VIS-Q1
- [ ] T031b [US1] The real `RecordingSource` over the manifest of consented recordings, the command line of VIS-D7, and the
  capability-benchmark definitions with `007` (the tolerance and bins of VIS-D10, the cue thresholds of VIS-D9: VIS-Q4);
  recordings blocked on VIS-Q2, and the run is the owner's word only (AGENTS.md)
- [ ] T032 [P] The alternative provider or on-device model in the same harness (VIS-D2; VIS-Q3)
- [ ] T033 Capability report with go or no-go for `008`'s experiment (SC-VIS-1)

### Later (only if `008`'s experiment admits vision)

- [ ] T040 [US4] [US5] The vision route in the voice gateway (the gate reader and the permit per call are built, T043: what
  remains is to compose them with the gateway's connection, the deployment's gate flag and `001`'s lesson epoch; one batch a second),
  the client camera with its indicator and one-tap off, cues to `001` (FR-VIS-4, FR-VIS-6, VIS-D8); an amendment of `001` adds its
  signal non-interference invariant (`001` T095); the tripwire tests in `tests/unit/vision/test_gate_closed.py` are amended with the
  owner's word
- [ ] T041 A client test that the camera opens only after `camera_on`, closes on `camera_off` and when the connection drops,
  and that nothing is sent otherwise (A1, VIS-P1); in `web/`, after the talk screen (`006` T035)
- [ ] T042 The container audit of SC-VIS-2 for VIS-I2: the route in a container without volumes, canary images, an
  OpenTelemetry collector and the logger, canary bytes searched for in storage, logs and traces; after T040

## Done

- [x] T022b VIS-P1 against `004`'s real child gate (VIS-2026-11-29): `tests/integration/vision/test_capture_guard_real_gate.py` runs
  the route with the real `GateReader` (T043), the real Nuance adapter over a fake transport and the guardian's own consent flow, on the
  in-memory reference and on a throwaway PostgreSQL 16: a revocation, a scope removal and a deletion stop the camera at the next batch
  and no frame leaves after it; a call made before the batch is refused by the permit itself; a revocation that arrives during a call
  waits for it (the call holds the gate row shared) and the frame that follows is refused; a gate locked by a change in flight closes
  the camera; a re-consent does not reopen it
- [x] T043 The swap to `004`'s contracts (FAM-P2 S3, S5; VIS-2026-11-29, VIS-D11): `application/ports.py` no longer stands in for
  `ProcessorEntry`, `ProcessorPermit` or `ProcessorNotPermitted` (the last is `family.contracts`' own `Exception`, not a
  `PartnerError`, so the route's `except` and the PoC name it where they handle partner failures); `adapters/nuance.py`'s `ENTRY` is a
  `family.contracts.ProcessorEntry` and `nuance_adapter(send, *, endpoints, region)` builds the adapter for one entry (`EndpointMismatch`
  when the configuration is not the entry's); `adapters/nuance_client.py` is built with a `ProcessorGuard` and `post_frame(frame, *,
  permit)` asks the token for the purpose `vision` before any byte leaves (a consent with `core` and the partner's disclosure but no
  `vision` scope sends nothing: tested explicitly, because `GateToken.permits` defaults to the purpose `lesson`);
  `adapters/family_gate.py`'s `FamilyGateReader` builds the `GateView` from `ChildGate.token` and gives each partner call a token whose
  transaction is held open for the call (`GateReader.permit()`, VIS-D11: T043's "`read()` returns both" cannot work, because a token is
  bound to its transaction and permits nothing after it ends); `PermitAll` is a real unbound `GateToken`. The scan of
  `tests/integration/family/test_processor_disclosure.py` is clean and its `PENDING` is empty. Tests: `tests/contract/vision/
  test_nuance_contract.py`, `tests/integration/vision/{test_permit_scope,test_family_gate_reader,test_capture_guard_real_gate}.py`;
  curated mutants `VIS-P1/mu-8` to `mu-10` added, `VIS-I2/mu-1`, `mu-4` and `VIS-I1/mu-3` rewritten for the new code
- [x] T001 Package skeleton `src/arkacademy/vision/{domain,application,adapters,contracts}`; the closed `ObservationKind`,
  `Provenance`, `Observation` and the total `translate` in `domain/observation.py` (VIS-D3; 2026-11-28)
- [x] T003 The cue function and its contract types (FR-VIS-6, VIS-D9): `application/cues.py` (`CueConfig` with no defaults,
  `cues`), `contracts/cues.py` (`AttentionCheckSuggested`, `ObjectShown`); tests in `tests/unit/vision/test_cues.py`, among them
  a property that the attention cue is exactly what an independent forward scan of the observations says
- [x] T010 Generators and oracles in `tests/property/vision/strategies.py` and `oracles.py`: states that satisfy J and nothing
  else for each invariant, gate views that fail in one conjunct only, a reference translation written from the spec, and
  oracles that take the time of an input from the command and not from the state under test; the route's rig in
  `tests/integration/vision/rig.py`
- [x] T020 [P] VIS-I1 evidence: `pt-init`, `pt-step`, `pt-trace` and unit tests (`tests/property/vision/test_observation_language.py`,
  `tests/unit/vision/test_observation.py`, `test_session.py`), the fixture-driven and import-scan integration tests
  (`tests/integration/vision/test_observation_language.py`, `tests/fixtures/vision/partner_payloads.json`); mutants
  `mu-1`…`mu-3` killed (`tools/run_mutants.py`)
- [x] T021 [P] VIS-I2 evidence: the same kinds (`tests/property/vision/test_ephemeral_frames.py`) and the route-level canary
  audit, outage and call-bound tests (`tests/integration/vision/test_ephemeral_frames.py`); mutants `mu-1`…`mu-4` killed; the
  container audit is T042
- [x] T022 [P] VIS-P1 evidence: `pt-init`, `pt-step`, `pt-trace` (a ghost record of the last passing batch and every disarming
  event, revocations racing batches) and unit tests (`tests/property/vision/test_capture_guard.py`), and the revocation-race,
  event, stale-token, overlapping-batch, unreadable-gate and camera-opens-only-after-`camera_on` integration tests against fake
  neighbours (`tests/integration/vision/test_capture_guard.py`); mutants `mu-1`…`mu-7` killed; the PostgreSQL variant is T022b
- [x] T030 The anti-corruption layer against the neutral payload (`adapters/nuance.py`, `adapters/nuance_client.py`, contract
  tests against synthetic recorded shapes in `tests/contract/vision/test_nuance_contract.py`); the real shape is T030b
- [x] T031 The PoC harness's metrics and its runner over a `RecordingSource` port with a fake (`application/poc.py`, VIS-D10;
  `tests/unit/vision/test_poc.py`, `tests/integration/vision/test_poc.py`); the real source and the capability-benchmark
  definitions are T031b
- [x] T050 The `.importlinter` contract for VIS-I1 S1.4 (VIS-2026-11-28 b): `vision-client-behind-its-adapter`, type `protected`
  (only `arkacademy.vision.adapters.nuance` may import `arkacademy.vision.adapters.nuance_client`). A first version, a `forbidden`
  contract whose forbidden module lies inside its own source package, passed a planted import without complaint; the `protected`
  form was checked by planting the import in an adapters sibling, the domain and the contracts package (each breaks it). The scan in
  `tests/integration/vision/test_observation_language.py` stays as a second line of evidence
- [x] T034 The tripwire for FR-VIS-1 and VIS-D1: the voice gateway has no vision route and the client does not ask for the
  camera (`tests/unit/vision/test_gate_closed.py`)

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `vision/domain`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets, no real child data and no images committed
