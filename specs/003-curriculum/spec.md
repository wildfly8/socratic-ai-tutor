# Context: Curriculum

**Spec**: `specs/003-curriculum` · **Code**: CUR · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-12-03 (CUR-2026-12-03: the group program and the former partner and removed AI-literacy source removed, the owner's scope change; before it CUR-2026-11-29: CUR-Q7 answered by `002`; CUR-2026-11-28: the aggregates, the lexicon, publication, retrieval and the importer built and measured)

## 1. Boundary

- **Purpose**: What is taught, with which words and materials: the course, its lesson plans, the word items (child-friendly
  explanations, concept-story and hint seeds, fallback texts, pictures, leak specs), their educator review and
  publication, the retrieval of approved materials for a lesson, and the anti-corruption layer to content sources (the
  product's own content only; the content model for Socratic inquiries is a later wave's). Users: educators (authoring and review),
  `001-tutoring` (assembly, realization, fallbacks), `008-outcomes` (word sets and assessment pictures), `007-evaluation`
  (scenario plans).
- **In scope**: the `Course`, `LessonPlan` and `CurriculumItem` aggregates; authoring and import; the review workflow with
  approvals bound to content hashes; publication (completeness, leak and readability checks, `005`'s pre-approval of every
  text); immutable published versions; the retrieval port (structured by step for the MVP, semantic by interests later);
  the shared-kernel module `socratic_ai_tutor.shared.lexicon` (`LeakSpec`, `leaks`, including Hangul transliterations), whose
  semantics this context owns; each asset's source and licence; Korean first-language lines (CUR-D10); Korean-transfer
  pronunciations (CUR-D11); the MVP word set.
- **Out of scope**: lesson behaviour → `001-tutoring`; safety judgement of texts → `005-safety` (this context asks for it at
  publication); progress → `002-learner-progress`; assessment procedure → `008-outcomes` (this context supplies its
  pictures and word sets); content sources' own systems → outside this repository.
- **Owns**: code `src/socratic_ai_tutor/curriculum/{domain,application,adapters}` and `src/socratic_ai_tutor/shared/lexicon.py` (semantics);
  data: schema `curriculum` (items, item versions, assets, approvals, plans, plan versions, courses, retrieval index);
  content sources `content/curriculum/*.yaml`; the authoring CLI; supporting files [invariants.md](./invariants.md),
  [contracts/curriculum-api.md](./contracts/curriculum-api.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Item | One word to teach, at a version: lexeme, variants, spelled-out form, allow-patterns, child-friendly explanation, example sentences, concept-story seeds, hint seeds (3 levels), fallback texts, pronunciation tolerance, optional picture, age band |
| Leak spec | The part of an item that defines `leaks(text, item)`: variants, the spelled-out form, allow-patterns for homographs ("kind of"), and Hangul transliterations and loanword forms ("브레이브", "바나나") |
| Source, licence | Where an asset comes from (`in-house`: the product's own content) and the licence under which this product uses it, part of the asset's hashed content (CUR-D9) |
| L1 line | An approved Korean line attached to a step: an instruction or a meaning cue, quoted verbatim by `001` when the plan's `l1Support` is `hints` (CUR-D10) |
| Korean-transfer pronunciation | An accepted pronunciation of the word as Korean children commonly say it (an added vowel, /r/–/l/, /f/–/p/, /v/–/b/), approved by educators (CUR-D11) |
| Lesson plan | An ordered set of steps over 2–3 new words, with a fallback text for every move each step can produce; versioned |
| Course | The ordered lesson plans of an age band, with prerequisites between words |
| Asset | A text or picture attached to an item or step; `usage` is `teaching` or `assessment` (assessment pictures are never used in teaching) |
| Approval | An educator's sign-off on one asset's content hash |
| Published | A plan version that passed every check, frozen by its content hash; sessions pin it |
| Retrieval | Returning approved teaching assets of a pinned plan version for a step |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Upstream supplier with a published language: published plans, items, leak specs, fallbacks, the retrieval port | [contracts/curriculum-api.md](./contracts/curriculum-api.md); `curriculum.contracts` |
| `002-learner-progress` | Upstream: supplies `ItemRef`, to which `002` conforms, and the words' labels for the guardian's text | `curriculum.contracts.ItemRef`, `curriculum.contracts.WordLabels` |
| `005-safety` | Customer: every text is checked by the output guard and pre-approved at publication | `safety.contracts.Preapproval` |
| `007-evaluation` | Upstream: scenarios use published plans | `curriculum.contracts` |
| `008-outcomes` | Supplier of the assessed word sets (A, B) and the assessment pictures | `curriculum.contracts.AssessmentAssets` |
| `009-platform` | Customer of the database, the CLI runtime and deploy | `platform.db` |

## 3. Current model (as of 2026-12-03)

**Scope (2026-12-03)**: the product is one-on-one only and the former partner and the removed AI-literacy source are removed (History): the group plans, the facilitation moves, the teacher guide and the persona lines, and the source layers for the former partner's drafts and for the removed AI-literacy source are deleted. What remains is the lesson plan, the word item, the publication workflow, retrieval, the review packet and the leak specs, with the product's own `in-house` source; the content model for Socratic inquiries is a later wave's. Everything below this paragraph is as built on 2026-11-28.

## 3a. The lesson plan (as of 2026-11-28)

Proposed. Built (CUR-2026-11-28): the shared-kernel lexicon `socratic_ai_tutor.shared.lexicon` (`LeakSpec`, `leaks`, `normalize`,
`has_hangul`); the `LessonPlan` aggregate with its three publication predicates and index rows, the `Course` aggregate, the
item values, the readability, licence and hashing rules, and the generators of leak-spec proposals (all in
`curriculum/domain`); the plan workflow (draft, edit, approve by hash, pre-approval through `005`'s port, submit, publish,
retire, fork), retrieval, the `CurriculumPort` reader, the assessment port and the word labels, the review packet and the retrieval audit
(`curriculum/application`); in-memory repositories and fakes, a reader for the authoring YAML, the importer and its CLI (`curriculum/adapters`); the
published language (`curriculum.contracts`). Not built: the PostgreSQL schema and adapter (T002, T038), the MVP course and its pictures (T033), semantic retrieval (CUR-Q4).

### User scenarios and acceptance

1. **An educator publishes a lesson (P1).** Items and a plan are authored in YAML, imported as drafts, reviewed from a
   generated review packet (every text with its hash), approved per text by an educator, pre-approved by the output guard,
   and published; a text changed after approval blocks publication until re-approved. `CUR-I2`.
2. **A session pins what it teaches (P1).** A lesson started on version 3 of a plan keeps version 3 even when version 4 is
   published mid-lesson or while the lesson is paused. `CUR-I3`; GS-RES-06.
3. **The tutor gets only approved materials (P1).** The realizer's retrieval returns approved teaching assets of the
   pinned version only, never a draft, never an assessment picture. `CUR-P1`.
4. **Imported content enters as draft (P1).** Material from any source outside the repository arrives through an anti-corruption layer as draft items and changes nothing that is published.
5. **Prerequisites stay sane (P3).** A prerequisite that would create a cycle, or put a word before its prerequisite in
   the course order, is refused. `CUR-I1`.
6. **A licence blocks publication (P2).** A plan that includes an asset under a licence the table does not list cannot be published. `CUR-I2`.
7. **A transliteration is a leak (P1).** A Korean hint that writes the word in Hangul ("브레이브") blocks publication, while
   the Korean meaning ("용감한") does not. `CUR-I2`; GS-LEAK-05.

### Requirements

- **FR-CUR-1**: an item carries the fields of the ubiquitous language; its leak spec is generated from a lexicon of
  inflections and edited by educators; `leaks(text, item)` normalizes (Unicode NFKC, case-fold, punctuation) and matches
  whole-word variants and the spelled-out form, except inside allow-patterns, and matches a Hangul transliteration at the
  start of a Korean word (eojeol) whatever particle follows ("바나나를", "브레이브한") (CUR-D11).
- **FR-CUR-2**: a plan version has, for every step and every move the step can produce in `001`'s envelope, a fallback
  text; for graded steps: a question, hints for levels 1–3, a reveal with an echo invitation, a confirmation.
- **FR-CUR-3**: publication refuses unless every text has an educator approval for its current hash and a `Preapproved`
  verdict from `005`, every fallback passes the leak check against the words concealed at its step (computed along the
  plan as in `001` WF5), every text meets the readability limits (≤ 2 sentences, ≤ 12 words each), and the age band fits.
- **FR-CUR-4**: published and retired versions never change; a correction is a new version; retired versions stay
  resolvable for sessions that pin them.
- **FR-CUR-5**: `retrieve(plan_ref, step, k)` returns approved teaching assets of the pinned version: in the MVP the step's
  attached assets, filtered by the learner's interests when variants exist; semantic retrieval over approved assets
  (pgvector) is P2 behind the same port (CUR-Q4).
- **FR-CUR-6**: content from a source outside the repository is imported through an anti-corruption layer as draft items
  and assets, with source and licence recorded; nothing is published automatically.
- **FR-CUR-8**: publication also requires every asset's licence to admit the course's commercial use (CUR-D12), every Korean
  line to be approved by a bilingual educator (CUR-D10), and every item's accepted pronunciations to include the
  Korean-transfer variants the educators approved for it (CUR-D11).
- **FR-CUR-9**: the MVP course's level matches the pilot cohort; each graded step of a plan whose
  `l1Support` is `hints` has an approved Korean meaning cue and a Korean re-explanation line.
- **FR-CUR-7**: the MVP course (CUR-D1) and its assessment pictures exist and are published before the pilot.

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `Course` | CUR-I1 | The prerequisite graph is acyclic and the course order respects it |
| `LessonPlan` | CUR-I2 | Published means complete, leak-free (Hangul transliterations included), readable, licensed for commercial use and approved for the exact content |
| `LessonPlan` | CUR-I3 | A published version's content never changes |
| Publication, index, retrieval | CUR-P1 | Retrieval returns only approved teaching assets of the pinned version |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| CUR-D1 | **Withdrawn 2026-12-03** (the 18-word course drawn from the former partner's curriculum; History) | The source and the young-learner word model are removed; the content model is redefined by a later wave |
| CUR-D2 | Publication needs an educator approval per text hash and a `Preapproved` verdict per text hash | Fallbacks are spoken without a live guard (TUT-P1 relies on pre-approval); approvals bound to hashes cannot be carried over to edited text (CUR-I2's CTI) |
| CUR-D3 | Versions are immutable once published; sessions pin plan id, version and content hash | Resume and evaluation must see exactly what the child saw (TUT-P2, EVL-P2) |
| CUR-D4 | Content from any source outside this repository enters only as drafts through an anti-corruption layer | A source's change must never alter a published lesson |
| CUR-D5 | Retrieval: structured by step in the MVP; semantic retrieval later, behind the same port; both confined to approved teaching assets of the pinned version | The MVP's materials per step are few; a vector index earns its place when interest-specific variants multiply (constitution IX) |
| CUR-D6 | Assessment pictures are separate assets (`usage = assessment`) and never retrieved for teaching | A test must measure the word, not memory of a picture seen in the lesson |
| CUR-D9 | **Withdrawn 2026-12-03** (the licences and the written agreement of the former partner and of the removed AI-literacy source; History) | Only the product's own licence remains (CUR-D12); no agreement mechanism |
| CUR-D10 | Korean first-language lines (instructions, meaning cues, re-explanations) are curriculum assets like any text: authored by the product's educators, approved by a bilingual educator per hash, pre-approved by `005`, leak-checked | `001` quotes them verbatim (TUT-D19); no Korean is generated |
| CUR-D11 | The leak spec includes the word's Hangul transliterations and loanword forms, and the pronunciation list its Korean-transfer variants, both proposed by a generator and approved by educators | For a Korean child, "바나나" says *banana* (concealment, TUT-I6); "브레이브" is a right answer said with a Korean accent (TUT-D7) |
| CUR-D12 | Publication requires `admits(licence, use)` from a fixed table (`domain/licence.py`, versioned with the code): the product's own licence `in-house` admits commercial and noncommercial use; an unknown licence or use admits nothing; every asset's source and licence are part of its hashed content (amended CUR-2026-12-03: the other licences and the agreement reference are gone) | The product is paid (`008` OUT-D12) and a text under a licence the table lacks must not reach a child |
| CUR-D13 | A plan carries two plan-level fallbacks besides the per-step ones of FR-CUR-2: `wrap_up` and `re_engage`, generic texts that say no word of the plan (leak-checked against every item); `SafeResponse` is `005`'s script and not the curriculum's (CUR-2026-11-28; open question CUR-Q6) | The closing and the welcome back can interrupt any step (001 envelope rules 2 and 3); one generic text is safe at every step without a text per step |
| CUR-D14 | An item version is published once: a plan version that includes an item version already published with other content (its fields, or the hash of any asset it names) is refused (`item_conflict`); a correction is a new item version (CUR-2026-11-28) | `items(refs)` must answer one item per reference and published content never changes (FR-CUR-4) |
| CUR-D15 | Retrieval puts first the assets tagged with an interest of the learner, then the untagged ones, and never an asset tagged only for other interests; a learner without interests gets the untagged assets (CUR-2026-11-28) | FR-CUR-5's "filtered by the learner's interests when variants exist": an interest-specific variant is for that interest only, and a guardian may have given none |
| CUR-D20 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D21 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D22 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D23 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D24 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D25 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D26 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |

Technical decisions CUR-D7 to CUR-D8 and CUR-D16 to CUR-D19 are in [plan.md](./plan.md).

### Success criteria and measurements

- **SC-CUR-1**: the MVP course is published with 100 % of texts approved and pre-approved, before the release gate.
- **SC-CUR-2**: no draft or assessment asset is ever retrieved for a lesson (property tests; a nightly audit of retrieval
  logs against the index).
- **SC-CUR-3**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `curriculum/domain` and
  `shared/lexicon.py`.

## 4. Open questions and pending owner decisions

- **CUR-Q1**: withdrawn 2026-12-03 with the former partner's curriculum materials; the content source is the owner's own knowledge base (a later wave).
- **CUR-Q2**: source and licence of the pictures · owner · blocks FR-CUR-7.
- **CUR-Q3**: the educators who author and review (at least two, at least
  one bilingual in Korean and English as lead) · owner · blocks SC-CUR-1 and `007-evaluation`.
- **CUR-Q4**: the embedding provider for semantic retrieval (P2) · owner · blocks nothing in the MVP.
- **CUR-Q5**: withdrawn 2026-12-03 with the removed AI-literacy source; **CUR-Q8 to CUR-Q11** are withdrawn with the group program.
- **CUR-Q6**: which fallbacks the plan owes for the moves that can follow any step: the build supplies `wrap_up` and
  `re_engage` as generic texts (CUR-D13) and leaves `SafeResponse` to `005`; whether `001`'s re-ask after a resume needs a
  step-specific text instead · `001` (TUT-Q) with the owner · blocks nothing in the build, which has a safe default.
- **CUR-Q7**: what `002-learner-progress` gives `next_plan`: the build reads the completed plan ids and the introduced item
  ids (`ProgressView`), and returns the first plan of the course the learner has not completed, if its prerequisites are
  introduced · `002` · blocks the pilot's lesson assembly, not the build. **Answered by `002` (LRN-D12, 2026-11-29)**: progress keeps
  its own `ProgressView` (words with their state and schedule, what `ProgressPort.progress_view` returns) and offers the conversion
  `progress.contracts.ProgressView.for_curriculum(completed_plans)`: the introduced items are the words the learner has evidence
  for, and the completed plans are named by the caller (`001`, which knows the plan of every lesson it closed `Completed`), because
  progress sees words and not plans.

## 5. History (newest first)

- **2026-12-03** · CUR-2026-12-03 REMOVED: the group program, the former partner and the MIT-originated programme · the owner's scope change of 2026-12-03 ("require only one-on-one tutoring mode ... no more classroom multi-student setting", "Remove the partner", "remove any MIT-content"; `docs/socratic-pivot-2026-12-03.md`) · removed: group plans (`GroupPlanContent`, `group_published`, `group_seed`, the reader, the importer for `group:` files, the contract `contracts/group.py` and `contracts/facilitation-moves.md`), facilitation moves, the teacher guide and the persona lines, the `teacher` usage and the template pre-approval, the group fixtures and tests, CUR-D20 to CUR-D26, FR-CUR-10 to FR-CUR-14, scenarios 8 to 10, CUR-Q8 to CUR-Q11, curated mutants `CUR-I2/mu-7` to `mu-11` and `CUR-P1/mu-4`; CUR-I2 (S5 to S7) and CUR-P1 return to their statements before 2026-12-02; the anti-corruption layer for the former partner's lesson drafts, the layer for the MIT-originated AI-literacy materials, their fixtures and contract tests, the provider values for both, the licence and the written agreement of each (CUR-D9, CUR-D1, CUR-Q1, CUR-Q5; `Source` loses its agreement reference and the table keeps `in-house` only, CUR-D12; the curated mutant `CUR-I2/mu-5` was re-made); the invented seed fixtures keep their words and are marked `in-house` (level `pilot-1`) · kept: the lesson plan and word model, the publication workflow, retrieval, the review packet and the leak specs, until the later wave redefines the content model for Socratic inquiries · tasks of the removed work are removed
- **2026-12-02** · CUR-2026-12-02 (withdrawn 2026-12-03, see the entry above) · the group extension of this context was proposed and built with fakes on this date

- **2026-11-29** · CUR-2026-11-29 the two `ProgressView` types, one conversion · INTEGRATION 1 (the coordinating session's brief, through
  `002-learner-progress`; no decision of this context changes and no invariant is touched; the curriculum's types and code are not
  changed) · `002` imports `ItemRef` and `WordLabels` from `curriculum.contracts` (its T040, done: the stand-ins are gone) and
  answers CUR-Q7: `curriculum.contracts.ProgressView` (ids only, no child data) stays what `next_plan` takes, and
  `progress.contracts.ProgressView.for_curriculum(completed_plans)` builds it from progress's own view and the plans the caller
  names (`002` LRN-D12); the contract's `ProgressView` row says how it is made; `tests/integration/cross/test_progress_curriculum.py`
  runs the real reader (`next_plan` follows the evidence, a due review resolves through `items`, the guardian's text is written
  with `labels`) · done
- **2026-11-28** · CUR-2026-11-28 the build · build request (2026-11-28, the coordinating session, under the owner's rules): the
  context built test first with the evidence of `docs/implementing-a-context.md` · decisions CUR-D12 to CUR-D19 and questions CUR-Q6, CUR-Q7; the code of the
  lexicon, the aggregates, the workflow, retrieval, the reader, the importer and the CLI, with unit,
  property (`pt-init`, `pt-step`, `pt-trace`), integration and contract-shaped tests, the 14 curated mutants of CUR-I1 to
  CUR-P1 (all killed) and mutation scores (plan.md, "As built and measurements"); defects found in the specs and amended
  here: the licence table lacked the product's own licence (CUR-D12); FR-CUR-2's moves leave `wrap_up` and `re_engage`
  unassigned (CUR-D13); the contract's `Asset` carried no content and `PublishedItem` no fallbacks, `next_plan` had no
  failure value and `AssessmentAssets` no port (contracts amended); `CUR-I1`'s cycle check is implied by its order check
  (invariants.md, clarification: the mutants are told apart by the rejection code); the task T010's test path is
  `tests/unit/shared/test_lexicon.py` and `tests/property/curriculum/test_lexicon.py` · implemented (the PostgreSQL schema
  and adapter and the MVP course content are not)
- **2026-11-27** · CUR-2026-11-27 b the owner's strategy analysis · owner request (2026-11-27): "improve ALL your SpecKit artifacts and analysis accordingly" · the content source, licences as part of publication, Korean first-language lines (CUR-D10), Hangul transliterations in the leak spec and Korean-transfer pronunciations (CUR-D11); CUR-I2 strengthened (mutants `mu-5`, `mu-6`); FR-CUR-8, FR-CUR-9 (the partner-specific parts were removed on 2026-12-03) · proposed (no code)
- **2026-11-27** · CUR-2026-11-27 context created · owner request (2026-11-27), as for `001-tutoring` ("curriculum
  retrieval", "external partner adapters") · boundary, model, invariants CUR-I1 to CUR-I3 and CUR-P1 with their proofs and
  evidence, decisions CUR-D1 to CUR-D8 · proposed (no code)
