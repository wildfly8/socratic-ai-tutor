# Data model: Curriculum

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Contracts**: [curriculum-api.md](./contracts/curriculum-api.md), [knowledge-base-importer.md](./contracts/knowledge-base-importer.md) · **Last amended**: 2026-12-03 (CUR-2026-12-03 b: new file, the inquiry model)

This is the formal model that the proofs in [invariants.md](./invariants.md) are about and the shape of the records the contracts publish. It
replaces the word-item and lesson-plan model of the earlier build, which is withdrawn (spec.md, History). The code that will implement it
(plan.md, "As planned") is `src/socratic_ai_tutor/curriculum/domain/`: `inquiry.py` (§2 to §7), `course.py` (§8), with `canonical.py`, `licence.py`,
`readability.py` and `leakgen.py` kept in shape, and `src/socratic_ai_tutor/shared/lexicon.py` for `TermSpec` and `states`. Names in `code font` are
the names in code, in snake_case. The shape of the published language follows what `001-tutoring`'s data model (§1, §2) reads of a published inquiry
(a claim's concepts, rubric and concealed terms, a misconception's trigger, one fallback per move). Nothing here is built yet.

## 1. Values

| Value | Definition |
|---|---|
| `InquiryId`, `ConceptId` | Slugs `^[a-z0-9][a-z0-9._-]{0,99}$`, unique across the catalogue; a `ConceptId` is minted once and kept (CUR-D32) |
| `ClaimId`, `QuestionId`, `ElementId`, `MisconceptionId`, `MaterialId` | Slugs of the same form; a `MisconceptionId` is unique within its claim, the others within one inquiry version |
| `InquiryRef` | `(inquiry_id, version, content_hash)`: a published inquiry at a version; what a session pins (CUR-D3) and what `001` and `002` carry |
| `ClaimRef` | `(InquiryRef, claim_id)` |
| `Hash` | `sha256:` and the hex SHA-256 of canonical JSON (A2 of invariants.md): keys sorted, no insignificant space, NFC text |
| `TermSpec` | `shared.lexicon.TermSpec(forms, allow_patterns)`: `forms` is a non-empty list of words or phrases, the principal term first and then its inflections and aliases; `allow_patterns` are phrases in which a match does not count; `spelled` is the principal form spelled out letter by letter (CUR-D16). `states(text, spec)` is the pure matcher (§5) |
| `Authorship` | `ai-drafted` (proposed by the drafting step) or `person` (written or changed by a person) (CUR-D31) |
| `DraftRef` | `{route, config_hash, request_hash}` of the model call that proposed a unit: the platform's route name, the configuration hash of the reply and `platform.contracts.model.request_hash` of the request; three non-empty strings. A draft written in an AI assistant's session outside the model port is `{assistant-session, none, none}`: it names no recorded call, and `none` is accepted for that route only (CUR-D39) |
| `Usage` | Of a retrievable asset: `scaffold`, `explanation` or `assessment` (CUR-D35); of a question: `teaching` or `assessment` |
| `Format` | Of an assessment question: `explain` (answered in the learner's own words, scored against the claim's rubric) or `choice` (a stem and options, exactly one of which holds) (CUR-D6) |
| `Phase` | `pre` (before the question is resolved) or `explain` (from its resolution on) |
| `Provenance` | `{system: "onto-kb", document_id, name, modified_at (UTC), content_hash}`: the knowledge-base file id, its name, its modified time and the SHA-256 of the essay's body (CUR-D30) |
| `Source` | `{provider: "in-house", licence: "in-house", origin: Provenance}`; `provider` and `licence` are part of every unit's hash and `origin` of the `structure` unit's (CUR-D12) |

## 2. The inquiry's content

`content(Inquiry@v)` is a closed record; every text is English.

