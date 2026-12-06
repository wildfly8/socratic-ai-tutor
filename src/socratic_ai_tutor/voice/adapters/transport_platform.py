"""The audio platform's room as a `ClientTransport` (006-voice T107, VOX-D22, FR-VOX-1).

A platform adapter (WebRTC through the audio platform the owner chooses, VOX-Q17) is the second transport behind the port. This module
is the part of it that does not depend on the platform: the rules an adapter keeps so that VOX-I1 to VOX-I3 hold for the learner's
connection (assumption A4 of invariants.md), written against `PlatformRoom`, the port that a wrapper around the platform's SDK
implements. The SDK is not a dependency of the project: until the owner chooses, the room is the fake of `tests/fakes_platform.py`, and
the contract test that every transport passes (`tests/contract/voice/test_client_transport.py`) runs through it.

One room is made for one session by the product's backend, which issues the learner's token only after the learner's gate says yes.
The room holds the tutor (the gateway's own participant, never reported to the bridge) and the learner's windows, and nobody else:

- **Who comes in.** `RoomBridge.on_participant_joined` reads the claims the platform reports for a participant (`RoomGrant`: the
  platform signs them with the product's key, so the participant did not choose them) and admits it as a learner only if the claims are
  exactly a learner's: the token is for this room, it lets the participant publish the microphone and nothing else, it gives no power
  over the room, and it lives for minutes. Anyone else is refused and removed, and whatever such a participant sends before its removal
  has taken effect is dropped and counted, never delivered.
- **What the hub sees.** A learner's data messages are the client's text frames (UTF-8, the same protocol as the WebSocket's) and its
  audio is the binary frames (16 kHz mono PCM16 in whole 10 ms frames, which the wrapper makes of what the platform delivers; the hub
  takes any whole number of them). Each admitted participant has a connection of its own and drives that one only. The first message is
  `hello`, whose token must be for the room's session (`bound_session_id`), and every rule after that is the hub's.
- **In order.** The platform dispatches its events as it likes (an SDK calls its handlers as separate tasks); the bridge hands the hub
  one message of a learner at a time, in the order they were dispatched, as a WebSocket's receive loop does, so that a message sent
  while the connection is still opening waits for the epoch and is not lost to a race.
- **What goes back.** Text to the learner's data channel and audio to the tutor's published track, which only that learner may
  subscribe to. When the hub closes a connection (a fence, an error) the learner's participant is removed from the room.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from ..application.gateway import GatewayHub, TabletConnection
from ..application.protocol import MAX_FRAME_CHARS

LEARNER_SOURCES = frozenset({"microphone"})  # what a learner's token lets it publish: its own voice
MAX_GRANT_TTL_S = 900.0  # "short-lived" (VOX-D22): the longest life of a learner's token admitted; the owner's to change (VOX-Q17)
MAX_DATA_BYTES = 4 * MAX_FRAME_CHARS  # the longest data message: the protocol's longest text frame at four bytes a character


@dataclass(frozen=True)
class RoomGrant:
    """What the platform says a participant's token allows, as it reports it when the participant joins."""

    identity: str  # the participant's identity, which the backend put in the token: the platform vouches for it on every message
    room: str  # the room the token is for
    publish_sources: frozenset[str]  # the kinds of track the participant may publish
    privileged: bool  # whether the token gives power over the room (administer it, record it, hide from the others)
    ttl_s: float  # how long the token lived when it was issued


class PlatformRoom(Protocol):
    """One room of the audio platform as the gateway's worker sees it: what the adapter asks of the platform. A wrapper around the
    platform's SDK implements it, and calls the bridge's `on_*` methods with the platform's events (the gateway's own participant is
    not reported)."""

    name: str
    session_id: str  # the session the product's backend made the room for

    async def send_data(self, identity: str, data: bytes) -> None:
        """A reliable, ordered data message to one participant."""

    async def send_audio(self, identity: str, pcm: bytes) -> None:
        """Frames of the tutor's voice (16 kHz mono PCM16) for one participant: on the platform, the tutor's published track, which
        only that participant may subscribe to."""

    async def interrupt_audio(self, identity: str) -> None:
        """Cut the tutor's voice for one participant now: audio that was handed to the platform and is not yet played is dropped (a
        barge-in)."""

    async def remove(self, identity: str) -> None:
        """Remove one participant from the room. It is called after the last message for that participant was handed to the platform,
        and the wrapper sees that the message is delivered first: a learner who is never told that it was fenced reconnects and
        fences the other window."""


