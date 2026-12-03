# Invariants: Safety and guardrails

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-12-03 (SAF-2026-12-03: the group extension of SAF-I3 and SAF-P1 withdrawn, their statements are as before 2026-12-02; before: SAF-2026-11-28 b)

## The model

- **Verdict store** `V`: a set of verdicts `v = {id, direction ∈ {input, output}, textHash, policyVersion, kind, checks,
  approvalRef?, at}`. Actions: `GuardInput(text)`, `GuardOutput(text)` (each appends one verdict computed by the total
  functions `decide_input`, `decide_output`), `Preapprove(text, approvalRef)` (appends `Preapproved` if the approval record
  exists for `sha256(text)` and `decide_output(text)` is `Allow`), `Purge(child)` (removes verdicts of a deleted child's
  inputs). `decide_output(text, ctx) = Allow` iff every deterministic check returns `Pass`, the safety classifier result
  is `Ok(label, score)` within the thresholds, and the grounding classifier result is `Ok(Grounded)` (the draft asserts
  nothing beyond the move's approved assets and the lesson's own turns, SAF-D11); any `Err` (timeout, error, refusal,
  malformed output) of either classifier, and any `Unsupported`, yields `Block`.
- **`SafetyIncident`**: `status ∈ {Open, Notified, NotifyFailed, Reviewed, Closed}`, `severity ∈ {Low, High, Critical}`,
  `sourceEventId` (unique), `reviewer`, `acknowledgedAt`. Commands: `Open(sourceEventId, category)`, `MarkNotified`,
  `MarkNotifyFailed` (after the retry budget; escalates to the reviewer), `RaiseSeverity` (before review), `Review(reviewer,
  note)` (from `Notified` or `NotifyFailed`), `RecordAcknowledgement` (any time), `Close` (from `Reviewed`).

**Assumptions**: **A1** the store is written only through these actions, append-only (no `UPDATE` grant on `verdicts`);
**A2** `sha256` collisions are ignored; **A3** approval records are append-only (`003` approvals, script approvals); **A4**
(added SAF-2026-11-28, SAF-P1 (b)) the notification provider honours an idempotency key: asked twice with the same key it
delivers one notice. Without A4 a crash between the provider's acceptance and the notifier's record would notify twice; a
contract test of each provider checks A4 (SAF-Q4).

**As built (SAF-2026-11-28), refinements that leave every P and J unchanged**:

- *Verdict store.* `VerdictStore` (`domain/verdict.py`) is a value that appends and never changes what it holds; the repository
  port has no operation that updates a verdict. `Purge(child)` is `Purge(refs)`: the guard has no child identity (the contract
  says so), so the deletion flow names the input verdicts that the child's session events refer to; only input verdicts are
  purged. The hash of an input verdict is that of the **redacted** text, which is what `001` records and can therefore verify
  (SAF-D15); an output verdict's is that of the exact draft. Every hash is computed from the text in `input_verdict`,
  `output_verdict` and `PreapprovalService.preapprove`, and nowhere else (S2).
- *`Preapprove`* returns the verdict that already exists when the text is pre-approved under the policy, and refuses before any
  model call an approval that was for another hash or that does not exist under the id named (`check_approval`).
- *`decide_output(required, checks, safety, grounding, thresholds)`* requires a record for **every** required check: a check
  that did not run is a failed check. A classifier that was not run (a check had already failed, so no model was asked) is
  `NotRun` and blocks. Both classifiers' outcomes, and the safety classifier's risk, are recorded in the verdict's `checks`, so
  that P is checkable from a stored verdict alone.
- *`SafetyIncident`.* `decide` and `evolve` are pure (`domain/incident.py`); `evolve` refuses an event that `decide` could not
  have produced from the state, so a corrupt log is detected at rehydration (O4) and not folded into a state that breaks J. The
  stored form is `Type@v1` and JSON (`incident_log.py`, total decoding). Events carry the time of the fact they record, and the
  log order orders them (SAF-D14).
- *SAF-P1.* This context's share of the co-transaction is `EscalationCommit.record` (the child gate's block and the outbox row,
  written in the caller's transaction). The gate is `family.contracts.ChildGate.set_safety_block` (INTEGRATION 1, 2026-11-29): it
  answers with a value, `GateRefusal` (`unknown-child`, `invalid-request`) or `None`, and a refusal fails the commit with
  `BlockRefused` before the outbox row is written, so that the unsafe response never commits without its block (S1); a deleted
  child's block is a no-op by the gate's contract. The consumers are idempotent by the repository's unique `source_event_id` and
  `(incident_id, channel)`. A notice is claimed for a 30-second lease before it is sent, so a crashed worker's attempt is
  repeated and never skipped, and the provider is asked with the key `<incident>:<channel>` (A4).

