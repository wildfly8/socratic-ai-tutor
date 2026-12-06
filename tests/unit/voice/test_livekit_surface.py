"""The fake of the LiveKit SDK still stands for the SDK (006-voice T107b, VOX-D26).

`tests/fakes_livekit.py` mirrors the parts of `livekit.rtc` and `livekit.api` that the wrapper calls. When the optional group `voice-speech`
is installed this compares them: every name and every parameter the fake has is one of the installed SDK's, so that a rename or a removal in
a new release fails here and not in production. Skipped without the SDK. It does not start a server and does not connect anywhere.
"""

from __future__ import annotations

import dataclasses
import inspect
from collections.abc import Callable
from typing import Any

import pytest

from tests.fakes_livekit import FakeSdk

rtc = pytest.importorskip("livekit.rtc")
api = pytest.importorskip("livekit.api")

SDK = FakeSdk()


def parameters(thing: Any) -> set[str]:
    target = thing.__init__ if inspect.isclass(thing) else thing
    return {name for name in inspect.signature(target).parameters if name not in {"self", "args", "kwargs"}}


def fields_of(thing: Any) -> set[str]:
    if hasattr(thing, "DESCRIPTOR"):  # a protocol-buffer message: its fields are its constructor's names
        return {f.name for f in thing.DESCRIPTOR.fields}
    if dataclasses.is_dataclass(thing):
        return {f.name for f in dataclasses.fields(thing)}
    return parameters(thing)


@pytest.mark.parametrize("name", ["Room", "RoomOptions", "AudioSource", "AudioFrame", "AudioStream", "LocalAudioTrack", "TrackPublishOptions", "TrackSource", "ParticipantTrackPermission"])
def test_the_fakes_rtc_name_exists_in_the_sdk(name: str) -> None:
    assert hasattr(rtc, name) and hasattr(SDK.rtc, name)


@pytest.mark.parametrize("name", ["AccessToken", "VideoGrants", "LiveKitAPI", "CreateRoomRequest", "DeleteRoomRequest", "RoomParticipantIdentity"])
def test_the_fakes_api_name_exists_in_the_sdk(name: str) -> None:
    assert hasattr(api, name) and hasattr(SDK.api, name)


@pytest.mark.parametrize(
    ("fake", "real"),
    [
        (SDK.rtc.AudioSource, "AudioSource"),
        (SDK.rtc.AudioStream, "AudioStream"),
        (SDK.rtc.RoomOptions, "RoomOptions"),
        (SDK.rtc.TrackPublishOptions, "TrackPublishOptions"),
        (SDK.rtc.ParticipantTrackPermission, "ParticipantTrackPermission"),
    ],
    ids=lambda x: x if isinstance(x, str) else "",
)
def test_a_constructor_the_wrapper_calls_takes_what_the_fake_takes(fake: Any, real: str) -> None:
    missing = fields_of(fake) - fields_of(getattr(rtc, real))
    assert not missing, f"{real}: the fake has {sorted(missing)}, which the SDK does not"


@pytest.mark.parametrize(
    ("fake", "real"),
    [(SDK.api.VideoGrants, "VideoGrants"), (SDK.api.LiveKitAPI, "LiveKitAPI"), (SDK.api.CreateRoomRequest, "CreateRoomRequest"),
     (SDK.api.DeleteRoomRequest, "DeleteRoomRequest"), (SDK.api.RoomParticipantIdentity, "RoomParticipantIdentity")],
    ids=lambda x: x if isinstance(x, str) else "",
)
def test_an_api_constructor_the_wrapper_calls_takes_what_the_fake_takes(fake: Any, real: str) -> None:
    missing = fields_of(fake) - fields_of(getattr(api, real)) - {"sdk"}
    assert not missing, f"{real}: the fake has {sorted(missing)}, which the SDK does not"


def test_the_methods_the_wrapper_calls_exist_with_the_parameters_it_passes() -> None:
    calls: list[tuple[Callable[..., Any], set[str]]] = [
        (rtc.LocalParticipant.publish_data, {"payload", "reliable", "destination_identities", "topic"}),
        (rtc.LocalParticipant.publish_track, {"track", "options"}),
        (rtc.LocalParticipant.unpublish_track, {"track_sid"}),
        (rtc.LocalParticipant.set_track_subscription_permissions, {"allow_all_participants", "participant_permissions"}),
        (rtc.Room.connect, {"url", "token", "options"}),
        (rtc.Room.disconnect, set()),
        (rtc.Room.on, {"event"}),
        (rtc.AudioSource.capture_frame, {"frame"}),
        (rtc.AudioSource.clear_queue, set()),
        (rtc.AudioSource.aclose, set()),
        (rtc.AudioStream.aclose, set()),
        (rtc.LocalAudioTrack.create_audio_track, {"name", "source"}),
        (api.LiveKitAPI.aclose, set()),
        (api.AccessToken.with_identity, {"identity"}),
        (api.AccessToken.with_ttl, {"ttl"}),
        (api.AccessToken.with_grants, {"grants"}),
        (api.AccessToken.with_metadata, {"metadata"}),
        (api.AccessToken.to_jwt, set()),
    ]
    for method, names in calls:
        assert names <= parameters(method), f"{method.__qualname__}: {sorted(names - parameters(method))} is not a parameter"


def test_the_services_the_wrapper_uses_are_on_the_api_client() -> None:
    client_class = api.LiveKitAPI
    assert "room" in {name for name in dir(client_class)} or "room" in inspect.getsource(client_class.__init__)
    for method in ("create_room", "remove_participant", "delete_room"):
        assert callable(getattr(api.room_service.RoomService, method))


def test_the_track_source_microphone_is_the_value_the_wrapper_reads() -> None:
    from socratic_ai_tutor.voice.adapters.transport_livekit import _SOURCE_NAMES

    assert int(rtc.TrackSource.SOURCE_MICROPHONE) == 2 and _SOURCE_NAMES[int(rtc.TrackSource.SOURCE_MICROPHONE)] == "microphone"
    assert _SOURCE_NAMES[int(rtc.TrackSource.SOURCE_CAMERA)] == "camera"


def test_the_events_the_wrapper_listens_to_are_the_sdks() -> None:
    from socratic_ai_tutor.voice.adapters.transport_livekit import EVENTS

    source = inspect.getsource(rtc.room)
    for event in EVENTS:
        assert f'"{event}"' in source, event
