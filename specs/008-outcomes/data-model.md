# Data model: Outcomes

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-11-29 (OUT-2026-11-29 b: the lock's codes, the streams of a child whose id holds a colon, how a lesson ended) · before it OUT-2026-11-29: built

This is the formal model the proofs in [invariants.md](./invariants.md) are about, as built. The code in
`src/arkacademy/outcomes/domain/` implements it one to one: every aggregate is event-sourced, `decide(state, command)` returns
the events the command causes, no event when it repeats something already true, or a typed `Rejection(code, detail)`;
`evolve(state, event)` applies one event; a state is the `fold` of its log (O4). A log that `decide` could not have produced raises
a `*LogError`, never a state. Names in `code font` are the names in code. Synthetic data only: nothing here is a real child's.

## 1. Values

| Value | Definition |
|---|---|
| `child_id` | `004-family`'s pseudonymous child id (a short identifier of letters, digits and `_ . : -`, at most 100). It appears in the register and in the rows that belong to one child, never in a snapshot |
| `participant_key` | The pseudonym of an enrollment, made when the child enrolls (OUT-D17); a snapshot's rows and the analysis name a child by it and by nothing else. Unique among enrollments |
| `WordRef` | `(item_id, version)` of a published item of `003-curriculum` (`curriculum.contracts.ItemRef` when it crosses a port). Words are compared by `item_id`, whatever the version |
| `OwnerWord` | `(action, reference, given_at)`: the explicit value that every owner-only transition requires (OUT-D24). `reference` names the owner's message and is never its text. Only a test constructs one |
| `Rejection` | `shared.result.Rejection(code, detail)`; the details are fixed texts that never quote a child's data or an answer |
| `Fraction` | Every share, average and threshold of the pilot: exact, in [0, 1] for a share (70 % is `7/10`); the learning endpoints are in percentage points (20 points is `20`), latency in milliseconds, the cost share a fraction of the target monthly price. A float has no canonical form and is refused (OUT-D26) |

## 2. Canonical form and hashes (A2)

`hash(v)` is SHA-256 over the canonical serialization of `v` (`domain/canonical.py`): UTF-8 JSON with sorted keys and no spaces, in
which a dataclass is an object of its fields, an enumeration its value, a tuple or list an array, a set an array sorted by the
canonical form of its members, an integer, a boolean, a text and `null` themselves, a `Fraction` its text (`"7/10"`, `"2"`), a date
ISO 8601 and a time ISO 8601 in UTC. A time without a zone or in another zone, a float, a `RedactedText` and anything else are refused
(`TypeError`). The same content has the same hash on every machine and in every process.

- `lockedHash = hash(ProtocolContent)` (OUT-I1).
- `snapshot_hash = hash({protocol_hash, tables})` with every table in canonical order; the time the snapshot was taken is a note,
  not content (OUT-I5).
- The analysis digest is the SHA-256 of the source files of `analysis/`, in name order (OUT-I5 S2).

## 3. The aggregates and their events

Each stream below is an append-only log of events stored with the codec of `adapters/codec.py` (the dataclass as plain JSON; the type
tag is `<aggregate>.<EventClass>`). The codec is total: what does not fit its type raises a `DecodeError` that never quotes the data.

| Stream | Aggregate | Commands | Events (fields) |
|---|---|---|---|
| `protocol:<protocol_id>` | `PilotProtocol` | `Draft`, `Edit`, `Lock(word, at)`, `Amend(on, reason, affects_primary)`, `Close(at)` | `ProtocolDrafted(protocol_id, content)`, `ProtocolEdited(content)`, `ProtocolLocked(content_hash, owner_ref, at)`, `ProtocolAmended(on, reason, affects_primary)`, `ProtocolClosed(at)` |
| `register:<register_id>` | `EnrollmentRegister` (all `Enrollment`s) | `OpenRegister`, `Enroll(child_id, participant_key, consent, assent_at, age_months, placement_ok, stratum, word, at)`, `Withdraw(child_id, reason, at)`, `OpenDelayWindow(child_id, still_open, at)`, `Complete(child_id, at)` | `RegisterOpened(register_id, protocol_hash)`, `Enrolled(seq, child_id, participant_key, arm, stratum, consent_epoch, assent_at, owner_ref, at)`, `Withdrawn(child_id, reason, at)`, `DelayWindowOpened(child_id, at)`, `EnrollmentCompleted(child_id, at)` |
| `assessment:<child_id>:<session_id>` (a child id may hold a colon, so the sessions of a child are read by the prefix and kept only if they name the child; the service's session ids hold none) | `AssessmentSession` | `Begin`, `Prompt(index, at, exposure)`, `Repeat(index, at)`, `RecordResponse(response, at)`, `Acknowledge(index, at)`, `End(at)`, `Withdraw(reason, at)` | `Begun(session_id, child_id, kind, items, at)`, `Prompted(index, text, at)`, `Repeated(index, text, at)`, `ResponseRecorded(response, at)`, `Acknowledged(index, text, at)`, `Ended(at)`, `Withdrawn(reason, at)` |
| `decisions:<protocol_hash>` | `AcceptanceDecisions` | `Issue(protocol, snapshot, analysis, word, at)` | `DecisionIssued(decision)` |
| `offer:<child_id>` | `Offer` | `RecordOffer(child_id, terms_ref, at, word)`, `ImportAcceptance(billing_ref, at, word)`, `ImportDecline(at, word)`, `Expire(at)` | `OfferRecorded(child_id, terms_ref, made_at, closes_at, owner_ref)`, `AcceptanceImported(billing_ref, at)`, `DeclineImported(at)`, `OfferExpired(at)` |
| `survey:<child_id>` | `SurveyLog` | `Submit(instrument_id, answers, at)` | `SurveySubmitted(instrument_id, answers, at)` |

**`ProtocolContent`** (`domain/protocol.py`): `version`, `eligibility (min_age_months, max_age_months)`, the `schedule` (enrollment,
teaching, immediate post-test, delay-window start and delayed-test windows, blackout days; local days in Korea at a fixed UTC+9 offset),
`word_sets (a, b, c)` of `WordRef`s, the `randomization` list (one arm per sequence number, blocks of four, two of each arm) and its
seed, the `endpoints (endpoint_id, role, op, threshold, group, ratified, mandatory, interval_floor)`, the decision `rule
(learning_endpoint, tolerance, max_missed_groups, no_go_ceiling)`, the `analysis` plan `(estimator, seed, draws, interval_percent)`,
`target_enrolled`, `target_monthly_price_cents`, `receptive_sets_per_word` and `blind_review_percent`. `Lock` refuses content (`lock_problems`) with no mandatory primary endpoint, a threshold that is not ratified, a randomization list that is shorter than the target or is not made of blocks of four with two of each arm, word sets that are empty, unequal or overlapping, an invalid schedule (steps out of order, a delayed test before its seven days, a teaching window that is not fourteen days) or an invalid analysis plan, and (OUT-D28) an endpoint that the decision rule judges that is missing, has another role or is only reported (`RULE_ENDPOINTS`: five guardrails and eight primary shares), an eligibility range that admits nobody, no receptive set for a word or a blind-review share outside 0 to 100, no target monthly price, and a rule with a negative or too large tolerance or a negative number of tolerated groups (codes `no_primary_endpoint`, `threshold_not_ratified`, `randomization_invalid`, `word_sets_invalid`, `schedule_invalid`, `analysis_invalid`, `rule_endpoints_missing`, `eligibility_invalid`, `assessment_invalid`, `price_invalid`, `rule_invalid`); the draft of [pilot-protocol.md](./pilot-protocol.md) is such content and stays a draft.

**`Enrollment`**: `seq`, `child_id`, `participant_key`, `arm ∈ {A, B}` (the set taught; the other is held out), `stratum ∈ {typical,
speech_language_difference}`, `consent_epoch`, `assent_at`, `enrolled_at`, `status ∈ {Active, Withdrawn, Completed}`,
`window_opened_at`, `ended_at`, `withdrawn_reason`. `next_seq = 1 + max(allocated)`; a sequence number is never reused, and
`Withdraw` and `Complete` change the status and the end only (OUT-I3).

**`AssessmentSession`**: `session_id`, `child_id`, `kind ∈ {pre, post, delayed}`, `items` in the child's locked order,
`cursor`, `phase ∈ {prompt_due, awaiting_response, ack_due}`, `responses`, `moves`, `status ∈ {Running, Ended, Withdrawn}`.
An `Item` is `(word, item_type, prompt, choices, target_id, leak_spec)`: a receptive item has four picture ids and the target's; an
expressive item has the word's description as its prompt and the word's leak spec. A `Response` is `(index, outcome ∈ {answered,
refused, no_response}, choice_id, transcript, grade ∈ {correct, incorrect, doubtful})`; the transcript is child data
(`RedactedText`) that the codec reveals only into the log, under the research scope, and that no snapshot, row or error holds.

**Exposure index**: `SessionFact(session_id, words, concealed, started_at, closed_at)` per lesson (one row per `(child_id,
session_id)` in `outcomes.ledger_session`), with set semantics: a duplicate is a no-op, a conflicting redelivery leaves the first
record, a close that arrives before its start is kept until the start arrives. `Exposure.merged(authoritative, ledger)` lets `001`'s
own session index win for the lessons it holds (OUT-I4 S3).

*OUT-2026-12-02 (OUT-D30, OUT-D31), built.* The exposure index also holds one `SessionFact(session_id = "class.<class_id>", words, concealed, started_at, closed_at)` per **class session** of each enrolled roster child (`domain/class_exposure.py`:
`ClassSessionFact` with the roster as `Presence(child_id, joined_at, left_at)`; a child is exposed from the moment they join to the earlier of their leaving and the class's end; written by `ClassExposureConsumer` from `011`'s class events), so that the delay window of OUT-I4 counts a word that Lumi or the teacher-taught activity exposed; the class held-out set `H(K)` is derived, never stored (`held_out_for_class(roster)`:
the union of `held_out(L)` over the roster and the class's other arm, OUT-P1 S5). The class pilot has its own aggregates, so that the home protocol's content and hash are unchanged: **`ClassProtocol`** (`domain/class_protocol.py`: `kind = class`; `content` = the word sets, the list of classes in blocks of four with the arm Lumi facilitates, its seed, the target number of classes, the `AdmissionRule` of OUT-D32 and the cluster analysis plan; `Draft`, `Edit`, `Lock` (the owner's word `lock_class_protocol` and content that `lock_problems` accepts), `Close`) and **`ClassRegister`** (`domain/class_register.py`: `EnrollClass` on the owner's word `enroll_class`, a never-reused number and the list's arm at it, `WithdrawClass`; class ids and arms only, no child). Their streams are `protocol:class:<id>` and `protocol:class-register:<id>`, both of scope `cohort` (no child data), so migration `0001` is unchanged. The class-level measures are `ClassSummary` rows (`domain/class_metrics.py`: attributed turns of each eligible child, session and on-plan seconds, re-anchor times, teacher commands, hand-backs, alerts, latencies, incidents: counts, codes and times); the class pilot's tables in the snapshot are added when the owner locks the design, not before.

**`Decision`**: `(protocol_hash, snapshot_hash, analysis_digest, seed, numbers, outcome, owner_ref, issued_at)`, where `numbers` are
the observations the rule read (`value`, `lower`, `upper`, exact) and `outcome` is `(result ∈ {go, iterate, no_go},
failed_guardrails, missed_groups, learning_met)`.

## 4. The snapshot's tables

`Snapshot(protocol_hash, taken_at, tables, hash)`. The tables (`domain/rows.py`) hold no child id, no name, no contact and no
transcript: counts, flags, scores and days.

| Table | Row |
|---|---|
| `enrollments` | `participant_key, arm, stratum, status` |
| `lessons` | `participant_key, local_day, end_kind, child_initiated, paused, resumed_within_7_days, resumes, resume_mismatches, guardian_help, invariants_ok` (`end_kind`: completed, child_stopped, time_budget, abandoned, consent, safety, guardian, protocol, open; `EndKind.of_lifecycle(status, reason)` makes it from `001`'s `SessionClosed@v1`, none for a reason it does not know) |
| `latencies_ms` | the pilot's `MoveCommitted.latency_ms` values |
| `incidents` | `critical` |
| `reviews` | `graded, rubric_2a_at_least_3, premature_reveals, withheld_help` (one educator-reviewed batch) |
| `assessments` | `participant_key, test, condition (taught or held_out), item_type, word, item_index, correct` |
| `surveys` | `participant_key, instrument_id, satisfaction, would_continue, recommend, prices (too cheap, cheap, expensive, too expensive), outside_exposure` (the open answer is kept with the response and never exported) |
| `offers` | `participant_key, outcome (open, accepted, declined, expired), accepted_within_window` |
| `costs` | `route, processor, category, amount_micro_usd, local_day` |

## 5. Storage (`adapters/migrations/0001_outcomes.sql`, schema `outcomes`)

| Table | Holds | Enforced by the database |
|---|---|---|
| `event_log (stream, seq, scope, child_id, type, payload)` | every stream above | primary key `(stream, seq)` (a concurrent writer of one stream fails, never both succeed); `UPDATE`, `DELETE` and `TRUNCATE` refused by triggers (OUT-I1, OUT-I5 S3), except the deletion below; `scope` is a function of the stream (`cohort`: `protocol:*`, `decisions:*`; `ops`: `register:*`; `child`: the rest) and a child-scoped row names its child |
| `enrollment_state` | the register's read model of one child, written in the transaction that appends the register's events | unique `seq` and unique `participant_key` (OUT-I3 (d)); a trigger refuses any change of `seq`, `arm`, `child_id` and `participant_key` and any delete (OUT-I3 (a)); status, end and reason are consistent by `CHECK` |
| `ledger_session` | the exposure index | `closed_at >= started_at` |
| `register_lock`, `child_lock` | the rows that a transaction locks: the register `FOR UPDATE`, a child `FOR SHARE` (a lesson's start reading the held-out set) or `FOR UPDATE` (an administration, the delay-window job, a consumer), always in that order (OUT-P1 S1, OUT-I4 S3) | |
| `snapshot (snapshot_hash, protocol_hash, taken_at, content)` | the canonical text that was hashed | `snapshot_hash = sha256(content)` by `CHECK`; never updated or deleted (OUT-I5 S1) |

Row-level security is enabled and **forced** on every table that holds a child's data. A transaction sees the `cohort` rows, the
rows of the child it is scoped to (`app.child_id`) and, as the pilot's operations (`app.role = 'ops'`), all rows (PLT-P2); a
child-scoped transaction that asks about another child gets `InsufficientPrivilegeError`, never a row.

**Deletion** (`family.deletion`, FR-FAM-7): `outcomes.purge_child(child_id)` deletes the child's own rows (assessments, offer, surveys,
ledger, lock), replaces the child id in the register with a tombstone and keeps the enrollment's number, arm and participant key, so that
the frozen snapshots, which hold participant keys only, stay complete and nothing links them to the child (OUT-D17; whether counsel
accepts this reading is OUT-Q8). It is the one change that the log allows.
