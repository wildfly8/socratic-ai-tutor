# Contract: ports of the facilitation context

**Owner**: `011-facilitation` · **Last amended**: 2026-12-02 (FAC-2026-12-02, proposed, not built)

Ports the application layer depends on. Signatures are Python `Protocol`s; the implementations live in `adapters/` or in the named
context's `contracts` module. Every call that leaves the process has a timeout and a typed failure, never an exception that escapes the
room's turn (FAC-P2). Names of other contexts' types are theirs; where their contract is not yet built the build uses a fake that
implements the same signature.

```python
class RoomObservations(Protocol):             # voice.contracts (006), delivered over RoomLink (voice's contracts/room-protocol.md)
    def next(self, *, timeout_s: float) -> RoomObservation | None: ...
        # SpeechObserved(room, utterance_id, attribution: Known(participant, source, confidence) | Unattributed(reason),
        #   kind: Child | Teacher | Unknown, duration_ms, redacted_text | None (only for Known), at)
        # | FloorEvent(room, track_owner | None, Started | Ended | Overlap, at)       # activity only, no text
        # | RoomConnectionEvent(Opened | Closed(reason) | FacilitatorLostNotice, connection_id)
        # at least once, the same utterance_id on every redelivery (A5); echo already excluded (VOX-I6)

class RoomSpeech(Protocol):                    # voice (006); accepts only committed utterances (FAC-P1)
    def speak(self, utterance: RoomSpeakable) -> None: ...        # RoomSpeakable: event id, room, text, verdict hash; constructible only from a committed event
    def yield_floor(self, room: RoomId, cause: YieldCause) -> None: ...   # stop the one outbound stream now (VOX-I5); the stream is never resumed
    def set_subscriptions(self, room: RoomId, eligible: frozenset[ParticipantId]) -> None: ...   # audio tracks of eligible participants only (FAC-P3, VOX-D29)
    def heartbeat(self, connection_id: str, epoch: int) -> None: ...      # the runner's deadman heartbeat (FAC-P4 S-P4.5)

class ClassGatePort(Protocol):                 # family.contracts (004), inside the caller's transaction (FAM-D29)
    def acquire_class_lease(self, tx: Tx, child_id: ChildId, class_session_id: ClassId, reserve_s: int) -> GateGrant | GateRefusal: ...   # FOR UPDATE
    def check_for_class(self, tx: Tx, child_id: ChildId, class_session_id: ClassId, consent_epoch_at_join: int) -> GateToken | GateRefusal: ...   # FOR SHARE
    def release(self, tx: Tx, child_id: ChildId, class_session_id: ClassId, used_s: int) -> None: ...      # FOR UPDATE; charges the class pair
    def eligibility(self, tx: Tx, child_id: ChildId, day: Day) -> ClassEligibility: ...                   # ClassRosterGate: a read for the roster; the lease is what admits

class ClassParticipation(Protocol):            # implemented by this context; called by 004's revocation handler (FAM-D29)
    def remove(self, child_id: ChildId, class_session_id: ClassId, reason: str) -> None: ...   # "ConsentRevoked"; idempotent; the class goes on

class GroupPlanPort(Protocol):                 # curriculum.contracts (003)
    def published_plan(self, plan_ref: PlanRef) -> PublishedGroupPlan: ...      # phases, moves with Korean and English text, leak specs, verdicts (CUR-I2)
    def next_plan(self, course_id: CourseId, roster_size: int) -> PublishedGroupPlan: ...

class HeldOutPort(Protocol):                   # outcomes.contracts (008)
    def held_out_for_class(self, roster: Sequence[ChildId]) -> frozenset[ItemRef]: ...   # a held-out word is never used in a group activity (OUT-P1)

class RoomGuard(Protocol):                     # safety.contracts (005)
    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict: ...      # ctx.room = RoomGuardContext(attribution, permits, forbidden_terms, named_child)
        # Allow | AllowRedacted | Redirect | AttributedEscalation(child_id, ...) | UnattributedEscalation(room_id, ...)
    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict: ...                 # Allow(verdict_ref) | Block(reasons); the room checks add `room-addressing` (FAC-I5); a timeout is Block (SAF-I2)
    def group_safe_response(self, script_id: str, language: str) -> PreapprovedLine | None: ...   # grp.safe.room | pause | handback | breakout_end | limit; None -> silence and a hand-back (fail closed)

class Realizer(Protocol):                      # adapters over platform.model_gateway (FAC-D23); reuses 001's port shape
    def realize(self, intent: MoveIntent, ctx: RoomContext, *, timeout_s: float) -> Draft | RealizationFailure: ...

class Understanding(Protocol):                 # reused from tutoring.contracts (001): the stop floor, the matcher, the classifier
    def is_stop(self, transcript: RedactedText) -> bool: ...                                   # a child's own refusal, English and Korean (TUT-D20)
    def label(self, transcript: RedactedText, activity: ActivityView) -> ClassifierLabel | ClassificationFailure: ...   # OffTopic labels of Known utterances only (FAC-D8)

class ClassStore(Protocol):                    # adapters/pg_event_store.py, adapters/memory.py (FAC-D19)
    def execute(self, class_id: ClassId, command: Command) -> CommitResult: ...      # decide in the transaction; CommitResult(events, adopted: bool)
    def load(self, class_id: ClassId) -> ClassSession: ...                           # rehydrate

class ClassTimers(Protocol):                   # platform.contracts.class_timers (009), rows of public.class_timers under ClassScope (FAC-D21, amended 2026-12-02 b)
    def arm(self, scope: ClassScope, timer_id: str, kind: str, at: datetime) -> None: ...      # PgTimerStore.arm_in(connection, timer) writes it in the transaction of the event that sets the deadline
    # delivery: Tick(timer_id, now), at least once

class TeacherAlerts(Protocol):                 # the console's channel, 005's notification table name `teacher_console` (SAF-D24)
    def send(self, alert: TeacherAlert) -> None: ...                                  # delivery is the console's acknowledgement; retried, then escalated (SAF-P1 (c))

class Clock(Protocol):
    def now(self) -> datetime: ...
```

