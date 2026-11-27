# Plan: Family and consent

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-27 (FAM-2026-11-27 c)

## Decisions in force

Domain decisions FAM-D1 to FAM-D8 and FAM-D11 to FAM-D13 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| FAM-D9 | `family.contracts.ChildGate` is the only way to obtain a `GateToken`; repositories of every context take a `GateToken` argument, valid only in the transaction that produced it (a token carries the transaction id and is checked) | A3 and S1–S2 of FAM-P1 made structural; an import contract keeps raw SQL on child-data tables inside repositories |
| FAM-D10 | The purge job runs as the owner database role, schema by schema, from a deletion manifest each context registers (`001` events and checkpoints, `002`, `005` per legal advice, `006` audio, `008`), and records completion per schema | FR-FAM-7 and SC-FAM-2 auditable; the application role cannot delete event rows (`001` A1) |

## How the code realises the spec

```text
src/arkacademy/family/
├── domain/        # household.py, child_gate.py (the commands of invariants.md)
├── application/   # consent.py (verification, disclosure, AI notice), gate_service.py (co-transactions, tokens, permits), revocation.py (closes open lessons), reconsent.py (FAM-D11), purge.py
├── adapters/      # pg_family.py, verification.py (ACL: the pilot's signed-consent records from Ark Academy, later a Korean identity-verification provider, or a US VPC vendor; FAM-D5)
└── contracts/     # ChildGate, GateToken, GuardianContact, deletion and safety_ack events
web/               # parent portal: account, consent, child profile, limits, start and stop, safety acknowledgement, deletion
```

## Technical context

**Language/runtime**: Python 3.12; TypeScript (React) for the portal · **Storage**: PostgreSQL 16, schema `family` ·
**Testing**: pytest, Hypothesis (gate state machine; multi-writer protocol model), concurrent-transaction integration
tests against PostgreSQL, mutmut (≥ 90 % on `family/domain`) · **Constraints**: no child personal data beyond FAM-D1;
guardian contact details are personal data of the guardian and never reach telemetry

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| FAM-I1 | `child_gate.py` consent commands | every consent state, scopes, epochs | `mu-1`…`mu-3` | verification stub required | — |
| FAM-I2 | `child_gate.py` lease commands | ledgers near the limit, overruns | `mu-1`…`mu-3` | midnight-spanning lesson | — |
| FAM-I3 | `child_gate.py` guards | leases and blocks in every combination | `mu-1`…`mu-3` | concurrent starts | — |
| FAM-P1 | `gate_service.py` tokens, all repositories | gate status, writers with tokens, open lessons | `mu-1`…`mu-3` | revocation races with three writers; purge completeness | SHOULD |
| FAM-P2 | `GateToken.permits`, every outbound adapter, the registry | registries, disclosures, adapters with entries and tokens | `mu-1`…`mu-4` | registry entry change versus old disclosures; recording fake processor; import contract | — |

## Constitution check

- [x] Consent before data under the family's jurisdiction (PIPA for the pilot), cut-off after revocation, minimization, transfers only to disclosed processors (FAM-P2), the AI notice (I)
- [x] Context created on the owner's request of 2026-11-27; the one transaction exception is a labelled decision (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] No model in this context (IV)
- [x] Leases make resume device-independent (V)
- [x] Golden scenarios GS-CONSENT, GS-SAFE-01, GS-RES-07 (VI)
- [x] No new modality (VII; the `vision` scope exists for the gate, unused in the pilot); guardian and child data out of telemetry (VIII); no new infrastructure (IX)
- [x] Disclosures state what is actually done with the data; no payment data held (X)

## As built and measurements (newest first)

Nothing is built yet.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| Two aggregates written in one transaction (FAM-D3) | Linearizable consent, safety and lease checks | Eventual consistency lets a revoked or blocked child start or continue a lesson in the window (FAM-P1, SAF-P1 CTIs) |
