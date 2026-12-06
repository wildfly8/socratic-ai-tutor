# Context: Curriculum

**Spec**: `specs/003-curriculum` · **Code**: CUR · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-12-05 (CUR-2026-12-05: phase 8 built) and 2026-12-03 (CUR-2026-12-03 b: REDEFINED for the Socratic tutor: the content unit is the inquiry, the importer reads the owner's own essays, the vocabulary, picture, first-language and Hangul design is withdrawn; before it CUR-2026-12-03: the removals of the owner's scope change; CUR-2026-11-29: CUR-Q7 answered by `002`; CUR-2026-11-28: the aggregates, the lexicon, publication, retrieval and the importer built and measured)

## 1. Boundary

- **Purpose**: What is taught and how it is kept honest: the **inquiry**, one Socratic unit of content derived from one of the owner's
  essays (concepts, claims with rubric elements and concealed terms, ordered guiding questions each with a scaffold ladder and an honest
  explanation, misconceptions, prerequisites, fallback texts); the **course** that orders inquiries; the **review workflow** through which
  an AI-drafted inquiry becomes published content only by a person's approval; immutable published versions; the retrieval of approved
  teaching material for a session; and the **knowledge-base importer**, the anti-corruption layer that reads the owner's essays and
  proposes drafts. Users: reviewers (the owner or the owner's delegates: review and approval), `001-tutoring` (assembly, realization,
  fallbacks), `002-learner-progress` (concept ids and labels), `007-evaluation` (scenario inquiries), `008-outcomes` (assessment questions
  and the terms of held-out claims).
