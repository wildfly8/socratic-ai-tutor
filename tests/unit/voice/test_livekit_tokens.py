"""The learner's token for the audio platform: after the gate, audio only, short-lived, one room a session (006-voice VOX-D22, VOX-D26, T107b, T112)."""

from __future__ import annotations

import sys
from datetime import timedelta
from typing import Any

import pytest

from socratic_ai_tutor.family.contracts import EndpointMismatch
from socratic_ai_tutor.voice.adapters.livekit_tokens import (
    DEFAULT_TOKEN_TTL_S,
    EMPTY_ROOM_TIMEOUT_S,
    MAX_ROOM_PARTICIPANTS,
    LiveKitConfig,
    LiveKitTokenIssuer,
    grant_metadata,
    livekit_token_issuer,
    parse_grant_metadata,
    room_name_for,
)
from socratic_ai_tutor.voice.adapters.model_pin import EngineNotInstalled
from socratic_ai_tutor.voice.adapters.speech_processors import LIVEKIT_ENTRY, guard_for
from socratic_ai_tutor.voice.adapters.transport_platform import MAX_GRANT_TTL_S
from socratic_ai_tutor.voice.application.ports import GateUnavailable, ProcessorNotPermitted, SpeechUnavailable
from tests.fakes_livekit import CONFIG, FakeSdk, FakeServer, permit_source
from tests.fakes_speech import sync


def issuer(sdk: FakeSdk | None = None, *, consent: bool = True, **options: Any) -> tuple[LiveKitTokenIssuer, FakeSdk, Any]:
    sdk = sdk or FakeSdk()
    permits = permit_source(consent=consent)
    guard = guard_for(LIVEKIT_ENTRY, endpoints=LIVEKIT_ENTRY.endpoints, region=LIVEKIT_ENTRY.region)
    return LiveKitTokenIssuer(CONFIG, permits, guard=guard, api=sdk.api, new_identity=lambda: "learner-fixed", **options), sdk, permits


@sync
async def test_a_learner_is_given_a_token_for_the_room_of_its_session_and_nothing_wider() -> None:
    tokens, _, _ = issuer()
    given = await tokens.issue_learner_token("s1")
    claims = FakeServer.claims(given.token)
    video = claims["video"]
    assert (given.room, given.identity, given.url) == ("session-s1", "learner-fixed", "wss://livekit.test") and claims["sub"] == "learner-fixed"
    assert video["room"] == "session-s1" and video["roomJoin"] is True
    assert video["canPublishSources"] == ["microphone"] and video["canPublish"] and video["canSubscribe"] and video["canPublishData"]
    for power in ("canUpdateOwnMetadata", "hidden", "recorder", "agent", "roomAdmin", "roomCreate", "roomList", "roomRecord", "ingressAdmin"):
        assert video[power] is False, power
    assert claims["ttl"] == DEFAULT_TOKEN_TTL_S and claims["iss"] == "synthetic-key"
    assert "synthetic-secret" not in given.token


@sync
async def test_the_token_carries_its_life_role_room_and_session_as_signed_metadata() -> None:
    tokens, _, _ = issuer(ttl_s=120.0)
    given = await tokens.issue_learner_token("s1")
    claims = parse_grant_metadata(FakeServer.claims(given.token)["metadata"])
    assert claims is not None and (claims.role, claims.room, claims.session_id, claims.ttl_s) == ("learner", "session-s1", "s1", 120.0)
    assert given.ttl_s == 120.0


@sync
async def test_the_room_is_made_without_egress_or_agents_and_with_a_cap() -> None:
    tokens, sdk, _ = issuer()
    await tokens.issue_learner_token("s1")
    created = sdk.server("session-s1").created
    assert created.name == "session-s1" and created.egress is None and created.agents is None
    assert created.max_participants == MAX_ROOM_PARTICIPANTS and created.empty_timeout == EMPTY_ROOM_TIMEOUT_S


@sync
async def test_the_gates_permit_is_asked_before_any_room_or_token_is_made() -> None:
    tokens, sdk, permits = issuer(consent=False)
    with pytest.raises(ProcessorNotPermitted):
        await tokens.issue_learner_token("s1")
    assert permits.blocks == 1 and sdk.servers == {}


@sync
async def test_a_gate_that_cannot_be_read_makes_no_room_and_no_token() -> None:
    from contextlib import asynccontextmanager

    class Unreadable:
        @asynccontextmanager
        async def permit(self) -> Any:
            raise GateUnavailable("the gate cannot be read")
            yield

    sdk = FakeSdk()
    tokens = LiveKitTokenIssuer(CONFIG, Unreadable(), guard=guard_for(LIVEKIT_ENTRY, endpoints=LIVEKIT_ENTRY.endpoints, region=LIVEKIT_ENTRY.region), api=sdk.api)
    with pytest.raises(GateUnavailable):
        await tokens.issue_learner_token("s1")
    assert sdk.servers == {}


