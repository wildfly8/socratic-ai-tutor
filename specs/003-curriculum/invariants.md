# Invariants: Curriculum

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-03 (CUR-2026-12-03 b: the four invariants re-read for the inquiry model, ids and curated mutants unchanged, the mutants' descriptions reworded to be re-made with the code; before: CUR-2026-12-03: the removals of the owner's scope change)

## The model

The formal model is [data-model.md](./data-model.md); this section states the transition system the proofs are about. It is the model of the redefinition (CUR-2026-12-03 b):
it is specified, not built, and the code and the 14 patches of the curated mutants of the earlier design (word items and lesson plans) are re-made with it (plan.md, "As planned").

- **`Course`**: `members`, an ordered list of inquiry ids (`pos(i)`), and `pre ⊆ members × members` (`a ≺ b`: `a` is a prerequisite of `b`). Commands: `AddInquiry(i, at)`,
  `RemoveInquiry(i)` (guard: no edge touches `i`), `MoveInquiry(i, at)` (guard: every edge stays order-consistent), `AddPrerequisite(a, b)` (guard: `a` and `b` are members, `b` does
  not reach `a` in `pre`, computed on the current edge set, and `pos(a) < pos(b)`), `RemovePrerequisite(a, b)`.
- **`Inquiry`** (per version `v`): `status ∈ {Draft, InReview, Published, Retired}`, `content` (data-model §2), `submittedHash`, `publishedHash`. A *unit* is what a reviewer approves
  (data-model §4); an *approval* is `(unitId, hash, reviewerId, at)`; a *pre-approval* is `005`'s `Preapproved` verdict for a text hash. Commands: `CreateDraft` (the importer's and the
  author's; always a `Draft`), `Edit` (guard: `Draft`), `Approve` and `Preapprove` (guard: `Draft` or `InReview`), `Submit` (`Draft → InReview`, `submittedHash := hash(content)`),
  `Reject` (`InReview → Draft`), `Publish` (`InReview → Published`, guard: `Complete ∧ LeakFree ∧ Readable ∧ Licensed ∧ Approved` evaluated on the current content,
  `publishedHash := hash(content)`, and in the same transaction the retrieval index rows of CUR-P1), `Retire` (`Published → Retired`), `Fork` (a new `Draft` version copying a
  published or retired one, with none of its approvals).
