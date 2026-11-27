# Plan: Safety and guardrails

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-27 (SAF-2026-11-27 b)

## Decisions in force

Domain decisions SAF-D1 to SAF-D8 and SAF-D11 to SAF-D13 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| SAF-D9 | Rule sets (lexicons, patterns, persona rules, readability limits) live in `content/safety/*.yaml`, reviewed by the owner and a child-safety adviser, and compiled into a policy version; classifier prompts are versioned files whose hash is part of the policy version | Every verdict names a reproducible policy; rule changes are reviewable diffs |
| SAF-D10 | Guardian notices go through a notification provider behind an anti-corruption layer (a Korean business messaging or SMS provider for the pilot, email in the US), with retries (5 attempts over 15 minutes) and a dead-letter to the reviewer; the provider is a processor of the registry (FAM-P2) | SAF-P1 (c), SC-SAF-3 |

## How the code realises the spec

```text
src/arkacademy/safety/
├── domain/        # policy.py, verdict.py (decide_input, decide_output: total functions), incident.py
├── application/   # guards.py (floor, safety and grounding classifiers via model gateway), preapproval.py, incident_consumer.py, notifier.py, review.py
├── adapters/      # pg_safety.py, classifier_claude.py, grounding_claude.py, notify_kr.py, email.py
└── contracts/     # contracts/guard-port.md
content/safety/    # rule sets, scripts (pre-approved at publication), red-team corpus index (corpus stored outside the repo if it contains anything sensitive)
```

Latency: the input guard runs in parallel with `001`'s understanding (TUT-D16); the output guard's deterministic checks take
milliseconds and its classifier is the 200 ms stage of `001`'s latency budget.

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: PostgreSQL 16, schema `safety` · **Models**: `claude-haiku-5-5` through
the model gateway, thinking off, structured output, no sampling parameters · **Testing**: pytest, Hypothesis (result-type
grids, parser fuzzing, protocol model of escalation), mutmut (≥ 90 % on `safety/domain`), red-team golden scenarios in
`007` · **Constraints**: no transcript in emails or telemetry

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| SAF-I1 | `verdict.py`, `preapproval.py` | stores with random verdicts and approvals | `mu-1`…`mu-3` | grants refuse updates | — |
| SAF-I2 | `decide_output` | grids of check results, safety and grounding classifier results and errors | `mu-1`…`mu-4` | record/replay gateway with faults | — |
| SAF-I3 | `incident.py` | incidents in every status | `mu-1`…`mu-3` | change-log round trip | — |
| SAF-P1 | co-transaction, consumers | unsafe events, blocks, outbox, incidents, notices | `mu-1`…`mu-3` | start racing an escalation; flaky email | — |

## Constitution check

- [x] Every utterance guarded or pre-approved; fail closed; escalation to a guardian in the family's language and channel; minimization with Korean patterns (I)
- [x] Context created on the owner's request of 2026-11-27 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] Models classify only; decisions are deterministic functions of their results (IV)
- [x] Escalation survives crashes (V)
- [x] Red-team golden scenarios GS-SAFE (VI)
- [x] No new modality (VII); no transcript in telemetry or notices (VIII); one notification provider per jurisdiction (IX)
- [x] No unsupported claim reaches a child (grounding check, SAF-I2); an incident is a flag for review, never a finding about a family (X)

## As built and measurements (newest first)

Nothing is built yet.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
