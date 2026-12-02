"""The edges of the room's value objects and of `RoomConnection`: exact messages, bounds, and the guards that the property tests
reach only by accident (006-voice VOX-I1, VOX-I4, VOX-I5, VOX-I6; T050)."""

from __future__ import annotations

import pytest

from arkacademy.voice.domain.attribution import Cluster, Diarization, Known, Reason, Source, Unattributed, is_unit_interval
from arkacademy.voice.domain.connection import Transcript
from arkacademy.voice.domain.echo import EchoScore, overlap_with_windows, text_match, words
from arkacademy.voice.domain.room import (
    CloseRoom,
    EchoDropped,
    FloorEvent,
    Refused,
    RoomConfig,
    RoomConnection,
    RoomMode,
    RosterEntry,
    Segment,
    SetSubscriptions,
    TrackKind,
)
from tests.property.voice.strategies import message


def room(*entries: RosterEntry, tau: float = 0.8, **changes) -> RoomConnection:
    opened, _ = RoomConnection("rc", "class", "room", **changes).opened(2, tau, entries)
    return opened


def transcript(text: str = "brave") -> Transcript:
    return Transcript(text, ((text, 0.9),), 0.9, ("en",), 0.0)


# --- attribution types --------------------------------------------------------------------------------------------------------------


def test_unit_interval_accepts_only_finite_numbers_between_zero_and_one() -> None:
    assert [is_unit_interval(v) for v in (0, 0.0, 1, 0.5, 1.0)] == [True] * 5
    assert [is_unit_interval(v) for v in (-0.01, 1.01, True, "0.5", None, float("nan"), float("inf"))] == [False] * 7


