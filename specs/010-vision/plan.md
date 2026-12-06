# Plan: Vision (gated)

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-03 b (VIS-2026-12-03 b: re-read for the Socratic AI Tutor; before: VIS-2026-12-03: REMOVED the room mentions; VIS-2026-12-02: the golden partner)

## Decisions in force

Domain decisions VIS-D1 to VIS-D6 and VIS-D9 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| VIS-D7 | The PoC harness is a batch runner (`python -m socratic_ai_tutor.vision.poc`) over a manifest of consented recordings (adult actors, or adult volunteers with their own research consent, first) stored outside the repository in a place and a region the owner names (VIS-Q2, amended VIS-2026-12-03 b); it calls the partner through `vision.adapters.nuance` under a processor entry (FAM-P2) and writes only metrics to `007`'s capability benchmarks | The technical track needs evidence, not a product path; no frame or label of a person is kept |
| VIS-D8 | When the gate opens, vision runs as a route of the voice gateway process (`006`), with its own `VisionSession` per connection; no new service | One real-time process, one place for frames (constitution IX) |
| VIS-D11 | A partner call takes its permit from the gate, for the length of that call: `GateReader` has `read()`, the view of a batch (a transaction of the gate's own that ends at once, no lock left), and `permit()`, a block in which the gate's transaction stays open and holds the learner's gate row shared; the token of a batch is not kept, because a `GateToken` is bound to its transaction and permits nothing once it has ended (FAM-P1 S2). `ProcessorGuard.call(token, VISION, send)` runs in the block, so a revocation, which takes the row exclusively, is ordered after the call (at most two seconds: the frame's own life bounds it) and the call that follows says no. Obtaining the permit is inside the frame's two seconds, and a call that cannot obtain one sends nothing and closes the camera | `004` T043 asked `read()` to return the view and the token together, which hands the adapter a token whose transaction is over; holding the share lock from one batch to the next would keep every `FOR UPDATE` writer of the gate (the session's close, an unsafe response) waiting for the camera; a check followed by a send outside the transaction leaves a frame in flight after the revocation. The other adapters of the vision context take the token as the contract says |
| VIS-D10 | The PoC harness's metrics are pure functions whose definitions are written once (the docstring of `application/poc.py`) and frozen with their parameters in the capability benchmark: per behaviour, precision (true positives over predictions) and recall (labelled intervals found over intervals), where a prediction is a true positive if it falls in a labelled interval of the same behaviour and word in the same recording widened by a tolerance; calibration in equal bins with the expected calibration error; nearest-rank latency percentiles over the frames the partner answered, and a separate summary for the frames it failed on; a share without a denominator is `None`. `tolerance_s` and the number of bins have no defaults. The runner takes recordings from a `RecordingSource` port, offers each frame once and never again, and stops when the consent does not permit the partner; the command line of VIS-D7 is not built | A benchmark is as good as its definitions: written once, tested on invented data, carried with the result (EVL-I6); a measurement taken under a consent that does not permit the partner is not evidence, and only the owner may share a recording with a partner (AGENTS.md) |

## How the code realises the spec

