# Contract: the learner gate and the types other contexts import

**Owner**: `004-family` · **Last amended**: 2026-12-03 (FAM-2026-12-03 b: the learner, the band, the account holder's party; before: FAM-2026-11-29) · Code: `src/socratic_ai_tutor/family/contracts/`

**Status of this file.** It describes the contract as the redefinition of 2026-12-03 specifies it. The code still follows the earlier design until the tasks T126 and T127 are done: where this file says *learner* the code says `child` (`ChildGate`, `child_id`, `GuardianContacts`), and the additions marked **(planned)** do not exist yet. The names are renamed in a later mechanical change (plan.md "As planned", step 6).

Everything another context may import from this one is in `family.contracts` (types and Protocols; no I/O). The implementations are `GateService`, `HouseholdService` and `EntitlementService` in `family.application`, over the in-memory reference or the PostgreSQL storage (`family.adapters`), which satisfy the same tests. Every call below runs inside the caller's transaction `tx` and takes the gate row's lock for it until `tx` ends (FAM-D3). A refusal is a `GateRefusal(code)` with a code of `REFUSAL_CODES`, never an exception.

**The transaction's scope (FAM-D18, PLT-P2)**: the caller's transaction is opened in the scope of the learner the call is about (`Database.begin(scope=LearnerScope(learner_id))` here, or the platform's `scoped_transaction`): the database shows a scope its own learner's gate and no other, and forces it. A call made in a transaction with no scope, or in another learner's, finds no gate: every method answers `unknown-child` and `token` gives a token that permits nothing, and no lock is taken. `001`, `005` (`set_safety_block`) and `006` (`AudioGate.transaction`, which opens the learner's scope itself) open their transactions that way; the roles that work across learners (`socratic_ai_tutor_notifier`, `socratic_ai_tutor_purge`) read and never call the gate.

## The gate (`ChildGate`, for `001-tutoring` and every writer of learner data)

```python
class ChildGate(Protocol):                       # the learner gate; the name is the code's until the rename
    def acquire_for_start(self, tx, learner_id, session_id, reserve_s) -> GateGrant | GateRefusal   # FOR UPDATE
    def check_for_commit(self, tx, learner_id, session_id, consent_epoch_at_start) -> GateToken | GateRefusal  # FOR SHARE
    def set_safety_block(self, tx, learner_id, cause_event_id) -> GateRefusal | None               # FOR UPDATE
    def release(self, tx, learner_id, session_id, used_s) -> GateRefusal | None                    # FOR UPDATE
    def token(self, tx, learner_id) -> GateToken                                                   # FOR SHARE
```

- `acquire_for_start`: consent granted with `core`, no safety block, no lease, at least 180 s left of the local day's limit (FAM-I3); reserves `min(reserve_s, remaining)`. `GateGrant(session_id, day, budget_s, consent_epoch, token, band)`: `001` keeps `consent_epoch` as `epochAtStart` and `budget_s` as the session's time budget; **(planned)** `band` (`minor` or `adult`) is what `001` records in `SessionStarted` and passes to the guards as the audience (`005` SAF-D32). `day` is the learner's local day, computed by the application from the declared time zone and passed in (FAM-D37). Codes: `consent-not-granted`, `core-scope-missing`, `safety-block`, `lease-held`, `no-minutes-left`, `unknown-child`, `invalid-request`.
- `check_for_commit`: consent granted with `core`, the lease is this session's, and the gate's epoch is the one the session started under; a session that started under an older epoch cannot write (FAM-P1). Codes: `consent-not-granted`, `core-scope-missing`, `not-lease-holder`, `epoch-changed`, `unknown-child`.
- `set_safety_block`: the block and `ResponseRecorded(Unsafe)` commit together (FAM-D3, SAF-P1); a deleted learner is a no-op. The block is cleared only by the account holder's acknowledgement (FAM-D7, FAM-I3), through `SafetyAckService`, never through this contract.
- `release`: accepted whatever the consent, so that a session that a revocation ended can close; charges `min(used_s, reservation)` to the day the session started on. `not-lease-holder` when the session does not hold the lease.
- `token`: what every other write takes in its own transaction (FAM-P1). A learner without a gate gets a token that permits nothing.

## `GateToken`

`GateToken(consent_granted, scopes, consent_epoch, disclosure=∅, child_id=None, tx=None, consent_status="")`, with **(planned)** `band`: the first three fields are the ones `006-voice` already uses; `consent_status` (`none`, `granted`, `revoked`, `deleted`) says why a token that is not granted is not, for `002-learner-progress`'s drop reasons. It is bound to the transaction that read it (`tx`) and is invalid after it (FAM-P1 S2).

- `permits(entry, purpose="lesson") -> bool` (FAM-P2): consent is granted, the purpose's scope is in `scopes`, the entry's hash is in `disclosure`, and the token is current. Purposes: `lesson` and **(planned)** `safety-notice` (today `guardian-notice`) need `core`, `audio-review` needs `audio`, `research` needs `research`, `vision` needs `vision`; any other purpose is refused. It takes any object with the six fields of `ProcessorEntry`.
- `refusal(tx=, child_id=, scope=, epoch=) -> GateRefusal | None` and `require(...)` (raises `GateRefused`): the guard of a repository (A3): `token-unbound`, `token-expired`, `token-foreign` (another transaction's), `consent-not-granted`, `wrong-child`, `scope-missing`, `epoch-changed`.
- `AudioGate.transaction()`: a context manager that holds the share lock and yields a token; `GateService.audio_gate(learner_id)`.

## The party that acts (FAM-D35) **(planned)**

The commands of the aggregate that depend on who asks take a **party** `by` of one of two kinds, `guardian` (a `GuardianScope` that covers this learner) or `self` (the learner's own `LearnerScope`). `GrantConsent`, `UpdateConsent`, `AcknowledgeSafety` and `SetDailyLimit` require the account holder, that is a guardian for a minor and the learner themselves for an adult, and answer `party-not-allowed` to the other kind; that code joins `REFUSAL_CODES`. A third kind, `support`, does not exist unless the owner decides it (FAM-Q14). The services (`ConsentService`, `SafetyAckService`, the limit use case) are the only callers; no other context asks.

## Learner profile and notice contacts

- `LearnerProfiles.profile_of(tx, learner_id) -> LearnerProfile | None` **(planned)**: the nickname, the band, the jurisdiction and the time zone, read under the learner's scope. `001` reads it at the start of a session and records the band and the jurisdiction in `SessionStarted`, so that the audience of the guards and the jurisdiction of the safe response (`005` SAF-D34) come from the log and not from a later read; `002` reads the declared time zone through it for the local day of its rule of two sessions on two days (`002` LRN-Q4, FAM-D37). No birth date, no interests (FAM-D1).
- `NoticeContacts.contacts_for(learner_id) -> tuple[Recipient, ...]` **(planned, today `GuardianContacts.contacts_for(child_id) -> tuple[GuardianContactRecord, ...]`)**, for `005-safety`: the guardians of a minor; empty for an adult until the owner decides whether an adult may name a contact (FAM-Q17); empty for an unknown or deleted learner. The contact never reaches telemetry. `005` alerts support when the tuple is empty and the learner is an adult (`005` SAF-D35); the route for an adult is the owner's decision (`005` SAF-Q11).

## Processors (FAM-D11, FAM-P2)

`ProcessorEntry(processor, legal_entity, region, endpoints, purpose, data_categories)` is immutable; its identity is `entry.hash`, a SHA-256 of its content with endpoints and categories as sets (FAM-D15). `ProcessorGuard(entry, endpoints=, region=)` is what each outbound adapter is built with: it refuses to start when its configured endpoints are not all in the entry or its region is not the entry's (`EndpointMismatch`), and `call(token, purpose, send)` runs `send` only when `token.permits(entry, purpose)` (else `ProcessorNotPermitted`, nothing sent). `ProcessorPermit` declares `permits(entry, purpose)` (the purpose is asked: T111). `RegistryRow(entry, scopes, active)` and `ProcessorRegistry` (`rows()`, `required_for(scopes)`) are what `009-platform`'s registry provides; a retired entry stays, so that an old disclosure still names it. The entries of the redefined product are the model provider, the transport platform, the speech providers and the notification provider (FAM-D11).

## Account holder, entitlement, deletion, safety

- `ScopeIssuer.guardian_scope(guardian_id) -> GuardianScope` and `learner_scope(learner_id) -> LearnerScope` (`ScopeError` for what is not known): every learner-data repository call is made under a scope (`shared.scope`). **(planned)** A learner's own sign-in is turned into a `LearnerScope` by the `LearnerAuthenticator` (FAM-D35); a minor's guardian reaches the minor through `GuardianScope.learner`, an adult has no guardian.
- `EntitlementQuery.entitlement_of(learner_id) -> Entitlement | None` for `008-outcomes`: `pilot` or `paid`, no billing data (FAM-D13).
- Topics through the outbox: `family.consent` (`ConsentChanged(child_id, epoch, kind)`), `family.deletion` (`ChildDeleted(child_id, epoch)`: every context purges its derived data and registers a `PurgeTarget(schema, purge(learner_id))`, idempotent; the job finishes within seven days and only when every schema of `CHILD_DATA_SCHEMAS` has a target that succeeded, FAM-D33), `family.safety_ack` (`SafetyAcknowledgement(child_id, guardian_id, cause_event_id)`; **(planned)** it names the acknowledging party's kind and id: a guardian's or the learner's own). Delivery is at least once; the consumers are idempotent.
- A session that started under an older consent epoch than a `family.consent` or `family.deletion` message is ended by this context through `LessonCloser.end_session(learner_id, session_id, "ConsentRevoked")` (FAM-D14): `001` implements it; its close co-transaction calls `release`.

## The stand-ins (resolved)

No stand-in remains (INTEGRATION 1, 2026-11-29, and the swap of voice, read 2026-12-03; tasks T044a and T046). The other contexts import these types from `family.contracts` and own no copy:

| Context | Imports |
|---|---|
| `006-voice` (`application/ports.py`) | `AudioGate`, `GateToken`, `ProcessorEntry`, `ProcessorPermit`; voice's own `AudioNotPermitted` and `ProcessorNotPermitted` stay voice's |
| `010-vision` (`application/ports.py`) | `ProcessorEntry`, `ProcessorPermit`, `ProcessorNotPermitted`; the partner's client takes the `GateToken` it is given and calls through `ProcessorGuard(entry, …).call(token, VISION, send)`, which refuses without the `vision` scope (FAM-P2 S3) |
| `002-learner-progress` (`application/ports.py`) | `GateToken` (with `consent_status`), `ChildGate.token(tx, learner_id)` in the consumer's own transaction; `ProgressPurgeTarget` is its `PurgeTarget` |
| `005-safety` (`contracts/permit.py`) | `ProcessorEntry`, `ProcessorPermit`; `SafetyBlocks` is the signature of `ChildGate.set_safety_block` |
| every context with learner data | repositories take a `GateToken` read in their own transaction and call `token.require(tx=…, child_id=…, scope=…)` before writing |
