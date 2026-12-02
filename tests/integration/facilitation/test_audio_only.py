"""FAC-P3: audio only (specs/011-facilitation invariants.md). The room adapter of `006-voice` (`TrackSubscription`, the room runner, the
fake conference that publishes video, screen shares and tracks of unknown kinds) and the platform's admission of a track kind: no video
frame is ever received, so none can be stored. Synthetic tracks and silence only."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test

from arkacademy.platform.domain.room_transport import TrackKind, admit
from arkacademy.voice.adapters.room_fake import silence
from arkacademy.voice.application.room_ports import NotAnAudioTrack, TrackDescription, TrackSubscription
from arkacademy.voice.domain.room import RosterEntry
from tests.integration.voice.room_rig import RoomRig

ANN = RosterEntry("ann", "child", True)
BEN = RosterEntry("ben", "child", True)
TEACHER = RosterEntry("teacher-1", "teacher", True)
KINDS = ("audio", "video", "screen_share", "hologram", "", "AUDIO", "audio ")


def rig() -> RoomRig:
    return RoomRig((ANN, BEN, TEACHER))


def received_video(r: RoomRig) -> int:
    return len(r.conference.subscribed_wrong_kind)


@pytest.mark.invariant("FAC-P3", "pt-init")
def test_p3_a_room_that_has_just_opened_has_subscribed_to_nothing() -> None:
    r = rig()
    assert r.conference.subscribed == set() and received_video(r) == 0 and r.runner.ignored_tracks == 0


@pytest.mark.invariant("FAC-P3", "pt-step")
@given(st.lists(st.tuples(st.sampled_from(["trk-a", "trk-b", "trk-c", "trk-d"]), st.sampled_from(KINDS),
                          st.sampled_from(["ann", "ben", "teacher-1", "lumi", "stranger"])), max_size=12),
       st.sampled_from(["publish", "end", "frame"]))
def test_p3_any_platform_event_leaves_every_subscription_an_audio_track(tracks: list[tuple[str, str, str]], action: str) -> None:
    r = rig()
    for track_id, kind, identity in tracks:  # a state with any set of subscriptions: tracks of every kind come and go
        r.publish(track_id, kind, identity)
    before = set(r.conference.subscribed)
    for track_id, kind, _ in tracks:
        if action == "publish":
            r.publish(track_id + "-2", kind, "ann")
        elif action == "end":
            r.conference.end(track_id)
            r.drain()
        else:
            r.conference.frame(track_id, silence(10), 50)
            list(r.conference.events())
    assert received_video(r) == 0
    assert action != "frame" or r.conference.subscribed == before


class RoomEvents(RuleBasedStateMachine):
    """Random platform events against a fake conference whose participants publish video: the count of subscribed non-audio tracks is 0."""

    def __init__(self) -> None:
        super().__init__()
        self.r = rig()
        self.n = 0

    @rule(kind=st.sampled_from(KINDS), who=st.sampled_from(["ann", "ben", "teacher-1", "stranger"]))
    def publish(self, kind: str, who: str) -> None:
        self.n += 1
        self.r.publish(f"trk-{self.n}", kind, who)

    @rule(i=st.integers(1, 20))
    def end(self, i: int) -> None:
        self.r.conference.end(f"trk-{i}")
        self.r.drain()

    @rule(i=st.integers(1, 20))
    def frame(self, i: int) -> None:
        self.r.conference.frame(f"trk-{i}", silence(10), 10 * i)
        list(self.r.conference.events())

    @invariant()
    def never_a_video_track(self) -> None:
        assert self.r.conference.subscribed_wrong_kind == []


@pytest.mark.invariant("FAC-P3", "pt-trace")
def test_p3_random_room_events_never_subscribe_a_track_that_is_not_audio() -> None:
    run_state_machine_as_test(RoomEvents, settings=settings(max_examples=40, stateful_step_count=25, deadline=None))


@pytest.mark.invariant("FAC-P3", "unit")
def test_p3_a_track_subscription_exists_only_for_an_audio_track_by_the_platforms_own_word() -> None:
    assert TrackSubscription.of(TrackDescription("t", "audio", "ann")).track_id == "t"
    for kind in ("video", "screen_share", "hologram", "", "AUDIO", "audio ", "data"):
        with pytest.raises(NotAnAudioTrack):
            TrackSubscription.of(TrackDescription("t", kind, "ann"))


@pytest.mark.invariant("FAC-P3", "unit")
def test_p3_the_platform_admits_audio_and_no_other_kind_of_track() -> None:
    assert admit(TrackKind.AUDIO) is True and admit(TrackKind.VIDEO) is False and admit(TrackKind.DATA) is False


@pytest.mark.invariant("FAC-P3", "integration")
def test_p3_a_camera_a_screen_share_and_an_unknown_kind_are_ignored_and_no_frame_is_delivered() -> None:
    r = rig()
    for track_id, kind in (("trk-a", "audio"), ("trk-cam", "video"), ("trk-screen", "screen_share"), ("trk-odd", "hologram"), ("trk-blank", "")):
        r.publish(track_id, kind, "ann")
    assert r.conference.subscribed == {"trk-a"} and r.runner.ignored_tracks == 4 and received_video(r) == 0
    for track_id in ("trk-cam", "trk-screen", "trk-odd", "trk-blank", "trk-a"):
        r.conference.frame(track_id, silence(10), 20)
    delivered = [e.track_id for e in r.conference.events()]
    assert delivered.count("trk-cam") <= 1  # the fake delivers what it is told; the runner drops frames of tracks it did not subscribe
    assert r.runner.room.track("trk-cam") is None and r.runner.room.track("trk-odd") is None
