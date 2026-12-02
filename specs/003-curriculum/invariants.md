# Invariants: Curriculum

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-02 (CUR-2026-12-02 b: CUR-I2 extended to group plans, CUR-P1 to the teacher usage, built with fakes, the clarifications below; CUR-2026-12-02 the extension; before: CUR-2026-11-28: clarifications from the build; no invariant weakened)

## The model

- **`Course`**: `plans` (an ordered list of plan ids; `pos(p)`), `pre ⊆ Items × Items` (`a ≺ b`: `a` is a prerequisite of
  `b`), `intro(w)` = the plan that introduces word `w` (each word is introduced by one plan of the course). Commands:
  `AddPrerequisite(a, b)` (guard: `b` does not reach `a` in `pre`, computed on the current edge set; and
  `pos(intro(a)) < pos(intro(b))`), `RemovePrerequisite`, `MovePlan(p, i)` (guard: every edge stays order-consistent),
  `AddPlan(p, i)` (same guard).
- **`LessonPlan`** (per version `v`): `status ∈ {Draft, InReview, Published, Retired}`, `content` (steps, item references at
  versions, fallback texts per step and move, assets), `submittedHash`, `publishedHash`. An *approval* is `(assetId,
  contentHash, educatorId, at)`; a *pre-approval* is `005`'s `Preapproved` verdict for a text hash. Commands: `Edit`
  (guard: `Draft`), `Submit` (`Draft → InReview`, `submittedHash := hash(content)`), `Reject` (`InReview → Draft`),
  `Publish` (`InReview → Published`, guard: `Complete ∧ Approved ∧ Licensed` evaluated on the current content, `publishedHash :=
  hash(content)`, and in the same transaction the retrieval index rows of CUR-P1), `Retire` (`Published → Retired`),
  `Fork` (a new `Draft` version copying a published one).
- `Complete(content)`: FR-CUR-2 and FR-CUR-3's leak and readability checks; the leak check uses each item's whole
  `LeakSpec`, including its Hangul transliterations and loanword forms (CUR-D11). `Approved(content)`: every text's current
  hash has an educator approval and a pre-approval, and every Korean line an approval by a bilingual educator (CUR-D10).
  `Licensed(content, use)`: every asset's `source` (provider, licence, agreement reference) is part of its hashed content,
  and `admits(licence, agreement, use)` holds for the course's use (`commercial` for every course of this product) by a
  fixed table: `ark-proprietary` admits it; `CC-BY-NC-SA-4.0` (MIT Day of AI, CUR-D9) admits it only with a recorded
  written agreement; an unknown licence admits nothing.

**Refinements of the build (CUR-2026-11-28)**, which sharpen the model without weakening any invariant:

- The aggregates are `decide(state, command) → events | Rejection` and `evolve(state, event) → state` (constitution, Domain
  Modelling Rules); the change log of the text above is the event list, and O4 is tested by replaying it.
- A plan version's `content` holds its steps, the item versions it teaches (a snapshot, so the hash covers the words), the
  asset registry and the plan's parameters; every text and picture is an `Asset`, and steps, items and fallbacks refer to them
  by id. `Approved(content)` covers every asset by its content hash, every text also by a `Preapproved` verdict for its text
  hash (SHA-256 of the text), every Korean text by a bilingual educator, and each item's **lexical data** (leak spec and
  pronunciations, CUR-D11, FR-CUR-8) by its own hash, with a bilingual educator when it holds Hangul.
- `Complete(content)` is: the structure of 001's WF1 to WF3 (one `Elicit` per new word, a `Check` after it, a concealing story
  before it, no two items with one lexeme, at most 3 new words); every reference resolves to an asset of the right kind,
  usage and language; a fallback for every move each step can produce (FR-CUR-2: `ask`, `hint1`…`hintH`, `redirect` when
  `R > 0`, `reveal`, `confirm`, `acknowledge` for a graded step; `narrate`; `ask_open` and `acknowledge`; `recap`) and, for
  the plan, `wrap_up` and `re_engage` (CUR-D13); no fallback, Korean line, story seed or hint seed says a word that is
  concealed where it is spoken (`forbidden`, below); every text readable (≤ 2 sentences of ≤ 12 words); first-language lines
  present exactly when `l1Support = hints`; an age band that fits; an assessment for every word of set A or B.
