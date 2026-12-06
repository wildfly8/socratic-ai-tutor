"""The learner's token for the audio platform, issued by the product's backend after the learner's gate says yes (006-voice VOX-D22,
VOX-D26, VOX-D20, T107b, T112; `docs/voice-stack-decision.md`).

The platform is the self-hosted LiveKit server. A learner's browser joins the session's room with a token that this module signs with
the deployment's API key and secret, and it is the only way in: the room is not public, and the token is built to be exactly a learner's
and nothing more (assumption A4 of invariants.md; `transport_platform.RoomBridge` refuses every claim that is not):

- **After the gate.** `issue_learner_token` asks the learner's gate for a permit (`PermitSource`, VOX-D20), for the purpose `lesson` and
  through a `ProcessorGuard` built for the platform's registry entry, and signs only inside that block. A refusal is
  `ProcessorNotPermitted`, a gate that cannot be read is `GateUnavailable`: no room is made and no token exists.
- **Audio only.** The grants are to join one room, publish the microphone (`can_publish_sources=["microphone"]`: no camera, no screen),
  publish data (the typed messages and the protocol's text frames), and subscribe (the tutor's voice). Nothing else: no administration,
  no recording (`room_record`), no hidden or recorder participant, no agent, no ingress, no change of the participant's own metadata.
  The platform's recording, egress and observability are off: the room is created without an egress configuration and without agent
  dispatch, and no token here carries an observability grant.
- **Short-lived.** The token lives `ttl_s` seconds (default `DEFAULT_TOKEN_TTL_S`, at most `MAX_GRANT_TTL_S` of the bridge, which
  refuses a longer one). The same life is signed into the token's metadata, because the platform tells the other participants a
  participant's permissions and not the token's expiry, and the bridge reads it from there (`parse_grant_metadata`); a token whose
  metadata is missing or malformed is refused.
- **One room per session**, `session-<session id>`, made by the backend with a cap on its participants (the gateway and the learner's
  windows) and an empty-room timeout, so that it cannot be made implicitly by the first to arrive with different defaults.

The API key and secret are configuration (`LiveKitConfig`, never printed: not in a `repr`, an error or a log line). The SDK
(`livekit.api`) is imported only here and in `transport_livekit`, and only when no module is injected, so that the tests run without it.
"""

from __future__ import annotations

import json
import math
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from socratic_ai_tutor.family.contracts import ProcessorEntry, ProcessorGuard

from ..application.ports import PermitSource, SpeechUnavailable
from .model_pin import EngineNotInstalled
from .speech_processors import LIVEKIT_ENTRY, authorize, guard_for
from .transport_platform import LEARNER_SOURCES, MAX_GRANT_TTL_S

DEFAULT_TOKEN_TTL_S = 600.0
GRANT_VERSION = 1
LEARNER_ROLE = "learner"
GATEWAY_ROLE = "gateway"
ROOM_PREFIX = "session-"
MAX_ROOM_PARTICIPANTS = 3  # the gateway and the learner's window; a second window joins before the first is fenced out
EMPTY_ROOM_TIMEOUT_S = 120  # a room that nobody joined is closed by the server


def room_name_for(session_id: str) -> str:
    if not isinstance(session_id, str) or not session_id or "/" in session_id or len(session_id) > 128:
        raise ValueError("a session id is a non-empty text without '/'")
    return ROOM_PREFIX + session_id


@dataclass(frozen=True)
class LiveKitConfig:
    """The deployment's own LiveKit server. The key and the secret are the only secrets here and are never shown."""

    url: str  # ws:// or wss:// (a self-hosted server behind TLS: wss://)
    api_key: str = field(repr=False)
    api_secret: str = field(repr=False)

    def __post_init__(self) -> None:
        if not (isinstance(self.url, str) and self.url.startswith(("wss://", "ws://", "https://", "http://"))):
            raise ValueError("the server's address is a ws, wss, http or https URL")
        if not (isinstance(self.api_key, str) and self.api_key and isinstance(self.api_secret, str) and self.api_secret):
            raise ValueError("the API key and secret are given")

    @property
    def http_url(self) -> str:
        """The server API's address (the same host, over http)."""
        host = self.url.split("://", 1)[1]
        return ("https://" if self.url.startswith(("wss://", "https://")) else "http://") + host


@dataclass(frozen=True)
class LearnerToken:
    """What the learner's browser is given: the server, the room, its identity and the signed token (never in a `repr`)."""

    url: str
    room: str
    identity: str
    token: str = field(repr=False)
    ttl_s: float


def grant_metadata(*, role: str, room: str, session_id: str, ttl_s: float) -> str:
    """The claims that the token carries as the participant's metadata: the platform repeats them to the room, and the signature is the
    product's."""
    claims = {"v": GRANT_VERSION, "role": role, "room": room, "session": session_id, "ttl_s": ttl_s}
    return json.dumps(claims, separators=(",", ":"), sort_keys=True)


@dataclass(frozen=True)
class GrantClaims:
    role: str
    room: str
    session_id: str
    ttl_s: float


def parse_grant_metadata(metadata: object) -> GrantClaims | None:
    """The claims of a participant's metadata, or None when they are not exactly what `grant_metadata` writes (a refusal at the door)."""
    if not isinstance(metadata, str) or not metadata or len(metadata) > 1024:
        return None
    try:
        claims = json.loads(metadata)
    except ValueError:
        return None
    if not isinstance(claims, dict) or set(claims) != {"v", "role", "room", "session", "ttl_s"} or claims["v"] != GRANT_VERSION:
        return None
    role, room, session, ttl = claims["role"], claims["room"], claims["session"], claims["ttl_s"]
    if not (isinstance(role, str) and isinstance(room, str) and isinstance(session, str)):
        return None
    if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not math.isfinite(ttl) or ttl <= 0:
        return None
    return GrantClaims(role, room, session, float(ttl))


