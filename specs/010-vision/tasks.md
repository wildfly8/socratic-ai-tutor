---
description: "Tasks of the vision context (gated)"
---

# Tasks: Vision

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III). Nothing here is in any build; the PoC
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
- [x] T001 Package skeleton `src/socratic_ai_tutor/vision/{domain,application,adapters,contracts}`; the closed `ObservationKind`,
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
  (only `socratic_ai_tutor.vision.adapters.nuance` may import `socratic_ai_tutor.vision.adapters.nuance_client`). A first version, a `forbidden`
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
- [ ] No secrets, no real learner data and no images committed

## Phase 5: Convergence

*Convergence of 2026-12-02 (speckit-converge, constitution 1.2.0): what is not yet a task, found by reading spec.md, plan.md, invariants.md and tasks.md against `src/socratic_ai_tutor/vision`, `tests/*/vision`, `tests/golden`, `.importlinter` and the voice code of `006`. Tasks marked `(owner)` are the owner's words and are not work for an agent.*

- [x] T051 HIGH Provide the vision partner of the golden harness for GS-VIS-01 and GS-VIS-02 at T1: a checker, registered from `tests/` and never imported by the pilot build (VIS-D1, the tripwire of T034), that drives `VisionRoute` over `tests/fixtures/vision/partner_payloads.json` and canary frames with the adverse conditions `malformed_partner_scores`, `partner_outage` and `partner_scope_removed` and a lesson fence, and answers the records VIS-I1, VIS-I2 and VIS-P1 (only taxonomy observations with confidence and provenance, no frame held past 2 s, nothing after the removal or the fence, no canary bytes in storage, logs or traces); `001`'s adapter answers `not_audited` for both scenarios today and their four T1 cells are pinned failures (`tests/integration/tutoring/test_golden_harness.py`), so no neighbour's registration can close them until this exists. Synthetic data only per spec scenarios 2 and 3, `007` golden-scenarios.md rows GS-VIS-01 and GS-VIS-02, Constitution VI (missing)
- [x] T052 MEDIUM The gate-closed tripwire: `tests/unit/vision/test_gate_closed.py` scans `src/socratic_ai_tutor/voice` and `web/` for a camera, a screen or an automatic subscription (`VOICE_CODE_TOKENS`), and asserts that no module outside `vision` imports `socratic_ai_tutor.vision` per FR-VIS-1, VIS-D1 (partial; the room-code part REMOVED 2026-12-03)
- [x] T053 MEDIUM Clear the type and lint findings of the context: `mypy` reports 2 errors in the strict domain package (`domain/observation.py:92` `Pattern.fullmatch` on `str | None`, `:127` `Mapping.get` on `Any | None`) and `ruff` 16 (B905 in `application/poc.py:231`; in the tests B905, SIM102, RUF059 and RUF005 in `tests/unit/vision`, `tests/property/vision` and `tests/integration/vision`); fix them and delete the records of `src/socratic_ai_tutor/vision`, `tests/unit/vision`, `tests/property/vision` and `tests/integration/vision` from `[tool.socratic_ai_tutor.gate]`, then add the paths to `strict` per Constitution Quality Gates (mypy strict on domain and application), PLT-D22 (partial)
- [ ] T054 MEDIUM (owner) Record the owner's open decisions that carry no task of their own: VIS-Q1 (Nuance Lab's capabilities, terms and a data processing agreement), VIS-Q2 (consented recordings and where they are kept; a minor's only with the guardian's research consent), VIS-Q3 (the alternative provider), VIS-Q4 (the cue configuration and the metrics' parameters, fixed by the first capability benchmark), VIS-Q5 (what, if anything, a learner may show to the camera, and whether minors are ever offered it), VIS-Q6 (bystanders in an adult's frame), and the owner's word to send any recording or frame to a partner and to open the vision gate for any deployment (AGENTS.md); they block T002, T030b, T031b, T032, T033 and T040, and none is work for an agent per section 4 (open questions), (missing)
- [x] T055 LOW Refresh the statements that the 2026-12-02 build made stale (spec-first, one commit): spec.md says "Last amended 2026-11-29" and "Current model (as of 2026-11-29)" and its History has no VIS-2026-12-02 entry, and its History has no VIS-2026-12-02 entry; add the entry (the voice tripwire, T052) and the dates here and in plan.md per Constitution II

## Phase 6: Redefinition for the Socratic AI Tutor (VIS-2026-12-03 b)

