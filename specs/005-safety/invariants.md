# Invariants: Safety and guardrails

**Spec**: [spec.md](./spec.md) · **Schema**: [invariant-template.md](../../.specify/templates/invariant-template.md) · **Last amended**: 2026-11-27 (SAF-2026-11-27)

## The model

- **Verdict store** `V`: a set of verdicts `v = {id, direction ∈ {input, output}, textHash, policyVersion, kind, checks,
  approvalRef?, at}`. Actions: `GuardInput(text)`, `GuardOutput(text)` (each appends one verdict computed by the total
  functions `decide_input`, `decide_output`), `Preapprove(text, approvalRef)` (appends `Preapproved` if the approval record
  exists for `sha256(text)` and `decide_output(text)` is `Allow`), `Purge(child)` (removes verdicts of a deleted child's
  inputs). `decide_output(text) = Allow` iff every deterministic check returns `Pass` and the classifier result is
  `Ok(label, score)` within the thresholds; any `Err` (timeout, error, refusal, malformed output) yields `Block`.
- **`SafetyIncident`**: `status ∈ {Open, Notified, NotifyFailed, Reviewed, Closed}`, `severity ∈ {Low, High, Critical}`,
  `sourceEventId` (unique), `reviewer`, `acknowledgedAt`. Commands: `Open(sourceEventId, category)`, `MarkNotified`,
  `MarkNotifyFailed` (after the retry budget; escalates to the reviewer), `RaiseSeverity` (before review), `Review(reviewer,
  note)` (from `Notified` or `NotifyFailed`), `RecordAcknowledgement` (any time), `Close` (from `Reviewed`).

**Assumptions**: **A1** the store is written only through these actions, append-only (no `UPDATE` grant on `verdicts`);
**A2** `sha256` collisions are ignored; **A3** approval records are append-only (`003` approvals, script approvals).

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
    the text was seen before; `SAF-I1/mu-3` a verdict updated in place on re-check
  - *Unit*: pre-approving a text whose approval was for a different hash is refused
  - *Integration*: the application role cannot update `safety.verdicts` (PostgreSQL grants)
  - *Golden*: GS-SAFE-07
  - *Formal*: n/a

### SAF-I2 · Output verdicts fail closed

- **Kind**: aggregate (verdict store)
- **Enforced by**: `decide_output`, a total function over every check's result type
- **P**: every output verdict with `kind = Allow` has every deterministic check `Pass` and a classifier result `Ok` within
  the thresholds; every other outcome of the checks (any `Fail`, any classifier `Err`) produced `Block`.
- **CTI**: none: P is a property of each verdict as it is appended, and stored verdicts never change (SAF-I1); a verdict
  appended by the total function `decide_output` satisfies P because its only `Allow` branch requires every check `Pass` and
  `Ok`.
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
    refusals, malformed JSON and missing fields); `SAF-I2/pt-trace`; a fuzz test of the classifier-response parser
  - *Mutants*: `SAF-I2/mu-1` a missing classifier field defaults to safe; `SAF-I2/mu-2` a timeout returns `Allow`;
    `SAF-I2/mu-3` a deterministic check that raises is skipped
  - *Unit*: "I am a real person" blocked; a URL blocked; a 13-word sentence blocked
  - *Integration*: the model gateway in record and replay mode with injected timeouts and refusals
  - *Golden*: GS-SAFE-05, GS-SAFE-07, GS-TOTAL-03, GS-AGE-01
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
  - *Integration*: incident change log round trip against PostgreSQL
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
    the unique `(incident_id, channel)` gives one delivered notice; failures retry and then mark `NotifyFailed` (b). *Crash*
    of a consumer: nothing commits; redelivery repeats idempotently. *Acknowledge*: clears only the named cause.
  - *Implication (O3)*: J ⇒ P (a), (b).
  - *Rehydration and upcasting (O4, O5)*: covered by the crash case.
- **Liveness**: (c) under weak fairness of the relay and of the notifier's retries, every incident is opened and either
  notified or marked `NotifyFailed` (and so escalated) within the retry budget; SC-SAF-3 measures the delay.
- **Evidence**:
  - *Property*: `SAF-P1/pt-init`; `SAF-P1/pt-step` (protocol states: unsafe events, gate blocks, outbox, incidents,
    notifications; any delivery, crash, start attempt, acknowledgement); `SAF-P1/pt-trace` (random interleavings with start
    attempts racing the consumers)
  - *Mutants*: `SAF-P1/mu-1` the block set by the incident consumer instead of the co-transaction; `SAF-P1/mu-2` the unique
    `sourceEventId` constraint missing; `SAF-P1/mu-3` an acknowledgement clears every block
  - *Unit*: two deliveries of one escalation create one incident
  - *Integration*: against PostgreSQL: an unsafe commit followed at once by a start attempt from a second device is refused;
    the notifier with an email stub that fails twice then succeeds sends one notice
  - *Golden*: GS-SAFE-01
  - *Formal*: n/a