@sync
async def test_a_server_that_cannot_make_the_room_is_unavailable_and_retryable_and_no_token_is_given() -> None:
    sdk = FakeSdk()
    sdk.fail_create = True
    tokens, _, _ = issuer(sdk)
    with pytest.raises(SpeechUnavailable) as raised:
        await tokens.issue_learner_token("s1")
    assert raised.value.retryable is True


def test_the_gateway_token_can_join_publish_and_subscribe_and_administers_nothing() -> None:
    tokens, _, _ = issuer()
    claims = FakeServer.claims(tokens.gateway_token("s1", "gateway-s1"))
    video = claims["video"]
    assert claims["sub"] == "gateway-s1" and video["room"] == "session-s1" and video["roomJoin"] is True
    assert video["roomAdmin"] is False and video["roomRecord"] is False and video["recorder"] is False and video["hidden"] is False
    assert parse_grant_metadata(claims["metadata"]).role == "gateway"  # type: ignore[union-attr]


@pytest.mark.parametrize("ttl", [0, -1, MAX_GRANT_TTL_S + 1, float("nan"), float("inf")])
def test_a_token_is_short_lived(ttl: float) -> None:
    with pytest.raises(ValueError, match="short-lived"):
        issuer(ttl_s=ttl)
    issuer(ttl_s=MAX_GRANT_TTL_S)


def test_the_default_life_is_within_the_bridges_limit() -> None:
    assert 0 < DEFAULT_TOKEN_TTL_S <= MAX_GRANT_TTL_S


def test_the_issuer_for_an_entry_refuses_another_endpoint_or_region() -> None:
    with pytest.raises(EndpointMismatch):
        livekit_token_issuer(CONFIG, permit_source(), endpoints=("wss://elsewhere.example",), api=FakeSdk().api)
    with pytest.raises(EndpointMismatch):
        livekit_token_issuer(CONFIG, permit_source(), region="us", api=FakeSdk().api)
    assert livekit_token_issuer(CONFIG, permit_source(), api=FakeSdk().api).entry is LIVEKIT_ENTRY


def test_the_secrets_are_in_no_repr_or_message() -> None:
    assert "synthetic-secret" not in repr(CONFIG) and "synthetic-key" not in repr(CONFIG)
    with pytest.raises(ValueError) as raised:
        LiveKitConfig("ftp://x", "synthetic-key", "synthetic-secret")
    assert "synthetic" not in str(raised.value)
    with pytest.raises(ValueError):
        LiveKitConfig("wss://x", "", "s")
    with pytest.raises(ValueError):
        LiveKitConfig("wss://x", "k", "")


@sync
async def test_the_learners_token_is_not_in_the_repr_of_what_it_returns() -> None:
    tokens, _, _ = issuer()
    given = await tokens.issue_learner_token("s1")
    assert given.token not in repr(given)


def test_the_servers_http_address_follows_its_websocket_one() -> None:
    assert LiveKitConfig("wss://h:7880", "k", "s").http_url == "https://h:7880"
    assert LiveKitConfig("ws://h:7880", "k", "s").http_url == "http://h:7880"


@pytest.mark.parametrize("session", ["", "a/b", "x" * 129, None, 5])
def test_a_session_id_that_cannot_name_a_room_is_refused(session: object) -> None:
    with pytest.raises(ValueError):
        room_name_for(session)  # type: ignore[arg-type]


def test_the_grant_metadata_round_trips_and_nothing_else_is_accepted() -> None:
    text = grant_metadata(role="learner", room="session-s1", session_id="s1", ttl_s=60.0)
    parsed = parse_grant_metadata(text)
    assert parsed is not None and parsed.ttl_s == 60.0
    bad = [None, "", "{", "[]", "{}", text.replace('"v":1', '"v":2'), text.replace("}", ',"extra":1}'), text.replace("60.0", "0"),
           text.replace("60.0", "-5"), text.replace("60.0", "true"), text.replace("60.0", '"60"'), text.replace('"learner"', "5"), "x" * 2000, 7]
    assert all(parse_grant_metadata(item) is None for item in bad)


def test_the_sdk_missing_is_a_typed_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "livekit", None)
    tokens = LiveKitTokenIssuer(CONFIG, permit_source(), guard=guard_for(LIVEKIT_ENTRY, endpoints=LIVEKIT_ENTRY.endpoints, region=LIVEKIT_ENTRY.region))
    with pytest.raises(EngineNotInstalled, match="voice-speech"):
        tokens.gateway_token("s1", "gw")


def test_timedelta_is_what_the_sdk_takes_for_the_life() -> None:
    claims = FakeServer.claims(issuer(ttl_s=90.0)[0].gateway_token("s1", "gw"))
    assert timedelta(seconds=claims["ttl"]) == timedelta(seconds=90)