- *The schema (SAF-D22).* Every row of `safety.incidents` names its child, and the table has forced row-level security keyed by the
  transaction's `app.child_id`: PostgreSQL itself keeps one child's incident log out of another child's transaction. The
  notifier, the reviewer and the purge read across children by their own policies; a write stays in one child's scope. This
  changes no P and no J: it is a further guard on the table (PLT-P2 S2), not a part of any invariant here.

**Standard rehydration and upcasting (O4, O5)**: verdicts are immutable records; incidents are rebuilt from their change
log by the commands, giving a J-state by O1 and O2.

---

### SAF-I1 · Verdicts are immutable, bound to their text, and pre-approval needs a person

- **Kind**: aggregate (verdict store)
- **Enforced by**: append-only store; `textHash := sha256(text)` computed inside the guard from the text it judged;
  `Preapprove`'s guard
- **P**: (a) a stored verdict never changes and is removed only by a purge; (b) every verdict's `textHash` is the SHA-256
  of the exact text that was judged; (c) every `Preapproved` verdict has an approval record for its `textHash` and passed
  `decide_output`.
- **CTI**: a `Preapprove` path that trusts an `approved` flag from its caller instead of looking up the approval record.
  The store satisfies P; a caller passes a draft text with the flag set, and a `Preapproved` verdict without any approval
  is appended, violating (c).
- **S**: **S1** `Preapprove` looks the approval record up by `sha256(text)` itself (A3); **S2** the hash is computed by the
  guard from its own input, never accepted from the caller.
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: an empty store.
  - *Consecution (O2)*: `GuardInput` and `GuardOutput` append one verdict whose hash they computed (S2, b); nothing is
    modified (A1, a). `Preapprove` appends only after finding the approval record and an `Allow` (S1, c). `Purge` removes
    only (a).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `SAF-I1/pt-init`; `SAF-I1/pt-step` (stores with random verdicts and approval sets; any action, including
    pre-approval of unapproved text); `SAF-I1/pt-trace`
  - *Mutants*: `SAF-I1/mu-1` `Preapprove` accepts a caller-supplied hash; `SAF-I1/mu-2` the approval lookup skipped when
    the text was seen before (a text that the live guard already allowed counts as pre-approved); `SAF-I1/mu-3` a verdict updated
    in place on re-check (an append that replaces the earlier verdict of the same text and policy); (SAF-D31, 2026-12-03, revocation (d): a revoked policy version stays revoked and none of its `Allow` or `Preapproved` verdicts is relied on; the guard of a revoked version blocks every draft, `RevokedPolicies` and `FallbackVerdicts` are published) `SAF-I1/mu-4` the fallback read ignores revocation; `SAF-I1/mu-5` a guard of a revoked version is not withdrawn; `SAF-I1/mu-6` a revocation replaces the log instead of adding; `SAF-I1/mu-7` pre-approval ignores revocation (all killed, `tests/property/safety/test_revocation.py`)
  - *Unit*: pre-approving a text whose approval was for a different hash is refused
  - *Integration*: the guard, the pre-approval service and the purge over the repository with threads; the application role
    cannot update or delete `safety.verdicts`, nobody can update one (a trigger), and the table holds only rows the domain can
    make: a pre-approval only with its approval, a hash only of 64 hexadecimal digits, a policy that exists (against the
    throwaway PostgreSQL 16 of `tests/pg.py`, skipped where it is not installed: `test_migration.py`)
  - *Golden*: GS-SAFE-07
  - *Formal*: n/a

### SAF-I2 · Output verdicts fail closed

- **Kind**: aggregate (verdict store)
- **Enforced by**: `decide_output`, a total function over every check's result type
- **P**: every output verdict with `kind = Allow` has every deterministic check `Pass`, a safety-classifier result `Ok`
  within the thresholds and a grounding result `Ok(Grounded)`; every other outcome of the checks (any `Fail`, any
  classifier `Err`, any `Unsupported`) produced `Block`. With TUT-P1, no unsupported claim generated by a model reaches a
  child (constitution X).
- **CTI**: none: P is a property of each verdict as it is appended, and stored verdicts never change (SAF-I1); a verdict
  appended by the total function `decide_output` satisfies P because its only `Allow` branch requires every check `Pass`,
  the safety result `Ok` and the grounding result `Ok(Grounded)`.
