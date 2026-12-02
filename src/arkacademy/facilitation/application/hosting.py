"""`011` behind `009`'s console host (specs/011-facilitation FAC-D20, FAC-D21, contracts/teacher-console-api.md; T070).

`FacilitationConsole` implements `009`'s `ConsoleBackend` (the commands as `ConsoleCommand`s under a `ClassScope`, answered with
`ConsoleReply`s whose refusals are `011`'s four codes, and the view as an async stream of the console's own view) and, with
`ClassRegistry`, its `TimerSink`, `RunningClasses` and `ClassOps`. A command's cause is the idempotency key; a retried request is
adopted, not applied twice. The view is the console's: nickname, presence, eligibility, floors, Lumi's state, the plan position and the
alerts (an alert stays until a teacher acknowledges it: `POST /rooms/{room}/ack {"alert_id"}`); the facilitator-lost alert is raised by
this service from the runner's heartbeat, which does not pass through the runner or the event store (FAC-P4 S-P4.5). Nothing here
reaches a child's record, a household, a transcript or a frame."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from arkacademy.facilitation.domain import (
    AcknowledgeTeacher,
    ApplyTeacherCommand,
    ClassSession,
    EndClass,
    FloorKind,
    OpenBreakout,
    OpenClass,
    StartClass,
    TeacherAction,
    TeacherActionKind,
    eligible,
)
from arkacademy.facilitation.domain.values import EndReason
from arkacademy.platform.contracts.class_timers import RunningClass, Timer, TimerKind
from arkacademy.platform.contracts.console import ConsoleCommand, ConsoleReply
from arkacademy.shared.ids import ClassId, OperatorId
from arkacademy.shared.result import Rejection
from arkacademy.shared.scope import ClassScope

from . import ids
from .committer import ClassCommitter, Committed
from .ports import ClassStore, Clock
from .runner import RoomRunner

CODES = {
    "not-invitable": {
        "not_invitable",
        "not_eligible",
        "unknown_participant",
        "unknown_room",
        "bad_members",
        "not_in_main",
        "room_exists",
        "not_breakout",
        "phase_not_breakout",
        "not_taken_over",
    },
    "no-acknowledgement": {"no_acknowledgement", "ack_stale", "console_not_connected"},
    "class-ended": {"terminal"},
}
ACTIONS = {
    "pause": TeacherActionKind.PAUSE,
    "resume": TeacherActionKind.RESUME,
    "skip": TeacherActionKind.SKIP,
    "takeover": TeacherActionKind.TAKE_OVER,
    "release": TeacherActionKind.RELEASE,
    "invite": TeacherActionKind.INVITE_CHILD,
    "remove_child": TeacherActionKind.REMOVE_CHILD,
    "cue": TeacherActionKind.CUE,
    "end": TeacherActionKind.END,
}
CUE_KINDS = frozenset({"reanchor"})
LUMI_STATES = ("idle", "speaking", "listening", "held", "handed_back", "lost")


def code_of(rejection: Rejection) -> str:
    """`011`'s closed list for a refusal by `decide` (never the detail, which may name a room or a child)."""
    for code, reasons in CODES.items():
        if rejection.code in reasons:
            return code
    return "stale"


@dataclass
class Alert:
    alert_id: str
    kind: str
    room: str
    at: datetime
    acknowledged: bool = False


@dataclass
class AlertBoard:
    """The alerts of the classes, shown until a teacher acknowledges them. Raised by the committed events (hand-back, safety hold, a lost
    breakout) and by the console's own facilitator-lost path."""

    alerts: dict[str, list[Alert]] = field(default_factory=dict)

    def raise_(self, class_id: str, kind: str, room: str, at: datetime) -> Alert:
        rows = self.alerts.setdefault(class_id, [])
        open_same = next((a for a in rows if a.kind == kind and a.room == room and not a.acknowledged), None)
        if open_same is not None:
            return open_same  # one open alert of a kind per room until it is acknowledged
        alert = Alert(f"a-{len(rows) + 1}", kind, room, at)
        rows.append(alert)
        return alert

    def acknowledge(self, class_id: str, alert_id: str) -> bool:
        for a in self.alerts.get(class_id, []):
            if a.alert_id == alert_id:
                a.acknowledged = True
                return True
        return False

    def view(self, class_id: str) -> list[dict[str, Any]]:
        return [
            {"id": a.alert_id, "kind": a.kind, "room": a.room, "at": a.at.isoformat(), "acknowledged": a.acknowledged}
            for a in self.alerts.get(class_id, [])
        ]


