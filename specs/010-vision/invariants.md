# Invariants: Vision

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-03 c (VIS-2026-12-03 c: the evidence of the re-read written, T061, T062 and T064, and T063 for what T061 moved; before: 2026-12-03 b, VIS-2026-12-03 b: re-read for adult learners; ids, strengthenings and curated mutants kept; 2026-11-29, VIS-2026-11-29: the swap to `004`'s contracts)

These invariants bind the PoC harness now (when it processes consented recordings) and the product later (if the gate
opens). No code that touches a learner's camera is merged before their evidence exists (SC-VIS-3). **Re-read on 2026-12-03 b** for the
Socratic AI Tutor, whose learners are adults, who consent for themselves, and minors, whose guardian consents (`004`): the ids, the
strengthenings and the curated mutants are kept and nothing is weakened; what changed is wording, the label set of `object_shown` and who
holds the consent, as each entry's **Re-read** line says. The gate stays closed in every build and only the owner opens it (AGENTS.md); Nuance
Lab stays a benchmark-only partner. No code, test or mutant patch changes with this re-read.

## The model

**`VisionSession`** (in memory, one per session connection, in the vision route of the voice gateway process): `gate ∈
{Closed, Open}` (the deployment's flag, changed only by the owner's deploy), `token` (the latest gate token of `004-family`: consent, scopes, consent epoch,
disclosure), `connEpoch` (the connection's session epoch, which the code still calls the lesson epoch, `001` TUT-I2), `camera ∈ {Off, On}`, `buffer` (frames with their
capture time, capacity 4), `published` (observations), `now`.

Actions:
- `CameraOn` / `CameraOff`: the gateway's messages to the client; `CameraOn` only when the capture guard below holds;
  `CameraOff` (also the tap on the camera indicator, FR-VIS-4) clears the buffer (amended 2026-11-28).
- `Batch(t)`: `Expire(t)` first (amended 2026-11-28); then, every second at most, obtain a fresh token and evaluate the
  capture guard `gate = Open ∧ token.consent = Granted ∧ vision ∈ token.scopes ∧ connEpoch = lessonEpoch`; if it fails (or no
  token can be had), `camera := Off` and the buffer is cleared.
- `Capture(frame, t)`: guard: the last `Batch` passed; `Expire(t)`; append (evicting the oldest beyond 4).
- `Process(frame)`: `Expire(now)`; if the frame is still buffered, one call to the partner through the adapter whose entry
  the token permits for the purpose `vision` (`004` FAM-P2); the frame leaves the buffer whatever the result. The token is read
  for the call (amended 2026-11-29: a `GateToken` is bound to the transaction that read it, so the one of the last batch is no
  permit; see S-P1.2).
- `Translate(payload) → observations` (the anti-corruption layer) and `Publish(observation)` (guard: kind in the taxonomy,
  confidence in [0, 1], provenance present).
- `Expire(t)`: drop frames captured more than 2 seconds before `t`.
- `Revoke`, `ScopeChanged`, `GateChanged`, `Fence(epoch)`: events from `004`, `009` and `001`; each sets `camera := Off` and
  clears the buffer until a later `Batch` passes.
- `Close`, `Crash`: the session and its buffer are gone.

**As built (VIS-2026-11-28), refinements that weaken no P and no J**: `VisionSession` is a pure state machine in
`vision/domain/session.py` that returns each input's effects (`CameraOn`, `CameraOff`, `CallPartner`, `Drop`, `Refused`); it holds
frame ids and capture times and never pixels, and `VisionRoute` (`vision/application/route.py`) holds the pixels (a
`shared.learnerdata.Frame`) and lets go of them when told to `Drop`; `armed` records that the last batch passed and nothing has
disarmed it since. A failed check, `Revoke`, `ScopeChanged`, `GateChanged`, `Fence(e)` for any `e` (the next batch reads the
epoch again) and `Close` disarm; the tap on the indicator closes the camera and forgets the frames but keeps the check. `Capture`
needs the camera on as well as the passing check (A1), and a frame arrives at the session's own time, which never goes back. In
the route, `tick` closes the camera when no gate view can be had (`GateUnavailable`) and does not apply a view whose read began
before an event that has since reached the route, or before a batch that has been applied since (batches overlap: the loop's and a
client's request to open the camera); `process_next` lets a partner call last only as long as the frame has left of
its two seconds, and does not use an answer that returns after the check was withdrawn; `on_event` accepts `revoked`,
`scope_changed`, `gate_changed` and `fenced` and nothing else; one batch a second at most is the gateway loop's rate.

**Assumptions**: **A1** the client opens the camera only after a `CameraOn` message and closes it on `CameraOff` (client
tests); **A2** the vision route has no storage credentials or volumes, and the logger and telemetry attributes refuse
image types (`009-platform` PLT-P1); **A3** revocation, scope and fence events reach the route at least once within one
second (outboxes of `004` and `001`), and every batch re-reads the gate anyway.

**Rehydration and upcasting (O4, O5)**: nothing is persisted; a restart starts a new `VisionSession` with the camera off and
an empty buffer, which is Init.

**Re-read for adult learners (VIS-2026-12-03 b)**: the consent that the token carries is the learner's own for an adult and the guardian's for a
minor (`004`); the model, the actions and the assumptions A1 to A3 are unchanged. The code says `LearnerGate`, `learner_id` and `session_epoch`
since the mechanical rename of 2026-12-06 (T060; they were `ChildGate`, `child_id` and `lesson_epoch`), and this file says "learner" in prose.

---

### VIS-I1 · Observations are observable behaviours with confidence, never interpretations

- **Kind**: aggregate (`VisionSession`)
- **Enforced by**: the anti-corruption layer's total `translate(payload) → list[Observation]`; `Publish`'s guard; the
  closed `ObservationKind` enumeration (no mental-state variant exists in the type)
- **Re-read (VIS-2026-12-03 b)**: unchanged in meaning for adult learners. The taxonomy of VIS-D3 keeps its kinds; the label of an
  `object_shown` observation comes from a closed list that the session is given, and the vocabulary design's list (the lesson's words) is
  withdrawn, so the list is empty until the owner decides what, if anything, a learner may show (VIS-Q5): `translate` then drops every object
  detection (dropped and counted, as S1.2 says of any detection the taxonomy does not admit). P, S1.1 to S1.4 and the three curated mutants stand.
- **P**: every published observation has `kind` in the taxonomy of VIS-D3, a confidence in [0, 1] and a provenance
  (partner, model version, frame time); no published value names a mental state, an affect or a trait (confused, bored,
  sad, happy, attentive, frustrated, clever), whatever the partner returned.
- **CTI**: an anti-corruption layer that copies partner labels by name into a string `kind`, with the taxonomy check only
  in a debug build. A state holding only taxonomy observations satisfies P; the partner returns
  `{"emotion": "confused", "score": 0.81}`; an observation with `kind = "confused"` is published, violating P.
- **S**: **S1.1** `ObservationKind` is a closed enumeration of the taxonomy (no string kinds); **S1.2** `translate` is total
  and maps an unknown or interpretive partner label to nothing (dropped and counted), never to a default kind; **S1.3**
  `Publish` rejects an observation without a confidence in [0, 1] or without a provenance; **S1.4** the anti-corruption
  module is the only importer of the partner client (import contract), so no partner payload reaches `published` except
  through `translate`.
- **J**: P ∧ S1.1 ∧ S1.2 ∧ S1.3 ∧ S1.4
- **Proof**:
  - *Init (O1)*: nothing published.
  - *Consecution (O2)*: `Translate` builds observations only through the enumeration (S1.1) and the total mapping (S1.2),
    so every kind it produces is in the taxonomy; `Publish` checks confidence and provenance (S1.3); no other action adds
    to `published`, and no payload bypasses the layer (S1.4). `Capture`, `Process`, `Expire`, `Batch` and the events add
    no observation.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: nothing is persisted (the model's paragraph).
- **Evidence**:
  - *Property*: `VIS-I1/pt-init`; `VIS-I1/pt-step` (random partner payloads: known labels, unknown labels, emotion and
    trait labels, missing confidences, scores out of range, nested shapes, each checked against a reference translation
    written from S1.1 to S1.3, so that the confidence published is the partner's own and nothing else); `VIS-I1/pt-trace`
    (random sequences of capture, process, translate and publish)
  - *Mutants*: `VIS-I1/mu-1` an emotion label passes through as `kind = emotion:<label>`; `VIS-I1/mu-2` a missing
    confidence defaults to 1.0; `VIS-I1/mu-3` a second module imports the partner client and publishes its labels
    (clarified 2026-11-28: `ObservationKind` is a closed enumeration and cannot hold `emotion:<label>`, so as built `mu-1`
    adds an interpretive member `CONFUSED` to the enumeration and maps the partner's `confused` to it, which is the same
    defect, an interpretation published as a kind; and as built `mu-3` is the adapters package's initializer importing the
    partner client, a second importer; `mu-1` was re-made on 2026-12-03 c, T063, with `tools/make_mutant.py`: the comment on
    `OBJECT_SHOWN` that its patch carries as context was reworded with the label set, and the defect is the same)
  - *Unit*: "confused 0.81" is dropped and counted; "gaze_off_screen 0.7" is published with its provenance; a confidence of
    1.3 is rejected; a number too large for a float (a JSON integer of four hundred digits) is dropped and never an
    `OverflowError` (S1.2, found 2026-11-28: `math.isfinite` of such an integer raised); an `object_shown` whose label is not in the closed list the
    session was given is dropped, and with the list empty, as it is until VIS-Q5 is answered, every object detection is dropped (the tests of the
    closed list and of the empty list in `tests/unit/vision/test_observation.py` and, through the cue function, in `test_cues.py`, T061)
  - *Integration*: the route and the Nuance adapter against a fixture set of recorded partner response shapes (synthetic, in
    `tests/fixtures/vision/partner_payloads.json`, no image of a person; the real shape waits for VIS-Q1), and the same shapes through a session with the empty list, as the product builds it:
    no object is published and no object cue exists (T061); the import contract as a
    scan of every module of the context (an `.importlinter` contract for it is proposed in tasks T050)
  - *Golden*: GS-VIS-01
  - *Formal*: n/a

### VIS-I2 · Frames are ephemeral

- **Kind**: aggregate (`VisionSession`)
- **Enforced by**: `Expire` before every `Capture`, `Process` and `Batch`; the buffer's capacity; one partner call per frame,
  bounded by the frame's remaining life, and no retry queue; the route's lack of storage (A2)
- **Re-read (VIS-2026-12-03 b)**: unchanged in meaning for adult learners: a frame of an adult is as ephemeral as a minor's. Other people in the
  frame (a household member, a colleague) are a reason it matters, not a change of the property (VIS-Q6). P, S2.1 to S2.5 and the four curated
  mutants stand.
- **P**: no frame is held longer than 2 seconds after its capture, no more than 4 frames are ever buffered, and no frame is
  written to any storage, log, trace or message other than the single call to the disclosed partner endpoint (none at all
  when processing is on-device).
- **CTI**: a retry queue for failed partner calls that keeps frames until the partner recovers. P holds while the partner
  answers; the partner times out for 30 seconds; frames older than 2 seconds stay queued and are sent later, violating P.
- **S**: **S2.1** `Expire(t)` runs before every `Capture`, every `Process` and every `Batch` (amended 2026-11-28: the build
  found that a batch that moved time on without expiring would leave a frame held longer than two seconds); **S2.2** a failed
  partner call is not retried for the same frame (a newer frame replaces it), a processed frame leaves the buffer, and a call
  lasts no longer than the frame has left of its two seconds (amended 2026-11-28: a frame in flight is held too); **S2.3** the buffer
  holds at most 4 frames and `Capture` evicts the oldest; **S2.4** the route has no storage credentials or volumes, and the
  logger and telemetry refuse image types (A2); **S2.5** an observation holds no pixels, crop or embedding.
- **J**: P ∧ S2.1 ∧ S2.2 ∧ S2.3 ∧ S2.4 ∧ S2.5
- **Proof**:
  - *Init (O1)*: an empty buffer.
  - *Consecution (O2)*: `Capture` expires old frames and keeps at most 4 (S2.1, S2.3); `Process` expires first and sends a
    frame at most once, through the token-permitted adapter, for no longer than the frame has left (S2.1, S2.2, FAM-P2), and
    removes it; `Batch` expires first (S2.1) and clears the buffer if the check fails; `Translate` and `Publish` carry no
    pixels (S2.5); `Expire` only removes; the tap, the events and `Close` clear the buffer; no action writes a frame
    anywhere (S2.4). *Crash*: memory is lost, and so are the frames.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: nothing is persisted.
- **Evidence**:
  - *Property*: `VIS-I2/pt-init`; `VIS-I2/pt-step` (buffers with frames of random ages and partner timeouts; any action,
    each with its own budget of examples; the time of an input is taken from the command, never from the state under test);
    `VIS-I2/pt-trace` (long runs with partner outages: no frame older than 2 seconds is ever buffered or sent)
  - *Mutants*: `VIS-I2/mu-1` failed frames kept in a retry queue; `VIS-I2/mu-2` `Expire` run only on `Capture`, so a stale
    frame is sent after an outage; `VIS-I2/mu-3` a debug logger writes frame thumbnails; `VIS-I2/mu-4` (added 2026-11-28)
    the partner call is not bounded by the frame's remaining life (clarified 2026-11-28: as built `mu-1` keeps the failed
    frame's pixels in the route, which is what a retry queue would hold, and `mu-2` is `Process` that does not expire first)
  - *Unit*: the capacity bound; expiry at 2 seconds; a processed frame leaves the buffer
  - *Integration*: the route with canary frames and fakes of the neighbours: no canary bytes in any file opened, in the
    logs (debug level included), in the output, or in the route's own state, a partner outage with irregular frames, a call to
    a partner that does not answer, and a scan that no module can write, log or serialize (SC-VIS-2 in process); the harness
    in a container without volumes with an OpenTelemetry collector waits for the gateway (tasks T042)
  - *Golden*: GS-VIS-02
  - *Formal*: n/a

---

### VIS-P1 · Camera only with the gate, the scope and a current connection

- **Kind**: process (the client's camera, the vision route, `004-family`'s learner gate, `009-platform`'s configuration,
  `001-tutoring`'s epochs)
- **Enforced by**: `CameraOn` only under the capture guard; the per-batch re-check with a fresh gate token; revocation,
  scope, gate and fence events; the gate flag changed only by the owner's deploy
- **Re-read (VIS-2026-12-03 b)**: for adult learners the consent of (b) is the learner's own, for a minor the guardian's; (a) stays a conjunct of its
  own, so that a learner's consent, an adult's included, never opens the camera while the deployment's gate is closed (the gate is the owner's, and
  its opening is the owner's word: AGENTS.md); the epoch of (c) is the session epoch. P is restated with those words; S-P1.1 to S-P1.4, the proof's
  steps and the ten curated mutants stand, none is weakened.
- **P**: a frame of a learner is captured or processed only while (a) the deployment's gate is open, (b) the learner's consent (their own
  for an adult, the guardian's for a minor) is `Granted` with the `vision` scope at the current consent epoch, and (c) the connection's session
  epoch is current; after a revocation, a scope removal, a gate closure or a fence takes effect, no further frame is processed (a frame
  captured in the propagation window is dropped by the next batch check before `Process`).
- **CTI**: a route that checks the scope once, when the connection opens. Before the learner (or, for a minor, the guardian) removes `vision`,
  P holds; the consent is withdrawn during the session; the route keeps capturing and processing under the check made at the start,
  violating (b).
- **S**: **S-P1.1** the gateway sends `CameraOn` only when (a)–(c) hold, and `CameraOff` on any change (A1), and the buffer
  is cleared whenever the camera goes off, the tap on the indicator included (amended 2026-11-28: the tap used to leave up to
  two seconds of frames to be sent); **S-P1.2** every batch obtains a fresh gate token and re-checks (a)–(c) before any
  `Process`, a failed check clears the buffer, and a batch that cannot obtain a token fails the check (amended 2026-11-28); and
  every partner call obtains a token of its own, in a transaction that stays open for the call and holds the learner's gate row
  shared (a revocation, which takes it exclusively, waits for the call), and the adapter's `ProcessorGuard` asks it for the purpose
  `vision` before any byte leaves, so that a consent that holds `core` and the disclosure of the partner but not the `vision`
  scope sends nothing; the time to obtain the token counts against the frame's two seconds, and a call that cannot obtain one sends
  nothing and closes the camera like a batch that cannot read the gate (amended 2026-11-29, VIS-D11: a strengthening);
  **S-P1.3** revocation, scope and fence events reach the route at least once (A3) and stop capture on receipt, and a token
  whose read began before an event, or before a batch that has since been applied, is not applied (amended 2026-11-28);
  **S-P1.4**
  the gate flag is read from configuration that only the owner's deploy changes (`009`), at connection start and on
  change.
- **J**: P ∧ S-P1.1 ∧ S-P1.2 ∧ S-P1.3 ∧ S-P1.4
- **Proof**:
  - *Init (O1)*: the camera is off; no frames.
  - *Consecution (O2)*: `Capture` (which also needs the camera on) and `Process` follow a passing batch check (S-P1.2), so
    (a)–(c) held at that check. A
    revocation or scope removal commits under the gate's exclusive lock (`004` FAM-P1), so a token obtained afterwards
    shows it and the next batch fails, clearing the buffer before any `Process`; the event (S-P1.3) also turns the camera
    off. A fence raises the lesson epoch (TUT-I2), so (c) fails at the next batch. A gate closure arrives through
    configuration (S-P1.4) with the same effect. *Crash and restart*: a new session starts with the camera off until a
    batch passes (S-P1.1).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: nothing is persisted.
- **Evidence**:
  - *Property*: `VIS-P1/pt-init`; `VIS-P1/pt-step` (states: gate flag, consent and scopes, epochs, camera state, batches in
    flight; any frame, revocation, scope change, fence, gate change or crash, each input with its own budget of examples and
    gate views that fail in one conjunct only); `VIS-P1/pt-trace` (random interleavings of revocations racing batches, with a
    ghost record of the last passing batch, of every disarming event and of what the client was told)
  - *Mutants*: `VIS-P1/mu-1` the scope checked once per connection; `VIS-P1/mu-2` the epoch not compared (a fenced device
    keeps streaming); `VIS-P1/mu-3` the gate flag ignored in a build profile that can reach the pilot; `VIS-P1/mu-4` (added
    2026-11-28) a token read before an event or before a newer batch is applied after it; `VIS-P1/mu-5` (added) a gate that
    cannot be read leaves the camera as it was; `VIS-P1/mu-6` (added) the tap on the indicator keeps the frames held;
    `VIS-P1/mu-7` (added) an applied batch does not make older tokens stale, so an older batch can undo a newer one;
    `VIS-P1/mu-8` (added 2026-11-29) the adapter asks the permit for the default purpose, `lesson` today, whose scope is `core`, so a
    consent without `vision` permits the camera partner (to be re-made with the code (2026-12-03) if `004` renames the default purpose); `VIS-P1/mu-9` (added) the route does not name `ProcessorNotPermitted`,
    which is not a `PartnerError`, so a refusal escapes `process_next`; `VIS-P1/mu-10` (added) the reader gives the gate row back
    before the call, so the token it hands over has ended and the revocation is not ordered after the call (clarified 2026-11-28: as built
    `mu-1` is a batch that, once armed, does not read the guard again, so the scope and everything else are checked once per
    connection; the patches are made against the lines as they are after the rename of 2026-12-06 (`LearnerGate`, `learner_id`, `session_epoch`); those
    that stopped applying were re-made with `tools/make_mutant.py`, and the counts stay)
  - *Unit*: `CameraOn` refused without the scope; a fence turns the camera off; a closed gate refuses every batch; a token that
    holds `core` and the partner's disclosure but not `vision` is refused by the client before any byte leaves, whatever else it
    holds (`tests/contract/vision/test_nuance_contract.py`, 2026-11-29); a learner's own `vision` consent with the gate closed captures nothing, so
    that an adult's consent never opens the camera, and consent withdrawn by the learner or by a minor's guardian stops the next batch
    (`tests/unit/vision/test_capture_guard.py`, T062, 2026-12-03 c: for both holders of the consent, through the real `FamilyGateReader` over
    tokens that carry the learner's band, with the whole truth table of the guard)
  - *Integration*: the route with a gate that is read afresh at every batch, a fake client camera and a fake partner: a
    revocation, a scope removal, a gate closure or a fence racing frames processes no frame after the next batch, and a
    frame captured in the window is dropped by that batch before any partner call; events act at once; a token in flight
    cannot outlive an event; two overlapping batches apply the newer token; an unreadable gate closes the camera; the camera opens only after `camera_on`; a
    call takes a permit of its own from the gate, and gives it back when it ends, fails or is cut (`test_permit_scope.py`).
    With PostgreSQL and `004`'s real gate (T022b, done 2026-11-29: `test_capture_guard_real_gate.py` and
    `test_family_gate_reader.py`, in memory and on PostgreSQL): a revocation, a scope removal and a deletion stop the camera at the
    next batch and no frame leaves after it; a call made before the batch is refused by the permit; a revocation that arrives during
    a call waits for it; a gate locked by a change in flight closes the camera. Since T062 (2026-12-03 c) every scenario of
    `test_capture_guard_real_gate.py` runs for both holders of the consent, a guardian for a minor and the learner themselves for an adult
    (`world.adult()`, the adult's own authenticated session as the evidence), and the two cases of the re-read are named there: *a learner's
    own `vision` consent with the gate closed captures nothing* (the consent is on record, the camera is never turned on and no frame leaves;
    the control is that the owner's opening lets the very same consent open it; and in the default build, where `004`'s own switch is closed
    too, an adult's request for `vision` is refused and what is recorded is `core`) and *consent withdrawn by the learner or by a minor's
    guardian stops the next batch* (a revocation, a scope removal and a deletion). A client test that the camera opens only after
    `CameraOn` (tasks T041) is still open
  - *Golden*: GS-VIS-02
  - *Formal*: n/a (SHOULD: a TLA+ model if a real-time stream mode is adopted)
