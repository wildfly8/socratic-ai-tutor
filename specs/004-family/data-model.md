# Data model: Family and consent

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Plan**: [plan.md](./plan.md) · **Last amended**: 2026-12-03 (FAM-2026-12-03 b: created for the redefinition for older learners; the tables of the earlier design are described as they are, with the planned changes marked)

This is the model that the proofs of [invariants.md](./invariants.md) are about, and the tables that hold it. The state and the commands of the gate are in the head of invariants.md ("The model") and are not repeated; this file gives the values, the account, the events and the tables. The code and the migration still follow the earlier design (a learner of 4 to 6); every difference is marked **planned** and is a task of plan.md "As planned". **The code identifiers `child_*` (`ChildId`, `ChildProfile`, `ChildGate`, the `children` and `child_gate` tables, `child_id` columns) were renamed `learner_*` by the mechanical rename of 2026-12-06** (plan.md step 6, T136); this file says *learner* in prose and in code font alike.

## 1. Values

| Value | Definition |
|---|---|
| `LearnerId` (`LearnerId`) | An opaque pseudonymous id; `001` and `002` call it the learner id; a deleted id is never reused (FAM-D4) |
| `GuardianId`, `AccountId` (`HouseholdId`) | Opaque ids |
| `AgeBand` | `minor` (13 to 17) or `adult` (18 and over), declared at enrolment and fixed on an account (FAM-D34, FAM-D36). A declared age under 13 is not a value: enrolment refuses it and stores nothing. **Planned**; today the profile holds 4, 5 or 6 |
| `Jurisdiction` | An ISO 3166-1 country code, with an ISO 3166-2 subdivision where the law differs inside the country; declared and never verified; usable only if the deployment's configuration admits it, with the record of its legal review (FAM-D34). **Planned** |
| `TimeZone` | An IANA zone name, declared; UTC when none. It gives the learner's local day (FAM-D37) and is not part of the gate. **Planned** |
| `Nickname` | A text of at most 40 characters after NFC normalisation and trimming, with no control character and no look of a contact detail (FAM-D25); personal data (`shared.learnerdata`), never in a log line |
| `Contact` | A notice channel and an address of at most 254 characters, for a guardian and, as their own, for an adult learner; a minor has none; personal data, encrypted at rest, never in telemetry |
| `Party` | `guardian(g)` (a `GuardianScope` that covers the learner) or `self` (the learner's own `LearnerScope`); the kind is what the gate's guards read (FAM-D35). **Planned** |
| `Scope` | `core`, `audio`, `research`, `vision` (FAM-D2) |
| `EvidenceRef` (`vpcRef`) | A short id of a consent evidence record: for a minor the guardian's verification, for an adult the learner's own consent in an authenticated session (FAM-D5) |
| `EntryHash` | The SHA-256 of a processor entry's content (FAM-D15) |
| `Day` | The learner's local calendar date, passed to the gate by the application (FAM-D37) |

## 2. The account (`Household`)

`Account = (accountId, guardians, learners)`, with these rules, checked by the aggregate's commands (**planned**; the earlier rule was only "a learner needs a guardian"):

- **AC1** a guardian and a learner appear once in an account.
- **AC2** an adult's account holds exactly one learner, an adult, and no guardian; a minor's account holds one or more learners, all minors, and at least one guardian (FR-FAM-14). The two kinds are never mixed: a parent who is also a learner has their own adult account, so that one learner's data never reaches another (PLT-P2).
- **AC3** a learner's band and jurisdiction are written at enrolment and never change (FAM-D36); the nickname and the time zone may be updated.
- **AC4** `scope_of(guardian)` is `GuardianScope(guardian, the minors of the account)`; an adult's account issues no guardian scope. A learner's own scope is `LearnerScope(learnerId)`, issued from the account as it is now when the learner signs in (FAM-D35).

Commands (each answers the new account or a rejection): `EnrolAdult(profile, contact)`, `EnrolMinor(profile, first guardian)`, `AddGuardian` (a minor's account only), `AddLearner` (a minor's account only), `UpdateProfile(nickname, time zone)`, `RemoveLearner` (the purge's last step). Enrolment goes through `EnrolmentPolicy` (FAM-D34) before any command: an age under 13, a band or a jurisdiction that is not admitted gives a refusal and writes nothing.

## 3. The learner gate: events and refusals

The state, the commands and their guards are in invariants.md. The events (each is a row of `gate_log`, append-only, with the fields the invariants are stated over):

| Event | Fields | Raises the epoch |
|---|---|---|
| `ConsentGranted` | party kind, scopes, `vpcRef`, disclosure | yes |
| `ConsentUpdated` | party kind, scopes, disclosure | yes |
| `ConsentRevoked` | | yes |
| `DeletionRequested` | | yes |
| `GatePurged` | | no (the tombstone keeps the status, the epoch and the log) |
| `LeaseAcquired` | session id, day, reserved seconds, the day's captured limit, consent epoch at start | no |
| `LeaseReleased` | session id, day, charged seconds | no |
| `SafetyBlockSet` | cause | no |
| `SafetyAcknowledged` | party kind, party id, cause | no |
| `DailyLimitSet` | party kind, limit, day, the limit captured for that day | no |

Refusal codes (`family.contracts.gate.REFUSAL_CODES`, see [contracts/gate-port.md](./contracts/gate-port.md)): `consent-not-granted`, `core-scope-missing`, `safety-block`, `lease-held`, `no-minutes-left`, `not-lease-holder`, `epoch-changed`, `unknown-learner`, `invalid-request`, the three token codes, `wrong-learner`, `scope-missing`, and, **planned**, `party-not-allowed`.

## 4. The tables of the schema `family`

All are row-level-secured and forced (FAM-D18); `0001_family.sql` is the only migration and is amended in place while nothing is deployed.

| Table | Columns (the earlier design) | Planned changes (FAM-2026-12-03 b) |
|---|---|---|
| `households` | `household_id`, `guardian_ids text[]` (the members that the policies read) | none; an adult's account has an empty array |
| `guardians` | `guardian_id`, `household_id`, `position`, `channel`, `contact` | none |
| `learners` (learner profiles) | `learner_id`, `household_id`, `position`, `nickname`, `age_band` (4, 5 or 6), `interests` | `age_band IN ('minor', 'adult')`; `jurisdiction`, `time_zone`; `channel` and `contact` nullable and required when the band is `adult`; `interests` dropped |
| `learner_gate` (the learner gate) | `learner_id`, `consent`, `scopes`, `vpc_ref`, `disclosure`, `epoch`, `blocks`, `lease_session`, `lease_day`, `lease_reserved_s`, `lease_epoch`, `limit_setting_s`; the CHECK that a granted gate has `core` and a verification | `band`; `basis` (`guardian` or `self`); the CHECK extended: a granted gate's basis is the band's (`guardian` for `minor`, `self` for `adult`); the gate's default limit setting comes from the band, set by the application at creation |
| `gate_ledger` | `learner_id`, `day`, `limit_s`, `used_s`; the CHECK `used_s <= limit_s` | none |
| `gate_log` | `learner_id`, `seq`, `event_type`, `version`, `occurred_at`, `data jsonb`; append-only (trigger) | `data` carries the party kind of the events above |
| `consent_records` | `learner_id`, `epoch`, `kind`, `guardian_id`, `at`, `scopes`, `disclosure`, `vpc_ref`, `notice_version`, `research_assent`; append-only (trigger) | `guardian_id` becomes `party_id`, with `party_kind` (`guardian` or `self`) |
| `outbox` | `row_id`, `topic` (`family.consent`, `family.deletion`, `family.safety_ack`), `payload`, `created_at`, `done_at` | the payload of `family.safety_ack` names the party's kind |
| `purge_jobs`, `purge_done` | the deletion's job and its completion per schema (FAM-D10, FAM-D33) | none |
| `entitlements` | `learner_id`, `kind` (`pilot` or `paid`), `since` | none |
| `reconsent_requests` | `learner_id`, `missing`, `asked_at` | none |

## 5. What is kept, for how long, and what is never stored

| Data | Kept | Never |
|---|---|---|
| The profile (nickname, band, jurisdiction, time zone) and a contact | until deletion; then the purge (FAM-D4); the tombstone keeps no name (FAM-Q7) | a birth date, a surname, an address, a photo, a school, an interest, a location |
| The gate and its log | consent events with their `vpcRef` and the party's kind; the tombstone after the purge (FAM-Q7) | a learner's words, voice or image |
| The ledger | by day, with the day's captured limit | the content of a session |
| Consent records | append-only, as evidence (FAM-D5); what survives a purge is counsel's question (FAM-Q7) | the document that a guardian signed or the identity check's raw data: the adapter keeps only a reference |
| Other contexts' data of the learner | per FAM-D8 (redacted transcripts 90 days, raw audio only under `audio` for 30 days, incident records per legal advice, camera frames never) | anything outside the disclosure the account holder accepted (FAM-P2) |

## 6. Who sees what (FAM-D18)

A transaction runs as a database role and in a scope. A **learner's scope** (`app.learner_id`) sees that learner's gate, ledger, log, consent records, entitlement, re-consent request, purge job and own profile, and, **planned**, may update the fields of its own profile that an adult may change (nickname, time zone). A **guardian's scope** (`app.guardian_id`) sees the account's row, its guardians and its learners' profiles, and acts on one learner's gate in that learner's scope (`GuardianScope.learner`), never in the account's; **planned**: it sees only the accounts of minors. The cross-learner roles only read: the notifier (households, guardians, learners, and of a gate two columns), the purge (the jobs that are due). Every write of a nightly job or of the purge is made in one learner's scope. A transaction with no scope sees nothing.

## 7. Personal data of this context

A nickname, a contact, a declared jurisdiction and time zone, and a consent record are personal data. They never reach a log line, a span, an exception message or a `repr` (`shared.learnerdata` types: `Nickname`, `GuardianContact`, **planned** a learner's contact), they are encrypted at rest where the platform does so, and the portal's responses return a profile only to the guardian or the learner it belongs to (FAM-D19).
