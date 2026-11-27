# Context: Curriculum

**Spec**: `specs/003-curriculum` · **Code**: CUR · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-11-27 (CUR-2026-11-27: context created for the January 2027 MVP proposal)

## 1. Boundary

- **Purpose**: What is taught, with which words and materials: the course, its lesson plans, the word items (child-friendly
  explanations, concept-story and hint seeds, fallback texts, pictures, leak specs), their educator review and
  publication, the retrieval of approved materials for a lesson, and the anti-corruption layer to a partner curriculum.
  Users: educators (authoring and review), `001-tutoring` (assembly, realization, fallbacks), `008-outcomes` (word sets and
  assessment pictures), `007-evaluation` (scenario plans).
- **In scope**: the `Course`, `LessonPlan` and `CurriculumItem` aggregates; authoring and import; the review workflow with
  approvals bound to content hashes; publication (completeness, leak and readability checks, `005`'s pre-approval of every
  text); immutable published versions; the retrieval port (structured by step for the MVP, semantic by interests later);
  the shared-kernel module `arkacademy.shared.lexicon` (`LeakSpec`, `leaks`), whose semantics this context owns; the MVP
  word set.
- **Out of scope**: lesson behaviour → `001-tutoring`; safety judgement of texts → `005-safety` (this context asks for it at
  publication); progress → `002-learner-progress`; assessment procedure → `008-outcomes` (this context supplies its
  pictures and word sets); the partner's own systems → outside this repository.
