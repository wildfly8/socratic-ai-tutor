# Context: Curriculum

**Spec**: `specs/003-curriculum` · **Code**: CUR · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-12-02 (CUR-2026-12-02: group activity plans, facilitation moves, the teacher guide and the persona name Lumi for Lumi as a facilitator in live classes, CUR-D20 to CUR-D26, built 2026-12-02 (CUR-2026-12-02 b) with fakes: the domain, the contracts, the workflow, the reader, the importer and the seed draft plans; CUR-2026-11-29: CUR-Q7 answered by `002`; before it CUR-2026-11-28: the aggregates, the lexicon, publication, retrieval and the importer built and measured)

## 1. Boundary

- **Purpose**: What is taught, with which words and materials: the course, its lesson plans, the word items (child-friendly
  explanations, concept-story and hint seeds, fallback texts, pictures, leak specs), their educator review and
  publication, the retrieval of approved materials for a lesson, and the anti-corruption layers to content sources: Ark
  Academy's proprietary curriculum (the product's main source) and, later and only under a written agreement, MIT's Day of
  AI materials for AI literacy (CUR-D9). Users: educators (Ark Academy's teachers, authoring and review),
  `001-tutoring` (assembly, realization, fallbacks), `008-outcomes` (word sets and assessment pictures), `007-evaluation`
  (scenario plans).
- **In scope**: the `Course`, `LessonPlan` and `CurriculumItem` aggregates; authoring and import; the review workflow with
  approvals bound to content hashes; publication (completeness, leak and readability checks, `005`'s pre-approval of every
  text); immutable published versions; the retrieval port (structured by step for the MVP, semantic by interests later);
  the shared-kernel module `arkacademy.shared.lexicon` (`LeakSpec`, `leaks`, including Hangul transliterations), whose
  semantics this context owns; each asset's source and licence; Korean first-language lines (CUR-D10); Korean-transfer
  pronunciations (CUR-D11); the MVP word set; (CUR-2026-12-02) group activity plans (call-and-response, pair prompts, hand signals, a song), the facilitation moves as ids with Korean-first texts, the
  teacher guide and the persona's lines (Lumi), under the same publication rules (CUR-I2).
- **Out of scope**: lesson behaviour → `001-tutoring`; safety judgement of texts → `005-safety` (this context asks for it at
  publication); progress → `002-learner-progress`; assessment procedure → `008-outcomes` (this context supplies its
  pictures and word sets); the partner's own systems → outside this repository.
- **Owns**: code `src/arkacademy/curriculum/{domain,application,adapters}` and `src/arkacademy/shared/lexicon.py` (semantics);
  data: schema `curriculum` (items, item versions, assets, approvals, plans, plan versions, courses, retrieval index);
  content sources `content/curriculum/*.yaml`; the authoring CLI; supporting files [invariants.md](./invariants.md),
  [contracts/curriculum-api.md](./contracts/curriculum-api.md), [contracts/facilitation-moves.md](./contracts/facilitation-moves.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Item | One word to teach, at a version: lexeme, variants, spelled-out form, allow-patterns, child-friendly explanation, example sentences, concept-story seeds, hint seeds (3 levels), fallback texts, pronunciation tolerance, optional picture, age band |
| Leak spec | The part of an item that defines `leaks(text, item)`: variants, the spelled-out form, allow-patterns for homographs ("kind of"), and Hangul transliterations and loanword forms ("브레이브", "바나나") |
| Source, licence | Where an asset comes from (`ark` for Ark Academy's curriculum, `mit-day-of-ai`, `in-house`) and the licence under which this product uses it, part of the asset's hashed content (CUR-D9) |
| L1 line | An approved Korean line attached to a step: an instruction or a meaning cue, quoted verbatim by `001` when the plan's `l1Support` is `hints` (CUR-D10) |
| Korean-transfer pronunciation | An accepted pronunciation of the word as Korean children commonly say it (an added vowel, /r/–/l/, /f/–/p/, /v/–/b/), approved by educators (CUR-D11) |
| Lesson plan | An ordered set of steps over 2–3 new words, with a fallback text for every move each step can produce; versioned |
| Course | The ordered lesson plans of an age band, with prerequisites between words |
| Asset | A text or picture attached to an item or step; `usage` is `teaching` or `assessment` (assessment pictures are never used in teaching) |
| Approval | An educator's sign-off on one asset's content hash |
| Published | A plan version that passed every check, frozen by its content hash; sessions pin it |
| Retrieval | Returning approved teaching assets of a pinned plan version for a step |
| Group plan | A plan version for a live class that Lumi facilitates: phases with time boxes, activities, the words, the moves, the re-anchoring ladder, the persona's lines and a teacher guide; published and frozen like a lesson plan (CUR-D20) |
| Activity | One kind of group play in a phase: `call_and_response`, `pair_prompt`, `hand_signal` or `song` (CUR-D20) |
| Facilitation move | One pre-approved text of the facilitator with an id and a kind, Korean first, with slots for a word or a nickname only where its kind allows (CUR-D21) |
| Teacher guide | The operator's guide to a group plan: what each phase is, what Lumi says, how to take over; never spoken to a child (CUR-D24) |
| Persona lines | The few texts that name the facilitator ("Lumi"); every other text says "I" (CUR-D23) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Upstream supplier with a published language: published plans, items, leak specs, fallbacks, the retrieval port | [contracts/curriculum-api.md](./contracts/curriculum-api.md); `curriculum.contracts` |
| `002-learner-progress` | Upstream: supplies `ItemRef`, to which `002` conforms, and the words' labels for the guardian's text | `curriculum.contracts.ItemRef`, `curriculum.contracts.WordLabels` |
| `005-safety` | Customer: every text is checked by the output guard and pre-approved at publication, group moves included; the group safe-response scripts are `005`'s, named in a plan by id | `safety.contracts.Preapproval`, `safety.contracts.group_safe_response` |
| `011-facilitation` | Supplier of published group plans and pre-approved facilitation moves, Korean first; `011` conforms and reports which plan and version ran | `curriculum.contracts` (`PublishedGroupPlan`, `FacilitationMove`), [contracts/facilitation-moves.md](./contracts/facilitation-moves.md) |
| `007-evaluation` | Upstream: scenarios use published plans | `curriculum.contracts` |
| `008-outcomes` | Supplier of the assessed word sets (A, B) and the assessment pictures; (CUR-2026-12-02) of the words of each group plan, so that a class's held-out set can be checked against it | `curriculum.contracts.AssessmentAssets`, `PublishedGroupPlan.words` |
| `009-platform` | Customer of the database, the CLI runtime and deploy | `platform.db` |
| Ark Academy curriculum (outside this repository) | Anti-corruption layer: Ark Academy's lesson materials (format pending CUR-Q1) are translated into draft items with source `ark`, never published without review | [contracts/curriculum-api.md](./contracts/curriculum-api.md) |
| MIT Day of AI (outside, potential) | Anti-corruption layer, later: AI-literacy materials (CC BY-NC-SA 4.0, noncommercial) enter as drafts and can be published only with a recorded written agreement (CUR-D9, CUR-Q5) | [contracts/curriculum-api.md](./contracts/curriculum-api.md) |

## 3. Current model (as of 2026-12-02)

**Amendment CUR-2026-12-02, built 2026-12-02 (CUR-2026-12-02 b)** (the group facilitator, `011-facilitation`; `docs/group-facilitation-analysis.md`): a **group plan** is published and frozen like a lesson plan, under the same
workflow and CUR-I2 (CUR-D20): phases with time boxes, activities of four kinds (call-and-response, pair prompts, hand signals, a song), the words (`words(plan)`), the **facilitation moves** as ids with
Korean-first texts (CUR-D21; the seed catalog is [contracts/facilitation-moves.md](./contracts/facilitation-moves.md)), the re-anchoring ladder, the persona's lines in which the facilitator is named **Lumi**
(CUR-D23), and a **teacher guide** (CUR-D24). Concealment is checked along the plan by the pair (phase, move), and a `{word}` slot is refused where the item is concealed (CUR-D22). **Every text is a draft
until the owner approves it** and a production profile refuses to load a published plan that holds one (CUR-D25). Who writes the group content, the song's licence, the persona's name and voice, the languages
of the activities and the class's level are the owner's and Ark Academy's (CUR-Q8 to CUR-Q11). Everything below this paragraph is as built on 2026-11-28.

## 3a. The lesson plan (as of 2026-11-28)

Proposed. Built (CUR-2026-11-28): the shared-kernel lexicon `arkacademy.shared.lexicon` (`LeakSpec`, `leaks`, `normalize`,
`has_hangul`); the `LessonPlan` aggregate with its three publication predicates and index rows, the `Course` aggregate, the
item values, the readability, licence and hashing rules, and the generators of leak-spec proposals (all in
`curriculum/domain`); the plan workflow (draft, edit, approve by hash, pre-approval through `005`'s port, submit, publish,
retire, fork), retrieval, the `CurriculumPort` reader, the assessment port and the word labels, the review packet and the retrieval audit
(`curriculum/application`); in-memory repositories and fakes, a reader for the authoring YAML, the importer and its CLI, and
the anti-corruption layers to Ark Academy (against an assumed record, CUR-Q1) and to Day of AI (`curriculum/adapters`); the
published language (`curriculum.contracts`). Not built: the PostgreSQL schema and adapter (T002, T038), the real Ark
Academy export reader, the 18-word MVP course and its pictures (T033), semantic retrieval (CUR-Q4).

### User scenarios and acceptance

1. **An educator publishes a lesson (P1).** Items and a plan are authored in YAML, imported as drafts, reviewed from a
   generated review packet (every text with its hash), approved per text by an educator, pre-approved by the output guard,
   and published; a text changed after approval blocks publication until re-approved. `CUR-I2`.
2. **A session pins what it teaches (P1).** A lesson started on version 3 of a plan keeps version 3 even when version 4 is
   published mid-lesson or while the lesson is paused. `CUR-I3`; GS-RES-06.
3. **The tutor gets only approved materials (P1).** The realizer's retrieval returns approved teaching assets of the
   pinned version only, never a draft, never an assessment picture. `CUR-P1`.
4. **Ark Academy content enters as draft (P1).** Ark Academy's materials for the pilot level arrive through the
   anti-corruption layer as draft items with source `ark`, are reviewed by Ark Academy's educators and change nothing that
   is published.
5. **Prerequisites stay sane (P3).** A prerequisite that would create a cycle, or put a word before its prerequisite in
   the course order, is refused. `CUR-I1`.
6. **A licence blocks publication (P2).** A plan that includes a Day of AI asset (CC BY-NC-SA 4.0) cannot be published in
   this paid product until a written agreement is recorded. `CUR-I2`.
7. **A transliteration is a leak (P1).** A Korean hint that writes the word in Hangul ("브레이브") blocks publication, while
   the Korean meaning ("용감한") does not. `CUR-I2`; GS-LEAK-05.

8. **A group plan publishes (P1, built).** Educators author a group plan in YAML with phases, activities, words and moves, import it as a draft, review the generated packet (every text and the teacher guide
   with its hash), approve each per hash, have each text pre-approved by `005`, and publish; a move text edited after approval blocks publication until re-approved. `CUR-I2`.
9. **A reveal word is not said early in a room (P1, built).** A call-and-response move with `{word}` in a phase where the word is still concealed, or a praise move reused in such a phase, blocks publication.
   `CUR-I2`; GS-GRP-14.
10. **The teacher gets a guide, the realizer does not (P1, built).** The teacher guide ships with the plan and is never returned by retrieval for teaching. `CUR-P1`.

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
- **FR-CUR-6**: content from Ark Academy (and later Day of AI) is imported through its anti-corruption layer as draft items
  and assets, with source and licence recorded; nothing is published automatically.
- **FR-CUR-8**: publication also requires every asset's licence to admit the course's commercial use (CUR-D9), every Korean
  line to be approved by a bilingual educator (CUR-D10), and every item's accepted pronunciations to include the
  Korean-transfer variants the educators approved for it (CUR-D11).
- **FR-CUR-9**: the MVP course's level matches the pilot cohort (Ark Academy's placement); each graded step of a plan whose
  `l1Support` is `hints` has an approved Korean meaning cue and a Korean re-explanation line.
- **FR-CUR-10** (CUR-2026-12-02, built): a group plan has phases in the order warm-up, one or more activity and review phases, close; each phase has a time box, a mode (whole room or breakout), a turn pattern and
  an ordered script of move ids; the ladder's last rung is the hand-back; the plan names its words (CUR-D20).
- **FR-CUR-11** (built): every facilitation move has an id, a kind, Korean and English texts, a leak spec where it can conceal a word, an educator's approval (a bilingual educator for the Korean, CUR-D10) and a `Preapproved`
  verdict per text hash; a text names no child except through `{nickname}` in the kinds that allow it (CUR-D21).
- **FR-CUR-12** (built): publication checks concealment along the plan by (phase, move) and refuses `{word}` of a concealed item; the check is the function `lexicon.leaks` over each item's whole leak spec (CUR-D22).
- **FR-CUR-13** (built): a published group plan satisfies `well_formed`, the function that `011`'s `OpenClass` runs; the plan carries a teacher guide approved per hash and the persona's lines (CUR-D23, CUR-D24).
- **FR-CUR-14** (built): every text of a group plan carries the `draft` mark until the owner approves it, and a production profile refuses to load a published group plan that holds one (CUR-D25).
- **FR-CUR-7**: the MVP course (CUR-D1) and its assessment pictures exist and are published before the pilot.

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `Course` | CUR-I1 | The prerequisite graph is acyclic and the course order respects it |
| `LessonPlan`, `GroupPlan` | CUR-I2 | Published means complete, leak-free (Hangul transliterations included), readable, licensed for commercial use and approved for the exact content; (CUR-2026-12-02) for a group plan also leak-free along its phases, well-formed and with an approved teacher guide |
| `LessonPlan` | CUR-I3 | A published version's content never changes |
| Publication, index, retrieval | CUR-P1 | Retrieval returns only approved teaching assets of the pinned version |

Proofs and evidence: [invariants.md](./invariants.md). CUR-2026-12-02 extends CUR-I2 (a group plan, S5 to S7, a new CTI) and CUR-P1 (a teacher asset is never retrieved) without a new id and without weakening anything.

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| CUR-D1 | MVP course: 18 words from Ark Academy's young-learner curriculum at the pilot cohort's level, chosen by Ark Academy's educators, in three sets of six: A and B (balanced for difficulty, assessed in the pilot's counterbalanced design, and not taught in the cohort's Ark Academy classes during the pilot, `008` OUT-D11) and C (practice, not assessed); 9 lesson plans of 2 words each, plus 3 review-heavy plans; useful general words (Tier Two, such as *brave*) where the level allows, concrete everyday words otherwise (amended CUR-2026-11-27 b) | `008-outcomes` needs two balanced assessed sets; the words must fit what Korean five-year-olds in Ark Academy's programme can understand in an English story (`001` research R7, R10) |
| CUR-D2 | Publication needs an educator approval per text hash and a `Preapproved` verdict per text hash | Fallbacks are spoken without a live guard (TUT-P1 relies on pre-approval); approvals bound to hashes cannot be carried over to edited text (CUR-I2's CTI) |
| CUR-D3 | Versions are immutable once published; sessions pin plan id, version and content hash | Resume and evaluation must see exactly what the child saw (TUT-P2, EVL-P2) |
| CUR-D4 | Content from any source outside this repository (Ark Academy, Day of AI) enters only as drafts through its anti-corruption layer | A source's change must never alter a published lesson |
| CUR-D5 | Retrieval: structured by step in the MVP; semantic retrieval later, behind the same port; both confined to approved teaching assets of the pinned version | The MVP's materials per step are few; a vector index earns its place when interest-specific variants multiply (constitution IX) |
| CUR-D6 | Assessment pictures are separate assets (`usage = assessment`) and never retrieved for teaching | A test must measure the word, not memory of a picture seen in the lesson |
| CUR-D9 | Every asset records its source and licence as part of its hashed content; publication requires `admits(licence, agreement, commercial)` from a fixed table: Ark Academy's proprietary licence admits it; MIT Day of AI materials (CC BY-NC-SA 4.0, noncommercial) only with a recorded written agreement; anything unknown never | The product is paid (`008` OUT-D12); Day of AI's terms forbid commercial use without permission, so a "potential partnership" is not a licence (owner's analysis, 2026-11-27) |
| CUR-D10 | Korean first-language lines (instructions, meaning cues, re-explanations) are curriculum assets like any text: authored by Ark Academy's educators, approved by a bilingual educator per hash, pre-approved by `005`, leak-checked | `001` quotes them verbatim (TUT-D19); no Korean is generated |
| CUR-D11 | The leak spec includes the word's Hangul transliterations and loanword forms, and the pronunciation list its Korean-transfer variants, both proposed by a generator and approved by educators | For a Korean child, "바나나" says *banana* (concealment, TUT-I6); "브레이브" is a right answer said with a Korean accent (TUT-D7) |
| CUR-D12 | The licence table (CUR-D9) admits a third licence, `in-house`: content the product's own educators write, owned by the product, beside `ark-proprietary` and the conditional `CC-BY-NC-SA-4.0`; the table is `domain/licence.py`, fixed and versioned with the code, and an unknown licence or use still admits nothing (amended CUR-2026-11-28) | CUR-D9's table named only Ark Academy's and Day of AI's licences, yet a plan's own closing texts and content authored in-house (CUR-Q1's fallback) need a licence the table admits |
| CUR-D13 | A plan carries two plan-level fallbacks besides the per-step ones of FR-CUR-2: `wrap_up` and `re_engage`, generic texts that say no word of the plan (leak-checked against every item); `SafeResponse` is `005`'s script and not the curriculum's (CUR-2026-11-28; open question CUR-Q6) | The closing and the welcome back can interrupt any step (001 envelope rules 2 and 3); one generic text is safe at every step without a text per step |
| CUR-D14 | An item version is published once: a plan version that includes an item version already published with other content (its fields, or the hash of any asset it names) is refused (`item_conflict`); a correction is a new item version (CUR-2026-11-28) | `items(refs)` must answer one item per reference and published content never changes (FR-CUR-4) |
| CUR-D15 | Retrieval puts first the assets tagged with an interest of the learner, then the untagged ones, and never an asset tagged only for other interests; a learner without interests gets the untagged assets (CUR-2026-11-28) | FR-CUR-5's "filtered by the learner's interests when variants exist": an interest-specific variant is for that interest only, and a guardian may have given none |
| CUR-D20 | **Group plans** (built 2026-12-02): a `GroupPlan` is a plan version for a live class with the lifecycle, hashing, pinning and immutability of a `LessonPlan` (CUR-D2, CUR-D3, CUR-D14) and CUR-I2's publication checks; its content is phases (kind, time box, mode, turn pattern, activity, concealed items, script, moves), the ladder, the parameters, the persona lines and the teacher guide; the activity kinds are a closed list (`call_and_response`, `pair_prompt`, `hand_signal`, `song`); `words(plan)` names the items so that a class's held-out set can be checked (`008` OUT-D31); a plan is published per word set when the class pilot needs twins **As built**: a group plan lives in the same aggregate (`PlanVersion.content` is a `PlanContent` or a `GroupPlanContent`; `completeness`, `approval_gaps`, `licence_gaps` and `index_rows` dispatch on the type); the moves, the persona's lines and the guide are `Asset`s of the content, so approval by hash, pre-approval by text hash and licences are the lesson's; `well_formed` is over the published type (`PublishedGroupPlan`), in the pure `domain/group_published.py` and re-exported by `curriculum.contracts` (the architecture test lets a domain import nothing but itself and the shared kernel), which `011` imports, and `Publish` calls it on the view of the content (`group_view`); a group plan names its `course_id`, and a phase names the `items` it works on (what a `{word}` slot stands for) beside the items it `conceals`; the index rows of a group plan are the pictures an activity shows, at the phase's position, and the guide at step -1 with usage `teacher`. | A class is a different plan shape but the same publication risk; reusing the workflow keeps one standard of "published". Rejected: a group plan as a flag of a lesson plan (its steps are one learner's) |
| CUR-D21 | **Facilitation moves as ids** (built 2026-12-02): each move has an id, a kind (`011`'s list), Korean and English texts (Korean first: the English is a gloss for readers and for the English phases), slots only where the kind allows (`{nickname}` in `Invite` and `ReleaseTurn`, the child's own words in `EchoChild`, `{word}` the plan's item), an educator's approval per hash (a bilingual educator for the Korean, CUR-D10) and a `Preapproved` verdict (`005`); `011`'s policy chooses moves by kind and id and a model may only word the kinds it is allowed to (FAC-D14) **As built**: the slots are `{word}`, `{nickname}` (Invite and ReleaseTurn only) and `{own}` (EchoChild only, the child's own words); both languages of a move have the same slots; the seed catalog adds two phase introductions (`mv.phase.next`, `mv.phase.close`), because every phase needs one; a move names its `rung` (a ladder move) or its `activity` (the kind of play it belongs to); a move that holds a slot is pre-approved as a template (CUR-D26). | The model never decides who speaks or what the room does (constitution IV); the texts are the educators' and are checked before a child hears them |
| CUR-D22 | **Concealment along the phases** (built 2026-12-02): each phase lists the items it conceals; every move of the phase's script and `moves` set, and of every earlier phase in script order, is leak-checked against those items, and a `{word}` slot of a concealed item is refused; a move reused in several phases is checked in each (the pair (phase, move)), not once; the check is the function `leaks` over the item's whole leak spec, Hangul transliterations included (CUR-D11) **As built**: a phase hides its own concealed items and every item that a later phase conceals; each move it may use (`moves`, a superset of its `script`) is checked against them in both languages, with `{word}` resolved to the phase's `items` and refused where one of them is hidden (`word_slot_concealed`, `word_slot_without_item`); for a literal text the earliest phase is the strictest, so the pair matters for a move that a later phase lists but its script does not use, and for the slot; `group_leaks` is the function. | The group analog of `001` WF5; a praise move that is harmless in the reveal phase says the word in the elicitation phase (CUR-I2's new CTI) |
| CUR-D23 | **The persona is named Lumi in copy** (built 2026-12-02, a working name until the owner decides, FAC-Q5): the name and the self-introduction live in two persona lines (`persona.intro`, `persona.goodbye`) and nowhere else; every other text says "I" or nothing **As built**: `PERSONA_NAME` (`ko` 루미, `en` Lumi) in `domain/group.py`; a move text that holds either spelling in any case is `persona_name`, a persona line without its name is `persona_name_missing`; the guide, which is never spoken, may name her. | A change of the name or voice (the owner's, analysis Q5) touches two lines and their approvals, not every text of every plan |
| CUR-D24 | **The teacher guide** (built 2026-12-02): part of the group plan version, Korean first, approved per hash by an educator, usage `teacher`: never retrieved for teaching (CUR-P1), never spoken, so the output guard, the readability limits and the leak check do not apply to it; a plan without an approved guide is not complete **As built**: `Usage.TEACHER`; the guide is two assets (Korean, English), approved by hash like any text (a bilingual educator for the Korean) and not pre-approved (`approval_gaps` and `PlanWorkflow.preapprove` skip usage `teacher`); the plan is incomplete without one (`no_guide`). | The operator needs a document; keeping it inside the frozen version means the guide a teacher read is the guide of the plan that ran |
| CUR-D25 | **All group texts are drafts until the owner approves them** (built 2026-12-02): every text of a group plan, the persona lines and the guide carry a `draft` mark in the catalog; publication in a development or test profile may proceed after the educators' approval, and a production profile refuses to load a published group plan that holds a draft text (the mechanism of `004` FAM-D22); the seed texts of contracts/facilitation-moves.md are drafts **As built**: `GroupPlanContent.drafts` names the assets that carry the mark and is part of the hashed content; `GroupPlanReader(plans, profile)` raises `DraftTextRefused` (a count, never a text) for a production profile, which is the default; development and test profiles load it; the seed plans mark every asset. | Texts spoken to children are the owner's to approve (AGENTS.md); a draft must not reach a real class unmarked |
| CUR-D26 | **A move with a slot is pre-approved as a template** (built 2026-12-02): `PlanWorkflow.preapprove` asks `005` for a verdict on a text that holds a slot with `template=True` (`PreapprovalPort.preapprove(text, ref, *, template=False)`), and `005` judges it in its template context (SAF-D29), because the slots are filled before anything is spoken and a literal slot cannot pass the output guard; the verdict is bound to the template's hash, as the approval is | The build found that no verdict can be had for a text with a slot otherwise, and a verdict per nickname cannot exist before the roster does; the realized text is checked live by `011` |

Technical decisions CUR-D7 to CUR-D8 and CUR-D16 to CUR-D19 are in [plan.md](./plan.md).

### Success criteria and measurements

- **SC-CUR-1**: the MVP course is published with 100 % of texts approved and pre-approved, before the release gate.
- **SC-CUR-2**: no draft or assessment asset is ever retrieved for a lesson (property tests; a nightly audit of retrieval
  logs against the index).
- **SC-CUR-3**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `curriculum/domain` and
  `shared/lexicon.py`.

## 4. Open questions and pending owner decisions

- **CUR-Q1**: Ark Academy's curriculum materials for the pilot level: their format and export, and the licence under
  which this product uses them (the owner's own content, or an agreement between Ark Academy and the product's company) ·
  owner · blocks FR-CUR-6 and the pilot course (otherwise authored in-house by Ark Academy's educators in YAML).
- **CUR-Q2**: source and licence of the pictures · owner · blocks FR-CUR-7.
- **CUR-Q3**: the educators who author and review: Ark Academy's teachers (at least two, early-childhood qualified, at least
  one bilingual in Korean and English as lead) · owner · blocks SC-CUR-1 and `007-evaluation`.
- **CUR-Q4**: the embedding provider for semantic retrieval (P2) · owner · blocks nothing in the MVP.
- **CUR-Q5**: a partnership with MIT's Day of AI for AI-literacy content (for children and for parents), and its terms for
  a paid product · owner · blocks nothing in the MVP (AI literacy is a later subject).
- **CUR-Q8**: who writes the group content (Ark Academy's educators, in-house), the song's lyrics and melody and their licence (`in-house` admits original lyrics; a traditional song or a recorded melody is an unknown
  licence and admits nothing, CUR-D12), and whether Lumi sings or plays an audio asset (`006`) · the owner with Ark Academy · blocks the song activity's publication, not the build.
- **CUR-Q9**: the persona's name (Lumi is a working name), voice and whether it has a video tile (an animated avatar is outbound video, never ingested video) · the owner (analysis Q5, `011` FAC-Q5) · blocks the
  persona lines' approval.
- **CUR-Q10**: the owner's approval of every group text, the seed moves and the guide's wording, with a bilingual educator's review of the Korean (CUR-D25) · the owner and the lead educator · blocks any publication
  in a production profile and so any real class.
- **CUR-Q11**: the class's level and size, the ages (still five-year-olds?), the language of each activity (Korean, English or both, analysis Q6) and which words go in the first group plans (from Ark's curriculum,
  CUR-Q1) · the owner with Ark Academy · blocks the first real group plan, not the build.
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

- **2026-12-02 (b)** · CUR-2026-12-02 b group plans built · the same instruction (this entry builds the spec of the entry below; no new owner decision, nothing weakened) · built with fakes: `GroupPlanContent` in the plan aggregate, `well_formed` and the published language
  (`domain/group_published.py`, re-exported by `contracts/group.py`), the leak check over (phase, move), the slot, persona and guide rules, the draft marks and the production profile's refusal (`GroupPlanReader`), the seed draft plans (twins A and B, `domain/group_seed.py`, the YAML under
  `tests/fixtures/curriculum/groups/`, equal to the seed), the importer for `group:` files, the review packet of a group plan, `Usage.TEACHER` and the guide's index rows · CUR-I2 extended (mutants `mu-7` to `mu-11`), CUR-P1 extended (`mu-4`) · found by the build:
  a text with a slot cannot pass `005`'s output guard (CUR-D26, SAF-D29); `011`'s data-model lets `{nickname}` stand in an EchoChild while this contract's text does not (this build follows the contract and reports it); a move's checks per pair
  are redundant for a literal text because concealment only shrinks over a plan (the pair still matters for the slot and for a move that is listed but not scripted); a group plan names its `course_id` so that `next_plan(course_id, roster_size)` can find it · the patches
  of `CUR-I2/mu-4` and `mu-5` were re-made for the lines the build changed · not built: the PostgreSQL adapter and the migration for group plan versions (T065, behind T038), `content/curriculum/groups/` (the authors' directory: the fixtures are invented),
  the owner's approval of any text (CUR-Q10), the song's licence (CUR-Q8) · tasks T060 to T064 and T066 done, T065 open
- **2026-12-02** · CUR-2026-12-02 group plans, facilitation moves, the teacher guide and Lumi's name · the owner's instruction of 2026-12-02 ("draft that analysis and implement ALL autonomously"), recorded in
  `docs/group-facilitation-analysis.md` as the approval of `011-facilitation` and of the amendments of its section 4 · this context: group activity plans with four activity kinds and the words of a plan (CUR-D20); the
  facilitation moves as ids with Korean-first texts and a seed catalog of drafts ([contracts/facilitation-moves.md](./contracts/facilitation-moves.md), CUR-D21); concealment checked along the phases by (phase, move)
  and `{word}` refused where concealed (CUR-D22); the persona named Lumi in two lines (CUR-D23); the teacher guide (CUR-D24); every text a draft until the owner approves (CUR-D25); CUR-I2 extended to group plans
  (S5 to S7, a new CTI, five curated mutants) and CUR-P1 (a teacher asset is never retrieved), no id added and nothing weakened; FR-CUR-10 to FR-CUR-14; scenarios 8 to 10; the relation with `011-facilitation`;
  questions CUR-Q8 to CUR-Q11. Owner-only and not decided here: the texts, the persona's name and voice, the song's licence, the class's level and languages · proposed (no code; tasks T060 to T066)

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
  lexicon, the aggregates, the workflow, retrieval, the reader, the importer, the CLI and the two source layers, with unit,
  property (`pt-init`, `pt-step`, `pt-trace`), integration and contract-shaped tests, the 14 curated mutants of CUR-I1 to
  CUR-P1 (all killed) and mutation scores (plan.md, "As built and measurements"); defects found in the specs and amended
  here: the licence table lacked the product's own licence (CUR-D12); FR-CUR-2's moves leave `wrap_up` and `re_engage`
  unassigned (CUR-D13); the contract's `Asset` carried no content and `PublishedItem` no fallbacks, `next_plan` had no
  failure value and `AssessmentAssets` no port (contracts amended); `CUR-I1`'s cycle check is implied by its order check
  (invariants.md, clarification: the mutants are told apart by the rejection code); the task T010's test path is
  `tests/unit/shared/test_lexicon.py` and `tests/property/curriculum/test_lexicon.py` · implemented (the PostgreSQL schema
  and adapter, the MVP course content and the real Ark Academy reader are not)
- **2026-11-27** · CUR-2026-11-27 b the owner's strategy analysis · owner request (2026-11-27): "improve ALL your SpecKit
  artifacts and analysis accordingly", with "Proprietary curriculum from Ark Academy, plus a potential partnership with
  MIT's 'Day of AI' program" and Korea first · the content source is Ark Academy's curriculum (CUR-D1, CUR-D4 amended,
  CUR-Q1, CUR-Q3); licences become part of publication (CUR-D9) and Day of AI materials need a written agreement
  (CC BY-NC-SA 4.0); Korean first-language lines (CUR-D10); Hangul transliterations in the leak spec and Korean-transfer
  pronunciations (CUR-D11); CUR-I2 strengthened (mutants `mu-5`, `mu-6`); FR-CUR-8, FR-CUR-9 · proposed (no code)
- **2026-11-27** · CUR-2026-11-27 context created · owner request (2026-11-27), as for `001-tutoring` ("curriculum
  retrieval", "external partner adapters") · boundary, model, invariants CUR-I1 to CUR-I3 and CUR-P1 with their proofs and
  evidence, decisions CUR-D1 to CUR-D8 · proposed (no code)
