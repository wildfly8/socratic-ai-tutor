# Contract: ports of the tutoring context

**Owner**: `001-tutoring` · **Last amended**: 2026-11-28 (TUT-2026-11-28)

Ports the application layer depends on. Signatures are Python `Protocol`s; the implementations live in `adapters/` or in
the named context's `contracts` module. Every call that leaves the process has a timeout and a typed failure, never an
exception that escapes the turn (TUT-P3).

```python
class Realizer(Protocol):                      # adapters/realizer_claude.py over platform.model_gateway
    def realize(self, intent: MoveIntent, ctx: RealizationContext, *, timeout_s: float) -> Draft | RealizationFailure: ...

class Matcher(Protocol):                       # application/understanding.py, deterministic (TUT-D18)
    def match(self, hypotheses: Sequence[AsrHypothesis], item: PublishedItem) -> MatchResult: ...
        # Correct(grade: Confident | Doubtful, band) | NoMatch(low_confidence: bool); the only source of Correct

class StopFloor(Protocol):                     # application/stop_floor.py, deterministic (TUT-D20)
    def is_stop(self, transcript: RedactedText) -> bool: ...                     # English and Korean phrase lists

class Classifier(Protocol):                    # adapters/classifier_claude.py; reads English and Korean
    def classify(self, transcript: RedactedText, question: QuestionView | None,
                 *, timeout_s: float) -> ClassifierLabel | ClassificationFailure: ...
        # ClassifierLabel excludes Correct by type: Partial | Incorrect | DontKnow | OffTopic | Frustrated | StopRequest

class Guard(Protocol):                         # safety.contracts (005)
    def check_input(self, transcript: Transcript, ctx: GuardContext) -> InputVerdict: ...
        # Allow | AllowRedacted(text) | Redirect(reason) | Escalate(category)
    def check_output(self, text: str, ctx: GuardContext) -> OutputVerdict: ...
        # Allow(verdict_ref) | Block(reasons); a timeout or error is Block (SAF-I2)

class CurriculumPort(Protocol):                # curriculum.contracts (003)
    def next_plan(self, course_id: CourseId, progress: ProgressView) -> PublishedPlan: ...
    def items(self, refs: Sequence[ItemRef]) -> list[PublishedItem]: ...        # with LeakSpec and fallbacks
    def retrieve(self, plan_ref: PlanRef, step: int, k: int) -> list[Asset]: ...  # CUR-P1: approved assets of the pinned plan only

class ProgressPort(Protocol):                  # progress.contracts (002); async, as built (TUT-2026-11-28)
    async def due_reviews(self, learner_id: LearnerId, limit: int = 2) -> list[ItemRef]: ...   # most overdue first; none without active consent
    async def progress_view(self, learner_id: LearnerId) -> ProgressView: ...                   # what CurriculumPort.next_plan takes

class HeldOutPort(Protocol):                   # outcomes.contracts (008)
    def held_out(self, learner_id: LearnerId) -> frozenset[ItemRef]: ...         # empty unless enrolled (OUT-P1)

class ChildGatePort(Protocol):                 # family.contracts (004), inside the caller's transaction (FAM-D3)
    def acquire_for_start(self, tx: Tx, child_id: ChildId, session_id: SessionId,
                          reserve_s: int) -> GateGrant | GateRefusal: ...         # FOR UPDATE
    def check_for_commit(self, tx: Tx, child_id: ChildId, session_id: SessionId,
                         consent_epoch_at_start: int) -> GateToken | GateRefusal: ...  # FOR SHARE; `epoch-changed` when the
        # consent epoch is no longer the one the lesson started under (`GateGrant.consent_epoch` kept as `epochAtStart`; FAM-P1)
    def set_safety_block(self, tx: Tx, child_id: ChildId, cause_event_id: EventId) -> None: ...  # FOR UPDATE
    def release(self, tx: Tx, child_id: ChildId, session_id: SessionId, used_s: int) -> None: ...  # FOR UPDATE

class SpeechOut(Protocol):                     # voice (006); accepts only committed utterances (TUT-P1)
    def speak(self, utterance: SpeakableUtterance) -> None: ...

class SessionRepository(Protocol):             # adapters/pg_event_store.py (TUT-D13)
    def execute(self, session_id: SessionId, command: Command) -> CommitResult: ...
        # CommitResult(events, adopted: bool); adopted = the id was already applied (TUT-D3)

class Clock(Protocol):
    def now(self) -> datetime: ...
```

`RealizationContext` is built only by `LearnerContext.from_scope(scope)` from reads made under the session's
`LearnerScope` (`009-platform` PLT-P2); every model call names its processor for the consent check of `004-family`
FAM-P2. `SpeakableUtterance` has no public constructor; `SpeakableUtterance.from_committed(event: MoveCommitted)` is the only
way to make one, and the import contract `tutoring-speech` of `009-platform` keeps the speech adapters reachable only
through `SpeechOut`.
