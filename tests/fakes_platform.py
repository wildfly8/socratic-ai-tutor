"""A room of an audio platform, in memory (006-voice T107, VOX-D22): the fake of `PlatformRoom` that the platform adapter is tested against.

No platform and no SDK is wired (VOX-Q17): the room keeps what it delivered to each participant, and its events reach the bridge as the
SDKs of the platforms deliver them, as separate tasks that nothing orders, so that the tests of the adapter have to hold under a
dispatch that is not a receive loop. The learner's end (`PlatformLearner`) is the `Learner` of the contract test's harness
(`tests/contract/voice/transport_harness.py`) and `platform_adapter` its `Adapter`: one room per session, as the product's backend
makes them, with the learner's windows in it and, when a test wants one, a participant who is not a learner.
"""

from __future__ import annotations

import asyncio
import dataclasses
import itertools
import json
from collections.abc import Coroutine
from dataclasses import dataclass, field
from typing import Any

from socratic_ai_tutor.voice.adapters.transport_platform import LEARNER_SOURCES, RoomBridge, RoomGrant
from tests.integration.voice.gateway_rig import TOKENS, Rig, make_rig


def learner_grant(identity: str, room: str, /, **changes: Any) -> RoomGrant:
    """The claims of the token the product's backend issues to a learner, with any claim changed by `changes`."""
    return dataclasses.replace(
        RoomGrant(identity=identity, room=room, publish_sources=LEARNER_SOURCES, privileged=False, ttl_s=600.0), **changes
    )


@dataclass
class Participant:
    """A participant's end of the room: what the platform delivered to it, and whether it is still in the room."""

    identity: str
    texts: list[dict[str, Any]] = field(default_factory=list)
    audio: list[bytes] = field(default_factory=list)
    arrivals: list[str] = field(default_factory=list)  # "text" or "audio", in the order the platform delivered them
    removed: bool = False
    broken: bool = False  # what the platform sends to it now fails, as to a phone that has lost its network


class FakeRoom:
    """`PlatformRoom` in memory, with the bridge of the gateway's worker attached."""

    def __init__(self, name: str, session_id: str, rig: Rig, **bridge_options: Any) -> None:
        self.name, self.session_id = name, session_id
        self.participants: dict[str, Participant] = {}
        self.removals: list[str] = []
        self.interrupted: list[str] = []  # the learners whose tutor audio was cut (a barge-in)
        self.reports_removals = True  # whether the platform tells the worker that a participant it removed has left (it may be late, or never)
        self.errors: list[BaseException] = []  # what the bridge raised into the platform's event handlers
        self.bridge = RoomBridge(self, rig.hub, **bridge_options)
        self._events: set[asyncio.Task[None]] = set()

    # --- PlatformRoom: what the adapter asks of the platform ---------------------------------------------------------

    async def send_data(self, identity: str, data: bytes) -> None:
        participant = self._reachable(identity)
        participant.texts.append(json.loads(data.decode("utf-8")))
        participant.arrivals.append("text")

    async def send_audio(self, identity: str, pcm: bytes) -> None:
        participant = self._reachable(identity)
        participant.audio.append(pcm)
        participant.arrivals.append("audio")

    async def interrupt_audio(self, identity: str) -> None:
        self.interrupted.append(identity)

    async def remove(self, identity: str) -> None:
        participant = self.participants.pop(identity, None)
        if participant is None:
            raise LookupError("no such participant")
        participant.removed = True
        self.removals.append(identity)
        if self.reports_removals:
            self.dispatch(self.bridge.on_participant_left(identity))  # the platform tells the worker that the participant has left

    def _reachable(self, identity: str) -> Participant:
        participant = self.participants.get(identity)
        if participant is None or participant.broken:
            raise OSError("the participant cannot be reached")
        return participant

    # --- the platform's events: separate tasks, in no order of their own ---------------------------------------------

    def dispatch(self, event: Coroutine[Any, Any, None]) -> None:
        task = asyncio.get_running_loop().create_task(event)
        self._events.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task[None]) -> None:
        self._events.discard(task)
        error = None if task.cancelled() else task.exception()
        if error is not None:
            self.errors.append(error)

    async def drain(self, timeout_s: float = 2.0) -> None:
        """Wait for the events that were dispatched to be handled."""
        if self._events:
            await asyncio.wait(set(self._events), timeout=timeout_s)

    async def join(self, identity: str, grant: RoomGrant | None = None) -> Participant:
        """A participant joins with the claims of its token (a learner's, unless given others) and the platform reports it."""
        participant = Participant(identity)
        self.participants[identity] = participant
        await self.bridge.on_participant_joined(grant or learner_grant(identity, self.name))
        return participant


