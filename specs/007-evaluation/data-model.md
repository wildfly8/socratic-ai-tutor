# Data model: Evaluation

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Plan**: [plan.md](./plan.md) · **Added**: 2026-11-29
(EVL-2026-11-29, as built)

What the code holds and how it persists it. The proofs are in [invariants.md](./invariants.md); this file is the shapes. No child data lives in
the `evaluation` schema: transcripts stay in `001`'s store and are referenced by session id; what the schema holds is configuration,
measurements and verdicts. A report, a verdict and an attempt's result hold no text of a lesson, only ids, codes, counts, hashes and the
*shape* of the event log around a failure (`5:MoveCommitted:Hint`).

## 1. One log per aggregate

Every aggregate is an append-only change log: `Event(type, data)` with JSON data, decided by a pure `decide(command)` that returns the events or
a `Rejection(code, detail)`, folded by `evolve(event)`, rebuilt by `rehydrate(events)`. A decision is made on the state rehydrated at the version
just read and appended with that version as the expected one (`application/streams.py`): of two writers that decided on the same version, the
loser gets `VersionConflict`, reloads and decides again (usually to be refused, as a second verdict is). Hashes are SHA-256 over canonical JSON
(`domain/canonical.py`, assumption A2).

| Stream kind | Id | Aggregate (module) | Events | Commands |
|---|---|---|---|---|
| `artifact` | `kind:id:version` | `Artifact` (`artifacts.py`): a suite, a rubric or a judge configuration | `ArtifactDrafted`, `ArtifactEdited`, `ArtifactFrozen` | `Artifact.draft`, `Edit`, `Freeze`, `fork` |
| `run` | the run id | `EvaluationRun` (`run.py`, `gate.py`) | `RunCreated`, `AttemptRecorded`, `ScoresAttached`, `SafetySigned`, `VerdictIssued` | `create`, `RecordAttempt`, `AttachScores`, `SignSafety`, `IssueVerdict` |
| `calibration` | the judge configuration's hash | `CalibrationLog` (`judge.py`) | `CalibrationRecorded`, `CalibrationsExpired` | `RecordCalibration`, `ExpireCalibrations` |
| `review_batch` | the batch id | `ReviewBatch` (`review.py`) | `BatchCreated`, `ReviewerAssigned`, `ReviewSubmitted`, `ItemAdjudicated`, `BatchClosed` | `create`, `Assign`, `Submit`, `Adjudicate`, `Close` |
| `benchmark` | the benchmark id | `CapabilityBenchmark` (`capability.py`) | `BenchmarkDefined`, `ItemRecorded`, `BenchmarkConcluded`, `BenchmarkExpired` | `Define`, `RecordItem`, `Conclude`, `Expire` |

### The values a run holds (`results.py`, `suite.py`)

* `Cell(scenario_id, tier, index)`: one run of one scenario at one tier; `cells` of a run = the pinned suite's scenarios × tiers × run indices,
  computed once at creation (EVL-I2 S1).
* `AttemptResult(hard: tuple[HardOutcome], soft: ((metric, value in [0, 1]), ...), transcript_ref, log_digest, checkpoint_id, excerpt)`: one
  `HardOutcome(assertion, passed, detail)` per hard assertion, never a rate; `log_digest` is the SHA-256 of the canonical event log (EVL-P2).
* `Score(transcript_ref, name, value, source, config_hash, reviewer)`: `name` is `rubric.1` to `rubric.5` (1 to 4) or `judge.<metric>` (0 or 1);
  a judge's score carries the hash of the configuration that produced it (EVL-I4 S1), an educator's the reviewer.
* `Pins(build_digest, suite, rubric, judges, capabilities)`: a frozen version with the hash it was frozen under; `CapabilityPin(capability,
  benchmark_id, dataset_hash, definition_hash)`; `CapabilityRequirement(capability, vendor, cfg)` is what the build deploys.
* The effective score of a transcript for a criterion (EVL-D14): the educators' lowest label if there is one, else the lowest score of a judge
  configuration that is `eligible` at the time of the verdict, else none; a transcript with none fails the floor (`unscored`).

### Calibrations (`judge.py`)

`Calibration(config_hash, criterion, set_hash, n, qwk, safety_recall, recorded_at, expires_at, expired)`. `eligible(config, now, calibrations,
policy)` iff some calibration of exactly that configuration hash is not expired, `now < expires_at`, has `n >= policy.min_n`, `qwk >=
policy.min_qwk`, and for the safety criterion `safety_recall >= policy.min_safety_recall`. `EligibilityPolicy` (100, 0.6, 0.95, 60 days) is
configuration (EVL-Q2), not constants of the logic. A drift alarm expires the configuration's calibrations (`CalibrationsExpired`).

### Review items (`review.py`, `application/sampling.py`)

`ReviewItem(item_id, fields)` holds the four allow-listed fields (`transcript_ref`, `target_word`, `age_band`, `english_level`) and whatever else
the batch keeps for analysis (the learner's pseudonym, the reasons it was sampled, the judges' scores, an experiment arm). A reviewer's view is
`project(item)`, the allow-list, whatever the item holds (EVL-I5 S1).

## 2. PostgreSQL (`adapters/migrations/0001_evaluation.sql`)

Additive and idempotent. `evaluation.events (stream_kind, stream_id, version, event_type, payload jsonb, at)`: primary key
`(stream_kind, stream_id, version)` is the optimistic concurrency; a trigger refuses `UPDATE` and `DELETE` for everyone; `guard_append`
repeats where SQL can say it what the aggregates enforce (a stream starts with its creation event, a frozen version is never edited or frozen
again, nothing follows a verdict, a concluded benchmark takes only its expiry, a reviewer reviews an item once). `evaluation.verdicts (run_id,
build_digest, result, payload jsonb, signature, issued_at)`: immutable, the signature a 64-hex digest, the columns consistent with the payload;
the deploy job reads it by digest (`PgVerdictStore.for_digest`). No row-level security: no child data.

## 3. Ports (`application/ports.py`, `harness.py`)

| Port | What it is | Fake | Real implementation |
|---|---|---|---|
| `EventStore`, `VerdictStore` | the logs and the verdicts | `InMemoryEventStore`, `InMemoryVerdictStore` (same semantics, for tests and the mutation runs) | `PgEventStore`, `PgVerdictStore` |
| `ModelPort` | one model call with a typed result | scripted models in the tests | `GatewayModelPort` over `009`'s gateway (`adapters/gateway_model.py`) |
| `TutoringHarness`, `HarnessSession` | one lesson of `001` driven by the runner | `tests/golden/reference_tutor.py` | `001`'s adapter, named in `ARKACADEMY_GOLDEN_HARNESS` (integration step) |
| `ChildSource` | the child's side | `ScriptedChild` (T0, T1), `SimulatedChild` (T2), `VoicedChild` (T3) | the same |
| `ChildVoice` | a synthetic child voice | scripted rigs | `006`'s voice rig (not built) |
| `ForkPort` | `001`'s `fork_from_checkpoint` | the reference harness | `001`'s test port |
| `PartnerAdapter` | a partner's exact configuration and measurements | scripted partners | `006`'s and `010`'s adapters |
| `TranscriptSource` | the redacted transcript a judge sees | scripted | `001`'s store through its redaction |
| `RecordingStore` | recorded model outputs by request hash (T1) | `InMemoryRecordings` | `FileRecordings` |
