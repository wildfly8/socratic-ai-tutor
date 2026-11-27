# Invariants: Vision

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-11-27 (VIS-2026-11-27)

These invariants bind the PoC harness now (when it processes consented recordings) and the product later (if the gate
opens). No code that touches a child's camera is merged before their evidence exists (SC-VIS-3).

## The model

**`VisionSession`** (in memory, one per lesson connection, in the vision route of the voice gateway process): `gate ∈
{Closed, Open}` (the deployment's flag), `token` (the latest gate token of `004-family`: consent, scopes, consent epoch,
disclosure), `connEpoch` (the connection's lesson epoch, `001` TUT-I2), `camera ∈ {Off, On}`, `buffer` (frames with their
capture time, capacity 4), `published` (observations), `now`.

Actions:
- `CameraOn` / `CameraOff`: the gateway's messages to the client; `CameraOn` only when the capture guard below holds.
- `Batch(t)`: every second at most, obtain a fresh token and evaluate the capture guard `gate = Open ∧ token.consent =
  Granted ∧ vision ∈ token.scopes ∧ connEpoch = lessonEpoch`; if it fails, `camera := Off` and the buffer is cleared.
- `Capture(frame, t)`: guard: the last `Batch` passed; `Expire(t)`; append (evicting the oldest beyond 4).
- `Process(frame)`: `Expire(now)`; if the frame is still buffered, one call to the partner through the adapter whose entry
  the token permits (`004` FAM-P2); the frame leaves the buffer whatever the result.
- `Translate(payload) → observations` (the anti-corruption layer) and `Publish(observation)` (guard: kind in the taxonomy,
  confidence in [0, 1], provenance present).
- `Expire(t)`: drop frames captured more than 2 seconds before `t`.
- `Revoke`, `ScopeChanged`, `GateChanged`, `Fence(epoch)`: events from `004`, `009` and `001`; each sets `camera := Off` and
  clears the buffer until a later `Batch` passes.
- `Close`, `Crash`: the session and its buffer are gone.

**Assumptions**: **A1** the client opens the camera only after a `CameraOn` message and closes it on `CameraOff` (client
tests); **A2** the vision route has no storage credentials or volumes, and the logger and telemetry attributes refuse
image types (`009-platform` PLT-P1); **A3** revocation, scope and fence events reach the route at least once within one
second (outboxes of `004` and `001`), and every batch re-reads the gate anyway.

**Rehydration and upcasting (O4, O5)**: nothing is persisted; a restart starts a new `VisionSession` with the camera off and
an empty buffer, which is Init.

---

### VIS-I1 · Observations are observable behaviours with confidence, never interpretations

- **Kind**: aggregate (`VisionSession`)
- **Enforced by**: the anti-corruption layer's total `translate(payload) → list[Observation]`; `Publish`'s guard; the
  closed `ObservationKind` enumeration (no mental-state variant exists in the type)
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
    trait labels, missing confidences, scores out of range, nested shapes); `VIS-I1/pt-trace` (random sequences of capture,
    process, translate and publish)
  - *Mutants*: `VIS-I1/mu-1` an emotion label passes through as `kind = emotion:<label>`; `VIS-I1/mu-2` a missing
    confidence defaults to 1.0; `VIS-I1/mu-3` a second module imports the partner client and publishes its labels
  - *Unit*: "confused 0.81" is dropped and counted; "gaze_off_screen 0.7" is published with its provenance; a confidence of
    1.3 is rejected
  - *Integration*: the harness against a fixture set of recorded partner response shapes (no child images); the import
    contract
  - *Golden*: GS-VIS-01
  - *Formal*: n/a

### VIS-I2 · Frames are ephemeral

- **Kind**: aggregate (`VisionSession`)
- **Enforced by**: `Expire` before every `Capture` and `Process`; the buffer's capacity; one partner call per frame and
  no retry queue; the route's lack of storage (A2)
- **P**: no frame is held longer than 2 seconds after its capture, no more than 4 frames are ever buffered, and no frame is
  written to any storage, log, trace or message other than the single call to the disclosed partner endpoint (none at all
  when processing is on-device).
- **CTI**: a retry queue for failed partner calls that keeps frames until the partner recovers. P holds while the partner
  answers; the partner times out for 30 seconds; frames older than 2 seconds stay queued and are sent later, violating P.
- **S**: **S2.1** `Expire(t)` runs before every `Capture` and every `Process`; **S2.2** a failed partner call is not
  retried for the same frame (a newer frame replaces it), and a processed frame leaves the buffer; **S2.3** the buffer
  holds at most 4 frames and `Capture` evicts the oldest; **S2.4** the route has no storage credentials or volumes, and the
  logger and telemetry refuse image types (A2); **S2.5** an observation holds no pixels, crop or embedding.
