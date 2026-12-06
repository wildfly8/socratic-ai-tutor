"""The stateful machine over `decide` and `evolve` (specs/001-tutoring T110) and the step check every `pt-step` shares.

`check_step(invariant, j_state, command)` is the inductiveness check: from a state that satisfies J of the invariant, the command
(valid or not) is decided as the spec says (`decision_ref`), produces the events the spec lists (`events_ref`, compared exactly),
takes the state where the reference fold takes it, and leaves J true and the invariant's step properties intact. `LessonMachine` is
the `pt-trace`: random commands from Init with the log kept as a ghost record outside the aggregate, every J checked after every step
as an `@invariant()`; a subclass restricts it to one invariant's J so that each invariant has its own trace test.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, precondition, rule

from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from socratic_ai_tutor.tutoring.domain import (
    Band,
    CommitMove,
    EndReason,
    EndSession,
    Event,
    Label,
    LessonSession,
    MoveType,
    PauseReason,
    PauseSession,
    RecordResponse,
    ResumeSession,
    Status,
    decide,
    evolve,
    next_step,
    policy,
    rehydrate,
    resume,
)
from tests.property.tutoring import oracles as o
from tests.property.tutoring.factories import HEARD, NEUTRAL, SPOKEN, start_command, verdict
from tests.property.tutoring.strategies import (
    GAPS,
    LABEL_WEIGHTS,
    WORD_KINDS,
    JState,
    commands,
    open_claim,
    plans,
    texts_for,
    words_for,
)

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
    s = step.before.state
    return f"{type(step.command).__name__} {getattr(step.command, 'move', '')} on a state at cursor {s.cursor}, {s.phase.kind.value}, rule {o.rule_ref(s)}"


def check_decision(step: Stepped) -> None:
    """The command is accepted, rejected or taken as a duplicate as §4 and §5 say, with exactly the events §4 lists, and the new state
    is where the reference fold takes the old one."""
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
    assert step.outcome == o.events_ref(s, command), explain(step)
    fold = o.RefFold.from_state(s)
    for event in step.outcome:
        fold.feed(event)
    assert step.after.state == fold.state(), explain(step)


def contribution_commands(s: LessonSession, now, prompt: str) -> list:
    """Every label, both bands, and the words of each kind against the open question's claim, all answering the awaited prompt."""
    claim = open_claim(s)
    found: list = []
    for n, label in enumerate(Label):
        for k, kind in enumerate(dict.fromkeys(WORD_KINDS)):
            for b, band in enumerate(Band):
                text = None if label is Label.SILENCE else RedactedText(words_for(claim, kind))
                found.append(RecordResponse(f"r{n}-{k}-{b}", s.epoch, now, prompt, text, label, band, HEARD))
    return found


def battery(js: JState) -> list:
    """Every move (with a neutral text and a valid verdict), every label in both bands with every kind of words answering the awaited
    prompt, the other commands, and the plan's terms (and the open claim's) said by each move the envelope allows: a state is probed
    with all of them, so that the boundaries of the guards are met whatever a random command would have been."""
    s, now = js.state, js.state.last_now + timedelta(seconds=1)
    prompt = s.last_prompt.pid if s.last_prompt is not None else "none"
    found: list = [CommitMove(f"k{n}", s.epoch, now, move, NEUTRAL, verdict(NEUTRAL), meta=SPOKEN) for n, move in enumerate(MoveType)]
    found += contribution_commands(s, now, prompt)
    found += [PauseSession("p0", s.epoch, now, PauseReason.NO_RESPONSE), ResumeSession("u0", s.epoch + 1, now, "conn-a", 100),
              ResumeSession("u1", s.epoch + 1, now, "conn-b", 0), EndSession("e0", s.epoch, now, EndReason.ABANDONED),
              EndSession("e1", s.epoch, now, EndReason.SAFETY)]
    specs = [t for c in s.plan.claims for t in c.terms] + [t for h in s.plan.held_out for t in h.terms]
    for n, move in enumerate(sorted(o.allowed_ref(s), key=lambda m: m.value)):
        for k, spec in enumerate(specs):
            text = f"It is {spec.forms[0]} today."
            found.append(CommitMove(f"w{n}-{k}", s.epoch, now, move, text, verdict(text), meta=SPOKEN))
    return found