```text
src/socratic_ai_tutor/vision/                 # the technical PoC core; no route in any build, nothing imports it (VIS-D1)
├── domain/observation.py              # ObservationKind (closed enumeration), Provenance, Observation, translate (VIS-I1)
├── domain/session.py                  # VisionSession: the capture guard, the frame buffer, publish; effects (VIS-I1, VIS-I2, VIS-P1)
├── application/ports.py               # PartnerPort, GateReader (read, permit), CameraPort, typed failures; 004's types are family.contracts
├── application/route.py               # VisionRoute: batches, events, the frames' pixels, partner calls (VIS-D8)
├── application/cues.py                # the pure cue function and CueConfig (FR-VIS-6, VIS-D9)
├── application/poc.py                 # the offline harness: metrics (pure) and a runner over a RecordingSource port (VIS-D7, VIS-D10)
├── adapters/nuance.py                 # the anti-corruption layer: ENTRY (a family ProcessorEntry), nuance_adapter, neutral shape (VIS-I1 S1.4)
├── adapters/nuance_client.py          # the injected transport with a timeout, built through a ProcessorGuard; only nuance.py imports it
├── adapters/family_gate.py            # FamilyGateReader: the GateReader over family.contracts.LearnerGate (view, permit per call; VIS-D11)
└── contracts/cues.py                  # AttentionCheckSuggested, ObjectShown: what 001 may import once the gate opens
tests/{unit,property,integration,contract}/vision, tests/fixtures/vision, tests/mutants/VIS-*
```

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: none (metrics in `evaluation`) · **Testing**: pytest, Hypothesis (payload
generators, the session state machine, protocol interleavings with revocations), mutmut (≥ 90 % on `vision/domain`),
canary-image audits · **Constraints**: no image or derived pixel data outside memory; observations never leave the
tutoring service except as counts

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| VIS-I1 | `observation.py` `translate`, `session.py` `publish` | partner payloads of every shape, against a reference translation | `mu-1`…`mu-3` | recorded response shapes through the adapter and the route; import scan | — |
| VIS-I2 | `session.py` `expire`, buffer, `process`; `route.py` pixel store and call bound | buffers with random ages, partner outages | `mu-1`…`mu-4` | canary frames in process (files, logs, output, route state); outages; container audit later | — |
| VIS-P1 | `session.py` guard and events; `route.py` `tick`, `on_event` | gate, consent, epochs, camera, batches, one failing conjunct at a time | `mu-1`…`mu-10` | revocation, scope, gate and fence racing frames through the route; PostgreSQL with `004`'s real gate (T022b, done); the client camera test later (T041) | SHOULD (stream mode) |

## Constitution check

- [x] A learner's images never stored; a separate `vision` scope off by default (an adult's own, a minor's guardian's); frames only to a disclosed processor (I)
- [x] Context created on the owner's request of 2026-11-27 ("improve ALL your SpecKit artifacts"), approved by the owner
  the same day, inside its boundary; re-read on the owner's instructions of 2026-12-03 (II)
- [x] Every invariant has its proof and evidence plan before any code touches a learner's camera (III)
- [x] The partner behind an anti-corruption layer with an alternative benchmarked; cues cannot decide moves (IV)
- [x] Nothing persisted; a restart is Init (V)
- [x] Capability benchmarks (PoC evaluation) and GS-VIS scenarios (VI)
- [x] The gate is closed; camera input enters only after `008`'s experiment (VII)
- [x] Observations reach telemetry only as counts (VIII)
- [x] No new service; a route of the voice gateway when admitted (IX)
- [x] Observations are evidence with a confidence, never interpretations or facts about the learner (X)

## As planned: the redefinition (2026-12-03 b)

No code, test, fixture or mutant patch changes with this amendment (specs only), and the gate stays closed. What the code changes, in what order,
spec first and with the gate green:

| Area | Today | Becomes | Task |
|---|---|---|---|
| Names (done 2026-12-06) | `ChildGate`, `child_id`, `lesson_epoch`; docstrings about the learner and the guardian | `LearnerGate`, `learner_id` and `session_epoch`, with the mechanical rename (`004`'s gate, `001`'s epoch); no behaviour changes | T060 |
| Label set of `object_shown` | `word_list: frozenset[str]` in `domain/observation.py`, `domain/session.py`, `application/route.py` and `application/poc.py`; the test "an object is shown only if it is a word of the lesson" | `labels`: the closed list the session is given, empty until the owner answers VIS-Q5; an empty list drops every object detection and makes no object cue; the test is renamed and an empty-list case added | T061 (built 2026-12-03 c) |
| Evidence of VIS-I1, VIS-I2, VIS-P1 | written for a learner and a guardian | re-read for adult learners: an adult's own consent with the gate closed captures nothing; consent withdrawn by the learner or by a minor's guardian stops the next batch; synthetic data only | T062 (built 2026-12-03 c) |
| Curated mutants | patches (3, 4 and 10 of them) | those that the rename or the label set stopped applying are re-made with `tools/make_mutant.py`; the counts stay | T063 (done: `VIS-I1/mu-1` on 2026-12-03 c; `VIS-P1/mu-2` and `mu-3` on 2026-12-06) |
| PoC recordings | `RecordingSource`'s docstring: "adult actors first; learners only with guardians' research consent" | adult actors or adult volunteers with their own research consent first, a minor's only with the guardian's consent and the owner's word; the place and region are the owner's (VIS-Q2); nothing is run | T064 (built 2026-12-03 c) |
| Gate tripwire | `VOICE_CODE_TOKENS` scan `voice` and `web/` for a camera, a screen or an automatic subscription | unchanged; re-read if the redesigned talk screen (`006`) adds a module; amending it needs the owner's word | T065 |

