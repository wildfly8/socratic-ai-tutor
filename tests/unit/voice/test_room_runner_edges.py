"""The room's ports and the runner's edges: audio-only subscriptions (FAC-P3), total handling of frames and events, configuration, and the
messages to the facilitation runner (006-voice T055, T058, T059)."""

from __future__ import annotations

import pytest

from arkacademy.voice.adapters.room_fake import FakeConference, RecordingLink, ScriptedRecognizer, silence, tone
from arkacademy.voice.application.room_ports import (
    AUDIO,
    AudioFrame,
    NotAnAudioTrack,
    ParticipantJoined,
    ParticipantLeft,
    RoomCredential,
    TrackDescription,
    TrackSubscription,
)
from arkacademy.voice.application.room_runner import RoomRunnerConfig
from arkacademy.voice.domain.room import RoomMode, RosterEntry
from tests.integration.voice.room_rig import RoomRig

ANN = RosterEntry("ann", "child", True)
TEACHER = RosterEntry("teacher-1", "teacher", True)


def test_a_subscription_exists_only_for_a_track_the_platform_calls_audio() -> None:
    assert AUDIO == "audio" and TrackSubscription.of(TrackDescription("t1", "audio", "ann")) == TrackSubscription("t1")
    for kind in ("video", "screen", "screen_share", "Audio", "AUDIO", " audio", "", "data", "unknown"):
        with pytest.raises(NotAnAudioTrack, match="^only audio tracks are subscribed$"):
            TrackSubscription.of(TrackDescription("t1", kind, "ann"))


def test_the_credential_and_the_frames_show_neither_their_secret_nor_their_audio() -> None:
    assert repr(RoomCredential("super-secret-token")) == "RoomCredential(...)"
    assert repr(AudioFrame("t", b"\x00" * 320, 40)) == "AudioFrame(track='t', bytes=320, at=40)"


def test_the_runner_config_validates_and_defaults_to_the_proposed_values() -> None:
    config = RoomRunnerConfig()
    assert (config.chunk_ms, config.preroll_ms, config.heartbeat_timeout_ms, config.sustain_every_ms, config.lumi_identity) == (20, 300, 15_000, 50, "lumi")
    for name in ("chunk_ms", "preroll_ms", "heartbeat_timeout_ms", "sustain_every_ms"):
        for bad in (0, -1, True, 1.5):
            with pytest.raises(ValueError, match=f"^{name} is a positive whole number of milliseconds$"):
                RoomRunnerConfig(**{name: bad})


def test_joins_and_leaves_are_ignored_and_a_frame_that_is_not_whole_ten_milliseconds_is_counted_and_dropped() -> None:
    rig = RoomRig((ANN, TEACHER))
    rig.publish("trk-ann", "audio", "ann")
    rig.runner.on_event(ParticipantJoined("ann"))
    rig.runner.on_event(ParticipantLeft("ann"))
    for pcm in (b"", b"\x00" * 100, b"\x00" * 330):
        rig.runner.on_event(AudioFrame("trk-ann", pcm, 0))
    assert rig.runner.bad_frames == 3 and rig.runner.room.track("trk-ann").speaking_since is None
    rig.runner.on_event(AudioFrame("trk-unknown", silence(10), 0))  # an unknown track: dropped
    assert rig.runner.bad_frames == 3


def test_a_track_published_twice_or_ended_unknown_changes_nothing() -> None:
    rig = RoomRig((ANN, TEACHER))
    rig.publish("trk-ann", "audio", "ann")
    before = rig.runner.room
    rig.publish("trk-ann", "audio", "ann")  # the platform repeats itself: the existing track stays
    assert rig.runner.room.tracks == before.tracks
    rig.conference.end("trk-nope")
    rig.drain()
    assert rig.runner.room.tracks == before.tracks
    rig.conference.end("trk-ann")
    rig.drain()
    assert rig.runner.room.tracks == () and rig.runner.refusals == 1


def test_a_participant_cannot_publish_a_track_as_lumi_or_the_teacher_by_name_alone() -> None:
    rig = RoomRig((ANN, TEACHER))
    rig.publish("trk-1", "audio", "lumi")
    rig.publish("trk-2", "audio", "teacher-1")
    rig.publish("trk-3", "audio", "stranger")  # an identity that the roster does not know: an own track that is never subscribed
    assert {t.track_id: t.kind.value for t in rig.runner.room.tracks} == {"trk-1": "lumi", "trk-2": "teacher", "trk-3": "own"}
    assert rig.conference.subscribed == {"trk-2"} and rig.runner.room.track("trk-3").subscribed is False


def test_the_teachers_track_is_activity_only_nothing_is_recognized_and_the_floor_event_has_no_words() -> None:
    rig = RoomRig((ANN, TEACHER), words={"trk-teacher": ["do not transcribe me"]})
    rig.publish("trk-teacher", "audio", "teacher-1")
    rig.say("trk-teacher", tone(600), 0)
    assert rig.recognizer.received == [] and rig.link.observed == []
    assert [(m["event"], m["kind"]) for m in rig.link.floor] == [("started", "teacher"), ("ended", "teacher")]
    assert all("text" not in m for m in rig.link.floor)


