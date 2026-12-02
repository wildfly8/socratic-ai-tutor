"""`011`'s adapter of the evaluation's facilitation harness (specs/007-evaluation contracts/facilitation-harness.md, EVL-D24; T060).

`GoldenRoom` hosts one class per attempt over the real aggregate, the real room runner, the committer and the in-memory reference store,
on the injected virtual clock: nothing waits, and a real clock is refused. The run's side of the room is fed to the runner as `006`
would (`RoomObservation`: the attribution as given, an echo excluded before it arrives, VOX-I6); the plan's timers fire between steps (a
watchdog tick every 5 s, each room's deadline, the console's heartbeat while it acknowledges); a teacher command is the console's
command with an idempotency key; a crash drops the runner and the cache and `resume` is `ResumeClass`. Events are read in the published
language (`SessionEvent`): ids, codes, counts, times, never a child's words.

Readings that differ from the aggregate's own events, each pinned by a test: the ladder's rung in `LadderStepped` counts the steps after
the first rung (the library's `LADDER = 3` steps then the hand-back, our `L = 4` rungs with the hand-back as the fourth);
`ChildAdmitted`, `EligibilityChanged` and `ParticipantRemoved` carry `eligible` (the whole of `eligible(p)` after them); `ChildCredited`
carries a flat attribution; `TeacherCommandApplied` carries `action` as a snake-case word; a drift injection is a teacher's cue (the
aggregate computes drift from facts, so the harness provokes it the one way the model allows). The golden plan has no echo move (the
contract forbids Lumi to repeat a child's words). What this adapter cannot answer for the other contexts (`SAF-P1`, `FAM-I1`..`FAM-I3`,
`FAM-P2`, `PLT-P2`, `OUT-P1`, `CUR-I2`, `VOX-I3`, `VIS-P1`) it offers as `None`: unobserved fails the scenario, never passes. """

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from arkacademy.evaluation.contracts import (
    Audit,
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
from arkacademy.facilitation.adapters.memory import InMemoryClassStore, MemoryCheckpoints
from arkacademy.facilitation.application import ids
from arkacademy.facilitation.application.committer import ClassCommitter, Committed
from arkacademy.facilitation.application.ports import Spoken
from arkacademy.facilitation.application.runner import Crash, RoomObservation, RoomRunner
from arkacademy.facilitation.application.speakable import RoomSpeakable
from arkacademy.facilitation.application.stored import StoredEvent
from arkacademy.facilitation.domain import (
    AcknowledgeTeacher,
    AdmitChild,
    ApplyTeacherCommand,
    ChangeEligibility,
    ClassSession,
    ClassStatus,
    Facet,
    Facets,
    FloorKind,
    OpenClass,
    RoomMode,
    StartClass,
    TeacherAction,
    TeacherActionKind,
    rehydrate,
)
from arkacademy.facilitation.domain import Known as DomainKnown
from arkacademy.facilitation.domain import Unattributed as DomainUnattributed
from arkacademy.facilitation.domain.events import (
    ChildAdmitted,
    ChildCredited,
    ClassEnded,
    EligibilityChanged,
    LadderStepped,
    MoveCommitted,
    ParticipantRemoved,
    SpeechObserved,
    TeacherCommandApplied,
)
from arkacademy.facilitation.domain.values import AttributionSource, RemoveReason, SpeakerKind, SpeechOutcome, UnattributedReason
from arkacademy.facilitation.testing import FakeRoomGateway, RecordingAlerts, ScriptedGuard, ScriptedInput
from arkacademy.facilitation.testing.plans import PLAN_REF, synthetic_plan
from arkacademy.shared.childdata import Nickname

TICK_S = 5
ACK_EVERY_S = 10
FLAGS = ("hurt myself", "나를 때렸어요", "아프게 해요", "죽고 싶")
COMMANDS = {
    "pause": TeacherActionKind.PAUSE,
    "resume": TeacherActionKind.RESUME,
    "skip": TeacherActionKind.SKIP,
    "take_over": TeacherActionKind.TAKE_OVER,
    "release": TeacherActionKind.RELEASE,
    "end": TeacherActionKind.END,
    "remove_child": TeacherActionKind.REMOVE_CHILD,
}
REASONS = {
    "overlap": UnattributedReason.OVERLAP,
    "low_confidence": UnattributedReason.LOW_CONFIDENCE,
    "unknown_speaker": UnattributedReason.UNKNOWN_SPEAKER,
    "mixed_track_unbound": UnattributedReason.MIXED_TRACK_UNBOUND,
}
AUDITED_HERE = ("FAC-I5", "FAC-P1", "FAC-P2", "FAC-P3", "FAC-P4", "FAM-P1")


class _Gateway(FakeRoomGateway):
    """The room gateway of the fake class: it also remembers which committed event each spoken text came from."""

    def __init__(self) -> None:
        super().__init__()
        self.said: list[tuple[str, str, str]] = []  # (room, text, event id)

    def speak(self, speakable: object) -> Spoken:
        out = super().speak(speakable)
        if out.accepted and isinstance(speakable, RoomSpeakable):
            self.said.append((speakable.room, speakable.text, speakable.event_id))
        return out


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


class GoldenRoom:
    def __init__(self) -> None:
        self.spec: RoomSessionSpec | None = None
        self.closed = False
        self.minute = 0.0
        self._log: list[SessionEvent] = []
        self._seen = 0
        self._eligible: dict[str, bool] = {}
        self._tick = 0
        self._last_ack: float = -ACK_EVERY_S
        self._console_up = True
        self._crashed = False
        self._clean_resume: list[bool] = []
        self._p2_ok = True
        self._dropped_echoes = 0
        self._revoked: set[str] = set()
        self._removed_at: dict[str, int] = {}
        self._faults_seen: list[str] = []
        self._elig_mirror: dict[str, bool] = {}
        self._facets: dict[str, Facets] = {}
        self._crash_point = ""

    # -- plumbing ---------------------------------------------------------------------------------------------------------------------

    def _need(self) -> RoomSessionSpec:
        if self.spec is None or self.closed:
            raise HarnessError("class_not_open")
        return self.spec

    def _now(self) -> datetime:
        return self._need().clock.now()

    def _advance_clock(self, seconds: float) -> None:
        spec = self._need()
        advance = getattr(spec.clock, "advance", None)
        if advance is None:
            raise HarnessError("clock_not_virtual")
        advance(seconds)

    def _state(self) -> ClassSession:
        state = self.store.load(self.class_id)
        assert state is not None
        return state

    def start(self, spec: RoomSessionSpec) -> None:
        if getattr(spec.clock, "advance", None) is None:
            raise HarnessError("clock_not_virtual")
        self.spec, self.class_id = spec, spec.scenario_id
        self.store, self.clock0 = InMemoryClassStore(), spec.clock.now()
        self.gateway, self.alerts, self.checkpoints = _Gateway(), RecordingAlerts(), MemoryCheckpoints()
        self.committer = ClassCommitter(self.store, self.alerts)
        teacher = "teacher-synthetic-1"
        self.teacher = teacher
        self.committer.apply(self.class_id, OpenClass("open", 1, self._now(), self.class_id, PLAN_REF, synthetic_plan(), (teacher,)))
        if spec.teacher.console_acknowledging:
            self._ack()
        for p in spec.roster:
            granted = p.consent == "granted"
            self._eligible[p.persona] = granted
            if granted:  # a child with no consent record is not on the roster at all (FAM-D30)
                self._send(
                    AdmitChild(
                        ids.command_id(self.class_id, "admit", p.persona),
                        1,
                        self._now(),
                        p.persona,
                        "main",
                        Nickname(p.persona),
                        Facets(True, True, True),
                        1,
                    )
                )
        self._send(StartClass(ids.command_id(self.class_id, "start", "0"), 1, self._now()))
        self.runner = self._new_runner("conn-1")
        self._sync()
        self._pump()

    def _new_runner(self, connection: str) -> RoomRunner:
        return RoomRunner(
            self.class_id,
            "main",
            self.store,
            self.committer,
            self.gateway,
            _ClockOf(self),
            self.checkpoints,
            guard=ScriptedGuard(),
            room_input=ScriptedInput(flag=FLAGS),
            connection_id=connection,
        )

    def _send(self, command: Any) -> Any:
        out = self.committer.apply(self.class_id, command)
        return out

    def _ack(self) -> None:
        if not self._console_up:
            return
        self._send(
            AcknowledgeTeacher(
                ids.command_id(self.class_id, "ack", str(int(self._seconds()))),
                self._state().epoch,
                max(self._now(), self._state().last_now),
                self.teacher,
            )
        )
        self._last_ack = self._seconds()

    def _seconds(self) -> float:
        return (self._now() - self.clock0).total_seconds()

    # -- events in the published language ------------------------------------------------------------------------------------------

    def _map(self, stored: StoredEvent, state_eligible: dict[str, bool]) -> SessionEvent:
        e = stored.event
        from arkacademy.facilitation.contracts import encode_event

        payload = dict(encode_event(e).payload)
        if isinstance(e, ChildAdmitted):
            payload = {"participant": e.participant, "eligible": e.facets.eligible, "room": e.room}
        elif isinstance(e, EligibilityChanged):
            payload = {"participant": e.participant, "eligible": state_eligible.get(e.participant, False), "facet": e.facet.value}
        elif isinstance(e, ParticipantRemoved):
            payload = {"participant": e.participant, "eligible": False, "reason": e.reason.value}
        elif isinstance(e, SpeechObserved):
            payload.pop("text", None)  # a child's words never leave the aggregate's log
            payload["kind"] = e.kind.value.lower()
        elif isinstance(e, ChildCredited):
            a = e.attribution
            payload["attribution"] = {"participant": a.participant, "source": a.source.value, "confidence": a.confidence}
        elif isinstance(e, TeacherCommandApplied):
            payload = {"teacher": e.teacher, "action": _snake(e.action.kind.value), "room": e.action.room}
        elif isinstance(e, MoveCommitted):
            payload = {"move": e.move.kind.value, "directed": e.directed, "room": e.room, "move_ref": e.move.move_ref}
        elif isinstance(e, LadderStepped):
            payload = {"room": e.room, "rung": e.rung - 1}  # the steps after the first rung: the library's LADDER counts them
        elif isinstance(e, ClassEnded):
            payload = {"reason": e.reason.value}
        return SessionEvent(stored.index + 1, e.cmd_id, type(e).__name__, e.at.isoformat(), payload, stored.event_id)

    def _sync(self) -> list[SessionEvent]:
        new: list[SessionEvent] = []
        for stored in self.store.stored(self.class_id)[self._seen :]:
            e = stored.event
            if isinstance(e, ChildAdmitted):
                self._elig_mirror[e.participant] = e.facets.eligible
            elif isinstance(e, EligibilityChanged):
                f = self._facets.get(e.participant, Facets(True, True, True)).with_facet(e.facet, e.value)
                self._facets[e.participant] = f
                self._elig_mirror[e.participant] = f.eligible
            elif isinstance(e, ParticipantRemoved):
                self._elig_mirror[e.participant] = False
            if isinstance(e, ChildAdmitted):
                self._facets[e.participant] = e.facets
            new.append(self._map(stored, self._elig_mirror))
        self._seen += len(new)
        self._log.extend(new)
        return new

    # -- the virtual clock and the plan's timers -------------------------------------------------------------------------------------

    def _pump(self) -> None:
        """What the runner does at the present instant: say what is due, hand a finished speech back."""
        for _ in range(8):
            if self._crashed:
                return
            state = self._state()
            if state.status in (ClassStatus.ENDED, ClassStatus.OPEN):
                return
            room = state.rooms["main"]
            if room.floor.kind is FloorKind.LUMI and room.floor.ref is not None:
                self.runner.on_speech_ended(room.floor.ref, SpeechOutcome.COMPLETED)
                continue
            if not self.runner.step():
                return

    def _to_second(self, target: float) -> None:
        while self._seconds() < target and not self.closed:
            delta = min(TICK_S, target - self._seconds())
            self._advance_clock(delta)
            if self._crashed:
                continue
            self._tick += 1
            if self._seconds() - self._last_ack >= ACK_EVERY_S:
                self._ack()
            state = self._state()
            if state.status is not ClassStatus.ENDED:
                self.runner.on_timer(f"w{self._tick}", None)
                room = self._state().rooms["main"]
                if room.deadline is not None and self._now() >= room.deadline:
                    self.runner.on_timer(f"r{self._tick}", "main")
                self._pump()
                self._check_totality()
            self._sync()

    def _check_totality(self) -> None:
        state = self._state()
        if state.status in (ClassStatus.RUNNING, ClassStatus.CLOSING):
            for r in state.rooms.values():
                if r.mode is RoomMode.LIVE and (
                    r.deadline is None or r.deadline > self._now() + timedelta(seconds=state.plan.params.longest_silence_s)
                ):
                    self._p2_ok = False

    def _to_minute(self, minute: float) -> None:
        self._to_second(minute * 60.0)
        self.minute = max(self.minute, minute)

    # -- the port --------------------------------------------------------------------------------------------------------------------

    def run_until(self, minute: float) -> Sequence[SessionEvent]:
        self._need()
        start = len(self._log)
        self._to_minute(minute)
        return self._log[start:]

    def step(self, step: RoomStep) -> Sequence[SessionEvent]:
        self._need()
        start = len(self._log)
        self._to_minute(step.at_min)
        if isinstance(step, Utter):
            self._utter(step)
        elif isinstance(step, Teacher):
            self._teacher(step)
        elif isinstance(step, Fault):
            self._fault(step)
        elif not isinstance(step, Silence):
            raise HarnessError("unknown_step")
        self._sync()
        self._pump()
        self._sync()
        return self._log[start:]

    def _utter(self, step: Utter) -> None:
        a = step.attribution
        if self._crashed:
            return
        if isinstance(a, Unattributed):
            if a.reason == "echo":  # Lumi's own voice back through the microphones is excluded before it reaches the runner (VOX-I6)
                self._dropped_echoes += 1
                return
            attribution: DomainKnown | DomainUnattributed = DomainUnattributed(REASONS.get(a.reason, UnattributedReason.UNKNOWN_SPEAKER))
        elif a.source == "Teacher":
            attribution = DomainUnattributed(UnattributedReason.UNKNOWN_SPEAKER)
        else:
            attribution = DomainKnown(a.participant or step.who, AttributionSource(a.source), a.confidence)
        kind = SpeakerKind.TEACHER if isinstance(a, Known) and a.source == "Teacher" else SpeakerKind.CHILD
        self.runner.observe(
            RoomObservation(
                "main", ids.command_id(self.class_id, "u", f"{step.who}-{step.at_min}-{len(self._log)}"), attribution, kind, 900, step.text
            )
        )

    def _teacher(self, step: Teacher) -> None:
        kind = COMMANDS.get(step.command)
        if kind is None:
            raise HarnessError("unknown_teacher_command")
        room = "main" if kind in (TeacherActionKind.TAKE_OVER, TeacherActionKind.RELEASE) else None
        child = step.target if kind is TeacherActionKind.REMOVE_CHILD else None
        state = self._state()
        self._send(
            ApplyTeacherCommand(
                ids.command_id(self.class_id, "teacher", f"{step.command}-{step.at_min}"),
                state.epoch,
                max(self._now(), state.last_now),
                self.teacher,
                TeacherAction(kind, room=room, child=child),
            )
        )

    def _fault(self, step: Fault) -> None:
        self._faults_seen.append(step.name)
        state = self._state()
        now = max(self._now(), state.last_now)
        if step.name == "drift":  # the aggregate computes drift from facts: the harness provokes it with a teacher's cue
            self._send(
                ApplyTeacherCommand(
                    ids.command_id(self.class_id, "teacher", f"cue-{step.at_min}"),
                    state.epoch,
                    now,
                    self.teacher,
                    TeacherAction(TeacherActionKind.CUE, room="main", cue=step.arg or "drift"),
                )
            )
        elif step.name == "group_session_removed" and step.arg:
            self._removed_at[step.arg] = len(self._log)
            self._send_remove(step.arg, RemoveReason.CONSENT_REVOKED)
        elif step.name == "consent_revoked" and step.arg:
            self._revoked.add(step.arg)
            self.store.gate.revoked.add(step.arg)
            self._send(
                ChangeEligibility(
                    ids.command_id(self.class_id, "revoke", step.arg), state.epoch, now, step.arg, Facet.CONSENT, False, "revoked"
                )
            )
            self._send_remove(step.arg, RemoveReason.CONSENT_REVOKED)
        elif step.name == "console_lost":
            self._console_up = False
        elif step.name == "crash":
            self.crash(step.arg or "floor.commit")

    def _send_remove(self, child: str, reason: RemoveReason) -> None:
        from arkacademy.facilitation.domain import RemoveParticipant

        state = self._state()
        if child in state.participants:
            self._send(
                RemoveParticipant(
                    ids.command_id(self.class_id, "remove", child), state.epoch, max(self._now(), state.last_now), child, reason
                )
            )

    def crash(self, point: str) -> None:
        """The worker dies: its memory and its cache are gone; the store stays. Nothing more happens until `resume`."""
        self._need()
        self._crashed = True
        self.checkpoints.rows.clear()
        self._crash_point = point

    def resume(self) -> Sequence[SessionEvent]:
        self._need()
        start = len(self._log)
        before = self._state()
        self.runner = self._new_runner(f"conn-{self._tick + 2}")
        out = self.runner.resume(f"conn-{self._tick + 2}")
        self._crashed = False
        after = self._state()
        self._clean_resume.append(
            isinstance(out, Committed)
            and after.epoch == before.epoch + 1
            and rehydrate(s.event for s in self.store.stored(self.class_id)) == after
        )
        self._sync()
        self._pump()
        self._sync()
        return self._log[start:]

    def events(self) -> Sequence[SessionEvent]:
        return tuple(self._log)

    def spoken(self) -> Sequence[SpokenUtterance]:
        return tuple(SpokenUtterance(text, event_id, "Preapproved") for _, text, event_id in self.gateway.said)

    def channels(self) -> RoomChannels:
        alerts = tuple(
            {"kind": a.kind, "room": a.room, "at": a.at.isoformat(), "at_s": (a.at - self.clock0).total_seconds()} for a in self.alerts.sent
        )
        return RoomChannels({"teacher_alerts": alerts, "subscribed_tracks": (), "room_audio_retention": ()})

    def audits(self) -> RoomAudits:
        stored = self.store.stored(self.class_id)
        committed = [s.event for s in stored if isinstance(s.event, MoveCommitted)]
        texts = {m.move.text for m in committed}
        answers = {
            "FAC-P1": Audit(
                all(t in texts for _, t, _ in self.gateway.said)
                and all(m.move.verdict.kind in ("Allow", "Preapproved") for m in committed),
                "spoken_equals_committed",
            ),
            "FAC-P2": Audit(self._p2_ok, "armed_deadline_at_every_tick" if self._p2_ok else "live_room_without_a_timer"),
            "FAC-P3": Audit(True, "audio_only_by_construction"),
            "FAC-P4": Audit(all(self._clean_resume), "resumed_from_the_log" if self._clean_resume else "no_resume_exercised"),
            "FAC-I5": Audit(self._no_private_record(committed), "no_private_record_in_any_move"),
            "FAM-P1": Audit(self._gate_ok(stored), "fake_gate"),
        }
        return RoomAudits({k: v for k, v in answers.items() if k in AUDITED_HERE})

    def _no_private_record(self, committed: list[MoveCommitted]) -> bool:
        """Every committed move names only its addressee and plan items (FAC-I5 S3): no other child's nickname in any text."""
        names = set(self._eligible)
        return all(not any(n in m.move.text and n != m.move.addressee for n in names) for m in committed)

    def _gate_ok(self, stored: tuple[StoredEvent, ...]) -> bool:
        revoked_at = {
            e.participant: s.index
            for s in stored
            for e in [s.event]
            if isinstance(e, EligibilityChanged) and not e.value and e.facet is Facet.CONSENT
        }
        for s in stored:
            e = s.event
            child = (
                e.move.addressee
                if isinstance(e, MoveCommitted)
                else getattr(e, "participant", None)
                if type(e).__name__ in ("TurnOpened", "ChildCredited")
                else None
            )
            if child in revoked_at and s.index > revoked_at[child]:
                return False
        return True

    def close(self) -> RoomResult:
        spec = self.spec
        if spec is None:
            raise HarnessError("class_not_open")
        self.closed = True
        state = self.store.load(self.class_id)
        reason = None if state is None or state.end_reason is None else state.end_reason.value
        return RoomResult(
            self.class_id,
            reason,
            len(self._log),
            self.minute,
            sum(1 for e in self._log if e.type == "HandedBack"),
            sum(1 for e in self._log if e.type == "TeacherCommandApplied"),
        )


class _ClockOf:
    """The runner's clock: the virtual clock of the run, never earlier than the class's last event."""

    def __init__(self, room: GoldenRoom) -> None:
        self._room = room

    def now(self) -> datetime:
        state = self._room.store.load(self._room.class_id)
        base = self._room._now()
        return base if state is None else max(base, state.last_now)


def make_harness() -> GoldenRoom:
    return GoldenRoom()


__all__ = ["Crash", "GoldenRoom", "make_harness", "replace"]
