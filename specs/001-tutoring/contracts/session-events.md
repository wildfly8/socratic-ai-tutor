# Contract: session events (published language)

**Owner**: `001-tutoring` · **Consumers**: `002-learner-progress`, `004-family`, `005-safety`, `007-evaluation`, `008-outcomes` · **Last amended**: 2026-12-03 (TUT-2026-12-03 d: the codec is built and its public names are pinned, `safety_row` is new (the `tutoring.safety` row with the audience), the Stop control's text and the `frus` of a resolution are written down; TUT-2026-12-03 c: the published subset of `SessionStarted@v2` names each claim's `inquiry`, a claim id being unique only within its inquiry; TUT-2026-12-03 b: version 2 for the inquiry session, version 1 withdrawn; before: TUT-2026-11-29, the shape of a published step, the echo after a reveal, the decoder's totality)

The session's event stream is the source of truth of a session (TUT-D2) and the published language of this context. Consumers receive events through the transactional outbox (written in the committing
transaction) or read them from the read replica's `tutoring.events` view granted to them; no consumer writes them.

**Version 1 is withdrawn (TUT-D38).** The first release of this language described vocabulary lessons (words, hints, reveals). Nothing was deployed, so no stream of it exists outside tests, and **every event
below is `@v2` from its first row**: a stream is one version, so the lifecycle events, whose shapes hardly changed, are `@v2` too. There is **no upcaster**: the decoder answers `Undecodable("unknown_type")` for a
`@v1` schema, and the first change that needs an upcaster (a `@v3`) carries one with its property test (invariants.md, O5). A consumer written for `@v1` is rewritten, not adapted: the table "Reading
`@v1`" says what became what.

## Envelope (every event)

| Field | Type | Note |
|---|---|---|
| `event_id` | UUIDv7 | Unique, time-ordered |
| `session_id` | UUID | Stream id |
| `version` | int | 1..n per session, gapless |
| `cmd_id` | hex | The command that produced it (TUT-D3); several events may share one |
| `type`, `schema` | text | e.g. `QuestionResolved`, `QuestionResolved@v2` |
| `at` | timestamptz (UTC) | Command time (`now`) |
| `payload` | json | Below |

## Events (v2)

A `term_spec` is `{forms[], allow_patterns[]}`: `003-curriculum`'s published term spec (a form is a word or a phrase). A `claim_ref` is `{inquiry_id, version, claim_id}`.