def test_known_and_unattributed_and_clusters_validate_with_exact_messages() -> None:
    assert Known("ann", Source.TRACK, 1.0).source is Source.TRACK
    for args, text in (
        (("", Source.TRACK, 0.5), "a participant is a non-empty string"), (("  ", Source.TRACK, 0.5), "a participant is a non-empty string"),
        ((1, Source.TRACK, 0.5), "a participant is a non-empty string"), (("a", "Track", 0.5), "source is a Source"),
        (("a", Source.TRACK, 1.5), "confidence lies in \\[0, 1\\]"),
    ):
        with pytest.raises(ValueError, match=f"^{text}$"):
            Known(*args)
    with pytest.raises(ValueError, match="^reason is a Reason$"):
        Unattributed("Overlap")  # type: ignore[arg-type]
    assert Cluster(None, 0.0).cluster_id is None
    for bad in ("", " ", 3):
        with pytest.raises(ValueError, match="^a cluster id is a non-empty string or nothing$"):
            Cluster(bad, 0.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^confidence lies in \\[0, 1\\]$"):
        Cluster("c", -0.1)
    with pytest.raises(ValueError, match="^overlap is a boolean$"):
        Diarization((), overlap=1)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^clusters are Cluster values$"):
        Diarization(("c1",))  # type: ignore[arg-type]
    assert [r.value for r in Reason] == ["LowConfidence", "Overlap", "UnknownSpeaker", "MixedTrackUnbound"]
    assert [s.value for s in Source] == ["Track", "Diarization"]


# --- echo arithmetic ----------------------------------------------------------------------------------------------------------------


def test_the_overlap_of_a_segment_with_windows_is_clipped_merged_and_ordered() -> None:
    assert overlap_with_windows(0, 100, ()) == ()
    assert overlap_with_windows(0, 100, ((100, 200),)) == () and overlap_with_windows(0, 100, ((50, None),)) == ((50, 100),)
    assert overlap_with_windows(0, 100, ((200, 300),)) == () and overlap_with_windows(150, 160, ((0, 150),)) == ()
    assert overlap_with_windows(10, 90, ((0, 50), (40, 60), (70, 80))) == ((10, 60), (70, 80))
    assert overlap_with_windows(10, 90, ((70, 80), (0, 20))) == ((10, 20), (70, 80))
    assert overlap_with_windows(0, 100, ((10, 20), (20, 30))) == ((10, 30),)  # touching windows join
    assert overlap_with_windows(0, 100, ((10, 20), (21, 30))) == ((10, 20), (21, 30))
    assert overlap_with_windows(0, 100, ((10, 60), (20, 30))) == ((10, 60),)  # a window inside another


def test_the_text_match_is_the_share_of_the_transcripts_words_in_the_best_line() -> None:
    assert words("Can you say BRAVE?") == frozenset({"can", "you", "say", "brave"}) and words("") == frozenset() and words("a_b") == {"a", "b"}
    assert text_match("", ("brave",)) == 0.0 and text_match("brave", ()) == 0.0 and text_match("!!!", ("brave",)) == 0.0
    assert text_match("say brave", ("Can you say brave",)) == 1.0
    assert text_match("brave tiger", ("Can you say brave", "tiger")) == 0.5
    assert text_match("brave tiger", ("Can you say brave", "brave tiger roars")) == 1.0
    assert text_match("한국어 brave", ("brave",)) == 0.5


def test_an_echo_score_names_one_interval_and_a_score_in_the_unit_interval() -> None:
    assert EchoScore(0, 1, 0.0).score == 0.0 and EchoScore(5, 6, 1).score == 1
    for args, text in (
        ((0.5, 10, 0.1), "an interval is whole milliseconds"), ((0, 10.5, 0.1), "an interval is whole milliseconds"),
        ((True, 10, 0.1), "an interval is whole milliseconds"), ((0, True, 0.1), "an interval is whole milliseconds"),
        ((-1, 10, 0.1), "an interval starts before it ends"), ((5, 5, 0.1), "an interval starts before it ends"),
        ((0, 10, -0.1), "a score lies in \\[0, 1\\]"), ((0, 10, 1.1), "a score lies in \\[0, 1\\]"), ((0, 10, True), "a score lies in \\[0, 1\\]"),
    ):
        with pytest.raises(ValueError, match=f"^{text}$"):
            EchoScore(*args)


# --- configuration and roster -----------------------------------------------------------------------------------------------------


def test_the_rooms_defaults_are_the_proposed_values_and_each_is_validated() -> None:
    config = RoomConfig()
    assert (config.c_track, config.c_anchor, config.lead_ms, config.tail_ms, config.echo_eps, config.text_theta, config.barge_ms, config.recent_lines) == (
        0.90, 0.85, 250, 400, 0.30, 0.60, 300, 5)
    for name in ("c_track", "c_anchor", "echo_eps", "text_theta"):
        for bad in (-0.1, 1.1, True):
            with pytest.raises(ValueError, match=f"^{name} lies in \\[0, 1\\]$"):
                RoomConfig(**{name: bad})
    for name in ("lead_ms", "tail_ms", "barge_ms", "recent_lines"):
        for bad in (0, -1, True, 2.5):
            with pytest.raises(ValueError, match=f"^{name} is a positive whole number$"):
                RoomConfig(**{name: bad})


def test_a_roster_entry_validates_with_exact_messages() -> None:
    assert RosterEntry("ann", "child", True).device is None
    for args, text in (
        (("", "child", True), "a participant is a non-empty string"), ((3, "child", True), "a participant is a non-empty string"),
        (("a", "parent", True), "a role is child or teacher"), (("a", "child", 1), "eligible is a boolean"),
        (("a", "child", True, ""), "a device is a track id or nothing"), (("a", "child", True, 5), "a device is a track id or nothing"),
    ):
        with pytest.raises(ValueError, match=f"^{text}$"):
            RosterEntry(*args)


def test_a_segment_validates_and_never_shows_its_words() -> None:
    assert repr(Segment("t", 0, 5, transcript("secret words"))) == "Segment(track='t', ms=5)"
    for args in ((0, 0), (5, 4), (-1, 4), (0.5, 4), (0, True)):
        with pytest.raises(ValueError, match="^a segment starts before it ends, in whole milliseconds$"):
            Segment("t", *args, transcript())
    with pytest.raises(ValueError, match="^second_voice lies in \\[0, 1\\]$"):
        Segment("t", 0, 5, transcript(), second_voice=1.5)


# --- lifecycle ----------------------------------------------------------------------------------------------------------------------


def test_opened_pins_epoch_tau_roster_and_validates_its_inputs() -> None:
    entries = (RosterEntry("ann", "child", True),)
    opened, effects = RoomConnection("rc", "class", "room").opened(3, 0.75, entries, yield_to_children=True)
    assert effects == () and (opened.epoch, opened.tau, opened.roster, opened.yield_to_children, opened.mode) == (3, 0.75, entries, True, RoomMode.LIVE)
    assert opened.opened(9, 0.5, ()) == (opened, ())
    closed, _ = opened.disconnect("ended")
    assert closed.opened(9, 0.5, ()) == (closed, ())
    fresh = RoomConnection("rc", "class", "room")
    for epoch in (-1, True, 1.5):
        with pytest.raises(ValueError, match="^an epoch is a non-negative integer$"):
            fresh.opened(epoch, 0.8, ())
    for tau in (0.0, -0.1, 1.1, True, "0.8"):
        with pytest.raises(ValueError, match="^tau lies in \\(0, 1\\]$"):
            fresh.opened(1, tau, ())
    assert fresh.opened(0, 1.0, ())[0].tau == 1.0
    with pytest.raises(ValueError, match="^a roster is a tuple of RosterEntry$"):
        fresh.opened(1, 0.8, [RosterEntry("a", "child", True)])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a participant appears once in a roster$"):
        fresh.opened(1, 0.8, (RosterEntry("a", "child", True), RosterEntry("a", "teacher", True)))


def test_fence_and_disconnect_close_for_good_and_stop_the_stream() -> None:
    live = room()
    assert live.fence(2) == (live, ()) and live.fence(1) == (live, ())
    fenced, effects = live.fence(3)
    assert effects == (CloseRoom("fenced"),) and fenced.mode is RoomMode.CLOSED and fenced.fenced and fenced.tracks == ()
    assert fenced.fence(9) == (fenced, ()) and fenced.disconnect("error") == (fenced, ())
    unopened = RoomConnection("rc", "class", "room")
    assert unopened.fence(0)[1] == (CloseRoom("fenced"),)  # no epoch yet: any fence closes
    for reason in ("ended", "error", "facilitator_lost"):
        assert live.disconnect(reason)[1] == (CloseRoom(reason),) and not live.disconnect(reason)[0].fenced
    with pytest.raises(ValueError, match="^reason is 'ended', 'error' or 'facilitator_lost'$"):
        live.disconnect("whim")
    with pytest.raises(ValueError, match="^an epoch is a non-negative integer$"):
        live.fence(-1)
    speaking, _ = live.speak(message(1, "Brave!", "Allow"), 100)
    closed, effects = speaking.fence(5)
    assert [type(e).__name__ for e in effects] == ["StopOutput", "CloseRoom"] and closed.out_windows == ((100, 500),) and closed.out is None


def test_inputs_before_the_room_is_live_are_refused_or_ignored() -> None:
    fresh = RoomConnection("rc", "class", "room")
    assert fresh.subscribe(()) == (fresh, (Refused("subscribe", "the room is not live"),))
    assert fresh.track_started("t", TrackKind.SHARED) == (fresh, (Refused("track_started", "the room is not live"),))
    assert fresh.track_ended("t") == (fresh, ()) and fresh.tick(5) == (fresh, ()) and fresh.yield_("crash", 5) == (fresh, ())
    assert fresh.vad_on("t", 1)[1] == (Refused("vad_on", "no subscribed track"),) and fresh.vad_off("t", 1) == (fresh, ())
    assert fresh.sustain("t", 1)[1] == (Refused("sustain", "no child speaking on a subscribed track"),)
    assert fresh.invite("t", "p", 0, 5)[1] == (Refused("invite", "no subscribed shared track"),)
    assert fresh.write_audio("t")[1] == (Refused("write_audio", "no child holds this track"),)
    assert fresh.deliver() == (fresh, ()) and fresh.holders_of("t") == ()
    segment = Segment("t", 0, 5, transcript())
    assert fresh.finalize(segment, "u", 5)[1] == (Refused("finalize", "the room is not live"),)
    assert fresh.chunk(1, b"\x00" * 32, 0)[1] == (Refused("chunk", "stale stream"),)
    assert fresh.tts_done(1, 0) == (fresh, ())


def test_inputs_validate_their_types_with_exact_messages() -> None:
    live = room(RosterEntry("ann", "child", True))
    for call in (lambda: live.vad_on("t", -1), lambda: live.vad_off("t", 1.5), lambda: live.tick(True), lambda: live.tts_done(1, -1),
                 lambda: live.yield_("crash", -5), lambda: live.speak(message(1, "Hi", "Allow"), -1), lambda: live.sustain("t", -1)):
        with pytest.raises(ValueError, match="^a time is a non-negative whole number of milliseconds$"):
            call()
    for bad in ("", "  ", None, 3):
        with pytest.raises(ValueError, match="^an id is a non-empty string$"):
            live.track_started(bad, TrackKind.SHARED)  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="^an id is a non-empty string$"):
            live.ack(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^kind is a TrackKind$"):
        live.track_started("t", "shared")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a score lies in \\[0, 1\\]$"):
        live.sustain("t", 5, 1.5)
    with pytest.raises(ValueError, match="^a response window starts before it ends$"):
        live.invite("t", "ann", 5, 5)
    with pytest.raises(ValueError, match="^a response window starts before it ends$"):
        live.invite("t", "ann", -1, 5)
    with pytest.raises(ValueError, match="^an id is a non-empty string$"):
        live.invite("t", "", 0, 5)
    with pytest.raises(ValueError, match="^an id is a non-empty string$"):
        live.finalize(Segment("t", 0, 5, transcript()), " ", 5)


def test_a_track_that_ends_is_unsubscribed_and_takes_its_bindings_and_invitations_with_it() -> None:
    live = room(RosterEntry("cho", "child", True, "dev"))
    live, _ = live.track_started("dev", TrackKind.SHARED)
    live, _ = live.invite("dev", "cho", 0, 1000)
    live, _ = live.finalize(Segment("dev", 10, 600, transcript(), diarization=Diarization((Cluster("c", 0.9),))), "u", 600)
    live, _ = live.invite("dev", "cho", 2000, 3000)
    assert live.bindings and live.invitations
    ended, effects = live.track_ended("dev")
    assert effects == (SetSubscriptions((), ("dev",)),) and (ended.tracks, ended.bindings, ended.invitations) == ((), (), ())
    assert live.track_ended("other") == (live, ())
    silent, _ = room().track_started("lonely", TrackKind.OWN, "nobody")  # a track that was never subscribed
    assert silent.track_ended("lonely")[1] == ()


def test_a_track_that_loses_its_subscription_forgets_its_speech() -> None:
    live = room(RosterEntry("ann", "child", True))
    live, _ = live.track_started("t", TrackKind.OWN, "ann")
    live, _ = live.vad_on("t", 10)
    assert live.track("t").speaking_since == 10
    out, _ = live.subscribe((RosterEntry("ann", "child", False),))
    assert out.track("t").speaking_since is None and not out.track("t").held and not out.track("t").announced
    again, effects = out.subscribe((RosterEntry("ann", "child", False),))
    assert effects == () and again == out


def test_a_binding_and_an_invitation_outlive_neither_the_childs_seat_nor_the_devices_subscription() -> None:
    cho, dae = RosterEntry("cho", "child", True, "dev"), RosterEntry("dae", "child", True, "dev")
    live = room(cho, dae)
    live, _ = live.track_started("dev", TrackKind.SHARED)
    live, _ = live.invite("dev", "cho", 0, 1000)
    live, _ = live.finalize(Segment("dev", 10, 600, transcript(), diarization=Diarization((Cluster("c", 0.9),))), "u", 600)
    live, _ = live.invite("dev", "dae", 2000, 3000)
    moved, _ = live.subscribe((RosterEntry("cho", "child", True), dae))  # cho moved to his own device
    assert moved.bindings == () and [i.participant for i in moved.invitations] == ["dae"]
    kept, _ = live.subscribe((cho, dae))
    assert kept.bindings == live.bindings and kept.invitations == live.invitations


# --- the floor ----------------------------------------------------------------------------------------------------------------------


def test_voice_activity_edges() -> None:
    live = room(RosterEntry("ann", "child", True), RosterEntry("t", "teacher", True))
    live, _ = live.track_started("trk-ann", TrackKind.OWN, "ann")
    live, _ = live.track_started("trk-t", TrackKind.TEACHER)
    on, effects = live.vad_on("trk-ann", 100)
    assert effects == (FloorEvent("trk-ann", "ann", "child", "started", 100),) and on.track("trk-ann").announced
    assert on.vad_on("trk-ann", 200) == (on, ())  # already speaking
    off, effects = on.vad_off("trk-ann", 300)
    assert effects == (FloorEvent("trk-ann", "ann", "child", "ended", 300),) and off.track("trk-ann").speaking_since is None
    assert off.vad_off("trk-ann", 400) == (off, ()) and off.vad_off("trk-nope", 400) == (off, ())
    teacher, _ = on.vad_on("trk-t", 150)
    ended, effects = teacher.vad_off("trk-t", 900)
    assert effects == (FloorEvent("trk-t", None, "teacher", "ended", 900),) and ended.track("trk-t").announced is False


def test_sustain_edges() -> None:
    live = room(RosterEntry("ann", "child", True), RosterEntry("t", "teacher", True), yield_to_children=True)
    live, _ = live.track_started("trk-ann", TrackKind.OWN, "ann")
    live, _ = live.track_started("trk-t", TrackKind.TEACHER)
    assert live.sustain("trk-ann", 500)[1] == (Refused("sustain", "no child speaking on a subscribed track"),)  # not speaking
    speaking, _ = live.vad_on("trk-ann", 100)
    assert speaking.sustain("trk-ann", 100) == (speaking, ()) and speaking.sustain("trk-ann", 50) == (speaking, ())
    assert speaking.sustain("trk-ann", 101, 0.0) == (speaking, ())  # nothing playing: nothing to yield
    assert speaking.sustain("trk-nope", 500)[1] == (Refused("sustain", "no child speaking on a subscribed track"),)
    teacher, _ = live.vad_on("trk-t", 100)
    assert teacher.sustain("trk-t", 900)[1] == (Refused("sustain", "no child speaking on a subscribed track"),)


def test_a_speak_before_it_is_verified_is_refused_with_the_verifiers_reason() -> None:
    live = room()
    after, effects = live.speak(message(1, "Brave!", "Block"), 0)
    assert after == live and effects == (Refused("speak", "a verdict of kind 'Block' is not speakable"),)
    assert live.speak(message(1, "Brave!", "Allow", forged=True), 0)[1] == (Refused("speak", "the text does not match its verdict hash"),)


def test_the_stream_numbers_run_on_and_the_played_part_never_exceeds_what_was_sent() -> None:
    live = room()
    live, _ = live.speak(message(1, "Brave!", "Allow"), 1000)
    assert (live.out.stream_id, live.out.started_at, live.out.sent_ms, live.out.played_ms, live.next_stream_id) == (1, 1000, 0, 0, 2)
    live, _ = live.tick(4000)  # nothing was sent: nothing can have played
    assert live.out.played_ms == 0
    live, _ = live.chunk(1, b"\x01\x00" * 160, 1000)  # 10 ms
    live, _ = live.tick(1004)
    assert live.out.played_ms == 4
    live, _ = live.tick(1002)  # time does not run back
    assert live.out.played_ms == 4
    live, _ = live.tick(1010)
    assert live.out.played_ms == 10
    done, effects = live.tts_done(1, 1010)
    assert effects[0].outcome == "completed" and done.out is None and done.out_windows == ((1000, 1410),)
    assert done.recent_lines == ("Brave!",)


def test_a_late_end_before_the_streams_own_start_still_closes_the_window_after_it_began() -> None:
    live, _ = room().speak(message(1, "Brave!", "Allow"), 1000)
    done, _ = live.tts_done(1, 500)  # a clock that ran back: the window never ends before it began
    assert done.out_windows == ((1000, 1400),)


# --- finalization -------------------------------------------------------------------------------------------------------------------


def test_the_attribution_thresholds_are_inclusive_and_the_ceilings_are_the_configs() -> None:
    ann = RosterEntry("ann", "child", True)
    for tau, p, expected in (
        (0.9, 0.0, Known("ann", Source.TRACK, 0.9)), (0.9, 0.1, Known("ann", Source.TRACK, 0.9)), (0.9, 0.11, None),
        (0.5, 0.5, Known("ann", Source.TRACK, 0.5)), (0.5, 0.51, None), (1.0, 0.0, None),
    ):
        live, _ = room(ann, tau=tau).track_started("t", TrackKind.OWN, "ann")
        live, _ = live.finalize(Segment("t", 0, 100, transcript(), second_voice=p), "u", 100)
        got = live.heard[0][1].attribution
        assert got == (expected or Unattributed(Reason.LOW_CONFIDENCE)), (tau, p, got)
    small = RoomConfig(c_track=0.6)
    live, _ = room(ann, tau=0.5, config=small).track_started("t", TrackKind.OWN, "ann")
    live, _ = live.finalize(Segment("t", 0, 100, transcript(), second_voice=0.0), "u", 100)
    assert live.heard[0][1].attribution == Known("ann", Source.TRACK, 0.6)


def test_the_binding_is_capped_by_the_anchors_ceiling_and_a_cluster_without_a_child_is_unknown() -> None:
    cho = RosterEntry("cho", "child", True, "dev")
    live, _ = room(cho, tau=0.5, config=RoomConfig(c_anchor=0.7)).track_started("dev", TrackKind.SHARED)
    live, _ = live.invite("dev", "cho", 0, 1000)
    live, _ = live.finalize(Segment("dev", 10, 600, transcript(), diarization=Diarization((Cluster("c", 1.0),))), "u", 600)
    assert live.bindings[0].confidence == 0.7 and live.heard[0][1].attribution == Known("cho", Source.DIARIZATION, 0.7)
    live, _ = live.finalize(Segment("dev", 2000, 2600, transcript(), diarization=Diarization((Cluster("c", 0.6),))), "v", 2600)
    assert live.heard[1][1].attribution == Known("cho", Source.DIARIZATION, 0.6)  # the diarizer's own 0.6 is the minimum
    other, _ = live.finalize(Segment("dev", 3000, 3600, transcript(), diarization=Diarization((Cluster("zz", 0.9),))), "w", 3600)
    assert other.heard[2][1].attribution == Unattributed(Reason.MIXED_TRACK_UNBOUND)


def test_an_invitation_window_is_half_open_and_is_used_once() -> None:
    cho = RosterEntry("cho", "child", True, "dev")
    base, _ = room(cho).track_started("dev", TrackKind.SHARED)
    one = Diarization((Cluster("c", 0.9),))
    for start, anchored in ((99, False), (100, True), (999, True), (1000, False)):
        live, _ = base.invite("dev", "cho", 100, 1000)
        live, _ = live.finalize(Segment("dev", start, start + 50, transcript(), diarization=one), "u", start + 50)
        assert bool(live.bindings) is anchored, start
        assert (live.invitations == ()) is anchored
    live, _ = base.invite("dev", "cho", 100, 1000)
    live, _ = live.invite("dev", "cho", 5000, 6000)  # a new invitation replaces the old one on that track
    assert [(i.from_ms, i.until_ms) for i in live.invitations] == [(5000, 6000)]


def test_a_dropped_echo_counts_and_the_utterance_id_stays_free() -> None:
    ann = RosterEntry("ann", "child", True)
    live, _ = room(ann).track_started("t", TrackKind.OWN, "ann")
    live, _ = live.speak(message(1, "Brave!", "Allow"), 0)
    dropped, effects = live.finalize(Segment("t", 10, 90, transcript("zzz")), "u", 90)  # overlaps the open window, no score
    assert effects == (EchoDropped("t"),) and dropped.echo_dropped == 1 and "u" not in dropped.finalized
    again, effects = dropped.finalize(Segment("t", 10, 90, transcript("zzz"), echo_scores=(EchoScore(10, 90, 0.0),)), "u", 90)
    assert effects == () and again.echo_dropped == 1 and again.heard[0][0] == "u"
    boundary, _ = live.finalize(Segment("t", 10, 90, transcript("zzz"), echo_scores=(EchoScore(10, 90, 0.3),)), "v", 90)
    assert boundary.heard == ()  # a score at the threshold is an echo
    below, _ = live.finalize(Segment("t", 10, 90, transcript("zzz"), echo_scores=(EchoScore(10, 90, 0.29),)), "v", 90)
    assert below.heard[0][0] == "v"
    words_at, _ = live.finalize(Segment("t", 10, 90, transcript("brave tiger"), echo_scores=(EchoScore(10, 90, 0.0),)), "w", 90)
    assert words_at.heard[0][0] == "w"  # half of its words are Lumi's: below θ = 0.6
    exact, _ = live.finalize(Segment("t", 10, 90, transcript("brave tiger bear"), echo_scores=(EchoScore(10, 90, 0.0),)), "x", 90)
    assert exact.heard[0][0] == "x"  # a third
    strict, _ = room(ann, config=RoomConfig(text_theta=0.5)).track_started("t", TrackKind.OWN, "ann")
    strict, _ = strict.speak(message(1, "Brave!", "Allow"), 0)
    at_theta, _ = strict.finalize(Segment("t", 10, 90, transcript("brave tiger"), echo_scores=(EchoScore(10, 90, 0.0),)), "y", 90)
    assert at_theta.heard == (), "a match exactly at the threshold is an echo"


def test_delivery_sends_the_oldest_pending_with_the_connections_epoch_and_ack_removes_only_its_own() -> None:
    ann = RosterEntry("ann", "child", True)
    live, _ = room(ann).track_started("t", TrackKind.OWN, "ann")
    live, _ = live.finalize(Segment("t", 0, 100, transcript("one")), "a", 100)
    live, _ = live.finalize(Segment("t", 200, 300, transcript("two")), "b", 300)
    _, (first,) = live.deliver()
    assert (first.utterance_id, first.epoch, first.text, first.duration_ms, first.at) == ("a", 2, "one", 100, 100)
    live, _ = live.ack("b")
    assert [p.utterance_id for p in live.pending] == ["a"]
    live, _ = live.ack("zzz")
    assert [p.utterance_id for p in live.pending] == ["a"]
    fenced, _ = live.fence(9)
    assert fenced.deliver() == (fenced, ())
    # a room that was never given an epoch delivers nothing, though it holds pending (an unreachable state: the guard reads facts)
    assert RoomConnection("rc", "class", "room", pending=live.pending).deliver()[1] == ()


def test_write_audio_for_every_kind_of_track() -> None:
    ann, cho = RosterEntry("ann", "child", True), RosterEntry("cho", "child", False, "dev")
    live = room(ann, cho, RosterEntry("t", "teacher", True))
    for track_id, kind, owner in (("own", TrackKind.OWN, "ann"), ("dev", TrackKind.SHARED, None), ("tea", TrackKind.TEACHER, None), ("lumi", TrackKind.LUMI, None)):
        live, _ = live.track_started(track_id, kind, owner)
    assert live.holders_of("own") == ("ann",) and live.holders_of("dev") == ("cho",) and live.holders_of("tea") == () and live.holders_of("lumi") == ()
    closed, _ = live.disconnect("ended")
    assert closed.write_audio("own")[1] == (Refused("write_audio", "no child holds this track"),)
    empty, _ = room(ann).track_started("dev2", TrackKind.SHARED)
    assert empty.write_audio("dev2")[1] == (Refused("write_audio", "no child holds this track"),)
