"""Factories for the facilitation context's tests: synthetic plans, children and a `Class` driver that runs `decide` and `evolve`.

Everything is synthetic: invented nicknames, words and times (`AGENTS.md`: no real child data). Times are seconds after `BASE`.
`Class` keeps the state and the log of a class the way the repository will (a command is decided on the state, its events are folded
in order) and lets a test say what happens in a class in a line each.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from arkacademy.facilitation.domain import (
    AcknowledgeTeacher,
    AdmitChild,
    ApplyTeacherCommand,
    ChangeEligibility,
    Choice,
    ClassSession,
    CommitMove,
    CreditChild,
    EndLumiSpeech,
    Event,
    Facet,
    Facets,
    GroupParams,
    GroupPlan,
    Known,
    Line,
    Move,
    MoveKind,
    MovePlan,
    ObserveSpeech,
    OpenClass,
    Phase,
    PhaseKind,
    PhaseMode,
    PlanRef,
    RaiseSafetyHold,
    ResumeClass,
    StartClass,
    TeacherAction,
    TeacherActionKind,
    Tick,
    TurnPattern,
    Unattributed,
    VerdictRef,
    decide,
    envelope,
    evolve,
    preapproved_move,
    room_context,
    text_hash,
)
from arkacademy.facilitation.domain.values import (
    AttributionSource,
    SpeakerKind,
    SpeechOutcome,
    UnattributedReason,
)
from arkacademy.shared.childdata import Nickname, RedactedText
from arkacademy.shared.lexicon import LeakSpec
from arkacademy.shared.result import Rejection

BASE = datetime(2027, 1, 18, 0, 0, tzinfo=UTC)
CLASS = "class-synthetic-1"
TEACHER = "teacher-synthetic-1"
POLICY = "policy-synthetic-1"
PLAN_REF = PlanRef("group-plan-synthetic", 1, "b" * 64)
NAMES = {f"c{i}": f"Kid{i}" for i in range(1, 9)}  # synthetic nicknames
CANARY = "zorblax"  # a value that must never reach a realizer's context


def at(seconds: float) -> datetime:
    return BASE + timedelta(seconds=seconds)


def line(text: str, language: str = "en") -> Line:
    return Line(language, text, VerdictRef(f"verdict-{(text_hash(text) or "")[:12]}", text_hash(text) or "", POLICY, "Preapproved"))


def move_plan(move_id: str, kind: MoveKind, text: str, ko: str | None = None) -> MovePlan:
    lines = (line(text),) if ko is None else (line(text), line(ko, "ko"))
    return MovePlan(move_id, kind, lines)


def _phase_moves(tag: str) -> tuple[MovePlan, ...]:
    return (
        move_plan(f"{tag}-intro", MoveKind.PHASE_INTRO, f"Welcome to {tag}."),
        move_plan(f"{tag}-prompt", MoveKind.PROMPT_ROOM, "Who can tell us something?"),
        move_plan(f"{tag}-call", MoveKind.CALL_AND_RESPONSE, "Say it with me!"),
        move_plan(f"{tag}-praise", MoveKind.PRAISE_GROUP, "Nice work, everyone."),
        move_plan(f"{tag}-invite", MoveKind.INVITE, "{nickname}, would you like to try?", "{nickname}, 해볼래요?"),
        move_plan(f"{tag}-echo", MoveKind.ECHO_CHILD, "{own}! We heard you."),
        move_plan(f"{tag}-pair", MoveKind.PAIR_PROMPT, "Tell your partner one thing."),
    )


def make_plan(params: GroupParams | None = None, *, conceals: tuple[LeakSpec, ...] = (), scripts: bool = True) -> GroupPlan:
    params = params or GroupParams()
    phases = (
        Phase("warm", PhaseKind.WARM_UP, 300, PhaseMode.WHOLE, TurnPattern.ROOM_ONLY, ("warm-prompt", "warm-call"), _phase_moves("warm"),
              ("apple",)),
        Phase("act1", PhaseKind.ACTIVITY, 600, PhaseMode.WHOLE, TurnPattern.ROUND_ROBIN, ("act1-prompt", "act1-praise"),
              _phase_moves("act1"), ("apple", "banana"), conceals),
        Phase("act2", PhaseKind.ACTIVITY, 600, PhaseMode.BREAKOUT, TurnPattern.PAIR_PROMPTS, ("act2-pair", "act2-prompt"),
              _phase_moves("act2"), ("banana",)),
        Phase("review", PhaseKind.REVIEW, 300, PhaseMode.WHOLE, TurnPattern.ROUND_ROBIN, ("review-prompt",), _phase_moves("review"),
              ("apple",)),
        Phase("close", PhaseKind.CLOSE, 120, PhaseMode.WHOLE, TurnPattern.ROOM_ONLY, (), (move_plan("close-intro", MoveKind.PHASE_INTRO,
                                                                                                     "Time to finish."),)),
    )
    ladder = (
        move_plan("lad-1", MoveKind.RE_ANCHOR, "Let us come back together."),
        move_plan("lad-2", MoveKind.RE_ANCHOR, "Show me a hand signal."),
        move_plan("lad-3", MoveKind.RE_ANCHOR, "Let us ask the teacher."),
        move_plan("lad-4", MoveKind.HAND_BACK, "I will hand you back to your teacher."),
    )
    common = (
        move_plan("wait", MoveKind.WAIT_CUE, "Take your time."),
        move_plan("resume", MoveKind.RESUME_CUE, "Welcome back, everyone."),
        move_plan("wrap", MoveKind.WRAP_UP, "Let us wrap up."),
        move_plan("bye", MoveKind.GOODBYE, "Goodbye, see you soon."),
    )
    safe = (move_plan("grp.safe.room", MoveKind.SAFE_RESPONSE, "Let us all take a breath."),
            move_plan("grp.safe.pause", MoveKind.SAFE_RESPONSE, "Let us pause for a moment.")) if scripts else ()
    return GroupPlan(phases, ladder, common, safe, params)


def facets(consent: bool = True, gate: bool = True, present: bool = True, opted_out: bool = False) -> Facets:
    return Facets(consent, gate, present, opted_out)


@dataclass
class Class:
    """A class driven the way the repository drives it: `do` decides on the state and folds the events; `log` is the stream."""

    plan: GroupPlan = field(default_factory=make_plan)
    teachers: tuple[str, ...] = (TEACHER,)
    t: float = 0.0
    state: ClassSession | None = None
    log: list[Event] = field(default_factory=list)
    n: int = 0

    def __post_init__(self) -> None:
        self.do(OpenClass("open", 1, at(0), CLASS, PLAN_REF, self.plan, self.teachers))

    def cid(self) -> str:
        self.n += 1
        return f"cmd-{self.n}"

    @property
    def s(self) -> ClassSession:
        assert self.state is not None
        return self.state

    def do(self, command: Any) -> tuple[Event, ...] | Rejection:
        result = decide(self.state, command)
        if not isinstance(result, Rejection):
            for e in result:
                self.state = evolve(self.state, e)
                self.log.append(e)
        return result

    def ok(self, command: Any) -> tuple[Event, ...]:
        result = self.do(command)
        assert not isinstance(result, Rejection), result
        return result

    def rej(self, command: Any) -> str:
        result = self.do(command)
        assert isinstance(result, Rejection), result
        return result.code

    def advance(self, seconds: float) -> float:
        self.t += seconds
        return self.t

    def _epoch(self) -> int:
        return self.s.epoch

    # -- commands -----------------------------------------------------------------------------------------------------------------

    def admit(self, p: str, room: str = "main", f: Facets | None = None) -> tuple[Event, ...]:
        return self.ok(AdmitChild(self.cid(), self._epoch(), at(self.t), p, room, Nickname(NAMES.get(p, p)), f or facets(), 1))

    def ack(self, teacher: str = TEACHER) -> tuple[Event, ...]:
        return self.ok(AcknowledgeTeacher(self.cid(), self._epoch(), at(self.t), teacher))

    def start(self) -> tuple[Event, ...]:
        for t in self.teachers:
            self.ack(t)
        return self.ok(StartClass(self.cid(), self._epoch(), at(self.t)))

    def change(self, p: str, facet: Facet, value: bool, cause: str = "test") -> tuple[Event, ...]:
        return self.ok(ChangeEligibility(self.cid(), self._epoch(), at(self.t), p, facet, value, cause))

    def speech(self, room: str, u: str, who: str | None, *, conf: float = 0.95, kind: SpeakerKind = SpeakerKind.CHILD,
               text: str | None = "apple", reason: UnattributedReason = UnattributedReason.UNKNOWN_SPEAKER, declined: bool = False,
               off_topic: bool = False, duration_ms: int = 900) -> tuple[Event, ...] | Rejection:
        attribution = Known(who, AttributionSource.TRACK, conf) if who is not None else Unattributed(reason)
        return self.do(ObserveSpeech(self.cid(), self._epoch(), at(self.t), room, u, attribution, kind, duration_ms,
                                     None if text is None else RedactedText(text), off_topic, declined))

    def credit(self, room: str, p: str, u: str) -> tuple[Event, ...] | Rejection:
        return self.do(CreditChild(self.cid(), self._epoch(), at(self.t), room, p, u))

    def teacher(self, kind: TeacherActionKind, **kw: str | None) -> tuple[Event, ...] | Rejection:
        return self.do(ApplyTeacherCommand(self.cid(), self._epoch(), at(self.t), TEACHER, TeacherAction(kind, **kw)))

    def tick(self, room: str | None = None) -> tuple[Event, ...] | Rejection:
        return self.do(Tick(self.cid(), self._epoch(), at(self.t), room))

    def hold(self, room: str, who: str | None, utterance: str | None = None) -> tuple[Event, ...] | Rejection:
        attribution = Known(who, AttributionSource.TRACK, 0.95) if who else Unattributed(UnattributedReason.OVERLAP)
        return self.do(RaiseSafetyHold(self.cid(), self._epoch(), at(self.t), room, "category-synthetic", utterance, attribution))

    def resume_class(self, connection: str = "conn-2") -> tuple[Event, ...] | Rejection:
        return self.do(ResumeClass(f"resume-{connection}", self._epoch() + 1, at(self.t), connection))

    # -- moves --------------------------------------------------------------------------------------------------------------------

    def choices(self, room: str = "main") -> tuple[Choice, ...]:
        return envelope(self.s, room)

    def move_for(self, choice: Choice, room: str = "main", move_id: str | None = None) -> Move:
        built = preapproved_move(self.s, room, choice, move_id or self.cid())
        assert built is not None
        return built

    def commit(self, room: str = "main", choice: Choice | None = None, basis: int | None = None) -> tuple[Event, ...] | Rejection:
        picked = choice or self.choices(room)[0]
        move = self.move_for(picked, room)
        return self.do(CommitMove(self.cid(), self._epoch(), at(self.t), room, move, self.s.version if basis is None else basis))

    def commit_kind(self, kind: MoveKind, room: str = "main") -> tuple[Event, ...] | Rejection:
        choice = next(c for c in self.choices(room) if c.kind is kind)
        return self.commit(room, choice)

    def end_speech(self, room: str = "main", outcome: SpeechOutcome = SpeechOutcome.COMPLETED) -> tuple[Event, ...]:
        floor = self.s.rooms[room].floor
        assert floor.ref is not None
        return self.ok(EndLumiSpeech(self.cid(), self._epoch(), at(self.t), room, floor.ref, outcome))

    def say(self, room: str = "main") -> tuple[Event, ...] | Rejection:
        """The policy's move, committed and spoken to the end (a turn opens for an invitation)."""
        result = self.commit(room)
        if isinstance(result, Rejection):
            return result
        return self.end_speech(room)

    def commit_wait_cue_command(self, room: str = "main") -> CommitMove:
        """A commit of the plan's `WaitCue`, whatever the envelope says (for the refusals)."""
        move = self.move_for(Choice(MoveKind.WAIT_CUE, "wait"), room)
        return CommitMove(self.cid(), self._epoch(), at(self.t), room, move, self.s.version)

    def ok_speech(self, room: str, u: str, who: str | None, **kw: Any) -> tuple[Event, ...]:
        result = self.speech(room, u, who, **kw)
        assert not isinstance(result, Rejection), result
        return result

    def rej_credit(self, room: str, p: str, u: str) -> str:
        result = self.credit(room, p, u)
        assert isinstance(result, Rejection), result
        return result.code

    def rej_tick(self, room: str | None = None) -> str:
        result = self.tick(room)
        assert isinstance(result, Rejection), result
        return result.code

    def rej_stale_epoch(self, epoch: int) -> str:
        return self.rej(Tick(self.cid(), epoch, at(self.t), None))

    def rej_commit(self, basis: int) -> str:
        """The code of the refusal of the policy's move decided at `basis`."""
        result = self.commit(basis=basis)
        assert isinstance(result, Rejection), result
        return result.code

    def rej_action(self, kind: TeacherActionKind, **kw: str | None) -> str:
        result = self.teacher(kind, **kw)
        assert isinstance(result, Rejection), result
        return result.code

    def context(self, room: str, kind: MoveKind, refs: tuple[Any, ...] = ()) -> Any:
        return room_context(self.s, room, kind, refs)


def running(children: int = 3, plan: GroupPlan | None = None) -> Class:
    """A started class with `children` admitted children in the main room (their intro not yet said)."""
    c = Class(plan or make_plan())
    for i in range(1, children + 1):
        c.admit(f"c{i}")
    c.start()
    return c
