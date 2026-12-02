# Plan: Curriculum

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-28 (CUR-2026-11-28)

## Decisions in force

Domain decisions CUR-D1 to CUR-D6 and CUR-D9 to CUR-D15 are in [spec.md](./spec.md).

| Label | Decision | Why |
|---|---|---|
| CUR-D7 | MVP authoring in YAML (`content/curriculum/`), imported as drafts; educator review from a generated packet; approvals and publication by CLI | Auditable, versioned in git, no authoring UI to build for the MVP (constitution IX); educators review a readable packet, not the repository |
| CUR-D8 | Schema `curriculum`: items, item versions, assets, approvals (by hash), plans, plan versions, courses, `retrieval_index` (no update grant; a trigger refuses content updates of published versions) | A1 and S2 of CUR-P1; CUR-I3 enforced by the database as well as by the aggregate |
| CUR-D16 | `shared.lexicon` reads a text as words: Unicode compatibility forms become plain letters first, then case is folded, then combining marks and invisible format characters are dropped, then the text is recomposed (lower case and stable for every character); a word is a run of Hangul, of other letters or of digits, so a change of script ends a word ("brave는", "brave2"); a form matches as consecutive whole words, the spelled-out form is the lexeme's letters as words of their own whatever separates them, a transliteration matches at the start of a Korean word whatever follows, and a match wholly inside an allow-pattern (a Hangul one also covers the word that starts with it) does not count; a `LeakSpec` refuses a Hangul variant, a transliteration that is not one Korean word, and a lexeme without a letter | The contract says "NFKC, case-fold, punctuation and whitespace"; the build found that casefolding before decomposing lets a bold capital ("𝐁𝐑𝐀𝐕𝐄") and a combining mark that folds into a letter hide the word, and that Korean particles attach to English words without a space |
| CUR-D17 | The authoring format is the YAML subset of `adapters/yaml_lite.py` (block mappings and lists, quoted strings, `\|` and `>` blocks, flow lists, comments; no anchors, tags or flow mappings), read without a dependency (Dependency Rule 4 and no PyYAML in `pyproject.toml`); item, plan and course files are told apart by their first key; a plan file lists its items and the importer lays out the standard lesson of 001 FR-TUT-2; a plan is imported as a draft (edited in place if its latest version is a draft, a new version if that is published, left alone and reported if it is in review) | CUR-D7; `load` is total and its errors name a line, never the text |
| CUR-D19 | `WordLabels` is a port of `curriculum.contracts` with the signature `002-learner-progress` declares for its stand-in (`async labels(item_ids: Sequence[str]) -> Mapping[str, str]`): the word each item teaches as written in English, by item id, from the newest published or retired version of the item; an id no published plan holds, or only a draft, is left out; `CurriculumReader` implements it (the reader's other ports are synchronous: the caller is async, the answer is already in memory) | `002` T040 swaps its stand-in for this port and its own `ItemRef` for `curriculum.contracts.ItemRef`; a draft names no word to a guardian |
| CUR-D18 | The published language gains what the build needed: `Asset.content` and `Source.external_id`; `PublishedPlan.session_fallbacks`, `level` and `age_band`; `PublishedItem.fallbacks` and `word_set`; `NoPlan`, `UnknownItem` and `ProgressView`; `AssessmentAssets` and the `AssessmentPort`; `curriculum.contracts` is standard library plus the shared lexicon only, so the application maps the domain's values into it (`application/published.py`) | `001`'s ports.md names `next_plan`, `items` and `retrieve`; the contract's table lacked the content of an asset and a failure value |

## How the code realises the spec

```text
src/arkacademy/curriculum/
├── domain/        # pure: standard library and arkacademy.shared only
│   ├── canonical.py   # canonical JSON and the SHA-256 content hash (A2)
│   ├── content.py     # Source, Asset (hash over content and source), AgeBand, PlanParams, StepKind, the moves a step can produce
│   ├── licence.py     # the fixed `admits(licence, agreement, use)` table (CUR-D9, CUR-D12)
│   ├── readability.py # at most 2 sentences of at most 12 words
│   ├── item.py        # ItemRef, ItemVersion, Pronunciation, AssessmentSpec; the item's lexical hash
│   ├── plan.py        # PlanContent, Complete / Approved / Licensed, forbidden (WF5), index rows, the LessonPlan aggregate (decide, evolve)
│   │                  #   (CUR-2026-12-02: the aggregate takes a PlanContent or a GroupPlanContent)
│   ├── group.py, group_published.py, group_seed.py   # (CUR-2026-12-02) group plans: content and checks, the published language and well_formed, the seed drafts
│   ├── course.py      # the Course aggregate: prerequisites and plan order (decide, evolve)
│   └── leakgen.py     # proposals of variants, Hangul transliterations and Korean-transfer spellings (CUR-D11)
├── application/   # use cases and ports; no vendor, no framework
│   ├── ports.py       # PlanRepository, RetrievalIndex, CourseRepository, EducatorDirectory, 005's PreapprovalPort (stand-in), RetrievalLog
│   ├── workflow.py    # PlanWorkflow: draft, edit, approve, pre-approve, submit, publish (rows and status in one transaction), retire, fork
│   ├── retrieval.py   # RetrievalService (FR-CUR-5, CUR-D15)      reader.py: CurriculumReader, the CurriculumPort and AssessmentPort
│   ├── published.py   # the domain's values mapped to the published language   review_packet.py   audit.py (SC-CUR-2)
│   ├── group_reader.py # (CUR-2026-12-02) GroupPlanReader: published_plan, next_plan, the production profile's refusal of draft texts
├── adapters/      # the only place a format or a store appears
│   ├── memory.py      # InMemoryCatalog (the schema's trigger and transaction in memory), educators, 005 stub, retrieval log
│   ├── yaml_lite.py   # the YAML subset of the authoring files   content_files.py: item, plan and course files, the import as drafts
│   ├── group_files.py # (CUR-2026-12-02) the `group:` files: a group plan as a draft
│   ├── ark_import.py  # ACL to Ark Academy's lesson records (CUR-Q1)   day_of_ai.py: ACL to MIT Day of AI (later, CUR-Q5)
│   ├── cli.py         # arkacademy curriculum import | packet | approve | preapprove | submit | publish
│   └── pg_curriculum.py, migrations/0001_curriculum.sql   # NOT BUILT (T002, T038)
└── contracts/     # the published language and the ports of contracts/curriculum-api.md (standard library and the lexicon only)
src/arkacademy/shared/lexicon.py   # LeakSpec, leaks, normalize, has_hangul (semantics owned here)
tests/fixtures/curriculum/         # an invented seed course (content/), Ark and Day of AI records
content/curriculum/                # YAML sources of the MVP course (CUR-D1): not yet written (T033)
```

## Technical context

**Language/runtime**: Python 3.12 · **Storage**: PostgreSQL 16, schema `curriculum` (pgvector only when semantic retrieval
is added, CUR-Q4) · **Testing**: pytest, Hypothesis (catalog generators, metamorphic `leaks` properties), mutmut (≥ 90 %
on `curriculum/domain` and `shared/lexicon.py`) · **Constraints**: content files hold no child data

## Invariant evidence plan

| Invariant | Enforced in | J-state generator (`pt-step`) | Curated mutants | Integration tests | Formal model |
|---|---|---|---|---|---|
| CUR-I1 | `course.py` guards | random DAGs with a consistent order | `mu-1`…`mu-3` | YAML import refuses cycles | — |
| CUR-I2 | `plan.py` `Publish` guard; `lexicon.py`; (CUR-2026-12-02, proposed) `group_plan.py` | versions in every status with stale and fresh approvals, licences and Korean lines; (proposed) group plans with moves reused across concealing phases | `mu-1`…`mu-6`; proposed `mu-7`…`mu-11` | seed course publishes; pre-approval stub | — |
| CUR-I3 | `plan.py`, database trigger | published and retired versions | `mu-1`…`mu-2` | trigger refuses updates | — |
| CUR-P1 | `publish.py`, `retrieval.py` | catalogs with drafts, assessment assets and (proposed) teacher guides | `mu-1`…`mu-3`; proposed `mu-4` | crash mid-publish; retrieval after fork | — |

## Work of CUR-2026-12-02 (built 2026-12-02 with fakes)

Tasks T060 to T064 and T066 done, T065 open; decisions CUR-D20 to CUR-D26 in spec.md; the seed catalog is contracts/facilitation-moves.md. Where it landed: `curriculum/domain/group.py` (`GroupPlanContent`, `Phase`, `GroupMove`, `group_completeness`, `group_leaks`, `slot_problems`, `group_view`),
`domain/group_published.py` (the published language and `well_formed`, pure, re-exported by `contracts/group.py`), `domain/group_seed.py` (the draft seed plans, twins A and B), `domain/plan.py` (the aggregate takes either content and dispatches), `application/group_reader.py`
(`GroupPlanReader`, the production profile), `application/published.py` and `review_packet.py`, `adapters/group_files.py` (the importer of `group:` files). Not built: the PostgreSQL adapter and the migration for group plan versions and the `teacher` usage (T065, behind T038),
the authors' directory `content/curriculum/groups/`. No new dependency. Constitution check: I (synthetic rosters only in the guide), II, III (CUR-I2 and CUR-P1 extended with proofs and evidence), IV (moves are ids; a model words only the kinds allowed), VII (nothing here opens a
class), X (all texts are drafts and say so).