def check_all(invariant_id: str, js: JState) -> None:
    """The battery from one J-state: each command is a step from that state."""
    assert J[invariant_id](js.state, js.log), "the generator drew a state that is not a J-state"
    for command in battery(js):
        check_step(invariant_id, js, command, precondition=False)


def consistent(js: JState) -> bool:
    """Every J holds: a state the reference is faithful to (the code and the reference are compared only there: a state that breaks
    one invariant, such as an open question at a step other than the cursor, is one the spec says nothing about)."""
    return all(J[i](js.state, js.log) for i in INVARIANTS)


def check_step(invariant_id: str, js: JState, command, precondition: bool = True) -> JState:
    """One step from a state that satisfies J of `invariant_id`: the decision is the reference's when every J holds, J of the new
    state, the step properties."""
    assert not precondition or J[invariant_id](js.state, js.log), "the generator drew a state that is not a J-state"
    step = run(js, command)
    if consistent(js):
        check_decision(step)
    s0, s1, events = js.state, step.after.state, step.events
    assert J[invariant_id](s1, step.after.log), (invariant_id, explain(step))
    if invariant_id == "TUT-I2":
        assert o.i2_step(s0, command, events, s1), explain(step)
    elif invariant_id == "TUT-I5":
        assert o.i5_step(s0, events), explain(step)
    elif invariant_id == "TUT-I8":
        assert o.i8_context(s1, resume(s1)), explain(step)
    elif invariant_id == "TUT-I9":
        assert o.i9_step(s0, events, s1, js.log), explain(step)
    return step.after


class LessonMachine(RuleBasedStateMachine):
    """Random commands from Init (a session that has started); `only` names the invariants whose J is checked (None: all)."""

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

    @precondition(lambda self: self.js.state.status is Status.ACTIVE and self.js.state.phase.awaiting and not self.js.state.reengage)
    @rule(label=st.sampled_from([lab for lab, weight in LABEL_WEIGHTS.items() for _ in range(weight)]), kind=st.sampled_from(WORD_KINDS),
          band=st.sampled_from(list(Band)), seconds=st.sampled_from([0, 1, 2, 5, 30]))
    def the_learner_contributes(self, label: Label, kind: str, band: Band, seconds: int) -> None:
        """A contribution to the prompt the session awaits (the session is played, not only probed)."""
        s = self.js.state
        text = None if label is Label.SILENCE else RedactedText(words_for(open_claim(s), kind))
        self._step(RecordResponse(f"p{self.count}", s.epoch, s.last_now + timedelta(seconds=seconds), s.last_prompt.pid, text, label, band, HEARD))

    @precondition(lambda self: bool(o.allowed_ref(self.js.state)))
    @rule(seconds=st.sampled_from([0, 1, 2, 5, 30]), pick=st.integers(0, 3))
    def the_tutor_follows_the_policy(self, seconds: int, pick: int) -> None:
        """The policy's move, in words that state no concealed term (a move that resolves a question may state its term)."""
        s = self.js.state
        move = o.policy_ref(s)
        if move is None:
            return
        options = texts_for(s, move)
        text = options[pick % len(options)]
        self._step(CommitMove(f"q{self.count}", s.epoch, s.last_now + timedelta(seconds=seconds), move, text, verdict(text), frozenset(), SPOKEN))

    @rule(gap=st.sampled_from(GAPS), pause=st.booleans(), rare=st.sampled_from([False] * 12 + [True]))
    def the_connection_changes(self, gap: int, pause: bool, rare: bool) -> None:
        """A device switch or a reconnection (rarely): a pause, then a resume that raises the epoch by one."""
        if not rare:
            return
        s = self.js.state
        if pause and s.status is Status.ACTIVE:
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
        if self.js is not None and self.on("TUT-I8"):  # (f): the five items are functions of the log alone, and are §8's
            assert resume(rehydrate(self.js.log)) == resume(self.js.state)  # type: ignore[arg-type]
            assert o.i8_context(self.js.state, resume(self.js.state))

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
