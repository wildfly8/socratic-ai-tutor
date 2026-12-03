# Context: Vision (visual context, gated)

**Spec**: `specs/010-vision` · **Code**: VIS · **Kind**: bounded context (generic) · **Status**: Draft; gated: nothing of it is in the pilot build; the technical core is built and tested with fakes · **Last amended**: 2026-12-03 (VIS-2026-12-03: REMOVED the room and class mentions; before: VIS-2026-12-02: the voice tripwire and the golden partner)

## 1. Boundary

- **Purpose**: The camera as an optional source of *observations*, never of conclusions. The owner's strategy names a
  vision partner, Nuance Lab, whose API "adds visual context (e.g., body language) for more natural interaction". This
  context holds the partner's anti-corruption layer, the only language in which a visual observation may be expressed
  (observable behaviours with a confidence and a provenance, no mental-state labels), the rules that keep a child's images
  ephemeral, and the gate that keeps all of it out of the product until a capability benchmark and a value experiment
  pass. In the January 2027 MVP it is the technical PoC on consented recordings only; nothing touches a child's camera.
- **In scope**: the `VisionSession` aggregate (in memory, one per lesson connection): gate and scope state, the frame
  buffer, the published observations; the observation taxonomy; the Nuance Lab anti-corruption layer; the offline PoC
  harness over consented recordings; the inputs of the capability benchmarks (with `007`); the gate flag's semantics; after
  the gate opens, the cue contract to `001`.
- **Out of scope**: pedagogical decisions → `001-tutoring` (cues may only prompt a check-in question, TUT-D22); the value
  experiment and its admission criteria → `008-outcomes` (OUT-D6); consent → `004-family` (the `vision` scope);
  evaluation runs and capability verdicts → `007-evaluation`; the storage of any image → nowhere (never).
