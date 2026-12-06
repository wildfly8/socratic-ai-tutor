---
description: "Tasks of the curriculum context"
---

# Tasks: Curriculum

**Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md) · **Invariants**: [invariants.md](./invariants.md)

**Tests**: required, written first and failing first (constitution III).

## Open tasks

### Phase 1: Setup

- [ ] T002 [P] Migration `src/socratic_ai_tutor/curriculum/adapters/migrations/0001_curriculum.sql` with the tables of data-model §11 (inquiry versions, approvals,
  pre-approvals, courses, the retrieval index, imports) and the published-content trigger (CUR-D8; re-planned 2026-12-03 b for the inquiry model). Not built: it needs the
  PostgreSQL adapter (T038) to be verified, and an unverified migration is not shipped; PostgreSQL 16 is installed here (`tests/pg.py` gives a throwaway database), so T038
  can be done after the domain and the application of phase 8

### Phase 3: Invariant evidence (tests first)

- [ ] T038 [P] The PostgreSQL variants of the evidence: an `InquiryRepository` and `RetrievalIndex` over schema `curriculum`
  (`adapters/pg_curriculum.py`, on `asyncpg`, behind the ports the in-memory catalog implements), run against
  `tests/pg.py`: CUR-I3's trigger refuses an update of a published version's content under the application role, CUR-P1's
  publication killed mid-transaction leaves neither the status nor the rows and retrieval after a fork returns the pinned
  material, CUR-I2's synthetic course publishes with `005`'s stub and the approvals are append-only, CUR-I1's course import refuses a cyclic file; the CLI wired to it
  (re-planned 2026-12-03 b: inquiries)

### Final phase

- [ ] T091 The nightly job of the audit (T090): the retrieval log's real sink and its schedule (`009-platform`); the audit
  function over a log and the index is built

## Done

*Note (2026-12-03 b): the tasks below were done for the earlier word-item and lesson-plan design. The redefinition re-makes the code and the evidence of T001, T010, T011, T020 to T023, T030 to T032a and
T090 (phase 8, T102 to T117); T036 and T037 describe withdrawn features (Hangul transliterations, first-language lines) and are marked withdrawn; T035 stands (the licence table keeps `in-house` only).*

- [x] T033 WITHDRAWN 2026-12-03 b (was open): the earlier MVP course content, "the words in sets A, B, C, the plans and assessment pictures in `content/curriculum/`" (blocked on CUR-Q2 and CUR-Q3): the word, picture and plan
  content is withdrawn with the vocabulary design; the first course is now inquiries from the owner's essays, T101 (owner) and T118