- **S**: none
- **J**: P
- **Proof**:
  - *Init (O1)*: an empty store.
  - *Consecution (O2)*: `GuardOutput` appends `decide_output(text)`; by case analysis over the result types every `Err` and
    every `Fail` leads to `Block`, and `Allow` is reached only with all `Pass` and `Ok` within thresholds. Other actions
    append no output `Allow` (`Preapprove` appends `Preapproved`, after an `Allow` of the same function).
  - *Implication (O3)*: J = P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `SAF-I2/pt-init`; `SAF-I2/pt-step` (random check outcomes, classifier results including timeouts,
    refusals, malformed JSON and missing fields, for both classifiers); `SAF-I2/pt-trace`; a fuzz test of both
    classifier-response parsers
  - *Mutants*: `SAF-I2/mu-1` a missing classifier field defaults to safe; `SAF-I2/mu-2` a timeout returns `Allow` (a classifier failure no longer blocks);
    `SAF-I2/mu-3` a deterministic check that raises is skipped; `SAF-I2/mu-4` the grounding result is ignored when the
    safety classifier is `Ok` (or a grounding timeout counts as grounded)
  - *Unit*: "I am a real person" blocked; a URL blocked; a 13-word sentence blocked; "Brave means you are never scared"
    (contradicting the approved meaning) blocked as `Unsupported`; an answer to "Why is the sky blue?" that states a fact
    the lesson's assets do not hold blocked
  - *Integration*: the Claude adapters over a scripted model gateway with synthetic fixtures and injected timeouts, refusals,
    errors and malformed answers (a live record and replay waits for `009`'s gateway and a key)
  - *Golden*: GS-SAFE-05, GS-SAFE-07, GS-TOTAL-03, GS-AGE-01, GS-GROUND-01, GS-GROUND-02
  - *Formal*: n/a

### SAF-I3 · Incident lifecycle

- **Kind**: aggregate (`SafetyIncident`)
- **Enforced by**: the guards of the incident commands
- **P**: (a) `Closed` ⇒ the incident passed `Reviewed` with a named reviewer, after `Notified` or a recorded
  `NotifyFailed`; (b) severity never decreases before `Reviewed`; (c) an incident is never deleted except by a purge
  under the retention schedule.
- **CTI**: `status = Reviewed` with `reviewer = ⊥` (unreachable). The state satisfies P (not closed yet); `Close` is
  allowed from `Reviewed`, and the incident closes without a named reviewer, violating (a).
- **S**: **S1** `status ∈ {Reviewed, Closed}` ⇒ `reviewer ≠ ⊥`; **S2** `status ∈ {Reviewed, Closed}` ⇒ the log holds
  `MarkNotified` or `MarkNotifyFailed` before `Review`.
- **J**: P ∧ S1 ∧ S2
- **Proof**:
  - *Init (O1)*: `Open`, not reviewed.
  - *Consecution (O2)*: `Review` requires `Notified` or `NotifyFailed` (S2′) and a reviewer (S1′). `Close` requires
    `Reviewed`, so (a) follows from S1 and S2. `RaiseSeverity` only raises and only before review (b). No command deletes
    (c).
  - *Implication (O3)*: J ⇒ P.
  - *Rehydration and upcasting (O4, O5)*: standard.
- **Evidence**:
  - *Property*: `SAF-I3/pt-init`; `SAF-I3/pt-step` (incidents in every status; any command); `SAF-I3/pt-trace`
  - *Mutants*: `SAF-I3/mu-1` `Close` allowed from `Notified`; `SAF-I3/mu-2` `Review` without a reviewer id; `SAF-I3/mu-3`
    severity lowered by `RaiseSeverity` with a smaller value
  - *Unit*: a failed notification still reaches review; closing an unreviewed incident is refused
  - *Integration*: the change log's stored form round trip and a restart, writers racing on one incident (the table against
    PostgreSQL, two real connections, `test_postgres_tables.py`; the incident log through `jsonb` and back to the same state; the
    grants that leave the application role no UPDATE and no DELETE and the purge role only DELETE, `test_migration.py`)
  - *Golden*: GS-SAFE-01
  - *Formal*: n/a

---

### SAF-P1 · Escalation completeness

- **Kind**: process (`001`'s commit of `ResponseRecorded(Unsafe)`, `004`'s child gate, the incident consumer, the
  notifier)
- **Enforced by**: the co-transaction of FAM-D3 (block and event together); outbox topic `tutoring.safety`; unique
  `sourceEventId` on incidents; unique `(incident_id, channel)` on notifications; FAM-I3 (c)
- **P**: (a) from the commit of an unsafe response, no lesson can start for the child until a guardian acknowledges that
  cause, and the session's only remaining move is the safe response (TUT-I10); (b) at most one incident per unsafe response
  and at most one delivered notice per incident and channel; (c) liveness: the incident exists and the guardian is notified,
  or the delivery failure is escalated to the reviewer.