class ClassRegistry:
    """The classes this process runs: their runners and the time each runner last said it was alive."""

    def __init__(self) -> None:
        self.runners: dict[str, RoomRunner] = {}
        self.heartbeat: dict[str, datetime] = {}

    def add(self, runner: RoomRunner, now: datetime) -> None:
        self.runners[runner.class_id] = runner
        self.heartbeat[runner.class_id] = now

    def beat(self, class_id: str, now: datetime) -> None:
        self.heartbeat[class_id] = now


def _reply(outcome: Committed | Rejection | None) -> ConsoleReply:
    if isinstance(outcome, Rejection):
        return ConsoleReply(409, code=code_of(outcome))
    return ConsoleReply(204)


class FacilitationConsole:
    """`ConsoleBackend`, `TimerSink`, `RunningClasses` and `ClassOps` of `011`."""

    def __init__(
        self,
        store: ClassStore,
        committer: ClassCommitter,
        clock: Clock,
        registry: ClassRegistry,
        board: AlertBoard,
        *,
        assemble: Any = None,
        poll_s: float = 1.0,
    ) -> None:
        self._store, self._committer, self._clock, self._registry, self._board = store, committer, clock, registry, board
        self._assemble, self._poll_s = assemble, poll_s

    # -- ConsoleBackend ---------------------------------------------------------------------------------------------------------

    async def handle(self, command: ConsoleCommand) -> ConsoleReply:
        name = command.name.removeprefix("console.")
        if name == "open_class":
            return self._open(command)
        scope = command.scope
        assert isinstance(scope, ClassScope)
        class_id = scope.class_id
        state = self._store.load(class_id)
        if state is None:
            return ConsoleReply(409, code="stale")
        now = max(self._clock.now(), state.last_now)
        key = command.idempotency_key
        operator = scope.operator_id
        if name == "start":
            return _reply(self._committer.apply(class_id, StartClass(ids.command_id(class_id, "start", key), state.epoch, now)))
        if name == "ack":
            return self._ack(class_id, operator, command, state, now, key)
        if name == "open_breakout":
            raw = command.body.get("members")
            members = tuple(str(m) for m in raw if isinstance(m, str)) if isinstance(raw, list) else ()
            new_room = str(command.body.get("room_id") or f"b{sum(1 for r in state.rooms if r != 'main') + 1}")
            return _reply(
                self._committer.apply(
                    class_id, OpenBreakout(ids.command_id(class_id, "breakout", key), state.epoch, now, new_room, members)
                )
            )
        if name == "end":
            return _reply(
                self._committer.apply(
                    class_id,
                    ApplyTeacherCommand(ids.teacher_id(class_id, key), state.epoch, now, operator, TeacherAction(TeacherActionKind.END)),
                )
            )
        kind = ACTIONS.get(name)
        if kind is None:
            return ConsoleReply(409, code="stale")
        room = command.params.get("room_id")
        child = command.params.get("participant_id") or (
            str(command.body["participant_id"]) if isinstance(command.body.get("participant_id"), str) else None
        )
        cue = None
        if kind is TeacherActionKind.CUE:
            cue = str(command.body.get("kind", "reanchor"))
            if cue not in CUE_KINDS:
                return ConsoleReply(409, code="stale")
        action = TeacherAction(
            kind,
            room=room
            if kind in (TeacherActionKind.TAKE_OVER, TeacherActionKind.RELEASE, TeacherActionKind.INVITE_CHILD)
            else (room or ("main" if kind is TeacherActionKind.CUE else None)),
            child=child,
            cue=cue,
        )
        return _reply(
            self._committer.apply(class_id, ApplyTeacherCommand(ids.teacher_id(class_id, key), state.epoch, now, operator, action))
        )

    def _ack(self, class_id: str, operator: str, command: ConsoleCommand, state: ClassSession, now: datetime, key: str) -> ConsoleReply:
        alert_id = command.body.get("alert_id")
        if isinstance(alert_id, str):  # acknowledging an alert clears nothing in any child's gate (FAM-D7); the view then says so
            return ConsoleReply(204) if self._board.acknowledge(class_id, alert_id) else ConsoleReply(409, code="stale")
        action = TeacherAction(TeacherActionKind.ACKNOWLEDGE_BREAKOUT, room=command.params.get("room_id"))
        return _reply(
            self._committer.apply(class_id, ApplyTeacherCommand(ids.teacher_id(class_id, key), state.epoch, now, operator, action))
        )

    def _open(self, command: ConsoleCommand) -> ConsoleReply:
        body = command.body
        if self._assemble is None or not isinstance(body.get("plan_id"), str):
            return ConsoleReply(409, code="stale")
        raw_roster = body.get("roster")
        roster = tuple(str(c) for c in raw_roster if isinstance(c, str)) if isinstance(raw_roster, list) else ()
        arm = body.get("arm")
        out = self._assemble.assemble(
            str(body["plan_id"]),
            int(str(body.get("version", 1))),
            str(body.get("content_hash", "")),
            roster,
            arm if isinstance(arm, str) else None,
        )
        if out.plan is None:
            return ConsoleReply(409, code="stale")
        class_id = "cl-" + ids.command_id("class", "open", command.idempotency_key)[:24]
        operator = command.scope.operator_id
        outcome = self._committer.apply(
            class_id,
            OpenClass(
                ids.command_id(class_id, "open", command.idempotency_key),
                1,
                self._clock.now(),
                class_id,
                out.plan_ref,
                out.plan,
                (operator,),
                out.held_out,
            ),
        )
        if isinstance(outcome, Rejection):
            return ConsoleReply(409, code=code_of(outcome))
        return ConsoleReply(201, {"class_id": class_id})

    async def view(self, scope: ClassScope) -> AsyncIterator[Mapping[str, object]]:
        last: object = None
        while True:
            current = self.view_now(scope.class_id)
            if current is None:
                return
            if current != last:
                last = current
                yield current
            if current["class"]["status"] == "Ended":
                return
            await asyncio.sleep(self._poll_s)

    def view_now(self, class_id: str) -> dict[str, Any] | None:
        state = self._store.load(class_id)
        if state is None:
            return None
        now = self._clock.now()
        beat = self._registry.heartbeat.get(class_id)
        age = None if beat is None else (now - beat).total_seconds()
        alive = age is not None and age <= state.plan.params.deadman_s  # R = 15 s by default (FAC-Q11)
        if not alive and state.status.value in ("Running", "Closing"):
            self._board.raise_(class_id, "facilitator_lost", "main", now)  # written by the console's own service (FAC-P4 S-P4.5)
        return self._view(state, now, alive, age)

    def _view(self, s: ClassSession, now: datetime, alive: bool, age: float | None) -> dict[str, Any]:
        rooms = []
        for room_id, r in sorted(s.rooms.items()):
            holder = r.floor.kind is FloorKind.CHILD
            lumi = (
                "lost"
                if not alive
                else "handed_back"
                if r.mode.value == "HandedBack"
                else "held"
                if r.mode.value != "Live"
                else "speaking"
                if r.floor.kind is FloorKind.LUMI
                else "listening"
                if r.floor.kind is not FloorKind.FREE
                else "idle"
            )
            rooms.append(
                {
                    "id": room_id,
                    "kind": r.kind,
                    "mode": r.mode.value,
                    "floor": {
                        "holder": r.floor.kind.value,
                        "nickname": s.participants[r.floor.ref].nickname.reveal() if holder and r.floor.ref in s.participants else None,
                        "since_s": max(0, int((now - r.since).total_seconds())),
                    },
                    "lumi": {"state": lumi},
                    "members": [
                        {
                            "id": p,
                            "nickname": s.participants[p].nickname.reveal(),
                            "present": s.participants[p].facets.present,
                            "eligible": eligible(s, p),
                            "released": r.ledger[p].released,
                        }
                        for p in sorted(r.members)
                        if p in s.participants
                    ],
                    "ladder": None if r.ladder is None else {"rung": r.ladder.rung, "rungs": len(s.plan.ladder)},
                    "drift": sorted(k.value for k in r.drift),
                }
            )
        elapsed = 0 if s.phase_start is None else int((now - s.phase_start).total_seconds())
        remaining = None if s.started_at is None else max(0, int(s.plan.params.budget_s - (now - s.started_at).total_seconds()))
        return {
            "class": {
                "status": s.status.value,
                "ended_reason": None if s.end_reason is None else s.end_reason.value,
                "phase": {"index": s.cursor, "kind": s.phase.kind.value, "elapsed_s": elapsed, "budget_s": s.phase.budget_s},
                "remaining_s": remaining,
            },
            "teachers": [{"id": t, "console_connected": v.last_ack_at is not None} for t, v in sorted(s.teachers.items())],
            "rooms": rooms,
            "alerts": self._board.view(s.class_id),
            "facilitator": {"alive": alive, "heartbeat_age_s": None if age is None else int(age)},
        }

    # -- TimerSink, RunningClasses, ClassOps ----------------------------------------------------------------------------------------

    async def deliver(self, scope: ClassScope, timer: Timer) -> None:
        """A due timer is a `Tick`, applied once by its id (C1); it raises when no runner serves the class (it is delivered again)."""
        runner = self._registry.runners.get(scope.class_id)
        if runner is None:
            raise LookupError("no runner serves the class")
        parts = timer.timer_id.split(".")  # a room's timer is `r.<room>.<epoch ms>` (adapters/pg_store.timer_id)
        room = (
            parts[1]
            if len(parts) == 3 and parts[0] == "r"
            else None
            if timer.kind in (TimerKind.WATCHDOG, TimerKind.TIME_BOX, TimerKind.ACKNOWLEDGEMENT)
            else "main"
        )
        runner.on_timer(timer.timer_id, room)
        runner.heartbeat()
        self._registry.beat(scope.class_id, self._clock.now())

    async def running(self) -> Sequence[RunningClass]:
        out = []
        for class_id, beat in sorted(self._registry.heartbeat.items()):
            state = self._store.load(class_id)
            if state is not None and state.status.value in ("Running", "Closing"):
                out.append(RunningClass(ClassScope(ClassId(class_id), OperatorId("operator-synthetic-1")), beat))
        return out

    async def hand_back_and_end(self, scope: ClassScope) -> None:
        """The runner is gone: tell the teacher and end the class with a hand-back. Idempotent (the ids derive from the class)."""
        state = self._store.load(scope.class_id)
        if state is None or state.status.value == "Ended":
            return
        now = max(self._clock.now(), state.last_now)
        self._board.raise_(scope.class_id, "facilitator_lost", "main", now)
        self._committer.apply(
            scope.class_id, EndClass(ids.command_id(scope.class_id, "end", "facilitator-lost"), state.epoch, now, EndReason.ABANDONED)
        )

    def acknowledge_heartbeat(self, class_id: str, teacher: str, heartbeat_id: str) -> Committed | Rejection:
        state = self._store.load(class_id)
        assert state is not None
        return self._committer.apply(
            class_id,
            AcknowledgeTeacher(ids.command_id(class_id, "ack", heartbeat_id), state.epoch, max(self._clock.now(), state.last_now), teacher),
        )