- [x] T001 Package skeleton `src/socratic_ai_tutor/curriculum/{domain,application,adapters,contracts}/__init__.py` (CUR-2026-11-28)
- [x] T010 (2026-12-06: the names `LeakSpec`, `leaks` and `has_hangul` and the unit file are deleted, T103) `LeakSpec`, `leaks`, `normalize` and `has_hangul` in `src/socratic_ai_tutor/shared/lexicon.py` (FR-CUR-1, CUR-D11, CUR-D16;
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
- [x] T036 [US7] WITHDRAWN 2026-12-03 b (Hangul transliterations and Korean-transfer spellings: English only; CUR-D11): Hangul transliterations in `LeakSpec` and `leaks` (eojeol-initial match, CUR-D16), the generators of
  proposals in `domain/leakgen.py` (inflections, transliteration from phonemes, Korean-transfer spellings), the educator's
  approval of an item's lexical data by hash (`plan.approval_gaps`)
- [x] T037 WITHDRAWN 2026-12-03 b (first-language lines: English only; CUR-D10): Korean L1 lines per graded step, approved by a bilingual educator, leak-checked, required when `l1Support` is
  `hints` (FR-CUR-9, CUR-D10; wording `001` TUT-Q6)
- [x] T090 The audit of retrieval logs against the index (`application/audit.py`, SC-CUR-2); its schedule is T091

## Verification before closing a change

*A standing checklist, not open work: it is applied to every change and answered in that change's own History entry, so
these boxes stay unticked.*

- [ ] Unit, property, integration green; mutmut ≥ 90 % on `curriculum/domain` and `shared/lexicon.py`; curated mutants killed
- [ ] `python3 tools/check_invariants.py` passes
- [ ] The spec's History, Current model, Decisions in force and invariants are amended
- [ ] No secrets and no real learner data committed

## Phase 7: Convergence

*Trimmed on 2026-12-03 for the removal of the group program and the former partner and removed AI-literacy source: T094 and T095 (group texts and authors' directory) are removed; T092, T093 and T096 stay.*

- [ ] T092 CRITICAL: Run `tools/run_mutmut.py curriculum --fresh` to the end (the last two runs stopped at 54.5 % and 51.4 % with about 2,000 mutants never checked; the record of 2026-12-02 reads 0 of 800 and 0 of 3,732), once the runner's copy of a changed non-Python file is fixed (`009`, `tools/run_mutmut.py` `sync_tree`), triage the survivors of `application/review_packet.py` and the domain, add tests until the scores are at least 90 % (domain) and 80 % (application), and write the figures into plan.md "As built" per Constitution III, SC-CUR-3 (missing)
- [ ] T093 HIGH: Bring `curriculum` to the change gate's standard: mypy strict on domain and application (52 recorded findings) and ruff (45 recorded in `src` and its three test trees) to zero, then delete the records from `[tool.socratic_ai_tutor.gate]` and add the paths to `strict` per Constitution Quality Gates (partial)
- [ ] T096 Amend the stale statements: "NOT MEASURED YET" for mutmut once T092 lands, the T002, T038 and T091 blockers (PostgreSQL 16 is available through `tests/pg.py` and `009`'s scheduler exists, PLT-D26), and invariants.md lists PostgreSQL integration evidence for CUR-I1, CUR-I2, CUR-I3 and CUR-P1 that exists only as the open T038 per Constitution II, Constitution III item 4 (contradicts)

## Phase 8: The Socratic redefinition (CUR-2026-12-03 b)

*Specification only so far: nothing below is built. The order is that of plan.md, "As planned". Tests first: each evidence task writes its tests before the code of the task that enforces the invariant.*

- [ ] T100 [owner] Confirm or change the decisions CUR-D27 to CUR-D38 proposed by CUR-2026-12-03 b and CUR-D39 proposed by CUR-2026-12-03 c, and answer CUR-Q12 (the audience of the first inquiries), CUR-Q13 (the export of the essays and the private repository), CUR-Q14 (the
  readability limits) and CUR-Q15 (whether essay text may go to the model provider; no live drafting call before it) · owner · blocks every task below from T102
- [ ] T101 [owner] Name the reviewers (the owner or delegates; at least two people if one is to review what the other drafted, CUR-D36), choose the first essays (the first inquiries) and export them into `content/kb/` in the form of
  contracts/knowledge-base-importer.md; nothing is committed without the owner's word · owner · blocks SC-CUR-1, FR-CUR-7 and `007`'s first real inquiry (CUR-Q3, CUR-Q13); the build runs on synthetic essays meanwhile
  **Note (2026-12-03, CUR-2026-12-03 c)**: the coordinating session selected the first two essays *provisionally* under the owner's blanket instruction ("finish all above E2E autonomously"), exported them verbatim into `content/kb/` and had an assistant session draft `content/inquiries/drafts/zeno-and-incomplete-definition.yaml` and `lottery-propositions.yaml` (`ai-drafted`, route `assistant-session`, hashes `none`); this task stays open: **naming the reviewers, approving any text, publishing, and confirming or replacing the essays are the owner's** (T101, T118, CUR-Q13). The essay text was never sent to a model provider (CUR-Q15).
- [x] T102 Evidence first: inquiry builders with a catalogue of defects that each break one thing (a text that says a term in every role and position, a rubric form that no concealed term covers, a form shared between two claims, a missing
  text of each role, a stale approval, an unapproved AI-drafted unit, an unlicensed source, a malformed provenance, a missing `for_minors`), independent oracles for `Complete`, `LeakFree`, `Readable`, `Licensed`, `Approved`, `forbidden` and
  retrieval, and the Hypothesis strategies, in `tests/property/curriculum/{builders,oracles,strategies}.py` (CUR-I1, CUR-I2, CUR-I3, CUR-P1; data-model §3 to §6)
- [x] T103 [P] `shared/lexicon.py` re-made: `TermSpec`, `states` and `covers` replace `LeakSpec` and `leaks`, the Hangul transliteration, `has_hangul` and the Korean-word segmentation are deleted, `normalize` and the matching core stay; the examples in
  `tests/unit/shared/test_lexicon.py` and the metamorphic and oracle properties in `tests/property/curriculum/test_lexicon.py` re-made (case and punctuation invariance, a form injected as whole words is stated, an allow-pattern context is
  not, the spelled-out principal form); mutmut over the module at 100 % as before; `001` and `008` adopt the new names in their own tasks (CUR-D16, FR-CUR-1)
  **Last step done 2026-12-06:** `001` and `008` no longer import the old names, so `LeakSpec`, `leaks`, `has_hangul` and the Hangul transliteration are deleted from `shared/lexicon.py` (its `__all__` is `TermSpec`, `covers`, `normalize`, `states`), with their legacy tests
  (`tests/unit/shared/test_lexicon.py`, whose `normalize` examples `test_lexicon_terms.py` already carried, and `tests/property/curriculum/{test_lexicon_legacy,legacy_lexicon}.py`). The word definition has no Hangul class any more: a word is a run of Latin letters, of letters of another script (so a Korean particle glued to `valid` is still a word of its own) or of digits, and a form of a term is Latin letters and digits only (`_english`; a Hangul form, alone or glued to an English one, is refused as before). `normalize`, `states`, `covers` and `TermSpec` behave as before for every
  remaining test, which passed unchanged. The `hangul` record of `pyproject.toml` fell with it (`shared` 24 and `tests/property/curriculum` 96 to none, `tests/unit/shared` 383 to 33: the Hangul inputs that show a non-English text refused or kept apart).
- [x] T104 The domain `inquiry.py` with `content.py`, `readability.py` (limits per role) and `leakgen.py` (proposals of forms) in `src/socratic_ai_tutor/curriculum/domain/`: the content, the units and their hashes, `F_pre`, `F_exp`, `F_gen`,
  `Complete`, `LeakFree`, `Readable`, `Licensed`, `Approved`, the index rows, `decide` and `evolve` of the `Inquiry` aggregate; the earlier `plan.py` and `item.py` are deleted (FR-CUR-1 to FR-CUR-4, FR-CUR-8, CUR-D27 to CUR-D29, CUR-D32 to CUR-D36)
- [x] T105 The domain `course.py` over inquiries: `AddInquiry`, `RemoveInquiry`, `MoveInquiry`, `AddPrerequisite`, `RemovePrerequisite` (CUR-I1)
- [x] T106 [P] CUR-I1 evidence re-made: `pt-init`, `pt-step`, `pt-trace` in `tests/property/curriculum/test_course.py`, unit tests (`tests/unit/curriculum/test_course.py`), the course-file integration test (in memory; PostgreSQL is T038), and the
  three curated mutants `CUR-I1/mu-1` to `mu-3` re-made as patches against the new code, all killed
- [x] T107 [P] CUR-I2 evidence re-made: `tests/property/curriculum/test_publication.py` (inquiry versions in every status with random and stale approval sets, units of both authorships, leaking texts in every role and position, uncovered
  rubric terms, shared forms, licences; publication exactly when an independent reading of the spec says so), unit tests (`tests/unit/curriculum/test_inquiry.py`), integration (`tests/integration/curriculum/test_workflow.py`: the synthetic course
  publishes through `005`'s stub; an approval by an id outside the directory and by the drafter's id is refused, A4), and the six curated mutants `CUR-I2/mu-1` to `mu-6` re-made, all killed
- [x] T108 [P] CUR-I3 evidence re-made: `tests/property/curriculum/test_immutability.py`, unit tests, integration (the store refuses a content update of a published version; a changed essay makes a new draft version; a session pinned to a
  version keeps it), and the two curated mutants `CUR-I3/mu-1` and `mu-2` re-made, all killed; the database trigger is T002 and T038
- [x] T109 [P] CUR-P1 evidence re-made: `tests/property/curriculum/test_retrieval.py` (catalogs with published versions, drafts, assessment questions and materials of both usages, in both phases), unit and integration tests
  (`tests/integration/curriculum/test_retrieval.py`: the crash between the index rows and the status leaves neither), and the three curated mutants `CUR-P1/mu-1` to `mu-3` re-made, all killed
- [x] T110 The application: `InquiryWorkflow` (create draft, edit, approve, pre-approve, submit, publish, retire, fork), retrieval by question and phase, `CurriculumReader` (the `CurriculumPort`, `AssessmentPort` and `ConceptLabels`),
  `published.py`, the review packet (each pre-explanation text beside the claim's statement, and a warning for forms shared with claims of other published inquiries), the audits of SC-CUR-2 and SC-CUR-4 (FR-CUR-3, FR-CUR-5, FR-CUR-17, FR-CUR-18, FR-CUR-20, CUR-D37)
- [x] T111 The `KnowledgeBase` port, the admission policy (`application/admission.py`) and the directory adapter (`adapters/kb_directory.py`) with contract tests against a fixture export of synthetic essays that holds one file of each excluded
  kind (a subfolder file, a `README.md`, a non-markdown file, a file without front matter, an empty file, a symbolic link): `documents()` lists all, the policy admits only the essays, the hash is stable under CRLF; SC-CUR-5
  (FR-CUR-15, CUR-D30)
- [x] T112 The drafting step: `adapters/drafter.py` over `platform.contracts.model.SyncModelPort` (route `curriculum.draft`), the versioned prompt, the JSON schema of a draft, the total decoder, `RecordingModelPort` and `ReplayModelPort`,
  contract tests with recorded replies made from synthetic essays (a valid one, a malformed one, a refusal, a timeout, a missing recording), and the import-linter contract that the drafting adapter has no path to the workflow or to approval; no
  live call in CI, and none at all before CUR-Q15 (FR-CUR-16, CUR-D31)
  Built 2026-12-05: the no-path rule is held by AST tests (`tests/contract/curriculum/test_drafter.py`); the import-linter contract itself is `.importlinter`'s, which `009-platform` owns (proposed: `curriculum.adapters.drafter` may not import `curriculum.application.workflow`, `importer`, `curriculum.adapters.content_files` or `curriculum.adapters.memory`), and the route `curriculum.draft` is for `009` to register (done 2026-12-06, 009 T150: `ROUTE_MODEL` and `ROUTE_OPTIONS` in the adapter, `tests/contract/curriculum/test_drafter_route.py`, and the `.importlinter` contract `model-client-behind-the-drafter`).
- [x] T113 The draft and import use cases (`application/importer.py`) and the drift check: `draft` writes the draft file and the import record, `import` creates or edits drafts and reports `draft_in_progress`, a changed essay writes a proposal
  beside a changed draft, `drift` reports changed, renamed and missing sources; tests over the in-memory store and catalog (FR-CUR-6, FR-CUR-19, CUR-D38)
- [x] T114 The published language: `curriculum.contracts` replaced by the types and ports of contracts/curriculum-api.md; contract tests against the shapes `001`, `002` and `008` read (`tests/contract/curriculum/`); `001`, `002` and `008`
  adopt the names in their own tasks (CUR-D37)
- [x] T115 The authoring files and the CLI: `adapters/content_files.py` re-made for inquiry, course and draft files, `adapters/cli.py` with the commands of contracts/curriculum-api.md (`kb-list`, `draft`, `import`, `packet`, `approve`,
  `preapprove`, `submit`, `publish`, `retire`, `fork`, `drift`), run against injected services; the PostgreSQL wiring is T038 (CUR-D7, CUR-D17)
- [x] T116 Delete the code, tests and fixtures of the withdrawn design in the commits that replace them: `domain/plan.py`, `domain/item.py`, the picture, pronunciation and first-language parts of `domain/content.py`, the Hangul and
  Korean-transfer proposers of `domain/leakgen.py`, the interest variants of retrieval, `item_conflict`, the earlier published language and the unit, property, integration and contract tests and invented seed fixtures that covered them
- [x] T117 The 14 curated mutant patches re-made against the new code (`tests/mutants/CUR-I1/mu-1` to `mu-3`, `CUR-I2/mu-1` to `mu-6`, `CUR-I3/mu-1` and `mu-2`, `CUR-P1/mu-1` to `mu-3`: ids and counts unchanged), `python3 tools/run_mutants.py --only CUR-I1 --only
  CUR-I2 --only CUR-I3 --only CUR-P1` reports every one KILLED, `python3 tools/check_invariants.py --code --only CUR` passes, and the figures go into plan.md "As built" (with T092)
- [ ] T118 [owner] The first course: the reviewers review and approve the first inquiries unit by unit (an agent never runs `approve` or `publish` on real content), `005` pre-approves the spoken texts, the inquiries and the course are published,
  and the assessment questions are handed to `008` · owner (approves), `005` (pre-approval) · blocked on T101, T100 and the code wave; SC-CUR-1, FR-CUR-7