## As built and measurements (newest first)

- **2026-12-06** (VIS-2026-12-06), T060 and T063: the mechanical rename in `vision` (`LearnerGate`, `learner_id`, `session_epoch`); no behaviour changes; the
  curated patches `VIS-P1/mu-2` and `mu-3` were re-made; the gate stays closed.
- **2026-12-03 c** (VIS-2026-12-03 c), T061, T062 and T064 built, and T063 for what T061 moved (T060, the mechanical rename, and T065 are not part of
  it). The gate stays closed: nothing was opened, wired or sent, and no frame, recording or image of a person was added. *Built*: `labels` for
  `word_list` in `domain/observation.py` (`translate(payload, *, labels=frozenset())`), `domain/session.py` (`VisionSession.labels`),
  `application/route.py` and `application/poc.py` (`run_poc(..., labels=frozenset(), intervals=...)`: what people marked in a recording is
  `intervals` now), empty by default, so that until VIS-Q5 is answered every object detection is dropped and counted and no object observation and
  no object cue exists, tested at every tier; the docstrings and comments of the context say "learner" and "account holder" where they said the learner
  and the guardian (the identifiers followed in T060, 2026-12-06); `tests/unit/vision/test_capture_guard.py` (new, 32 tests) and the real-gate tests, which run for
  both holders of the consent (46 tests, in memory and on PostgreSQL 16), name the two cases of T062. *Measured on 2026-12-03 c*:
  `tests/{unit,property,integration,contract}/vision` **670 passed in about 30 seconds** (572 on 2026-12-03 b: 315, 91, 129 and 37; now 375, 92, 166
  and 37); the tests marked as evidence: VIS-I1 128, VIS-I2 46 and VIS-P1 194 (94, 36 and 136 on 2026-11-29). The 17 curated mutants (3, 4 and 10) are
  all KILLED, each by its own invariant's tests: `VIS-I1/mu-1` was re-made with `tools/make_mutant.py` (its context line, the comment of
  `OBJECT_SHOWN`, moved with the label set; the same defect) and the other 16 apply as they were. The run is `tools/run_mutants.py`'s own logic
  without `tests/golden/test_vision_partner.py`, which cannot be imported today (`tutoring`'s golden harness imports `PublishedItem` from
  `curriculum.contracts`, which another context's work in progress has not provided yet); its three checkers `vis_i1`, `vis_i2` and `vis_p1` were
  driven directly and hold, and the plain command is to be run as it is when that module collects. `mutmut` on `vision/domain` and
  `vision/application`, from a fresh working copy: domain 353 of 354 (99.7 %), application 680 of 686 (99.1 %). The seven survivors are the four
  equivalent mutants of 2026-11-28 (the route's ticket counter and its floor, `<=` for `<` in `tick`, `and` for `or` in the anti-corruption layer) and
  three more that account for the 686 against 683 mutants and are equivalent too: `strict` of `zip(predictions, hits, strict=True)` in the PoC's
  `_kind_metrics`, where `hits` has one entry per prediction by construction, so `strict` can never raise. `python3 tools/check_invariants.py --code
  --only VIS`: every VIS patch applies and every marker is present (seen in a copy of the tree, because the checker's artifact stage stops in the
  real one on a decision that another context's `specs/003-curriculum/spec.md` refers to and does not define yet, before it reaches ours). Lint: mypy 0 (16 source
  files, strict domain), ruff 0 in `src/socratic_ai_tutor/vision` and its test trees, `lint-imports` 9 kept and 0 broken. `tests/unit/vision/test_gate_closed.py`
  (T065, only re-run, not started) 28 passed against the tree as it is. *Not built, and why* (as of 2026-12-03 c; T060 and T063 were done on 2026-12-06): T065, and what the entries below list as not built (all of it behind the owner's
  word).

- **2026-12-03 b** (VIS-2026-12-03 b), re-read for adult learners: no code changed. Run on 2026-12-03 b: `tests/{unit,property,integration,contract}/vision`, **572 passed in 20 seconds** (559 on 2026-11-29; the real-gate tests ran on PostgreSQL 16); the gate's `ruff` step reports no finding under `src/socratic_ai_tutor/vision` or its test trees. Nothing else was re-run, so the curated-mutant results and the mutation scores below stand as measured on 2026-11-29 and 2026-12-03, and the code still names `LearnerGate`, `learner_id`, `lesson_epoch` and `word_list`.

- **2026-12-03** (VIS-2026-12-02), convergence T051 to T053: `tests/unit/vision/test_gate_closed.py` scans `voice` and `web/` for a camera and has the test that no module outside `vision` imports it. `tests/golden/vision_partner.py`: the checkers
  `vis_i1`, `vis_i2`, `vis_p1` over `VisionRoute` (a thread of their own when called from the harness's running loop), the log tap and
  the canary walk of the route's state; `VISION_AUDITS` is what the integration step registers (`NEIGHBOURS.audits.update(VISION_AUDITS)`),
  and `tests/golden/test_vision_partner.py` shows the four T1 cells pass with it and each checker fails under a broken invariant (a
  frame age of 60 s, a mental state mapped to an observation, a canary logged, pixels kept, an event ignored). Lint: mypy 0 (strict
  domain), ruff 0 in `src/socratic_ai_tutor/vision` and its test trees; the records are deleted and the paths are in `strict`.
- **2026-11-29** (VIS-2026-11-29), the swap to `004`'s contracts (INTEGRATION 1, T043, T022b): `application/ports.py` has no stand-in
  left (`ProcessorEntry`, `ProcessorPermit` and `ProcessorNotPermitted` are `family.contracts`' own; the last is an `Exception`, not
  a `PartnerError`); `adapters/nuance.py` (`ENTRY` a `ProcessorEntry`, `nuance_adapter`), `adapters/nuance_client.py` (built with a
  `ProcessorGuard`, `post_frame(frame, *, permit)`, the purpose `vision`) and the new `adapters/family_gate.py` (`FamilyGateReader`:
  the `GateView` from `LearnerGate.token`, and `permit()`, a token whose transaction is held open for one call: VIS-D11); the route
  takes a permit per call and no longer holds one, and names `ProcessorNotPermitted` and `GateUnavailable` where it handles a failed
  call. The gate stays closed: nothing is wired into the voice gateway (`tests/unit/vision/test_gate_closed.py` unchanged and green).
  **559 tests** in `tests/{unit,property,integration,contract}/vision` (302, 91, 129 and 37; 471 before); the tests marked as
  evidence: VIS-I1 94, VIS-I2 36, VIS-P1 136 (75 before; the real-gate tests run twice, in memory and on a throwaway PostgreSQL 16,
  which is skipped where it is not installed and in mutation runs); the scan of `tests/integration/family/
  test_processor_disclosure.py` is clean with an empty `PENDING`. `tools/run_mutants.py`: the 17 curated mutants (the 14 of before, of
  which `VIS-I2/mu-1`, `mu-4` and `VIS-I1/mu-3` were rewritten because the code they patch changed, and `VIS-P1/mu-8`, `mu-9`,
  `mu-10` added for the defects below) are all KILLED. `mutmut` on `vision/domain` and `vision/application`: domain 350 of 351
  (99.7 %), application 680 of 683 (99.6 %) after the survivor of the first run, `gate_failures` counted by `=` instead of `+=` in
  the new branch, became a test (two failures are counted twice); the four that remain are the equivalent mutants of the build of
  2026-11-28 (the route's ticket counter and floor, `<=` for `<` in `tick`, and `and` for `or` in the anti-corruption layer).
  *Defects found by the swap, fixed, each with a test*: (1) T043 asked the gate reader to return the view and the token together,
  but a `GateToken` is bound to its transaction and permits nothing after it ends: a route that kept the token of its last batch
  would have refused every frame in production (VIS-D11: the permit is read for the call, in a transaction held for it); (2)
  `ProcessorGuard.call` asks `token.permits(entry, purpose)` with two arguments, which the one-argument `ProcessorPermit` Protocol
  does not declare: the fakes of the tests became real tokens; (3) a consent that holds `core` and the partner's disclosure but not
  `vision` passes `GateToken.permits(entry)` (the default purpose is `lesson`): the adapter passes `VISION` (mutant `mu-8`); (4) a
  refusal is no longer a `PartnerError`, so the route would have let it escape `process_next` (mutant `mu-9`); (5) obtaining the
  permit takes time, and a frame in flight is held too (S2.2): the wait is inside the frame's two seconds; (6) a permit that is
  cancelled while it waits for the gate, or in the middle of a call, or never given back, must not pin the gate row: one thread holds
  each token and lets it go on any exit, and after at most `max_hold_s` (tests in `test_family_gate_reader.py`). Found in the family
  context's storage by this swap and reported, not changed: row-level security on the gate makes a read without the learner's scope
  see no row, so the transaction factory the reader is given (`begin(learner_id)`) must open it in the learner's scope.
  *Not built, and why* (as before): the real Nuance Lab client and shape (VIS-Q1; T030b), its registry entry (T002: `ENTRY` still says
  "to be confirmed", so no consent can cover it), the recordings and any run of the harness (VIS-Q2; T031b), the route in the voice
  gateway and its composition with the deployment's flag and `001`'s lesson epoch (T040), the client camera (T041), the container
  audit (T042), the cue consumer in `001`, the second provider and the capability report (T032, T033), the values of VIS-Q4.

- **2026-11-28** (VIS-2026-11-28), the technical core: `vision/domain/{observation,session}.py`,
  `vision/application/{ports,route,cues,poc}.py`, `vision/adapters/{nuance,nuance_client}.py`, `vision/contracts/cues.py`
  (about 1,100 lines), with 471 tests in `tests/{unit,property,integration,contract}/vision` (279, 91, 75 and 26; 470 pass in
  about 10 s and one is skipped until `web/` exists). The tests marked as evidence: VIS-I1 94, VIS-I2 36, VIS-P1 75.
  `tools/check_invariants.py` and `--code --only VIS` pass; `lint-imports` keeps its three contracts.
  `tools/run_mutants.py`: the 14 curated mutants (the nine of invariants.md and five added for defects found below) are all
  killed by their own invariant's tests. `mutmut` on `vision/domain` and `vision/application`:
  domain 350 of 351 mutants killed (99.7 %), application 675 of 678 (99.6 %), against 90 % and 80 % (the official run of
  `tools/run_mutmut.py vision`). The first run killed 98.9 % and 98.0 %, and the survivors it showed became tests (a running
  total of dropped detections, a second gate failure, a second event, a 64-character name, an answer that is not a mapping, long
  lists for the percentile rank, the strongest of two detections). The four that remain are equivalent mutants: the route's
  ticket counter starting at 2 instead of 1 and its floor starting at 1 instead of 0 (tickets only have to be unique and
  increasing), `number <= self._current_from` for `<` (a batch's own number is never the floor when it checks: events and batches
  draw their numbers from one counter and a batch sets the floor only after its check), and `kind is None and score is None` for
  `or` in the anti-corruption layer (the observation's own validation then drops the same detections).

  *Defects found by writing the evidence, fixed, each with a test (defects 1, 2, 3 and 5 also have curated mutants)*:
  (1) the tap on the camera indicator left up to two seconds of frames held, and they went to the partner after it
  (S-P1.1 amended; `VIS-P1/mu-6`); (2) a gate that could not be read escaped `tick` and left the camera armed, which fails open
  (S-P1.2 amended; `mu-5`); (3) a gate view read before a revocation event could arm the session and open the camera after the
  event, and so could an older batch that finished after a newer one (S-P1.3 amended; `mu-4` and `mu-7`); (4) an answer that came back after the check was withdrawn was published; (5) a partner call
  could hold a frame, in flight, beyond its two seconds (S2.2 amended; `VIS-I2/mu-4`); (6) `on_event` dispatched to any method of
  the session by name, so `on_event("close")` closed it: it now accepts the four events and nothing else, and the route gained
  `close()`; (7) `translate` was not total: a JSON integer of a few hundred digits raised `OverflowError` out of `math.isfinite`
  (S1.2), and the same pattern was in the session's time check and in the new cue and PoC code: one total `finite_float` serves
  them all; (8) `capture` stored the caller's time, so a time before the session's own clock buffered a frame that was already
  stale: a frame arrives at the session's time; (9) `publish` raised `TypeError` on a corrupted observation whose label is
  unhashable instead of refusing it; (10) S2.1: a batch must expire first (the previous engineer's finding).
  *Weaknesses of the first evidence, mended*: the VIS-I1 oracle accepted any member of `ObservationKind`, so an interpretive
  member would have passed, and no marked test pinned the confidence the layer publishes, so a missing score defaulted to 1.0
  would have survived (now a literal taxonomy and a reference translation); the VIS-I2 oracle took the time of an input from
  the state it was checking, which a mutant that forgets to move time on corrupts (now from the command); the VIS-P1 trace reached
  "frames held, then the tap" in 2 of 12 runs at the default budget before its rules were rebalanced (11 of 12 after); one big
  draw of commands left rare inputs to luck (every input now has its own budget of examples); random lists of observations held
  an attention cue in 1 % of examples (generated scenes: 27 %); the route-level canary test did not kill `VIS-I2/mu-2` once the
  call bound existed, which is defence in depth, and the property tests kill it.

  *Not built, and why*: the real Nuance Lab client and its response shape (VIS-Q1; T030b) and its registry entry and data
  processing agreement (T002): the transport is injected and the adapter fails closed on any shape but the neutral one; the real
  recording source, the command line of VIS-D7 and any run of the harness (VIS-Q1, VIS-Q2 and the owner's word to share a
  recording, AGENTS.md; T031b); the route in the voice gateway, with `004`'s gate token as the permit and the source of the
  `GateView` (the gate is closed, VIS-D1; T040; `ProcessorEntry`, `ProcessorPermit` and `ProcessorNotPermitted` in `ports.py` stand in for `004`'s types, and the swap, which the FAM-P2 scan of `tests/integration/family` waits for, is T043);
  the client's camera, indicator and one-tap off, and its test that the camera opens only after `camera_on` (T041); the container
  audit with an OpenTelemetry collector (T042); the PostgreSQL variant of the revocation race with `004`'s real learner gate
  (T022b); an `.importlinter` contract for S1.4 (a shared file; T050); the cue consumer in `001` (T040); a second provider and the
  capability report (T032, T033); the values of the cue thresholds and of the PoC parameters (VIS-Q4). *Limits kept on purpose*:
  the capture rate of two frames a second and the batch rate of one a second are the client's and the gateway loop's, and the
  route bounds memory by capacity and age whatever the rate; a permit that refuses the partner counts each frame as failed and
  sends none, but the camera stays on (a waste, not a leak; to be decided with T040); `published` grows for the life of the
  connection, which the cue function reads from (trimming waits for its consumer).

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