- **In scope**: the `Inquiry` and `Course` aggregates; the importer with its read-only `KnowledgeBase` port, its admission policy, the
  provenance record and the drafting step (a model behind the model port proposes a draft); the review workflow with approvals bound to
  content hashes; publication (completeness, leak, readability and licence checks, `005`'s pre-approval of every spoken text); immutable
  published versions; the retrieval port (by question and phase); the shared-kernel module `socratic_ai_tutor.shared.lexicon` (`TermSpec`,
  `states`, `covers`, `normalize`; used by `001`, `003` and `008`), whose semantics this context owns; the licence model (`in-house` only); the report of source drift; the first course.
- **Out of scope**: session behaviour → `001-tutoring`; the safety judgement of texts → `005-safety` (this context asks for it at
  publication); learner progress → `002-learner-progress`; the assessment procedure and which claims are held out →
  `008-outcomes` (this context supplies the assessment questions and the concealed terms); the knowledge base itself and its export into
  `content/kb/` → outside this repository (the owner's, read through the `onto-kb` connector).
- **Owns**: code `src/socratic_ai_tutor/curriculum/{domain,application,adapters,contracts}` and `src/socratic_ai_tutor/shared/lexicon.py`
  (semantics); data: schema `curriculum` (inquiries, inquiry versions, units, approvals, courses, retrieval index, import records);
  content: `content/kb/` (the exported essays: proprietary, read-only input) and `content/inquiries/*.yaml` (drafts and reviewed sources);
  the authoring CLI; supporting files [data-model.md](./data-model.md), [invariants.md](./invariants.md),
  [contracts/curriculum-api.md](./contracts/curriculum-api.md), [contracts/knowledge-base-importer.md](./contracts/knowledge-base-importer.md),
  [plan.md](./plan.md), [tasks.md](./tasks.md), [quickstart.md](./quickstart.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Inquiry | The unit of content: one Socratic inquiry derived from one essay, versioned: `id`, `title`, `source` (provenance), `concepts[]`, `claims[]` (each with its misconceptions), `questions[]` (ordered), `materials[]`, `prerequisites`, `fallbacks`, whether it is for minors |
| Concept | An idea an inquiry teaches, with a stable `concept_id` shared by every inquiry and version that teaches it, and a label; `002` keeps progress per concept |
| Claim | A statement the learner is led to articulate, about one or more concepts (the first the principal), with its rubric elements, its concealed terms and its misconceptions (CUR-D32) |
| Rubric element | One thing an articulation should say, as the term specs that show it (`accepts`); the deterministic matcher of `001` reads them; an articulation covers the rubric when it covers every element |
| Concealed term | A word or phrase that states or gives away a claim, as a `TermSpec` (its forms, its allow-patterns): no pre-explanation text says it while the claim is unresolved; the forms of the claims of one inquiry are disjoint (CUR-D29) |
| Question | A guiding question about one claim: `teaching` (with a scaffold ladder and an honest explanation) or `assessment` (an `explain` question, or a `choice` question with options of which one holds) |
| Scaffold ladder | Four texts for one teaching question, in order: L1 re-ask in other words, L2 a narrower question, L3 an example or an analogy, L4 a partial explanation |
| Honest explanation | The text that states the claim plainly, used when the learner asks or the ladder is spent |
| Misconception | A common error about a claim, recognised in the learner's words by a trigger term spec, with a probing question and a challenge (a counter-example or a tension) |
| Pre-explanation text | A text said while its question is open (the question, the ladder L1 to L4, the redirect, a probe or challenge): it says no term of a claim that is still unresolved, its own included (CUR-D28) |
| Explanation text | The explanation and the acknowledgement of a question, the moves that resolve it: they may state their own claim's terms, never a later question's (CUR-D28) |
| Material | Teaching material attached to a question and retrieved for the realizer: an essay excerpt, an example, an analogy or a counter-example; `scaffold` usage while the question is open, `explanation` usage from its resolution on (CUR-D35) |
| Unit | What a reviewer approves, each by its content hash: a text, a claim, a concept, a misconception, a material, or the `structure` of the inquiry (the order of its questions and the links between its ids) |
| Draft | An inquiry version being written; every AI-drafted unit is a draft until a person has approved its hash (CUR-D31) |
| Reviewer | A person named by the owner (the owner or a delegate) who approves units (CUR-D36) |
| Approval, pre-approval | A reviewer's approval of one unit's content hash; `005`'s `Preapproved` verdict for one spoken text's hash |
| Source, licence | Where an inquiry's essay comes from (`in-house`: the owner's own content) and the licence under which this product uses it, part of every unit's hashed content (CUR-D12) |
| Provenance | The knowledge-base file id, name, modified time and content hash of the essay an inquiry comes from (CUR-D30) |
| Published | An inquiry version that passed every check, frozen by its content hash; sessions pin it |
| Inquiry reference, pin | `InquiryRef`: `(inquiry_id, version, content_hash)`, what a session keeps of an inquiry (CUR-D3) |
| Retrieval | Returning approved teaching material of a pinned version for a question and a phase |
| Course | The ordered, acyclic set of inquiries a learner works through |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Upstream supplier with a published language: published inquiries (claims, rubric elements, concealed terms, questions with scaffold ladders and honest explanations, misconceptions, fallbacks), the concealed-term specs, the lookup of inquiries for a concept (reviews), the retrieval port and the term matcher of the shared kernel (`TermSpec`, `states`, `covers`) | [contracts/curriculum-api.md](./contracts/curriculum-api.md); `curriculum.contracts`; `shared.lexicon` |
| `002-learner-progress` | Upstream: supplies `ConceptRef`, to which `002` conforms (progress is kept per concept, across inquiry versions), and the concepts' labels for the learner's report | `curriculum.contracts.ConceptRef`, `curriculum.contracts.ConceptLabels` |
| `005-safety` | Customer: every spoken text is checked by the output guard and pre-approved at publication | `safety.contracts.Preapproval` |
| `007-evaluation` | Upstream: scenarios use published inquiries | `curriculum.contracts` |
| `008-outcomes` | Supplier of the assessment questions of the claims of an inquiry (`explain` and `choice`, never used for teaching), of the concealed terms of any claim (a held-out claim's terms, which `001` keeps unstated) or concept, and of the term matcher of the shared kernel | `curriculum.contracts.AssessmentPort`, `CurriculumPort.concealed_terms`, `CurriculumPort.claim_terms`; `shared.lexicon` |
| `009-platform` | Customer of the database, the model gateway (the drafting step's route carries no learner data), the CLI runtime, the scheduler and deploy | `platform.db`, `platform.contracts.model` |

## 3. Current model (as of 2026-12-03 b)

**Proposed; the redefinition is specified here and not built.** The code on disk is the earlier design's (built 2026-11-28, trimmed
2026-12-03) and is re-made in phase 8 of [tasks.md](./tasks.md), test first; until then the tests and curated mutants of the earlier
design stand as they were, and the History says which of them the redefinition withdraws. What the new code keeps from the earlier build:
the aggregates' shape (`decide` and `evolve`, an append-only change log), the canonical content hash, the workflow (draft, edit, approve by
hash, pre-approve, submit, publish, retire, fork), the in-memory catalog and its transaction hook, the YAML subset reader, the review
packet, the retrieval service and the matching core of the lexicon. What is withdrawn: the word item, the lesson plan and its steps, picture
assets, pronunciation lists, first-language lines, Hangul transliterations, interest variants, and the earlier licences and
sources (History).

The product teaches by asking, so a published inquiry is a promise about what the tutor may say and when: it never states a claim before the
learner has had a real chance to reach it, and every text it can say was approved by a person and, if spoken, pre-approved by `005`.

### User scenarios and acceptance

1. **A reviewer publishes an inquiry from an essay (P1).** The importer reads one of the owner's essays through the `KnowledgeBase` port,
   records its provenance, and the drafting step proposes an inquiry as a draft in which every unit is marked AI-drafted. A generated review
   packet lists every unit with its content hash and authorship, and what would block publication. A reviewer edits, then approves each unit by
   hash; `005` pre-approves every spoken text; the inquiry is submitted and published. A text changed after its approval blocks publication until
   it is approved again. `CUR-I2`; GS-TOTAL-01.
2. **A session pins what it teaches (P1).** A session started on version 3 of an inquiry keeps version 3 even when version 4 is published
   mid-session or while the session is paused. `CUR-I3`; GS-RES-06.
3. **The tutor gets only approved material, and none that gives the answer away early (P1).** The realizer's retrieval returns approved
   teaching material of the pinned version for the question asked: while the question is open only `scaffold` material, never `explanation`
   material, never an assessment question, never a draft. `CUR-P1`; GS-LEAK-01.
4. **A text that gives the claim away blocks publication (P1).** A scaffold at level 2 or 4 that says the concealed term "modus ponens", or a
   question that says a term the learner is meant to produce, cannot be published; the explanation of the same question may say it, and may
   not say a term of a later question. `CUR-I2`; GS-LEAK-02.
5. **Only the owner's essays enter (P1).** A file in a subfolder, a chat archive, a Stack Exchange export, a pre-examined folder or the
   knowledge base's README is excluded by the admission policy and recorded as excluded; no draft is made from it. `FR-CUR-15`.
6. **AI-drafted text is a draft until a person approves it (P1).** The drafting step can propose and nothing else: it cannot approve,
   submit or publish; a text that no person approved is never published, whoever or whatever wrote it. `CUR-I2`.
7. **An essay changes after publication (P2).** The drift check reports that the essay's modified time or content hash differs from the
   provenance of a published inquiry; the published version stays as it is and a reviewer may start a new draft version. `CUR-I3`; `FR-CUR-19`.
8. **Prerequisites stay sane (P3).** A prerequisite that would create a cycle, or put an inquiry before its prerequisite in the course
   order, is refused. `CUR-I1`.
9. **A licence blocks publication (P2).** A unit whose source carries a licence the table does not list cannot be published. `CUR-I2`.
10. **A held-out claim stays unstated (P1, with `001` and `008`).** `008` names a learner's held-out claims (its `HeldOutPort` returns claim
    references); `001` asks this context for their concealed terms (`claim_terms`) and keeps them out of every utterance; this context supplies
    them. `FR-CUR-18`; `008` OUT-P1.

### Edge cases

- A concealed term that is also an ordinary word ("valid", "form"): the allow-patterns list the phrases that do not count, the reviewer judges, and a term that cannot be concealed without making the texts unwritable is a reason to choose other terms (`008` OUT-Q20).
- A form shared by the concealed terms of two claims of one inquiry (the forms of an inquiry's claims must be disjoint), a rubric form that no concealed term covers, a choice question with no correct option or with two: refused at publication (`shared_term`, `rubric_term_not_concealed`, `bad_options`).
- A form shared by claims of two different inquiries, or by a claim and a held-out claim: allowed at publication, because two inquiries need not meet in one session; the packet warns of it, and `001` refuses a plan that would hold both claims and leaves such a review out (`001` WF3, FR-TUT-2).
- A paraphrase of a claim that uses none of its terms is not seen by the lexical check: the reviewer's judgment at approval and the claim guard at run time cover it (CUR-D28).
- An essay that holds no clear claim, a drafting reply that omits fields, an essay too long for the model route (`too_long`): the draft is incomplete or absent, the packet and `Complete` say what is missing, and nothing is published.
- An essay edited after import or after publication: a proposal is written beside the draft and never over it, the drift check reports the published inquiry's essay as changed, and the published version stays; a new draft version has a new provenance, which changes the `structure` unit
  and nothing else (the provenance is part of that unit's hash, and the units' hashes hold only the provider and the licence, CUR-D12).
- A re-import over a draft that holds an approval or a person's edit: `draft_in_progress`, reported and left alone (CUR-D31).
- A subfolder file, a `README.md`, a non-markdown file, a file without provenance, an empty file: excluded with its reason; a top-level markdown file that is not an essay passes the policy, and the reviewer, who sees its name and provenance in the packet, is the check (CUR-D30).
- A concept id used by two inquiries with two labels: allowed, the id is the identity and the label comes from the newest version (CUR-D32); a claim that bears on two concepts credits both.
- A version retired while a session pins it: it resolves for that session (FR-CUR-4); a retired version is never offered by `next_inquiry` or `inquiries_for`.
- A course file that lists an inquiry before its prerequisite, or closes a cycle: refused with the precise reason (CUR-I1).
- A minor and an inquiry that is not for minors: `001` refuses to assemble it, and `next_inquiry` does not skip to another (CUR-D34, CUR-Q12).
- Retrieval asked for the phase `explain` before the question is resolved is `001`'s defect; a caller that names no phase gets `pre` (CUR-D35).

### Requirements

- **FR-CUR-1**: an inquiry carries the fields of the ubiquitous language (data-model §2); a claim bears on one or more concepts; a
  concealed term's `TermSpec` is proposed by the drafting step and the variant generator, and approved by a reviewer; `states(text, spec)`
  normalizes (Unicode NFKC, case-fold, punctuation) and matches whole-word forms of the term and its aliases and the principal form spelled
  out, except inside allow-patterns (CUR-D16).
- **FR-CUR-2**: an inquiry version has, for every teaching question, the question text, the scaffold ladder L1 to L4, the explanation, an
  acknowledgement and a redirect; for every misconception a probe and a challenge; and for the inquiry the five texts `frame`, `probe`, `summarise`,
  `wrap_up` and `re_engage` (CUR-D13), so that `001` can offer a deterministic fallback for every move of its envelope except the safe
  response, which is `005`'s (TUT-P3).
- **FR-CUR-3**: publication refuses unless the inquiry is complete (data-model §3), every unit has a reviewer's approval for its current
  hash, every spoken text has a `Preapproved` verdict from `005` for its text hash, every pre-explanation text passes the leak check against
  the terms concealed where it is said (computed along the inquiry, CUR-D28), every rubric term is itself concealed and the concealed term forms of the claims are disjoint from one another (CUR-D29), every text meets
  the readability limits (CUR-D33), every unit's licence is admitted (CUR-D12), and the inquiry says whether it is for minors (CUR-D34).
- **FR-CUR-4**: published and retired versions never change; a correction is a new version; retired versions stay resolvable for sessions
  that pin them.
- **FR-CUR-5**: `retrieve(ref, question_id, k, phase="pre")` returns approved teaching material of the pinned version attached to the question:
  `scaffold` material for the phase `pre` (the default), `scaffold` and `explanation` material for the phase `explain`, never an assessment question;
  semantic retrieval over approved material (pgvector) is a later step behind the same port (CUR-Q4).
- **FR-CUR-6**: content from the knowledge base is imported through the anti-corruption layer as a draft with its provenance recorded;
  nothing is published automatically; a re-import never overwrites a draft that holds an approval or a person's edit (it reports it).
- **FR-CUR-7**: the first course (inquiries from the owner's first essays, with their assessment questions) exists and is published before the
  pilot; which essays come first and who reviews them are the owner's (CUR-Q3).
- **FR-CUR-8**: publication requires the licence to admit commercial use by the fixed table; the table knows `in-house` only (CUR-D12).
- **FR-CUR-9**: the first course's audience matches the pilot cohort: a minor is never given an inquiry that is not `for_minors` (CUR-D34).
- **FR-CUR-15**: the `KnowledgeBase` port is read-only (`documents()` and `read(document_id)`); its directory adapter reads exported markdown
  files under `content/kb/`; the admission policy admits only the top-level essay files and records every exclusion with its reason
  (CUR-D30; contracts/knowledge-base-importer.md).
- **FR-CUR-16**: the drafting step takes one admitted essay and proposes an inquiry through the model port; in tests it replays recorded
  replies and never calls a live model; every unit it proposes is marked AI-drafted; its failure is typed and never publishes anything
  (CUR-D31). A draft written in an assistant's session outside the model port is marked AI-drafted too, with the reference `assistant-session` (CUR-D39).
- **FR-CUR-17**: the review workflow is draft, edit, approve by hash, pre-approve, submit, publish, retire and fork; the review packet lists
  every unit with its hash, authorship and approval, each pre-explanation text beside the statement of the claim it must not give away, the
  provenance, a warning for every form that a claim shares with a claim of another published inquiry (not a gate), and every problem that would block publication.
- **FR-CUR-18**: `AssessmentPort.assessment_questions(refs)` returns the assessment questions of every claim of the pinned inquiries, `explain`
  and `choice` (never retrieved for teaching, never part of a published inquiry), and `CurriculumPort.claim_terms(claims)` returns the concealed
  terms of the named claims, for the held-out confinement of `001` (`held_out_refs`) and `008` (`HeldOutPort`), which confine claims (CUR-D6);
  `concealed_terms(concepts)` returns those of every claim that bears on the given concepts, for `008`'s check of overlaps between its sets.
- **FR-CUR-19**: a drift check compares the provenance of every published inquiry with the essay as the knowledge-base export now holds it and
  reports what changed or went missing; it changes nothing (CUR-D38).
- **FR-CUR-20**: `ConceptLabels` gives the label of each concept, from the newest published or retired version that teaches it, and
  `inquiries_for(concepts)` names the newest published inquiry that teaches each concept, so that `001` can assemble a review (CUR-D37).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `Course` | CUR-I1 | The prerequisite graph over a course's inquiries is acyclic and the course order respects it |
| `Inquiry` | CUR-I2 | Published means complete, leak-free (no concealed term in a pre-explanation text), readable, in-house licensed and approved by a person for the exact content |
| `Inquiry` | CUR-I3 | A published version's content never changes |
| Publication, index, retrieval | CUR-P1 | Retrieval returns only approved teaching material of the pinned version, and none that states the answer before the explanation |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

The owner's own decisions are those quoted in the History entry of 2026-12-03 b (one-on-one, older learners, English, the owner's own
essays as content, no partner, no third-party teaching content, "your essays only"). The decisions marked *(proposed 2026-12-03 b)* are
this amendment's design choices inside the brief `docs/socratic-redefinition-brief.md` (itself a draft for the owner), for the owner to
confirm or change; none of them is an owner decision yet.

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| CUR-D1 | **Withdrawn 2026-12-03** (the 18-word course drawn from the former partner's curriculum; History) | The source and the young-learner word model are removed |
| CUR-D2 | Publication needs a reviewer's approval for every unit's content hash and a `Preapproved` verdict for every spoken text's hash (restated 2026-12-03 b: units, not assets; reviewers, not educators) | Spoken fallbacks are said without a live guard (TUT-P1 relies on pre-approval); approvals bound to hashes cannot be carried over to edited text (CUR-I2's CTI) |
| CUR-D3 | Versions are immutable once published; sessions pin the inquiry id, version and content hash | Resume and evaluation must see exactly what the learner saw (TUT-P2, EVL-P2) |
| CUR-D4 | Content from the knowledge base enters only as drafts through the anti-corruption layer, and only from admitted documents (restated 2026-12-03 b) | A source's change must never alter a published inquiry; the owner's choice is "your essays only" |
| CUR-D5 | Retrieval is structured by question and phase in the first release; semantic retrieval later, behind the same port; both confined to approved teaching material of the pinned version (restated 2026-12-03 b) | An inquiry's material per question is a handful of items; a vector index earns its place when material multiplies (constitution IX) |
| CUR-D6 | Assessment questions are separate (`usage = assessment`) and are never retrieved for teaching, never asked by the tutor and never part of a published inquiry; they have two formats, `explain` (answered in the learner's own words and scored by `008` against the claim's rubric elements) and `choice` (a stem and options, exactly one of which holds; the options may state the claim and its terms because the tutor never says them in a teaching session, while a stem may not state the terms of its claim); their concealed terms are supplied so that a held-out claim is never stated (restated 2026-12-03 b, shaped to what `008`'s protocol asks for) | A test must measure articulation, not memory of a question practised in a session (`008` OUT-P1); the formats are those of the pilot protocol |
| CUR-D9 | **Withdrawn 2026-12-03** (the licences and the written agreement of the former partner and of the removed AI-literacy source; History) | Only the product's own licence remains (CUR-D12); no agreement mechanism |
| CUR-D10 | **Withdrawn 2026-12-03 b** (first-language lines; History) | The product is English only: one catalogue of texts |
| CUR-D11 | **Withdrawn 2026-12-03 b** (Hangul transliterations in the leak spec and the accepted pronunciations; History) | English only; the speech matcher for young learners' pronunciations is withdrawn |
| CUR-D12 | Publication requires `admits(licence, use)` from a fixed table (`domain/licence.py`, versioned with the code): the product's own licence `in-house` admits commercial and noncommercial use; an unknown licence or use admits nothing; every unit's source and licence are part of its hashed content | The product may be paid (`008` OUT-D12) and a text under a licence the table lacks must not reach a learner |
| CUR-D13 | An inquiry carries five inquiry-level texts, `frame`, `probe` (the generic follow-up for a claim that covers part of the rubric and matches no misconception), `summarise`, `wrap_up` and `re_engage`, besides the texts of each teaching question (`acknowledge` and `redirect` beside the question, the ladder and the explanation) and of each misconception (`probe` and `challenge`): one text for every move of `001`'s envelope except the safe response, which is `005`'s script (restated 2026-12-03 b; the generic `probe` is what `001` asked for) | Any of these moves can follow a question; `frame`, `probe`, `wrap_up` and `re_engage` can be said anywhere and so say no concealed term of the inquiry at all, and `summarise` closes an inquiry whose claims are all resolved; the per-question texts are keyed by the question the way `001` keys its fallbacks |
| CUR-D14 | **Withdrawn 2026-12-03 b** (an item version is published once, `item_conflict`; History) | There are no items shared between plans; an inquiry version is the whole unit and its content hash is its identity |
| CUR-D15 | **Withdrawn 2026-12-03 b** (interest variants in retrieval; History) | The learner account of this product holds no interests unless `004` keeps them; a later amendment may bring them back |
| CUR-D20 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D21 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D22 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D23 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D24 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D25 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D26 | **Withdrawn 2026-12-03** (the group program; History) | The product is one-on-one only; the code, tests and fixtures this decision described are removed |
| CUR-D27 | The content unit is the **inquiry**: `id`, `title`, `source` (provenance), `concepts[]`, `claims[]` (each with rubric elements, concealed terms and misconceptions), `questions[]` (ordered, each with its scaffold ladder L1 to L4 and its honest explanation), `materials[]`, `prerequisites`, `fallbacks`, whether it is for minors; a course is an ordered, acyclic set of inquiries (the brief, section 5; field details *proposed 2026-12-03 b*, shaped to what `001`'s data model reads of a published inquiry) | One unit that carries what the session needs to teach by asking and what the publication checks need to prove it honest; the word item, plan and step are withdrawn with the vocabulary design |
| CUR-D28 | Concealment is computed along the inquiry. Teaching questions are numbered in order; a claim's *first position* is its first teaching question. Where a text is said fixes what it may not say. A **pre-explanation** text of question `k` (the question, L1 to L4, the redirect, scaffold material) says no term of a claim whose first position is `k` or later; a misconception's probe and challenge are pre-explanation texts of the first position of their claim. An **explanation** text of question `k` (the explanation, the acknowledgement, explanation material) says no term of a claim whose first position is later than `k`: it is the move that resolves the question and may state its own claim's terms. A **generic** text (`frame`, the generic `probe`, `wrap_up`, `re_engage`, the title) says no term of any claim; `summarise` is unrestricted. The check is lexical (`states`): a paraphrase that uses none of a claim's terms is the reviewer's judgment at approval, with each pre-explanation text shown beside the claim's statement, and, at run time, the claim guard of `001` and `005` (*proposed 2026-12-03 b*) | The concealed claims and terms are not stated before the question is resolved (TUT-I6 re-read by `001`: L4, the partial explanation, states no term either, so that a fallback that the session's own guard would refuse never exists, TUT-P3); the rule is the same computation `001` makes at run time (the terms of the claims not yet released), so a published text can never be blocked by its own session |
| CUR-D29 | The concealed term forms of the claims of an inquiry are **disjoint**: no form of one claim's concealed `TermSpec`s is stated by a concealed `TermSpec` of another claim; and every form of every term spec that satisfies a rubric element (`accepts`) must itself be concealed by a concealed `TermSpec` of the same claim (*proposed 2026-12-03 b*) | `001`'s WF3 refuses a plan whose claims share a form, so that the claim whose question is being resolved can state its own terms while every other claim's terms stay hidden (`001` TUT-I6): a published inquiry must not carry the collision; across inquiries and against the held-out claims `001` checks at assembly and leaves a colliding review out. A question or scaffold that says the term the learner must produce turns an echo into "independent articulation" (TUT-I7): the evidence would be false; both checks are cheap and deterministic |
| CUR-D30 | The knowledge-base importer is an anti-corruption layer: a read-only `KnowledgeBase` port (`documents()`, `read(document_id)`), an adapter over exported markdown files in `content/kb/`, an **admission policy** that admits only the top-level essay files (the owner's decision: "your essays only"), and a **provenance record** (file id, name, modified time, SHA-256 of the body) kept on the draft and on every version. Nothing of the knowledge base's folder structure crosses into the domain. (design *proposed 2026-12-03 b*) | The knowledge base also holds chat archives, Stack Exchange exports and pre-examined folders that the owner excluded; an allowlist on structure rather than a blocklist of folder names, and recorded exclusions, keep them out even after a careless export |
| CUR-D31 | The drafting step is a model behind the model port that proposes a draft inquiry from one admitted essay; in tests it is replayed from recordings keyed by the request hash and a missing recording is a typed failure, never a live call; every unit it proposes carries `authorship = ai-drafted` and the draft reference (route, configuration hash, request hash); it has no reviewer id and no access to the approve, submit or publish commands (an import contract keeps it away from the workflow); a person's edit sets the unit's authorship to `person`; a re-import never overwrites a draft with an approval or a person's edit (*proposed 2026-12-03 b*) | "All AI-drafted text is a draft until reviewed" (the brief); the model proposes and the domain disposes (constitution IV): the only way to publication is a person's approval of the exact hash |
| CUR-D32 | A claim bears on one or more concepts (`concepts[]`, the principal first); a concept's `concept_id` is a stable slug minted by the author or proposed by the drafting step and approved with the claims that name it, unique across the catalogue, kept when an inquiry gets a new version and shared when two inquiries teach the same concept; the label may differ by inquiry and `ConceptLabels` answers from the newest version; `002` credits a resolved question to every concept of its claim (*proposed 2026-12-03 b*) | `002` keeps progress per concept across versions and inquiries and `001` publishes the concepts of each resolved question; a claim that bears on two ideas credits both, and an author who wants them credited separately writes two claims |
| CUR-D33 | Readability limits for older learners replace the earlier limit of two sentences of twelve words: a spoken text (the question, the ladder L1 to L4, the redirect, the acknowledgement, a probe or challenge, the title and the generic texts) has at most 3 sentences of at most 25 words each; the explanation and the summary at most 6 sentences of at most 30 words each; materials are reviewed, not counted (*proposed 2026-12-03 b*; the numbers are a configuration of the publication check, CUR-Q14) | The tutor speaks to teenagers and adults by voice: short enough to follow by ear, long enough to carry an argument; the limits are parameters of `Readable`, not of the invariant |
| CUR-D34 | An inquiry says whether it is **for minors** (`for_minors`, a boolean; the default is `false`: adults only); a reviewer approves the flag with the `structure` unit; `001` never assembles an inquiry that is not `for_minors` for a minor learner (*proposed 2026-12-03 b*) | A minor (13 to 17, the brief) must not receive content nobody reviewed for minors; the conservative default needs no owner decision to be safe (CUR-Q12) |
| CUR-D35 | A retrievable asset has a **usage**: `scaffold` (a pre-explanation text: it passes the leak check of its question), `explanation` (an explanation text) or `assessment` (an assessment question: never retrieved for teaching); retrieval takes the question and the phase, `pre` or `explain`, and returns `scaffold` for `pre`, `scaffold` and `explanation` for `explain` (*proposed 2026-12-03 b*) | The risk of this product is the model seeing, and then paraphrasing, the answer too early; the retrieval layer is where the realizer's context is built, so the phase is enforced there and not only in a prompt |
| CUR-D36 | A reviewer is a person named by the owner (the owner or a delegate), held in the `ReviewerDirectory`; no agent, model or script is one; an approval records the reviewer, the unit and the hash; the bilingual capacity of the earlier directory is withdrawn (the brief, section 5) | "Approved by a person"; approving any text is the owner's (`AGENTS.md`) |
| CUR-D37 | The published language (`curriculum.contracts`) is the inquiry language of [contracts/curriculum-api.md](./contracts/curriculum-api.md): `InquiryRef`, `ClaimRef`, `ConceptRef`, `PublishedInquiry` (the teaching questions only, with claims, rubric elements, concealed terms and misconceptions), `Material`, `AssessmentQuestion` (with `AssessmentOption`), `ProgressView`, `NoInquiry` and the shared `TermSpec`; the ports `CurriculumPort` (`next_inquiry`, `inquiries`, `inquiries_for`, `concealed_terms`, `claim_terms`, `retrieve`), `AssessmentPort` and `ConceptLabels`; the module imports the standard library and the shared lexicon only, so the application maps the domain's values into it (`application/published.py`) (*proposed 2026-12-03 b*) | `001`, `002` and `008` consume it and its shape follows what `001`'s data model reads of a published inquiry; assessment questions and materials stay outside the frozen inquiry (CUR-D6, CUR-P1) |
| CUR-D38 | Source drift is reported and never applied: the check compares each published inquiry's provenance (file id, name, modified time, content hash) with the export and lists what changed, was renamed or went missing; a reviewer decides whether to start a new draft version (*proposed 2026-12-03 b*) | A published version never changes (CUR-I3); the owner edits essays, and a silent divergence between an essay and the inquiry taught from it would be unnoticed |
| CUR-D39 | A draft written in an AI assistant's session outside the model port (CUR-2026-12-03 c) is a draft like any other: its units carry `authorship = ai-drafted` and a `DraftRef` whose route is `assistant-session` and whose configuration hash and request hash are both `none`, because no model call of this product was made and none was recorded. The aggregate checks a `DraftRef`'s shape only (three non-empty strings) and does not ask that it name a recorded call **for exactly this route**: `none` is accepted for `assistant-session` and for nothing else, and that route takes no other value, so a reference to any other route (the drafting step's `curriculum.draft`) names a call and holds real hashes. The importer accepts the reference for `ai-drafted` units only (a person's unit carries none) and completes the draft's provenance from the knowledge base (`stamp`); it never approves, submits or publishes anything. Nothing in such a draft reaches a model provider through this product: whether the drafting step may send essay text to one stays CUR-Q15, open (*proposed 2026-12-03 c*; a clarification of CUR-D31, which it does not weaken: the authorship, the draft status and the approval of the exact hash by a person are the same) | The first two inquiries were drafted by the coordinating session under the owner's blanket instruction before the drafting adapter and CUR-Q15 existed; the reference must say truthfully that no recorded call stands behind them, so that a reader of the packet is not told of a model call that never happened, and every unit still needs a person's approval of its hash (CUR-I2) |

Technical decisions CUR-D7 to CUR-D8 and CUR-D16 to CUR-D19 are in [plan.md](./plan.md).

### Success criteria and measurements

- **SC-CUR-1**: the first course is published with 100 % of units approved and every spoken text pre-approved, before the release gate.
- **SC-CUR-2**: no draft, assessment question or (before the explanation) explanation material is ever retrieved for a session (property tests; a
  nightly audit of retrieval logs against the index).
- **SC-CUR-3**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `curriculum/domain` and `shared/lexicon.py`.
- **SC-CUR-4**: every AI-drafted unit that is published has a reviewer's approval of its published hash (an audit of every published version
  against the approval records: 100 %).
- **SC-CUR-5**: every published inquiry's provenance names an admitted essay (an audit against the export; the drift check reports the rest);
  no file of an excluded kind is ever read into a draft (a test over a fixture export that holds one of each excluded kind).

## 4. Open questions and pending owner decisions

- **CUR-Q1**: withdrawn 2026-12-03 with the former partner's curriculum materials; the content source is the owner's own knowledge base.
- **CUR-Q2**: withdrawn 2026-12-03 b: the pictures and their source are gone with the picture assets.
- **CUR-Q3**: who reviews (the owner, or which delegates; at least two people would let one review what the other drafted) and which of the
  owner's essays are the first inquiries · owner · blocks SC-CUR-1, FR-CUR-7 and `007-evaluation`'s first real inquiry (the build runs on synthetic
  essays) (`docs/socratic-pivot-2026-12-03.md`, question 5)
- **CUR-Q4**: the embedding provider for semantic retrieval (a later step) · owner · blocks nothing in the first release.
- **CUR-Q5**: withdrawn 2026-12-03 with the removed AI-literacy source; **CUR-Q8 to CUR-Q11** of the earlier numbering were withdrawn with the group
  program (the numbers CUR-Q8 to CUR-Q11 are not reused).
- **CUR-Q6**: whether `001`'s re-ask after a resume needs a step-specific text instead of the generic `re_engage` · `001` (TUT-Q) with the owner · blocks
  nothing in the build, which has a safe default (the generic text).
- **CUR-Q7**: answered 2026-11-29 by `002` (LRN-D12) and restated 2026-12-03 b: progress offers `progress.contracts.ProgressView.for_curriculum()`, which gives the claims the learner has evidence for, per inquiry, and the
  met concepts; this context decides which inquiries are complete (every claim of their teaching questions resolved), so that nobody has to name the completed inquiries, and `001` continues an unfinished inquiry at its first
  unresolved question (`001` TUT-Q17).
- **CUR-Q12**: the audience of the first inquiries: adults only (`for_minors` false, the default), or also minors of 13 to 17 after a reviewer has judged
  each inquiry for them · owner · blocks any minor's first session (the brief, question 1).
- **CUR-Q13**: the export procedure: who exports the owner's essays from the knowledge base into `content/kb/` (the owner, or a script that reads the
  `onto-kb` connector), how often, and whether `content/kb/` is committed (the content is proprietary and the repository must be private for as long
  as it holds essays) · owner · blocks the first real import; the build runs on synthetic essays.
- **CUR-Q14**: the readability limits for older learners (CUR-D33's numbers) and the length of materials · owner and the reviewers · blocks nothing (the
  defaults ship as a configuration).
- **CUR-Q15**: whether essay text may be sent to the model provider, for the drafting step and as retrieved material in the realizer's context, given
  that the content is proprietary and "never leaves the repository's private scope" (`docs/socratic-pivot-2026-12-03.md`, decision 7): which provider,
  under zero data retention, disclosed where · owner · blocks any live drafting call and any live realization over essay material; the tests replay
  recordings made from synthetic essays, and no live call is made until the owner answers.
- **CUR-Q16**: how a reviewer authenticates to the workflow (the platform's identity for the owner and the delegates) · owner with `009` · blocks nothing
  in the build, where the reviewer id comes from the operator's configuration and an agent never runs `approve` or `publish` on real content (`AGENTS.md`).

## 5. History (newest first)

Entries before 2026-12-03 b describe the earlier design for five-year-old Korean learners of English vocabulary, withdrawn on 2026-12-03; they are
kept as the record of what was decided, built and measured.

- **2026-12-06** · CUR-2026-12-06 · **the lexicon's legacy API deleted (T103, last step)** · `001` and `008` import `TermSpec`, `states` and `covers` only, so `LeakSpec`, `leaks`, `has_hangul`, the Hangul transliteration and the
  Hangul word class are deleted from `shared/lexicon.py`, with the legacy tests (`tests/unit/shared/test_lexicon.py`, `tests/property/curriculum/{test_lexicon_legacy,legacy_lexicon}.py`; their `normalize` examples were already in
  `test_lexicon_terms.py`). A word is a run of Latin letters, of letters of another script or of digits, and a form of a term holds Latin letters and digits only. **Not changed**: the matcher's behaviour for English text, the
  contract (`contracts/curriculum-api.md`), the invariants and their curated mutants (`TUT-I6/mu-4`, `mu-5` still apply and are killed). **Drafting route (T112, 009 T150)**: `adapters/drafter.py` declares the options of
  the route `curriculum.draft` as data (`ROUTE_MODEL`, `ROUTE_OPTIONS`: no learner data, structured, `us`), pinned by `tests/contract/curriculum/test_drafter_route.py`; the processor entry and the answer to CUR-Q15 stay the owner's.
- **2026-12-05** · CUR-2026-12-05 · **phase 8 built (T102 to T117)** · the inquiry design of 2026-12-03 b is now code: the domain (`inquiry`, `content`, `course`, `readability`,
  `leakgen`, the term specs of `shared.lexicon`), the workflow, retrieval, reader, review packet, audit, importer, knowledge-base directory adapter, authoring files,
  command line and the drafting step (`adapters/drafter.py`: route `curriculum.draft` over `SyncModelPort`, versioned prompt `draft_inquiry_v1`, closed JSON schema,
  total decoder, record and replay in the platform's recording format; the model cannot name a reviewer, approval, status, authorship, source or `for_minors`; no live call
  in CI and none before CUR-Q15). The withdrawn design (`domain/plan.py`, `domain/item.py`, its fixtures and tests) is deleted; the legacy lexicon names
  (`LeakSpec`, `leaks`, `has_hangul`) stay, ready for deletion when `001` and `008` stop importing them. Small clarifications made while building, no new decision:
  `stamp` leaves a file without `source.origin` alone and says `no_origin`; `Ladder.at` refuses a level that is not an int 1 to 4 with `ValueError`; a `DraftRef` for
  the route `assistant-session` has the hashes `none` and for any other route real ones (CUR-D39).
- **2026-12-03** · CUR-2026-12-03 c · **the first two essays were selected provisionally** · the coordinating session of the code wave, under the owner's blanket
  instruction ("finish all above E2E autonomously"), selected two of the owner's own essays (`zeno-incomplete-definition.md` and `lottery-epistemic-closure.md`) as the
  first inquiries, exported them verbatim into `content/kb/`, and had an assistant session draft one inquiry file for each in `content/inquiries/drafts/`
  (`authorship: ai-drafted`, `draft_ref` with the route `assistant-session` and the hashes `none`, CUR-D39). The importer's `stamp` command wrote the essays' name, modified time and
  content hash into the files' `source.origin`. **This settles nothing**: the selection is provisional and the owner's alone to confirm or replace (T101, CUR-Q3); naming the
  reviewers, approving any text, pre-approving, publishing and the export procedure stay the owner's (T101, T118, CUR-Q13); no unit of either inquiry is approved or published.
  **Decision CUR-D39 (proposed)**: a draft written in an assistant's session carries the reference `assistant-session` with the hashes `none`, which the aggregate accepts for that route only and the importer accepts for `ai-drafted` units only (a clarification of CUR-D31; data-model §1, contracts/knowledge-base-importer.md and contracts/curriculum-api.md follow it). The essay text was never sent to any model provider (CUR-Q15 is still open). The tests of this context are hermetic: none reads `content/`, and none assumes `content/kb/` is empty or absent (an architecture test enforces it).

- **2026-12-03** · CUR-2026-12-03 b REDEFINED for the Socratic tutor · the owner's scope change of 2026-12-03 (`docs/socratic-pivot-2026-12-03.md`,
  decisions 4 and 7: "Older learners, English"; "use my onto-kb MCP server based knowledge base as proprietary teaching content for now", with the
  owner's choice "Your essays only": the chat archives, Stack Exchange and pre-examined folders are excluded) and the redefinition brief
  `docs/socratic-redefinition-brief.md` (section 5; a draft for the owner, the design source of this amendment). **The earlier vocabulary, learner and
  Korean design is withdrawn**: the five-year-old learner, the word item and its picture, pronunciation and first-language lines, the lesson plan and its
  steps, the Hangul transliterations in the leak spec, the interest variants and the item-version rule · **changed**: the content unit is the inquiry
  (CUR-D27) with its claims, rubric elements, concealed terms, questions with scaffold ladders and honest explanations, misconceptions, materials,
  prerequisites and fallbacks; the course orders inquiries (CUR-I1); publication re-read (CUR-I2: complete, leak-free in the sense of CUR-D28 and
  CUR-D29, readable with the limits of CUR-D33, in-house licensed, approved by a person for the exact content); immutability (CUR-I3) and retrieval (CUR-P1,
  now by question and phase, CUR-D35) re-read; the knowledge-base importer as an anti-corruption layer with its port, admission policy, provenance and
  drafting step (CUR-D30, CUR-D31, FR-CUR-15, FR-CUR-16; contracts/knowledge-base-importer.md); the reviewer replaces the educator (CUR-D36); source drift
  is reported (CUR-D38); `shared.lexicon` loses the Hangul transliteration, keeps the matching core and becomes `TermSpec` and `states` (the one matcher reads the tutor's concealed terms and the learner's rubric words and triggers); the published
  language is the inquiry language (contracts/curriculum-api.md, CUR-D37), shaped to what `001`'s data model of 2026-12-03 reads of a published inquiry (claims with concepts, rubric `accepts`, concealed terms whose forms are disjoint across the claims, and misconceptions with a trigger, a probe and a
  challenge; one text per move; L1 to L4 as pre-explanation texts), with the generic `probe` among the inquiry's fallbacks that `001`'s ports ask for, and two differences that `001`'s owner confirms: `retrieve` takes a phase, `pre` by default (as `001`'s ports already have it), and `ProgressView` carries the claims resolved per inquiry (CUR-Q7); new data-model.md and quickstart.md; decisions restated in place: CUR-D2 to
  CUR-D6, CUR-D12, CUR-D13 and, in plan.md, CUR-D7, CUR-D8, CUR-D16, CUR-D17, CUR-D19; withdrawn: CUR-D10, CUR-D11, CUR-D14, CUR-D15 and (in plan.md) CUR-D18; new decisions
  CUR-D27 to CUR-D38 (proposed); FR-CUR-1 to FR-CUR-9 restated and FR-CUR-15 to FR-CUR-20 added (FR-CUR-10 to FR-CUR-14 stay withdrawn with the group
  program); questions CUR-Q2 withdrawn and CUR-Q3, CUR-Q7 restated, CUR-Q12 to CUR-Q16 new and open; SC-CUR-1 to SC-CUR-3 restated, SC-CUR-4 and SC-CUR-5
  added. Invariants CUR-I1 to CUR-I3 and CUR-P1 keep their ids and their 14 curated mutants (ids and counts unchanged; the descriptions are reworded in
  invariants.md and the patches are to be re-made with the code). **Not changed**: the identifiers `child_*` of other contexts' code are renamed to `learner_*` in a later mechanical change (done 2026-12-06, 004 T136); this context's
  code has no such identifier (a few docstrings and comments say *learner* and are rewritten with the code). **Rejected**: a separate `Concept` aggregate (a concept is an id and a label inside inquiries, CUR-D32); concept-level prerequisites (the
  brief lists prerequisites as an inquiry attribute, kept as inquiry ids and enforced by the course, CUR-I1); an educator directory with bilingual capacity;
  hosting the essays outside the repository (the brief says they stay in the private repository). **Owner-only, unchanged**: naming reviewers, approving any
  text, any export of essays, any live model call over essay text, any real learner. Status: proposed (specification only; no code or tests changed;
  `tools/check_invariants.py` passes)
- **2026-12-03** · CUR-2026-12-03 REMOVED: the group program, the former partner and the MIT-originated programme · the owner's scope change of 2026-12-03 ("require only one-on-one tutoring mode ... no more classroom multi-student setting", "Remove the partner", "remove any MIT-content"; `docs/socratic-pivot-2026-12-03.md`) · removed: group plans (`GroupPlanContent`, `group_published`, `group_seed`, the reader, the importer for `group:` files, the contract `contracts/group.py` and `contracts/facilitation-moves.md`), facilitation moves, the teacher guide and the persona lines, the `teacher` usage and the template pre-approval, the group fixtures and tests, CUR-D20 to CUR-D26, FR-CUR-10 to FR-CUR-14, scenarios 8 to 10, CUR-Q8 to CUR-Q11, curated mutants `CUR-I2/mu-7` to `mu-11` and `CUR-P1/mu-4`; CUR-I2 (S5 to S7) and CUR-P1 return to their statements before 2026-12-02; the anti-corruption layer for the former partner's lesson drafts, the layer for the MIT-originated AI-literacy materials, their fixtures and contract tests, the provider values for both, the licence and the written agreement of each (CUR-D9, CUR-D1, CUR-Q1, CUR-Q5; `Source` loses its agreement reference and the table keeps `in-house` only, CUR-D12; the curated mutant `CUR-I2/mu-5` was re-made); the invented seed fixtures keep their words and are marked `in-house` (level `pilot-1`) · kept: the lesson plan and word model, the publication workflow, retrieval, the review packet and the leak specs, until the later wave redefines the content model for Socratic inquiries · tasks of the removed work are removed
- **2026-12-02** · CUR-2026-12-02 (withdrawn 2026-12-03, see the entry above) · the group extension of this context was proposed and built with fakes on this date

- **2026-11-29** · CUR-2026-11-29 the two `ProgressView` types, one conversion · INTEGRATION 1 (the coordinating session's brief, through
  `002-learner-progress`; no decision of this context changes and no invariant is touched; the curriculum's types and code are not
  changed) · `002` imports `ItemRef` and `WordLabels` from `curriculum.contracts` (its T040, done: the stand-ins are gone) and
  answers CUR-Q7: `curriculum.contracts.ProgressView` (ids only, no learner data) stays what `next_plan` takes, and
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
