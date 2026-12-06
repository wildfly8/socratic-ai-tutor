# Context: Vision (visual context, gated)

**Spec**: `specs/010-vision` · **Code**: VIS · **Kind**: bounded context (generic) · **Status**: Draft; gated: nothing of it is in any build; the technical core is built and tested with fakes · **Last amended**: 2026-12-03 c (VIS-2026-12-03 c: the label set, the evidence for adult learners and the PoC recordings' wording built, T061, T062 and T064, and T063 for what T061 moved; before: 2026-12-03 b, VIS-2026-12-03 b: re-read for the Socratic AI Tutor: adult learners, the gate and the vision scope, the owner-only opening, Nuance Lab benchmark-only; VIS-2026-12-03: REMOVED the room and class mentions; VIS-2026-12-02: the voice tripwire and the golden partner)

## 1. Boundary

- **Purpose**: The camera as an optional source of *observations*, never of conclusions. The owner's strategy names a
  vision partner, Nuance Lab, whose API "adds visual context (e.g., body language) for more natural interaction". This
  context holds the partner's anti-corruption layer, the only language in which a visual observation may be expressed
  (observable behaviours with a confidence and a provenance, no mental-state labels), the rules that keep a learner's images
  ephemeral, and the gate that keeps all of it out of the product until a capability benchmark and a value experiment
  pass. Nuance Lab stays a gated, **benchmark-only** partner (the owner's decision of 2026-12-03): in the first release it is
  the technical PoC on consented recordings only, and nothing touches a learner's camera. The learners are adults, who consent
  for themselves, and minors, whose guardian consents (`004`).
- **In scope**: the `VisionSession` aggregate (in memory, one per session connection): gate and scope state, the frame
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
| Frame | One downscaled camera image of a learner, held in memory only (VIS-I2) |
| Observation | A statement about what the camera saw: an observable-behaviour kind, a calibrated confidence, the partner and model version, and the frame time |
| Observable behaviour | The closed taxonomy of VIS-D3: `face_present`, `gaze_off_screen`, `hand_raised`, `pointing_at_screen`, `object_shown(label)` (a label from a closed list that the session is given; none exists until the owner decides, VIS-Q5), `speaking_visible` |
| Interpretation | A claim about the learner's mind (confused, bored, sad, attentive, frustrated, clever). It does not exist in this context's language: the partner may return one, the anti-corruption layer drops it (VIS-I1) |
| Cue | What `001` may receive after the gate opens: `attention_check_suggested` or `object_shown(label)`, each with its confidence |
| Gate | The per-deployment flag, changed only by the owner's deploy (the owner's word, AGENTS.md), that allows any camera processing; closed in every build |
| Capability benchmark | `007-evaluation`'s evidence-bound record that a partner configuration meets measured thresholds on a frozen dataset (EVL-I6) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Supplier, only after the gate opens: cues that may make the policy prefer a check-in question, and nothing else (TUT-D22); no relation in any build while the gate is closed | `vision.contracts` (`AttentionCheckSuggested`, `ObjectShown`: built, imported by no other context while the gate is closed) |
| `004-family` | Customer of the `vision` scope check for every frame batch (VIS-P1) and of the processor disclosure (FAM-P2): the learner gate's token is read for each batch and for each partner call (VIS-D11), and the partner's client is built through a `ProcessorGuard`; the adult learner grants the scope for themselves and a minor's guardian for the minor | `family.contracts.LearnerGate`, `GateToken`, `ProcessorEntry`, `ProcessorGuard`, `ProcessorNotPermitted` (renamed from `ChildGate` by the mechanical rename of 2026-12-06) |
| `007-evaluation` | Supplier of the PoC runs that capability benchmarks are computed from, and of recorded partner payloads for the T1 scenarios GS-VIS | `evaluation.contracts.CapabilityBenchmark` |
| `008-outcomes` | Downstream, conformist to the vision-gate decision of OUT-D6; supplier of the instrumented activities for that experiment, after the pilot's acceptance | `outcomes.contracts.VisionGate` (planned) |
| `006-voice` | None, by design: the voice connection carries audio only and this context's tripwire scans `voice` and `web/` for a camera, a screen or an automatic subscription | `tests/unit/vision/test_gate_closed.py` |
| `009-platform` | Customer of deploy, configuration (the gate flag, changed only by the owner's deploy), the processor registry and telemetry | `platform.config`, `platform.processors` |
| Nuance Lab (outside) | Anti-corruption layer for a gated, benchmark-only partner: partner payloads are translated into observations of the taxonomy; everything else is dropped and counted | `vision.adapters.nuance` |

## 3. Current model (as of 2026-12-03 c)

Approved by the owner as a specification (2026-11-27); **re-read for the Socratic AI Tutor (VIS-2026-12-03 b)** on the owner's instructions of
2026-12-03: the learners are adults, who consent for themselves, and minors, whose guardian consents (`004`); the camera stays gated, nothing of
it is in any build and the owner alone opens it (AGENTS.md); Nuance Lab stays a benchmark-only partner. The code followed on 2026-12-03 c (VIS-2026-12-03 c, T061, T062 and T064, and T063 for what T061 moved): the label set of `object_shown`, the evidence for adult learners and the wording of the PoC recordings; nothing else changed.
Built (VIS-2026-11-28), tested with fakes of every neighbour: the `VisionSession` aggregate and the observation language, the vision route
(batches, events, ephemeral frames, partner calls), the Nuance Lab anti-corruption layer over an injected transport, the pure cue function and
its contract types, and the PoC harness's metrics and runner over a port. Since VIS-2026-11-29 the neighbour types are `004`'s own: the partner
is called through a `ProcessorGuard` with the learner's `GateToken` and the purpose `vision`, a `GateReader` over `LearnerGate.token` gives the
route the view of each batch and a permit for each partner call (VIS-D11), and the capture guard has been run against `004`'s real gate on
PostgreSQL. The gate is closed: nothing of it is wired into the voice gateway, no client asks for the camera, and no frame, recording or real
partner has been touched. The code's identifiers follow the prose since the mechanical rename of 2026-12-06 (`LearnerGate`, `learner_id`, `session_epoch`: T060); the label
set of `object_shown` is `labels`, the closed list the session is given, empty until the owner answers VIS-Q5 (T061); `plan.md` ("As planned") and tasks
T065 says what remains. Not built, and why, is in [plan.md](./plan.md)
("As built and measurements").

### User scenarios and acceptance

1. **The partner's claims are measured (PoC, P1 for the technical track).** Consented recordings (adult actors, or adult volunteers with their
   own research consent, first; a minor's only with the guardian's research consent and the owner's word, VIS-Q2) run through Nuance Lab's API in
   the harness; for each behaviour kind, precision and recall against human labels, latency per frame, the modes supported (real-time stream,
   frames, clips) and the processing region become capability benchmarks (`007` EVL-I6). Sending a recording to the partner is the owner's word
   only (AGENTS.md). GS-VIS-01.
2. **A mental-state label never crosses the boundary (P1).** The partner returns "confused: 0.81": the anti-corruption
   layer drops it; only observable behaviours with their confidence and provenance are published. `VIS-I1`; GS-VIS-01.
3. **Frames do not persist (P1).** A frame lives in memory for at most 2 seconds, goes only to the disclosed partner
   endpoint, and is never written, logged or traced. `VIS-I2`; GS-VIS-02.
4. **Without the gate and the scope, no camera (P1).** With the gate closed, or without the `vision` scope, the camera is
   not opened; an adult learner's own consent never opens it while the gate is closed, because the gate is the owner's; removing the scope
   mid-session, by the learner or by a minor's guardian, stops processing before the next frame batch. `VIS-P1`; GS-VIS-02.
5. **After the gate (P3).** A `gaze_off_screen` observation held for 5 seconds above the calibrated confidence may make the
   next move a short check-in question ("Are you still with me?"); it never changes the scaffold ladder, the explanation, the evidence of
   understanding or reports (`001` TUT-D22).

### Edge cases

- Another person is in the frame (a household member, a colleague behind an adult learner): the closed taxonomy publishes no identity, count
  or description of a person (`face_present` is a confidence and nothing more) and frames are ephemeral and never stored (VIS-I1, VIS-I2); whether
  the notice must mention bystanders, and whether the camera may be offered at all in a shared space, is VIS-Q6.
- The learner withdraws the camera consent mid-session (an adult for themselves, a guardian for a minor): the next batch re-reads the gate and
  processing stops; a frame captured in the window is dropped before any partner call (VIS-P1).
- A guardian's consent for a minor is not the adult's own: whether it ends when the learner becomes an adult is `004`'s (and `009` PLT-Q19); the
  safe default is that the camera stays off until the adult consents for themselves (VIS-P1 (b)).
- The partner returns an interpretation (a label that names a mind) or a malformed score: dropped and counted, never published (VIS-I1).
- The partner is slow or down: the frame is not retried and leaves the buffer; the camera may stay on, which wastes a call and leaks nothing
  (VIS-I2).
- The partner changes its region or its model: the adapter's endpoint no longer matches its registry entry, and the process stops at startup
  (`009` PLT-D13).
- No label list exists for `object_shown` (the vocabulary design's list is withdrawn): `translate` drops every object detection and no object cue
  is made (VIS-Q5).

### Requirements

- **FR-VIS-1**: the gate is a per-deployment configuration flag changed only by the owner's deploy; it is closed in every
  build, where the client never requests camera permission and the gateway has no vision route (VIS-D1).
- **FR-VIS-2**: observations use only the taxonomy of VIS-D3, each with a calibrated confidence, the partner and model
  version and the frame time; the anti-corruption layer drops every partner output outside it (VIS-I1).
- **FR-VIS-3**: frames are captured at most twice a second, downscaled, held in memory for at most 2 seconds, sent only to
  the processor entry disclosed to the learner (and, for a minor, to the guardian: `004` FAM-P2), and never stored, logged, traced or sent to a
  language model (VIS-I2).
- **FR-VIS-4**: capture only while the gate is open, the learner's consent includes `vision` at the current consent epoch
  and the connection's session epoch is current (`001` TUT-I2); the screen shows a camera indicator, and one tap turns the camera off and
  forgets the frames held, so that nothing captured before the tap is sent after it (VIS-P1, VIS-D6).
- **FR-VIS-5**: the PoC harness runs offline on consented recordings and produces capability benchmarks per behaviour kind
  (precision, recall, confidence calibration), latency, modes, processing region and terms (VIS-D2).
- **FR-VIS-6**: after the gate opens, cues to `001` are limited to `attention_check_suggested` and `object_shown(label)`
  with confidences, used only as TUT-D22 allows. The object cue needs a closed label list that no longer exists (VIS-Q5), so until the owner
  decides, only the attention cue is possible.
- **FR-VIS-7**: observations about a learner are never shown to anyone (a minor's guardian included), never enter learner progress, outcome
  metrics or reports, and reach telemetry only as counts (LRN-I4, PLT-P1).
- **FR-VIS-8** (new 2026-12-03 b): the opening of the gate, the admission of an age band to the camera and the sending of any recording or
  frame to a partner are each the owner's word, per deployment and per run (AGENTS.md); nothing in this context opens, admits or sends on
  its own.

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `VisionSession` | VIS-I1 | Every published observation is an observable behaviour of the taxonomy with a confidence and a provenance; no interpretation of the learner's mind is ever published |
| `VisionSession` | VIS-I2 | No frame is held longer than 2 seconds or written anywhere; its only egress is the call to the disclosed partner |
| Client camera, vision route, learner gate, configuration | VIS-P1 | A learner's frame is captured or processed only with the gate open, the `vision` scope at the current consent epoch, and a current connection |

Proofs and evidence: [invariants.md](./invariants.md). All three are re-read for adult learners in VIS-2026-12-03 b: their ids,
strengthenings and curated mutants are kept.

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| VIS-D1 | The gate is closed in every build; the technical PoC uses consented recordings offline; camera input enters the product only through `008`'s experiment (OUT-D6) after the pilot's acceptance and a passing capability benchmark, and the gate is opened only by the owner, per deployment (AGENTS.md) (amended VIS-2026-12-03 b: the owner-only opening, the pilot's acceptance) | "Do not let the multimodal technology determine the product scope" and "introduce vision after proving its incremental educational value" (owner's analysis, 2026-11-27); constitution VII |
| VIS-D2 | Nuance Lab behind an anti-corruption layer, a gated, **benchmark-only** partner (the owner's decision of 2026-12-03: no learner's frame goes to it, and it is measured on consented recordings only); its capabilities are unknown until benchmarked (EVL-I6); a second provider or an on-device model is benchmarked as the alternative | The analysis: "the exact capabilities of Nuance Lab's API would need to be validated"; one partner must not become a single point of failure (constitution IV) |
| VIS-D3 | The observation taxonomy holds observable behaviours only (face present, gaze off screen, hand raised, pointing at screen, object shown with a label from a closed list that the session is given, speaking visible), each with a confidence and a provenance; no affect, mental-state or trait label exists in the type. The earlier design's list for `object_shown` (the lesson's words) is withdrawn with the vocabulary design and no replacement exists (VIS-Q5): the closed list is empty, so every object detection is dropped (amended VIS-2026-12-03 b) | "Body language is ambiguous. Looking away does not necessarily mean a student is confused" (owner's analysis); observed evidence and its confidence are kept apart from interpretation (constitution X) |
| VIS-D4 | Frames are ephemeral: memory only, at most 2 seconds and 2 frames a second, downscaled; on-device processing preferred, otherwise in a disclosed region; never stored; the partner under a data processing agreement without retention | Images of a learner and their surroundings (a home, an office, other people) are among the most sensitive data the product could touch (constitution I) |
| VIS-D5 | Uses, once admitted: (a) **withdrawn 2026-12-03**: "show me" object confirmation in concrete-noun activities, which belonged to the vocabulary design; a replacement learning use, if any, is VIS-Q5; (b) attention cues that may prompt a check-in question (an engagement use), measured by OUT-D6. Never: grading, evidence of understanding, scaffold or explanation decisions, reports, safety conclusions, or anything shown to anyone about the learner's behaviour | An uncertain observation may prompt a question, never a judgement (TUT-D22) |
| VIS-D6 | The `vision` consent scope is separate and off by default (`004` FAM-D2): an adult learner grants it for themselves, the guardian of a minor for the minor; opt-in after a clear notice; a camera indicator on screen; one tap turns it off. An adult's own consent never opens the camera while the gate is closed (the gate is the owner's, VIS-D1), and whether a minor is ever offered the camera is the owner's (VIS-Q5) (amended VIS-2026-12-03 b) | Learners, and the guardians of minors, stay in control of the camera |
| VIS-D9 | The cue function is pure and its thresholds have no defaults: `min_confidence`, `hold_s` and `max_gap_s` (the longest silence that still counts as the same look-away and as "just now") come from the capability benchmark of the exact partner configuration. An attention cue needs the latest frame to show `gaze_off_screen` at or above `min_confidence`, and every earlier frame of the run to do so too with no two frames more than `max_gap_s` apart, for `hold_s`; a frame with other observations and no qualifying look-away breaks the run. An object cue needs an `object_shown` observation at or above `min_confidence` no older than `max_gap_s`. A cue carries a confidence and times, never a word that names a mind, and the cue types live in `vision.contracts` | An uncertain observation may prompt a question, never a judgement (TUT-D22): a lost frame is not evidence that the look-away went on, a doubtful frame is not evidence of one, and an uncalibrated threshold must not act by accident |

### Success criteria and measurements

- **SC-VIS-1**: a capability benchmark report for Nuance Lab and the alternative, with go or no-go for the vision-gate
  experiment, by the time `008`'s vision-gate decision is due (OUT-D6).
- **SC-VIS-2**: zero frames persisted in the PoC audit (canary images searched for in storage, logs and traces).
- **SC-VIS-3**: every invariant above has its proof and evidence before any code that touches a learner's camera is merged;
  mutmut ≥ 90 % on `vision/domain`. Met by the build of 2026-11-28 (scores in plan.md); no code touches a learner's camera yet.

## 4. Open questions and pending owner decisions

- **VIS-Q1**: Nuance Lab's actual capabilities (real-time video, frames or clips; which behaviours; latency; on-device or
  cloud; processing region), its API and terms, and a data processing agreement · owner · blocks FR-VIS-5.
- **VIS-Q2**: consented recordings for the PoC (adult actors, or adult volunteers with their own research consent, first; a minor's only
  with the guardian's research consent and the owner's word), and where they are stored and in which region · owner with legal advice · blocks
  FR-VIS-5 on minors' recordings and on any recording until the place is named.
- **VIS-Q3**: the alternative vision provider or on-device model for comparison · owner · blocks nothing in the first release.
- **VIS-Q4**: the values of the cue configuration (`min_confidence`, `max_gap_s`; `hold_s` is the 5 seconds of scenario 5) and of
  the PoC metrics' parameters (the tolerance and the number of calibration bins) · fixed by the first capability benchmark
  (`007` EVL-I6), not by a default · blocks FR-VIS-6 and the thresholds of FR-VIS-5; until then no cue is made.
- **VIS-Q5** (new 2026-12-03 b): what, if anything, a learner may show to the camera now that the vocabulary design's "show me" is withdrawn
  (the closed label list of `object_shown`, the activity and its measure in `008`), and whether the camera is ever offered to minors · owner,
  with `008`'s experiment · blocks the label list, FR-VIS-6's object cue and any admission of an age band. The safe default: no label exists, no
  object cue is made, and no age band is admitted while the gate is closed.
- **VIS-Q6** (new 2026-12-03 b): bystanders: the frame of an adult learner's camera may show other people (a household member, a colleague):
  the notice, the law of the learner's jurisdiction, and whether the camera may be offered at all in a shared space · owner with legal advice ·
  blocks any opening of the gate. The safe default: the gate stays closed.

## 5. History (newest first)

- **2026-12-06** · the voice tripwire allows one literal · the owner approved (by answer, 2026-12-05 Pacific) that the scan of the voice code in `tests/unit/vision/test_gate_closed.py` lets exactly `auto_subscribe=False` pass, the SDK keyword that switches the automatic subscription off in the LiveKit wrapper (`006` VOX-D26); any other use of `auto_subscribe`, `autoSubscribe`, a camera, a screen or a video frame still fails, a second test requires the wrapper to carry the literal, and a mutation to `True` fails both. The gate stays shut.
- **2026-12-03** · VIS-2026-12-03 c the label set, the evidence for adult learners and the PoC recordings' wording built · tasks T061, T062 and T064 of
  the redefinition of 2026-12-03 b, and T063 for what T061 moved, in the wave's brief (no new owner decision) · **Built**: `word_list` is `labels` in `translate`,
  `VisionSession`, the route and the PoC harness, empty by default, so that until the owner answers VIS-Q5 every object detection is dropped and
  counted and no object observation and no object cue exists (the harness's human-marked intervals are `intervals` now, so that `labels` means
  one thing); the evidence of VIS-P1 gained the unit tests "a learner's own `vision` consent with the gate closed captures nothing" and "consent
  withdrawn by the learner or by a minor's guardian stops the next batch", and the real-gate integration tests run for a minor's guardian and for an
  adult for themselves and name both cases; the docstring of `RecordingSource` says adult actors or adult volunteers with their own research consent
  first, a minor's only with the guardian's consent and the owner's word, where they are kept and in which region the owner's, and nothing run ·
  **Not changed**: VIS-I1, VIS-I2, VIS-P1 and FR-VIS-8 (statements and identifiers; no invariant weakened), the 17 curated mutants (3, 4 and 10, all
  killed; `VIS-I1/mu-1` re-made because its context line moved), the gate (closed in every build: nothing was opened, wired or sent, and no image of a
  real person was added) · **Open**: T065, VIS-Q1 to VIS-Q6 · implemented
- **2026-12-06** · VIS-2026-12-06 the mechanical rename (T060, T063) · the owner's approval of the rename `child_*` to `learner_*` (`004` T136) · `ChildGate` is `LearnerGate`, `child_id` is `learner_id` and `lesson_epoch` is `session_epoch` in `domain/session.py`, `adapters/family_gate.py` and the tests; no behaviour changes; `VIS-P1/mu-2` and `mu-3` were re-made for `session_epoch`; the gate stays closed and no invariant changes · implemented
- **2026-12-03** · VIS-2026-12-03 b re-read for the Socratic AI Tutor · the owner's instructions of 2026-12-03
  (`docs/socratic-pivot-2026-12-03.md`, decision 5: "The vision partner (Nuance Lab) stays as a gated, benchmark-only partner; the camera gate
  stays closed"; `docs/socratic-redefinition-brief.md`, section 6: this context is unchanged apart from names; the learners are adults, who
  consent for themselves, and minors, whose guardian consents) · **Re-read for adult learners; no invariant weakened and no curated mutant added
  or removed**: VIS-I1 (unchanged in meaning; the label list of `object_shown` is the session's closed list, empty until VIS-Q5), VIS-I2
  (unchanged: a frame of an adult or of a minor is as ephemeral, and other people in the frame are a reason it matters, VIS-Q6) and VIS-P1
  (conjunct (b) is the learner's own consent for an adult and the guardian's for a minor; an adult's own consent never opens the camera while the
  gate is closed; the gate's opening is the owner's); the mutants `VIS-I1/mu-1` to `mu-3`, `VIS-I2/mu-1` to `mu-4` and `VIS-P1/mu-1` to `mu-10`
  are kept; `VIS-P1/mu-2` (the tablet) and `mu-8` (the lesson's purpose) are reworded, and every patch that the mechanical rename of the learner's gate and epoch stopped applying was re-made (T063, 2026-12-06) ·
  **Withdrawn**: the vocabulary design's "show me" object confirmation in concrete-noun activities (VIS-D5 (a)) and the lesson's word list as
  the label set (VIS-D3); the five-year-old wording; the consented recordings "stored in Korea" (VIS-D7); "the fundraising review" in the success
  criteria and the January 2027 MVP in the purpose · **Added**: FR-VIS-8 (the owner-only opening, admission and sending), the edge cases of
  section 3, VIS-Q5 and VIS-Q6, tasks T060 to T065; VIS-D1 to VIS-D7 amended in words · **Not changed**: the gate (closed, in every build) and
  any code, test, fixture or mutant patch; the code then kept `ChildGate`, `child_id`, `lesson_epoch` and `word_list`, which the mechanical change of 2026-12-06
  renamed (`learner_*`, `session_epoch`), so this spec says "learner" in prose and names the code where it names code · proposed (specs only)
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
