"""The room runner over a fake conference with scripted participants (006-voice T050 to T055, T058, T059): VOX-I1 (one outbound stream),
VOX-I4 (attribution against the truth of a synthetic class), VOX-I5 (the floor chain with a measured delay), VOX-I6 (a microphone that
returns Lumi's PCM), and FAC-P3 (audio only). Synthetic tones and silence; no recording of any child."""

from __future__ import annotations

import pytest

from arkacademy.voice.adapters.room_fake import FakeSecondVoice, ScriptedDiarizer, mix, silence, tone
from arkacademy.voice.domain.attribution import Cluster, Diarization
from arkacademy.voice.domain.room import RoomMode, RosterEntry
from tests.integration.voice.room_rig import RoomRig, speak_message

ANN = RosterEntry("ann", "child", True)
BEN = RosterEntry("ben", "child", True)
ELI = RosterEntry("eli", "child", True)
CHO = RosterEntry("cho", "child", True, "dev-1")
DAE = RosterEntry("dae", "child", True, "dev-1")
TEACHER = RosterEntry("teacher-1", "teacher", True)
VOICE = tone(500, freq=220.0, amplitude=8000)
OTHER_VOICE = tone(500, freq=440.0, amplitude=8000)


def classroom_rig(**options) -> RoomRig:
    rig = RoomRig((ANN, BEN, ELI, CHO, DAE, TEACHER), **options)
    rig.publish("trk-ann", "audio", "ann")
    rig.publish("trk-ben", "audio", "ben")
    rig.publish("trk-eli", "audio", "eli")
    rig.publish("trk-dev", "audio", "dev-1")
    rig.publish("trk-teacher", "audio", "teacher-1")
    rig.publish("trk-lumi", "audio", "lumi")
    return rig


# --- FAC-P3: audio only, exactly the eligible roster ------------------------------------------------------------------------------


def test_only_audio_tracks_of_the_eligible_roster_are_ever_subscribed_and_nothing_else_is_received() -> None:
    rig = RoomRig((ANN, RosterEntry("ben", "child", False), CHO, TEACHER))
    for track_id, kind, identity in (
        ("trk-ann", "audio", "ann"), ("trk-ben", "audio", "ben"), ("trk-dev", "audio", "dev-1"), ("trk-teacher", "audio", "teacher-1"),
        ("trk-lumi", "audio", "lumi"), ("trk-cam", "video", "ann"), ("trk-screen", "screen_share", "ann"), ("trk-odd", "hologram", "ann"),
        ("trk-blank", "", "ann"),
    ):
        rig.publish(track_id, kind, identity)
    assert rig.conference.subscribed == {"trk-ann", "trk-dev", "trk-teacher"}  # ben is not eligible, Lumi's own track is never taken
    assert rig.conference.subscribed_wrong_kind == [] and rig.runner.ignored_tracks == 4
    rig.runner.subscriptions((ANN, RosterEntry("ben", "child", True), CHO, TEACHER), 100)
    assert rig.conference.subscribed == {"trk-ann", "trk-ben", "trk-dev", "trk-teacher"}
    rig.runner.subscriptions((ANN, BEN, RosterEntry("cho", "child", False, "dev-1"), TEACHER), 200)  # one child at the device is out
    assert rig.conference.subscribed == {"trk-ann", "trk-ben", "trk-teacher"}
    rig.conference.end("trk-ann")
    rig.drain()
    assert "trk-ann" not in rig.conference.subscribed and rig.runner.room.track("trk-ann") is None
    rig.conference.frame("trk-ben", VOICE, 300)  # a frame of a track that is subscribed arrives; one that is not never does
    rig.conference.frame("trk-ann", VOICE, 300)
    assert [f.track_id for f in rig.conference.events()] == ["trk-ben"]


