# Plan: Evaluation

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-27 (EVL-2026-11-27 b)

## Decisions in force

Domain decisions EVL-D1 to EVL-D8 and EVL-D11 to EVL-D13 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| EVL-D9 | The scenario runner is a pytest plugin (`tests/golden/`) that loads suites, drives `001`'s turn graph through its test ports per tier, evaluates the hard assertions after every step with the same predicate functions as the property tests, and writes attempts to the `evaluation` schema | One harness for CI and releases; assertions shared with the property suites, so a golden failure and a property failure mean the same thing |
| EVL-D10 | Judging and calibration run as offline jobs over stored transcripts through the model gateway (Message Batches when EVL-Q4 allows, synchronous otherwise); the review page is a minimal authenticated web page for educators | Judging is not latency-sensitive; educators need a simple blinded form, not a product |

## How the code realises the spec

```text
src/arkacademy/evaluation/
├── domain/        # suite.py, rubric.py, judge.py (config, calibration, eligible), run.py (cells, attempts, gate), review.py (batch, project, overlap), capability.py (CapabilityBenchmark, validated)
├── application/   # runner tiers (t0..t3), simulator.py (personas), judging.py, calibration.py, sampling.py, verdict.py (signing)
├── adapters/      # pg_evaluation.py, review_page (web), recordings store (T1)
tests/golden/      # scenarios/<family>/<id>.yaml, suites/, predicates.py, conftest.py (the plugin)
```

**The release pipeline**: build → T0, T1 (CI) → T2 and T3 on the candidate digest → judging of T2 transcripts by eligible
configurations → educator spot review of the run's flagged transcripts → safety signature → pinning of the child-path
capability validations (EVL-I6) → `IssueVerdict` → signed verdict → `009`'s deploy job (EVL-P1).

**The technical track** (parallel, December–January): capability benchmarks for recognition on Korean children's English
(the bake-off, `006`), the Korean partner's group audio (`006` FR-VOX-10) and Nuance Lab's observations (`010` FR-VIS-5),
with thresholds fixed first (EVL-Q5); a capability report for the fundraising review (SC-EVL-7).

**The pilot loop**: nightly judging of the day's lessons; weekly educator review batch (FR-EVL-8); the overlap feeds the
drift alarm of FR-EVL-7.

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: PostgreSQL 16, schema `evaluation`; transcripts referenced by session
id (they stay in `001`'s store) · **Models**: `claude-opus-5-5` for the child simulator and judges (effort high for
judges), through the model gateway; no sampling parameters · **Testing**: pytest, Hypothesis, mutmut (≥ 90 % on
`evaluation/domain`) · **Constraints**: judges never see build, variant or arm; pilot transcripts redacted

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| EVL-I1 | `suite.py`, `rubric.py`, `judge.py` | versions in both states, referencing runs | `mu-1`…`mu-2` | pinned hashes round trip | — |
| EVL-I2 | `run.py` | runs with partial attempts | `mu-1`…`mu-3` | concurrent verdicts | — |
| EVL-I3 | `run.py` (`gate`) | attempt histories with flaky failures; missing or stale capability validations | `mu-1`…`mu-5` | full T0/T1 run | — |
| EVL-I4 | `judge.py` (`eligible`) | configurations, calibrations, scores | `mu-1`…`mu-3` | calibration job | — |
| EVL-I5 | `review.py` | batches with hidden fields | `mu-1`…`mu-3` | review page fields | — |
| EVL-I6 | `capability.py` | benchmarks with partial runs, foreign configurations, expiry edges | `mu-1`…`mu-4` | adapter reports its configuration hash; release pins validations | — |
| EVL-P1 | `verdict.py`, `009` deploy job | builds, runs, verdicts, suite versions | `mu-1`…`mu-3` | staging dry-run deploys | — |
| EVL-P2 | runner, turn-graph state keys | shuffled parallel completions | `mu-1`…`mu-3` | T1 suite twice | — |

## Constitution check

- [x] Redacted transcripts; judges blind; no child data in the repository (I)
- [x] Context created on the owner's request of 2026-11-27 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] Models judge and simulate; the gate is a deterministic function (IV)
- [x] Counterfactual scenarios and the crash matrix test resumption (V)
- [x] Layers 1 and 2 here, layer 3 in `008` (VI)
- [x] Vision is evaluated only as a PoC capability, never in the pilot build (VII); judge prompts hold no identities (VIII); one runner, no new services (IX)
- [x] Partner claims count only as capability benchmarks of the exact configuration; three levels of evidence, none substituting for another (X)

## As built and measurements (newest first)

Nothing is built yet.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