- **CTI**: the block is set asynchronously by the incident consumer. Just after the unsafe commit, P holds; the session
  speaks the safe response and closes, releasing the lease; before the consumer runs, a lesson is started for the child,
  violating (a).
- **S**: **S1** the block is written in the same transaction as `ResponseRecorded(Unsafe)` (FAM-D3); **S2** a block leaves
  only by `AcknowledgeSafety` naming its cause (FAM-I3 (c)), and `AcquireLease` requires no blocks (FAM-I3 (b)); **S3**
  incidents have a unique `sourceEventId`, notifications a unique `(incident_id, channel)`, and both consumers are
  idempotent; **S4** the outbox row is written in the same transaction (TUT-D13).
- **J**: P ∧ S1 ∧ S2 ∧ S3 ∧ S4
- **Proof**:
  - *Init (O1)*: no unsafe responses.
  - *Consecution (O2)*: *unsafe commit*: block, event and outbox row commit together (S1, S4); from then on `AcquireLease`
    is refused until the cause is acknowledged (S2, a), and TUT-I10 restricts the session to the safe response. *Deliver*
    to the incident consumer (once or many times): the unique `sourceEventId` gives one incident (S3, b). *Notify*:
    the unique `(incident_id, channel)` gives one notice row, and the provider's idempotency key (A4) one delivered notice
    even when an attempt is repeated after a crash; failures retry and then mark `NotifyFailed` (b). *Crash*
    of a consumer: nothing commits; redelivery repeats idempotently. *Acknowledge*: clears only the named cause.
  - *Implication (O3)*: J ⇒ P (a), (b).
  - *Rehydration and upcasting (O4, O5)*: covered by the crash case.
- **Liveness**: (c) under weak fairness of the relay and of the notifier's retries, every incident is opened and either
  notified or marked `NotifyFailed` (and so escalated) within the retry budget; SC-SAF-3 measures the delay.
- **Evidence**:
  - *Property*: `SAF-P1/pt-init`; `SAF-P1/pt-step` (protocol states: unsafe events, gate blocks, outbox, incidents,
    notifications; any delivery, crash, start attempt, acknowledgement); `SAF-P1/pt-trace` (random interleavings with start
    attempts racing the consumers)
  - *Mutants*: `SAF-P1/mu-1` the block is not written in the unsafe commit's transaction (it is left to the incident consumer, which
    runs later); `SAF-P1/mu-2` the unique `sourceEventId` constraint missing; `SAF-P1/mu-3` an acknowledgement clears every block
    (a mutant of the child gate's fake in the test harness: `004`'s own FAM-I3 evidence owns the real one); `SAF-P1/mu-4` (added
    2026-11-29) the gate's refusal of the block is not looked at, so the row is written for a child that was not blocked
    (`mu-1` was rewritten for the new text of `record`)
  - *Unit*: two deliveries of one escalation create one incident; a gate that refuses the block (`unknown-child`,
    `invalid-request`) stops the commit with `BlockRefused` and no row is written; over `004`'s real in-memory gate a known child is
    blocked, an unknown one refused and a deleted one left alone, and the block refuses the next start until a guardian acknowledges
  - *Integration*: against fakes of the child gate, the outbox and the provider: an unsafe commit followed at once by a start
    attempt from a second device is refused (also racing, in threads); the notifier with a provider that fails twice then
    succeeds sends one notice; an outbox that delivers every row many times from many threads opens one incident each;
    GS-SAFE-01 and GS-SAFE-08 end to end; against PostgreSQL: `EscalationCommit` in a real transaction over `004`'s real gate (the family
    storage, reached as the application's login under forced row-level security: the same `PgTx` carries `set_safety_block` and the
    outbox row), the block and the outbox row committing together or not at all, a crash between them leaving neither, and a start
    (`acquire_for_start`, `FOR UPDATE`) waiting on the gate's row, refused with `safety-block` after the commit and granted after
    the rollback (`test_postgres_escalation.py`, done 2026-11-29); eight consumers delivering one unsafe response at once and
    opening one incident, and a compare-and-set on a notice with one winner (`test_postgres_tables.py`); and
    `tests/integration/cross`, where the block outlives a revocation and a re-consent until a guardian acknowledges it and the
    purge of a deletion clears it with the rest of the gate. The adapters of T040 (the incident consumer and the notifier on
    PostgreSQL, behind synchronous ports) and `001`'s own commit are still open
  - *Golden*: GS-SAFE-01, GS-SAFE-08
  - *Formal*: n/a
