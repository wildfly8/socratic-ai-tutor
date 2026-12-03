---
description: "Tasks of the curriculum context"
---

# Tasks: Curriculum

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T002 [P] Migration `src/socratic_ai_tutor/curriculum/adapters/migrations/0001_curriculum.sql` with the published-content
  trigger (CUR-D8). Not built: it needs the PostgreSQL adapter (T038) to be verified, and an unverified migration is not
  shipped; PostgreSQL 16 is installed here (`tests/pg.py` gives a throwaway database), so T038 can be done next

### Phase 3: Invariant evidence (tests first)

- [ ] T038 [P] The PostgreSQL variants of the evidence: a `PlanRepository` and `RetrievalIndex` over schema `curriculum`
  (`adapters/pg_curriculum.py`, on `asyncpg`, behind the ports the in-memory catalog implements), run against
  `tests/pg.py`: CUR-I3's trigger refuses an update of a published version's content under the application role, CUR-P1's
  publication killed mid-transaction leaves neither the status nor the rows and retrieval after a fork returns the pinned
  assets, CUR-I2's seed course publishes with `005`'s stub, CUR-I1's course import refuses a cyclic file; the CLI wired to it

### Phase 4: Scenarios

- [ ] T033 [US1] MVP course content: the words in sets A, B, C, the plans and assessment pictures in `content/curriculum/`;
  blocked on CUR-Q2 (pictures) and CUR-Q3 (educators). The format, the importer and an invented seed course that publishes
  are built (T031, `tests/fixtures/curriculum/content`)

### Final phase

- [ ] T091 The nightly job of the audit (T090): the retrieval log's real sink and its schedule (`009-platform`); the audit
  function over a log and the index is built

## Done

- [x] T001 Package skeleton `src/socratic_ai_tutor/curriculum/{domain,application,adapters,contracts}/__init__.py` (CUR-2026-11-28)
- [x] T010 `LeakSpec`, `leaks`, `normalize` and `has_hangul` in `src/socratic_ai_tutor/shared/lexicon.py` (FR-CUR-1, CUR-D11, CUR-D16;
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
  `readability.py` in `src/socratic_ai_tutor/curriculum/domain/`
- [x] T031 [US1] Importer, review packet, approve and publish CLI (CUR-D7): `adapters/yaml_lite.py`,
  `adapters/content_files.py`, `adapters/cli.py`, `application/workflow.py`, `application/review_packet.py`; the CLI runs
  against injected services, and its PostgreSQL wiring is T038
- [x] T032 [US3] Retrieval (structured by step, interest variants) in `application/retrieval.py`, the `CurriculumPort` and
  `AssessmentPort` reader in `application/reader.py` (FR-CUR-5, CUR-D15)
- [x] T032a The `WordLabels` port in `curriculum.contracts` and its implementation on `CurriculumReader` (CUR-D19): `002`'s T040
  can swap its stand-in and its own `ItemRef` for `curriculum.contracts.WordLabels` and `curriculum.contracts.ItemRef`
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

## Phase 7: Convergence

*Trimmed on 2026-12-03 for the removal of the group program and the former partner and removed AI-literacy source: T094 and T095 (group texts and authors' directory) are removed; T092, T093 and T096 stay.*

- [ ] T092 CRITICAL: Run `tools/run_mutmut.py curriculum --fresh` to the end (the last two runs stopped at 54.5 % and 51.4 % with about 2,000 mutants never checked; the record of 2026-12-02 reads 0 of 800 and 0 of 3,732), once the runner's copy of a changed non-Python file is fixed (`009`, `tools/run_mutmut.py` `sync_tree`), triage the survivors of `application/review_packet.py` and the domain, add tests until the scores are at least 90 % (domain) and 80 % (application), and write the figures into plan.md "As built" per Constitution III, SC-CUR-3 (missing)
- [ ] T093 HIGH: Bring `curriculum` to the change gate's standard: mypy strict on domain and application (52 recorded findings) and ruff (45 recorded in `src` and its three test trees) to zero, then delete the records from `[tool.socratic_ai_tutor.gate]` and add the paths to `strict` per Constitution Quality Gates (partial)
- [ ] T096 Amend the stale statements: "NOT MEASURED YET" for mutmut once T092 lands, the T002, T038 and T091 blockers (PostgreSQL 16 is available through `tests/pg.py` and `009`'s scheduler exists, PLT-D26), and invariants.md lists PostgreSQL integration evidence for CUR-I1, CUR-I2, CUR-I3 and CUR-P1 that exists only as the open T038 per Constitution II, Constitution III item 4 (contradicts)
