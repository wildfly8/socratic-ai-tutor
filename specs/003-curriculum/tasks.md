---
description: "Tasks of the curriculum context"
---

# Tasks: Curriculum

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T002 [P] Migration `src/arkacademy/curriculum/adapters/migrations/0001_curriculum.sql` with the published-content
  trigger (CUR-D8). Not built: it needs the PostgreSQL adapter (T038) to be verified, and an unverified migration is not
  shipped; PostgreSQL 16 is installed here (`tests/pg.py` gives a throwaway database), so T038 can be done next

### Phase 3: Invariant evidence (tests first)

- [ ] T038 [P] The PostgreSQL variants of the evidence: a `PlanRepository` and `RetrievalIndex` over schema `curriculum`
  (`adapters/pg_curriculum.py`, on `asyncpg`, behind the ports the in-memory catalog implements), run against
  `tests/pg.py`: CUR-I3's trigger refuses an update of a published version's content under the application role, CUR-P1's
  publication killed mid-transaction leaves neither the status nor the rows and retrieval after a fork returns the pinned
  assets, CUR-I2's seed course publishes with `005`'s stub, CUR-I1's course import refuses a cyclic file; the CLI wired to it

### Phase 4: Scenarios

- [ ] T033 [US1] MVP course content: 18 words in sets A, B, C, 9 plans and assessment pictures in `content/curriculum/`;
  blocked on CUR-Q2 (pictures) and CUR-Q3 (educators). The format, the importer and an invented seed course that publishes
  are built (T031, `tests/fixtures/curriculum/content`)
- [ ] T039 [P] [US4] Contract tests of `ark_import` against Ark Academy's real export and its licence terms; blocked on CUR-Q1
  (the layer is built against the record the spec describes, with invented fixtures)

### Final phase

- [ ] T091 The nightly job of the audit (T090): the retrieval log's real sink and its schedule (`009-platform`); the audit
  function over a log and the index is built

## Done

- [x] T001 Package skeleton `src/arkacademy/curriculum/{domain,application,adapters,contracts}/__init__.py` (CUR-2026-11-28)
- [x] T010 `LeakSpec`, `leaks`, `normalize` and `has_hangul` in `src/arkacademy/shared/lexicon.py` (FR-CUR-1, CUR-D11, CUR-D16;
  used by TUT-I6); examples in `tests/unit/shared/test_lexicon.py`, metamorphic and oracle properties in
  `tests/property/curriculum/test_lexicon.py` (the path of the task amended: the build may edit only these directories);
  mutmut over the module: 196 of 196 mutants killed
- [x] T011 Catalog generators and independent oracles in `tests/property/curriculum/{strategies,oracles,builders}.py`: valid
  invented lessons, a catalogue of defects that each break one thing (so the expected verdict is known by construction),
  plan versions in every status with stale approvals, courses with forward-only edges
- [x] T020 [P] CUR-I1 evidence: `pt-init`, `pt-step` (courses drawn from J, every command, a plain model as the oracle, with
  the exact reason for a refusal), `pt-trace` (a ghost model and the replay of the log) in
  `tests/property/curriculum/test_course.py`; unit tests (`tests/unit/curriculum/test_course.py`); integration: a course file
  with a cycle is refused (`tests/integration/curriculum/test_content_files.py`, against the in-memory store; the PostgreSQL
  variant is T038); mutants `mu-1`…`mu-3` killed (`tools/run_mutants.py`)
- [x] T021 [P] CUR-I2 evidence: `tests/property/curriculum/test_publication.py` (`pt-init`, `pt-step` over plan versions in
  every status with random and stale approval sets and licences, publication exactly when an independent reading of the spec
  says so, `pt-trace`), unit tests (`tests/unit/curriculum/test_plan.py`, `tests/unit/shared/test_lexicon.py`), integration
  (`tests/integration/curriculum/test_workflow.py`, `test_content_files.py`: the seed course publishes through `005`'s
  stub); mutants `mu-1`…`mu-6` killed
- [x] T022 [P] CUR-I3 evidence: `tests/property/curriculum/test_immutability.py` (`pt-init`, `pt-step`, `pt-trace` over
  catalogs of versions with a ghost of what each published version looked like), unit tests, integration (the store refuses a
  content update of a published version; a lesson pinned to a version keeps it); mutants `mu-1`…`mu-2` killed; the
  database trigger is T002 and T038
- [x] T023 [P] CUR-P1 evidence: `tests/property/curriculum/test_retrieval.py` (`pt-init`, `pt-step` over catalogs with
  published versions, drafts and assessment pictures attached to steps, `pt-trace`), unit and integration tests
  (`tests/integration/curriculum/test_retrieval.py`: the crash between the index rows and the status leaves neither);
  mutants `mu-1`…`mu-3` killed
- [x] T030 [US1] Domain: `item.py`, `plan.py`, `course.py` and their parts `content.py`, `canonical.py`, `licence.py`,
  `readability.py` in `src/arkacademy/curriculum/domain/`
- [x] T031 [US1] Importer, review packet, approve and publish CLI (CUR-D7): `adapters/yaml_lite.py`,
  `adapters/content_files.py`, `adapters/cli.py`, `application/workflow.py`, `application/review_packet.py`; the CLI runs
  against injected services, and its PostgreSQL wiring is T038
- [x] T032 [US3] Retrieval (structured by step, interest variants) in `application/retrieval.py`, the `CurriculumPort` and
  `AssessmentPort` reader in `application/reader.py` (FR-CUR-5, CUR-D15)
- [x] T032a The `WordLabels` port in `curriculum.contracts` and its implementation on `CurriculumReader` (CUR-D19): `002`'s T040
  can swap its stand-in and its own `ItemRef` for `curriculum.contracts.WordLabels` and `curriculum.contracts.ItemRef`
- [x] T034 [P] [US4] Ark Academy anti-corruption layer `adapters/ark_import.py` against the record the spec describes (invented
  fixtures, contract tests in `tests/contract/curriculum/`), and the later Day of AI layer `adapters/day_of_ai.py`; the real
  export is T039
- [x] T035 [US6] Source and licence on assets (part of the hash), the `admits` table in `domain/licence.py`, the licence check
  at publication (`plan.licence_gaps`; FR-CUR-8, CUR-D9, CUR-D12)
- [x] T036 [US7] Hangul transliterations in `LeakSpec` and `leaks` (eojeol-initial match, CUR-D16), the generators of
  proposals in `domain/leakgen.py` (inflections, transliteration from phonemes, Korean-transfer spellings), the educator's
  approval of an item's lexical data by hash (`plan.approval_gaps`)
- [x] T037 Korean L1 lines per graded step, approved by a bilingual educator, leak-checked, required when `l1Support` is
  `hints` (FR-CUR-9, CUR-D10; wording `001` TUT-Q6)
- [x] T090 The audit of retrieval logs against the index (`application/audit.py`, SC-CUR-2); its schedule is T091

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `curriculum/domain` and `shared/lexicon.py`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real child data committed