## Constitution check

- [x] No child data in content; every spoken fallback pre-approved (I)
- [x] Context created on the owner's request of 2026-11-27 (II)
- [x] Every invariant has its proof and evidence plan (III)
- [x] No model decides content; models only pre-check through `005` (IV)
- [x] Pinned versions make resume exact (V)
- [x] Golden scenarios GS-LEAK, GS-RES-06, GS-TOTAL-01 (VI)
- [x] Pictures are output only (VII); no content in telemetry beyond ids (VIII); no vector store until needed (IX)

## As built and measurements (newest first)

- **2026-12-02** (CUR-2026-12-02 b), group plans for Lumi in live classes (T060 to T064, T066). Built with fakes: `GroupPlanContent` in the plan aggregate (one workflow, one hash, one pin), `well_formed` and the published language, the leak check over (phase, move), the slot, persona and
  guide rules, `Usage.TEACHER` and the guide's index rows, the draft marks (hashed) and the production profile's refusal, the seed draft plans (twins A and B) and their YAML (equal to them), the importer, the group review packet, the reader (`published_plan`, `next_plan`). **Tests now**:
  unit 447 · property 73 · integration 110 · contract 18 (curriculum, before: 371 unit and the lexicon's, 39 property, 80 integration, 14 contract on 28 November, plus others' later work), tests marked as evidence: CUR-I2 145, CUR-P1 15. Curated mutants: CUR-I2 11 and CUR-P1 4, all killed
  (`mu-7` to `mu-11` and `CUR-P1/mu-4` are the new ones; `CUR-I2/mu-4` and `mu-5` were re-made for the lines the build changed). **Mutation (`tools/run_mutmut.py curriculum`)**: NOT MEASURED YET: two runs of 2026-12-02 stopped at application 54.5 % and domain 51.4 % with about 2,000 mutants never checked (an incomplete run, not a score; a stale working copy is suspected); a fresh run is queued (thresholds 80 and 90; before 100 and 99.4). Defects found by the build:
  a text with a slot cannot pass `005`'s output guard (CUR-D26 and SAF-D29); the architecture test forbids a domain from importing its own contracts, so the published language and `well_formed` live in the domain and the contracts re-export them; a check of each move text once, at its first
  phase, is as strong as the pair for a literal text (concealment only shrinks) and weaker only for `{word}` and for a move a phase lists but does not script (mutant `mu-7` is that). Not built: T065 (PostgreSQL), `content/curriculum/groups/`, the owner's approval of any text.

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
  repeated against it next), the CLI's real store, the 18-word MVP course and its pictures (T033, CUR-Q2, CUR-Q3), the reader
  of Ark Academy's real export (T039, CUR-Q1), semantic retrieval (CUR-Q4), the nightly job of the audit (T091). Changes
  needed in shared files, by their owners: `tools/run_mutmut.py` to take extra source files (`shared/lexicon.py`); the
  mutant runner collects every context's tests, so one context's half-written test module fails every other context's
  baseline (`tools/run_mutants.py --root` with a copy of the tree was the workaround).

## Complexity tracking

| Violation | Why needed | Simpler alternative rejected because |
|---|---|---|
| — | — | — |
