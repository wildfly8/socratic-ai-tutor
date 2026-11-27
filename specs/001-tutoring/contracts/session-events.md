# Contract: session events (published language)

**Owner**: `001-tutoring` · **Consumers**: `002-learner-progress`, `004-family`, `005-safety`, `007-evaluation`,
`008-outcomes` · **Last amended**: 2026-11-27 (TUT-2026-11-27 c)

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
| `SessionStarted@v1` | `learner_id`; `plan_ref {plan_id, version, content_hash}`; `plan {steps[], params, objectives[{item_ref, kind: new or review}]}`; `held_out_refs[]`; `epoch: 1` | The frozen plan of [data-model.md](../data-model.md) §2 |
| `ResponseRecorded@v1` | `pid`; `qid?`; `text` (redacted); `classification`; `grade?` (`Confident` or `Doubtful`, exactly for `Correct`); `asr_confidence`; `matcher_score?`; `matcher_band?`; `classifier_model?`; `stop_floor?`; `input_verdict_ref` | `Unsafe` carries the escalation's verdict; `grade` is an additive field (TUT-2026-11-27 c): a v1 event without it is read as `Doubtful` when `Correct` |
| `MoveCommitted@v1` | `move`; `text`; `verdict {id, text_hash, policy_version, kind}`; `pid?`; `qid?`; `hint_after?`; `redirects_after?`; `frus_after?`; `envelope[]`; `policy_reason`; `realizer {model or "fallback"}`; `attempts`; `latency_ms` | Explainability (FR-TUT-15) |
| `QuestionResolved@v1` | `qid`; `objective {item_id, version}`; `kind: Elicit or Check`; `step`; `outcome: Correct, Revealed or Unfinished`; `grade?` (for `Correct`); `hint`; `frus` | Learning evidence (§9 of the data model): a `Check` with `Correct`, hint 0 and `Confident` is independent recall; with `Doubtful`, unverified recall; `frus` is for audit, never for reports (LRN-I4) |
| `SessionPaused@v1` | `reason: Disconnected, NoResponse or GuardianPaused` | |
| `SessionResumed@v1` | `epoch`; `gap_s`; `discard`; `connection_id` | |
| `SessionClosed@v1` | `status: Completed or Ended`; `reason?` | Last event of a stream |

## Outbox topics

| Topic | Events | Consumer and use |
|---|---|---|
| `tutoring.evidence` | `QuestionResolved` (not `Unfinished`) | `002-learner-progress`: evidence (LRN-P1) |
| `tutoring.safety` | `ResponseRecorded` with `Unsafe`: `{session_id, learner_id, event_id, input_verdict_ref, category}` | `005-safety`: incident and guardian notification (SAF-P1) |
| `tutoring.lifecycle` | `SessionStarted`, `SessionPaused`, `SessionResumed`, `SessionClosed` | `004-family` (portal display), `008-outcomes` (metrics) |

## Rules

- Additive change: a new optional field in the same version. Anything else: a new version and an upcaster with its
  property test (O5); consumers accept both versions until the old one is gone from every stream.
- `text` fields hold redacted text only (`005-safety`); no audio, no unredacted transcript, ever.
- A child's deletion (`004-family` FAM-P1) purges the streams; consumers purge their derived data on the
  `family.deletion` event.
- Mapping: `learner_id` here is `004-family`'s `ChildId`.
