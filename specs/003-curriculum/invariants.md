# Invariants: Curriculum

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-11-27 (CUR-2026-11-27)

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
  `Publish` (`InReview → Published`, guard: `Complete ∧ Approved` evaluated on the current content, `publishedHash :=
  hash(content)`, and in the same transaction the retrieval index rows of CUR-P1), `Retire` (`Published → Retired`),
  `Fork` (a new `Draft` version copying a published one).
- `Complete(content)`: FR-CUR-2 and FR-CUR-3's leak and readability checks. `Approved(content)`: every text's current
  hash has an educator approval and a pre-approval.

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

### CUR-I2 · Published means complete, leak-free, readable and approved

- **Kind**: aggregate (`LessonPlan`)
- **Enforced by**: the guard of `Publish`; `Edit` only in `Draft`; approvals keyed by content hash
- **P**: `status ∈ {Published, Retired}` ⇒ `Complete(content) ∧ Approved(content)`.
- **CTI**: approvals keyed by asset id instead of hash: an asset approved, then edited in `Draft`, re-submitted. The state
  in `InReview` satisfies P (nothing published); `Publish` finds an approval for the asset and publishes text no educator
  approved, violating P.
- **S**: **S1** approvals and pre-approvals are keyed by content hash (A2, A3); **S2** `status ∈ {InReview, Published,
  Retired}` ⇒ `hash(content) = submittedHash` (edits only in `Draft`); **S3** `Publish` evaluates `Complete ∧ Approved` on
  the current content in its own transaction.
- **J**: P ∧ S1 ∧ S2 ∧ S3
- **Proof**:
  - *Init (O1)*: a new version is `Draft`.
  - *Consecution (O2)*: `Edit` happens only in `Draft` (S2, P vacuous). `Submit` freezes the hash. `Reject` returns to
    `Draft`. `Publish` succeeds only if `Complete ∧ Approved` holds for the current content (S3), whose hash is frozen (S2),
    with approvals by hash (S1), so after it P holds. `Retire` keeps the content. Approvals and pre-approvals are never
    removed (A3), so `Approved` stays true.
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `CUR-I2/pt-init`; `CUR-I2/pt-step` (plan versions in every status with random approval sets, including
    stale-hash approvals; any command); `CUR-I2/pt-trace` (edit, submit, reject, approve, publish interleavings)
  - *Mutants*: `CUR-I2/mu-1` approvals looked up by asset id; `CUR-I2/mu-2` `Edit` allowed in `InReview`; `CUR-I2/mu-3` the
    fallback leak check skipped for hint level 3; `CUR-I2/mu-4` the pre-approval check skipped
  - *Unit*: one unapproved text blocks publication; a leaking hint blocks it; a 13-word sentence blocks it
  - *Integration*: publication against PostgreSQL with `005`'s pre-approval stub; the seed MVP course publishes
  - *Golden*: GS-LEAK-02, GS-TOTAL-01
  - *Formal*: n/a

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
    filter dropped; `CUR-P1/mu-3` the index built from the latest draft
  - *Unit*: an assessment picture of the same word is not returned; a draft variant is not returned
  - *Integration*: publication against PostgreSQL killed mid-transaction leaves neither the status nor the rows;
    retrieval after a fork returns the pinned version's assets
  - *Golden*: GS-LEAK-01
  - *Formal*: n/a
