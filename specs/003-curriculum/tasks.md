---
description: "Tasks of the curriculum context"
---

# Tasks: Curriculum

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T001 Package skeleton `src/arkacademy/curriculum/{domain,application,adapters,contracts}/__init__.py`
- [ ] T002 [P] Migration `src/arkacademy/curriculum/adapters/migrations/0001_curriculum.sql` with the published-content
  trigger (CUR-D8)

### Phase 2: Foundational

- [ ] T010 `LeakSpec` and `leaks` in `src/arkacademy/shared/lexicon.py` with metamorphic property tests in
  `tests/property/shared/test_lexicon.py` (FR-CUR-1; used by TUT-I6)
- [ ] T011 Catalog generators (items, plans, versions, approvals, assets) in `tests/property/curriculum/strategies.py`

### Phase 3: Invariant evidence (tests first)

- [ ] T020 [P] CUR-I1 evidence: property suite, mutants `mu-1`…`mu-3`, unit and import integration tests in
  `tests/property/curriculum/test_course.py`
- [ ] T021 [P] CUR-I2 evidence: property suite with licences, Korean lines and transliterations, mutants `mu-1`…`mu-6`,
  publication integration test in
  `tests/property/curriculum/test_publication.py`
- [ ] T022 [P] CUR-I3 evidence: property suite, mutants `mu-1`…`mu-2`, trigger integration test in
  `tests/property/curriculum/test_immutability.py`
- [ ] T023 [P] CUR-P1 evidence: property suite over catalog histories, mutants `mu-1`…`mu-3`, crash-mid-publish
  integration test in `tests/integration/curriculum/test_retrieval.py`

### Phase 4: Scenarios

- [ ] T030 [US1] Domain aggregates `item.py`, `plan.py`, `course.py` in `src/arkacademy/curriculum/domain/`
- [ ] T031 [US1] Importer, review packet, approve and publish CLI in `src/arkacademy/curriculum/application/` (CUR-D7)
- [ ] T032 [US3] Retrieval adapter (structured by step, interest variants) in
  `src/arkacademy/curriculum/application/retrieval.py` (FR-CUR-5)
- [ ] T033 [US1] MVP course content: 18 words in sets A, B, C, 9 plans and assessment pictures in `content/curriculum/`;
  blocked on CUR-Q2 (pictures) and CUR-Q3 (educators)
- [ ] T034 [P] [US4] Ark Academy anti-corruption layer `src/arkacademy/curriculum/adapters/ark_import.py`; blocked on
  CUR-Q1
- [ ] T035 [US6] Source and licence on assets, the `admits` table, the licence check at publication (FR-CUR-8, CUR-D9)
- [ ] T036 [US7] Hangul transliterations and loanword forms in `LeakSpec` and `leaks` (eojeol-initial match), Korean-transfer
  pronunciations, with their generators and educator review (FR-CUR-1, CUR-D11)
- [ ] T037 Korean L1 lines per graded step, bilingual approval (FR-CUR-9, CUR-D10; wording `001` TUT-Q6)

### Final phase

- [ ] T090 Nightly audit of retrieval logs against the index (SC-CUR-2)

## Done

Nothing yet.

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `curriculum/domain` and `shared/lexicon.py`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
