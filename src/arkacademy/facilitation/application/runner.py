"""`RoomRunner`: the room turn graph, framework-free (specs/011-facilitation contracts/ports.md "The room turn graph"; FAC-D22, FAC-D15).

One runner per room: observe, record, decide, realize, guard, commit, speak, await. The runner holds no domain truth: every decision
rehydrates the class from the store (`ClassCommitter.commit` builds the command from the state it read, at that version, the `basis`),
every id derives from its cause (`ids`), the checkpoint (`RoomTurnState`) holds a node and an attempt counter and is written BEFORE a
model is called (a crash loses at most one attempt, counted), and a speech takes only a `RoomSpeakable` made from the event read back
from the store. After `k_r` failed attempts the pre-approved text is committed; a timer, a teacher's command and a resume enter the
same loop. A runner whose epoch was replaced by `ResumeClass` finds `stale_epoch`, marks itself `fenced` and writes and says nothing.

`crash_at` names a point (`<node>.before`, `<node>.after_store`) at which the runner raises `Crash`, for the crash matrix.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from arkacademy.facilitation.domain import (
    ClassSession,
    CommitMove,
    CreditChild,
    EndLumiSpeech,
    FloorKind,
    Known,
    Move,
    MoveCommitted,
    ObserveSpeech,
    RaiseSafetyHold,
    ResumeClass,
    RoomMode,
    Tick,
    Unattributed,
    VerdictRef,
    YieldFloor,
    envelope,
    preapproved_move,
    room_context,
    text_hash,
)
from arkacademy.facilitation.domain.values import ClassStatus, SpeakerKind, SpeechOutcome, YieldCause
from arkacademy.shared.childdata import RedactedText
from arkacademy.shared.result import Rejection

from . import checkpoint as cp
from . import ids
from .committer import ClassCommitter, Committed
from .ports import (
    CheckpointStore,
    ClassStore,
    Clock,
    MoveIntent,
    OutputGuard,
    RealizationFailure,
    Realizer,
    RoomInput,
    RoomSpeech,
)
from .speakable import NotSpeakable, RoomSpeakable

REDECIDE = frozenset({"stale_basis", "floor_not_free", "room_not_live", "move_not_allowed", "safe_response_pending", "digest_mismatch",
                      "conflict"})
REALIZE_TIMEOUT_S = 1.5


class Crash(Exception):
    """The worker dies here (a test's crash point)."""


@dataclass(frozen=True)
class RoomObservation:
    """`006`'s speech observation of a room (at least once, the same `utterance_id` on every redelivery): the words only for a `Known`
    child."""

    room: str
    utterance_id: str
    attribution: Known | Unattributed
    kind: SpeakerKind
    duration_ms: int
    text: str | None
    at: object = None


class RoomRunner:
    def __init__(self, class_id: str, room: str, store: ClassStore, committer: ClassCommitter, speech: RoomSpeech, clock: Clock,
                 checkpoints: CheckpointStore, *, realizer: Realizer | None = None, guard: OutputGuard | None = None,
                 room_input: RoomInput | None = None, connection_id: str = "conn-1", crash_at: str | None = None,
                 revoked: frozenset[str] = frozenset(), hook: Callable[[str], None] | None = None) -> None:
        self.class_id, self.room = class_id, room
        self._store, self._committer, self._speech, self._clock, self._cps = store, committer, speech, clock, checkpoints
        self._realizer, self._guard, self._input = realizer, guard, room_input
        self.connection_id, self.crash_at, self._revoked, self._hook = connection_id, crash_at, revoked, hook
        state = store.load(class_id)
        self.epoch = state.epoch if state is not None else 1
        self.fenced = False
        self._said: set[str] = set()  # the moves this worker has handed to the gateway (a restarted worker says a committed one again)

    # -- the graph's edges ----------------------------------------------------------------------------------------------------------

    def _at(self, point: str) -> None:
        if self._hook is not None:
            self._hook(point)  # a test's interference at this point (a teacher's command between two nodes)
        if self.crash_at == point:
            raise Crash(point)

    def _save(self, node: str, cause: str | None = None, attempts: int = 0, in_flight: bool = False) -> None:
        self._cps.write(self.class_id, self.room, cp.RoomTurnState(self.room, node, self.epoch, self.connection_id, cause, attempts,
                                                                    in_flight).to_json())

    def _apply(self, command: object) -> Committed | Rejection | None:
        if self.fenced:
            return None
        outcome = self._committer.apply(self.class_id, command)  # type: ignore[arg-type]
        if isinstance(outcome, Rejection) and outcome.code == "stale_epoch":
            self.fenced = True  # a zombie: it writes and says nothing more
            return None
        return outcome

    def heartbeat(self) -> None:
        if not self.fenced:
            self._speech.heartbeat(self.connection_id, self.epoch)

    # -- observe and record -----------------------------------------------------------------------------------------------------

    def observe(self, obs: RoomObservation) -> None:
        """`observe` then `record`: the deterministic floor first, then `ObserveSpeech` (the attribution, once), then the credit when the
        floor and the attribution allow, and a safety hold for a flag. Redelivery commits the same ids and is adopted."""
        self._save(cp.OBSERVE)
        verdict = self._input.check_input(obs.text, obs.attribution.participant if isinstance(obs.attribution, Known) else None) \
            if self._input is not None else None
        child_words = RedactedText(obs.text) if obs.text and isinstance(obs.attribution, Known) and obs.kind is SpeakerKind.CHILD else None
        self._at("record.before")
        out = self._apply(ObserveSpeech(ids.observation_id(self.class_id, obs.utterance_id), self.epoch, self._clock.now(), self.room,
                                        obs.utterance_id, obs.attribution, obs.kind, obs.duration_ms, child_words,
                                        bool(verdict and verdict.off_topic), bool(verdict and verdict.declined)))
        self._at("record.after_store")
        if verdict is not None and verdict.flagged:
            self._apply(RaiseSafetyHold(ids.flag_id(self.class_id, obs.utterance_id), self.epoch, self._clock.now(), self.room,
                                        verdict.category or "category-general", obs.utterance_id, obs.attribution))
        elif (isinstance(out, Committed) and not (verdict and verdict.declined) and isinstance(obs.attribution, Known)
              and obs.kind is SpeakerKind.CHILD):
            heard = out.state.heard.get(obs.utterance_id)
            if heard is not None and isinstance(heard.attribution, Known):
                self._apply(CreditChild(ids.credit_id(self.class_id, obs.utterance_id), self.epoch, self._clock.now(), self.room,
                                        heard.attribution.participant, obs.utterance_id))
        self._save(cp.AWAIT)

    # -- timers, the end of a speech, a resume ----------------------------------------------------------------------------------------

    def on_timer(self, timer: str, room: str | None) -> Committed | Rejection | None:
        """A timer fired (delivered at least once, possibly late): `Tick`, applied once by its id (C1)."""
        out = self._apply(Tick(ids.timer_id(self.class_id, timer), self.epoch, self._clock.now(), room))
        self._save(cp.AWAIT)
        return out

    def on_speech_ended(self, move: str, outcome: SpeechOutcome = SpeechOutcome.COMPLETED) -> None:
        self._apply(EndLumiSpeech(ids.speech_end_id(self.class_id, move), self.epoch, self._clock.now(), self.room, move, outcome))
        self._save(cp.AWAIT)

    def resume(self, connection_id: str) -> Committed | Rejection | None:
        """The runner restarts (or a zombie is replaced): `ResumeClass(epoch + 1)` fences every older runner; the checkpoint is a cache
        and is dropped (FAC-P4 S-P4.2)."""
        state = self._store.load(self.class_id)
        assert state is not None
        self.connection_id, self.fenced = connection_id, False
        out = self._committer.apply(self.class_id, ResumeClass(ids.resume_id(self.class_id, connection_id), state.epoch + 1,
                                                                self._clock.now(), connection_id))
        if isinstance(out, Committed):
            self.epoch = out.state.epoch
        elif isinstance(out, Rejection) and out.code == "stale_epoch":  # a resume of this connection was applied: adopt its epoch
            after = self._store.load(self.class_id)
            assert after is not None
            self.epoch = after.epoch
        self._cps.delete(self.class_id, self.room)
        self._save(cp.AWAIT)
        return out

    # -- decide, realize, guard, commit, speak ----------------------------------------------------------------------------------------

    def step(self) -> bool:
        """One pass of the graph for this room: speak what is committed and not yet said, else decide and commit the policy's move.
        True when something was committed or spoken."""
        for _ in range(6):
            if self.fenced:
                return False
            state = self._store.load(self.class_id)
            if state is None or state.status in (ClassStatus.ENDED, ClassStatus.OPEN) or self.room not in state.rooms:
                return False
            room = state.rooms[self.room]
            if room.floor.kind is FloorKind.LUMI and room.floor.ref is not None:
                return self._speak(room.floor.ref)
            allowed = envelope(state, self.room)
            if not allowed:
                return False
            result = self._decide_and_commit(state)
            if result == "done":
                return True
            if result == "stop":
                return False
        return False

    def _decide_and_commit(self, state: ClassSession) -> str:
        choice = envelope(state, self.room)[0]
        cause = f"{self.room}-v{state.version}"
        prior = self._cps.read(self.class_id, self.room)
        saved = cp.RoomTurnState.from_json(prior) if prior is not None else None
        attempts = saved.attempts if saved is not None and saved.cause == cause else 0
        self._save(cp.DECIDE, cause, attempts)
        self._at("decide.after_store")
        params = state.plan.params
        move: Move | None = None
        if choice.kind in state.plan.realizable and self._realizer is not None:
            intent = MoveIntent(self.room, choice.kind, choice.move_ref, choice.addressee)
            while attempts < params.realize_attempts and move is None:
                attempts += 1
                self._save(cp.REALIZE, cause, attempts, in_flight=True)  # counted before the model is called (S-P2.5)
                self._at("realize.after_store")
                view = room_context(state, self.room, choice.kind, choice.refs)
                draft = self._realizer.realize(intent, view, timeout_s=REALIZE_TIMEOUT_S)
                if isinstance(draft, RealizationFailure):
                    continue
                self._save(cp.GUARD, cause, attempts)
                verdict = self._guard.check_output(draft.text, self.room, choice.addressee) if self._guard is not None else None
                if verdict is None or not verdict.allowed:
                    continue  # a block, a timeout or a refusal counts an attempt
                digest = room_context(state, self.room, choice.kind, choice.refs).digest()
                move = Move(ids.move_id(self.class_id, cause), choice.kind, None, choice.addressee, choice.refs, draft.text,
                            VerdictRef(verdict.verdict_id or "allow", text_hash(draft.text) or "", verdict.policy_version or "policy",
                                       "Allow"), digest)
        if move is None:  # the pre-approved text: the last attempt, which `decide` accepts (FAC-P2 (c))
            move = preapproved_move(state, self.room, choice, ids.move_id(self.class_id, cause))
            if move is None:
                return "stop"
        self._save(cp.COMMIT, cause, attempts)
        self._at("commit.before")
        outcome = self._apply(CommitMove(ids.move_id(self.class_id, cause), self.epoch, self._clock.now(), self.room, move, state.version,
                                         self._revoked))
        self._at("commit.after_store")
        if outcome is None:
            return "stop"
        if isinstance(outcome, Rejection):
            return "again" if outcome.code in REDECIDE else "stop"
        self._save(cp.SPEAK, cause, attempts)
        return "done" if self._speak(move.id) else "stop"

    def _speak(self, move_id: str) -> bool:
        """`speak`: re-read the committed event by its move id and say it only if the floor is still Lumi's (otherwise it was yielded)."""
        if move_id in self._said:
            return False
        self._at("speak.before")
        state = self._store.load(self.class_id)
        if state is None or self.fenced:
            return False
        room = state.rooms.get(self.room)
        if room is None or room.floor.ref != move_id or room.floor.kind is not FloorKind.LUMI:
            return False
        stored = next((s for s in reversed(self._store.stored(self.class_id))
                       if isinstance(s.event, MoveCommitted) and s.event.move.id == move_id), None)
        if stored is None or room.mode is RoomMode.PAUSED:
            return False
        try:
            speakable = RoomSpeakable.from_committed(stored, self._revoked)
        except NotSpeakable:
            self._apply(YieldFloor(ids.command_id(self.class_id, "yield", move_id), self.epoch, self._clock.now(), self.room,
                                   YieldCause.SAFETY))
            return False
        spoken = self._speech.speak(speakable)
        self._at("speak.after")
        self._said.add(move_id)
        if not spoken.accepted:  # the gateway's own hash check refused: nothing was said, the floor goes back
            self._apply(YieldFloor(ids.command_id(self.class_id, "yield", move_id), self.epoch, self._clock.now(), self.room,
                                   YieldCause.SAFETY))
            return False
        self._save(cp.AWAIT)
        return True