| Field | Content | Constraint |
|---|---|---|
| `inquiry_id`, `version` | identity | `version` is assigned by the aggregate, never by content |
| `title` | text, role `title` | at most 120 characters |
| `for_minors` | boolean | present; `false` (the default) means adult learners only (CUR-D34) |
| `source` | `Source` | provenance present and well formed (WF10) |
| `concepts[]` | `{concept_id, label}`, at least one | a label is plain text of at most 80 characters |
| `claims[]` | `{claim_id, concepts[], statement, rubric[], concealed[], misconceptions[]}`, at least one | `concepts` are ids of `concepts`, at least one, the first the principal (CUR-D32) |
| `rubric[]` of a claim | `{element_id, description, accepts[]}`, at least one element | `accepts` is a non-empty list of `TermSpec`s: an element is covered when the learner's words state one of them; an articulation covers the rubric when it covers every element |
| `concealed[]` of a claim | `TermSpec`s, at least one | the terms that state or carry the claim; every form of every `accepts` spec is concealed by one of them (WF3, CUR-D29) |
| `misconceptions[]` of a claim | ordered `{misconception_id, description, trigger, probe, challenge}` | `trigger` is a `TermSpec` recognising the error in the learner's words; `description` is not said; `probe` and `challenge` are texts (a question that lets the learner meet the tension, and a counter-example) |
| `questions[]` | ordered `{question_id, claim_id, usage}` with its texts | `usage` is `teaching` or `assessment`; a teaching question has the texts `text`, `l1`, `l2`, `l3`, `l4`, `explanation`, `acknowledge` and `redirect`; an assessment question has a `format` and its `text`, and, for `choice`, its `options[] {option_id, text, correct}`: at least two, exactly one correct (the pilot protocol of `008` asks for four) |
| `materials[]` | `{material_id, question_id, usage, kind, text, locator?}` | `usage` is `scaffold` or `explanation`; `kind` is `excerpt`, `example`, `analogy` or `counter_example`; `locator` is where an excerpt sits in the essay (a heading or a paragraph number) |
| `prerequisites[]` | inquiry ids | not the inquiry's own id, no repeats; acyclicity is the course's (CUR-I1) |
| `fallbacks` | the five texts `frame`, `probe`, `summarise`, `wrap_up`, `re_engage` | all present (CUR-D13) |

The moves of `001`'s envelope have one text each: `Frame` is `frame`; `Ask` is the question's `text`; `Scaffold` at level 1 to 4 is `l1` to `l4`; `Explain` is `explanation`;
`Acknowledge` is `acknowledge`; `Redirect` is `redirect`; `Probe` and `Challenge` are the `probe` and `challenge` of the misconception recognised, and a `Probe` that answers no misconception is the generic `probe`; `Summarise` is `summarise`; `WrapUp` and `ReEngage`
are `wrap_up` and `re_engage`; `SafeResponse` is `005`'s.

## 3. Well-formedness: `Complete(content)`

Checked by `Publish` and reported by the review packet; each failure is a `Problem(code, detail)` whose detail names an id and never quotes a text.

- **WF1** ids are well formed and unique within their kind; a reference (`claim_id`, `concept_id`, `question_id`) resolves (`unknown_reference`, `duplicate_id`).
- **WF2** at least one concept and one claim; every claim bears on at least one concept, all of the inquiry's; every concept is borne on by at least one claim (`missing_field`).
- **WF3** every claim has at least one rubric element, each with at least one `accepts` spec, and at least one concealed term (`no_rubric`, `no_concealed_term`); every form of every `accepts` spec is
  stated by a concealed `TermSpec` of the same claim: `states(form, s)` holds for one of them (`rubric_term_not_concealed`; CUR-D29).
- **WF4** the concealed term forms of the claims of the inquiry are pairwise **disjoint**: no form of a concealed spec of one claim is stated by a concealed spec of another (`shared_term`): the claim
  whose question is being resolved may state its own terms while every other claim's terms stay hidden (`001` TUT-I6, WF3 there). Disjointness across inquiries and against held-out claims is `001`'s check at assembly; the review packet warns of a form shared with a claim of another published inquiry.