| Event | Payload | Note |
|---|---|---|
| `SessionStarted@v2` | `session_id`; `learner_id`; `audience: adult or minor`; `jurisdiction?` (the learner's declared jurisdiction, or none); `sources[{inquiry_id, version, content_hash}]`; `plan {steps[], claims[], held_out[], params, fallbacks[]}`; `held_out_refs[]` (claim refs); `consent_epoch_at_start`; `epoch: 1`. A step is `{kind: Frame, Guide or Summarise, inquiry {inquiry_id, version}, question?, claim?, review?}` (`question` and `claim` are ids within the inquiry, for a `Guide` step; `review` is true for a question about a concept due from an earlier session). A claim is `{claim_id, inquiry {inquiry_id, version}, concepts[], rubric[{id, accepts[term_spec]}], concealed[term_spec], misconceptions[{id, trigger: term_spec}]}` (the probing and the challenging text of each misconception are among the `fallbacks[]`). `held_out[]` is `{claim_ref, concealed[term_spec]}`. `params` is `{ladder_levels, redirects, follow_ups, frustration_threshold, budget_s, wrap_up_reserve_s, discard_gap_s}` (numbers only; `ladder_levels` is always 4 in this version, published so that a reader need not know the constant). `fallbacks[]` is `{step?, move, variant?, text, verdict {id, text_hash, policy_version, kind}}` (`variant` is the scaffold level 1 to 4, or the id of the misconception a `Probe` or a `Challenge` answers; a `Probe` without a `variant` is the step's generic one) | The frozen plan of [data-model.md](../data-model.md) §2. The stored event holds the whole plan and the consent epoch the session started under, so that a rehydrated session depends on nothing but its log (TUT-I8 (f)); consumers read the published subset (`learner_id`, `audience`, `sources`, the steps, each claim's `claim_id`, `inquiry {inquiry_id, version}` and `concepts`, `held_out_refs`, `params`) and ignore the rest. **A `claim_id` is unique only within its inquiry, so a claim is always named with its `inquiry`, as the triple `{inquiry_id, version, claim_id}` (a `claim_ref`)**: `008-outcomes` builds its exposure index from `claims[]` and `held_out_refs`, and `007-evaluation`'s harness reads the same fields, each by that triple and never by `claim_id` alone. The rubric and the concealed terms are in the stored event and in no outbox row to a consumer that does not need them |
| `ResponseRecorded@v2` | `pid`; `qid?`; `text?` (redacted; none for a `Silence`); `label: Claim, Question, Uncertain, OffTopic, Stop, Frustrated, Disclosure or Silence`; `band: High or Low`; `found[]` (the ids of the rubric elements the term matcher found in the words, sorted); `misconception?` (the id of the first misconception whose trigger was found); `reading?: Covers, Partial or Misses` (only for a response to an open question); `grade?: Confident or Doubtful` (exactly when `reading` is `Covers`); `modality: voice, typed or control`; `asr_confidence?` (a spoken contribution); `pasted?` (a typed one); `classifier_model?`; `stop_floor?`; `input_verdict_ref`; `category?` (the escalation's category of a `Disclosure`, the `category` of the `tutoring.safety` row) | `found`, `misconception`, `reading` and `grade` are computed by the aggregate from the words and the rubric (data-model §5a), never given by the application or a model; they are recorded so that nothing recomputes them. `text` is none exactly when the label is `Silence`: a `Stop` control carries the text of the control itself, a fixed non-empty text (`decide` refuses the command otherwise, `label_text_mismatch`; TUT-2026-12-03 d). `qid` is the open question the answered prompt belongs to: the reply to the check-in of an `Explain` has none, because the move itself resolved the question (TUT-I3 (b), data-model §7) |
| `MoveCommitted@v2` | `move: Frame, Ask, Probe, Challenge, Scaffold, Explain, Acknowledge, Summarise, Redirect, ReEngage, WrapUp or SafeResponse`; `text`; `verdict {id, text_hash, policy_version, kind}`; `pid?`; `qid?`; `ladder_after?` (a `Scaffold`: its level 1 to 4); `redirects_after?` (a `Redirect`, or a `ReEngage` after a silence); `follow_after?` (a `Probe` or a `Challenge`); `frus_after?`; `misconception?` (the error a follow-up answers); `envelope[]`; `policy_reason`; `realizer {model or "fallback"}`; `attempts`; `latency_ms` | Explainability (FR-TUT-15). `policy_reason` is one of `safety_hold`, `stop_or_budget`, `re_engage`, `lesson_done`, `next_step`, `acknowledge`, `articulated`, `learner_asked`, `frustrated`, `redirect`, `challenge`, `probe`, `next_scaffold`, `ladder_spent` or `override` (the move committed is not the policy's choice): data-model §6, TUT-D26. An `Acknowledge` that credits a question carries its `qid`, and the `QuestionResolved` follows in the same command; an `Acknowledge` without a `qid` answers the check-in. An `Explain` carries a `pid` (its check-in is a prompt) and the `qid` of the question it resolves; the reply to it carries no `qid` (see `ResponseRecorded`) |
| `QuestionResolved@v2` | `qid`; `claim {inquiry_id, version, claim_id}`; `concepts[]` (the claim's concept ids); `step`; `review`; `outcome: Articulated, Explained or Unfinished`; `evidence?: Independent, Unverified, Supported or Explained` (not for `Unfinished`); `grade?` (for `Articulated`); `ladder` (the scaffold level reached); `follow`; `frus` | Understanding evidence (§9 of the data model), decided by the domain: `Independent` is an independent articulation (the learner's own words, covering the rubric, confidently heard, at a scaffold level below 3); `Unverified` the same but hedged or not confidently heard; `Supported` an articulation after an example or a partial explanation; `Explained` an explanation. `ladder`, `follow` and `frus` are for audit, never for reports (LRN-I4); `frus` is the frustration after the contribution the move reacted to: an `Explain` records `q.frus` plus the weight of the contribution it answered, an `Acknowledge` and a close record it as it was (TUT-2026-12-03 d) |
| `SessionPaused@v2` | `reason: Disconnected, NoResponse or GuardianPaused` | |
| `SessionResumed@v2` | `epoch`; `gap_s`; `discard`; `connection_id` | |
| `SessionClosed@v2` | `status: Completed or Ended`; `reason?: LearnerStopped, TimeBudget, Safety, GuardianStopped, ConsentRevoked, Abandoned or ProtocolWindow`; `active_s` | Last event of a stream. `active_s`: the seconds the session was `Active` (not `Paused`), the same figure the application passes to the learner gate's `release` as `used_s`; `002-learner-progress` reports the sessions and minutes from it (LRN-Q3). A close without it is `Undecodable("missing_active_time")`, never zero: the aggregate has no value for it |

### Reading `@v1`

| `@v1` | `@v2` |
|---|---|
| `classification` (`Correct`, `Partial`, `Incorrect`, `DontKnow`, `Silence`, `OffTopic`, `Frustrated`, `StopRequest`, `Unsafe`), `grade` given with `Correct` | `label` (`Claim`, `Question`, `Uncertain`, `OffTopic`, `Stop`, `Frustrated`, `Disclosure`, `Silence`) and `band`; `reading` and `grade` are computed from `found` and `misconception` |
| `hint_after`, `Hint`, `Reveal`, `Confirm`, `Narrate`, `AskOpen`, `Recap` | `ladder_after`, `Scaffold`, `Explain`, `Acknowledge`, `Frame`, none, `Summarise` |
| `QuestionResolved` with `objective {item_id, version}`, `kind` (`Elicit` or `Check`), `outcome` `Correct(h, g)`, `Revealed` | `claim`, `concepts[]`, `review`, `outcome` `Articulated`, `Explained`, with `evidence` and `grade` |
| steps `Narrate`, `AskOpen`, `Elicit`, `Check`, `Recap` with `o`, `objective`, `conceals`, `l1`; `objectives[]` with leak specs; `held_out_refs` of words | steps `Frame`, `Guide`, `Summarise`; `claims[]` with rubrics, concealed term specs and misconceptions; `held_out_refs` of claims |
| `plan_ref`, `params` with `hint_levels` and `l1_support` | `sources[]`, `params` of numbers (the ladder has four fixed levels, TUT-D6) |
| end reason `LearnerStopped` | `LearnerStopped` |

## Outbox topics

Every outbox row, on every topic, carries the envelope (`event_id`, `session_id`, `type`, `schema`, `at`) and the `learner_id` of the session (the relay reads it from `session_index` inside the committing
transaction), so that a consumer opens its own learner-scoped transaction without reading `tutoring` tables (`009-platform` PLT-P2, `002-learner-progress` LRN-Q3). The `tutoring.safety` row already names it.

| Topic | Events | Consumer and use |
|---|---|---|
| `tutoring.evidence` | `QuestionResolved` (not `Unfinished`) | `002-learner-progress`: understanding evidence per concept (LRN-P1) |
| `tutoring.safety` | `ResponseRecorded` with `Disclosure`: `{session_id, learner_id, audience, event_id, input_verdict_ref, category}` | `005-safety`: incident and notification (SAF-P1); the `audience` is additive (`005` adopted it, SAF-D35): the learner's band as the session recorded it, which fixes the kind of recipient when the incident opens. The jurisdiction is not on the row: the safe response was chosen at the session, from `SessionStarted` |
| `tutoring.lifecycle` | `SessionStarted`, `SessionPaused`, `SessionResumed`, `SessionClosed` | `004-family` (account display), `008-outcomes` (metrics, the exposure index: the claims a session could state and the held-out claims it conceals, each named by its `claim_ref` `{inquiry_id, version, claim_id}`) |

## The codec (`socratic_ai_tutor.tutoring.contracts`, built 2026-12-03, TUT-2026-12-03 d)

`encode_event(event)` gives the row's envelope fields (`type_ref`, `cmd_id`, `at`) and its JSON-safe `payload`; `decode_event(type_ref, cmd_id, at, payload)` is total (an event or an `Undecodable(reason)` with
`unknown_type` (a schema that is not ours, a `@v1` schema, or a type that is not even text), `malformed` or `missing_active_time`, never quoting the row). `topic_of(event)` is `tutoring.evidence` for a
`QuestionResolved` that is not `Unfinished`, `tutoring.safety` for a `ResponseRecorded` with `Disclosure`, `tutoring.lifecycle` for the lifecycle events, and none for the others. `encode_plan` and `decode_plan`
carry the stored plan (the whole of §2 of the data model: the audience, the jurisdiction and the sources beside the steps, the claims, the held-out claims, the parameters and the fallbacks; in the `SessionStarted@v2` payload the audience, the jurisdiction and the sources sit at the top and `plan` holds the rest, as the table above lists them). `safety_row(event, *, session_id, learner_id, audience, event_id)` is the `tutoring.safety` row of a `Disclosure` response, `{session_id, learner_id, audience, event_id, input_verdict_ref, category}`, and none for another response. The public names are 14 (`encode_event`, `decode_event`, `topic_of`, `safety_row`, `encode_plan`, `decode_plan`, `Encoded`, `Undecodable`, the three topics and the three codes `unknown_type`, `malformed`, `missing_active_time`), pinned by `tests/unit/tutoring/test_public_api.py`; decoding what `encode_event` wrote gives the event back for every event the domain writes (`decode_event(row.type_ref, row.cmd_id, row.at, row.payload) = e`), and `rehydrate` of the decoded log is the state of the live session.

## Rules

- Additive change: a new optional field in the same version. Anything else: a new version and an upcaster with its property test (O5); consumers accept both versions until the old one is gone from every stream.
- `text` fields hold redacted text only (`005-safety`); no audio, no unredacted transcript, ever.
- A learner's deletion (`004-family` FAM-P1) purges the streams; consumers purge their derived data on the `family.deletion` event.
- Mapping: `learner_id` here is `004-family`'s learner id (the code names it `learner_id`; renamed from `child_id` on 2026-12-06, 004 T136).
