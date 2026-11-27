# Plan: Vision (gated)

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-27 (VIS-2026-11-27)

## Decisions in force

Domain decisions VIS-D1 to VIS-D6 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| VIS-D7 | The PoC harness is a batch runner (`python -m arkacademy.vision.poc`) over a manifest of consented recordings stored in Korea outside the repository; it calls the partner through `vision.adapters.nuance` under a processor entry (FAM-P2) and writes only metrics to `007`'s capability benchmarks | The technical track needs evidence, not a product path; no frame or label of a child is kept |
| VIS-D8 | When the gate opens, vision runs as a route of the voice gateway process (`006`), with its own `VisionSession` per connection; no new service | One real-time process, one place for frames (constitution IX) |

## How the code realises the spec

```text
src/arkacademy/vision/                 # created with the PoC harness (technical track); no route in the pilot build
├── domain/session.py                  # VisionSession (the model of invariants.md), ObservationKind (closed enumeration)
├── application/poc.py                 # the offline harness (VIS-D7)
├── application/route.py               # after the gate: capture guard, batches, expiry, cues (VIS-D8)
└── adapters/nuance.py                 # the anti-corruption layer: translate(payload) → observations (VIS-I1)
```

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: none (metrics in `evaluation`) · **Testing**: pytest, Hypothesis (payload
generators, the session state machine, protocol interleavings with revocations), mutmut (≥ 90 % on `vision/domain`),
canary-image audits · **Constraints**: no image or derived pixel data outside memory; observations never leave the
tutoring service except as counts

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| VIS-I1 | `nuance.py` `translate`, `session.py` `Publish` | partner payloads of every shape | `mu-1`…`mu-3` | recorded response shapes; import contract | — |
| VIS-I2 | `session.py` `Expire`, buffer, `Process` | buffers with random ages, partner outages | `mu-1`…`mu-3` | container without volumes, canary images | — |
| VIS-P1 | `route.py` batches, gateway messages | gate, consent, epochs, camera, batches | `mu-1`…`mu-3` | revocation racing a batch; client camera test | SHOULD (stream mode) |

## Constitution check

- [x] Child images never stored; a separate `vision` scope off by default; frames only to a disclosed processor (I)
- [x] Context created on the owner's request of 2026-11-27 ("improve ALL your SpecKit artifacts"), approved by the owner
  the same day, inside its boundary (II)
- [x] Every invariant has its proof and evidence plan before any code touches a child's camera (III)
- [x] The partner behind an anti-corruption layer with an alternative benchmarked; cues cannot decide moves (IV)
- [x] Nothing persisted; a restart is Init (V)
- [x] Capability benchmarks (PoC evaluation) and GS-VIS scenarios (VI)
- [x] The gate is closed; camera input enters only after `008`'s experiment (VII)
- [x] Observations reach telemetry only as counts (VIII)
- [x] No new service; a route of the voice gateway when admitted (IX)
- [x] Observations are evidence with a confidence, never interpretations or facts about the child (X)

## As built and measurements (newest first)

Nothing is built yet.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