- **Owns**: code `src/arkacademy/curriculum/{domain,application,adapters}` and `src/arkacademy/shared/lexicon.py` (semantics);
  data: schema `curriculum` (items, item versions, assets, approvals, plans, plan versions, courses, retrieval index);
  content sources `content/curriculum/*.yaml`; the authoring CLI; supporting files [invariants.md](./invariants.md),
  [contracts/curriculum-api.md](./contracts/curriculum-api.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Item | One word to teach, at a version: lexeme, variants, spelled-out form, allow-patterns, child-friendly explanation, example sentences, concept-story seeds, hint seeds (3 levels), fallback texts, pronunciation tolerance, optional picture, age band |
| Leak spec | The part of an item that defines `leaks(text, item)`: variants, the spelled-out form, allow-patterns for homographs ("kind of") |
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
| `002-learner-progress` | Upstream: supplies `ItemRef`, to which `002` conforms | `curriculum.contracts.ItemRef` |
| `005-safety` | Customer: every text is checked by the output guard and pre-approved at publication | `safety.contracts.Preapproval` |
| `007-evaluation` | Upstream: scenarios use published plans | `curriculum.contracts` |
| `008-outcomes` | Supplier of the assessed word sets (A, B) and the assessment pictures | `curriculum.contracts.AssessmentAssets` |
| `009-platform` | Customer of the database, the CLI runtime and deploy | `platform.db` |
| Partner curriculum (outside) | Anti-corruption layer: partner content is translated into draft items, never published without review | [contracts/curriculum-api.md](./contracts/curriculum-api.md) |

## 3. Current model (as of 2026-11-27)

Proposed; nothing is built.

### User scenarios and acceptance

1. **An educator publishes a lesson (P1).** Items and a plan are authored in YAML, imported as drafts, reviewed from a
   generated review packet (every text with its hash), approved per text by an educator, pre-approved by the output guard,
   and published; a text changed after approval blocks publication until re-approved. `CUR-I2`.
2. **A session pins what it teaches (P1).** A lesson started on version 3 of a plan keeps version 3 even when version 4 is
   published mid-lesson or while the lesson is paused. `CUR-I3`; GS-RES-06.
3. **The tutor gets only approved materials (P1).** The realizer's retrieval returns approved teaching assets of the
   pinned version only, never a draft, never an assessment picture. `CUR-P1`.
4. **Partner content enters as draft (P2).** A partner update arrives through the anti-corruption layer as draft items and
   changes nothing that is published.
5. **Prerequisites stay sane (P3).** A prerequisite that would create a cycle, or put a word before its prerequisite in
   the course order, is refused. `CUR-I1`.

### Requirements

- **FR-CUR-1**: an item carries the fields of the ubiquitous language; its leak spec is generated from a lexicon of
  inflections and edited by educators; `leaks(text, item)` normalizes (Unicode NFKC, case-fold, punctuation) and matches
  whole-word variants and the spelled-out form, except inside allow-patterns.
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
- **FR-CUR-6**: partner content is imported through the anti-corruption layer as draft items and assets, with its source
  recorded; nothing is published automatically.
- **FR-CUR-7**: the MVP course (CUR-D1) and its assessment pictures exist and are published before the pilot.

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `Course` | CUR-I1 | The prerequisite graph is acyclic and the course order respects it |
| `LessonPlan` | CUR-I2 | Published means complete, leak-free, readable and approved for the exact content |
| `LessonPlan` | CUR-I3 | A published version's content never changes |
| Publication, index, retrieval | CUR-P1 | Retrieval returns only approved teaching assets of the pinned version |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| CUR-D1 | MVP course: 18 Tier Two words for ages 4–6 chosen by educators, in three sets of six: A and B (balanced for difficulty, assessed in the pilot's counterbalanced design) and C (practice, not assessed); 9 lesson plans of 2 words each, plus 3 review-heavy plans | `008-outcomes` needs two balanced assessed sets; Tier Two words are where instruction matters most (`001` research R7) |
| CUR-D2 | Publication needs an educator approval per text hash and a `Preapproved` verdict per text hash | Fallbacks are spoken without a live guard (TUT-P1 relies on pre-approval); approvals bound to hashes cannot be carried over to edited text (CUR-I2's CTI) |
| CUR-D3 | Versions are immutable once published; sessions pin plan id, version and content hash | Resume and evaluation must see exactly what the child saw (TUT-P2, EVL-P2) |
| CUR-D4 | Partner content enters only as drafts through the anti-corruption layer | A partner's change must never alter a published lesson |
| CUR-D5 | Retrieval: structured by step in the MVP; semantic retrieval later, behind the same port; both confined to approved teaching assets of the pinned version | The MVP's materials per step are few; a vector index earns its place when interest-specific variants multiply (constitution IX) |
| CUR-D6 | Assessment pictures are separate assets (`usage = assessment`) and never retrieved for teaching | A test must measure the word, not memory of a picture seen in the lesson |

Technical decisions CUR-D7 to CUR-D8 are in [plan.md](./plan.md).

### Success criteria and measurements

- **SC-CUR-1**: the MVP course is published with 100 % of texts approved and pre-approved, before the release gate.
- **SC-CUR-2**: no draft or assessment asset is ever retrieved for a lesson (property tests; a nightly audit of retrieval
  logs against the index).
- **SC-CUR-3**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `curriculum/domain` and
  `shared/lexicon.py`.

## 4. Open questions and pending owner decisions

- **CUR-Q1**: the partner curriculum provider, its API and licence · owner · blocks FR-CUR-6 (the MVP course is authored
  in-house if no partner is chosen in time).
- **CUR-Q2**: source and licence of the pictures · owner · blocks FR-CUR-7.
- **CUR-Q3**: the educators who author and review (at least two, early-childhood qualified) · owner · blocks SC-CUR-1 and
  `007-evaluation`.
- **CUR-Q4**: the embedding provider for semantic retrieval (P2) · owner · blocks nothing in the MVP.

## 5. History (newest first)

- **2026-11-27** · CUR-2026-11-27 context created · owner request (2026-11-27), as for `001-tutoring` ("curriculum
  retrieval", "external partner adapters") · boundary, model, invariants CUR-I1 to CUR-I3 and CUR-P1 with their proofs and
  evidence, decisions CUR-D1 to CUR-D8 · proposed (no code)