- The predicates over `content` (data-model §3 to §6):
  - `Complete`: well-formedness WF1 to WF12: ids and references resolve; at least one concept, claim and teaching question; every claim has a rubric (every element with its `accepts`), at least
    one concealed term and a teaching question; every form that satisfies a rubric element is concealed by a term spec of its claim, and the concealed term forms of the claims are pairwise disjoint (no form of one claim's concealed
    specs is stated by a concealed spec of another claim: `001`'s WF3 relies on it, and across inquiries and against held-out claims `001` checks at assembly) (CUR-D29); a teaching question has its eight texts (the question, L1 to L4, the explanation, the acknowledgement and the redirect), an assessment question its format and, for a choice question, options of which exactly one is correct, and a misconception its trigger, probe and challenge;
    the five inquiry-level texts are present; the provenance and `for_minors` are present and well formed.
  - `LeakFree`: every text unit `t` has no match of `states(t.text, s)` for a spec `s` in its forbidden set `F_pre(k)`, `F_exp(k)` or `F_gen` (data-model §5, CUR-D28): the terms of the claims
    that are still unresolved where `t` is said.
  - `Readable`: every spoken text and explanation text meets the limits of its role (CUR-D33).
  - `Licensed(content, use)`: every unit's `source` (provider and licence) is part of its hashed content, the inquiry's provenance is part of the `structure` unit's, and `admits(licence, use)` holds for the use (`commercial` for every inquiry
    of this product) by a fixed table: `in-house` (the product's own content) admits it; an unknown licence admits nothing.
  - `Approved`: every unit has an approval for its current hash by a reviewer, and every spoken text has a `Preapproved` verdict for its text hash (`sha256` of the text).
- The aggregates are `decide(state, command) → events | Rejection` and `evolve(state, event) → state` (constitution, Domain Modelling Rules); the change log is the event list, and O4 is
  tested by replaying it. This shape, the canonical hash and the in-memory catalog with its transaction hook (a crash between the index rows and the status leaves neither) are kept from
  the build of 2026-11-28.

**Assumptions**: **A1** the schema is written only through these commands (no other role has write grants); **A2** `hash` is SHA-256 over a canonical serialization; **A3** the
pre-approval store is append-only (`005` SAF-I1); **A4** (added CUR-2026-12-03 b) an approval is recorded only by `Approve` with a reviewer id that the `ReviewerDirectory` lists as a
person (the owner or a delegate, CUR-D36), and the drafting step holds no reviewer id and has no path to `Approve`, `Submit` or `Publish`; the importer calls `CreateDraft` and `Edit`
only: checked by an integration test (an id outside the directory and the drafter's own id are refused) and by an import-linter contract (the drafting adapter may not import the workflow).

**Standard rehydration and upcasting (O4, O5)**: these aggregates are stored as current state with an append-only change log; rehydration from the log by O1 and O2 gives a J-state; content
upcasters re-hash and are property-tested to keep published hashes unchanged (a published version is never upcast in place: a change is a new version). No upcaster maps the earlier
word-and-plan content to inquiries: that content was invented seed fixtures, no real content exists, and the new aggregates start empty.

---

### CUR-I1 · Prerequisites are acyclic and respected by the course order

- **Kind**: aggregate (`Course`)
- **Enforced by**: the guards of `AddPrerequisite`, `MoveInquiry`, `AddInquiry`, `RemoveInquiry`
- **P**: (a) `pre` is acyclic; (b) for every edge `a ≺ b`, both are members of the course and `pos(a) < pos(b)`.
- **CTI**: none: P is inductive, because each guard is evaluated on the current state without a cache: a new edge `a ≺ b` closes a cycle only if `b` already reaches `a`, which the guard refuses, and every order change and every removal is checked against every edge.
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: an empty course.
  - *Consecution (O2)*: `AddPrerequisite(a, b)`: a cycle in `pre ∪ {a ≺ b}` must use the new edge, so `b` would reach `a` in `pre`, refused (a); the membership and order guard give (b). `RemovePrerequisite` keeps both.
    `MoveInquiry`: guarded against every edge (b), `pre` unchanged (a). `AddInquiry`: inserting an inquiry keeps the relative order of the members already there and adds no edge. `RemoveInquiry`: refused while an edge touches the inquiry, so no edge names a non-member.
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `CUR-I1/pt-init`; `CUR-I1/pt-step` (random DAGs over a course's inquiries with a consistent order; any edge, move, insertion or removal); `CUR-I1/pt-trace`
  - *Mutants*: `CUR-I1/mu-1` the cycle check tests only the direct edge `b ≺ a` (to be re-made with the code (2026-12-03)); `CUR-I1/mu-2` `MoveInquiry` without the order guard (to be re-made with the code (2026-12-03)); `CUR-I1/mu-3` the guard computed on a closure cached before the last edge (to be re-made with the code (2026-12-03))
  - *Unit*: a three-inquiry cycle refused; a move that breaks an edge refused; a removal that would leave an edge naming a non-member refused; a prerequisite on an inquiry that is not a member refused
  - *Integration*: course import from YAML into PostgreSQL refuses a cyclic file and a file that lists an inquiry before one of its declared prerequisites, with the precise reason
  - *Golden*: n/a
  - *Formal*: n/a
- **Clarification (CUR-2026-11-28, kept)**: (b) implies (a): every edge climbs a position strictly, so no cycle can exist while (b) holds. The cycle check is therefore not what keeps `pre` acyclic; it gives the precise reason ("cycle", not
  "order") and is the guard if positions ever stop being strict. `mu-1` and `mu-3` are consequently distinguished by the rejection code (a command that closes a cycle is refused in either case), which the unit and `pt-step` evidence assert
  exactly; `mu-3` is realized as reachability answers memoized by their endpoints across commands. `AddInquiry` needs no order guard: inserting an inquiry keeps the relative order of the members already there, and an edge needs both its ends to be members, so a new member has none.
- **Re-read (CUR-2026-12-03 b)**: the earlier statement was over the words of a course (`intro(w)`, the plan that introduces a word) and the order of its plans; it is now over the inquiries of a course directly, because the brief makes the course "an ordered, acyclic set of inquiries"
  and prerequisites an attribute of the inquiry (declared as inquiry ids, enforced here). The meaning is unchanged, the proof is the same with the inquiry as the node, and nothing is weakened.

### CUR-I2 · Published means complete, leak-free, readable, in-house licensed and approved by a person

- **Kind**: aggregate (`Inquiry`)
- **Enforced by**: the guard of `Publish`; `Edit` only in `Draft`; approvals and pre-approvals keyed by content hash; approvals only through `Approve` by a person of the directory (A4)
- **P**: `status ∈ {Published, Retired}` ⇒ `Complete(content) ∧ LeakFree(content) ∧ Readable(content) ∧ Licensed(content, commercial) ∧ Approved(content)`: every concealed term is absent from every pre-explanation text where it is still concealed, and every unit, whoever or whatever drafted it, has a reviewer's approval for the exact content.
- **CTI**: approvals keyed by unit id instead of hash: a unit approved, then edited in `Draft`, re-submitted. The state in `InReview` satisfies P (nothing published); `Publish` finds an approval for the unit and publishes text no reviewer approved, violating P. (The same state arises when an AI-drafted text is re-drafted after its review.)
- **S**: **S1** approvals and pre-approvals are keyed by content hash (A2, A3); **S2** `status ∈ {InReview, Published, Retired}` ⇒ `hash(content) = submittedHash` (edits only in `Draft`); **S3** `Publish` evaluates `Complete ∧ LeakFree ∧ Readable ∧ Licensed ∧ Approved` on the current content in its own transaction; **S4** a unit's `source` (provider and licence) is part of its hashed content and the inquiry's provenance is part of the `structure` unit's, so a licence change is an edit of every unit and a provenance change an edit of the structure (each needs a new approval), and `admits` is a fixed, versioned table.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: a new version is `Draft`, and P is vacuous for it.
  - *Consecution (O2)*: `CreateDraft` and `Edit` happen only in `Draft` (S2, P vacuous): the importer and the drafting step can produce nothing else. `Approve` and `Preapprove` are refused in `Published` and `Retired` and key what they record by hash (S1). `Submit` freezes the hash. `Reject` returns to `Draft`.
    `Publish` succeeds only if the five predicates hold for the current content (S3), whose hash, sources and licences included (S4), is frozen (S2), with approvals by hash (S1), so after it P holds; the claims, the concealed terms and the `structure` unit that `LeakFree` computes `forbidden` from are units like the texts, approved by hash, so the check ran on approved inputs. `Retire` keeps the content. `Fork` creates a new `Draft` version with none of the approvals. Approvals and pre-approvals are never removed (A3), so `Approved` stays true.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `CUR-I2/pt-init`; `CUR-I2/pt-step` (inquiry versions in every status with random approval sets, including stale-hash approvals, units of both authorships, rubric terms that no concealed term covers, claims whose concealed forms overlap, and texts that say a term at every position and in every role; any command); `CUR-I2/pt-trace` (edit, submit, reject, approve, publish interleavings)
  - *Mutants*: `CUR-I2/mu-1` approvals looked up by unit id (to be re-made with the code (2026-12-03)); `CUR-I2/mu-2` `Edit` allowed in `InReview` (to be re-made with the code (2026-12-03)); `CUR-I2/mu-3` the leak check skipped for the L3 scaffold text, the example or analogy (as first written, hint level 3; to be re-made with the code (2026-12-03)); `CUR-I2/mu-4` the pre-approval check skipped (to be re-made with the code (2026-12-03)); `CUR-I2/mu-5` the licence check skipped for all but the first unit's source, so a unit under a licence the table lacks is published (to be re-made with the code (2026-12-03)); `CUR-I2/mu-6` the leak check ignores the aliases and inflections of a concealed term and matches its principal form only, so "begging the question" passes while "beg the question" is concealed (as first written, the leak check ignoring the Hangul transliterations; to be re-made with the code (2026-12-03))
  - *Unit*: one unapproved unit blocks publication; an AI-drafted text that no person approved blocks it; a scaffold at level 2, or the partial explanation at level 4, that says a concealed term blocks it while the explanation and the acknowledgement of the same question may say it; an explanation that says a term of a later question blocks it; a title that says a term blocks it; a rubric term that no concealed term covers blocks it; a form shared by the concealed terms of two claims blocks it; a choice question with no correct option, or two, blocks it; a spoken text of 4 sentences blocks it; a unit under a licence the table lacks blocks it and an own-content one publishes; a unit edited after its approval blocks it until it is approved again
  - *Integration*: publication against PostgreSQL with `005`'s pre-approval stub; the synthetic course publishes; the importer's draft cannot be published without a reviewer's approvals; an approval by an id outside the directory and by the drafter's own id is refused (A4); the drafting adapter has no import path to the workflow
  - *Golden*: GS-LEAK-02, GS-TOTAL-01
  - *Formal*: n/a
- **Clarification (CUR-2026-11-28, kept in substance)**: the leak check is `socratic_ai_tutor.shared.lexicon.states` over each concealed `TermSpec` of the forbidden set. A text that a person approves is a different thing from the text `005` pre-approves: the approval is keyed by the unit's content hash (content and
  source), the verdict by the SHA-256 of the text, and `Publish` needs both for a spoken text (S1); a material needs the approval only, because it is never said as it stands (data-model §4). The lexicon's own mutants (`TUT-I6/mu-4`, `mu-5`) are killed by `tests/unit/shared/test_lexicon.py` and `tests/property/curriculum/test_lexicon.py`.
- **Re-read (CUR-2026-12-03 b)**: the earlier statement was "complete, leak-free (Hangul transliterations included), readable, licensed for commercial use, approved" for a lesson plan of word items. Restated for the inquiry: **leak-free** now means no concealed term in a pre-explanation text where it is still concealed, computed along the inquiry (CUR-D28), and
  the terms that satisfy a rubric element are themselves concealed and the concealed forms of the claims are disjoint (CUR-D29, completeness rules: an echo cannot satisfy a rubric, and a claim's own explanation cannot state another claim's term); **readable** has the limits of CUR-D33 (the earlier limit of two sentences of twelve words was for young children and is a parameter of the predicate, not of the invariant); **licensed** is `in-house` only; **approved** is by a person (CUR-D36), of every unit including the
  claims and the `structure` unit, and no unit, AI-drafted or not, is published without it (CUR-D31). The check is lexical, as `001`'s run-time guard is: a paraphrase of a claim that uses none of its terms is the reviewer's judgment (the packet shows each pre-explanation text beside the claim's statement) and the claim guard's at run time (CUR-D28), and L4, the partial explanation, is a pre-explanation text. Withdrawn with the vocabulary design: the bilingual educator's approval of first-language lines and the approval of an item's pronunciations. Strengthened: the rubric, shared-term and approval conjuncts; nothing is weakened.

### CUR-I3 · Published content never changes

- **Kind**: aggregate (`Inquiry`)
- **Enforced by**: `Edit` only in `Draft`; no transition from `Published` or `Retired` back to `Draft`
- **P**: for every version with `status ∈ {Published, Retired}`, `hash(content) = publishedHash`.
- **CTI**: none: P is inductive, because no command changes the content of a `Published` or `Retired` version and no command returns one to `Draft` (`Fork` creates a new version, and the importer, even for a changed essay, creates a new draft version).
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: no published version.
  - *Consecution (O2)*: `Publish` sets `publishedHash := hash(content)`; afterwards `Edit` is refused, `Approve` and `Preapprove` are refused (they record beside the content and never change it), `Retire` changes only the status, `Fork` and `CreateDraft` write a different version.
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard; a published version is never upcast in place.
- **Evidence**:
  - *Property*: `CUR-I3/pt-init`; `CUR-I3/pt-step` (published and retired versions; every command); `CUR-I3/pt-trace`
  - *Mutants*: `CUR-I3/mu-1` `Retire` returns to `Draft` (to be re-made with the code (2026-12-03)); `CUR-I3/mu-2` `Fork` edits the source version in place (to be re-made with the code (2026-12-03))
  - *Unit*: editing a published version is refused; a fork has a new version number, the same content and none of the approvals; a re-import after the essay changed makes a new draft version and leaves the published one byte for byte
  - *Integration*: the database refuses an update of a published version's content (trigger) under the application role
  - *Golden*: GS-RES-06
  - *Formal*: n/a
- **Re-read (CUR-2026-12-03 b)**: unchanged in meaning; the aggregate is the `Inquiry` and a published inquiry's essay may change in the knowledge base without touching it (the drift check reports, CUR-D38).

---

### CUR-P1 · Retrieval returns only approved teaching material of the pinned version, and none that states the answer before the explanation

- **Kind**: process (publication transaction, retrieval index, retrieval adapter, `001`'s realization)
- **Enforced by**: index rows written in the `Publish` transaction from the frozen content; the query's predicate; CUR-I2 and CUR-I3
- **P**: every material returned by `retrieve(ref, question, k, phase)` with `ref = (inquiry_id, version, content_hash)`, the session's pin: (a) belongs to that inquiry version and is attached to `question`; (b) has `usage = scaffold`, or `usage = explanation` only when `phase = explain`, and never `usage = assessment`; (c) is approved for its hash in that version; and (d) for `phase = pre` says no term that is still concealed at `question` (by CUR-I2, `LeakFree`).
- **CTI**: an asynchronous index builder that reads an inquiry's latest draft. After version `v` is published and version `v + 1` is drafted, the state satisfies P; the builder indexes draft material under `v`, and a session pinned to `v` retrieves unapproved material, violating P.
- **S**: **S1** index rows are written only by the `Publish` transaction, from the frozen content of the version being published, keyed by `(inquiry_id, version, content_hash)`; **S2** index rows are never updated, and deleted only for retired versions no session has pinned for 30 days; **S3** the query's predicate includes `inquiry_id`, `version`, `content_hash`, `question_id` and `usage` in the set the phase allows (`pre`: `scaffold`; `explain`: `scaffold` and `explanation`); **S4** CUR-I2 and CUR-I3.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: an empty index.
  - *Consecution (O2)*: *publish*: the rows are exactly the approved materials and assessment questions of the frozen content (S1, CUR-I2), in the same transaction as the status change (a crash commits both or neither). *Edit or fork*: writes drafts only, no index rows (S1). *Retrieve*: the predicate restricts results to the pinned version's rows for the question and to the usages of the phase (S3), which by S1, S2 and CUR-I3 are its approved materials (a, b, c); (d) is CUR-I2's leak check of `scaffold` material against `F_pre(k)`. *Purge*: removes rows only for versions nobody pins (S2).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash case of publication.
- **Evidence**:
  - *Property*: `CUR-P1/pt-init`; `CUR-P1/pt-step` (catalogs with published versions, drafts and assessment questions; any publish, edit, fork or retrieve in either phase); `CUR-P1/pt-trace` (random catalog histories; every retrieval result checked against the pinned version's approved materials and the phase)
  - *Mutants*: `CUR-P1/mu-1` the query without the `content_hash` and `version` predicate (to be re-made with the code (2026-12-03)); `CUR-P1/mu-2` the `usage` filter dropped, so an assessment question, or an explanation material before the explanation, is served (to be re-made with the code (2026-12-03)); `CUR-P1/mu-3` the index built from the latest draft (to be re-made with the code (2026-12-03))
  - *Unit*: an assessment question of the same concept is not returned; an explanation excerpt is not returned for the phase `pre` and is for `explain`; a draft material is not returned; a scaffold material is returned for both phases; nothing is returned for a pin that names no published version
  - *Integration*: publication against PostgreSQL killed mid-transaction leaves neither the status nor the rows; retrieval after a fork returns the pinned version's material
  - *Golden*: GS-LEAK-01
  - *Formal*: n/a
- **Clarification (CUR-2026-11-28, kept in substance)**: the build's index rows are written by `InquiryRepository.commit_publication(state, rows)` with `rows = index_rows(inquiry_id, version, content_hash, content)` of the version being published; the in-memory catalog makes the status and the rows one transaction (a hook between the two writes simulates the crash), and the index query's
  predicate is `inquiry_id, version, content_hash, question_id, usage ∈ allowed(phase)` (S3). `mu-1` to `mu-3` are patches of the catalog's `query` and of `InquiryWorkflow.publish`.
- **Re-read (CUR-2026-12-03 b)**: the earlier statement was "retrieval confined to approved teaching assets of the pinned version" with `usage = teaching` against `assessment`, for the assets attached to a step. Restated for the inquiry: the retrievable assets are materials attached to a question, their usage has three values and the query takes a phase (CUR-D35), so that retrieval, where the realizer's context is built, cannot hand the model the explanation while the learner is still
  being asked (conjuncts (b) and (d) are new; (a) and (c) are the earlier statement). The interest filter is withdrawn (CUR-D15). Strengthened; nothing is weakened.