## The room turn graph (the subject of FAC-P1, FAC-P2 and FAC-P4)

One runner per room (FAC-D22), framework-free; its checkpoint (`RoomTurnState`) holds the room, the node, the attempt counter, the move's
cause command id and ordinal, and nothing else (FAC-P4 S-P4.1). The graph never holds domain truth: every decision rehydrates the class
inside the commit transaction.

| Node | What it does | Durable effect | Crash here, then restart |
|---|---|---|---|
| `observe` | takes the next `RoomObservation`; the deterministic floor of `005` on every utterance; the stop floor on a `Known` child's | none (a `SpeechObserved` is committed by the next node) | the observation is redelivered (A5), same id |
| `record` | `ObserveSpeech` (the attribution, once), `CreditChild` when the floor and the attribution allow | `SpeechObserved`, `ChildCredited` | the same command id: adopted (C1) |
| `decide` | rehydrate, read the version (the `basis`), compute the envelope and the policy's move; none if the floor is not `Free` | none | recomputed from the store |
| `realize` | the model words the move where the plan allows; otherwise the pre-approved text; `attempts` is checkpointed before the call | none (a draft is not state) | at most one attempt is lost; counted |
| `guard` | the output guard for a room; a block, a timeout or a refusal counts an attempt; the `k_r + 1`-th attempt is the pre-approved text | none | as `realize` |
| `commit` | `CommitMove(basis)`: the aggregate checks the envelope, the floor, `basis ≥ tseq`, the refs and digest, the verdict | `MoveCommitted`, the next deadline and its timer in the outbox | the same id: adopted; a refused basis re-decides |
| `speak` | `RoomSpeech.speak(RoomSpeakable.from_committed(event))`; the gateway checks the hash | none | re-reads the committed event and speaks it again only if the floor is still `Lumi(m)` (otherwise it was yielded) |
| `await` | waits for `EndLumiSpeech`, the child's turn, a teacher command or a timer | `LumiSpeechEnded`, `TurnOpened`, `TurnEnded`, `FloorYielded` | the floor is reset by `ResumeClass` (data-model.md §9) |

The crash points of the matrix of T033 are the boundaries between these nodes, plus the middle of `commit` (the transaction) and of
`speak` (a speech in flight). A teacher command and a timer enter the same loop as observations (their ids derive from their cause).

## Amendments from `006-voice` (2026-12-02 b, FAC-2026-12-02 b)

- **`invite` on the runner channel.** `006`'s room protocol now carries, from the runner to the gateway, `invite` (whom was invited to answer on a shared microphone and until
  when). The domain already holds both facts: the invited child is the addressee of the committed `Invite` move and the window is the `deadline` of the `TurnOpened` event
  (`turn_window_s`); the application layer sends `invite(room, participant, deadline)` when it reads back `TurnOpened`, and `RoomSpeech.set_subscriptions` carries the roster's
  `device` field beside each eligible participant. No new event or command is needed.
- **Attribution on the wire** is exactly `{"known": {participant, source, confidence}}` or `{"unattributed": {reason}}` (`encode_attribution` / `decode_attribution`, pinned in
  `tests/unit/facilitation/test_codec.py` against the shapes of `005` and `006`: `voice.application.room_protocol.attribution_to_wire` / `attribution_from_wire`).
- **Residual risks of `006` (VOX-Q15, VOX-Q16)** are consistent with FAC-I6 as built: the aggregate re-tests `τ` itself and credits only a `Known` at or above it, from the
  attribution `006` recorded; a wrong child who answers an invitation on a shared microphone is credited at a confidence of at most 0.85 by `006`'s own rule, which this context
  accepts as recorded (the invariants hold for the recorded attribution, A5) and publishes as group-practice evidence (`independent = false`, grade at most `Doubtful`, never
  mastery, FAC-D16); a teacher's microphone hearing Lumi is `006`'s echo exclusion and arrives as `kind = Teacher`, which never credits, never stores text and only yields Lumi
  (FAC-D13). Their measurement is an evaluation metric (`007` EVL-I6), not an invariant.
