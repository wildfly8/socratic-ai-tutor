"""Synthetic lessons for the application layer's tests (specs/001-tutoring part B): invented words, a learner nobody is, times after `BASE`.

`brave_plan` is the canonical lesson of GS-FLOW-01 (the bird's story that hides the word, the question, the use question, the check,
the recap) with a pre-approved fallback for every move, written as a curriculum would write them: short, in English, a prompt ends with
a question, and none says a word before its time. `Driver` plays commands on the real aggregate (`decide`, `evolve`) with the plan's own
fallbacks as the words and keeps the log, so that a test can put a lesson in any state in a line each. No real child's data anywhere
(`AGENTS.md`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from socratic_ai_tutor.curriculum.contracts import ItemRef, Pronunciation, PublishedItem
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.lexicon import LeakSpec
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.application import ids
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    Event,
    Fallback,
    Grade,
    L1Lines,
    LessonSession,
    MoveMeta,
    MoveType,
    ObjectiveId,
    PlanParams,
    PlanRef,
    RecordResponse,
    ResponseMeta,
    SessionPlan,
    StartSession,
    Step,
    StepKind,
    VerdictRef,
    Word,
    decide,
    evolve,
    policy,
)
from socratic_ai_tutor.tutoring.domain.plan import required_fallbacks
from socratic_ai_tutor.tutoring.domain.values import text_hash

BASE = datetime(2027, 1, 18, 0, 0, tzinfo=UTC)
SESSION = "session-synthetic-1"
LEARNER = "child-synthetic-1"
POLICY = "policy-synthetic-1"
PLAN_REF = PlanRef("plan-synthetic", 1, "a" * 64)
CONSENT_EPOCH = 3
BRAVE_ID = ObjectiveId("w-brave", 1)
KIND_ID = ObjectiveId("w-kind", 1)
BRAVE = Word(BRAVE_ID, LeakSpec("brave", ("braver", "bravest"), (), ("브레이브",)))
KIND = Word(KIND_ID, LeakSpec("kind", (), ("kind of",), ()))
BANANA_ID = ObjectiveId("w-banana", 1)
BANANA = Word(BANANA_ID, LeakSpec("banana", (), (), ("바나나",)))  # a word held out for an enrolled learner (OUT-P1)
REEXPLAIN = "새가 무서워도 해 봐요. 누가 용감할까요?"
MEANING_CUE = "무서워도 해 보는 거예요."
INSTRUCTION = "새 이야기를 생각해 봐요."

# The fallback of every move of the brave plan: a curriculum's own short lines.
TEXTS: dict[tuple[int | None, MoveType, int | None], str] = {
    (0, MoveType.NARRATE, None): "A little bird sat on a high branch.",
    (1, MoveType.ASK, None): "Who tries even when scared?",
    (1, MoveType.HINT, 1): "Think of the little bird. Who tries even when scared?",
    (1, MoveType.HINT, 2): "It means trying even when you feel afraid. What is the word?",
    (1, MoveType.HINT, 3): "It starts with the sound b. Can you say it?",
    (1, MoveType.REDIRECT, None): "Let us look at the bird. Who tries even when scared?",
    (1, MoveType.REVEAL, None): "The word is brave. Can you say brave?",
    (1, MoveType.CONFIRM, None): "Yes, brave! Great trying.",
    (1, MoveType.ACKNOWLEDGE, None): "Thank you for saying it.",
    (2, MoveType.ASK_OPEN, None): "What do you think the bird will do?",
    (2, MoveType.ACKNOWLEDGE, None): "Thank you for telling me.",
    (3, MoveType.ASK, None): "What do we call someone who tries when scared?",
    (3, MoveType.HINT, 1): "Think of the little bird. What do we call it?",
    (3, MoveType.HINT, 2): "It means trying even when you feel afraid. What is the word?",
    (3, MoveType.HINT, 3): "It starts with the sound b. Can you say it?",
    (3, MoveType.REDIRECT, None): "Let us look at the bird. What do we call it?",
    (3, MoveType.REVEAL, None): "The word is brave. Can you say brave?",
    (3, MoveType.CONFIRM, None): "Yes, brave! You remembered.",
    (3, MoveType.ACKNOWLEDGE, None): "Thank you for saying it.",
    (4, MoveType.RECAP, None): "Today we met brave.",
    (None, MoveType.WRAP_UP, None): "Great job today! See you soon.",
    (None, MoveType.RE_ENGAGE, None): "Welcome back! Shall we try again?",
}


def at(seconds: float = 0) -> datetime:
    return BASE + timedelta(seconds=seconds)


def verdict(text: str, kind: str = "Allow", policy_version: str = POLICY, verdict_id: str = "verdict-1") -> VerdictRef:
    digest = text_hash(text)
    assert digest is not None
    return VerdictRef(verdict_id, digest, policy_version, kind)


def brave_steps(l1: bool = False) -> tuple[Step, ...]:
    lines = L1Lines(INSTRUCTION, MEANING_CUE, REEXPLAIN) if l1 else None
    return (Step(StepKind.NARRATE, BRAVE_ID, True), Step(StepKind.ELICIT, BRAVE_ID, l1=lines), Step(StepKind.ASK_OPEN),
            Step(StepKind.CHECK, BRAVE_ID), Step(StepKind.RECAP))


def brave_plan(*, l1: bool = False, held_out: tuple[Word, ...] = (), params: PlanParams | None = None) -> SessionPlan:
    steps = brave_steps(l1)
    params = params or PlanParams(l1_support="hints" if l1 else "none")
    bare = SessionPlan(steps, (BRAVE,), held_out, params)
    fallbacks = tuple(
        Fallback(step, move, level, TEXTS[key], verdict(TEXTS[key], "Preapproved", verdict_id=f"fallback-{number}"))
        for number, key in enumerate(required_fallbacks(bare)) for step, move, level in [key]
    )
    return SessionPlan(steps, (BRAVE,), held_out, params, fallbacks)


def brave_item() -> PublishedItem:
    return PublishedItem(
        ItemRef("w-brave", 1), BRAVE.leak, "Brave means trying even when you feel scared.", ("A brave bird jumps from the nest.",),
        ("A little bird sat on a high branch.",), ("Think of the little bird and the high branch.", "It means trying even when you feel afraid.",
                                                  "It starts with the sound b."),
        Pronunciation(("brave",), ("브레이브",), 0.8, 0.6), None, {}, (5, 5), "pilot-1")


def items() -> dict[ObjectiveId, PublishedItem]:
    return {BRAVE_ID: brave_item()}


def start_command(plan: SessionPlan | None = None, now: datetime | None = None) -> StartSession:
    return StartSession(ids.start_id(SESSION), 1, now or at(0), SESSION, LEARNER, PLAN_REF, plan or brave_plan(), CONSENT_EPOCH)


@dataclass
class Driver:
    """A lesson on the real aggregate: `respond` records a response, `move` commits the policy's move (or `move=`) in the plan's own
    fallback text unless `text` is given. Time moves `step_s` seconds with every command."""

    plan: SessionPlan = field(default_factory=brave_plan)
    step_s: float = 2.0
    clock: float = 0.0
    epoch: int = 1
    counter: int = 0
    log: list[Event] = field(default_factory=list)
    state: LessonSession | None = None

    def __post_init__(self) -> None:
        self.apply(start_command(self.plan, at(self.clock)))

    def apply(self, command) -> tuple[Event, ...]:
        outcome = decide(self.state, command)
        assert not isinstance(outcome, Rejection), outcome
        for event in outcome:
            self.state = evolve(self.state, event)
            self.log.append(event)
        return outcome

    def _next(self) -> tuple[str, datetime]:
        self.counter += 1
        self.clock += self.step_s
        return f"cmd-{self.counter}", at(self.clock)

    def respond(self, classification: Classification, grade: Grade | None = None, text: str | None = "words", *, meta: ResponseMeta | None = None) -> None:
        assert self.state is not None and self.state.last_prompt is not None
        cmd_id, now = self._next()
        self.apply(RecordResponse(cmd_id, self.epoch, now, self.state.last_prompt.pid, None if text is None else RedactedText(text),
                                  classification, grade, meta or ResponseMeta()))

    def move(self, move: MoveType | None = None, *, text: str | None = None, meta: MoveMeta | None = None) -> MoveType:
        assert self.state is not None
        chosen = move or policy(self.state).move  # type: ignore[union-attr]
        step = None if chosen in (MoveType.WRAP_UP, MoveType.RE_ENGAGE) else self.state.cursor
        level = self.state.q.hint + 1 if chosen is MoveType.HINT and self.state.q is not None else None
        said = text if text is not None else self.plan.fallback(step, chosen, level).text  # type: ignore[union-attr]
        spoken = verdict(said, "Preapproved" if text is None else "Allow")
        cmd_id, now = self._next()
        self.apply(CommitMove(cmd_id, self.epoch, now, chosen, said, spoken, meta=meta or MoveMeta()))
        return chosen

    def until_waiting(self) -> list[MoveType]:
        """Commit the policy's moves until the lesson waits for the child or is over."""
        from socratic_ai_tutor.tutoring.domain import allowed

        done = []
        while self.state is not None and allowed(self.state):
            done.append(self.move())
        return done
