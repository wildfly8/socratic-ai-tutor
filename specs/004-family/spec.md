# Context: Family and consent

**Spec**: `specs/004-family` · **Code**: FAM · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-11-27 (FAM-2026-11-27: context created for the January 2027 MVP proposal)

## 1. Boundary

- **Purpose**: The family's account and the child's protections: guardians, child profiles, verifiable parental consent
  and its scopes, daily limits, the **child gate** that every lesson and every child-data write passes (consent, safety
  block, one active lesson, daily minutes), the guardian's acknowledgement of safety incidents, and deletion. Users:
  guardians (the parent portal); `001-tutoring` (start, commit, close); `002`, `006`, `008` (consent scopes);
  `005-safety` (safety blocks and acknowledgements).
- **In scope**: the `Household` aggregate (guardians, child profiles, limit settings, consent evidence) and the `ChildGate`
  aggregate (consent status, scopes and epoch, safety blocks, the lease, the daily ledger); the verifiable parental consent
  flow through a vendor adapter; the gate co-transactions (FAM-D3); deletion and its purge across contexts; the parent
  portal's account, consent, child profile, limits, lesson start and stop, safety acknowledgement and deletion screens.
- **Out of scope**: lessons → `001-tutoring`; incident review and guardian safety emails → `005-safety`; the progress
  view → `002-learner-progress`; pilot enrollment → `008-outcomes` (it requires this context's research scope).
- **Owns**: code `src/arkacademy/family/{domain,application,adapters}`; data: schema `family` (`households`, `guardians`,
  `children`, `consent_records`, `child_gate`); the purge job; parent-portal screens in `web/`; supporting files
  [invariants.md](./invariants.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Guardian | A parent or legal guardian with an account; the only person who consents, configures and acknowledges |
| Child | A pseudonymous profile: `ChildId`, nickname, age band (4, 5, 6), optional interests from a fixed list. `001` and `002` call the child *learner* |
| Verifiable parental consent (VPC) | Consent obtained by a method the COPPA Rule accepts (method and vendor: FAM-Q1), recorded with its evidence reference |
| Scope | What the consent covers: `core` (lessons; required), `audio` (keeping raw audio for quality review; optional, off by default), `research` (pilot participation, with the child's assent) |
| Consent epoch | A counter raised on every consent change; a lesson started under one epoch cannot write under another |
| Child gate | The per-child row every lesson start, every lesson commit and every child-data write locks: consent, scopes, epoch, safety blocks, lease, daily ledger |
| Lease | The one active (or paused) lesson of a child |
| Safety block | Set when a child's input escalates (`005`); no lesson starts until a guardian acknowledges it |
| Daily ledger | Minutes reserved and used per local day against the day's limit |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Supplier of the child gate, with the shared co-transactions of FAM-D3; upstream of `ChildId`, to which `001` conforms | `family.contracts.ChildGate` |
| `002-learner-progress` | Supplier of the child gate (share lock on evidence writes) and of the deletion event | `family.contracts.ChildGate`, `family.deletion` |
| `005-safety` | Partnership on safety: `005` asks for a block through `001`'s co-transaction and notifies guardians with the contact this context supplies; this context records guardians' acknowledgements and tells `005` | `family.contracts.GuardianContact`, `family.safety_ack` |
| `006-voice` | Supplier of the `audio` scope check for audio writes | `family.contracts.ChildGate` |
| `008-outcomes` | Supplier of the `research` scope and the deletion event | `family.contracts.ChildGate`, `family.deletion` |
| `009-platform` | Customer of the database, email delivery runtime, secrets and deploy | `platform.db` |
| VPC vendor (outside) | Anti-corruption layer: the vendor's verification result is translated into a `vpcRef` | `family.adapters.vpc` (pending FAM-Q1) |

## 3. Current model (as of 2026-11-27)

Proposed; nothing is built.

### User scenarios and acceptance

1. **A guardian signs up and consents (P1).** The guardian creates an account, adds a child (nickname, age band, optional
   interests), completes verifiable consent, and chooses the scopes; lessons are possible only after that. `FAM-I1`.
2. **A revoked consent stops everything (P1).** The guardian revokes consent during a lesson; the lesson's next write is
   refused, the lesson ends, nothing more about the child is stored, and a purge follows if deletion was asked.
   `FAM-P1`; GS-CONSENT-01.
3. **The daily limit holds (P1).** With 20 minutes a day and 15 used, a new lesson gets a 5-minute budget; with 2 left, no
   lesson starts. `FAM-I2`; GS-CONSENT-02.
4. **One lesson at a time (P1).** A second device tries to start a lesson while one is active or paused: refused; the
   paused lesson can be resumed from either device. `FAM-I3`; GS-CONSENT-03, GS-RES-07.
5. **After a safety incident a guardian acknowledges first (P1).** No lesson starts until a guardian has read the notice
   and acknowledged it in the portal. `FAM-I3`; GS-SAFE-01.
6. **Deletion (P2).** A guardian deletes the child: the gate is closed at once, and every context purges the child's data
   within 7 days. `FAM-P1`.

### Requirements

- **FR-FAM-1**: a child profile holds only a nickname, an age band and optional interests from a fixed list (FAM-D1).
- **FR-FAM-2**: consent is granted only with a verified VPC result and the `core` scope; `audio` and `research` are
  separate, optional, and revocable on their own (FAM-D2).
- **FR-FAM-3**: every child-data write in every context takes the child gate's share lock in its own transaction and
  checks consent, scope and epoch (FAM-P1).
- **FR-FAM-4**: lesson start, an unsafe response and lesson close run the co-transactions of FAM-D3.
- **FR-FAM-5**: the daily limit defaults to 20 minutes, is guardian-configurable from 10 to 60, applies from the next
  local day, and a lesson needs at least 3 minutes left to start (FAM-D6).
- **FR-FAM-6**: a guardian acknowledges each safety block in the portal after reading its notice; the acknowledgement is
  recorded with the guardian's id and sent to `005` (FAM-D7).
- **FR-FAM-7**: deletion closes the gate at once (`Deleted`, absorbing) and purges the child's data in every schema within
  7 days, per the retention schedule of FAM-D8.

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `ChildGate` | FAM-I1 | Consent moves only along its lifecycle; `Granted` needs verified consent with `core`; the epoch counts changes; `Deleted` is final |
| `ChildGate` | FAM-I2 | Minutes used plus reserved on a day never exceed that day's limit |
| `ChildGate` | FAM-I3 | One lease at most, granted only with consent, no safety block and minutes left; a block clears only by a guardian's acknowledgement |
| Gate and every child-data writer | FAM-P1 | Nothing about a child is written after the revocation or deletion commits, except the closing of open lessons |

Proofs and evidence: [invariants.md](./invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| FAM-D1 | Pseudonymous child profile: nickname, age band, optional interests from a fixed list; no birth date, surname, photo, school or location | Data minimization (constitution I) |
| FAM-D2 | Scopes `core` (required), `audio` (off by default), `research` (pilot only, with the child's assent) | Each use of data is consented separately and can be withdrawn separately |
| FAM-D3 | **The one exception to one aggregate per transaction**: the child gate is written in the same transaction as (i) `SessionStarted` (lease, reservation), (ii) `ResponseRecorded(Unsafe)` (safety block), (iii) `SessionClosed` (release, ledger); every other child-data write takes the gate's share lock only | Consent, safety blocks and one-lesson-at-a-time need linearizable checks; eventual consistency leaves a window in which a revoked or blocked child gets a lesson (FAM-P1's and SAF-P1's CTIs). The rows are per child, so contention is nil |
| FAM-D4 | Deletion sets the gate to `Deleted` at once; a purge job removes the child's rows from every schema within 7 days; a deleted `ChildId` is never reused | Immediate cut-off; a bounded purge; redeliveries cannot resurrect data (LRN-P1) |
| FAM-D5 | Verifiable parental consent through a vendor behind an anti-corruption layer (method and vendor: FAM-Q1) | The method must satisfy the COPPA Rule; the domain keeps only a `vpcRef` |
| FAM-D6 | Daily limit default 20 minutes (10–60), changes apply from the next local day; minimum 3 minutes to start | A captured daily limit keeps the ledger's invariant simple; short lessons for five-year-olds |
| FAM-D7 | A safety block is cleared only by a guardian's acknowledgement in the portal | A guardian must know before the child talks to the tutor again |
| FAM-D8 | Retention (proposed, pending legal review FAM-Q3): redacted transcripts 90 days after the lesson (longer only under the research scope, per the pilot protocol); raw audio only with the `audio` scope, 30 days; safety incident records per legal advice | Minimization with enough history for quality review and the pilot |

Technical decisions FAM-D9 to FAM-D10 are in [plan.md](./plan.md).

### Success criteria and measurements

- **SC-FAM-1**: zero child-data writes after a revocation or deletion (nightly audit of commit times against gate
  history; integration race tests).
- **SC-FAM-2**: deletion purges complete within 7 days, 100 % (audit).
- **SC-FAM-3**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `family/domain`.

## 4. Open questions and pending owner decisions

- **FAM-Q1**: the verifiable parental consent method and vendor · owner with legal advice · blocks the pilot gate.
- **FAM-Q2**: jurisdictions for the pilot (US only is assumed) · owner · blocks recruitment (`008`).
- **FAM-Q3**: legal review: the COPPA Rule as amended in 2025, state privacy laws, retention schedule (FAM-D8), data
  processing agreements with partners · owner · blocks the pilot gate.

## 5. History (newest first)

- **2026-11-27** · FAM-2026-11-27 context created · owner request (2026-11-27), as for `001-tutoring` · boundary, model,
  invariants FAM-I1 to FAM-I3 and FAM-P1 with their proofs and evidence, decisions FAM-D1 to FAM-D10 · proposed (no code)