# --- VOX-I4: a synthetic class with known speakers ---------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I4", "integration")
def test_every_utterance_of_a_synthetic_class_is_attributed_to_its_true_speaker_or_to_nobody() -> None:
    diarizer = ScriptedDiarizer([
        Diarization((Cluster("c1", 0.9),)),  # cho answers the invitation
        Diarization((Cluster("c1", 0.95),)),  # cho again
        Diarization((Cluster("c2", 0.9),)),  # dae, whom nobody invited
        Diarization((Cluster("c1", 0.9), Cluster("c2", 0.9))),  # cho and dae at once
    ])
    rig = classroom_rig(
        words={"trk-ann": ["brave", "tiger"], "trk-ben": ["great"], "trk-eli": ["hello"], "dev-1": ["lion", "lion again", "dae speaks", "both talk"]},
        diarizer=diarizer, second_voice=FakeSecondVoice({"trk-eli": 0.5}),
    )
    truth: list[tuple[str, set[str]]] = []
    t = 0
    for track, speakers in (("trk-ann", {"ann"}), ("trk-ben", {"ben"}), ("trk-eli", {"eli", "sibling"}), ("trk-ann", {"ann"})):
        t = rig.say(track, VOICE, t) + 100
        truth.append((track, speakers))
    rig.runner.invite("dev-1", "cho", t, t + 8000, t)
    t = rig.say("trk-dev", VOICE, t + 200) + 100
    truth.append(("trk-dev", {"cho"}))
    t = rig.say("trk-dev", VOICE, t) + 100
    truth.append(("trk-dev", {"cho"}))
    t = rig.say("trk-dev", OTHER_VOICE, t) + 100
    truth.append(("trk-dev", {"dae"}))
    t = rig.say("trk-dev", mix(VOICE, OTHER_VOICE), t) + 100
    truth.append(("trk-dev", {"cho", "dae"}))
    observed = rig.link.observed
    assert len(observed) == len(truth) == 8
    known = []
    for message, (_, speakers) in zip(observed, truth, strict=True):
        attribution = message["attribution"]
        assert message["tau"] == 0.8 and message["room_id"] == "room-synthetic" and message["epoch"] == 1
        if "known" in attribution:
            who = attribution["known"]["participant"]
            known.append(who)
            assert speakers == {who}, "a child was credited with another's words"
            assert attribution["known"]["confidence"] >= 0.8 and message["text"] and message["kind"] == "child"
        else:
            assert "text" not in message and message["kind"] == "unknown"  # no words for an unattributed utterance
    reasons = [m["attribution"].get("unattributed", {}).get("reason") for m in observed]
    assert reasons == [None, None, "LowConfidence", None, None, None, "MixedTrackUnbound", "Overlap"]
    assert known == ["ann", "ben", "ann", "cho", "cho"]
    assert [m["attribution"]["known"]["source"] for m in observed if "known" in m["attribution"]] == ["Track"] * 3 + ["Diarization"] * 2
    assert rig.runner.room.bindings[0].participant == "cho" and rig.runner.room.bindings[0].track_id == "dev-1"
    sent_to_recognition = {track: holders for track, _, holders in rig.recognizer.received}
    assert sent_to_recognition["dev-1"] == ("cho", "dae") and sent_to_recognition["trk-ann"] == ("ann",)


@pytest.mark.invariant("VOX-I4", "integration")
def test_a_failed_diarizer_degrades_the_shared_track_to_unattributed_and_never_to_a_guess() -> None:
    rig = classroom_rig(words={"dev-1": ["lion"]}, diarizer=ScriptedDiarizer([]))  # no script: every call is a typed failure
    rig.runner.invite("dev-1", "cho", 0, 9000, 0)
    rig.say("trk-dev", VOICE, 100)
    (message,) = rig.link.observed
    assert message["attribution"] == {"unattributed": {"reason": "MixedTrackUnbound"}} and "text" not in message
    assert rig.runner.room.bindings == ()


@pytest.mark.invariant("VOX-I4", "integration")
def test_a_track_that_may_carry_a_child_whose_voice_may_not_be_sent_is_not_recognized() -> None:
    rig = classroom_rig(words={"dev-1": ["lion"]}, refuse_holders=frozenset({"dae"}), diarizer=ScriptedDiarizer([Diarization((Cluster("c1", 0.9),))]))
    rig.say("trk-dev", VOICE, 0)
    assert rig.link.observed == [] and rig.runner.unrecognized == 1


def test_a_delivery_is_retried_until_acknowledged_and_an_acknowledgement_stops_it() -> None:
    rig = classroom_rig(words={"trk-ann": ["brave"]}, auto_ack=False)
    rig.say("trk-ann", VOICE, 0)
    first = rig.link.observed[-1]
    rig.runner.redeliver(5000)
    rig.runner.redeliver(5001)
    assert rig.link.observed[-3:] == [first] * 3  # the same id each time: the runner's command is the cause, a redelivery is a no-op
    rig.runner.ack(first["utterance_id"], 5002)
    count = len(rig.link.observed)
    rig.runner.redeliver(5003)
    assert len(rig.link.observed) == count and rig.runner.room.pending == ()


