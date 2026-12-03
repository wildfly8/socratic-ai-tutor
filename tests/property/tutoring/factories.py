"""Factories for the tutoring context's tests: synthetic words, plans and a `Lesson` driver that runs `decide` and `evolve`.

Everything is synthetic: invented words, learners and times (`AGENTS.md`: no real child data). Times are seconds after `BASE`.
`Lesson` keeps the state and the log of a session the way the repository will (a command is decided on the state, its events are
folded in order), and helps the tests say what happens in a lesson in a line each.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.lexicon import LeakSpec
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    EndReason,
    EndSession,
    Event,
    Fallback,
    Grade,
    LessonSession,
    MoveMeta,
    MoveType,
    ObjectiveId,
    PauseReason,
    PauseSession,
    PlanParams,
    PlanRef,
    RecordResponse,
    ResponseMeta,
    ResumeSession,
    SessionPlan,
    StartSession,
    Step,
    StepKind,
    VerdictRef,
    Word,
    decide,
    evolve,
    rehydrate,
)
from socratic_ai_tutor.tutoring.domain.plan import required_fallbacks
from socratic_ai_tutor.tutoring.domain.values import text_hash

UTC = UTC
BASE = datetime(2027, 1, 18, 0, 0, tzinfo=UTC)
SESSION = "session-synthetic-1"
LEARNER = "child-synthetic-1"
POLICY = "policy-synthetic-1"
PLAN_REF = PlanRef("plan-synthetic", 1, "a" * 64)
CONSENT_EPOCH = 3  # the consent epoch the (fake) child gate granted at start
NEUTRAL = "Lovely, let us go on."  # says no word of any plan below
# what the application says about a move and about a response: opaque to the aggregate, which copies it into the event
SPOKEN = MoveMeta("model-synthetic-1", 2, 412)
HEARD = ResponseMeta(0.62, 0.8, "tolerant", "classifier-synthetic-1", False, "verdict-in-7", "category-synthetic")


def at(seconds: float = 0) -> datetime:
    return BASE + timedelta(seconds=seconds)


def oid(item_id: str, version: int = 1) -> ObjectiveId:
    return ObjectiveId(item_id, version)


BRAVE = Word(oid("w-brave"), LeakSpec("brave", ("braver", "bravest"), (), ("브레이브",)))
KIND = Word(oid("w-kind"), LeakSpec("kind", (), ("kind of",), ()))
CALM = Word(oid("w-calm"), LeakSpec("calm", ("calmer",)))
HAPPY = Word(oid("w-happy"), LeakSpec("happy", ("happier", "happiest"), (), ("해피",)))
CURIOUS = Word(oid("w-curious"), LeakSpec("curious", (), (), ("큐리어스",)))
HELD = Word(oid("w-gentle"), LeakSpec("gentle", ("gentler",)))  # a word held out for an enrolled learner (OUT-P1)


def verdict(text: str, kind: str = "Allow", policy: str = POLICY, verdict_id: str = "verdict-1") -> VerdictRef:
    digest = text_hash(text)
    assert digest is not None
    return VerdictRef(verdict_id, digest, policy, kind)


def neutral_fallbacks(steps: tuple[Step, ...], params: PlanParams, words: tuple[Word, ...], held_out=()) -> tuple[Fallback, ...]:
    """A pre-approved neutral text for every move of every step, and for the two moves of no step."""
    bare = SessionPlan(steps, words, tuple(held_out), params)
    return tuple(
        Fallback(step, move, level, NEUTRAL, verdict(NEUTRAL, "Preapproved", verdict_id=f"fallback-{number}"))
        for number, (step, move, level) in enumerate(required_fallbacks(bare))
    )


def plan_of(steps: list[Step], words: list[Word], *, held_out=(), params: PlanParams | None = None,
            fallbacks: tuple[Fallback, ...] | None = None) -> SessionPlan:
    params = params or PlanParams()
    made = neutral_fallbacks(tuple(steps), params, tuple(words), held_out) if fallbacks is None else fallbacks
    return SessionPlan(tuple(steps), tuple(words), tuple(held_out), params, made)


def narrate(word: Word | None = None) -> Step:
    return Step(StepKind.NARRATE, word.o, True) if word else Step(StepKind.NARRATE)


def elicit(word: Word) -> Step:
    return Step(StepKind.ELICIT, word.o)


def check(word: Word) -> Step:
    return Step(StepKind.CHECK, word.o)


ASK_OPEN = Step(StepKind.ASK_OPEN)
RECAP = Step(StepKind.RECAP)


def brave_plan(**options) -> SessionPlan:
    """The canonical lesson (GS-FLOW-01): the little bird's story that hides the word, the question, the use question, the check
    and the recap."""
    return plan_of([narrate(BRAVE), elicit(BRAVE), ASK_OPEN, check(BRAVE), RECAP], [BRAVE], **options)


def two_words_plan(**options) -> SessionPlan:
    """Two new words, a review word, a held-out word if asked: stories, elicits, use questions, checks, a recap."""
    steps = [narrate(BRAVE), elicit(BRAVE), ASK_OPEN, narrate(KIND), elicit(KIND), ASK_OPEN, check(CALM), check(BRAVE),
             check(KIND), RECAP]
    return plan_of(steps, [BRAVE, KIND, CALM], **options)


def start_command(plan: SessionPlan | None = None, cmd_id: str = "c0", now: datetime | None = None) -> StartSession:
    return StartSession(cmd_id, 1, now or at(0), SESSION, LEARNER, PLAN_REF, plan or brave_plan(), CONSENT_EPOCH)


def started(plan: SessionPlan | None = None, now: datetime | None = None) -> LessonSession:
    """A lesson that has just started."""
    events = decide(None, start_command(plan, now=now))
    assert isinstance(events, tuple)
    return evolve(None, events[0])


@dataclass
class Lesson:
    """A session as the repository holds it: the state, the log, a command counter and a clock. `hear` and `say` build the
    command with the next id; each returns the events it produced, or the `Rejection`, and changes nothing on a rejection."""

    plan: SessionPlan = field(default_factory=brave_plan)
    state: LessonSession | None = None
    log: list[Event] = field(default_factory=list)
    n: int = 0
    t: float = 0.0
    step_s: float = 2.0  # the seconds that pass before each command unless told
    store: object = None  # an event store with `execute(session_id, command)` and `load(session_id)`: the commands go through it

    def __post_init__(self) -> None:
        if self.state is None:
            self.run(start_command(self.plan, now=at(0)))

    def run(self, command) -> tuple[Event, ...] | Rejection:
        if self.store is not None:
            return self._through_the_store(command)
        outcome = decide(self.state, command)
        if isinstance(outcome, Rejection):
            self.n, self.t = self._before  # a refused command leaves the driver's counter and clock where they were
            return outcome
        for event in outcome:
            self.state = evolve(self.state, event)
            self.log.append(event)
        return outcome

    _before: tuple[int, float] = (0, 0.0)

    def _through_the_store(self, command) -> tuple[Event, ...] | Rejection:
        result = self.store.execute(SESSION, command)  # type: ignore[attr-defined]
        if result.rejection is not None:
            self.n, self.t = self._before
            return result.rejection
        self.log = self.store.load(SESSION)  # type: ignore[attr-defined]
        self.state = rehydrate(self.log)
        return result.events

    def _next(self, advance: float | None) -> tuple[str, datetime]:
        self._before = (self.n, self.t)
        self.n += 1
        self.t += self.step_s if advance is None else advance
        return f"c{self.n}", at(self.t)

    def hear(self, classification: Classification, grade: Grade | None = None, *, text: str | None = "I think so", pid: str | None = None,
             advance: float | None = None, epoch: int | None = None, cmd_id: str | None = None, meta: ResponseMeta | None = None):
        if grade is None and classification is Classification.CORRECT:
            grade = Grade.CONFIDENT
        cid, now = self._next(advance)
        prompt = self.state.last_prompt
        command = RecordResponse(cmd_id or cid, epoch or self.state.epoch, now, pid or (prompt.pid if prompt else "none"),
                                 RedactedText(text) if text else None, classification, grade, meta or ResponseMeta())
        return self.run(command)

    def say(self, move: MoveType, text: str = NEUTRAL, *, advance: float | None = None, kind: str = "Allow", cmd_id: str | None = None,
            epoch: int | None = None, verdict_for: str | None = None, revoked=(), no_verdict: bool = False, policy: str = POLICY):
        cid, now = self._next(advance)
        judged = None if no_verdict else verdict(text if verdict_for is None else verdict_for, kind, policy)
        return self.run(CommitMove(cmd_id or cid, epoch or self.state.epoch, now, move, text, judged, frozenset(revoked)))

    def pause(self, reason: PauseReason = PauseReason.DISCONNECTED, *, advance: float | None = None):
        cid, now = self._next(advance)
        return self.run(PauseSession(cid, self.state.epoch, now, reason))

    def resume(self, gap_s: int = 5, *, advance: float | None = None, connection: str | None = None, epoch: int | None = None):
        cid, now = self._next(advance)
        return self.run(ResumeSession(cid, epoch or self.state.epoch + 1, now, connection or f"conn-{self.n}", gap_s))

    def end(self, reason: EndReason = EndReason.GUARDIAN_STOPPED, *, advance: float | None = None):
        cid, now = self._next(advance)
        return self.run(EndSession(cid, self.state.epoch, now, reason))

    # the first steps of the canonical lesson, to reach a state in a line
    def to_question(self) -> Lesson:
        """The story told, the question asked: `AwaitGraded` at the `Elicit` of the first word."""
        assert not isinstance(self.say(MoveType.NARRATE, "A little bird sat on a tall branch."), Rejection)
        assert not isinstance(self.say(MoveType.ASK, "What do we call someone who tries when scared?"), Rejection)
        return self

    def to_checks(self) -> Lesson:
        """The two-word lesson (`two_words_plan`) up to its first check: both new words introduced, the lesson ready at step 6."""
        assert self.plan == two_words_plan() or len(self.plan.steps) == 10
        script = [(MoveType.NARRATE, "A little bird sat on a tall branch."), (MoveType.ASK, "What do we call someone who tries when scared?"),
                  (Classification.CORRECT, None), (MoveType.CONFIRM, "Yes, brave!"), (MoveType.ASK_OPEN, "Tell me about a brave time?"),
                  (Classification.PARTIAL, None), (MoveType.ACKNOWLEDGE, "That sounds lovely."),
                  (MoveType.NARRATE, "A girl helped her friend who had fallen."), (MoveType.ASK, "What do we call someone who helps?"),
                  (Classification.CORRECT, None), (MoveType.CONFIRM, "Yes, kind!"), (MoveType.ASK_OPEN, "Who was kind to you?"),
                  (Classification.PARTIAL, None), (MoveType.ACKNOWLEDGE, "How lovely.")]
        for what, text in script:
            out = self.hear(what) if isinstance(what, Classification) else self.say(what, text)
            assert not isinstance(out, Rejection), (what, out)
        return self
