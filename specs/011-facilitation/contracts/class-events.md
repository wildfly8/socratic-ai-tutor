# Contract: class events

**Owner**: `011-facilitation` · **Consumers**: `002-learner-progress`, `004-family`, `005-safety`, `007-evaluation`, `008-outcomes` · **Last amended**: 2026-12-02 b (FAC-2026-12-02 b: the codec and the topics built in `arkacademy.facilitation.contracts`; two events added)

The published language of `ClassSession`. Events are `Type@vN`, immutable, versioned, carried through the transactional outbox of
`009-platform` (at least once, ordered per class), and importable only from `arkacademy.facilitation.contracts`. Every event carries
`class_id`, `event_id`, `version`, `at` and pseudonymous ids; **none carries the text of an unattributed utterance, a transcript of the
teacher, audio, a frame or a guardian's contact** (FAC-I6 S5, FAC-D13, PLT-P1). The text of a `Known` utterance is the redacted
transcript that `006` delivered, kept only where named below.

## The class's own stream (the event store of the aggregate; every event of data-model.md §4)

`ClassOpened`, `ChildAdmitted`, `EligibilityChanged`, `ParticipantRemoved`, `ClassStarted`, `PhaseEntered`, `PhaseAdvanced`,
`ClosingEntered`, `BreakoutOpened`, `BreakoutClosed`, `TeacherAcknowledged`, `SpeechObserved`, `MoveCommitted`, `LumiSpeechEnded`,
`FloorYielded`, `FloorFreed`, `TurnOpened`, `TurnEnded`, `ChildCredited`, `ChildReleased`, `TeacherCommandApplied`, `DriftSignalled`, `DriftEased`, `DriftCleared`,
`LadderStepped`, `HandedBack`, `SafetyHoldRaised`, `ClassResumed`, `ClassEnded`. The consumers below read the **published projections**,
not this stream; `007` reads the stream's shape (ids, codes, counts and times) through the facilitation harness.

## Published projections (outbox topics)

| Topic | Consumer | Produced from | Carries | Never carries |
|---|---|---|---|---|
| `facilitation.participation` | `004` | `ChildAdmitted`, `ParticipantRemoved`, `ClassEnded` | `child_id`, `class_id`, minutes of this class (the class pair of the daily ledger, FAM-D28), reason of leaving | anything about what was said |
| `facilitation.practice` | `002` | `ChildCredited` only | `GroupPracticeObserved@v1 {child_id, class_id, utterance_id, item_id?, redacted_text, attribution {source, confidence}, tau, independent: false, grade_at_most: Doubtful, plan_ref, phase}` | an `Unattributed` utterance, a `Known` one below `τ`, a silent or declined turn; mastery (FAC-D16: `002` ignores the topic until it amends, FAC-Q13) |
| `facilitation.alert` | the console (and `005`) | `HandedBack`, `SafetyHoldRaised`, `BreakoutClosed(AckLost)`, `FacilitatorLost` (from the console's heartbeat path) | `TeacherAlert {class_id, room_id, kind, participant_nickname?, category_general, at}` as `005` defines it | a transcript, a guardian's contact, a household datum |
| `facilitation.escalation` | `005` | `SafetyHoldRaised` | `AttributedEscalation(child_id, category, source_event_id)` or `UnattributedEscalation(room_id, reason, category, source_event_id)`; the unattributed one names no child, and the gate is not blocked on a guess (SAF-D26) | the unattributed utterance's text (a transient classification keeps none) |
| `facilitation.session` | `007`, `008` | the whole stream | the class's shape: plan ref and version, phases entered and their times, rounds, invitations, turns per child (pseudonymous), declines, releases, hand-backs, rung reached, time to re-anchor, teacher commands, resume points, the end reason | any child's words |

## Payload rules

- A child is a pseudonymous `child_id` (`004`'s `ChildId`); a teacher is an operator id; the nickname appears only in an alert and in the
  roster the console shows.
- `attribution.confidence` and `tau` are recorded on every credit and every evidence event (FAC-I6 (c)); a consumer that wants to test the
  rule has everything it needs in the event.
- Upcasters map `@vN` to `@vN+1` and are the identity on the fields the invariants mention (O5). A consumer ignores an unknown topic and an
  unknown field.
- Redelivery: every event has a stable `event_id`; a consumer is idempotent on it (LRN-P1 for `002`, FAM-P1 for `004`).
- After revocation or deletion of a child (`004`), no projection names the child: the nightly audit compares the topics with the gate's history
  (SC-FAM-4); the removal event is the last row.

## As built (FAC-2026-12-02 b)

`arkacademy.facilitation.contracts` publishes the codec: `encode_event(event) -> Encoded(type_ref, cmd_id, at, payload)`,
`decode_event(type_ref, cmd_id, at, payload) -> Event | Undecodable` (total: a fixed reason, `unknown_type` or `malformed`, never the
row), `upcast(name, version, payload)` over the table `UPCASTERS` (empty: every event is `@v1`; a missing step is `malformed`), the
topics (`TOPIC_PARTICIPATION`, `TOPIC_PRACTICE`, `TOPIC_ALERT`, `TOPIC_ESCALATION`, `TOPIC_SESSION`) and `topics_of(event)`, which says
which topics an event feeds: every event feeds the session topic; `ChildAdmitted`, `ParticipantRemoved` and `ClassEnded` the
participation minutes; `ChildCredited` only the group practice; `HandedBack`, `SafetyHoldRaised` and `BreakoutClosed(AckLost)` the
alerts; `SafetyHoldRaised` the escalation. The payload builders of the projections (`GroupPracticeObserved`, `TeacherAlert`, the
escalations) are the application layer's and are not built.

- **Attribution on the wire** is the shape of `006-voice`'s room protocol: `{"known": {"participant", "source", "confidence"}}` or
  `{"unattributed": {"reason"}}`; `encode_attribution` and `decode_attribution` are the only code that writes or reads it, a credit's
  row refuses an unattributed one, and `tests/unit/facilitation/test_codec.py` pins the shape (and compares it with `006`'s published
  type as soon as `arkacademy.voice.contracts` has one: the test skips until then).
- **No text of an unattributed utterance** reaches any payload: `SpeechObserved` carries `text` only for a `Known` child (checked in the
  row of every observation in the codec tests and in the in-memory store's outbox).
- The class's own stream stores the child's nickname in `ChildAdmitted` (needed to word an invitation after a restart); it is never in a
  published projection (the alert of `005` carries the nickname by its own contract).

## The session topic as built (2026-12-02 d, FAC-D27)

Payload: `{class_id, event_id: "<class>:<index>", type_ref, cmd_id, at, payload}` for every event, the payload redacted by `contracts.session_row`
(nickname replaced by the pseudonymous id; the redacted text of an utterance and the text of a move dropped). `008` decodes it with
`decode_event`. `ClassOpened@v1` carries `held_out` (`item_id@version`, sorted), the class's frozen held-out words; an older row has none.