# --- VOX-I5: the floor chain -------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I5", "integration")
@pytest.mark.parametrize("delay_ms", [0, 20, 80])
def test_a_teachers_onset_silences_lumi_within_the_lead_plus_the_transports_delay_over_many_runs(delay_ms: int) -> None:
    worst = 0
    for onset in range(300, 1500, 70):
        rig = classroom_rig(sink_delay_ms=delay_ms)
        rig.lumi_says("Can you say brave and tell me what the brave tiger did next please", 0)
        voice = tone(4000, freq=150.0, amplitude=9000)

        def mic(t: int, onset=onset, voice=voice) -> dict[str, bytes]:
            return {"trk-teacher": voice[(t - onset) * 32:(t - onset + 10) * 32]} if t >= onset else {}

        rig.play(3000, mic=mic)
        stopped = [e for e in rig.link.ended if e[2] == "yielded"]
        assert len(stopped) == 1 and rig.runner.room.out is None
        sent_at_stop = len(rig.conference.published)
        rig.play(3500, mic=mic)
        assert len(rig.conference.published) == sent_at_stop, "a chunk went out after the teacher's onset"
        detection = onset + 120  # the endpointer's own start: 120 ms of speech
        overrun = rig.conference.audible_until() - detection
        assert overrun <= 250 + delay_ms + 10, (onset, overrun)  # the lead plus the delay (plus one 10 ms frame)
        worst = max(worst, rig.conference.audible_until() - onset)
    assert worst <= 120 + 10 + 250 + delay_ms + 10  # end to end from the true onset: SC-VOX-7's p95 of 400 ms holds below a 20 ms delay


@pytest.mark.invariant("VOX-I5", "integration")
def test_the_runners_yield_stops_lumi_drops_the_queue_and_nothing_starts_again_by_itself() -> None:
    rig = classroom_rig()
    rig.lumi_says("Can you say brave", 0, 1)
    rig.runner.speak(speak_message(2, "Great job"), 10)
    rig.play(200)
    rig.runner.yield_now("safety", 200)
    assert rig.link.ended == [("room-synthetic", "event-1", "yielded")] and rig.runner.room.speech_queue == ()
    sent = len(rig.conference.published)
    rig.play(2000)
    assert len(rig.conference.published) == sent and rig.link.ended == [("room-synthetic", "event-1", "yielded")]
    rig.runner.speak(speak_message(3, "Hello"), 2100)  # only a new decision of the runner starts a stream
    rig.play(2600)
    assert len(rig.conference.published) > sent and rig.link.ended[-1] == ("room-synthetic", "event-3", "completed")


@pytest.mark.invariant("VOX-I5", "integration")
def test_a_speak_while_the_teacher_speaks_is_refused_and_reported() -> None:
    rig = classroom_rig()
    voice = tone(1500, freq=150.0, amplitude=9000)
    rig.play(400, mic=lambda t: {"trk-teacher": voice[t * 32:(t + 10) * 32]})
    rig.runner.speak(speak_message(1, "Hello"), 400)
    assert rig.link.ended == [("room-synthetic", "event-1", "refused: teacher_speaking")] and rig.conference.published == []
    assert [m["event"] for m in rig.link.floor if m["kind"] == "teacher"] == ["started"]


@pytest.mark.invariant("VOX-I5", "integration")
def test_the_deadman_closes_the_room_and_silences_lumi_when_the_facilitator_is_lost() -> None:
    rig = classroom_rig()
    rig.lumi_says("Can you say brave and tell me what the brave tiger did next please", 1000)
    rig.play(1200)
    rig.runner.heartbeat(1200)
    rig.runner.check_deadman(1200 + 14_999)
    assert rig.runner.room.mode is RoomMode.LIVE
    rig.runner.check_deadman(1200 + 15_000)
    assert rig.runner.room.mode is RoomMode.CLOSED and rig.link.closed == [("room-conn-synthetic", "facilitator_lost")]
    sent = len(rig.conference.published)
    rig.play(3000)
    assert len(rig.conference.published) == sent