- **Owns**: code `src/socratic_ai_tutor/vision/{domain,application,adapters,contracts}` (created with the PoC harness); data: none (no frames,
  no observations stored; the PoC keeps metrics only); supporting files [invariants.md](./invariants.md),
  [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Frame | One downscaled camera image, held in memory only (VIS-I2) |
| Observation | A statement about what the camera saw: an observable-behaviour kind, a calibrated confidence, the partner and model version, and the frame time |
| Observable behaviour | The closed taxonomy of VIS-D3: `face_present`, `gaze_off_screen`, `hand_raised`, `pointing_at_screen`, `object_shown(label)` (a label from the lesson's word list), `speaking_visible` |
| Interpretation | A claim about the child's mind (confused, bored, sad, attentive, frustrated, clever). It does not exist in this context's language: the partner may return one, the anti-corruption layer drops it (VIS-I1) |
| Cue | What `001` may receive after the gate opens: `attention_check_suggested` or `object_shown(label)`, each with its confidence |
| Gate | The per-deployment flag, changed only by the owner's deploy, that allows any camera processing; closed in the pilot build |
| Capability benchmark | `007-evaluation`'s evidence-bound record that a partner configuration meets measured thresholds on a frozen dataset (EVL-I6) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Supplier, only after the gate opens: cues that may make the policy prefer a check-in question, and nothing else (TUT-D22); no relation in the pilot build | `vision.contracts` (`AttentionCheckSuggested`, `ObjectShown`: built, imported by no other context while the gate is closed) |
| `004-family` | Customer of the `vision` scope check for every frame batch (VIS-P1) and of the processor disclosure (FAM-P2): the gate token is read for each batch and for each partner call (VIS-D11), and the partner's client is built through a `ProcessorGuard` | `family.contracts.ChildGate`, `GateToken`, `ProcessorEntry`, `ProcessorGuard`, `ProcessorNotPermitted` |
| `007-evaluation` | Supplier of the PoC runs that capability benchmarks are computed from, and of recorded partner payloads for the T1 scenarios GS-VIS | `evaluation.contracts.CapabilityBenchmark` |
| `008-outcomes` | Downstream, conformist to the vision-gate decision of OUT-D6; supplier of the instrumented "show me" and check-in activities for that experiment, after MVP acceptance | `outcomes.contracts.VisionGate` (planned) |
| `006-voice` | None, by design: the voice connection carries audio only and this context's tripwire scans `voice` for a video subscription | `tests/unit/vision/test_gate_closed.py` |
| `009-platform` | Customer of deploy, configuration (the gate flag), the processor registry and telemetry | `platform.config`, `platform.processors` |
| Nuance Lab (outside) | Anti-corruption layer: partner payloads are translated into observations of the taxonomy; everything else is dropped and counted | `vision.adapters.nuance` |

## 3. Current model (as of 2026-12-03)

Approved by the owner as a specification (2026-11-27). Built (VIS-2026-11-28), tested with fakes of every neighbour: the
`VisionSession` aggregate and the observation language, the vision route (batches, events, ephemeral frames, partner calls),
the Nuance Lab anti-corruption layer over an injected transport, the pure cue function and its contract types, and the PoC
harness's metrics and runner over a port. Since VIS-2026-11-29 the neighbour types are `004`'s own: the partner is called through
a `ProcessorGuard` with the child's `GateToken` and the purpose `vision`, a `GateReader` over `ChildGate.token` gives the route the
view of each batch and a permit for each partner call (VIS-D11), and the capture guard has been run against `004`'s real child gate
on PostgreSQL. The gate is closed: nothing of it is wired into the voice gateway, no client asks
for the camera, and no frame, recording or real partner has been touched. Not built, and why, is in
[plan.md](./plan.md) ("As built and measurements").

### User scenarios and acceptance

1. **The partner's claims are measured (PoC, P1 for the technical track).** Consented recordings (adult actors first;
   children only with guardians' research consent and the owner's word, VIS-Q2) run through Nuance Lab's API in the
   harness; for each behaviour kind, precision and recall against human labels, latency per frame, the modes supported
   (real-time stream, frames, clips) and the processing region become capability benchmarks (`007` EVL-I6). GS-VIS-01.
2. **A mental-state label never crosses the boundary (P1).** The partner returns "confused: 0.81": the anti-corruption
   layer drops it; only observable behaviours with their confidence and provenance are published. `VIS-I1`; GS-VIS-01.
3. **Frames do not persist (P1).** A frame lives in memory for at most 2 seconds, goes only to the disclosed partner
   endpoint, and is never written, logged or traced. `VIS-I2`; GS-VIS-02.
4. **Without the gate and the scope, no camera (P1).** With the gate closed, or without the `vision` scope, the camera is
   not opened; removing the scope mid-lesson stops processing before the next frame batch. `VIS-P1`; GS-VIS-02.
5. **After the gate (P3).** A `gaze_off_screen` observation held for 5 seconds above the calibrated confidence may make the
   next move a short check-in question ("Are you still with me?"); it never changes hints, reveals, learned words or
   reports (`001` TUT-D22).

### Requirements

- **FR-VIS-1**: the gate is a per-deployment configuration flag changed only by the owner's deploy; it is closed in the
  pilot build, where the client never requests camera permission and the gateway has no vision route (VIS-D1).
- **FR-VIS-2**: observations use only the taxonomy of VIS-D3, each with a calibrated confidence, the partner and model
  version and the frame time; the anti-corruption layer drops every partner output outside it (VIS-I1).
- **FR-VIS-3**: frames are captured at most twice a second, downscaled, held in memory for at most 2 seconds, sent only to
  the processor entry disclosed in the guardian's consent (`004` FAM-P2), and never stored, logged, traced or sent to a
  language model (VIS-I2).
- **FR-VIS-4**: capture only while the gate is open, the child's consent includes `vision` at the current consent epoch
  and the connection's lesson epoch is current; the screen shows a camera indicator, and one tap turns the camera off and
  forgets the frames held, so that nothing captured before the tap is sent after it (VIS-P1, VIS-D6).
- **FR-VIS-5**: the PoC harness runs offline on consented recordings and produces capability benchmarks per behaviour kind
  (precision, recall, confidence calibration), latency, modes, processing region and terms (VIS-D2).
- **FR-VIS-6**: after the gate opens, cues to `001` are limited to `attention_check_suggested` and `object_shown(label)`
  with confidences, used only as TUT-D22 allows.
- **FR-VIS-7**: observations about a child are never shown to guardians, never enter learner progress, outcome metrics or
  reports, and reach telemetry only as counts (LRN-I4, PLT-P1).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `VisionSession` | VIS-I1 | Every published observation is an observable behaviour of the taxonomy with a confidence and a provenance; no interpretation of the child's mind is ever published |
| `VisionSession` | VIS-I2 | No frame is held longer than 2 seconds or written anywhere; its only egress is the call to the disclosed partner |
| Client camera, vision route, child gate, configuration | VIS-P1 | A child's frame is captured or processed only with the gate open, the `vision` scope at the current consent epoch, and a current connection |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| VIS-D1 | The gate is closed for the MVP; the technical PoC uses consented recordings offline; camera input enters the product only through `008`'s experiment (OUT-D6) after MVP acceptance and a passing capability benchmark | "Do not let the multimodal technology determine the product scope" and "introduce vision after proving its incremental educational value" (owner's analysis, 2026-11-27); constitution VII |
| VIS-D2 | Nuance Lab behind an anti-corruption layer; its capabilities are unknown until benchmarked (EVL-I6); a second provider or an on-device model is benchmarked as the alternative | The analysis: "the exact capabilities of Nuance Lab's API would need to be validated"; one partner must not become a single point of failure (constitution IV) |
| VIS-D3 | The observation taxonomy holds observable behaviours only (face present, gaze off screen, hand raised, pointing at screen, object shown with a label from the lesson's word list, speaking visible), each with a confidence and a provenance; no affect, mental-state or trait label exists in the type | "Body language is ambiguous. Looking away does not necessarily mean a student is confused" (owner's analysis); observed evidence and its confidence are kept apart from interpretation (constitution X) |
| VIS-D4 | Frames are ephemeral: memory only, at most 2 seconds and 2 frames a second, downscaled; on-device or in-region processing preferred; never stored; the partner under a data processing agreement without retention | Images of a child and a home are the most sensitive data the product could touch (constitution I) |
| VIS-D5 | Uses, once admitted: (a) "show me" object confirmation in concrete-noun activities (a learning use, measured by OUT-D6); (b) attention cues that may prompt a check-in question (an engagement use). Never: grading, learned words, hints or reveals, reports, safety conclusions, or anything shown to a guardian about the child's behaviour | An uncertain observation may prompt a question, never a judgement (TUT-D22) |
| VIS-D6 | The `vision` consent scope is separate and off by default (`004` FAM-D2); opt-in after a clear notice; a camera indicator on screen; one tap turns it off | Guardians and children stay in control of the camera |
| VIS-D9 | The cue function is pure and its thresholds have no defaults: `min_confidence`, `hold_s` and `max_gap_s` (the longest silence that still counts as the same look-away and as "just now") come from the capability benchmark of the exact partner configuration. An attention cue needs the latest frame to show `gaze_off_screen` at or above `min_confidence`, and every earlier frame of the run to do so too with no two frames more than `max_gap_s` apart, for `hold_s`; a frame with other observations and no qualifying look-away breaks the run. An object cue needs an `object_shown` observation at or above `min_confidence` no older than `max_gap_s`. A cue carries a confidence and times, never a word that names a mind, and the cue types live in `vision.contracts` | An uncertain observation may prompt a question, never a judgement (TUT-D22): a lost frame is not evidence that the look-away went on, a doubtful frame is not evidence of one, and an uncalibrated threshold must not act by accident |

### Success criteria and measurements

- **SC-VIS-1**: a capability benchmark report for Nuance Lab and the alternative, with go or no-go for the vision-gate
  experiment, by the fundraising review (`008` OUT-Q6).
- **SC-VIS-2**: zero frames persisted in the PoC audit (canary images searched for in storage, logs and traces).
- **SC-VIS-3**: every invariant above has its proof and evidence before any code that touches a child's camera is merged;
  mutmut ≥ 90 % on `vision/domain`. Met by the build of 2026-11-28 (scores in plan.md); no code touches a child's camera yet.

## 4. Open questions and pending owner decisions

- **VIS-Q1**: Nuance Lab's actual capabilities (real-time video, frames or clips; which behaviours; latency; on-device or
  cloud; processing region), its API and terms, and a data processing agreement · owner · blocks FR-VIS-5.
- **VIS-Q2**: consented recordings for the PoC (adult actors first; children only with guardians' research consent and the
  owner's word) · owner with legal advice · blocks FR-VIS-5 on children's recordings.
- **VIS-Q3**: the alternative vision provider or on-device model for comparison · owner · blocks nothing in the MVP.
- **VIS-Q4**: the values of the cue configuration (`min_confidence`, `max_gap_s`; `hold_s` is the 5 seconds of scenario 5) and of
  the PoC metrics' parameters (the tolerance and the number of calibration bins) · fixed by the first capability benchmark
  (`007` EVL-I6), not by a default · blocks FR-VIS-6 and the thresholds of FR-VIS-5; until then no cue is made.

## 5. History (newest first)

- **2026-12-03** · VIS-2026-12-03 REMOVED: the room and class mentions · the owner's scope change of 2026-12-03 (`docs/socratic-pivot-2026-12-03.md`: one-on-one only; the classroom program withdrawn) · the relations row for the withdrawn group context is deleted; the gate-closed tripwire no longer scans room modules (they no longer exist) and scans `voice` and `web/` for a camera, a screen or an automatic subscription (`VOICE_CODE_TOKENS`); the gate stays closed and no invariant changes (VIS-P1, VIS-D1 unchanged) · implemented
- **2026-12-03** · VIS-2026-12-02 the golden partner and the import tripwire · convergence tasks T051 to T053 and T055 (no new owner decision, the gate stays
  closed and no invariant is weakened) · the gate-closed tripwire (`tests/unit/vision/test_gate_closed.py`) asserts that no module outside `vision` imports `socratic_ai_tutor.vision` (VIS-D1); `tests/golden/vision_partner.py` is the golden harness's vision partner: three checkers
  (`VIS-I1`, `VIS-I2`, `VIS-P1`, `VISION_AUDITS`) that drive the real `VisionRoute` over `tests/fixtures/vision/partner_payloads.json` and
  canary frames under `malformed_partner_scores`, `partner_outage`, `partner_scope_removed` and a fence, each shown to fail when its invariant
  is broken (`tests/golden/test_vision_partner.py`), and `001`'s adapter has only to register them in `NEIGHBOURS.audits` to close the four
  pinned T1 cells; `mypy` (2 errors in `domain/observation.py`) and `ruff` (16 findings) are at zero, and the context and its four test
  trees are in the gate's `strict` list · implemented
- **2026-11-29** · VIS-2026-11-29 the swap to `004`'s contracts · INTEGRATION 1, the coordinating session's brief (no new owner
  decision; the gate stays closed and no invariant is weakened) · the stand-ins of `application/ports.py` are gone: `ProcessorEntry`,
  `ProcessorPermit` and `ProcessorNotPermitted` are `family.contracts`' (a refusal is an `Exception` and not a `PartnerError`); the
  Nuance client is built through a `ProcessorGuard` and `post_frame` takes the token and asks it for the purpose `vision` (a consent
  with `core` and the disclosure but no `vision` scope sends nothing); `GateReader` has `read()` (the batch's view) and `permit()` (a
  token for one call); the real-gate evidence T022b is done; VIS-D11 (plan.md); invariants.md S-P1.2 strengthened, mutants
  `VIS-P1/mu-8` to `mu-10` added; defects found by the swap and amended in this change: T043 asked `read()` to return the view and
  the token together, which cannot work because a `GateToken` is bound to its transaction and permits nothing once it has ended
  (FAM-P1 S2); the route has to name `ProcessorNotPermitted`, which is no longer a `PartnerError`; obtaining a permit takes time
  that a frame in flight cannot spare (S2.2); · implemented (the route in the voice gateway, its composition with the deployment's
  flag and `001`'s lesson epoch, the real partner and the client are not: T040, T030b, T041)
- **2026-11-28** · VIS-2026-11-28 b two shared-file follow-ups of the build · the coordinating session, from the build's report ·
  `.importlinter` now holds the contract of VIS-I1 S1.4 (T050, type `protected`; see tasks.md for the vacuous first version), and
  the client tripwire of FR-VIS-1 (`tests/unit/vision/test_gate_closed.py`, T034) was narrowed so that a voice client may open the
  microphone: `getUserMedia` is allowed only as a call whose argument is a literal object naming `audio` and not `video`, and every
  other way to a camera stays banned (`enumerateDevices`, `ImageCapture`, `facingMode`, `getVideoTracks`, `getDisplayMedia`,
  `captureStream`, `<video`, the string `'video'`, `camera=(self)`), with tests of the scanner itself; no gate is opened and no
  invariant weakened · done
- **2026-11-28** · VIS-2026-11-28 the technical core built · build task of this session (no new owner decision; no invariant
  weakened; the gate stays closed) · VIS-D9 (the cue function) here, VIS-D10 (the PoC metrics) in plan.md; invariants.md
  amended: S2.1 now has `Expire` run before every `Capture`, `Process` and `Batch` (the build found that a batch that moved time
  on without expiring would leave a frame held longer than two seconds), the tap on the camera indicator forgets the frames
  held, a gate that cannot be read closes the camera, a token read before an event is not applied after it, and a partner call
  lasts no longer than the frame has left of its two seconds; defects found by the evidence and fixed (plan.md); FR-VIS-4
  clarified; VIS-Q4; the code: `vision.domain.{observation,session}`, `vision.application.{ports,route,cues,poc}`,
  `vision.adapters.{nuance,nuance_client}`, `vision.contracts.cues`, with unit, property, integration and contract tests, 14
  curated mutants (all killed) and mutation scores above the thresholds · implemented (the real partner client and its
  response shape, the recordings, the gateway wiring, the client and the cue consumer in `001` are not)
- **2026-11-27** · VIS-2026-11-27 context created · owner request (2026-11-27): "Based on below ChatGPT analysis as
  reference, improve ALL your SpecKit artifacts and analysis accordingly", with "Vision: Nuance Lab's API adds visual
  context (e.g., body language)" and the analysis' "a reliable product should distinguish observed evidence, AI
  interpretation, confidence, educational action"; the context approved by the owner the same day ("Confirm revise all
  the artifacts as that approval") · boundary, model, invariants VIS-I1, VIS-I2 and VIS-P1 with their proofs and evidence,
  decisions VIS-D1 to VIS-D6; the gate stays closed · proposed (no code)