class _RoomTransport:
    """One learner's participant as the hub's `ClientTransport`."""

    def __init__(self, room: PlatformRoom, identity: str, on_closed: Callable[[str], None]) -> None:
        self._room, self._identity = room, identity
        self._on_closed = on_closed
        self._detached = False

    def detach(self) -> None:
        """The participant is gone or replaced: nothing more is sent to it, and it is not removed (its identity may be a newer one's)."""
        self._detached = True

    async def send_text(self, text: str) -> None:
        if not self._detached:
            await self._room.send_data(self._identity, text.encode("utf-8"))

    async def send_bytes(self, data: bytes) -> None:
        if not self._detached:
            await self._room.send_audio(self._identity, data)

    async def interrupt_audio(self) -> None:
        """What the learner has not yet heard of the tutor's voice is dropped (the room's queue). The hub does not call this yet: the port
        `ClientTransport` has no barge-in method (T107b leaves that addition to `application`); an adapter that knows of a barge-in
        may."""
        if not self._detached:
            await self._room.interrupt_audio(self._identity)

    async def close(self) -> None:
        if self._detached:
            return
        self._detached = True
        self._on_closed(self._identity)
        await self._room.remove(self._identity)


@dataclass
class _Learner:
    connection: TabletConnection
    transport: _RoomTransport
    inbound: asyncio.Lock = field(default_factory=asyncio.Lock)  # one message at a time, in the order dispatched


class RoomBridge:
    """The learners of one room, between the platform's events and the gateway hub."""

    def __init__(self, room: PlatformRoom, hub: GatewayHub, *, max_grant_ttl_s: float = MAX_GRANT_TTL_S) -> None:
        self._room, self._hub, self._max_ttl_s = room, hub, max_grant_ttl_s
        self._learners: dict[str, _Learner] = {}
        # counts only
        self.refused = 0  # participants turned away at the door
        self.foreign_messages = 0  # messages from a participant that is not an admitted learner, dropped

    # --- who comes in and who goes ------------------------------------------------------------------------------------

    async def on_participant_joined(self, grant: RoomGrant) -> None:
        previous = self._take(grant.identity)  # the same participant again: the platform replaced its connection, and the old one is over
        admitted = self._is_a_learner(grant)
        if admitted:
            transport = _RoomTransport(self._room, grant.identity, self._released)
            connection = self._hub.connect(transport, bound_session_id=self._room.session_id)
            self._learners[grant.identity] = _Learner(connection, transport)
        if previous is not None:
            await previous.connection.on_close()
        if not admitted:
            await self._refuse(grant.identity)

    async def on_participant_left(self, identity: str) -> None:
        gone = self._take(identity)
        if gone is not None:
            await gone.connection.on_close()

    async def on_room_closed(self) -> None:
        for identity in list(self._learners):
            await self.on_participant_left(identity)

    def _is_a_learner(self, grant: RoomGrant) -> bool:
        return (
            grant.room == self._room.name
            and grant.publish_sources <= LEARNER_SOURCES
            and not grant.privileged
            and 0 < grant.ttl_s <= self._max_ttl_s
        )

    async def _refuse(self, identity: str) -> None:
        self.refused += 1
        with contextlib.suppress(Exception):
            await self._room.remove(identity)

    def _take(self, identity: str) -> _Learner | None:
        """Forget a learner at once (nothing is awaited, so that no other event sees it half gone), and cut its transport off."""
        learner = self._learners.pop(identity, None)
        if learner is not None:
            learner.transport.detach()
        return learner

    def _released(self, identity: str) -> None:
        self._learners.pop(identity, None)  # the hub closed the connection: the learner's place is free

    def admitted(self, identity: str) -> bool:
        """Whether this participant is an admitted learner (a wrapper reads a participant's audio only if it is)."""
        return identity in self._learners

    def drop_foreign(self) -> None:
        """A message that the platform delivered and that no admitted learner sent (from the server's API, or on a channel that is not the
        client's): dropped and counted, never delivered."""
        self.foreign_messages += 1

    # --- from the learner's participant -------------------------------------------------------------------------------

    async def on_data(self, identity: str, data: bytes) -> None:
        """A data message from a participant: the client's text frame."""
        learner = self._learners.get(identity)
        if learner is None:
            self.foreign_messages += 1
            return
        try:
            text = data.decode("utf-8") if len(data) <= MAX_DATA_BYTES else None
        except UnicodeDecodeError:
            text = None
        async with learner.inbound:
            if text is None:
                await learner.connection.on_malformed()
            else:
                await learner.connection.on_text(text)

    async def on_audio(self, identity: str, pcm: bytes) -> None:
        """Frames of a participant's microphone."""
        learner = self._learners.get(identity)
        if learner is None:
            self.foreign_messages += 1
            return
        async with learner.inbound:
            await learner.connection.on_binary(pcm)