# --- VOX-I1 (room): one outbound stream -------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I1", "integration")
def test_one_outbound_stream_queued_messages_after_a_yield_are_dropped_and_a_stale_chunk_is_refused_at_the_sink() -> None:
    rig = classroom_rig()
    rig.lumi_says("Can you say brave", 0, 1)
    rig.runner.speak(speak_message(2, "Great job"), 5)
    rig.runner.speak(speak_message(3, "Hello"), 6)
    rig.play(100)
    assert {stream for _, stream, _ in rig.conference.published} == {"1"} and len(rig.runner.room.speech_queue) == 2
    rig.runner.yield_now("child_spoke", 100)
    rig.play(300)
    assert {stream for _, stream, _ in rig.conference.published} == {"1"} and rig.runner.room.speech_queue == ()
    rig.runner.speak(speak_message(4, "Again"), 300)
    rig.play(500)
    assert {stream for _, stream, _ in rig.conference.published} == {"1", "2"}
    rig.conference.publish_audio("1", b"\x01\x00" * 160)  # the stopped stream's late chunk reaches the sink
    assert rig.conference.refused_stale == ["1"]
    rig.play(2000)
    assert rig.link.ended[-1] == ("room-synthetic", "event-4", "completed") and rig.runner.room.out is None


@pytest.mark.invariant("VOX-I1", "integration")
def test_a_forged_speak_never_reaches_the_sink() -> None:
    rig = classroom_rig()
    forged = speak_message(1, "Brave!")
    from dataclasses import replace

    rig.runner.speak(replace(forged, text="Something else"), 0)
    rig.play(500)
    assert rig.conference.published == [] and rig.runner.refusals == 1


# --- VOX-I6: a microphone that returns Lumi -------------------------------------------------------------------------------------------


def returning_mic(rig: RoomRig, gain: float, delay_ms: int, track: str = "trk-dev"):
    def mic(t: int) -> dict[str, bytes]:
        return {track: mix(rig.conference.lumi_audio(t - delay_ms, 10), gains=(gain,))}

    return mic


@pytest.mark.invariant("VOX-I6", "integration")
@pytest.mark.parametrize("reference", [True, False])
@pytest.mark.parametrize(("gain", "delay_ms"), [(0.3, 40), (0.5, 120), (0.8, 0)])
def test_lumis_pcm_returning_through_a_shared_microphone_is_never_delivered_and_never_a_barge_in(reference, gain, delay_ms) -> None:
    rig = classroom_rig(reference=reference, yield_to_children=True, words={"dev-1": ["umm", "uh"]}, diarizer=ScriptedDiarizer([Diarization((Cluster("c1", 0.9),))] * 3))
    rig.lumi_says("Can you say brave and tell me what the brave tiger did next please", 0)
    rig.play(2600, mic=returning_mic(rig, gain, delay_ms))
    rig.play(5200, mic=returning_mic(rig, gain, delay_ms))  # the sentence is over; the tail and the silence end the segment
    assert rig.link.observed == [], "an echo was delivered as an utterance"
    assert rig.link.ended == [("room-synthetic", "event-1", "completed")], "an echo was taken for a barge-in"
    assert [m for m in rig.link.floor if m["kind"] == "child"] == [], "an echo made a floor event"
    assert rig.runner.room.echo_dropped >= 1 and rig.runner.room.heard == ()


@pytest.mark.invariant("VOX-I6", "integration")
def test_a_child_speaking_over_lumi_is_heard_when_the_reference_says_the_voice_is_not_lumis_and_lumi_yields_when_the_plan_says_so() -> None:
    rig = classroom_rig(yield_to_children=True, words={"dev-1": ["lion"]}, diarizer=ScriptedDiarizer([Diarization((Cluster("c1", 0.9),))]))
    rig.lumi_says("Can you say brave and tell me what the brave tiger did next please", 0)
    child = tone(1500, freq=520.0, amplitude=9000)

    def mic(t: int) -> dict[str, bytes]:
        echo = mix(rig.conference.lumi_audio(t, 10), gains=(0.2,))
        return {"trk-dev": mix(echo, child[t * 32:(t + 10) * 32]) if t < 1500 else echo}

    rig.play(2600, mic=mic)
    rig.play(5200, mic=lambda t: {"trk-dev": silence(10)})
    assert any(e[2] == "yielded" for e in rig.link.ended), "Lumi did not yield to the child"
    ((message),) = rig.link.observed
    assert message["attribution"] == {"unattributed": {"reason": "MixedTrackUnbound"}} and "text" not in message
    assert rig.runner.room.heard[0][1].overlap_ms > 0  # it overlapped Lumi's echo window, and was still heard