- **WF5** at least one teaching question; every claim has at least one teaching question (`no_teaching_question`); a teaching question has its eight texts; an assessment question has a `format` and its `text`, an `explain` question
  nothing else, a `choice` question at least two options of which exactly one is correct (`missing_text`, `bad_options`).
- **WF6** every misconception has a `trigger`, a `probe` and a `challenge`.
- **WF7** every material is attached to a teaching question.
- **WF8** the five inquiry-level texts are present (`missing_fallback`).
- **WF9** `prerequisites` hold well-formed ids other than the inquiry's own, without repeats.
- **WF10** the provenance is present: `system = onto-kb`, a `document_id`, a `name`, a UTC `modified_at` and a `content_hash` of the form `sha256:` and 64 hex digits (`bad_provenance`); `provider` and
  `licence` are `in-house` (checked as `Licensed`, below).
- **WF11** `for_minors` is present (`missing_field`).
- **WF12** every text is non-empty and at most 2000 characters; a material at most 4000 (limits of the publication check, a configuration: `missing_text`, `unreadable`).

The other predicates of CUR-I2 are separate: `LeakFree` (§5, `leak`), `Readable` (`unreadable`), `Licensed` (`unlicensed`) and `Approved` (`unapproved`, `not_preapproved`).

## 4. Units: what a reviewer approves, and what each text must satisfy

A **unit** is the granularity of approval. Its id is derived from its place: `title`, `structure`, `concept.<id>`, `claim.<id>`, `misconception.<claim_id>.<id>`, `material.<id>`, `<question_id>.text`,
`<question_id>.l1` to `.l4`, `<question_id>.explanation`, `<question_id>.acknowledge`, `<question_id>.redirect`, `<question_id>.option.<option_id>`, `fallback.<name>`. The kinds are: text, claim, concept, misconception (the
description, the trigger, the probe and the challenge, as one unit), material and `structure` (the order of the questions and every link between ids, the usage of each question and material, the
prerequisites, `for_minors` and the source: the arrangement that decides what is concealed where, approved as one unit).

| Role | Said where | Class (CUR-D28) | Forbidden terms | Readability (CUR-D33) | Pre-approval by `005` |
|---|---|---|---|---|---|
| `title` | shown before the inquiry starts | generic | `F_gen` | spoken | yes |
| `frame`, `probe` (generic), `wrap_up`, `re_engage` | the start; any position | generic | `F_gen` | spoken | yes |
| `summarise` | after every teaching question is resolved | final | none | explanation | yes |
| `question` (teaching), `l1`, `l2`, `l3`, `l4`, `redirect` of question `k` | at position `k`, before it is resolved | pre-explanation | `F_pre(k)` | spoken | yes |
| `probe`, `challenge` of a misconception of claim `c` | at the question of `c`, before it is resolved | pre-explanation | `F_pre(first(c))` | spoken | yes |
| `explanation` of question `k` | at position `k`, the move that resolves it | explanation | `F_exp(k)` | explanation | yes |
| `acknowledge` of question `k` | at position `k`, the move that resolves it | explanation | `F_exp(k)` | spoken | yes |
| `question` (assessment, either format) of claim `c` | in an assessment | pre-explanation | the terms of `c` | spoken | yes |
| `option` of a choice question | in an assessment, never by the tutor in a teaching session | assessment option | none: the option that holds states the claim | spoken | yes |
| material, usage `scaffold`, of question `k` | retrieved for the realizer before the question is resolved | pre-explanation | `F_pre(k)` | none | no |
| material, usage `explanation`, of question `k` | retrieved from the question's resolution on | explanation | `F_exp(k)` | none | no |
| concept label, claim, a misconception's description and trigger | not said | none | none | none | no |

L4, the partial explanation, is a pre-explanation text: it explains in part and still states no concealed term, because the claim's terms are released only by the move that resolves the question (`001`
TUT-I6; a fallback that the session's own guard would refuse could never be spoken, TUT-P3). A material is never said as it stands: the realizer words the move and the live guard checks the words
(TUT-P1), so a material needs a reviewer's approval and no `Preapproved` verdict. Every text that can be said as it stands (every spoken role) needs both.