- `forbidden(j, move)`, the words a text for `move` at step `j` must not say (001 data-model §6, computed along the plan): the
  items whose `Elicit` is at a step ≥ `j` (≥ `j + 1` for the moves that resolve the question: `confirm`, `reveal` and the
  `acknowledge` after the echo), plus the step's own word of a graded step before it is resolved. `wrap_up` and `re_engage`
  say no word of the plan at all.
- Index rows (CUR-P1): one per asset attached to a step of the frozen content, **with its usage**; the query selects
  `usage = teaching` (S3). The proof text "exactly the approved teaching assets" reads as "the approved assets attached to
  steps, of which the query returns the teaching ones": an assessment picture attached to a step is indexed and never returned,
  which is what makes `CUR-P1/mu-2` observable.

**Assumptions**: **A1** the schema is written only through these commands (no other role has write grants); **A2** `hash`
is SHA-256 over a canonical serialization; **A3** the pre-approval store is append-only (`005` SAF-I1).

**Standard rehydration and upcasting (O4, O5)**: these aggregates are stored as current state with an append-only change
log; rehydration from the log by O1 and O2 gives a J-state; content upcasters re-hash and are property-tested to keep
published hashes unchanged (a published version is never upcast in place: a change is a new version).

---

### CUR-I1 · Prerequisites are acyclic and respected by the course order

- **Kind**: aggregate (`Course`)
- **Enforced by**: the guards of `AddPrerequisite`, `MovePlan`, `AddPlan`
- **P**: (a) `pre` is acyclic; (b) for every edge `a ≺ b`, `pos(intro(a)) < pos(intro(b))`.
- **CTI**: none: P is inductive, because each guard is evaluated on the current state without a cache: a new edge `a ≺ b`
  closes a cycle only if `b` already reaches `a`, which the guard refuses, and every order change is checked against every
  edge.
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: an empty course.
  - *Consecution (O2)*: `AddPrerequisite(a, b)`: a cycle in `pre ∪ {a ≺ b}` must use the new edge, so `b` would reach `a`
    in `pre`, refused (a); the order guard gives (b). `RemovePrerequisite` keeps both. `MovePlan`, `AddPlan`: guarded
    against every edge (b), `pre` unchanged (a).
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `CUR-I1/pt-init`; `CUR-I1/pt-step` (random DAGs with a consistent order; any edge or move);
    `CUR-I1/pt-trace`
  - *Mutants*: `CUR-I1/mu-1` the cycle check tests only the direct edge `b ≺ a`; `CUR-I1/mu-2` `MovePlan` without the order
    guard; `CUR-I1/mu-3` the guard computed on a closure cached before the last edge
  - *Unit*: a three-word cycle refused; a move that breaks an edge refused
  - *Integration*: course import from YAML into PostgreSQL refuses a cyclic file
  - *Golden*: n/a
  - *Formal*: n/a
- **Clarification (CUR-2026-11-28)**: (b) implies (a): every edge climbs a plan position strictly, so no cycle can exist
  while (b) holds. The cycle check is therefore not what keeps `pre` acyclic; it gives the precise reason ("cycle", not
  "order") and is the guard if positions ever stop being strict. `mu-1` and `mu-3` are consequently distinguished by the
  rejection code (a command that closes a cycle is refused in either case), which the unit and `pt-step` evidence assert
  exactly; `mu-3` is realized as reachability answers memoized by their endpoints across commands. `AddPlan` needs no order
  guard: inserting a plan keeps the relative order of the plans already there, and an edge needs both its words introduced,
  so a plan's new words have none. The state of the build is a frozen `Course` with the plans in order and the edges as a set.

### CUR-I2 · Published means complete, leak-free, readable, licensed and approved

