"""The stateful machine over `decide` and `evolve` (specs/001-tutoring T013) and the step check every `pt-step` shares.

`check_step(invariant, j_state, command)` is the inductiveness check: from a state that satisfies J of the invariant, the command
(valid or not) is decided as the spec says (`decision_ref`), produces the events the spec lists (`events_ref`), takes the state
where the reference fold takes it, and leaves J true and the invariant's step properties intact. `LessonMachine` is the
`pt-trace`: random commands from Init with the log kept as a ghost record outside the aggregate, every J checked after every
step as an `@invariant()`; a subclass restricts it to one invariant's J so that each invariant has its own trace test.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, precondition, rule

from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Classification,
    CommitMove,
    EndReason,
    EndSession,
    Event,
    Grade,
    MoveType,
    PauseReason,
    PauseSession,
    RecordResponse,
    ResumeSession,
    decide,
    evolve,
    next_step,
    policy,
    rehydrate,
    resume,
)
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import HEARD, NEUTRAL, SPOKEN, start_command, verdict
from tests.property.tutoring.strategies import OPEN_CLASSES, JState, commands, plans

INVARIANTS = tuple(f"TUT-I{n}" for n in range(1, 11))

J = {
    "TUT-I1": o.j1, "TUT-I2": o.j2, "TUT-I3": o.j3, "TUT-I4": o.j4, "TUT-I5": o.j5, "TUT-I6": o.j6, "TUT-I7": o.j7,
    "TUT-I8": lambda s, log: o.j8(s, log, next_step), "TUT-I9": o.j9, "TUT-I10": o.j10,
}


@dataclass(frozen=True)
class Stepped:
    before: JState
    command: object
    outcome: tuple[Event, ...] | Rejection
    after: JState

    @property
    def events(self) -> tuple[Event, ...]:
        return () if isinstance(self.outcome, Rejection) else self.outcome


def run(js: JState, command) -> Stepped:
    """`decide`, then `evolve` over its events; a rejection or a duplicate leaves the state and the log as they were."""
    outcome = decide(js.state, command)
    if isinstance(outcome, Rejection) or not outcome:
        return Stepped(js, command, outcome, js)
    state = js.state
    for event in outcome:
        state = evolve(state, event)
    return Stepped(js, command, outcome, JState(state, js.log + outcome))


def init_state(plan) -> JState:
    """Init: the state after `SessionStarted` with a well-formed plan, and the log that has it."""
    started = decide(None, start_command(plan))
    assert isinstance(started, tuple), started
    return JState(evolve(None, started[0]), started)


def explain(step: Stepped) -> str:
    return f"{type(step.command).__name__} on a state at cursor {step.before.state.cursor}, {step.before.state.phase.kind.value}"


def check_decision(step: Stepped) -> None:
    """The command is accepted, rejected or taken as a duplicate as §4 and §5 say, with the events §4 lists, and the new state is
    where the reference fold takes the old one."""
    s, command = step.before.state, step.command
    expected = o.decision_ref(s, command)
    if isinstance(step.outcome, Rejection):
        assert expected == "reject", (explain(step), step.outcome)
        assert step.after == step.before
        return
    if not step.outcome:
        assert expected == "duplicate", explain(step)
        assert step.after == step.before
        return
    assert expected == "accept", (explain(step), [type(e).__name__ for e in step.outcome])
    wanted = o.events_ref(s, command)
    assert [type(e) for e in step.outcome] == [kind for kind, _ in wanted], explain(step)
    for event, (_, fields) in zip(step.outcome, wanted, strict=True):
        assert {name: getattr(event, name) for name in fields} == fields, (explain(step), type(event).__name__)
    fold = o.RefFold.from_state(s)
    for event in step.outcome:
        fold.feed(event)
    assert step.after.state == fold.state(), explain(step)


def battery(js: JState) -> list:
    """Every move (with a neutral text and a valid verdict), every classification answering the awaited prompt, the other
    commands, and the words of the plan said by each move the envelope allows: a state is probed with all of them, so that the
    boundaries of the guards are met whatever a random command would have been."""
    s, now = js.state, js.state.last_now + timedelta(seconds=1)
    prompt = s.last_prompt.pid if s.last_prompt is not None else "none"
    found: list = [CommitMove(f"k{n}", s.epoch, now, move, NEUTRAL, verdict(NEUTRAL), meta=SPOKEN) for n, move in enumerate(MoveType)]
    for n, c in enumerate(Classification):
        found.append(RecordResponse(f"r{n}", s.epoch, now, prompt, None if c is Classification.SILENCE else RedactedText("an answer"),
                                    c, Grade.CONFIDENT if c is Classification.CORRECT else None, HEARD))
    found += [PauseSession("p0", s.epoch, now, PauseReason.NO_RESPONSE), ResumeSession("u0", s.epoch + 1, now, "conn-a", 100),
              ResumeSession("u1", s.epoch + 1, now, "conn-b", 0), EndSession("e0", s.epoch, now, EndReason.ABANDONED),
              EndSession("e1", s.epoch, now, EndReason.SAFETY)]
    lexemes = [w.leak.lexeme for w in (*s.plan.words, *s.plan.held_out)]
    for n, move in enumerate(sorted(o.allowed_ref(s), key=lambda m: m.value)):
        for k, lexeme in enumerate(lexemes):
            text = f"It is {lexeme} today."
            found.append(CommitMove(f"w{n}-{k}", s.epoch, now, move, text, verdict(text), meta=SPOKEN))
    return found


def check_all(invariant_id: str, js: JState) -> None:
    """The battery from one J-state: each command is a step from that state."""
    assert J[invariant_id](js.state, js.log), "the generator drew a state that is not a J-state"
    for command in battery(js):
        check_step(invariant_id, js, command, precondition=False)


def check_step(invariant_id: str, js: JState, command, precondition: bool = True) -> JState:
    """One step from a state that satisfies J of `invariant_id`: the common checks, J of the new state, the step properties."""
    assert not precondition or J[invariant_id](js.state, js.log), "the generator drew a state that is not a J-state"
    step = run(js, command)
    check_decision(step)
    s0, s1, events = js.state, step.after.state, step.events
    assert J[invariant_id](s1, step.after.log), (invariant_id, explain(step))
    if invariant_id == "TUT-I2":
        assert o.i2_step(s0, command, events, s1), explain(step)
    elif invariant_id == "TUT-I5":
        assert o.i5_step(s0, events), explain(step)
    elif invariant_id == "TUT-I9":
        assert o.i9_step(s0, events, s1, js.log), explain(step)
    return step.after


class LessonMachine(RuleBasedStateMachine):
    """Random commands from Init (a lesson that has started); `only` names the invariants whose J is checked (None: all)."""

    only: frozenset[str] | None = None

    def __init__(self) -> None:
        super().__init__()
        self.js: JState | None = None
        self.count = 0

    def on(self, invariant_id: str) -> bool:
        return self.only is None or invariant_id in self.only

    @initialize(plan=plans())
    def start(self, plan) -> None:
        self.js = init_state(plan)

    @rule(data=st.data(), rare=st.sampled_from([False] * 5 + [True]))
    def command(self, data: st.DataObject, rare: bool) -> None:
        """Any command, valid or not (now and then)."""
        if rare:
            self._step(data.draw(commands(self.js, fresh=f"m{self.count}-")))

    def _step(self, command) -> None:
        self.count += 1
        step = run(self.js, command)
        check_decision(step)
        for invariant_id, check in (("TUT-I2", lambda: o.i2_step(step.before.state, step.command, step.events, step.after.state)),
                                    ("TUT-I5", lambda: o.i5_step(step.before.state, step.events)),
                                    ("TUT-I9", lambda: o.i9_step(step.before.state, step.events, step.after.state, step.before.log))):
            if self.on(invariant_id):
                assert check(), (invariant_id, explain(step))
        self.js = step.after

    @precondition(lambda self: self.js.state.phase.awaiting and not self.js.state.reengage)
    @rule(c=st.sampled_from([Classification.CORRECT] * 4 + list(OPEN_CLASSES)), rare=st.sampled_from([False] * 40 + [True]),
          seconds=st.sampled_from([0, 1, 2, 5, 30]), strong=st.booleans())
    def the_child_answers_the_prompt(self, c: Classification, rare: bool, seconds: int, strong: bool) -> None:
        """A response to the prompt the lesson awaits (the lesson is played, not only probed); now and then a request to stop or an
        unsafe answer."""
        if rare:
            c = Classification.STOP_REQUEST if seconds % 2 else Classification.UNSAFE
        s = self.js.state
        prompt = s.last_prompt.pid if s.last_prompt is not None else "none"
        grade = (Grade.CONFIDENT if strong else Grade.DOUBTFUL) if c is Classification.CORRECT else None
        text = None if c is Classification.SILENCE else RedactedText("a synthetic answer")
        self._step(RecordResponse(f"p{self.count}", s.epoch, s.last_now + timedelta(seconds=seconds), prompt, text, c, grade))

    @precondition(lambda self: bool(o.allowed_ref(self.js.state)))
    @rule(seconds=st.sampled_from([0, 1, 2, 5, 30]))
    def the_tutor_follows_the_policy(self, seconds: int) -> None:
        """The policy's move, in words that say no concealed word (a move that resolves a question says its word)."""
        s = self.js.state
        move = o.policy_ref(s)
        if move is None:
            return
        text = f"Yes, it is {s.plan.leak(s.q.o).lexeme}!" if move in (MoveType.CONFIRM, MoveType.REVEAL) and s.q is not None else NEUTRAL
        self._step(CommitMove(f"q{self.count}", s.epoch, s.last_now + timedelta(seconds=seconds), move, text, verdict(text)))

    @rule(gap=st.sampled_from([0, 5, 29, 31, 100, 90_000]), pause=st.booleans(), rare=st.sampled_from([False] * 12 + [True]))
    def the_connection_changes(self, gap: int, pause: bool, rare: bool) -> None:
        """A device switch or a reconnection (rarely): a pause, then a resume that raises the epoch by one."""
        if not rare:
            return
        s = self.js.state
        if pause and s.status.value == "Active":
            self._step(PauseSession(f"s{self.count}", s.epoch, s.last_now + timedelta(seconds=1), PauseReason.DISCONNECTED))
        s = self.js.state
        self._step(ResumeSession(f"u{self.count}", s.epoch + 1, s.last_now + timedelta(seconds=1), f"conn-{self.count}", gap))

    def check_j(self, invariant_id: str) -> None:
        if self.js is not None and self.on(invariant_id):
            assert J[invariant_id](self.js.state, self.js.log), invariant_id

    @invariant()
    def j1(self) -> None:
        self.check_j("TUT-I1")

    @invariant()
    def j2(self) -> None:
        self.check_j("TUT-I2")

    @invariant()
    def j3(self) -> None:
        self.check_j("TUT-I3")

    @invariant()
    def j4(self) -> None:
        self.check_j("TUT-I4")

    @invariant()
    def j5(self) -> None:
        self.check_j("TUT-I5")

    @invariant()
    def j6(self) -> None:
        self.check_j("TUT-I6")

    @invariant()
    def j7(self) -> None:
        self.check_j("TUT-I7")

    @invariant()
    def j8(self) -> None:
        self.check_j("TUT-I8")
        if self.js is not None and self.on("TUT-I8"):  # (f): the five items are functions of the log alone
            assert resume(rehydrate(self.js.log)) == resume(self.js.state)  # type: ignore[arg-type]

    @invariant()
    def j9(self) -> None:
        self.check_j("TUT-I9")

    @invariant()
    def j10(self) -> None:
        self.check_j("TUT-I10")

    @invariant()
    def the_state_is_the_fold_of_the_log(self) -> None:
        """O4: replaying the log that `decide` produced gives the state; it is the state the reference fold gives too."""
        if self.js is not None:
            assert rehydrate(self.js.log) == self.js.state == o.ref_fold(self.js.log)  # type: ignore[arg-type]

    @invariant()
    def the_policy_chooses_inside_the_envelope(self) -> None:
        if self.js is not None:
            chosen = policy(self.js.state)
            assert (chosen.move if chosen else None) == o.policy_ref(self.js.state)


def trace_case(invariant_id: str, name: str) -> type:
    """The `pt-trace` test of one invariant: the machine, restricted to that invariant's J, as a pytest test case."""
    machine = type(name, (LessonMachine,), {"only": frozenset({invariant_id})})
    case = machine.TestCase
    case.settings = settings(max_examples=60, stateful_step_count=50, deadline=None, derandomize=settings.default.derandomize)
    return case
