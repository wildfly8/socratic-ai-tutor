# Contract: the child gate and the types other contexts import

**Owner**: `004-family` · **Last amended**: 2026-12-02 (FAM-2026-12-02 b: the class gate built; before: FAM-2026-11-29) · Code: `src/arkacademy/family/contracts/`

Everything another context may import from this one is in `family.contracts` (types and Protocols; no I/O). The implementations
are `GateService`, `HouseholdService` and `EntitlementService` in `family.application`, over the in-memory reference or the
PostgreSQL storage (`family.adapters`), which satisfy the same tests. Every call below runs inside the caller's transaction `tx` and takes the gate row's lock for it until `tx` ends
(FAM-D3). A refusal is a `GateRefusal(code)` with a code of `REFUSAL_CODES`, never an exception.

**The transaction's scope (FAM-D18, PLT-P2)**: the caller's transaction is opened in the scope of the child the call is about
(`Database.begin(scope=LearnerScope(child_id))` here, or the platform's `scoped_transaction`): the database shows a scope its own
child's gate and no other, and forces it. A call made in a transaction with no scope, or in another child's, finds no gate: every
method answers `unknown-child` and `token` gives a token that permits nothing, and no lock is taken. `001`, `005` (`set_safety_block`)
and `006` (`AudioGate.transaction`, which opens the child's scope itself) open their transactions that way; the roles that work across
children (`arkacademy_notifier`, `arkacademy_purge`) read and never call the gate.

## The gate (`ChildGate`, for `001-tutoring` and every writer of child data)

```python
class ChildGate(Protocol):
    def acquire_for_start(self, tx, child_id, session_id, reserve_s) -> GateGrant | GateRefusal   # FOR UPDATE
    def check_for_commit(self, tx, child_id, session_id, consent_epoch_at_start) -> GateToken | GateRefusal  # FOR SHARE
    def set_safety_block(self, tx, child_id, cause_event_id) -> GateRefusal | None               # FOR UPDATE
    def release(self, tx, child_id, session_id, used_s) -> GateRefusal | None                    # FOR UPDATE
    def token(self, tx, child_id) -> GateToken                                                   # FOR SHARE
```

- `acquire_for_start`: consent granted with `core`, no safety block, no lease, at least 180 s left of the local day's limit
  (FAM-I3); reserves `min(reserve_s, remaining)`. `GateGrant(session_id, day, budget_s, consent_epoch, token)`: `001` keeps
  `consent_epoch` as `epochAtStart` and `budget_s` as the lesson's time budget. Codes: `consent-not-granted`,
  `core-scope-missing`, `safety-block`, `lease-held`, `no-minutes-left`, `unknown-child`, `invalid-request`.
- `check_for_commit`: consent granted with `core`, the lease is this session's, and the gate's epoch is the one the lesson started
  under; a lesson that started under an older epoch cannot write (FAM-P1). **`001`'s `contracts/ports.md` lists this call without
  `consent_epoch_at_start`; it needs it** (reported to `001`, T041). Codes: `consent-not-granted`, `core-scope-missing`,
  `not-lease-holder`, `epoch-changed`, `unknown-child`.
- `set_safety_block`: the block and `ResponseRecorded(Unsafe)` commit together (FAM-D3, SAF-P1); a deleted child is a no-op.
- `release`: accepted whatever the consent, so that a lesson that a revocation ended can close; charges `min(used_s, reservation)`
  to the day the lesson started on. `not-lease-holder` when the session does not hold the lease.
- `token`: what every other write takes in its own transaction (FAM-P1). A child without a gate gets a token that permits nothing.

## The class gate (FAM-2026-12-02 b, built; for `011-facilitation`, and `006-voice` for class tracks)

```python
class ChildGate(Protocol):   # additions
    def acquire_class_lease(self, tx, child_id, class_session_id, reserve_s) -> GateGrant | GateRefusal   # FOR UPDATE
    def check_for_class(self, tx, child_id, class_session_id, consent_epoch_at_join) -> GateToken | GateRefusal  # FOR SHARE

class MultiChildGate(Protocol):   # a write that names several children (011's class rows, 006's room segments)
    def class_tokens(self, tx, class_session_id, joins: Mapping[str, int]) -> tuple[GateToken, ...] | GateRefusal   # FOR SHARE, ascending child id
    def holder_tokens(self, tx, child_ids) -> tuple[GateToken, ...]                                               # FOR SHARE, ascending child id

class MultiAudioGate(Protocol):   # GateService.holders_gate(child_ids): one token per holder, its own transaction
    def transaction(self) -> ContextManager[tuple[GateToken, ...]]

class ClassRosterGate(Protocol):  # 011's read of one roster child, in that child's scope, without a lock
    def eligibility(self, tx, child_id, day, class_session_id=None) -> ClassEligibility   # consent, group_session, no block, class minutes left, lease free or this class

class ClassParticipation(Protocol):   # implemented by 011; called by the revocation handler (FAM-D29)
    def remove(self, child_id: str, class_session_id: str, reason: str) -> None    # "ConsentRevoked"; idempotent; the class goes on
```

- `acquire_class_lease`: consent granted with `core` and `group_session`, no safety block, no lease of either kind, at least 180 s of
  the local day's class limit (FAM-I3); reserves `min(reserve_s, classRemaining)` (FAM-I2). Codes of the lesson start plus
  `group-scope-missing` and `no-class-minutes-left` (a lease of either kind is `lease-held`). `release` is unchanged and charges the pair of
  the lease's kind (a class lease is released with the class session id as `session_id`).
- `check_for_class`: the lease is this class session's, consent granted, `core` and the scope present and the epoch the one the child
  joined under (FAM-P1); each `011` write that names a child holds the token of that child. Codes: `consent-not-granted`,
  `core-scope-missing`, `group-scope-missing`, `not-lease-holder` (also for a lesson's lease), `epoch-changed`, `unknown-child`.
  `check_for_commit` refuses a class lease with `not-lease-holder`.
- `class_tokens`: a row that names several children is written under the token of every one of them, read in one transaction in ascending
  `ChildId` order (no deadlock between two such writers, and a revocation, which takes one exclusive lock, waits for or goes before all
  of them); it stops at the first refusal and answers that `GateRefusal`; an empty set gives an empty tuple. Under forced row-level
  security a transaction shows one child's rows, so the call moves a transaction that can (`ChangesScope.use_scope`, as this context's
  own transactions can) to each child's scope in turn; the locks already taken stay until it ends. `holder_tokens` gives one token per
  holder (without duplicates, ascending), unknown children included (a token that permits nothing); `GateService.holders_gate(ids)` opens
  its own transaction around it for `006-voice` (VOX-I3). A writer needs every token to permit its write.
- `GateService.class_audio_gate()` is `006-voice`'s `ClassAudioGate` (`transaction(child_ids)` yielding one token per child, ascending, one transaction): the voice port's shape is kept; VOX-I3 for room audio runs against it on memory and PostgreSQL (`tests/integration/voice/test_room_audio_real_gate.py`, 006 T054b).
- `ClassEligibility(eligible: bool, reason: str)`: reasons `eligible`, `consent-not-granted`, `group-scope-missing`, `safety-block`,
  `no-class-minutes-left`, `in-a-lesson`, `in-another-class`, `unknown-child`. It is a read for the roster; the lease is what admits; a
  child's own lease on `class_session_id` is their place. `RosterRow(nickname, present, eligible, has_floor)` and `roster_row(...)` are
  the teacher console's row: the reason is dropped (FAM-D31).
- `GateToken.permits_all(entry, purpose, tokens) -> bool` and `permits_all(...)`: true iff `tokens` is not empty and each token permits
  (FAM-P2 S6). Purposes `class-transport`, `class-speech`, `class-diarization`, `class-model` (`CLASS_PURPOSES`) need `group_session`.
  `ProcessorGuard.call_all(tokens, purpose, send)` sends only for a class purpose and only if `permits_all` holds, else
  `ProcessorNotPermitted` and nothing is sent. No registry entry exists for a class purpose until the owner publishes the disclosure
  (FAM-Q12): `audit_class_entries` flags an active one.
- A teacher's operator scope (`OperatorScope`, `ClassScope`; `shared.scope`) is refused by `Database.begin` and by every command that
  takes a `GuardianScope`, and no method above accepts it (FAM-D31); `OperatorAuthenticator` (`family.application.operator`) turns what an
  operator presented into their scope, with a fake that a production profile refuses.
- The consent flow offers `group_session` (`ConsentPolicy.group_session_offered`); the request carries exactly the scopes the guardian chose.

## `GateToken`

`GateToken(consent_granted, scopes, consent_epoch, disclosure=∅, child_id=None, tx=None, consent_status="")`: the first three fields are
the ones `006-voice` stands in for; `consent_status` (`none`, `granted`, `revoked`, `deleted`) says why a token that is not granted
is not, for `002-learner-progress`'s drop reasons. It is bound to the transaction that read it (`tx`) and is invalid after it (FAM-P1 S2).

- `permits(entry, purpose="lesson") -> bool` (FAM-P2): consent is granted, the purpose's scope is in `scopes`, the entry's hash is
  in `disclosure`, and the token is current. Purposes: `lesson` and `guardian-notice` need `core`, `audio-review` needs `audio`,
  `research` needs `research`, `vision` needs `vision`, the four `class-*` purposes need `group_session`; any other purpose is refused. It takes any object with the six fields of
  `ProcessorEntry`, so `006-voice`'s stand-in entry works with it until voice imports the family class.
- `refusal(tx=, child_id=, scope=, epoch=) -> GateRefusal | None` and `require(...)` (raises `GateRefused`): the guard of a
  repository (A3): `token-unbound`, `token-expired`, `token-foreign` (another transaction's), `consent-not-granted`,
  `wrong-child`, `scope-missing`, `epoch-changed`.
- `AudioGate.transaction()`: a context manager that holds the share lock and yields a token; `GateService.audio_gate(child_id)`.

## Processors (FAM-D11, FAM-P2)

`ProcessorEntry(processor, legal_entity, region, endpoints, purpose, data_categories)` is immutable; its identity is
`entry.hash`, a SHA-256 of its content with endpoints and categories as sets (FAM-D15). `ProcessorGuard(entry, endpoints=,
region=)` is what each outbound adapter is built with: it refuses to start when its configured endpoints are not all in the
entry or its region is not the entry's (`EndpointMismatch`), and `call(token, purpose, send)` runs `send` only when
`token.permits(entry, purpose)` (else `ProcessorNotPermitted`, nothing sent). `RegistryRow(entry, scopes, active)` and
`ProcessorRegistry` (`rows()`, `required_for(scopes)`) are what `009-platform`'s registry provides; a retired entry stays, so that an
old disclosure still names it.

## Guardianship, contacts, entitlement, deletion, safety

- `ScopeIssuer.guardian_scope(guardian_id) -> GuardianScope` and `learner_scope(child_id) -> LearnerScope` (`ScopeError` for what is
  not known): every child-data repository call is made under a scope (`shared.scope`).
- `GuardianContacts.contacts_for(child_id) -> tuple[GuardianContactRecord, ...]` for `005-safety`; empty for an unknown or
  deleted child; the contact never reaches telemetry.
- `EntitlementQuery.entitlement_of(child_id) -> Entitlement | None` for `008-outcomes`: `pilot` or `paid`, no billing data (FAM-D13).
- Topics through the outbox: `family.consent` (`ConsentChanged(child_id, epoch, kind)`), `family.deletion` (`ChildDeleted(child_id,
  epoch)`: every context purges its derived data and registers a `PurgeTarget(schema, purge(child_id))`, idempotent; the job
  finishes within seven days), `family.safety_ack` (`SafetyAcknowledgement(child_id, guardian_id, cause_event_id)`). Delivery is
  at least once; the consumers are idempotent.
- A lesson that started under an older consent epoch than a `family.consent` or `family.deletion` message is ended by this context
  through `LessonCloser.end_session(child_id, session_id, "ConsentRevoked")` (FAM-D14): `001` implements it; its close
  co-transaction calls `release`.

## Replacing the stand-ins (what the other contexts' own copies become)

| Context | Stand-in today | Becomes |
|---|---|---|
| `006-voice` (`application/ports.py`) | `ProcessorEntry`, `ProcessorPermit`, `GateToken`, `AudioGate` | `from arkacademy.family.contracts import ProcessorEntry, ProcessorPermit, GateToken, AudioGate`: same names, same first fields; `AudioGate.transaction()` is `GateService.audio_gate(child_id).transaction()`; voice's own `AudioNotPermitted`, `ProcessorNotPermitted` stay voice's |
| `010-vision` (`application/ports.py`) | `ProcessorEntry`, `ProcessorPermit` | the same two imports; `PartnerPort.analyze(frame, *, permit)` takes the `GateToken` it is given and calls the partner through `ProcessorGuard(entry, …).call(token, VISION, send)`, which refuses without the `vision` scope (FAM-P2 S3) |
| `002-learner-progress` (`application/ports.py`) | `GateToken(status, scopes)`, `ChildGate.share/read` | `GateToken` with `consent_status` and `consent_granted`; `ChildGate.token(tx, child_id)` in the consumer's own transaction (the stand-in's async `share` context manager is an adapter over it) |
| every context with child data | none yet | repositories take a `GateToken` read in their own transaction and call `token.require(tx=…, child_id=…, scope=…)` before writing |
