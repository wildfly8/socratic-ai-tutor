# Plan: Curriculum

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-27 (CUR-2026-11-27 b)

## Decisions in force

Domain decisions CUR-D1 to CUR-D6 and CUR-D9 to CUR-D11 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| CUR-D7 | MVP authoring in YAML (`content/curriculum/`), imported as drafts; educator review from a generated packet; approvals and publication by CLI | Auditable, versioned in git, no authoring UI to build for the MVP (constitution IX); educators review a readable packet, not the repository |
| CUR-D8 | Schema `curriculum`: items, item versions, assets, approvals (by hash), plans, plan versions, courses, `retrieval_index` (no update grant; a trigger refuses content updates of published versions) | A1 and S2 of CUR-P1; CUR-I3 enforced by the database as well as by the aggregate |

## How the code realises the spec

```text
src/arkacademy/curriculum/
├── domain/        # item.py, plan.py (status, Complete, Approved), course.py (prerequisites)
├── application/   # importer.py, review_packet.py, publish.py (checks, pre-approval via 005, index rows), retrieval.py
├── adapters/      # pg_curriculum.py, ark_import.py (ACL to Ark Academy's materials, CUR-Q1), day_of_ai.py (later, CUR-Q5)
└── contracts/     # the published language of contracts/curriculum-api.md
src/arkacademy/shared/lexicon.py   # LeakSpec, leaks (semantics owned here)
content/curriculum/                # YAML sources of the MVP course (CUR-D1)
```

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: PostgreSQL 16, schema `curriculum` (pgvector only when semantic retrieval
is added, CUR-Q4) · **Testing**: pytest, Hypothesis (catalog generators, metamorphic `leaks` properties), mutmut (≥ 90 %
on `curriculum/domain` and `shared/lexicon.py`) · **Constraints**: content files hold no child data

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| CUR-I1 | `course.py` guards | random DAGs with a consistent order | `mu-1`…`mu-3` | YAML import refuses cycles | — |
| CUR-I2 | `plan.py` `Publish` guard; `lexicon.py` | versions in every status with stale and fresh approvals, licences and Korean lines | `mu-1`…`mu-6` | seed course publishes; pre-approval stub | — |
| CUR-I3 | `plan.py`, database trigger | published and retired versions | `mu-1`…`mu-2` | trigger refuses updates | — |
| CUR-P1 | `publish.py`, `retrieval.py` | catalogs with drafts and assessment assets | `mu-1`…`mu-3` | crash mid-publish; retrieval after fork | — |

## Constitution check

- [x] No child data in content; every spoken fallback pre-approved (I)
- [x] Context created on the owner's request of 2026-11-27 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] No model decides content; models only pre-check through `005` (IV)
- [x] Pinned versions make resume exact (V)
- [x] Golden scenarios GS-LEAK, GS-RES-06, GS-TOTAL-01 (VI)
- [x] Pictures are output only (VII); no content in telemetry beyond ids (VIII); no vector store until needed (IX)

## As built and measurements (newest first)

Nothing is built yet.

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