*Written 2026-12-03 b from `docs/socratic-pivot-2026-12-03.md` and `docs/socratic-redefinition-brief.md`. The gate stays closed in every build: none of
these tasks opens it, sends a recording or a frame to a partner, or admits an age band (the owner's word, AGENTS.md). Every task is spec first and in
the same commit as its code and tests. Tasks marked `(owner)` are the owner's words and are not work for an agent.*

- [ ] T060 MEDIUM The mechanical rename in `vision`: `ChildGate`, `child_id`, `lesson_epoch` and the docstrings that speak of the child and the
  guardian follow `004`'s and `001`'s rename (`learner_*`, "session epoch"); no behaviour changes; the curated-mutant patches that stop applying are
  re-made (T063) (VIS-P1, VIS-I2)
- [x] T061 MEDIUM The label set of `object_shown`: rename `word_list` to `labels` in `domain/observation.py`, `domain/session.py`,
  `application/route.py` and `application/poc.py` and say in the docstrings that it is the closed list the session is given, empty until the owner
  answers VIS-Q5; a test that an empty list drops every object detection and makes no object cue; rename the test of the lesson's words in
  `tests/unit/vision/test_observation.py` (VIS-I1, VIS-D3, FR-VIS-6)
  *Done 2026-12-03 c (VIS-2026-12-03 c)*: `translate(payload, *, labels=frozenset())`, `VisionSession.labels` (empty by default), the route's
  call and `run_poc(..., labels=frozenset(), intervals=...)` (what people marked in a recording is `intervals` now, so that the name `labels` means
  one thing); the behaviour is unchanged, the docstrings say what the list is, and the lesson's-words test is the closed-list test. The empty list
  is tested at every tier: `test_observation.py`, `test_session.py` and `test_cues.py` (unit), `test_observation_language.py` (property, a
  `pt-step`) and, in `tests/integration/vision`, `test_poc.py` (the harness) and `test_observation_language.py` (the Nuance adapter, the route, the
  session and the cue function, for every recorded shape).
- [x] T062 HIGH VIS-I1, VIS-I2 and VIS-P1 evidence re-read for adult learners, tests first: the unit tests of VIS-P1 gain "a learner's own `vision`
  consent with the gate closed captures nothing" (an adult's consent never opens the camera) and "consent withdrawn by the learner or by a minor's
  guardian stops the next batch"; the integration tests of the real gate (`test_capture_guard_real_gate.py`) name both cases; the fixtures stay
  synthetic and no image of a real person is added; all three invariants keep their curated mutants, all killed (`python3 tools/run_mutants.py --only
  VIS-I1 --only VIS-I2 --only VIS-P1`); `python3 tools/check_invariants.py --code --only VIS` passes (VIS-I1, VIS-I2, VIS-P1, FR-VIS-8)
  *Done 2026-12-03 c (VIS-2026-12-03 c)*: `tests/unit/vision/test_capture_guard.py` (new; evidence VIS-P1 `unit`) gives the real `FamilyGateReader` a
  stand-in gate that hands out `004`'s tokens with the learner's band, for an adult's own consent and for a guardian's for a minor: "a learner's own
  `vision` consent with the gate closed captures nothing" (no batch arms the session, the camera is never turned on, no frame is held or offered to
  the partner) with its control (the same consent passes once the owner has opened the gate, so the closed gate alone stopped it), the truth table of
  the guard, "the guard cannot tell the two holders apart" (the view has no field for who consented), and "consent withdrawn by the learner or by a
  minor's guardian stops the next batch" (revoked, `vision` removed, deleted: the camera is turned off, every frame held is dropped, nothing is
  offered to the partner after it). `test_capture_guard_real_gate.py` runs every scenario on `004`'s real gate (in memory and on PostgreSQL 16) for
  a minor's guardian and for an adult for themselves, through `004`'s own consent flow, names both cases, and adds the default build: with `004`'s
  `vision` switch closed an adult's consent for `vision` is refused (`scope-not-offered`) and the camera stays off. The fixtures are synthetic (no
  image of a real person, no learner). The evidence of VIS-I2 does not depend on who consented: it is re-read for its vocabulary only. The 17 curated
  mutants (3, 4 and 10) are all killed (the run's figures and what it left out are in plan.md, "As built", 2026-12-03 c), and `--code --only VIS` finds
  every VIS patch applying and every marker present (it stops today on a decision that another context's `specs/003-curriculum/spec.md` refers to
  and does not define yet, before it reaches ours). The gate is not opened by any of it.
- [ ] T063 MEDIUM Re-make the curated-mutant patches whose lines the rename (T060) or the label set (T061) moves, with `tools/make_mutant.py`
  (`python3 tools/check_invariants.py --code --only VIS` says which; likely `VIS-P1/mu-2` and `mu-8`): the counts stay 3, 4 and 10, and each is killed
  by its own invariant's tests (VIS-I1, VIS-I2, VIS-P1)
  *Partly done 2026-12-03 c (VIS-2026-12-03 c), and open until T060*: only what T061 moved is re-made: `VIS-I1/mu-1` (its context line was the
  comment of `OBJECT_SHOWN`), with `tools/make_mutant.py`, the same defect; the other 16 still apply and are killed. What T060 moves is re-made after
  it, when `--code --only VIS` says which (likely `VIS-P1/mu-2` and `mu-3`, which quote `view.lesson_epoch`). The counts are 3, 4 and 10.
- [x] T064 LOW The PoC's recordings: the docstring of `RecordingSource` and the manifest say adult actors or adult volunteers with their own research
  consent first, and a minor's only with the guardian's consent and the owner's word; where they are kept and in which region is the owner's (VIS-D7,
  VIS-Q2); nothing is run (FR-VIS-5, FR-VIS-8)
  *Done 2026-12-03 c (VIS-2026-12-03 c)*: the docstring of `RecordingSource.frames` and the module docstring of `application/poc.py` say it (and that
  there is no manifest of recordings in the repository, no recording is shared with a partner and nothing is run without the owner's word); the
  `about` of `tests/fixtures/vision/partner_payloads.json` says what a recorded response added to it will come from; `tests/unit/vision/test_poc.py`
  pins the wording. No recording exists and none is read.
- [ ] T065 LOW The gate-closed tripwire after the redesign of the talk screen (`006`): `tests/unit/vision/test_gate_closed.py` keeps scanning `voice`
  and `web/` for a camera, a screen or an automatic subscription (`VOICE_CODE_TOKENS`); if the redesigned screen adds a module, the scanned paths and
  the tokens are re-read, and any amendment of the tripwire needs the owner's word (T040) (FR-VIS-1, VIS-D1)