- **Kind**: aggregate (`LessonPlan`; from CUR-2026-12-02 also `GroupPlan`, which has the same lifecycle)
- **Enforced by**: the guard of `Publish`; `Edit` only in `Draft`; approvals keyed by content hash
- **P**: `status ∈ {Published, Retired}` ⇒ `Complete(content) ∧ Approved(content) ∧ Licensed(content, commercial)`. **Group extension (CUR-2026-12-02, proposed)**: for a `GroupPlan`, `Complete(content)` also
  means: (i) `well_formed(content)` (the phase order, the budgets within the class budget, the ladder ending in the hand-back, a move for every kind a turn pattern needs; the function `011`'s `OpenClass` runs again);
  (ii) every move text is leak-free for every pair (phase, move) of the plan, and no `{word}` slot of a concealed item stands in a phase that conceals it; (iii) no text names a child except through `{nickname}` in a kind
  that allows it; (iv) the teacher guide and the persona lines are present and approved for their hash.
- **CTI**: approvals keyed by asset id instead of hash: an asset approved, then edited in `Draft`, re-submitted. The state
  in `InReview` satisfies P (nothing published); `Publish` finds an approval for the asset and publishes text no educator
  approved, violating P. *CTI of the group extension*: the leak check run on each move text alone, against the items concealed at the step the move is first used. A praise move "Great! Everyone say {word}!" is
  first used in the reveal phase 4, where it passes; the plan also lists it among the `moves` of the elicitation phase 2, where the item is still concealed, and the engine may choose it there. Every text passed
  its check, `Complete` holds as the check defines it, and the facilitator says the word before its question is resolved, violating P (ii).
- **S**: **S1** approvals and pre-approvals are keyed by content hash (A2, A3); **S2** `status ∈ {InReview, Published,
  Retired}` ⇒ `hash(content) = submittedHash` (edits only in `Draft`); **S3** `Publish` evaluates `Complete ∧ Approved ∧
  Licensed` on the current content in its own transaction; **S4** an asset's `source` and licence are part of its hashed
  content, so a licence change is an edit (and needs a new approval), and `admits` is a fixed, versioned table.
  **S5** (CUR-2026-12-02) the leak check of a group plan is over the pairs (phase, move): each phase's concealed items against every move of its script and `moves` and of every earlier phase in script order, and a
  `{word}` slot is resolved to its item in that check; **S6** the structure check `well_formed` and the nickname rule are evaluated on the current content in `Publish`'s transaction (S3), and the teacher guide and
  persona lines have approvals by hash (S1); **S7** a group plan's draft marks are part of its hashed content, and clearing one is an edit (S2, S4).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S5 ∧ S6 ∧ S7
- **Proof**:
  - *Init (O1)*: a new version is `Draft`.
  - *Consecution (O2)*: `Edit` happens only in `Draft` (S2, P vacuous). `Submit` freezes the hash. `Reject` returns to
    `Draft`. `Publish` succeeds only if `Complete ∧ Approved ∧ Licensed` holds for the current content (S3), whose hash,
    licences included (S4), is frozen (S2), with approvals by hash (S1), so after it P holds. `Retire` keeps the content. Approvals and pre-approvals are never
    removed (A3), so `Approved` stays true. *Group plan (S5 to S7)*: `Publish` evaluates (i) to (iv) on the current content (S6), the leak check over every pair (phase, move) with the `{word}` slot resolved (S5), so a
    move listed in a concealing phase is checked there whatever phase first uses it; the content, drafts marks included, is frozen at `Submit` (S2, S7), so what is published is what was checked.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `CUR-I2/pt-init`; `CUR-I2/pt-step` (plan versions in every status with random approval sets, including
    stale-hash approvals; any command); `CUR-I2/pt-trace` (edit, submit, reject, approve, publish interleavings)
  - *Mutants*: `CUR-I2/mu-1` approvals looked up by asset id; `CUR-I2/mu-2` `Edit` allowed in `InReview`; `CUR-I2/mu-3` the
    fallback leak check skipped for hint level 3; `CUR-I2/mu-4` the pre-approval check skipped; `CUR-I2/mu-5` the licence
    check skipped for imported assets (MIT Day of AI material published in a paid course without an agreement);
    `CUR-I2/mu-6` the leak check ignores the Hangul transliterations; `CUR-I2/mu-7` (CUR-2026-12-02) the group leak check runs per move text at its first phase, not per pair (phase, move); `CUR-I2/mu-8` a `{word}` slot of a concealed
    item not resolved in the check; `CUR-I2/mu-9` a plan without an approved teacher guide publishes; `CUR-I2/mu-10` `well_formed` skipped at `Publish`; `CUR-I2/mu-11` a `{nickname}` slot accepted in a `PraiseGroup` move
    (patches written and killed, T061)
  - *Unit*: (CUR-2026-12-02) a group plan whose praise move is listed in an elicitation phase and says `{word}` blocks publication; a plan with no guide blocks; a plan whose ladder does not end in the hand-back
    blocks; a `{nickname}` in a praise move blocks; one unapproved text blocks publication; a leaking hint blocks it; a 13-word sentence blocks it; a Korean hint
    containing "브레이브" blocks it; a `CC-BY-NC-SA-4.0` asset blocks it, and with an agreement reference it publishes; a
    Korean line without a bilingual educator's approval blocks it
  - *Integration*: publication against PostgreSQL with `005`'s pre-approval stub; the seed MVP course publishes
  - *Golden*: GS-LEAK-02, GS-LEAK-05, GS-TOTAL-01, GS-GRP-14
  - *Formal*: n/a
- **Clarification (CUR-2026-12-02 b)**: a group plan is a `GroupPlanContent` in the same aggregate; `Complete` is `group_completeness` (the structural `well_formed` of `domain/group_published.py` (re-exported by `contracts/group.py`) over the view of the content, the references, the slot, persona and
  nickname rules, `group_leaks`, readability of every spoken text, the guide). The pair (phase, move) is each phase's hidden items (its own concealed items and those of every later phase) against every move it may use (`moves`, a superset of its `script`),
  in both languages, with `{word}` resolved to the phase's `items`; `mu-7` is the check made once per move at the first phase whose script uses it (a move that a later phase only lists is never checked there: the CTI), `mu-8` the slot not resolved, `mu-9` a
  plan with no guide, `mu-10` `well_formed` left out of `Complete`, `mu-11` `{nickname}` accepted in a `PraiseGroup`. The evidence is `tests/property/curriculum/test_group_publication.py` (the defects of `group_builders.py` each break one thing, so the answer is known
  by construction) and `tests/unit/curriculum/test_group_plan.py`; S7 (the draft marks are hashed) is `test_the_hash_covers_the_draft_marks_so_clearing_one_is_an_edit`. The re-made patches `mu-4` and `mu-5` follow the changed lines (a guide needs no verdict).
- **Clarification (CUR-2026-11-28)**: the leak check is `arkacademy.shared.lexicon.leaks` over each item's whole `LeakSpec`.
  A text that a person approves is a different thing from the text `005` pre-approves: the approval is keyed by the asset's
  content hash (content and source), the verdict by the SHA-256 of the text, and `Publish` needs both (S1). `mu-6` is
  realized in the plan's leak check (`plan._says` drops the transliterations); the lexicon's own mutants (`TUT-I6/mu-4`,
  `mu-5`) are killed by `tests/unit/shared/test_lexicon.py` and `tests/property/curriculum/test_lexicon.py`.

### CUR-I3 · Published content never changes

- **Kind**: aggregate (`LessonPlan`)
- **Enforced by**: `Edit` only in `Draft`; no transition from `Published` or `Retired` back to `Draft`
- **P**: for every version with `status ∈ {Published, Retired}`, `hash(content) = publishedHash`.
- **CTI**: none: P is inductive, because no command changes the content of a `Published` or `Retired` version and no
  command returns one to `Draft` (`Fork` creates a new version).
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: no published version.
  - *Consecution (O2)*: `Publish` sets `publishedHash := hash(content)`; afterwards `Edit` is refused, `Retire` changes only
    the status, `Fork` writes a different version.
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard; a published version is never upcast in place.
- **Evidence**:
  - *Property*: `CUR-I3/pt-init`; `CUR-I3/pt-step` (published and retired versions; every command); `CUR-I3/pt-trace`
  - *Mutants*: `CUR-I3/mu-1` `Retire` returns to `Draft`; `CUR-I3/mu-2` `Fork` edits the source version in place
  - *Unit*: editing a published version is refused; a fork has a new version number and the same content
  - *Integration*: the database refuses an update of a published version's content (trigger) under the application role
  - *Golden*: GS-RES-06
  - *Formal*: n/a

---

### CUR-P1 · Retrieval returns only approved teaching assets of the pinned version

- **Kind**: process (publication transaction, retrieval index, retrieval adapter, `001`'s realization)
- **Enforced by**: index rows written in the `Publish` transaction from the frozen content; the query's predicate; CUR-I3
- **P**: every asset returned by `retrieve(plan_ref, step, k)` belongs to the plan version `plan_ref = (plan_id, version,
  content_hash)`, has `usage = teaching`, and is a text or picture approved for its hash in that version.
- **CTI**: an asynchronous index builder that reads a plan's latest draft. After version `v` is published and version
  `v + 1` is drafted, the state satisfies P; the builder indexes draft text under `v`, and a lesson pinned to `v` retrieves
  unapproved text, violating P.
- **S**: **S1** index rows are written only by the `Publish` transaction, from the frozen content of the version being
  published, keyed by `(plan_id, version, content_hash)`; **S2** index rows are never updated, and deleted only for retired
  versions no session has pinned for 30 days; **S3** the query's predicate includes `plan_id`, `version`, `content_hash`
  and `usage = 'teaching'`; **S4** CUR-I2 and CUR-I3.
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: an empty index.
  - *Consecution (O2)*: *publish*: the rows are exactly the approved teaching assets of the frozen content (S1, CUR-I2), in
    the same transaction as the status change (a crash commits both or neither). *Edit or fork*: writes drafts only, no
    index rows (S1). *Retrieve*: the predicate restricts results to the pinned version's teaching rows (S3), which by S1,
    S2 and CUR-I3 are its approved assets. *Purge*: removes rows only for versions nobody pins (S2).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: covered by the crash case of publication.
- **Evidence**:
  - *Property*: `CUR-P1/pt-init`; `CUR-P1/pt-step` (catalogs with published versions, drafts and assessment assets; any
    publish, edit, fork or retrieve); `CUR-P1/pt-trace` (random catalog histories; every retrieval result checked against
    the pinned version's approved teaching assets)
  - *Mutants*: `CUR-P1/mu-1` the query without the `content_hash` and `version` predicate; `CUR-P1/mu-2` the `usage`
    filter dropped; `CUR-P1/mu-3` the index built from the latest draft; `CUR-P1/mu-4` (CUR-2026-12-02) a `teacher` usage asset (the guide) returned for teaching (patch written and killed, T061)
  - *Unit*: an assessment picture of the same word is not returned; a draft variant is not returned; the teacher guide of a group plan is not returned (CUR-2026-12-02)
  - *Integration*: publication against PostgreSQL killed mid-transaction leaves neither the status nor the rows;
    retrieval after a fork returns the pinned version's assets
  - *Golden*: GS-LEAK-01
  - *Formal*: n/a
- **Clarification (CUR-2026-12-02 b)**: a group plan's index rows are the pictures an activity shows (at the phase's position) and its guide at step -1 with usage `teacher`: the guide is in the index so that the audit and `rows_of` see it, and the query's
  predicate (`usage = teaching`) is what keeps it from being returned; `mu-4` changes that predicate to "not an assessment". Evidence: `tests/property/curriculum/test_group_retrieval.py` (pt-step over published group plans with pictures, a trace of publishing,
  forking and retiring checked against the audit) and the unit cases in `test_group_workflow.py`.
- **Clarification (CUR-2026-11-28)**: the build's index rows are written by `PlanRepository.commit_publication(state, rows)`
  with `rows = index_rows(plan_id, version, content_hash, content)` of the version being published; the in-memory catalog
  makes the status and the rows one transaction (a hook between the two writes simulates the crash), and the index query's
  predicate is `plan_id, version, content_hash, step, usage = teaching` (S3). `mu-1` to `mu-3` are patches of the catalog's
  `query` and of `PlanWorkflow.publish`.
