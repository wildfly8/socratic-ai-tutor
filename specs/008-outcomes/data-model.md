# Data model: Outcomes

**Spec**: [spec.md](./spec.md) · **Invariants**: [invariants.md](./invariants.md) · **Last amended**: 2026-12-03 (OUT-2026-12-03 c: the model built for a pilot with volunteer adult learners, T101 to T106: the unit is a claim of a published inquiry with `choice` and `explain` assessment questions, and sections 0 to 5 describe it as built; before it OUT-2026-12-03 b: the model specified as changes to the model of OUT-2026-11-29; before: OUT-2026-11-29 b: the lock's codes, the streams of a learner whose id holds a colon, how a lesson ended; OUT-2026-11-29: built)

This is the formal model the proofs in [invariants.md](./invariants.md) are about. **Sections 1 to 5 describe the model as built by the code wave of 2026-12-03 (T101 to T106); section 0 lists what that wave changed in the model of OUT-2026-11-29, the word-vocabulary pilot.** The proofs are about the aggregates and their guards, which the changes kept; the unit they are about moved from a word to a claim. The code in
`src/socratic_ai_tutor/outcomes/domain/` implements it one to one: every aggregate is event-sourced, `decide(state, command)` returns
the events the command causes, no event when it repeats something already true, or a typed `Rejection(code, detail)`;
`evolve(state, event)` applies one event; a state is the `fold` of its log (O4). A log that `decide` could not have produced raises
a `*LogError`, never a state. Names in `code font` are the names in code. Synthetic data only: nothing here is a real learner's.

## 0. What OUT-2026-12-03 changed (built by T101 to T106)

*The code names were `child_id`, `ChildGate`, `purge_child` and `lock_child` until the mechanical rename of 2026-12-06; this text says learner. The types of `003` are those of its published contract ([curriculum-api.md](../003-curriculum/contracts/curriculum-api.md): `InquiryRef`, `ClaimRef`, `AssessmentQuestion`, `AssessmentOption`, `TermSpec`, `AssessmentPort`, `CurriculumPort`). The domain imports no other context (the architecture tests): it holds its own pins, `InquiryPin`, `ClaimPin` and `ClaimKey` (`domain/claims.py`), with the values of `003`'s `InquiryRef` and `ClaimRef`, and `application/refs.py` converts between them at the edge; the concealed terms are the shared kernel's `TermSpec`s (`shared.lexicon`), the type that `003`'s questions use.*

| Subject | Before (words, OUT-2026-11-29) | Built (claims of published inquiries; adult learners) |
|---|---|---|
| The assessed unit | `WordRef(item_id, version)`, a word of a published item of `003` | an assessed item is a claim of a published inquiry: `ClaimRef(inquiry: InquiryRef(inquiry_id, version, content_hash), claim_id)` of `003`, compared by `(inquiry_id, claim_id)` whatever the version; its assessment questions are `AssessmentQuestion`s of `003` (`inquiry`, `question_id`, `claim_id`, `concepts[]`, `format ∈ {explain, choice}`, `text`, `options[]`, `rubric[]`, `concealed[]`); what is confined for it is the same `ClaimRef`, and the inquiry that holds it is not taught (OUT-P1). In the domain the claim is a `ClaimPin(inquiry: InquiryPin, claim_id)` and its identity a `ClaimKey(inquiry_id, claim_id)`, whose label `inquiry_id/claim_id` is what the rows, the ledger and the lock's problems name |
| The sets | `word_sets (a, b, c)` of `WordRef`s: six words per set, A and B assessed | `item_sets (a, b, c)`: A and B are tuples of `AssessedClaim(ref: ClaimPin, concealed: TermSpec[])` (six each in the draft: the claim and its concealed terms as `003` published them), with the inquiries that hold them pinned as `InquiryPin(inquiry_id, version, content_hash)`, all frozen with the lock; C is a tuple of `InquiryPin`s (taught, never assessed); the sets are disjoint in inquiries and claims, and no inquiry holds claims of both A and B |
| Eligibility | `eligibility (min_age_months, max_age_months)`, `age_months` on `Enroll` | `eligibility (bands)`, the declared age bands that the pilot admits (`adult`; `minor` only if the owner decides, OUT-Q10); the learner's band is the one that `004`'s gate reports in the enrollment's transaction (`ConsentFacts.band`; a gate that names none is read as a minor), not a field of `Enroll`; no birth date and no age in months. `BAND_ADULT`, `BAND_MINOR` and `BANDS` of `domain/protocol.py` are pinned to `family.contracts` by a contract test (`tests/contract/outcomes/test_bands_contract.py`) |
| Consent | `consent` (the guardian's), `assent_at` (the learner's) | the learner's own consent (`ConsentFacts(granted, scopes, epoch, band)`, read from the gate in the enrollment's transaction); `assent_at` only for a minor, given at or before the enrollment (`assent_missing` otherwise, for a minor and for a learner whose band the gate does not name); `Enroll` refuses in this order: the owner's word, an unlocked protocol, another protocol's register, a learner already enrolled, a participant key taken, missing research consent, missing assent, eligibility (the band and the placement check, `not_eligible`), enrollment days (`outside_enrollment_window`), an exhausted list |
| The assessment item | `Item(word, item_type ∈ {receptive, expressive}, prompt, choices, target_id, leak_spec)`: four pictures, or a description | `Item(question_id, claim, format ∈ {choice, explain}, prompt, options, rubric, concealed)` (`claim` a `ClaimPin`, `claim_key` its `ClaimKey`): `prompt` the stem (`text`), `options (option_id, text, correct)` for `choice` (exactly one correct; the learner is shown the texts only), `rubric (element_id, accepts[])` for `explain`, and the claim's `concealed` terms for the leak check of the stem (OUT-I2 (d)) |
| The response | `Response(index, outcome, choice_id, transcript, grade ∈ {correct, incorrect, doubtful})` | `Response(index, outcome, choice_id, transcript, found, score, grade)`: for a `choice` question the option chosen (by selection, or its letter said or typed) and `score ∈ {0, 1}`; for an `explain` question the transcript (learner data under the `research` scope), `found` the rubric elements that the deterministic term matcher found in the words, `score ∈ [0, 1]` the share found, and `grade ∈ {confident, doubtful}` as `001` reads it (band Low is `doubtful`: heard with low confidence, or pasted, `001` TUT-D7) |
| Protocol content | `receptive_sets_per_word`, `target_monthly_price_cents`, the draft's Korean schedule with `blackout_days` of Seollal, the price endpoints `SC-OUT-11`, `SC-OUT-11b` and the offer fields | `questions_per_claim = QuestionsPerClaim(choice, explain)` (draft: 2 and 1), `target_monthly_price_cents` unset in the draft (owner-defined, OUT-Q4), a relative schedule, `ScheduleRules` (`pre` day 0, `teaching` days 1 to 14, `immediate_post` day 15, `delay_window_start` 15, `delayed_post` from day 22, all counted from the learner's own enrollment day), with the owner's `enrollment` dates and `blackout` days and a `utc_offset_minutes` of zero unless the owner decides, no price endpoint and no offer field |
| Endpoints | `RULE_ENDPOINTS`: five guardrails and eight primary shares | five guardrails and seven primary shares (`SC-OUT-11` withdrawn); `SC-OUT-4` is on the `choice` questions and `SC-OUT-4b` on the `explain` questions; `SC-OUT-5b` and `SC-OUT-11b` removed; `SC-OUT-10` is independent articulation (the counts of resolved questions by evidence: `independent`, `unverified`, `supported`, `explained`) |
| Lock problems | `no_primary_endpoint`, `threshold_not_ratified`, `randomization_invalid`, `word_sets_invalid`, `schedule_invalid`, `analysis_invalid`, `rule_endpoints_missing`, `eligibility_invalid`, `assessment_invalid`, `price_invalid`, `rule_invalid` | the same codes, with `word_sets_invalid` read as `item_sets_invalid` (empty, unequal or overlapping sets, a claim with no specific concealed term (OUT-Q20), an inquiry that holds claims of both A and B, or one of C that also holds an assessed claim), `assessment_invalid` (no `choice` question asked per claim, the primary endpoint's instrument, or a blind-review share outside 0 to 100) and `price_invalid` (no target monthly price: the draft cannot be locked until the owner defines one) |
| Snapshot `lessons` rows | `participant_key, local_day, end_kind, learner_initiated, paused, resumed_within_7_days, resumes, resume_mismatches, guardian_help, invariants_ok` | the same without `learner_initiated` and `guardian_help`, with `independent`, `unverified`, `supported` and `explained` (SC-OUT-10); `local_day` (a date) becomes `day`, an integer counted from the learner's enrollment day, so that no snapshot row holds a calendar date of a learner; `end_kind` `learner_stopped` is `learner_stopped` |
| Snapshot `assessments` rows | `participant_key, test, condition, item_type, word, item_index, correct` | `participant_key, test, condition, format, claim, item_index, score` (`claim` the inquiry and claim ids; `score` an exact fraction in [0, 1]: 0 or 1 for `choice`, the share of rubric elements found for `explain`) |
| Snapshot `surveys` rows | `… prices (too cheap, cheap, expensive, too expensive), outside_exposure` | the same without `prices` |
| Snapshot `offers` rows and the `offer:<learner_id>` stream | an offer's outcome and `accepted_within_window` | **dormant**: the table and the stream stay as records that nothing performs (OUT-D12, OUT-D24); no endpoint reads them |
| Exposure index | `SessionFact(session_id, words, concealed, started_at, closed_at)` by word | `claims` and `concealed` (sets of `ClaimKey`) are the claims of the session's frozen plan (`plan.claims[]`, each with its inquiry) and the claims of its frozen `heldOut` (`held_out_refs[]`), compared by inquiry id and claim id: read from `001`'s published `SessionStarted@v2` |
| The lifecycle consumer | `SessionStarted@v1`, `SessionClosed@v1` (the reason `LearnerStopped`) | `SessionStarted@v2`, `SessionPaused@v2`, `SessionResumed@v2` and `SessionClosed@v2` (the reason `LearnerStopped`; the reasons `TimeBudget`, `Safety`, `GuardianStopped`, `ConsentRevoked`, `Abandoned` and `ProtocolWindow` are unchanged); a `@v1` row is dropped as `unknown_schema` (the earlier design enrolled nobody) |
| Assessment port | `AssessmentPort` of `003`: assets of an item version (pictures, description) | `AssessmentPort.assessment_questions(refs: Sequence[InquiryRef])` of `003`: the questions of every claim of the pinned published versions, `explain` and `choice`; the protocol pins the inquiry versions and a question of another version is refused (OUT-D29, OUT-Q13); the receptive instruction and the Korean line no longer exist |
| The held-out port | `HeldOutPort.held_out(learner_id, tx) -> frozenset[ItemRef]` | `frozenset[ClaimRef]` (`001`'s [ports.md](../001-tutoring/contracts/ports.md) already reads it so) |

## 1. Values

| Value | Definition |
|---|---|
| `learner_id` (`child_id` before the rename of 2026-12-06) | `004-family`'s pseudonymous learner id (a short identifier of letters, digits and `_ . : -`, at most 100). It appears in the register and in the rows that belong to one learner, never in a snapshot |
| `participant_key` | The pseudonym of an enrollment, made when the learner enrolls (OUT-D17); a snapshot's rows and the analysis name a learner by it and by nothing else. Unique among enrollments |
| `ClaimPin`, `ClaimKey` | `ClaimPin(inquiry: InquiryPin, claim_id)`: a claim of a published inquiry at the version that the protocol pins, with the values of `003`'s `ClaimRef` (`curriculum.contracts.ClaimRef` is what crosses a port; `application/refs.py` converts). Claims are compared by `ClaimKey(inquiry_id, claim_id)`, whatever the version; its label `inquiry_id/claim_id` is what a row and the ledger store. It replaces `WordRef(item_id, version)` (section 0) |
| `OwnerWord` | `(action, reference, given_at)`: the explicit value that every owner-only transition requires (OUT-D24). `reference` names the owner's message and is never its text. Only a test constructs one |
| `Rejection` | `shared.result.Rejection(code, detail)`; the details are fixed texts that never quote a learner's data or an answer |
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
| `register:<register_id>` | `EnrollmentRegister` (all `Enrollment`s) | `OpenRegister`, `Enroll(learner_id, participant_key, consent, assent_at, placement_ok, stratum, word, at)`, `Withdraw(learner_id, reason, at)`, `OpenDelayWindow(learner_id, still_open, at)`, `Complete(learner_id, at)` | `RegisterOpened(register_id, protocol_hash)`, `Enrolled(seq, learner_id, participant_key, arm, stratum, consent_epoch, assent_at, owner_ref, at)`, `Withdrawn(learner_id, reason, at)`, `DelayWindowOpened(learner_id, at)`, `EnrollmentCompleted(learner_id, at)` |
| `assessment:<learner_id>:<session_id>` (a learner id may hold a colon, so the sessions of a learner are read by the prefix and kept only if they name the learner; the service's session ids hold none) | `AssessmentSession` | `Begin`, `Prompt(index, at, exposure)`, `Repeat(index, at)`, `RecordResponse(response, at)`, `Acknowledge(index, at)`, `End(at)`, `Withdraw(reason, at)` | `Begun(session_id, learner_id, kind, items, at)`, `Prompted(index, text, at)`, `Repeated(index, text, at)`, `ResponseRecorded(response, at)`, `Acknowledged(index, text, at)`, `Ended(at)`, `Withdrawn(reason, at)` |
| `decisions:<protocol_hash>` | `AcceptanceDecisions` | `Issue(protocol, snapshot, analysis, word, at)` | `DecisionIssued(decision)` |
| `offer:<learner_id>` | `Offer` | `RecordOffer(learner_id, terms_ref, at, word)`, `ImportAcceptance(billing_ref, at, word)`, `ImportDecline(at, word)`, `Expire(at)` | `OfferRecorded(learner_id, terms_ref, made_at, closes_at, owner_ref)`, `AcceptanceImported(billing_ref, at)`, `DeclineImported(at)`, `OfferExpired(at)` |
| `survey:<learner_id>` | `SurveyLog` | `Submit(instrument_id, answers, at)` | `SurveySubmitted(instrument_id, answers, at)` |

**`ProtocolContent`** (`domain/protocol.py`): `version`, `eligibility (bands)`, the relative `schedule` (`ScheduleRules`: the windows `pre`, `teaching`, `immediate_post` and `delayed_post` and the day `delay_window_start`, in days from the learner's enrollment day; the owner's `enrollment` dates and `blackout` days; `utc_offset_minutes`),
`item_sets (a, b, c)`, the `randomization` list (one arm per sequence number, blocks of four, two of each arm) and its
seed, the `endpoints (endpoint_id, role, op, threshold, group, ratified, mandatory, interval_floor)`, the decision `rule
(learning_endpoint, tolerance, max_missed_groups, no_go_ceiling)`, the `analysis` plan `(estimator, seed, draws, interval_percent)`,
`target_enrolled`, `target_monthly_price_cents`, `questions_per_claim (choice, explain)` and `blind_review_percent`. `Lock` refuses content (`lock_problems`) with no mandatory primary endpoint, a threshold that is not ratified, a randomization list that is shorter than the target or is not made of blocks of four with two of each arm, item sets that are empty, unequal or overlapping, that put an inquiry in both A and B or in C beside an assessed claim, or that hold a claim with no concealed term, an invalid schedule (no enrollment days, steps out of order, a delayed test before its seven days, a teaching window that is not fourteen days) or an invalid analysis plan, and (OUT-D28) an endpoint that the decision rule judges that is missing, has another role or is only reported (`RULE_ENDPOINTS`: five guardrails and seven primary shares), eligibility bands that admit nobody or that the gate does not know, no `choice` question per claim or a blind-review share outside 0 to 100, no target monthly price, and a rule with a negative or too large tolerance or a negative number of tolerated groups (codes `no_primary_endpoint`, `threshold_not_ratified`, `randomization_invalid`, `item_sets_invalid`, `schedule_invalid`, `analysis_invalid`, `rule_endpoints_missing`, `eligibility_invalid`, `assessment_invalid`, `price_invalid`, `rule_invalid`); the draft of [pilot-protocol.md](./pilot-protocol.md) is such content and stays a draft.

**`Enrollment`**: `seq`, `learner_id`, `participant_key`, `arm ∈ {A, B}` (the set taught; the other is held out), `stratum ∈ {typical,
speech_language_difference}`, `consent_epoch`, `assent_at`, `enrolled_at`, `status ∈ {Active, Withdrawn, Completed}`,
`window_opened_at`, `ended_at`, `withdrawn_reason`. `next_seq = 1 + max(allocated)`; a sequence number is never reused, and
`Withdraw` and `Complete` change the status and the end only (OUT-I3).

**`AssessmentSession`**: `session_id`, `learner_id`, `kind ∈ {pre, post, delayed}`, `items` in the learner's locked order,
`cursor`, `phase ∈ {prompt_due, awaiting_response, ack_due}`, `responses`, `moves`, `status ∈ {Running, Ended, Withdrawn}`.
An `Item` is `(question_id, claim, format, prompt, options, rubric, concealed)`: a `choice` item has a stem and options (exactly one holds), an `explain` item a stem and the rubric of its claim, and both carry the concealed terms of their claim, which the stem must not state (`stem_leaks`). A `Response` is `(index, outcome ∈ {answered,
refused, no_response}, choice_id, transcript, found, score, grade ∈ {confident, doubtful})`; the transcript is learner data
(`RedactedText`) that the codec reveals only into the log, under the research scope, and that no snapshot, row or error holds.

**Exposure index**: `SessionFact(session_id, claims, concealed, started_at, closed_at)` per session, the claims being `ClaimKey`s (one row per `(learner_id,
session_id)` in `outcomes.ledger_session`), with set semantics: a duplicate is a no-op, a conflicting redelivery leaves the first
record, a close that arrives before its start is kept until the start arrives. `Exposure.merged(authoritative, ledger)` lets `001`'s
own session index win for the sessions it holds (OUT-I4 S3).

**`Decision`**: `(protocol_hash, snapshot_hash, analysis_digest, seed, numbers, outcome, owner_ref, issued_at)`, where `numbers` are
the observations the rule read (`value`, `lower`, `upper`, exact) and `outcome` is `(result ∈ {go, iterate, no_go},
failed_guardrails, missed_groups, learning_met)`.

## 4. The snapshot's tables

`Snapshot(protocol_hash, taken_at, tables, hash)`. The tables (`domain/rows.py`) hold no learner id, no name, no contact and no
transcript: counts, flags, scores and days.

| Table | Row |
|---|---|
| `enrollments` | `participant_key, arm, stratum, status` |
| `lessons` | `participant_key, day, end_kind, paused, resumed_within_7_days, resumes, resume_mismatches, independent, unverified, supported, explained, invariants_ok` (`day`: counted from the learner's enrollment day; `end_kind`: completed, learner_stopped, time_budget, abandoned, consent, safety, guardian, protocol, open; `EndKind.of_lifecycle(status, reason)` makes it from `001`'s `SessionClosed@v2`, none for a reason it does not know) |
| `latencies_ms` | the pilot's `MoveCommitted.latency_ms` values |
| `incidents` | `critical` |
| `reviews` | `graded, rubric_2a_at_least_3, premature_reveals, withheld_help` (one reviewer-reviewed batch) |
| `assessments` | `participant_key, test, condition (taught or held_out), format (choice or explain), claim (`inquiry_id/claim_id`), item_index, score` (an exact fraction in [0, 1]) |
| `surveys` | `participant_key, instrument_id, satisfaction, would_continue, recommend, outside_exposure` (the open answer is kept with the response and never exported; no price is asked, OUT-D12) |
| `offers` | `participant_key, outcome (open, accepted, declined, expired), accepted_within_window` (dormant, OUT-D12: the table stays, empty while no offer is recorded) |
| `costs` | `route, processor, category, amount_micro_usd, local_day` |

## 5. Storage (`adapters/migrations/0001_outcomes.sql`, schema `outcomes`)

| Table | Holds | Enforced by the database |
|---|---|---|
| `event_log (stream, seq, scope, learner_id, type, payload)` | every stream above | primary key `(stream, seq)` (a concurrent writer of one stream fails, never both succeed); `UPDATE`, `DELETE` and `TRUNCATE` refused by triggers (OUT-I1, OUT-I5 S3), except the deletion below; `scope` is a function of the stream (`cohort`: `protocol:*`, `decisions:*`; `ops`: `register:*`; `learner`: the rest, the learner's own scope) and a learner-scoped row names its learner |
| `enrollment_state` | the register's read model of one learner, written in the transaction that appends the register's events | unique `seq` and unique `participant_key` (OUT-I3 (d)); a trigger refuses any change of `seq`, `arm`, `learner_id` and `participant_key` and any delete (OUT-I3 (a)); status, end and reason are consistent by `CHECK` |
| `ledger_session` | the exposure index | `closed_at >= started_at` |
| `register_lock`, `learner_lock` | the rows that a transaction locks: the register `FOR UPDATE`, a learner `FOR SHARE` (a session's start reading the held-out set) or `FOR UPDATE` (an administration, the delay-window job, a consumer), always in that order (OUT-P1 S1, OUT-I4 S3) | |
| `snapshot (snapshot_hash, protocol_hash, taken_at, content)` | the canonical text that was hashed | `snapshot_hash = sha256(content)` by `CHECK`; never updated or deleted (OUT-I5 S1) |

Row-level security is enabled and **forced** on every table that holds a learner's data. A transaction sees the `cohort` rows, the
rows of the learner it is scoped to (`app.learner_id`) and, as the pilot's operations (`app.role = 'ops'`), all rows (PLT-P2); a
learner-scoped transaction that asks about another learner gets `InsufficientPrivilegeError`, never a row.

**Deletion** (`family.deletion`, FR-FAM-7): `outcomes.purge_learner(learner_id)` deletes the learner's own rows (assessments, offer, surveys,
ledger, lock), replaces the learner id in the register with a tombstone and keeps the enrollment's number, arm and participant key, so that
the frozen snapshots, which hold participant keys only, stay complete and nothing links them to the learner (OUT-D17; whether counsel
accepts this reading is OUT-Q8). It is the one change that the log allows.
