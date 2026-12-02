# Context: Family and consent

**Spec**: `specs/004-family` · **Code**: FAM · **Kind**: bounded context (supporting) · **Status**: Draft · **Last amended**: 2026-12-02 (FAM-2026-12-02 b: the class extension built, tests first, with its evidence: the group-session scope, the class lease and class minutes, the class gate, the multi-child tokens, `permits_all`, the teacher as an operator, the portal's class screens, `shared.scope`'s `ClassScope` and `OperatorScope`; FAM-2026-12-02: the group-session scope, the class lease and the teacher role for Lumi as a facilitator in live classes, FAM-D27 to FAM-D32; FAM-2026-11-29 c: the evidence of row-level security completed; FAM-2026-11-29 b: the parent portal's API and screens, FAM-D19 to FAM-D26; FAM-2026-11-29: forced row-level security on the child-data tables, FAM-D18; FAM-2026-11-28: the gate, the consent flow and their evidence are built; FAM-I2 strengthened, FR-FAM-5 made exact)

## 1. Boundary

- **Purpose**: The family's account and the child's protections: guardians, child profiles, verified guardian consent
  under the law of the family's jurisdiction (Korea's Personal Information Protection Act for the pilot, COPPA in the US)
  and its scopes, the disclosure of every processor and country the child's data goes to, the notice that the tutor is an
  AI, daily limits, the **child gate** that every lesson and every child-data write passes (consent, safety
  block, one active lesson, daily minutes), the guardian's acknowledgement of safety incidents, and deletion. Since
  FAM-2026-12-02 it also answers, per child, whether the child may take part in a live group class (the `group_session`
  scope, the class lease, group minutes) and defines what a teacher, who is not a guardian, may and may not do. Users:
  guardians (the parent portal); `001-tutoring` (start, commit, close); `011-facilitation` (the class roster's gate);
  `002`, `006`, `008` (consent scopes); `005-safety` (safety blocks and acknowledgements).
- **In scope**: the `Household` aggregate (guardians, child profiles, limit settings, consent evidence, entitlement) and
  the `ChildGate` aggregate (consent status, scopes, disclosure and epoch, safety blocks, the lease, the daily ledger); the
  consent flow with guardian verification through an adapter (FAM-D5), in Korean for the pilot; the semantics of the
  processor registry (FAM-D11); the gate co-transactions (FAM-D3); deletion and its purge across contexts; the parent
  portal's account, consent, child profile, limits, lesson start and stop, safety acknowledgement and deletion screens;
  (FAM-2026-12-02) the `group_session` scope, the class lease and the class minutes of the daily ledger, the per-child
  eligibility read for a class roster, the rule for guests, siblings and adults whose voice is heard in a class, the
  teacher role's limits, and the class purposes of the processor registry.
- **Out of scope**: lessons → `001-tutoring`; the class, its roster, floor and plan, and the teacher's console commands →
  `011-facilitation` (this context only says who may be in it and what a teacher may not do); incident review and guardian safety emails → `005-safety`; the progress
  view → `002-learner-progress`; pilot enrollment → `008-outcomes` (it requires this context's research scope).
- **Owns**: code `src/arkacademy/family/{domain,application,adapters,contracts}`; data: schema `family` (`households`, `guardians`,
  `children`, `consent_records`, `child_gate`); the purge job; parent-portal screens in `web/`; supporting files
  [invariants.md](./invariants.md), [contracts/gate-port.md](./contracts/gate-port.md), [plan.md](./plan.md), [tasks.md](./tasks.md)
- **Ubiquitous language**:

| Term | Meaning here |
|---|---|
| Guardian | A parent or legal guardian with an account; the only person who consents, configures and acknowledges |
| Child | A pseudonymous profile: `ChildId`, nickname, age band (4, 5, 6), optional interests from a fixed list. `001` and `002` call the child *learner* |
| Verified guardian consent | Consent of the child's legal guardian, verified by a method the jurisdiction accepts: in Korea, the legal representative's consent for a child under 14 confirmed under PIPA Article 22-2 (for the pilot, a signed consent form collected through Ark Academy; later, mobile-phone verification); in the US, verifiable parental consent under the COPPA Rule (FAM-D5, FAM-Q1). Recorded with its evidence reference (`vpcRef`) |
| Scope | What the consent covers: `core` (lessons; required), `audio` (keeping raw audio for quality review; optional, off by default), `research` (pilot participation, with the child's assent), `vision` (camera processing, only where `010-vision`'s gate is open; off by default, never in the pilot build), `group_session` (the child's voice heard and answered in a live group class that Lumi facilitates; separate, off by default, never implied by `core`, FAM-D27) |
| Disclosure | The processors, countries, purposes and data categories the guardian was shown and accepted (registry entry hashes); a change needs re-consent (FAM-D11, FAM-P2) |
| AI notice | The statement, before the first lesson and in the portal, that the tutor is an AI system, what it does and what it does not do (FAM-D12) |
| Entitlement | A household's access to lessons for a child: `pilot` (enrolled in the pilot) or `paid`; billing is Ark Academy's, not this product's (FAM-D13) |
| Consent epoch | A counter raised on every consent change; a lesson started under one epoch cannot write under another |
| Child gate | The per-child row every lesson start, every lesson commit and every child-data write locks: consent, scopes, epoch, safety blocks, lease, daily ledger |
| Lease | The one active (or paused) lesson of a child |
| Safety block | Set when a child's input escalates (`005`); no lesson starts until a guardian acknowledges it |
| Daily ledger | Minutes reserved and used per local day against the day's limit; since FAM-2026-12-02 also the class minutes against the day's class limit (FAM-D28) |
| Class lease | The lease of a child who is in a live class: the same single slot as a lesson's lease, of kind `class`, so a child is never in a lesson and a class at once (FAM-D28) |
| Teacher (operator) | An Ark Academy staff member who runs a class through the teacher console of `011-facilitation`: a class operator, never a guardian (FAM-D31) |
| Guest | A person whose voice is in a class and who has no consent record here: a visiting friend, a sibling or a parent beside a child, a classmate not on the roster; they get no profile, no credit and no stored word (FAM-D30) |

## 2. Relations (context map)

| Other context | Relation | Through |
|---|---|---|
| `001-tutoring` | Supplier of the child gate, with the shared co-transactions of FAM-D3; upstream of `ChildId`, to which `001` conforms | `family.contracts.ChildGate` |
| `002-learner-progress` | Supplier of the child gate (share lock on evidence writes) and of the deletion event | `family.contracts.ChildGate`, `family.deletion` |
| `005-safety` | Partnership on safety (a flag in a class blocks the flagged child's gate like any unsafe input, and the teacher's alert is not a guardian's acknowledgement, FAM-D31): `005` asks for a block through `001`'s co-transaction and notifies guardians with the contact this context supplies; this context records guardians' acknowledgements and tells `005` | `family.contracts.GuardianContact`, `family.safety_ack` |
| `006-voice` | Supplier of the `audio` scope check for audio writes, and (FAM-2026-12-02) of the class purposes' token for each child a room track may carry (FAM-D32) | `family.contracts.ChildGate`, `family.contracts.ProcessorGuard` |
| `007-evaluation` | Subject of the group scenarios and the audits: FAM-I1, FAM-I2, FAM-I3, FAM-P1 and FAM-P2 are hard assertions of GS-GRP-05, 06, 09 and 16 on the class gate; supplies the fake class gate and the recording fake processor the harness drives (FAM-2026-12-02) | `family.contracts` (the class gate, FAM-D29), [007 contracts/facilitation-harness.md](../007-evaluation/contracts/facilitation-harness.md) |
| `008-outcomes` | Supplier of the `research` scope, the deletion event and the entitlement state (pilot or paid) | `family.contracts.ChildGate`, `family.deletion`, `family.contracts.Entitlement` |
| `009-platform` | Customer of the database, notification delivery runtime, secrets and deploy; owner of the semantics of the processor registry that `009` builds and its adapters check (FAM-P2) | `platform.db`, `platform.processors` |
| `010-vision` | Supplier of the `vision` scope check for every camera frame (VIS-P1) | `family.contracts.ChildGate` |
| `011-facilitation` | Supplier of the per-child class gate (the `group_session` scope, eligibility, the class lease and its minutes, the class token) and of the guardians of a roster's children; customer of the participation minutes and of the participant's release when consent changes (FAM-D28, FAM-D29) | `family.contracts.ChildGate` (`acquire_class_lease`, `check_for_class`, `release`), `family.contracts.ClassParticipation` |
| Guardian verification (outside) | Anti-corruption layer: for the pilot, Ark Academy's records of signed consent forms; before a wider launch, a Korean mobile identity-verification provider; a US VPC vendor if US families join; the result is translated into a `vpcRef` (FAM-D5) | `family.adapters.verification` (the wider launch's provider pending FAM-Q1) |

## 3. Current model (as of 2026-12-02)

**Amendment FAM-2026-12-02, built (FAM-2026-12-02 b)** (the group facilitator: `011-facilitation`, `docs/group-facilitation-analysis.md`).
`scopes` gains `group_session`: separate, off by default, never implied by `core` and revocable on its own (FAM-D27). A child may be
in a live class only through a **class lease**, the same single slot as a lesson's lease with a `kind`, granted only with consent,
`core`, `group_session`, no safety block and class minutes left; class minutes are counted in the daily ledger against a class limit
of their own (FAM-D28). `011` reads each roster child's eligibility and takes a class token for each child it writes about (one
transaction, the share locks in ascending child order, `GateService.class_tokens`); a change of consent removes that child from the
class (`RevocationHandler` calls `ClassParticipation.remove`) and does not end the class (FAM-D29). A person with no consent record gets
no record: no profile, no credit, no stored word, and a mixed track is sent to a processor only under the tokens of every child it may
carry (`GateToken.permits_all`, `ProcessorGuard.call_all`, `GateService.holders_gate`: FAM-D30, FAM-D32). A teacher is a class operator
and never a guardian: they consent to nothing, acknowledge no safety block and see no household, contact or progress (the operator
module, the databases' refusal of an operator's scope, the roster row of three facts: FAM-D31). The processor disclosure for the
conference and diarization processors and the wording of the `group_session` consent and of the classmate notice are the owner's, with
counsel, and are open questions here, not decisions (FAM-Q12, FAM-Q13): no registry entry exists for a class purpose, and the portal's
texts for the scope, the classmate notice and the class companies are marked drafts. The build, as amended by what it taught:
the ledger entry's two pairs each capture their own limit (a day made by a class has no lesson limit, `limit_s` is nullable), the
transaction of a multi-child write moves through each child's scope (`use_scope`, forced row-level security shows one child at a time),
`check_for_commit` refuses a class lease, `call_all` refuses a purpose that is not a class purpose, `ClassRosterGate.eligibility` takes
the class session id and has the reason `in-another-class`, the consent flow offers `group_session` (`ConsentPolicy.group_session_offered`,
on by default), and the portal serves `PUT /children/{id}/class-limit` and a `group` object (the class state and class minutes) beside
`limit` and `lesson`. Not built, owner-only or outside this context: any real class, the registry entries for the class purposes, the final
words, the class limit's real default and range (a marked proposal of 60 minutes, 15 to 120), the operator directory and sign-in
(FAM-Q14), and the nightly job's readers of the class store (T090). Everything below this paragraph describes what was built before.

Proposed. Built (FAM-2026-11-28), tests first, with the evidence of every invariant and the curated mutants killed: the
`ChildGate` aggregate as a pure state machine (`decide`, `evolve`, `handle`, `check_for_commit`), the `Household` aggregate,
the contracts other contexts import (`ChildGate`, `GateToken` with `permits`, `GateRefusal`, `AudioGate`, the processor
entry and registry types, `ProcessorGuard`, `ScopeIssuer`, `GuardianContacts`, `Entitlement`, `PurgeTarget`, the `family.*`
topics), the use cases over ports (`GateService`: the co-transactions and tokens; the consent flow with a verification port;
households and the scopes they issue; the revocation handler and the outbox relay; re-consent; the purge job; the safety
acknowledgement; entitlement; the nightly audits as functions), an in-memory reference implementation of the storage with
PostgreSQL's row-lock semantics, the migration of the schema `family` and the PostgreSQL storage over it (`FOR SHARE` / `FOR
UPDATE` co-transactions on a throwaway PostgreSQL 16, the whole integration suite run on both, a differential test against the
reference; the lock behaviour of A2 checked against the server).
Row-level security (FAM-2026-11-29, FAM-D18): the migration of the schema enables and forces it on `households` and on the ten tables the
platform's lint listed as known gaps, with policies tied to the transaction's `app.child_id` or `app.guardian_id`, and the use cases and
the PostgreSQL storage run every transaction as a role and in a scope: a child's own scope for everything a child has, a guardian's
scope for the household, and for the few jobs that must reach every child a cross-child role that only reads (the notifier, the
purge), the writes of those jobs being made in the scope of the one child they concern. The integration tests connect as a login that is
no superuser and prove that a scope reads and writes only its own child's rows or its own household's, through the gate's
co-transactions as well, and each of the twenty-one hand-written mutants of the migration and of the 255 that its own text offers (a
policy dropped, opened or swapped, `FORCE` dropped, a privilege added or removed) is caught; the notifier reads two columns of a gate and
no more (FAM-2026-11-29 c).
The parent portal (FAM-2026-11-29 b, FAM-D19 to FAM-D26) is built over these services: a FastAPI adapter whose every route takes the
guardian's scope from a `GuardianAuthenticator` (a development fake; a production profile refuses it, and refuses to serve while any
legal text is a draft), guarded against cross-site requests, with no child's data in a log line or an error; and a second page of the
talk screen's Vite package (`web/portal.html`) in Korean first and English second: sign-in, household, child profile, consent with the
disclosure and the draft markers, daily limit, start and stop of a lesson, safety acknowledgement, deletion with a typed confirmation
and the progress screen of `002`. It contacts no guardian, shows no price and writes no consent wording: the texts come from one
catalog that the owner replaces (FAM-Q3, FAM-Q6).
Not built: the real guardian-verification adapter (a signed form from Ark Academy: its record format is FAM-Q6), the final Korean texts
of the consent screen and the AI notice and the retention per entry (counsel, FAM-Q3), the real authentication of guardians (FAM-Q9),
the notification channels, `001`'s start of a lesson from a guardian's screen (FAM-Q10), and the nightly job's readers.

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
7. **A Korean guardian consents (P1).** An Ark Academy parent opens the invitation, reads in plain Korean what the tutor
   is (an AI), which processors handle the child's voice and words, in which countries and for what, verifies their
   identity, and grants `core` (and `research` for the pilot); a plain-language notice is shown to the child too. `FAM-I1`.
8. **An undisclosed processor gets nothing (P1).** A speech vendor moves processing to another country (a new registry
   entry): until the guardian re-consents, the adapter configured for the new entry refuses to send the child's audio, and
   the lesson uses the disclosed fallback vendor or pauses with a message to the guardian. `FAM-P2`; GS-CONSENT-04.

9. **A guardian consents to class (P1, built).** In the portal the guardian sees `group_session` as a scope of its own, off by
   default, with the classmate notice and the class processors of the disclosure (both drafts, FAM-Q12, FAM-Q13); granting it after
   `core` needs the same verified consent record; a child whose guardian has not granted it is not on any class's eligible roster.
   `FAM-I1`; GS-GRP-06.
10. **A guardian withdraws class consent mid-class (P1, built).** The guardian turns `group_session` off during a class: the child's
    next class write is refused, `011` removes the child from the floor at once and the class goes on for everyone else; the child's
    1:1 lessons are not affected except that a lesson open under the older epoch ends (FAM-D14). `FAM-P1`; GS-GRP-06.
11. **A sibling is beside the child (P1, built).** Two children share a tablet and only one has `group_session`: the track is sent
    to no processor under the one child's token alone; the other child is addressed, credited and recorded not at all. `FAM-P2`;
    GS-GRP-09.

### Requirements

- **FR-FAM-1**: a child profile holds only a nickname, an age band and optional interests from a fixed list (FAM-D1).
- **FR-FAM-2**: consent is granted only with a verified guardian-consent result, the `core` scope and the disclosure of
  the processors `core` needs; `audio`, `research` and `vision` are separate, optional, and revocable on their own
  (FAM-D2).
- **FR-FAM-3**: every child-data write in every context takes the child gate's share lock in its own transaction and
  checks consent, scope and epoch (FAM-P1).
- **FR-FAM-4**: lesson start, an unsafe response and lesson close run the co-transactions of FAM-D3.
- **FR-FAM-5**: the daily limit defaults to 20 minutes, is guardian-configurable from 10 to 60, applies from the next
  local day, and a lesson needs at least 3 minutes left to start (FAM-D6).
- **FR-FAM-6**: a guardian acknowledges each safety block in the portal after reading its notice; the acknowledgement is
  recorded with the guardian's id and sent to `005` (FAM-D7).
- **FR-FAM-7**: deletion closes the gate at once (`Deleted`, absorbing) and purges the child's data in every schema within
  7 days, per the retention schedule of FAM-D8.
- **FR-FAM-8**: the consent screen lists every processor entry the scopes need (processor, country, purpose, data
  categories, retention), in Korean for Korean families; adding or changing an entry asks every affected guardian to
  re-consent, and until then the new entry receives nothing (FAM-D11, FAM-P2).
- **FR-FAM-9**: the AI notice is shown before the first lesson and kept in the portal: the tutor is an AI system, its
  moves follow fixed teaching rules, its words are written by a language model and checked before the child hears them,
  and it does not grade the child for any school or official purpose (FAM-D12).
- **FR-FAM-11** (FAM-2026-12-02, built): `group_session` is granted, updated and revoked like any scope, only with `core`, is off
  unless the guardian chose it, and no other command or default adds it (FAM-D27).
- **FR-FAM-12** (built): a child is in a live class only through a class lease; class minutes are recorded in the daily ledger
  against the class limit, a child at the limit leaves the eligible roster, and a child is never in a lesson and a class at once
  (FAM-D28).
- **FR-FAM-13** (built): the roster of a class is checked per child at admission and on every class write; consent revoked,
  `group_session` removed, a safety block, a deletion or class minutes exhausted removes that child and no one else (FAM-D29).
- **FR-FAM-14** (built): a person with no consent record is never given a profile, an attribution, a progress record or a stored
  transcript; a track that may carry the voice of a child without a permitting token is not sent to a processor (FAM-D30,
  FAM-D32).
- **FR-FAM-15** (built): a teacher is an operator, not a guardian: no consent, no acknowledgement of a safety block, no read of a
  household, a guardian's contact, consent evidence, the ledger or progress; the teacher console's roster row says only whether
  the child is present, eligible for Lumi and who has the floor (FAM-D31).
- **FR-FAM-10**: entitlement per child (`pilot` or `paid`) is recorded from `008-outcomes` (enrolment) and from Ark
  Academy's billing (a paid continuation); the product holds no card or bank data (FAM-D13).

### Aggregates and invariants

| Aggregate or process | Invariant | Statement (one line) |
|---|---|---|
| `ChildGate` | FAM-I1 | Consent moves only along its lifecycle; `Granted` needs verified consent with `core`; the epoch counts changes; `Deleted` is final |
| `ChildGate` | FAM-I2 | Minutes used plus reserved on a day never exceed that day's limit |
| `ChildGate` | FAM-I3 | One lease at most, granted only with consent, no safety block and minutes left; a block clears only by a guardian's acknowledgement |
| Gate and every child-data writer | FAM-P1 | Nothing about a child is written after the revocation or deletion commits, except the closing of open lessons |
| Gate, processor registry, outbound adapters | FAM-P2 | A child's data reaches only the processors, countries and purposes the guardian was shown and accepted |

Proofs and evidence: [invariants.md](./invariants.md). FAM-2026-12-02 extends FAM-I1 (the `group_session` scope), FAM-I2 and FAM-I3 (the
class lease and class minutes), FAM-P1 (class writes and the participant's release) and FAM-P2 (class purposes and the tokens of every
child a track may carry) without a new id; each keeps its id and gains a conjunct, a strengthening or a step in its proof, and
evidence (invariants.md).

### Decisions in force

| Label | Decision | Why (and the alternatives rejected) |
|---|---|---|
| FAM-D1 | Pseudonymous child profile: nickname, age band, optional interests from a fixed list; no birth date, surname, photo, school or location | Data minimization (constitution I) |
| FAM-D2 | Scopes `core` (required), `audio` (off by default), `research` (pilot only, with the child's assent), `vision` (off by default; only where `010-vision`'s gate is open, never in the pilot build) | Each use of data is consented separately and can be withdrawn separately |
| FAM-D3 | **The one exception to one aggregate per transaction**: the child gate is written in the same transaction as (i) `SessionStarted` (lease, reservation), (ii) `ResponseRecorded(Unsafe)` (safety block), (iii) `SessionClosed` (release, ledger); every other child-data write takes the gate's share lock only | Consent, safety blocks and one-lesson-at-a-time need linearizable checks; eventual consistency leaves a window in which a revoked or blocked child gets a lesson (FAM-P1's and SAF-P1's CTIs). The rows are per child, so contention is nil |
| FAM-D4 | Deletion sets the gate to `Deleted` at once; a purge job removes the child's rows from every schema within 7 days; a deleted `ChildId` is never reused | Immediate cut-off; a bounded purge; redeliveries cannot resurrect data (LRN-P1) |
| FAM-D5 | Guardian verification through an adapter behind an anti-corruption layer, by jurisdiction: in Korea, the legal representative's consent confirmed under PIPA Article 22-2 by a method of its Enforcement Decree: for the pilot's families, whom Ark Academy knows, a signed consent form collected through Ark Academy (a written method) with a confirmation in the app; before any wider launch, a Korean mobile identity-verification service; both conditional on the legal review (FAM-Q3); in the US, a COPPA verifiable-parental-consent vendor (amended FAM-2026-11-27 b, c: the owner's decision of 2026-11-27; the wider launch's provider FAM-Q1) | The pilot is in Korea (`008` OUT-D3) with 40 families Ark Academy already knows, so a signed form is practical and auditable; families Ark Academy does not know need an identity check; the domain keeps only a `vpcRef` whatever the method |
| FAM-D6 | Daily limit default 20 minutes (10–60), changes apply from the next local day; minimum 3 minutes to start (amended FAM-2026-11-28: `SetDailyLimit` captures the day's own limit before the setting changes, so a change made before the day's first lesson also waits for the next day) | A captured daily limit keeps the ledger's invariant simple; short lessons for five-year-olds; the model applied such a change the same day, which FR-FAM-5 does not say |
| FAM-D7 | A safety block is cleared only by a guardian's acknowledgement in the portal | A guardian must know before the child talks to the tutor again |
| FAM-D8 | Retention (proposed, pending legal review under Korean law, FAM-Q3): redacted transcripts 90 days after the lesson (longer only under the research scope, per the pilot protocol); raw audio only with the `audio` scope, 30 days; safety incident records per legal advice; camera frames never (VIS-I2) | Minimization with enough history for quality review and the pilot |
| FAM-D11 | The processor registry: immutable, content-addressed entries (processor, legal entity, country or region, endpoint, purpose, data categories); the consent records the accepted entry hashes; a new or changed entry needs re-consent; every outbound adapter checks `GateToken.permits` (FAM-P2) | PIPA requires prior notice of transfers abroad (Article 28-8) and the strategy relies on several partners (speech, group audio, vision, models): each is a processor, and none may receive a child's data the guardian did not accept |
| FAM-D12 | The AI notice (FR-FAM-9) in the consent flow and the portal, in Korean for Korean families | Korea's AI Basic Act (in force since 2026-01-22) requires telling users in advance that a service uses generative AI; it is also simply honest (`001` FR-TUT-18) |
| FAM-D13 | No payment processing in the product: paid continuation is billed by Ark Academy's existing billing; the product records only the entitlement | No card data, no payment provider to integrate for a pilot; the willingness-to-pay test of `008` uses Ark Academy's real offer (OUT-D12) |
| FAM-D14 | The revocation handler ends every lesson whose lease records an older consent epoch than the change it is handling, for a revocation, a deletion and an update alike; a lesson that started after the change is left alone (as built, FAM-2026-11-28) | A lesson started under one epoch cannot write under another (FAM-P1 S1), so it is doomed as soon as consent changes; a stale redelivery must not end a lesson that began after it |
| FAM-D15 | A processor entry's identity is the SHA-256 of its content (endpoints and data categories as sets); a purpose names the one consent scope it needs (`lesson` and `guardian-notice`: `core`; `audio-review`: `audio`; `research`; `vision`), and a purpose that is not listed is refused (as built, FAM-2026-11-28) | `permits(entry, purpose)` must fail closed, and an entry that changes in any field must be a different entry (FAM-P2 S1) |
| FAM-D16 | The family's local day is the calendar day at UTC+09:00 (as built, FAM-2026-11-28) | The pilot is Korea only (FAM-Q2) and Korea keeps no daylight saving time; a household time zone comes with the first family outside Korea |
| FAM-D27 | **The `group_session` scope** (FAM-2026-12-02, built): a fifth scope beside `core`, `audio`, `research` and `vision`. It is separate (granting `core` never grants it, and no default, no purpose list and no other command adds it: the scope set after a consent command is exactly the one the guardian chose), optional and off by default, revocable on its own, and needs `core`. It covers the child's voice being heard, transcribed for the class's own turns and answered in a live class that Lumi facilitates, and the class purposes of FAM-D32. Its wording and the classmate notice are drafts and the owner's (FAM-Q13). Granting or removing it is a consent event (epoch + 1, FAM-I1 (c)) | A class means other children hear and are heard; each use of a child's data is consented separately (FAM-D2, constitution I); folding it into `core` would let a lesson consent cover a class and a conference processor nobody showed the guardian. Rejected: a per-class consent (a guardian cannot be asked for every class; the scope's removal is the per-class opt-out) |
| FAM-D28 | **The class lease and class minutes** (built): `lease` gains a `kind ∈ {lesson, class}` and a class lease names a `classSessionId`. It is the same single slot, so a child is never in a lesson and a class at once, and `AcquireLease(kind = class)` needs `Granted ∧ core ∧ group_session ∧ blocks = ∅ ∧ lease = ⊥` and at least 180 s of class minutes left. Class minutes are a second pair in each day's ledger entry (`classLimit`, `classUsed`), captured and reserved exactly as FAM-I2 does for lessons, so a class never charges a lesson's minutes and the reverse. The guardian's class limit is a setting that applies from the next local day, like FAM-D6; the proposed default, range and whether class and lesson minutes should share one limit are the owner's (FAM-Q12). A child who reaches the class limit leaves the eligible roster and stays in the call with the teacher; a class never ends because one child's minutes ended | One place at a time keeps FAM-I3's single lease; a 45-minute class cannot be charged to a 20-minute daily limit (FAM-D6), and the guardian still sees group time in the ledger; a reservation, not a mere record, keeps FAM-I2's argument unchanged. Rejected: counting class time against the lesson limit (a class would exhaust the limit before the first lesson), and no limit (the guardian's control would end at the class door) |
| FAM-D29 | **The class gate** (built): `011` reads, per child of its roster, `check_for_class(tx, child_id, class_session_id, epoch_at_join)` (share lock): it succeeds iff `Granted ∧ core ∧ group_session ∈ scopes ∧ lease = this class session ∧ epoch = epoch_at_join`, and returns a `GateToken` for that child. Every row `011` writes that names a child (an invitation, a turn, a participation minute, evidence) is written in a transaction that holds that child's token (FAM-P1 S1); a row naming several children takes the share locks in ascending `ChildId` order. A `family.consent` or `family.deletion` message older than a child's class lease makes this context call `ClassParticipation.remove(child_id, class_session_id, "ConsentRevoked")`, which `011` implements: the child leaves the floor and the roster and the lease is released, and the class goes on (the lesson's `EndSession` of FAM-D14, for a participant and not for the class). An unsafe class utterance attributed to a child is the third co-transaction of FAM-D3 (ii) in a class: the block, the class store's `UnsafeUtteranceRecorded` and the outbox row commit together (`005` SAF-P1 S5). An update of an unrelated scope also raises the epoch and so also removes the child from a running class: conservative, as FAM-D14 is | Revocation must cut a child off from the class at once without punishing the other children; the class store holds participation rows that are child data like a lesson's. Rejected: ending the class on any change (one guardian's click would end the lesson of twenty children), and a check once per class (FAM-P1's CTI) |
| FAM-D30 | **Guests, siblings and adults** (built as the rule and its checks): a person who has no consent record gets no record: no child profile is ever created for a guest (FAM-D1 needs a guardian), nothing is credited to them, and no transcript of their words is stored. A sibling on a shared device is a guest unless they have a profile and their own `group_session`: one child's consent never extends to the person beside them, and a device track names a household, not a person (`006-voice` attribution). An adult's incidental voice (a parent beside the child) is likewise unrecorded. What the safety path may do with an unattributed or guest utterance (a transient check that keeps no text) and what the classmate notice must say are the owner's with counsel (FAM-Q13) | PIPA applies to every child heard, and consent here is per child; unconsented voices are dropped at the edge (analysis section 9). Rejected: a "guest profile" (a record about a person nobody consented for) |
| FAM-D31 | **The teacher is an operator, not a guardian** (built as the port, the refusals and the roster row): the teacher (Ark Academy staff) runs one or more classes through `011`'s teacher console under an operator account that is not a household's. They can pause, skip, take over and end a class and remove a child from it (FAC); they cannot grant, update or revoke consent, acknowledge a safety block (FAM-D7 stays the guardian's alone: a teacher's alert is not that acknowledgement), start a lesson for a child, or read a household, a guardian's contact, the consent evidence, the ledger or any progress. The console shows a roster row of nickname, present, eligible for Lumi, and the floor. An operator's scope is a class's (`ClassScope`, `009-platform`), never a child's or a household's. Who the teacher is in the data model, how an operator signs in and whether the teacher's voice, which Lumi also hears, needs an employment notice are the owner's (FAM-Q14) | The teacher's authority is over the room, not over the family's records; mixing the two would let a staff account read or change what only a guardian may |
| FAM-D32 | **Class purposes and transfers** (built): the registry's purposes gain `class-transport` (the conference platform), `class-speech` (recognition of a track) and `class-diarization` (separating speakers on a shared track) and `class-model` (the model gateway on a class utterance: the facilitator's words and the guard's classifier, `005` SAF-D23), each needing the one scope `group_session` (FAM-D15's rule: a purpose names one scope; `permits` still refuses a purpose it does not know). A transfer of a class track is made under the token of **every** child whose voice the track may carry (the room device's roster assignment, which the teacher confirms): it is sent only if every one of those tokens permits the entry and the purpose (`permits_all`); a track that may carry a guest's voice or a non-permitting child's is not sent. No registry entry exists for these purposes until the owner publishes the disclosure (FAM-Q12 is the open question; the build ships the purposes, the check and fakes) | FAM-P2's P is about a child's data, and a shared microphone carries several children's; checking one token would send a sibling's voice under another child's consent (the CTI added to FAM-P2). Rejected: checking the device owner's token only |
| FAM-D33 | **As built, FAM-2026-12-02 b** (what the build taught; each refines FAM-D27 to FAM-D32 and weakens none): (1) *the ledger's pairs*: a `LedgerDay` is `(day, limit_s, used_s, class_limit_s, class_used_s)` with each limit `None` until its pair is first used or its setting first changed, so a day made by a class has no lesson limit; `AcquireLease` and the two `Set…Limit` commands capture only their own pair; the oracle found that a day with an entry but no captured lesson limit must still capture it when `SetDailyLimit` runs (a defect of the first draft). (2) *the class limit's values*: `DEFAULT_CLASS_LIMIT_S` 60 minutes, range 15 to 120 minutes, step 15 in the portal, are a marked proposal (FAM-Q12), constants in `child_gate.py` and `http_portal_routes.py`. (3) *several children in one transaction*: PostgreSQL shows a transaction one child's rows (forced row-level security), so `GateService.class_tokens` and `holder_tokens` move the transaction through each child's scope in ascending id order (`ChangesScope.use_scope`: `set_config('app.child_id', …, true)`), and the share locks taken stay until the transaction ends; a refusal stops the row at the first child that refuses. (4) *lease kinds*: `check_for_commit` refuses a class lease and `check_for_class` a lesson lease (`not-lease-holder`), `ReleaseLease` closes either, and `lease-held` is the answer to a start of either kind while a lease of either kind is held. (5) *class purposes*: `ProcessorGuard.call_all` refuses a purpose that is not a class purpose, so a class track is never sent under a lesson's consent; `permits_all` itself is general. (6) *the roster*: `ClassRosterGate.eligibility(tx, child_id, day, class_session_id=None)` reads without a lock and adds the reason `in-another-class`; `RosterRow` (nickname, present, eligible, has_floor) drops the reason, so a teacher learns of no safety block or guardian's choice. (7) *operators*: `Database.begin` refuses an operator's or a class's scope (`ScopeError`) in both implementations, the operator module imports no household, consent or ledger code, and `operator_may` allows only pause, skip, take-over, end-class and remove-child. (8) *shared kernel*: `shared.scope` gains `OperatorScope`, `ClassScope` and `require_child_scope`, `shared.ids` gains `ClassId` and `OperatorId` (with `009-platform`). (9) *the migration*: `0002_family_group.sql` adds columns and constraints and no table, the lease kind's two CHECKs are `NOT VALID` (no lease outside throwaway databases has no kind), and the forced row-level security of 0001 covers the new columns unchanged. (10) *the consent flow* offers `group_session` unless a deployment turns it off (`ConsentPolicy.group_session_offered`); the request carries exactly the scopes the guardian chose. | Each is a consequence of building the decisions above over the real ports, the real forced row-level security and the portal's existing guards |

Technical decisions FAM-D9, FAM-D10 and FAM-D17 to FAM-D26 are in [plan.md](./plan.md) (FAM-D19 to FAM-D26 are the parent portal's).

### Success criteria and measurements

- **SC-FAM-1**: zero child-data writes after a revocation or deletion (nightly audit of commit times against gate
  history; integration race tests).
- **SC-FAM-2**: deletion purges complete within 7 days, 100 % (audit).
- **SC-FAM-4** (built as `audit_class_cutoff`; the nightly job's reader of the class store is T090): zero class-store rows naming a child after that child's `group_session` was removed, consent revoked or
  deletion committed, except the removal event itself (the nightly audit of FAM-I1's log against the class store; GS-GRP-06).
- **SC-FAM-5** (built as `ProcessorGuard.call_all` and `audit_class_entries`): zero transfers of a class track to a processor without a permitting token for every child the track may
  carry (a recording fake processor in every group scenario of `007`).
- **SC-FAM-3**: every invariant above has its proof and evidence; mutmut ≥ 90 % on `family/domain`.

## 4. Open questions and pending owner decisions

- **FAM-Q1**: the guardian-verification method and provider for Korea · answered for the pilot by the owner (2026-11-27):
  a signed consent form collected through Ark Academy with a confirmation in the app (FAM-D5), if counsel confirms that it
  satisfies Article 22-2 (FAM-Q3); still open: the mobile identity-verification provider before a wider launch, and the US
  vendor if US families join later · owner with legal advice · blocks the pilot gate only through FAM-Q3.
- **FAM-Q2**: jurisdictions for the pilot · answered by the owner's strategy and confirmed by the owner (2026-11-27): Korea
  only, families of Ark Academy; the US is not in the MVP.
- **FAM-Q3**: legal review under Korean law: PIPA (including the 2026 amendments) for a child under 14 (Article 22-2),
  transfers abroad (Article 28-8) to the processors of FAM-D11, retention (FAM-D8), data processing agreements with every
  partner (models, speech, the Korean research partner, Nuance Lab); the AI Basic Act's notice duty and whether a tutor's
  learning checks fall under its high-impact category for "evaluation of students" (the statutory text names schools
  under the Framework Act on Education); COPPA only if US families join · owner; counsel to be engaged in the week of
  2026-11-30 with the questions of `docs/mvp-proposal.md` section 8 (the owner's decision of 2026-11-27), answers due by
  2027-01-04 · blocks the pilot gate.
- **FAM-Q4**: where the child's data is stored and processed · answered by the owner (2026-11-27), conditional on the
  legal review (FAM-Q3): storage in Korea (`009-platform` PLT-D10); model inference in the US on the Claude API under zero
  data retention, listed in the disclosure as a transfer abroad (`009-platform` PLT-D11); speech processed in Korea where a
  vendor of equal measured quality offers it (`006-voice` VOX-D3); a cloud platform's Korean region for the models if
  counsel rejects the transfer · owner with legal advice · blocks the disclosure text until counsel answers.

- **FAM-Q5**: the fixed list of interests that a child profile may hold (FR-FAM-1) · the lead educator · blocks nothing: eight neutral
  topics (animals, colors, music, numbers, shapes, sports, stories, vehicles) stand in, and the list is configuration, not code.
- **FAM-Q6**: how Ark Academy's records of signed consent forms reach the verification adapter (their format, their delivery,
  and how a form is bound to a guardian's account and a child) · owner with Ark Academy · blocks the real adapter (T031), not
  the port, which has a fake.
- **FAM-Q7**: what survives a purge on the gate: the tombstone (consent status, epoch, the child id that is never reused) and the
  gate's change log, which holds consent events with their `vpcRef` and no child's name, voice or words; whether the consent
  evidence should outlive the child's data is a question of retention and of proof, for counsel (FAM-Q3) · owner with legal
  advice · the code keeps both until counsel answers (`_on_purged`, one function).
- **FAM-Q8**: the roles of two jobs that read across children: the platform's outbox relay (it claims and marks the rows of every
  context's outbox, `family.outbox` included, which has no child column and so no policy; the rows carry pseudonymous ids and codes
  and the application's role may change only `done_at`) and the nightly audits (T090: they read the gate's change log and the
  commit times of every child's rows) · `009-platform`, which owns the registry of roles (`domain/roles.py`) · blocks nothing
  built: a relay role would let the outbox be scoped, and an auditor role would keep the audits from asking the notifier or the
  purge for a read that is not theirs.
- **FAM-Q9**: how a guardian signs in for real: the method and the vendor (the same verification as FAM-D5's, or an account of the
  product's own), the length of a session, whether consent and deletion ask the guardian to prove who they are again, lockout after
  failed attempts, and how a second guardian of a household is invited · owner with legal advice (FAM-Q3) · blocks the production
  profile only: the portal takes a `GuardianAuthenticator`, a production profile refuses to start with the development fake (FAM-D20),
  and until the owner decides the only authenticator is the fake that a development server and the tests use.
- **FAM-Q10**: how a lesson starts from the portal: what `001-tutoring` offers a guardian's screen (`LessonStarter.start`) and how the
  child's tablet joins the lesson that was started (the talk screen's session credential reaches it in the address' fragment, VOX-Q8);
  the portal's start and stop buttons call the port and a scripted stub stands in for `001` · `001-tutoring` with the owner · blocks
  nothing built.
- **FAM-Q11**: a native Korean reader's review of the portal's own words (its buttons, labels, errors and plain states: the web client's
  message catalog, which holds no legal wording) · the owner and Ark Academy's lead educator · blocks nothing: the Korean is
  provisional, like the report wording of `002` LRN-Q2, and it is one file (`web/src/portal/i18n/messages.ts`).

- **FAM-Q12**: the processor disclosure for the conference platform and the diarization processor (which platform Ark's classes run
  on, which diarization vendor, in which country, for what purposes, with what retention), the class limit's default, range and
  whether it shares the daily limit, and the class purposes' registry entries · the owner (the disclosure shown to guardians is the
  owner's to change, AGENTS.md; publishing it is owner-only) with counsel (FAM-Q3) · blocks any real class and any registry entry for
  `class-*`, not the build: the purposes, the `permits_all` check and the fakes are built without entries.
- **FAM-Q13**: the wording of the `group_session` scope and of the classmate notice (what a child in a class is told about the other
  children hearing and being heard), the treatment of a guest's, a sibling's and a parent's incidental voice (dropped at the edge, or
  a transient safety check that keeps nothing), and whether PIPA needs a guardian's notice for the classmates of a child · the owner
  with counsel (FAM-Q3) · blocks any real class; every such text is a marked draft until then (FAM-D22's mechanism).
- **FAM-Q14**: the teacher in the data model and the law: whether the operator directory is Ark's own records read through an
  anti-corruption layer or accounts of this product, how an operator signs in, whether the teacher's voice (heard by Lumi and by
  the processors) needs an employment notice and consent, and what the teacher may see of a child beyond the roster row · the owner
  with Ark Academy and counsel · blocks any real class, not the build (the operator port has a fake).

## 5. History (newest first)

- **2026-12-02** · FAM-2026-12-02 b the class extension built · the owner's instruction of 2026-12-02 ("implement ALL autonomously") · tests first,
  with the Invariant Evidence Standard: `child_gate.py` (`group_session`, `LeaseKind`, the class pair of the ledger, `SetClassLimit`,
  `check_for_class`), `GateService` (`acquire_class_lease`, `check_for_class`, `class_tokens`, `holder_tokens`, `holders_gate`,
  `eligibility`), `RevocationHandler` (`ClassParticipation.remove`), `contracts` (`classes.py`, the class purposes, `permits_all`,
  `call_all`, `MultiAudioGate`, `MultiChildGate`, `RosterRow`), the operator module, the audits (`audit_class_cutoff`,
  `audit_class_entries`), `0002_family_group.sql`, the codec and the PostgreSQL storage, the consent flow's offer, the portal (the
  `group` object, `PUT /children/{id}/class-limit`, three marked draft texts) and the web screens (the scope with the classmate notice
  and the class companies' note, the child page's group panel, the class limit beside the daily limit, a chip on the household page);
  `shared.scope` and `shared.ids` gain the operator's and the class's types (reported to `009-platform`, which uses them); FAM-I1 (e)
  (f), FAM-I2's class pair and S1', FAM-I3's kinds, FAM-P1 (a') (b') S1 S4 and FAM-P2 S6 have their property suites, unit and
  integration evidence on memory and PostgreSQL, and the 13 curated mutants `FAM-I1/mu-4`…`mu-6`, `FAM-I2/mu-4`, `mu-5`, `FAM-I3/mu-4`,
  `mu-5`, `FAM-P1/mu-4`…`mu-6`, `FAM-P2/mu-5`…`mu-7`, all killed by the property suites alone; defects found by the evidence: a lesson
  limit not captured on a day that only a class had made (the ledger oracle), a class track that a lesson's purpose would have let
  through (the track oracle: `call_all` now refuses it), and the revocation handler's class branch needing its participation wired
  (`LookupError`, redelivered); FAM-D33 records what the build changed; decisions FAM-D27 to FAM-D32 and FR-FAM-11 to FR-FAM-15 built;
  FAM-Q12 to FAM-Q14 stay open and owner-only; nothing reaches a real child, a partner, a price or the processor disclosure (the three
  portal texts are drafts, and a production profile refuses to serve while any is) · built (tasks T100 to T108; T109 is the owner's)

- **2026-12-02** · FAM-2026-12-02 the group-session scope, the class lease and the teacher role · the owner's instruction of
  2026-12-02 ("draft that analysis and implement ALL autonomously"), recorded in `docs/group-facilitation-analysis.md` as the approval
  of `011-facilitation` and of the amendments of section 4 of that analysis (the new context, `docs/mvp-proposal.md` open decision 1
  reversed, VOX-D11 and the constitution's VII restated in constitution 1.2.0; the real-class gate stays the owner's) · this context:
  consent scope `group_session` (FAM-D27); the class lease and class minutes in the daily ledger (FAM-D28); the per-child class gate and
  the participant's release (FAM-D29); the rule for guests, siblings and adults (FAM-D30); the teacher as a class operator, not a
  guardian (FAM-D31); the class purposes and the transfer of a mixed track under the tokens of every child it may carry (FAM-D32);
  FAM-I1 (a sixth conjunct and the explicit-scope rule), FAM-I2 and FAM-I3 (class lease and minutes), FAM-P1 (class writes, S1 and S4
  extended) and FAM-P2 (class purposes, a new CTI and S6) extended with their proofs and evidence plans, no id added and nothing
  weakened; FR-FAM-11 to FR-FAM-15, scenarios 9 to 11, SC-FAM-4 and SC-FAM-5; mirror relation with `011-facilitation` and a note in the
  `006-voice` row. Not decided here, and owner-only: the processor disclosure for the conference and diarization processors, the
  wording of the scope and the classmate notice, the class limit's values, the teacher's place in the data model and any real class
  (FAM-Q12 to FAM-Q14) · proposed (no code; tasks T100 to T109)

- **2026-11-29** · FAM-2026-11-29 c the evidence of forced row-level security completed · the coordinator's request of 2026-11-29 (the work of
  FAM-2026-11-29 went on after a restart stopped it) · the probes were tried on mutants made from the migration's own text
  (`tests/integration/family/rls_sweep.py`: every statement after the marker dropped, opened, swapped, narrowed or widened, 255 mutants;
  `FAMILY_RLS_SWEEP=all` runs them all, one of each kind runs by default) and an earlier draft of the generator left 57 that no probe noticed
  and no argument made equivalent: a `TRUNCATE`, `REFERENCES` or `TRIGGER` privilege added to any role on any table (42; `TRUNCATE` ignores
  row-level security and the append-only triggers of `gate_log` and `consent_records` are row triggers, so such a grant would have wiped the
  evidence), the outbox's sequence taken from the application, a policy reading `current_setting` without `missing_ok` (10: it fails on a
  connection that never served a scope, where it must show nothing), the household policy without its guard against a setting that was
  reset (a member list can hold an empty id), `REVOKE ... FROM PUBLIC` under database defaults that open every new table, the child's own
  profile policy widened from reading to every command (a child's scope could then rename itself or give itself another household, and the
  notifier would reach the guardians of strangers), and the child's delete policy made PUBLIC's (the owner could delete under a scope). All
  were gaps of the tests and none a defect of the migration's behaviour, so: three probes (a session that never served a scope, a setting
  that was reset, membership), the privilege probe compares every table privilege, the schema, the sequence and the column grants with a
  written contract, the write probe has the child's own profile, the owner probe writes and the fresh session runs updates and deletes, a
  probe that raises reports instead of stopping the others, and the migration under permissive defaults has its own tests; one tightening:
  `arkacademy_notifier` reads two columns of a gate (`child_id`, `consent`) by a column-level grant and not the whole row (the code read only
  the consent status since FAM-2026-11-29: now the database says so); `tests/mutants/FAM-P2/mu-3.patch` regenerated (it no longer applied:
  `contracts/processors.py` had lost its trailing blank line), the 16 curated mutants are KILLED again; `0001_family.sql` amended in place
  once more (it is still applied to no database but throwaway ones); T049 (a narrower read for the notifier) · done; no invariant changed,
  no application or domain code changed (so no new mutation run: the scores of FAM-2026-11-29 stand)

- **2026-11-29** · FAM-2026-11-29 b the parent portal (T036, and `002`'s T041) · the coordinator's request of 2026-11-29: the
  guardian-facing web app and its HTTP API, in Korean first and English second, over the finished services of this context and
  `002`'s guardian report. A first backend (the adapter modules `http_portal*.py` and the tests of the authenticator and of the
  texts) was written by a session that a restart cancelled; it was left out of the commit of the other work because this rule
  was not met for it, and this entry, the decisions FAM-D19 to FAM-D26, the questions FAM-Q9 to FAM-Q11 and the tasks T036a to
  T036d are that rule met. Nothing here contacts a guardian, shows a price, or writes the processor disclosure or a consent text:
  the Korean consent texts and the AI notice are drafts of the owner's to replace (FAM-Q3, FAM-Q6), each marked as a draft in the
  code and on every screen, and the portal refuses to serve a production profile while one is in the catalog (FAM-D22) · built:
  the API (`adapters/http_portal*.py`: the guards, 20 routes under `/api/` and `/healthz`, closed bodies, the configuration check, the
  authenticator port with its fake, the legal-text catalog), the screens (`web/portal.html`, `web/src/portal/`: sign-in, household, child
  profile, consent with the disclosure and the draft markers, daily limit, start and stop, safety acknowledgement, deletion with a typed
  confirmation, progress; Korean first, English second) and their evidence (the counts are in plan.md). Defects found by building, none
  an invariant's: (1) a body that arrives in pieces over the limit was answered `400`, because FastAPI turns an exception raised while it
  reads the body into one, so the limit is enforced by reading the body in the middleware; (2) a nickname is free text and could hold a
  phone number or an e-mail address, so FAM-D25; (3) a change that carried only nulls counted as a change; (4) a configuration could
  offer the scope `vision`, for which the portal has no words (and which is the owner's to open): the wiring check refuses any scope
  that the screen cannot word, and one that leaves out `core`; (5) a screen that loads in another language showed the report it had, with
  the new language's dates, for one render, so the loader derives `loading` in the render in which its inputs change; (6) the talk
  screen's own hygiene scan read every file under `web/src/` and would have failed on the portal's `fetch`: it is scoped to the talk
  screen's sources and the portal has a scan of its own; (7) a child that is not found offered to try again, and now offers the way
  home. The family service methods that the portal needed and the application does not offer (a guardian's read of a child's gate, the
  daily limit, the start of a lesson) are Protocols in the adapter, and `GuardianGateAccess` implements the first two over the public
  parts of the context (FAM-D23); the third is `001`'s (FAM-Q10, T036d)

- **2026-11-29** · FAM-2026-11-29 forced row-level security on the child-data tables · the coordinator's request of 2026-11-29: the
  platform's migration lint (`009-platform` T014) found the ten child-data tables of `0001_family.sql` without row-level security and
  listed them as known gaps (`rls.py`), against PLT-P2 S2 and constitution principle I · `0001_family.sql` amended
  in place (it had been applied to no database but throwaway ones, and a second migration would leave the tables unprotected between the
  two, which the platform's lint refuses once its known gaps are dropped: a fresh `migrate` with none is refused at `family:1`):
  enabled and forced on `households` and the ten tables, policies tied to the scope, grants to the platform's roles and no role created,
  FAM-D18 (every transaction runs as a role and in a scope; the household's members are named on the household's own row because
  PostgreSQL refuses a policy that reads its own table; the cross-child roles only read), the storage ports and use cases take the
  scope and the role (`Database.begin(scope=…, role=…)`, `application/identity.py`), reads that had no transaction take one, the
  nightly re-consent scan and the purge list as their cross-child role and write in each child's scope, the notifier reads a
  gate's consent status and not its ledger and log (`GateRows.consent_of`), and the PostgreSQL integration suite runs as a login that is
  no superuser; FAM-Q8 (the roles of the relay and of the audits) · done; the ten entries of the platform's known-gap list can go
  (`stale-exemption`); no invariant changed, FAM-P1's assumption A2 restated under row-level security (invariants.md)

- **2026-11-28** · FAM-2026-11-28 b the enforcement of FAM-P2 S3 and `001`'s port · the coordinating session, from the build's
  report · S3 ("no adapter method takes child data without a `GateToken`") is about parameters, which an import contract
  cannot see: its evidence is the static scan of every context's adapters, not an `.importlinter` entry (invariants.md S3 and the
  integration line reworded; T042 done; the swaps of the stand-ins are T044); `001`'s `contracts/ports.md` now lists
  `check_for_commit` with `consent_epoch_at_start` (TUT-2026-11-28) · done

- **2026-11-28** · FAM-2026-11-28 the gate, the consent flow and their evidence built · the build brief of 2026-11-28 (implement, tests
  first, every task of this context that can be built and verified without PostgreSQL, a key or a person) · the `ChildGate` and
  `Household` domain, the contracts, the use cases, an in-memory reference implementation and the PostgreSQL storage (T040; the gate token also says
which consent status it was read in, for `002`); the evidence of FAM-I1 to FAM-P2
  (property tests `pt-init`, `pt-step`, `pt-trace`, unit, integration, 16 curated mutants killed, mutation scores in plan.md).
  Defects of the spec found and amended: (1) FAM-I2's proof said P was inductive; a Hypothesis search over states that satisfy P
  alone found a counterexample to induction (a lease of 601 s on a day whose limit was never captured, then `SetDailyLimit(600)`),
  so FAM-I2 gains the CTI and the strengthening S1, J = P ∧ S1, and its `pt-step` tests generate exactly J (a strengthening, no
  invariant weakened); (2) FR-FAM-5 said a changed limit applies from the next local day, but the model
  applied a change made before the day's first lesson the same day: `SetDailyLimit` now captures the day's own limit first
  (FAM-D6); (3) `001`'s `ChildGatePort.check_for_commit` lacks the consent epoch the lesson started under, which the model
  needs (`epochAtStart`): the contract here takes it, and `001`'s contracts/ports.md is to follow (reported, not edited); (4)
  FAM-I3 (c) did not mention the purge, which clears the blocks of a deleted child, and FAM-I1's proof said that every command
  fails after `Deleted` although the closing of an open lesson and the purge must not (clarified in invariants.md). Decisions
  FAM-D14 to FAM-D16 and open questions FAM-Q5 to FAM-Q7 added; the shape of the model's refinements is in invariants.md ("As
  built"). Found in another context and reported, not changed: `010-vision`'s partner client takes a frame without a token
  (FAM-P2 S3) · implemented (the gate, consent, guardianship, re-consent, revocation, deletion and purge, safety
  acknowledgement and entitlement over in-memory and PostgreSQL storage; the portal, the Korean texts and the real
  verification are not)
- **2026-11-27** · FAM-2026-11-27 c the owner's decisions · owner's decision (2026-11-27): "accept your recommendations"
  (the recommendations for section 8 of `docs/mvp-proposal.md`) · guardian verification for the pilot by a signed consent
  form collected through Ark Academy with a confirmation in the app, and a mobile identity-verification service before a
  wider launch, both conditional on the legal review (FAM-D5 amended, FAM-Q1); Korea only (FAM-Q2 confirmed); storage in
  Korea, model inference in the US and disclosed, speech in Korea where quality is equal (FAM-Q4); the legal review starts
  in the week of 2026-11-30, answers due by 2027-01-04 (FAM-Q3) · proposed (no code)
- **2026-11-27** · FAM-2026-11-27 b the owner's strategy analysis · owner request (2026-11-27): "improve ALL your SpecKit
  artifacts and analysis accordingly", with "GTM Strategy (Korea)" and the analysis' "children's voices, videos and
  behavioral data require particularly careful safeguards" and "partner dependency" · the pilot's jurisdiction is Korea
  (FAM-D5 amended, FAM-Q1 to FAM-Q4); the `vision` scope (FAM-D2); the processor registry and disclosure with new FAM-P2
  and its proof and evidence (FAM-D11); the AI notice (FAM-D12); entitlement without payment processing (FAM-D13);
  FR-FAM-8 to FR-FAM-10; relation to `010-vision` · proposed (no code)
- **2026-11-27** · FAM-2026-11-27 context created · owner request (2026-11-27), as for `001-tutoring` · boundary, model,
  invariants FAM-I1 to FAM-I3 and FAM-P1 with their proofs and evidence, decisions FAM-D1 to FAM-D10 · proposed (no code)