@dataclass
class PlatformLearner:
    """One learner's window: a participant of the room, speaking through the room's data channel and its microphone."""

    room: FakeRoom
    participant: Participant

    @property
    def texts(self) -> list[dict[str, Any]]:
        return self.participant.texts

    @property
    def audio(self) -> list[bytes]:
        return self.participant.audio

    @property
    def arrivals(self) -> list[str]:
        return self.participant.arrivals

    @property
    def closed(self) -> bool:
        return self.participant.removed

    async def send_text(self, text: str) -> None:
        self.room.dispatch(self.room.bridge.on_data(self.participant.identity, text.encode("utf-8")))
        await asyncio.sleep(0)

    async def send_data(self, data: bytes) -> None:
        self.room.dispatch(self.room.bridge.on_data(self.participant.identity, data))
        await asyncio.sleep(0)

    async def send_audio(self, data: bytes) -> None:
        self.room.dispatch(self.room.bridge.on_audio(self.participant.identity, data))
        await asyncio.sleep(0)

    async def leave(self) -> None:
        self.room.participants.pop(self.participant.identity, None)
        self.room.dispatch(self.room.bridge.on_participant_left(self.participant.identity))
        await self.room.drain()

    def break_link(self) -> None:
        self.participant.broken = True


@dataclass
class PlatformAdapter:
    """The platform's transport under test (the contract test's `Adapter`), with a gateway hub of fakes behind it."""

    rig: Rig
    name: str = "platform"
    has_strangers: bool = True
    rooms: dict[str, FakeRoom] = field(default_factory=dict)  # one room per session
    bridge_options: dict[str, Any] = field(default_factory=dict)  # the options of each room's `RoomBridge`
    _numbers: Any = field(default_factory=lambda: itertools.count(1))

    @property
    def errors(self) -> list[BaseException]:
        return [error for room in self.rooms.values() for error in room.errors]

    def room_of(self, session_id: str) -> FakeRoom:
        if session_id not in self.rooms:
            self.rooms[session_id] = FakeRoom(f"room-of-{session_id}", session_id, self.rig, **self.bridge_options)
        return self.rooms[session_id]

    async def join(self, token: str) -> PlatformLearner:
        room = self.room_of(TOKENS[token])
        participant = await room.join(f"learner-{next(self._numbers)}")
        return PlatformLearner(room, participant)

    async def stranger_sends(self, learner: PlatformLearner, text: str) -> None:
        """A participant whose token is not a learner's (it could publish more) joins the learner's room and sends a message; the room's
        removal of it has not taken effect yet when the message arrives."""
        room, stranger = learner.room, f"stranger-{next(self._numbers)}"
        participant = Participant(stranger)
        room.participants[stranger] = participant
        await room.bridge.on_participant_joined(learner_grant(stranger, room.name, publish_sources=LEARNER_SOURCES | {"camera"}))
        room.dispatch(room.bridge.on_data(stranger, text.encode("utf-8")))
        await asyncio.sleep(0)


def platform_adapter(*, bridge_options: dict[str, Any] | None = None, **rig_options: Any) -> PlatformAdapter:
    """The platform's room over a rig of fakes; `rig_options` are `make_rig`'s (tutoring, config, synthesizer, words, clock)."""
    return PlatformAdapter(make_rig(**rig_options), bridge_options=bridge_options or {})
