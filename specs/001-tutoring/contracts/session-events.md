# Contract: session events (published language)

**Owner**: `001-tutoring` · **Consumers**: `002-learner-progress`, `004-family`, `005-safety`, `007-evaluation`,
`008-outcomes` · **Last amended**: 2026-11-29 (TUT-2026-11-29: the shape of a published step, the echo after a reveal, the decoder's totality; before: TUT-2026-11-28 b, the stored plan, `consent_epoch_at_start`, the escalation's `category`, the codec as built)

The session's event stream is the source of truth of a lesson (TUT-D2) and the published language of this context.
Consumers receive events through the transactional outbox (written in the committing transaction) or read them from the
read replica's `tutoring.events` view granted to them; no consumer writes them.

## Envelope (every event)

| Field | Type | Note |
|---|---|---|
| `event_id` | UUIDv7 | Unique, time-ordered |
| `session_id` | UUID | Stream id |
| `version` | int | 1..n per session, gapless |
| `cmd_id` | hex | The command that produced it (TUT-D3); several events may share one |
| `type`, `schema` | text | e.g. `QuestionResolved`, `QuestionResolved@v1` |
| `at` | timestamptz (UTC) | Command time (`now`) |
| `payload` | json | Below |

## Events (v1)

| Event | Payload | Note |
|---|---|---|
| `SessionStarted@v1` | `learner_id`; `plan_ref {plan_id, version, content_hash}`; `plan {steps[], params, objectives[{item_ref, kind: new or review}]}`; `held_out_refs[]`; `epoch: 1`; and, additive (TUT-2026-11-28 b), `session_id`, `consent_epoch_at_start`, the leak spec of each objective (`objectives[].leak`), `plan.held_out[{item_ref, leak}]`, `plan.fallbacks[{step?, move, level?, text, verdict}]`, each step's `conceals` and `l1`; each step is `{kind, o, objective, conceals, l1}`, with `o` its objective as `item@version` and `objective` the same as a reference `{item_id, version}`, both null for a step that names no word (additive, TUT-2026-11-29: `o` is the data model's name for it and what `007-evaluation`'s assertions read, `objective` is what `008-outcomes` reads; the decoder reads `objective`) | The frozen plan of [data-model.md](../data-model.md) §2. The stored event holds the whole plan and the consent epoch the lesson started under, so that a rehydrated session depends on nothing but its log (TUT-I8 (f)); consumers read the published subset and ignore the rest |
| `ResponseRecorded@v1` | `pid`; `qid?`; `text` (redacted); `classification`; `grade?` (`Confident` or `Doubtful`, exactly for `Correct`); `asr_confidence`; `matcher_score?`; `matcher_band?`; `classifier_model?`; `stop_floor?`; `input_verdict_ref`; `category?` (additive, TUT-2026-11-28 b: the escalation's category of an `Unsafe` response, the `category` of the `tutoring.safety` row) | `Unsafe` carries the escalation's verdict; `grade` is an additive field (TUT-2026-11-27 c): a v1 event without it is read as `Doubtful` when `Correct`. `qid` is the open question the answered prompt belongs to: the response to the invitation of a `Reveal` (the echo, ungraded) has none, because the move itself resolved the question (TUT-I3 (b), data-model §7; clarified TUT-2026-11-29) |
| `MoveCommitted@v1` | `move`; `text`; `verdict {id, text_hash, policy_version, kind}`; `pid?`; `qid?`; `hint_after?`; `redirects_after?`; `frus_after?`; `envelope[]`; `policy_reason`; `realizer {model or "fallback"}`; `attempts`; `latency_ms` | Explainability (FR-TUT-15). `policy_reason` is one of `safety_hold`, `stop_or_budget`, `re_engage`, `lesson_done`, `next_step`, `acknowledge`, `correct_answer`, `frustrated`, `first_redirect`, `next_hint`, `ladder_spent` or `override` (the move committed is not the policy's choice): data-model §6, TUT-D26. A `Reveal` carries a `pid` (its invitation to say the word is a prompt) and the `qid` of the question it resolves, whose `QuestionResolved` follows in the same command; the echo that answers it carries no `qid` (see `ResponseRecorded`) |
| `QuestionResolved@v1` | `qid`; `objective {item_id, version}`; `kind: Elicit or Check`; `step`; `outcome: Correct, Revealed or Unfinished`; `grade?` (for `Correct`); `hint`; `frus` | Learning evidence (§9 of the data model): a `Check` with `Correct`, hint 0 and `Confident` is independent recall; with `Doubtful`, unverified recall; `frus` is for audit, never for reports (LRN-I4) |
| `SessionPaused@v1` | `reason: Disconnected, NoResponse or GuardianPaused` | |
| `SessionResumed@v1` | `epoch`; `gap_s`; `discard`; `connection_id` | |
| `SessionClosed@v1` | `status: Completed or Ended`; `reason?`; `active_s?` | Last event of a stream. `active_s` (additive, TUT-2026-11-28): the seconds the lesson was `Active` (not `Paused`), the same figure the application passes to `ChildGatePort.release` as `used_s`; `002-learner-progress` reports the lessons and minutes from it (LRN-Q3). A close without it is read as unknown, never as zero: the decoder of `tutoring.contracts` returns `Undecodable("missing_active_time")` for such a row, because the aggregate has no value for it |

## Outbox topics

Every outbox row, on every topic, carries the envelope (`event_id`, `session_id`, `type`, `schema`, `at`) and the
`learner_id` of the session (additive, TUT-2026-11-28; the relay reads it from `session_index` inside the committing
transaction), so that a consumer opens its own learner-scoped transaction without reading `tutoring` tables
(`009-platform` PLT-P2, `002-learner-progress` LRN-Q3). The `tutoring.safety` row below already names it.

| Topic | Events | Consumer and use |
|---|---|---|
| `tutoring.evidence` | `QuestionResolved` (not `Unfinished`) | `002-learner-progress`: evidence (LRN-P1) |
| `tutoring.safety` | `ResponseRecorded` with `Unsafe`: `{session_id, learner_id, event_id, input_verdict_ref, category}` | `005-safety`: incident and guardian notification (SAF-P1) |
| `tutoring.lifecycle` | `SessionStarted`, `SessionPaused`, `SessionResumed`, `SessionClosed` | `004-family` (portal display), `008-outcomes` (metrics) |

## The codec (`socratic_ai_tutor.tutoring.contracts`, as built)

`encode_event(event)` gives the row's envelope fields (`type_ref`, `cmd_id`, `at`) and its JSON-safe `payload`; `decode_event(type_ref,
cmd_id, at, payload)` is total (an event or an `Undecodable(reason)` with `unknown_type` (a schema that is not ours, or a type that is not even text),
`malformed` or `missing_active_time`, never quoting the row) and is the upcaster: a `Correct` response or resolution stored without a `grade` is read as `Doubtful`, the
conservative reading that keeps J (O5; TUT-I7). `topic_of(event)` is `tutoring.evidence` for a `QuestionResolved` that is not
`Unfinished`, `tutoring.safety` for a `ResponseRecorded` with `Unsafe`, `tutoring.lifecycle` for the lifecycle events, and none for
the others.

## Rules

- Additive change: a new optional field in the same version. Anything else: a new version and an upcaster with its
  property test (O5); consumers accept both versions until the old one is gone from every stream.
- `text` fields hold redacted text only (`005-safety`); no audio, no unredacted transcript, ever.
- A child's deletion (`004-family` FAM-P1) purges the streams; consumers purge their derived data on the
  `family.deletion` event.
- Mapping: `learner_id` here is `004-family`'s `ChildId`.