- **J**: P ∧ S2.1 ∧ S2.2 ∧ S2.3 ∧ S2.4 ∧ S2.5
- **Proof**:
  - *Init (O1)*: an empty buffer.
  - *Consecution (O2)*: `Capture` expires old frames and keeps at most 4 (S2.1, S2.3); `Process` expires first and sends a
    frame at most once, through the token-permitted adapter (S2.1, S2.2, FAM-P2), and removes it; `Translate` and
    `Publish` carry no pixels (S2.5); `Expire` only removes; the events and `Close` clear the buffer; no action writes a
    frame anywhere (S2.4). *Crash*: memory is lost, and so are the frames.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: nothing is persisted.
- **Evidence**:
  - *Property*: `VIS-I2/pt-init`; `VIS-I2/pt-step` (buffers with frames of random ages and partner timeouts; any action);
    `VIS-I2/pt-trace` (long runs with partner outages: no frame older than 2 seconds is ever buffered or sent)
  - *Mutants*: `VIS-I2/mu-1` failed frames kept in a retry queue; `VIS-I2/mu-2` `Expire` run only on `Capture`, so a stale
    frame is sent after an outage; `VIS-I2/mu-3` a debug logger writes frame thumbnails
  - *Unit*: the capacity bound; expiry at 2 seconds; a processed frame leaves the buffer
  - *Integration*: the harness in a container without volumes, with canary images, an OpenTelemetry collector and the
    logger: no canary bytes anywhere (SC-VIS-2)
  - *Golden*: GS-VIS-02
  - *Formal*: n/a

---

### VIS-P1 · Camera only with the gate, the scope and a current connection

- **Kind**: process (the client's camera, the vision route, `004-family`'s child gate, `009-platform`'s configuration,
  `001-tutoring`'s epochs)
- **Enforced by**: `CameraOn` only under the capture guard; the per-batch re-check with a fresh gate token; revocation,
  scope, gate and fence events; the gate flag changed only by the owner's deploy
- **P**: a frame of a child is captured or processed only while (a) the deployment's gate is open, (b) the child's consent
  is `Granted` with the `vision` scope at the current consent epoch, and (c) the connection's lesson epoch is current;
  after a revocation, a scope removal, a gate closure or a fence takes effect, no further frame is processed (a frame
  captured in the propagation window is dropped by the next batch check before `Process`).
- **CTI**: a route that checks the scope once, when the connection opens. Before the guardian removes `vision`, P holds;
  the guardian removes the scope during the lesson; the route keeps capturing and processing under the check made at the
  start, violating (b).
- **S**: **S-P1.1** the gateway sends `CameraOn` only when (a)–(c) hold, and `CameraOff` on any change (A1); **S-P1.2**
  every batch obtains a fresh gate token and re-checks (a)–(c) before any `Process`, and a failed check clears the buffer;
  **S-P1.3** revocation, scope and fence events reach the route at least once (A3) and stop capture on receipt; **S-P1.4**
  the gate flag is read from configuration that only the owner's deploy changes (`009`), at connection start and on
  change.
- **J**: P ∧ S-P1.1 ∧ S-P1.2 ∧ S-P1.3 ∧ S-P1.4
- **Proof**:
  - *Init (O1)*: the camera is off; no frames.
  - *Consecution (O2)*: `Capture` and `Process` follow a passing batch check (S-P1.2), so (a)–(c) held at that check. A
    revocation or scope removal commits under the gate's exclusive lock (`004` FAM-P1), so a token obtained afterwards
    shows it and the next batch fails, clearing the buffer before any `Process`; the event (S-P1.3) also turns the camera
    off. A fence raises the lesson epoch (TUT-I2), so (c) fails at the next batch. A gate closure arrives through
    configuration (S-P1.4) with the same effect. *Crash and restart*: a new session starts with the camera off until a
    batch passes (S-P1.1).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: nothing is persisted.
- **Evidence**:
  - *Property*: `VIS-P1/pt-init`; `VIS-P1/pt-step` (states: gate flag, consent and scopes, epochs, camera state, batches in
    flight; any frame, revocation, scope change, fence, gate change or crash); `VIS-P1/pt-trace` (random interleavings of
    revocations racing batches)
  - *Mutants*: `VIS-P1/mu-1` the scope checked once per connection; `VIS-P1/mu-2` the epoch not compared (a fenced tablet
    keeps streaming); `VIS-P1/mu-3` the gate flag ignored in a build profile that can reach the pilot
  - *Unit*: `CameraOn` refused without the scope; a fence turns the camera off; a closed gate refuses every batch
  - *Integration*: with PostgreSQL and the child gate: a revocation racing a frame batch processes no frame after the
    revocation's commit and the next batch; a client test that the camera opens only after `CameraOn`
  - *Golden*: GS-VIS-02
  - *Formal*: n/a (SHOULD: a TLA+ model if a real-time stream mode is adopted)
