"""The stateful machine over `decide` and `evolve` (specs/011-facilitation T010) and the step check every `pt-step` shares.

`check_step` is the inductiveness check: from a state that satisfies J of the invariant, the command (valid or not) is decided, the
state is where the fold of its events takes it, and J and the invariant's step properties hold after. `ClassMachine` is the
`pt-trace`: random commands from Init with the log kept as a ghost record outside the aggregate, the facts of the log rebuilt by
`oracles.Ghost`, every J and the log-level readings checked after every step; a subclass restricts it to one invariant.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, precondition, rule

from arkacademy.facilitation.domain import (
    ClassSession,
    ClassStatus,
    Command,
    FloorKind,
    MoveKind,
    RoomMode,
    decide,
    evolve,
    rehydrate,
)
from arkacademy.facilitation.domain.events import ClassEnded, Event, MoveCommitted
from arkacademy.facilitation.domain.values import SpeechOutcome
from arkacademy.shared.result import Rejection
from tests.property.facilitation import oracles as o
from tests.property.facilitation.factories import Class, at, facets
from tests.property.facilitation.strategies import class_states, commands, plans


def decide_and_fold(s: ClassSession, cmd: Command) -> tuple[tuple[Event, ...], ClassSession] | None:
    """`decide` (which must never raise) and the fold of its events; None for a refusal."""
    result = decide(s, cmd)
    if isinstance(result, Rejection):
        return None
    post = s
    for e in result:
        post = evolve(post, e)
    return result, post


def check_step(invariant_id: str, s: ClassSession, cmd: Command) -> None:
    """From `s` (a J-state) the command leaves J true and its step properties intact; a refusal changes nothing."""
    out = decide_and_fold(s, cmd)
    if out is None:
        return
    events, post = out
    (o.check_step_p if invariant_id in o.JP else o.check_step)(invariant_id, s, cmd, events, post)


def j_states(invariant_id: str) -> st.SearchStrategy[ClassSession]:
    """States that satisfy J of `invariant_id` and nothing else is promised of them (O2: inductiveness, not reachability)."""
    return class_states().filter(o.JP.get(invariant_id) or o.J[invariant_id])


def j_step_cases(invariant_id: str) -> st.SearchStrategy[tuple[ClassSession, Command]]:
    return j_states(invariant_id).flatmap(lambda s: st.tuples(st.just(s), commands(s, invariant_id)))


class CheckedClass(Class):
    """The driver of `factories.Class`, with the invariant's step check run on every command that is accepted."""

    def __init__(self, *args: Any, checks: tuple[str, ...] = o.ALL_J, **kw: Any) -> None:
        self.checks = checks
        self.ghost = o.Ghost()
        super().__init__(*args, **kw)

    def do(self, command: Any) -> tuple[Event, ...] | Rejection:
        pre = self.state
        result = super().do(command)
        if isinstance(result, Rejection) or pre is None:
            for e in ([] if isinstance(result, Rejection) else result):
                self.ghost.feed(e)
            return result
        for name in self.checks:
            (o.check_step_p if name in o.JP else o.check_step)(name, pre, command, result, self.s)
        for e in result:
            self.ghost.check_event(e)
            self.ghost.feed(e)
        return result