def test_the_runner_reports_what_it_does_to_the_facilitation_runner() -> None:
    rig = RoomRig((ANN, TEACHER))
    assert rig.link.opened == [("room-conn-synthetic", 1)]
    rig.lumi_says("Hello", 0)
    rig.play(300)
    assert rig.link.ended == [("room-synthetic", "event-1", "completed")]
    rig.runner.close("ended", 400)
    assert rig.link.closed == [("room-conn-synthetic", "ended")] and rig.runner.room.mode is RoomMode.CLOSED
    rig.runner.fence(9, 500)  # a closed room stays closed
    assert rig.link.closed == [("room-conn-synthetic", "ended")]


def test_a_fence_by_a_newer_epoch_closes_the_room_and_silences_lumi() -> None:
    rig = RoomRig((ANN, TEACHER))
    rig.lumi_says("Can you say brave and tell me more please", 0)
    rig.play(100)
    sent = len(rig.conference.published)
    rig.runner.fence(2, 100)
    assert rig.link.closed == [("room-conn-synthetic", "fenced")]
    rig.play(1000)
    assert len(rig.conference.published) == sent


def test_the_deadman_waits_for_its_interval_and_a_heartbeat_resets_it() -> None:
    rig = RoomRig((ANN, TEACHER), runner_config=RoomRunnerConfig(heartbeat_timeout_ms=1000))
    rig.runner.check_deadman(999)
    assert rig.runner.room.mode is RoomMode.LIVE
    rig.runner.heartbeat(900)
    rig.runner.check_deadman(1899)
    assert rig.runner.room.mode is RoomMode.LIVE
    rig.runner.check_deadman(1900)
    assert rig.runner.room.mode is RoomMode.CLOSED and rig.link.closed[-1][1] == "facilitator_lost"


def test_the_pacer_sends_in_chunks_of_the_configured_length_and_never_beyond_the_lead() -> None:
    rig = RoomRig((ANN, TEACHER), runner_config=RoomRunnerConfig(chunk_ms=50))
    rig.lumi_says("Can you say brave and tell me what the brave tiger did next please", 0)
    assert [len(p) // 32 for _, _, p in rig.conference.published] == [50] * 5  # the lead of 250 ms holds five chunks of 50
    rig.runner.pump(100)
    assert len(rig.conference.published) == 7  # 100 ms have played: two more fit
    assert rig.runner.room.out.sent_ms - rig.runner.room.out.played_ms <= 250


def test_the_recognizer_is_asked_with_the_holders_of_the_track() -> None:
    rig = RoomRig((ANN, TEACHER), words={"trk-ann": ["brave"]})
    rig.publish("trk-ann", "audio", "ann")
    rig.say("trk-ann", tone(500), 0)
    assert [(t, h) for t, _, h in rig.recognizer.received] == [("trk-ann", ("ann",))]
    assert isinstance(rig.recognizer, ScriptedRecognizer) and isinstance(rig.link, RecordingLink) and isinstance(rig.conference, FakeConference)


def test_the_segment_starts_with_the_preroll_the_endpointer_needed_and_ends_with_the_silence_that_closed_it() -> None:
    rig = RoomRig((ANN, TEACHER), words={"trk-ann": ["brave"]})
    rig.publish("trk-ann", "audio", "ann")
    rig.say("trk-ann", silence(400) + tone(500), 0)
    (_, size, _) = rig.recognizer.received[0]
    # the speech began at 400 and the endpointer decided after 120 ms (at 520): the 300 ms of pre-roll before that point plus the frame
    # that decided it start the segment at 210; 1200 ms of silence after the speech (900) end it at 2100
    assert size // 32 == 1890
    assert [(m["event"], m["at"]) for m in rig.link.floor] == [("started", 210), ("ended", 2100)]
    message = rig.link.observed[0]
    assert (message["at"], message["duration_ms"]) == (2100, 1890)


def test_a_shared_track_that_ends_is_unsubscribed_under_the_platforms_name_for_it() -> None:
    rig = RoomRig((ANN, RosterEntry("cho", "child", True, "dev-1"), TEACHER))
    rig.publish("trk-dev", "audio", "dev-1")  # the room names it by the device's identity, the platform by its own track id
    assert rig.conference.subscribed == {"trk-dev"} and rig.runner.room.track("dev-1") is not None
    rig.conference.end("trk-dev")
    rig.drain()
    assert rig.conference.subscribed == set() and rig.runner.room.tracks == ()
    rig.publish("trk-dev-2", "audio", "dev-1")  # the device joins again under a new track
    assert rig.conference.subscribed == {"trk-dev-2"}
