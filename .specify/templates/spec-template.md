# Context: [CONTEXT NAME]

**Spec**: `specs/[NNN-context]` · **Code**: [CTX] · **Kind**: bounded context ([core | supporting | generic]) · **Status**: [Draft | Active] · **Last amended**: [DATE] ([label]: [change])

<!--
  A spec is a BOUNDED CONTEXT (DDD), not a feature (constitution, principle II). One spec per context. A later change is a
  dated amendment inside this file (History, and Current model when a decision changes); a change that spans contexts is an
  amendment in each context it changes, cross-linked. A new spec is created only for a new bounded context, with the
  owner's approval. Invariants and their proofs live in invariants.md (schema: .specify/templates/invariant-template.md).
-->

## 1. Boundary

- **Purpose**: [2-3 sentences: what this context is for, who uses it]
- **In scope**: [what it decides and does]
- **Out of scope**: [each item names the context that owns it, or "outside this repository"]
- **Owns**: code ([packages]), data ([schema, tables]), deployables and processes, supporting files
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|

## 2. Relations (context map)

| Other context | Relation (upstream / downstream, customer–supplier, conformist, published language, anti-corruption layer, partnership) | Through (contract, event, port, table) |
|---|---|---|

The Relation cell says what **this** context is to the one named in the first column, never the other way round. The
other context's spec holds the mirror row, and the two must agree.

## 3. Current model (as of [DATE])

What is true now, consolidated. A superseded decision does not stay here (it stays in History).

### User scenarios and acceptance

[Journeys in plain language, prioritized (P1, P2, P3), each independently testable; name the test or golden scenario that
accepts each one.]

### Requirements

- **FR-[CTX]-1**: [requirement, testable]

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| [Aggregate] | [CTX]-I1 | [statement]; proof and evidence in [invariants.md](./invariants.md) |
| [Process] | [CTX]-P1 | [statement] |

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|

### Success criteria and measurements

- **SC-[CTX]-1**: [measurable outcome, the method of measurement and, once measured, the number]

## 4. Open questions and pending owner decisions

- **[CTX]-Q1**: [question] · who decides · what it blocks

## 5. History (newest first)

One entry per change: date · change label · owner decision (quoted when there is one) · what changed in this context ·
status (proposed / implemented / superseded by ...).

- **[DATE]** · [label] · [owner decision] · [what changed] · [status]
