# Plan: Curriculum

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Data model**: [data-model.md](./data-model.md) · **Last amended**: 2026-12-03 (CUR-2026-12-03 b: the redefinition for the Socratic tutor, "As planned"; before: CUR-2026-12-03 and CUR-2026-11-28)

## Decisions in force

Domain decisions CUR-D1 to CUR-D6, CUR-D9 to CUR-D15 and CUR-D20 to CUR-D39 (the published language is CUR-D37) are in [spec.md](./spec.md); the technical decisions below are CUR-D7, CUR-D8 and CUR-D16 to CUR-D19.

| Label | Decision | Why |
|---|---|---|
| CUR-D7 | Authoring in YAML (`content/inquiries/`), imported as drafts; a draft file may be written by the drafting step and is edited by a reviewer in a pull request; review from a generated packet; approvals and publication by CLI (restated 2026-12-03 b) | Auditable, versioned in git, no authoring UI to build for the first release (constitution IX); reviewers read a packet that shows every unit with its hash, not the repository |
| CUR-D8 | Schema `curriculum`: inquiry versions, approvals (by hash), pre-approvals, courses, `retrieval_index` (no update grant), `imports` (no essay text); a trigger refuses content updates of published versions (data-model §11; restated 2026-12-03 b) | A1 and S2 of CUR-P1; CUR-I3 enforced by the database as well as by the aggregate |
| CUR-D16 | `shared.lexicon` reads a text as words: Unicode compatibility forms become plain letters first, then case is folded, then combining marks and invisible format characters are dropped, then the text is recomposed (lower case and stable for every character); a word is a run of letters or of digits, so a change of script ends a word; a form matches as consecutive whole words, the principal form spelled out is the letters of its words as words of their own whatever separates them, and a match wholly inside an allow-pattern does not count; a `TermSpec` refuses an empty list of forms and a form without a letter. The Hangul transliteration rule, `has_hangul` and the Korean-word segmentation are withdrawn; `LeakSpec` (`lexeme`, `variants`) and `leaks` become `TermSpec` (`forms`), `states` and `covers`, because the matcher now also reads the learner's words (a rubric's `accepts`, a misconception's `trigger`) (restated 2026-12-03 b; the rename is made in the code wave) | The contract says "NFKC, case-fold, punctuation and whitespace"; the build found that casefolding before decomposing lets a bold capital ("𝐁𝐑𝐀𝐕𝐄") and a combining mark that folds into a letter hide the term; the one matcher serves three roles, so its name no longer says "leak" |
| CUR-D17 | The authoring format is the YAML subset of `adapters/yaml_lite.py` (block mappings and lists, quoted strings, `\|` and `>` blocks, flow lists, comments; no anchors, tags or flow mappings), read without a dependency (Dependency Rule 4 and no PyYAML in `pyproject.toml`); inquiry and course files are told apart by their first key; a draft file is the same form with `authorship` marks; an inquiry is imported as a draft (edited in place if its latest version is a draft, a new version if that is published, left alone and reported if it is in review or holds an approval or a person's edit and the file is an untouched proposal) (restated 2026-12-03 b) | CUR-D7; `load` is total and its errors name a line, never the text |
| CUR-D18 | **Withdrawn 2026-12-03 b** (the published language of the earlier build: `Asset.content`, `PublishedPlan`, `PublishedItem`, `AssessmentAssets`; replaced by CUR-D37) | The word and plan language is withdrawn with the vocabulary design |
| CUR-D19 | `ConceptLabels` is a port of `curriculum.contracts` with the signature `002-learner-progress` declares (`async labels(concept_ids: Sequence[str]) -> Mapping[str, str]`): the label of each concept, by concept id, from the newest published or retired version that teaches it; an id no published version holds, or only a draft, is left out; `CurriculumReader` implements it (the reader's other ports are synchronous: the caller is async, the answer is already in memory) (restated 2026-12-03 b: concepts, not words) | `002` swaps its stand-in for this port and `ConceptRef`; a draft names no concept to a learner |

## How the code realises the spec

The tree below is the **planned** one (the earlier tree is replaced; "kept" says a module survives in shape). Nothing in it is built.

```text
src/socratic_ai_tutor/curriculum/
├── domain/        # pure: standard library and socratic_ai_tutor.shared only
│   ├── canonical.py   # kept: canonical JSON and the SHA-256 content hash (A2)
│   ├── content.py     # re-made: Source, Provenance, the unit kinds and roles, Usage, Phase
│   ├── licence.py     # kept: the fixed `admits(licence, use)` table, `in-house` only (CUR-D12)
│   ├── readability.py # re-made: limits per role, a parameter of Readable (CUR-D33)
│   ├── inquiry.py     # NEW, replaces plan.py and item.py: the content (claims, rubric, concealed terms, misconceptions, questions, materials), units and hashes,
│   │                  #   F_pre, F_exp, F_gen, Complete, LeakFree, Readable, Licensed, Approved, index rows, the Inquiry aggregate (decide, evolve)
│   ├── course.py      # re-made over inquiries (CUR-I1)
│   └── leakgen.py     # kept in part: proposals of forms (inflections) for a concealed term; the Hangul and pronunciation proposers are deleted
├── application/   # use cases and ports; no vendor, no framework
│   ├── ports.py       # InquiryRepository, RetrievalIndex, CourseRepository, ReviewerDirectory, KnowledgeBase, InquiryDrafter, 005's PreapprovalPort (stand-in), RetrievalLog, ImportLog
│   ├── workflow.py    # InquiryWorkflow: create draft, edit, approve, pre-approve, submit, publish (rows and status in one transaction), retire, fork
│   ├── admission.py   # NEW: the admission policy, "your essays only" (CUR-D30)
│   ├── importer.py    # NEW: the draft and import use cases and the drift check (CUR-D31, CUR-D38)
│   ├── retrieval.py   # re-made: by question and phase (FR-CUR-5, CUR-D35)      reader.py: CurriculumReader, the CurriculumPort, AssessmentPort and ConceptLabels
│   ├── published.py   # the domain's values mapped to the published language    review_packet.py   audit.py (SC-CUR-2, SC-CUR-4, SC-CUR-5)
├── adapters/      # the only place a format, a file or a model appears
│   ├── memory.py          # InMemoryCatalog (kept in shape: the schema's trigger and transaction in memory), reviewers, 005 stub, retrieval log, in-memory KnowledgeBase
│   ├── yaml_lite.py       # kept                      content_files.py: inquiry, course and draft files, the import as drafts (re-made)
│   ├── kb_directory.py    # NEW: the KnowledgeBase over content/kb/ (contracts/knowledge-base-importer.md)
│   ├── drafter.py         # NEW: the drafting step over platform.contracts.model.SyncModelPort, with RecordingModelPort and ReplayModelPort; prompts/draft_inquiry_v1.md
│   ├── cli.py             # re-made: the commands of contracts/curriculum-api.md
│   └── pg_curriculum.py, migrations/0001_curriculum.sql   # NOT BUILT (T002, T038)
└── contracts/     # the inquiry language of contracts/curriculum-api.md (standard library and the lexicon only)
src/socratic_ai_tutor/shared/lexicon.py   # TermSpec, states, covers, normalize (semantics owned here; used by 001, 003 and 008; Hangul removed)
tests/fixtures/curriculum/         # synthetic essays, a fixture export with one file of each excluded kind, recorded drafting replies, an invented seed course
content/kb/                        # the owner's exported essays: proprietary, read-only input; none until CUR-Q13 is answered
content/inquiries/                 # drafts and reviewed sources; none until the first real import
```

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: PostgreSQL 16, schema `curriculum` (pgvector only when semantic retrieval is added, CUR-Q4) · **Models**: only the drafting step, through
`platform.contracts.model` (`SyncModelPort`), on a route that carries no learner data; no model SDK in this context (Dependency Rule 3) · **Testing**: pytest, Hypothesis (inquiry generators, metamorphic
`states` properties), mutmut (≥ 90 % on `curriculum/domain` and `shared/lexicon.py`), recorded replies for the drafting step (never a live call in CI) · **Constraints**: content files hold no learner data;
`content/kb/` and `content/inquiries/` are the owner's proprietary content (the repository must be private, CUR-Q13); no essay or unit text in a log line, message or telemetry

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| CUR-I1 | `course.py` guards | random DAGs over a course's inquiries with a consistent order | `mu-1`…`mu-3` (re-made) | YAML import refuses cycles and a prerequisite listed after its dependant | — |
| CUR-I2 | `inquiry.py` `Publish` guard; `lexicon.py` | versions in every status with stale and fresh approvals, units of both authorships, leaking texts in every role and position, uncovered rubric terms, unlicensed sources | `mu-1`…`mu-6` (re-made) | the synthetic course publishes; pre-approval stub; the approver is a person of the directory; the drafting adapter has no path to approval | — |
| CUR-I3 | `inquiry.py`, database trigger | published and retired versions | `mu-1`…`mu-2` (re-made) | trigger refuses updates; a changed essay makes a new draft version | — |
| CUR-P1 | `workflow.py` (publish), `retrieval.py` | catalogs with drafts, assessment questions and materials of both usages | `mu-1`…`mu-3` (re-made) | crash mid-publish; retrieval after fork; the phase | — |

## Constitution check

- [x] No learner data in content; every spoken text pre-approved (I)
- [ ] A dated amendment in the owning context's spec before code (II): CUR-2026-12-03 b is written; the owner's confirmation of the proposed decisions CUR-D27 to CUR-D39 and the answers to CUR-Q12, CUR-Q13 and CUR-Q15 precede the code wave
- [x] Every invariant has its proof and evidence plan (III)
- [x] A model proposes and nothing more: the drafting step produces drafts, a person's approval of the exact hash is the only way to publication, and no model has a reviewer id (IV)
- [x] Pinned versions make resume exact (V)
- [x] Golden scenarios GS-LEAK-01, GS-LEAK-02, GS-RES-06, GS-TOTAL-01 (VI)
- [x] No new modality (VII); no content in telemetry beyond ids (VIII); no vector store until needed (IX)
- [x] Teaching content comes from units a person approved; AI-drafted text is a draft until then; nothing is presented as the source's that the source does not say (X)

## As planned (2026-12-03 b): what code changes, and in what order

The redefinition is **specification only** in this change. The code follows in the order below, test first, one step per working-tree-green stopping point; each step is a task of phase 8 of [tasks.md](./tasks.md). The owner's
approval of the proposed decisions (CUR-D27 to CUR-D39) and of the knowledge-base export (CUR-Q13) comes before step 1.

0. **Preconditions across contexts.** `001` adopts the published language (names and shapes of contracts/curriculum-api.md; its data model already reads claims with concepts, rubric, concealed terms and
   misconceptions); `002` adopts `ConceptRef` and `ConceptLabels` (its LRN-D12, LRN-D14); `008` adopts `AssessmentPort` and `concealed_terms`; `005` offers pre-approval for a spoken text with a
   person's approval reference; `009` configures the route `curriculum.draft` (no learner data, the fake model until CUR-Q15) and the import-linter contract that keeps the drafting adapter away from the workflow.
1. **Evidence first** (T102, then T106 to T109 with their code): the inquiry builders with a catalogue of defects that each break one thing (so the expected verdict is known by construction), independent oracles for `Complete`,
   `LeakFree`, `forbidden` and retrieval, `pt-init`, `pt-step` and `pt-trace` for CUR-I1 to CUR-P1, the metamorphic properties of `states`.
2. **The shared kernel** (T103): `shared/lexicon.py` loses the Hangul transliteration, `has_hangul` and the Korean-word segmentation, and becomes `TermSpec` and `states`; `001` and `008` follow in their own tasks.
3. **The domain** (T104, T105): `inquiry.py` and `course.py`; `content.py`, `readability.py`, `leakgen.py` re-made in part; the earlier `plan.py`, `item.py` and their tests are deleted with the code they covered.
4. **The application** (T110): `InquiryWorkflow`, retrieval by question and phase, the reader, the published mapping, the review packet, the audits.
5. **The importer** (T111 to T113): the `KnowledgeBase` port and the admission policy, the directory adapter, the drafting step with record and replay, the draft and import use cases, the drift check. The tests use
   synthetic essays only.
6. **The published language** (T114): `curriculum.contracts` replaced; contract tests against the consumers' fixtures.
7. **The authoring files and the CLI** (T115); the withdrawn code, tests and fixtures are deleted in the commits that replace them (T116).
8. **The PostgreSQL schema and adapter** (T002, T038), last, as before: the trigger, the append-only approvals, the retrieval index in the publication transaction.
9. **The 14 curated mutants** re-made against the new code (the ids and counts do not change) and the mutation run (T117, T092); the bookkeeping of the constitution's Invariant Evidence Standard.

**Kept**: the canonical hash, the licence table, the shape of the in-memory catalog and its transaction hook, the YAML subset reader, the workflow's shape. **Deleted**: the word item, the lesson plan and its steps, picture and
pronunciation models, first-language lines, the Hangul transliterations, interest variants, `item_conflict`, the earlier published language and the tests, fixtures and mutants patches of those (the patches are re-made, not
deleted: their ids stay). **Not decided here**: the reviewers and the first essays (CUR-Q3), the export (CUR-Q13), live drafting (CUR-Q15).

## As built and measurements (the earlier design, newest first; kept as the record, re-made by the phase of tasks.md)

*The entries below describe the word-item and lesson-plan build of 2026-11-28 and its trimming of 2026-12-03. The code, the tests, the 14 curated mutants and the measurements are those of that design; the redefinition re-makes them ("As planned" above) and measures again.*

- **2026-12-05** (CUR-2026-12-05), phase 8 built (T102 to T117): the inquiry design of 2026-12-03 b as code, test first. **Tests: 1486**
  (`tests/{unit,property,integration,contract}/curriculum` and `tests/unit/shared`: 645 + 98 + 260 + 146 + 337 collected; the full set in about 100 s
  with `tests/architecture`). **Curated mutants: 14 of 14 killed** again after the last source change (`CUR-I1` mu-1 to mu-3, `CUR-I2` mu-1 to mu-6,
  `CUR-I3` mu-1 and mu-2, `CUR-P1` mu-1 to mu-3), each by the test the invariants table names. **mutmut (`tools/run_mutmut.py curriculum`)**: application
  1619 killed of 1747 (92.7 %, floor 80 %); domain 2077 of 2081 detected (99.8 %, floor 90 %). The domain run was slow on a shared machine, so it was measured in two parts: mutmut's own run
  (1393 killed, 223 survived, 464 not yet run when it was stopped) and then every survivor and every mutant not yet run replayed one by one against the
  mutant tree it had made (`MUTANT_UNDER_TEST`, the whole curriculum suite): the survivors were nearly all the words of a refusal (a message or a
  validator's label mutated to `None`, `XX..XX` or capitals) and a few boundaries, which `test_course_messages.py` and `test_domain_messages.py` now pin;
  none of the 566 not yet run survived. Four equivalent mutants remain (`_reaches` marks `None` as seen, `<=` where an inquiry cannot precede itself,
  `XXwxyXX` around letters it still contains, `<=` after the cycle check that already refused the same case). `shared` (`tools/run_mutmut.py shared`,
  T103): domain 649 of 659 (98.5 %); the lexicon has no survivor, the ten that remain are in `clock`, `ids` and `events`. **The drafting step** (`adapters/drafter.py`, T112): route `curriculum.draft` over `SyncModelPort`, prompt
  `prompts/draft_inquiry_v1.md` frozen by hash, a closed JSON schema, a total decoder (property-tested on arbitrary text and arbitrary JSON; whatever it accepts is
  written by `dump_inquiry` and read back identical), `ReplayModelPort` and `RecordingModelPort` in the platform's recording format (the platform's own
  `load_recordings` reads the committed files), fixtures made by `tests/contract/curriculum/draft_fixtures.py` from five synthetic essays (valid, malformed,
  refusal, timeout, none recorded); the module imports no workflow, approval, importer or file adapter, and `cli.py` does not import it. **The golden channel**:
  `curriculum/testing/publication.py` observes the real publication service for GS-LEAK-05; the two cells left in `golden_gaps.json` pass and the file is empty.
  **Deleted** (T116): `domain/plan.py`, `domain/item.py` and the invented seed fixtures of the earlier design. **Open**: the PostgreSQL adapter (T038, T002),
  CUR-Q15 (no live call), the owner's T100, T101 and T118, and the legacy lexicon names (`LeakSpec`, `leaks`, `has_hangul`), ready for deletion.

- **2026-12-03** (CUR-2026-12-03), removal. The group plan code, tests, fixtures and curated mutants (`CUR-I2/mu-7` to `mu-11`, `CUR-P1/mu-4`), the two source layers and their fixtures, the agreement reference of `Source` and the licences other than `in-house` are deleted; `src/socratic_ai_tutor/curriculum`, `tests/*/curriculum` are as they were on 2026-11-28 except the source and licence model (`CUR-I2/mu-5` re-made: only the first asset's licence is checked). Checked by running the context's unit, property, integration and contract tests (all pass); mutation (`tools/run_mutmut.py curriculum`) was not repeated.

- **2026-11-28** (CUR-2026-11-28), the first build: the code tree above, less the PostgreSQL adapter. **Tests: 641 in about 15 s**
  (`pytest tests/{unit,property,integration,contract}/curriculum tests/unit/shared/test_lexicon.py`): 371 unit, 137 more on the
  lexicon, 39 property (17 on the lexicon, 22 on the four invariants, four of them Hypothesis state machines), 80 integration
  and 14 contract; the whole repository's suite is green with them (5331 passed, 1 skipped, 1 expected failure, at 17:05 Pacific time on 28 November, others' contexts included). `curriculum.contracts` holds `ItemRef`
  (`item_id`, `version`) and the `WordLabels` port (`async labels(item_ids) -> Mapping[str, str]`, implemented by
  `CurriculumReader`, CUR-D19: five reader tests and three contract tests), which `002-learner-progress` (T040) needs. The
  property suites draw states from J
  directly (plan versions in every status with random and stale approval sets, courses with forward-only edges, catalogs of
  published versions, drafts and assessment pictures attached to steps), check every command, valid or not, against
  independent oracles (a plain model of the course; the defect catalogue of `builders.py`, which knows by construction
  whether a plan is publishable and which predicate refuses it first; an expected-retrieval function computed from the pinned
  version alone), and replay every log (O4). **Curated mutants: 14 of 14 killed** by their own invariant's tests
  (`tools/run_mutants.py`: CUR-I1 `mu-1`…`mu-3`, CUR-I2 `mu-1`…`mu-6`, CUR-I3 `mu-1`…`mu-2`, CUR-P1 `mu-1`…`mu-3`; `mu-5`'s
  patch was regenerated once, when a function was added next to the code it patches). **Mutation scores** (`tools/run_mutmut.py
  curriculum`): `curriculum/domain` **99.4 %** (2006 of 2018 mutants detected) and `curriculum/application` **100 %** (675 of
  675); `shared/lexicon.py` **100 %** (196 of 196), measured with a scratch driver in a temporary copy because the tool
  mutates only `<context>/domain` and `application`. The first full run gave 97.0 % and 93.3 %; the survivors were missing
  tests (separators between two or more items, optional fields at their defaults, boundary values, a message or a location
  nobody pinned, the review packet's exact text) and two redundancies in the code, which were simplified (`forbidden`
  computed a step's own word twice; `step_moves` fell through to the graded case for any kind). The code added last,
  `CurriculumReader.labels`, left four survivors in its first run (the order the plans are held in decided which version
  named a word, and a plan version that was not published stopped the scan): two tests were added and the function became
  one sort, with no mutant left. **The 12 survivors left are
  equivalent mutants**: `canonical._dump` (`ensure_ascii=None` is falsy like `False`; `allow_nan` is moot because `canonical`
  has already refused every non-finite number) and `sha256_hex` (`"UTF-8"` and `"utf-8"` name one codec); `leakgen._doubles`
  (the mutated string still holds `w`, `x` and `y`), `propose_variants` (`discard(None)`: no rule or table entry yields the
  word itself, so the guard never fires), `propose_transliteration` (the flag 1 → 2 is only tested for truthiness);
  `plan.concealed` (`None` is falsy like `False`) and `plan._structure` (`or True` on a guard for the type checker, since
  `dict.get(None)` is `None`; `<=` and `>=` where a check step or a story cannot stand at its own word's `Elicit`).
  `tools/check_invariants.py` (artifact and `--code --only CUR`) and `lint-imports` pass.
  Defects the evidence found and the build fixed: casefolding before decomposing let a bold capital ("𝐁𝐑𝐀𝐕𝐄") hide a word,
  and a combining mark that folds into a letter (U+0345) did too (CUR-D16; found by mutmut's baseline and by the derandomized
  profile); a Hangul allow-pattern shorter than the transliteration it should not cover exempted it (matching moved from word
  spans to character spans); the importer wrapped a content error twice; an index built from a plan's latest version is the
  CTI of CUR-P1 and is what `CUR-P1/mu-3` does, killed by a test of two drafts with different assets. Defects found in the
  specs are in the History of spec.md. **Not built**: the PostgreSQL schema, trigger and adapter (T002, T038: PostgreSQL 16 is
  installed here and `tests/pg.py` gives a throwaway database, so the integration evidence of the four invariants can be
  repeated against it next), the CLI's real store, the MVP course and its pictures (T033, CUR-Q2, CUR-Q3), semantic retrieval (CUR-Q4), the nightly job of the audit (T091). Changes
  needed in shared files, by their owners: `tools/run_mutmut.py` to take extra source files (`shared/lexicon.py`); the
  mutant runner collects every context's tests, so one context's half-written test module fails every other context's
  baseline (`tools/run_mutants.py --root` with a copy of the tree was the workaround).

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| A model call inside this context (the drafting step) | The brief asks for a drafting step that proposes an inquiry from an essay; hand-writing every unit of every inquiry is the cost it removes | Authoring by hand only: rejected by the brief; the model is confined to drafts behind the port, replayed in tests, with no path to approval (CUR-D31) |
| Five kinds of unit and a `structure` unit | A reviewer must approve the exact content, including what decides concealment (the order and links); texts alone would leave the arrangement unapproved | Approving the whole inquiry as one hash: a one-word fix would invalidate every approval and hide what changed |