class ClassMachine(RuleBasedStateMachine):
    """Random classes from Init: the commands of `strategies.commands` against the real state, plus the policy's own moves, so that
    turns, ladders, hand-backs and resumes are reached. `CHECKS` are the invariants whose J and step properties are checked."""

    CHECKS: tuple[str, ...] = o.ALL_J

    @initialize(plan=plans())
    def open_class(self, plan: Any) -> None:
        self.c = CheckedClass(plan, checks=self.CHECKS)
        self.rounds: dict[tuple[str, str], int] = {}

    @precondition(lambda self: self.c.s.status is ClassStatus.OPEN)
    @rule(n=st.integers(1, 6))
    def bring_up(self, n: int) -> None:
        for i in range(1, n + 1):
            if f"c{i}" not in self.c.s.participants:
                self.c.do(self._admit(f"c{i}"))
        self.c.start()

    def _admit(self, p: str) -> Any:
        from arkacademy.facilitation.domain import AdmitChild
        from arkacademy.shared.childdata import Nickname
        from tests.property.facilitation.factories import CANARY

        return AdmitChild(self.c.cid(), self.c.s.epoch, at(self.c.t), p, "main", Nickname(f"{CANARY}{p}"), facets(), 1)

    @precondition(lambda self: self.c.s.status in (ClassStatus.RUNNING, ClassStatus.CLOSING))
    @rule()
    def play(self) -> None:
        """The policy's move in each room whose floor is free, spoken to the end."""
        for room in sorted(self.c.s.rooms):
            before = self.c.s
            if self.c.s.status is ClassStatus.ENDED or not self.c.choices(room):
                continue
            if isinstance(self.c.commit(room), Rejection):
                continue
            self._note_invitations(before, room)
            self.c.advance(1)
            if self.c.s.rooms[room].floor.kind is FloorKind.LUMI and self.c.s.status is not ClassStatus.ENDED:
                self.c.end_speech(room, SpeechOutcome.COMPLETED)

    def _note_invitations(self, before: ClassSession, room: str) -> None:
        """Property (b) read from the log: no child is passed over by `cap` policy invitations while invitable."""
        last = self.c.log[-3:]
        for e in last:
            if isinstance(e, MoveCommitted) and e.room == room and e.move.kind is MoveKind.INVITE and not e.directed:
                for p in before.rooms[room].members:
                    if o.invitable_o(before, room, p):
                        self.rounds[(room, p)] = 0 if p == e.move.addressee else self.rounds.get((room, p), 0) + 1
                        assert self.rounds[(room, p)] <= before.plan.params.cap - 1, "a child passed over for cap rounds"

    @precondition(lambda self: self.c.s.status in (ClassStatus.RUNNING, ClassStatus.CLOSING))
    @rule(seconds=st.sampled_from([1, 3, 9, 21, 31, 61]))
    def let_time_pass(self, seconds: int) -> None:
        """Time goes by and every timer that is due fires (the watchdog and each room's deadline)."""
        self.c.advance(seconds)
        self.c.tick()
        for room in sorted(self.c.s.rooms):
            r = self.c.s.rooms.get(room)
            if r is not None and r.deadline is not None and at(self.c.t) >= r.deadline and self.c.s.status is not ClassStatus.ENDED:
                self.c.tick(room)

    @rule(data=st.data())
    def any_command(self, data: st.DataObject) -> None:
        if self.c.s.status is ClassStatus.ENDED:
            return
        command = data.draw(commands(self.c.s, self.CHECKS[0] if len(self.CHECKS) == 1 else None))
        if command.now > at(self.c.t):
            self.c.t = (command.now - at(0)) / timedelta(seconds=1)
        self.c.do(command)

    @invariant()
    def j_holds_and_the_log_is_the_state(self) -> None:
        if not hasattr(self, "c"):
            return
        s = self.c.s
        for name in self.CHECKS:
            assert (o.JP.get(name) or o.J[name])(s), f"{name}: J does not hold"
        assert rehydrate(self.c.log) == s, "the state is not the fold of the log"
        assert s.version == len(self.c.log)
        started = s.started_at
        if started is not None:
            budget = timedelta(seconds=s.plan.params.budget_s)
            for e in self.c.log:
                assert e.at < started + budget or isinstance(e, ClassEnded), "an event at or after the budget"
        for r in s.rooms.values():
            if s.status in (ClassStatus.RUNNING, ClassStatus.CLOSING) and r.mode is RoomMode.LIVE:
                assert r.deadline is not None, "a live room has no armed deadline"
