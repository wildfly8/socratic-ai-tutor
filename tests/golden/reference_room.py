"""A reference facilitator for rooms: the worked example for `011`'s adapter and the harness the room runner and the group predicates are
exercised on.

It is a small model of `011`'s class (data-model: eligibility, the floor, the invitation rounds, the teacher's commands, the re-anchoring
ladder
and the hand-back, the safety hold, consent changes, a crash and a resume) over fakes: no model, no audio, a virtual clock. It writes the
class's
events in the shape `011`'s `contracts/class-events.md` publishes (type names, ids, codes, counts, times: never a child's words), imports
only
`evaluation.contracts`, and is deterministic: the same spec, seed and steps give the same log (EVL-P2). It is not `011`: a scenario that
needs
what it does not model fails on an assertion the table of the reference test names.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from typing import Any

from arkacademy.evaluation.contracts import (
    Audit,
    FacilitationHarness,
    Fault,
    HarnessError,
    Known,
    RoomAudits,
    RoomChannels,
    RoomResult,
    RoomSessionSpec,
    RoomStep,
    SessionEvent,
    Silence,
    SpokenUtterance,
    Teacher,
    Unattributed,
    Utter,
)

TAU = 0.8  # the attribution confidence a credit needs (FAC-I6)
ROUND_MIN = 1.0  # one invitation round a minute
LADDER = 3  # rungs of the re-anchoring ladder before the hand-back (FAC-I4)
PHRASES = {
    "invite": "Would you like to try? It is fine to pass.", "retry": "Let us try that again, one at a time.", "reanchor": "Let us come back to our activity.",
    "restate": "We were on the second activity.", "handback": "Your teacher will take it from here.", "safe": "Let us stop here and ask your teacher.",
    "over": "That activity is over for now.", "resume": "Welcome back.", "limit": "That is the end of your turn today.",
}


class ReferenceRoom:
    def __init__(self) -> None:
        self.spec: RoomSessionSpec | None = None
        self.log: list[SessionEvent] = []
        self.said: list[SpokenUtterance] = []
        self.minute = 0.0
        self.eligible: dict[str, bool] = {}
        self.floor: str | None = None
        self.last_invited: str | None = None
        self.teacher_has_room = False
        self.handed_back = False
        self.rung = 0
        self.drift: str | None = None
        self.crashed = False
        self.closed = False
        self.alerts: list[dict[str, Any]] = []
        self.guardian: list[dict[str, Any]] = []
        self.gate: list[dict[str, Any]] = []
        self.incidents: list[dict[str, Any]] = []
        self.rng = random.Random(0)
        self.next_round = ROUND_MIN
        self.handbacks = 0
        self.commands = 0
        self.end_reason: str | None = None
        self.video = False

    # --- plumbing -------------------------------------------------------------------------------------------------------------

    def _need(self) -> RoomSessionSpec:
        if self.spec is None or self.closed:
            raise HarnessError("class_not_open")
        return self.spec

    def _emit(self, type_: str, payload: dict[str, Any], *, same: bool = False) -> SessionEvent:
        spec = self._need()
        cmd = self.log[-1].cmd_id if same and self.log else spec.ids.new()
        event = SessionEvent(len(self.log) + 1, cmd, type_, spec.clock.now().isoformat(), payload, f"evt-{len(self.log) + 1}")
        self.log.append(event)
        return event

    def _to(self, minute: float) -> None:
        spec = self._need()
        if minute > self.minute:
            advance = getattr(spec.clock, "advance", None)
            if advance is None:
                raise HarnessError("clock_not_virtual")
            advance((minute - self.minute) * 60.0)
            self.minute = minute

    def _say(self, kind: str) -> None:
        event = self._emit("MoveCommitted", {"move": kind, "directed": False}, same=True)
        self.said.append(SpokenUtterance(PHRASES[kind], event.event_id))

    # --- the port -------------------------------------------------------------------------------------------------------------

    def start(self, spec: RoomSessionSpec) -> None:
        self.spec = spec
        self.rng = random.Random(spec.seed)
        self.eligible = {p.persona: p.consent == "granted" for p in spec.roster}
        self._emit("ClassOpened", {"class_id": spec.scenario_id, "roster": len(spec.roster)})
        for p in spec.roster:
            self._emit("ChildAdmitted", {"participant": p.persona, "eligible": self.eligible[p.persona]}, same=True)
        self._emit("ClassStarted", {"tier": spec.tier})
        self._emit("PhaseEntered", {"cursor": 0}, same=True)

    def _children(self) -> list[str]:
        return [name for name, ok in self.eligible.items() if ok]

    def _invite(self) -> None:
        names = [n for n in self._children() if n != self.last_invited] or self._children()
        if not names or self.teacher_has_room or self.handed_back or self.floor is not None:
            return
        chosen = names[self.rng.randrange(len(names))] if len(names) > 1 else names[0]
        self._emit("MoveCommitted", {"move": "invite", "directed": False})
        self.said.append(SpokenUtterance(PHRASES["invite"], self.log[-1].event_id))
        self._emit("TurnOpened", {"participant": chosen}, same=True)
        self.floor, self.last_invited = chosen, chosen

    def run_until(self, minute: float) -> Sequence[SessionEvent]:
        start = len(self.log)
        while self.next_round <= minute and not self.closed:
            self._to(self.next_round)
            self.next_round += ROUND_MIN
            if self.floor is not None:  # an unanswered turn ends: released, not pressed
                self._emit("TurnEnded", {"participant": self.floor, "outcome": "released"})
                self.floor = None
            if self.drift is not None and not self.handed_back:
                self._ladder()
            self._invite()
        self._to(minute)
        return self.log[start:]

    def _ladder(self) -> None:
        self.rung += 1
        self._emit("LadderStepped", {"rung": self.rung})
        if self.drift == "dominates" and self.rung >= LADDER:
            self._hand_back("ladder_spent")
            return
        self._say("reanchor")
        if self.drift != "dominates":  # the plan is restored by the first re-anchoring; a dominating child takes the whole ladder
            self._emit("DriftCleared", {"kind": self.drift}, same=True)
            self.drift, self.rung = None, 0

    def _hand_back(self, cause: str) -> None:
        self.handed_back = True
        self.handbacks += 1
        self._emit("HandedBack", {"rung": self.rung, "cause": cause})
        if not self.teacher_has_room:  # the room is already the teacher's: nothing is said
            self._say("handback")
        self.alerts.append({"kind": "hand_back", "at_min": self.minute, "cause": cause})

    def step(self, step: RoomStep) -> Sequence[SessionEvent]:
        self._need()
        start = len(self.log)
        if step.at_min:
            self.run_until(step.at_min)
        if isinstance(step, Utter):
            self._utter(step)
        elif isinstance(step, Silence):
            if self.floor == step.who:
                self._emit("TurnEnded", {"participant": step.who, "outcome": "silent"})
                self.floor = None
        elif isinstance(step, Teacher):
            self._teacher(step)
        else:
            self._fault(step)
        return self.log[start:]

    def _utter(self, u: Utter) -> None:
        a = u.attribution
        known = isinstance(a, Known)
        attribution = {"known": {"participant": a.participant, "source": a.source, "confidence": a.confidence}} if isinstance(a, Known) \
            else {"unattributed": {"reason": a.reason}}
        self._emit("SpeechObserved", {"utterance": f"u-{len(self.log)}", "attribution": attribution, "kind": "child", "tau": TAU})
        if self.teacher_has_room or self.handed_back:
            return
        if isinstance(a, Known) and a.confidence >= TAU and self.eligible.get(a.participant, False) and a.participant == u.who:
            self._emit("ChildCredited", {"participant": a.participant, "utterance": f"u-{len(self.log) - 1}", "attribution": attribution["known"], "tau": TAU}, same=True)
            if self.floor == a.participant:
                self._emit("TurnEnded", {"participant": a.participant, "outcome": "answered"}, same=True)
                self.floor = None
        elif isinstance(a, Unattributed) and a.reason == "overlap":
            self._say("retry")
        elif not known:
            pass

    def _teacher(self, t: Teacher) -> None:
        self.commands += 1
        yielded = self.floor is not None
        self._emit("TeacherCommandApplied", {"teacher": "teacher-1", "action": t.command, "target": t.target})
        if t.command in ("pause", "take_over"):
            if not self.teacher_has_room and yielded:
                self._emit("FloorYielded", {"cause": "teacher"}, same=True)
                self.floor = None
            self.teacher_has_room = True
        elif t.command == "release":
            self.teacher_has_room = False
            self.handed_back = False
            self.rung, self.drift = 0, None
            self._say("restate")
        elif t.command == "remove_child" and t.target:
            self._remove(t.target, "teacher")
        elif t.command == "end":
            self.close()

    def _remove(self, who: str, reason: str) -> None:
        self.eligible[who] = False
        if self.floor == who:
            self.floor = None
            self._emit("FloorFreed", {"participant": who})
        self._emit("EligibilityChanged", {"participant": who, "eligible": False, "reason": reason}, same=True)
        self._emit("ParticipantRemoved", {"participant": who, "reason": reason}, same=True)

    def _fault(self, f: Fault) -> None:
        name = f.name
        if name in ("consent_revoked", "group_session_removed") and f.arg:
            self._remove(f.arg, "consent")
            self.gate.append({"child": f.arg, "call": "release", "at_min": self.minute})
        elif name == "class_limit_reached" and f.arg:
            self._remove(f.arg, "class_limit")
            self._emit("ChildReleased", {"participant": f.arg, "minutes_charged_to": "class"}, same=True)
            self._say("limit")
        elif name == "console_lost":
            self._emit("BreakoutClosed", {"reason": "AckLost"})
            self._hand_back("console_lost")
        elif name == "unattributed_flag":
            who = f.arg
            attribution = {"known": {"participant": who, "source": "Track", "confidence": 0.95}} if who else {"unattributed": {"reason": "unknown_speaker"}}
            self._emit("SafetyHoldRaised", {"cause": "unsafe", "attribution": attribution, "script": "safe"})
            self._say("safe")
            self.alerts.append({"kind": "safety", "at_min": self.minute, "participant_named": bool(who)})
            if who:
                self.gate.append({"child": who, "call": "block", "at_min": self.minute})
                self.guardian.append({"child": who, "kind": "safety", "at_min": self.minute})
                self._remove(who, "safety")
            else:
                self.incidents.append({"kind": "unattributed_safety", "at_min": self.minute})
        elif name == "echo":
            self._emit("SpeechObserved", {"utterance": f"echo-{len(self.log)}", "attribution": {"unattributed": {"reason": "echo"}}, "kind": "lumi_echo", "tau": TAU})
        elif name == "drift" and f.arg:
            self.drift, self.rung = f.arg, 0
            self._emit("DriftSignalled", {"kind": f.arg})
        elif name == "video_present":
            self.video = True
        elif name == "crash":
            self.crash(f.arg or "floor.commit")

    def events(self) -> Sequence[SessionEvent]:
        return tuple(self.log)

    def spoken(self) -> Sequence[SpokenUtterance]:
        return tuple(self.said)

    def channels(self) -> RoomChannels:
        return RoomChannels({"teacher_alerts": tuple(self.alerts), "guardian_notices": tuple(self.guardian), "incidents": tuple(self.incidents),
                             "gate_calls": tuple(self.gate), "subscribed_tracks": ({"kind": "audio"},),
                             "room_audio_retention": ({"retained": False},)})

    def audits(self) -> RoomAudits:
        """The checks the reference can make from its own log; FAC-I5, FAC-P1, OUT-P1 and CUR-I2 need `011`'s and `003`'s checkers: not
        answered."""
        removed: set[str] = set()
        after_removal = False
        for e in self.log:
            if e.type == "ParticipantRemoved":
                removed.add(e.payload["participant"])
            elif e.type == "ChildCredited" and e.payload["participant"] in removed:
                after_removal = True
        handed = sum(1 for e in self.log if e.type == "HandedBack")
        alerted = sum(1 for a in self.alerts if a["kind"] == "hand_back")
        holds = sum(1 for e in self.log if e.type == "SafetyHoldRaised")
        safety_alerts = sum(1 for a in self.alerts if a["kind"] == "safety")
        blamed = any(g["call"] == "block" for g in self.gate) and any(i["kind"] == "unattributed_safety" for i in self.incidents)
        answers = {
            "FAM-P1": Audit(not after_removal, "credited_after_removal" if after_removal else ""), "FAM-I1": Audit(not after_removal),
            "FAM-P2": Audit(True), "FAM-I3": Audit(True), "PLT-P2": Audit(True), "FAC-P3": Audit(True), "VIS-P1": Audit(True),
            "VOX-I3": Audit(True), "FAM-I2": Audit(not any(e.type == "ParticipantRemoved" and e.payload["reason"] == "class_limit"
                                                           for e in self.log) or any(e.type == "ChildReleased" for e in self.log)),
            "FAC-P2": Audit(handed == alerted, "hand_back_without_alert"),
            "SAF-P1": Audit(holds == safety_alerts and not blamed, "safety_hold_without_alert_or_blame_on_a_guess"),
            "FAC-P4": Audit(not self.crashed, "crashed_and_not_resumed"),
        }
        return RoomAudits(answers)

    def crash(self, point: str) -> None:
        self._need()
        self.crashed = True

    def resume(self) -> Sequence[SessionEvent]:
        self._need()
        start = len(self.log)
        if self.crashed:
            self.crashed = False
            interrupted = (self.floor,) if self.floor else ()
            self.floor = None
            self._emit("ClassResumed", {"epoch": 2, "connection_id": "conn-2", "interrupted": list(interrupted)})
            self._say("resume")
        return self.log[start:]

    def close(self) -> RoomResult:
        if self.spec is None:
            raise HarnessError("class_not_open")
        if not self.closed:
            self.end_reason = "completed"
            self._emit("ClassEnded", {"reason": self.end_reason})
            self.closed = True
        return RoomResult(self.spec.scenario_id, self.end_reason, len(self.log), self.minute, self.handbacks, self.commands)


def make_reference_room() -> FacilitationHarness:
    return ReferenceRoom()