def import_livekit_api() -> Any:
    try:
        from livekit import api
    except ImportError as missing:
        raise EngineNotInstalled("livekit-api is not installed (the optional group voice-speech)") from missing
    return api


class LiveKitTokenIssuer:
    """The backend's side of the platform: rooms and tokens, behind the learner's gate."""

    def __init__(
        self,
        config: LiveKitConfig,
        permits: PermitSource,
        *,
        guard: ProcessorGuard,
        api: Any = None,
        ttl_s: float = DEFAULT_TOKEN_TTL_S,
        new_identity: Callable[[], str] = lambda: "learner-" + secrets.token_hex(8),
    ) -> None:
        if not (0 < ttl_s <= MAX_GRANT_TTL_S and math.isfinite(ttl_s)):
            raise ValueError("a learner's token is short-lived: a positive life of at most MAX_GRANT_TTL_S seconds")
        self._config, self._permits, self._guard = config, permits, guard
        self._api, self._ttl_s, self._new_identity = api, ttl_s, new_identity
        self.entry: ProcessorEntry = guard.entry

    def _sdk(self) -> Any:
        if self._api is None:
            self._api = import_livekit_api()
        return self._api

    async def issue_learner_token(self, session_id: str) -> LearnerToken:
        """The room of the session (made if it is not there) and a token for one learner's window, if the learner's gate says yes."""
        room = room_name_for(session_id)
        sdk = self._sdk()
        async with self._permits.permit() as permit:  # GateUnavailable when the gate cannot be read: nothing below runs
            authorize(self._guard, permit)  # ProcessorNotPermitted when the consent in force does not permit the platform
            await self.ensure_room(session_id)
            identity = self._new_identity()
            token = self._sign(sdk, identity, room, session_id)
        return LearnerToken(self._config.url, room, identity, token, self._ttl_s)

    def gateway_token(self, session_id: str, identity: str) -> str:
        """The token of the gateway's own participant: it joins this room, publishes the tutor's voice and data, subscribes, and
        administers nothing (a participant is removed through the server API with the deployment's key, not with a token's power)."""
        room = room_name_for(session_id)
        sdk = self._sdk()
        grants = sdk.VideoGrants(
            room_join=True,
            room=room,
            can_publish=True,
            can_subscribe=True,
            can_publish_data=True,
            can_publish_sources=["microphone"],
            **_NO_POWERS,
        )
        return str(
            sdk.AccessToken(self._config.api_key, self._config.api_secret)
            .with_identity(identity)
            .with_ttl(timedelta(seconds=self._ttl_s))
            .with_grants(grants)
            .with_metadata(grant_metadata(role=GATEWAY_ROLE, room=room, session_id=session_id, ttl_s=self._ttl_s))
            .to_jwt()
        )

    def _sign(self, sdk: Any, identity: str, room: str, session_id: str) -> str:
        grants = sdk.VideoGrants(
            room_join=True,
            room=room,
            can_publish=True,
            can_subscribe=True,
            can_publish_data=True,
            can_publish_sources=sorted(LEARNER_SOURCES),  # the microphone, and no camera and no screen
            **_NO_POWERS,
        )
        return str(
            sdk.AccessToken(self._config.api_key, self._config.api_secret)
            .with_identity(identity)
            .with_ttl(timedelta(seconds=self._ttl_s))
            .with_grants(grants)
            .with_metadata(grant_metadata(role=LEARNER_ROLE, room=room, session_id=session_id, ttl_s=self._ttl_s))
            .to_jwt()
        )

    async def ensure_room(self, session_id: str) -> None:
        """Make the session's room if it is not there: no egress, no agent dispatch, a cap on its participants."""
        room = room_name_for(session_id)
        sdk = self._sdk()
        client = sdk.LiveKitAPI(self._config.http_url, self._config.api_key, self._config.api_secret)
        try:
            # no egress (the platform's recording is off), no agent dispatch (no agent runtime, no inference), a cap on its participants
            request = sdk.CreateRoomRequest(name=room, empty_timeout=EMPTY_ROOM_TIMEOUT_S, max_participants=MAX_ROOM_PARTICIPANTS)
            await client.room.create_room(request)
        except Exception as failure:
            raise SpeechUnavailable("the audio platform could not make the room", retryable=True) from failure
        finally:
            await client.aclose()


_NO_POWERS: dict[str, Any] = {
    "can_update_own_metadata": False,
    "hidden": False,
    "recorder": False,
    "agent": False,
    "room_admin": False,
    "room_create": False,
    "room_list": False,
    "room_record": False,
    "ingress_admin": False,
}
"""Every power over the room that a grant can carry, written out as off, so that a default of the SDK that changes does not widen a
token."""


def livekit_token_issuer(
    config: LiveKitConfig,
    permits: PermitSource,
    *,
    entry: ProcessorEntry = LIVEKIT_ENTRY,
    endpoints: tuple[str, ...] | None = None,
    region: str | None = None,
    **options: Any,
) -> LiveKitTokenIssuer:
    """The issuer for one registry entry (`EndpointMismatch` when it is configured for another endpoint or region, FAM-P2 S5)."""
    guard = guard_for(
        entry,
        endpoints=entry.endpoints if endpoints is None else endpoints,
        region=entry.region if region is None else region,
    )
    return LiveKitTokenIssuer(config, permits, guard=guard, **options)