## 5. `states` and `forbidden`: concealment computed along the inquiry (CUR-D28)

`states(text, spec)` is true when a form of `spec` (or the principal form spelled out) occurs in `text` as whole words, with case, punctuation and Unicode compatibility forms folded, outside every
allow-pattern (contracts/curriculum-api.md). It is the one matcher for the tutor's words (concealed terms) and the learner's (a rubric's `accepts`, read by `covers(text, accepts)`, and a misconception's `trigger`); it is lexical, so a
paraphrase that uses none of a claim's terms is not seen by it (see CUR-D28 for what covers that).

Number the teaching questions `1..n` in order: `pos(q)`. For a claim `c` with a teaching question, `first(c) = min { pos(q) | q teaching, q.claim = c }` and `T(c)` is the set of its concealed
`TermSpec`s. Then

```text
F_pre(k) = ⋃ { T(c) | first(c) ≥ k }                  a pre-explanation text of position k
F_exp(k) = ⋃ { T(c) | first(c) > k }                  an explanation text of position k
F_gen    = ⋃ { T(c) | c has a teaching question }     a generic text, the title
```

A claim taught again by a later question is already released there (`first(c) < k`). `LeakFree(content)` holds when for every text unit `t` of the table in §4 with forbidden set `F`:
`¬ states(t.text, s)` for every `s ∈ F`. This is `001`'s run-time computation (`concealed(s) = terms of the claims not yet released`, plus the held-out terms, which no published text can know):
a published text is never blocked by its own session.

## 6. Hashes, approvals and pre-approvals

- The **hash of a unit** is `Hash` of its canonical record: `{kind, id, role?, usage?, language: "en", fields, source}`, where `fields` is the text, or the claim's concepts, statement, rubric and concealed
  specs, or the concept's id and label, or the misconception's fields, or the material's fields, or the structure; `source` is the inquiry's provider and licence, so a change of licence is a change of every unit; the provenance (`origin`) is part of the `structure` unit's record only, so a changed
  essay changes the structure and the units whose text changed, not every approval.
- The **content hash** of a version is `Hash` of the canonical record of the whole content (every unit, in id order). `submittedHash` and `publishedHash` are values of it (invariants.md).
- An **approval** is `(unit_id, hash, reviewer_id, at)`: a person's sign-off of one unit's hash. It never carries over to another hash. The reviewer is a member of the `ReviewerDirectory` (CUR-D36).
- A **pre-approval** is `005`'s `Preapproved` verdict for a text hash, `sha256` of the text, with its verdict reference. Both stores are append-only.
- A unit has an **authorship** and, if AI-drafted, a `DraftRef`. A person's `Edit` of a unit sets `authorship = person` for the units it changes.

## 7. The version aggregate `Inquiry` and its commands

State of one version: `status ∈ {Draft, InReview, Published, Retired}`, `content`, `submittedHash`, `publishedHash`, the approvals and pre-approvals recorded against it, and its change log. Commands
(all through `decide`, which gives events or a typed `Rejection`):

| Command | Guard | Effect |
|---|---|---|
| `CreateDraft(content)` | the inquiry's latest version is published, retired or absent (else: edit in place, or refused when in review, `draft_in_progress` when the draft holds an approval or a person's edit) | a new `Draft` version, `version := latest + 1` |
| `Edit(content)` | `Draft` | replaces the content; an approval is bound to a unit's hash, so a unit that changed has no approval until it is approved again |
| `Approve(unit, hash, reviewer)` | `Draft` or `InReview`; `reviewer` is a person of the directory; `hash` is the unit's current hash | records the approval |
| `Preapprove(text_hash, verdict)` | `Draft` or `InReview`; `verdict` is `005`'s `Preapproved` for that text hash | records the pre-approval |
| `Submit` | `Draft` | `InReview`, `submittedHash := hash(content)` |
| `Reject` | `InReview` | `Draft` |
| `Publish` | `InReview` and `Complete ∧ LeakFree ∧ Readable ∧ Licensed ∧ Approved` on the current content | `Published`, `publishedHash := hash(content)`, and in the same transaction the index rows of §9 |
| `Retire` | `Published` | `Retired`; the content is kept |
| `Fork` | `Published` or `Retired` | a new `Draft` version copying the content; its units keep their authorship and none of the approvals |

Retired versions stay resolvable for sessions that pin them (FR-CUR-4).

## 8. The course

State: `members`, an ordered list of inquiry ids (`pos(i)` is the index), and `pre ⊆ members × members`, where `(a, b) ∈ pre` means `a` is a prerequisite of `b`. Commands: `AddInquiry(i, at)`,
`RemoveInquiry(i)` (refused while an edge touches `i`), `MoveInquiry(i, at)` (every edge must stay order-consistent), `AddPrerequisite(a, b)` (both are members, `b` does not reach `a` in `pre`, `pos(a) < pos(b)`)
and `RemovePrerequisite(a, b)`. The importer of a course file adds, for each member, an `AddPrerequisite(p, member)` for every prerequisite `p` its latest published version declares that is itself a member; the
aggregate refuses what would cycle or break the order, so the file is refused with the precise reason. `next_inquiry` (contracts/curriculum-api.md) gives the first inquiry in course order that the learner has
not completed and whose prerequisites are all completed.

## 9. Retrieval index rows (CUR-P1)

One row per material and one per assessment question (a choice question's options travel with its row) of the content being published, written only by the `Publish` transaction: `IndexRow {inquiry_id, version, content_hash, question_id, usage, unit_id}`. The
index is a view of frozen, approved content: the query reads `(inquiry_id, version, content_hash, question_id)` and the usages the phase allows (`pre`: `scaffold`; `explain`: `scaffold` and `explanation`); an
`assessment` row exists so that a query that forgot the usage would show it, and no phase allows it.

## 10. Import records

`ImportRecord {document_id, name, modified_at, content_hash, admission, reason?, draft_ref?, at}`: one per document the importer considered. `admission` is `admitted` or `excluded` with a `reason` from the fixed
list of contracts/knowledge-base-importer.md; `draft_ref` names the inquiry and version a draft was made as. The record holds no essay text and no learner data.

## 11. Persistence (schema `curriculum`)

| Table | Content | Rules |
|---|---|---|
| `inquiry_versions` | `inquiry_id`, `version`, `status`, `content jsonb`, `content_hash`, `submitted_hash`, `published_hash`, `at` | unique `(inquiry_id, version)`; a trigger refuses a content update of a `Published` or `Retired` row (CUR-I3, CUR-D8); no delete |
| `approvals` | `inquiry_id`, `version`, `unit_id`, `hash`, `reviewer_id`, `at` | append-only (no update or delete grant); unique `(inquiry_id, version, unit_id, hash)` |
| `preapprovals` | `text_hash`, `verdict_ref`, `at` | append-only (A3 of invariants.md) |
| `courses`, `course_members`, `course_prerequisites` | a course, its ordered members and its edges | the course's commands keep CUR-I1; the database has a unique `(course_id, position)` |
| `retrieval_index` | the rows of §9 | written by `Publish` only; no update grant; deleted only for retired versions that no session has pinned for 30 days (CUR-P1 S2) |
| `imports` | the import records of §10 | append-only |

The application role has no write grant on any table except through these commands' repositories (A1 of invariants.md). A table of reviewers is not created until CUR-Q16 is answered: the directory is a port over
the operator's configuration.

## 12. Authoring files and the export

`content/inquiries/<id>.yaml` is the authoring format of an inquiry and of a course; its fields are those of §2, written as block mappings and lists (the YAML subset of CUR-D17). The format and an example are in
[contracts/curriculum-api.md](./contracts/curriculum-api.md); the export of the owner's essays into `content/kb/` and the import's own contract are in
[contracts/knowledge-base-importer.md](./contracts/knowledge-base-importer.md).
