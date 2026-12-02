"""VOX-I4: attribution confidence, never credit another child (006-voice invariants.md, T051).

pt-init: nothing finalized, no binding, no subscription. pt-step: from every state that satisfies J, every input (forged owner tags and
unknown tracks included) leads to a state that satisfies J, and the attribution of the segment is what an oracle written from the text
recomputes from the segment's own evidence. pt-trace: random classes in which children join, leave, share a device and speak over each
other, against a ghost record of who really spoke.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from arkacademy.voice.domain.attribution import Cluster, Diarization, Known, Reason, Source, Unattributed
from arkacademy.voice.domain.connection import Transcript
from arkacademy.voice.domain.room import (
    ObserveSpeech,
    Refused,
    RoomConnection,
    RosterEntry,
    Segment,
    SetSubscriptions,
    TrackKind,
    WriteAudio,
)
from tests.property.voice.room_oracles import (
    check_room_step,
    eligible_ids,
    i4_p,
    i4_s1,
    i4_s3,
    i4_s4,
    i4_s5,
    i4_s6,
    j_room,
)
from tests.property.voice.room_strategies import (
    CHILDREN,
    TAUS,
    TIMES,
    apply,
    attribution_commands,
    build_segment,
    new_room,
    room_states,
    rosters,
)


def segment_of(command: tuple, room: RoomConnection):
    return build_segment(room, command[1]) if command[0] == "finalize" else None


def j4(room: RoomConnection) -> bool:
    return all(f(room) for f in (i4_s1, i4_s3, i4_s4, i4_s5, i4_s6, i4_p))


# --- pt-init ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I4", "pt-init")
def test_the_initial_room_has_attributed_nothing_bound_nothing_and_subscribed_nothing() -> None:
    room = new_room()
    assert j4(room) and j_room(room)
    assert (room.heard, room.finalized, room.pending, room.bindings, room.invitations, room.tracks, room.tau) == ((), frozenset(), (), (), (), (), None)


@pytest.mark.invariant("VOX-I4", "pt-init")
@given(st.integers(0, 5), TAUS, rosters())
def test_an_opened_room_freezes_tau_and_has_no_subscription_and_no_binding(epoch: int, tau: float, roster) -> None:
    room, effects = new_room().opened(epoch, tau, roster)
    assert effects == () and room.tau == tau and room.tracks == () and room.bindings == () and j4(room)
    again, effects = room.opened(epoch + 1, 0.99, ())
    assert (again, effects) == (room, ()) and again.tau == tau


# --- pt-step ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("VOX-I4", "pt-step")
@given(room_states(), attribution_commands)
def test_every_input_preserves_j4_and_attributes_from_the_evidence(state: RoomConnection, command: tuple) -> None:
    assert j_room(state) and j4(state)
    new, effects = apply(state, command)
    assert j_room(new) and j4(new), (state, command, new)
    check_room_step(state, new, effects, command, segment_of(command, state))
    if command[0] == "subscribe" and state.mode.value == "live":
        wanted = {t.track_id for t in new.tracks if t.subscribed}
        assert wanted == {t.track_id for t in new.tracks if _rule_says(t, command[1])}, "subscriptions are exactly the eligible roster's tracks"
        reported = [e for e in effects if isinstance(e, SetSubscriptions)]
        before = {t.track_id for t in state.tracks if t.subscribed}
        assert set(reported[0].subscribe if reported else ()) == wanted - before
        assert set(reported[0].unsubscribe if reported else ()) == before - wanted


def _rule_says(track, roster) -> bool:
    from tests.property.voice.room_oracles import subscribed_rule

    return subscribed_rule(track, roster)


@pytest.mark.invariant("VOX-I4", "pt-step")
@given(room_states(), st.lists(attribution_commands, min_size=1, max_size=5))
def test_a_burst_keeps_every_recorded_attribution_and_never_raises_a_binding(state: RoomConnection, burst: list[tuple]) -> None:
    for command in burst:
        old = state
        state, effects = apply(state, command)
        assert j_room(state) and j4(state)
        check_room_step(old, state, effects, command, segment_of(command, old))
        for uid, record in old.heard:
            assert dict(state.heard)[uid] == record


# --- pt-trace ---------------------------------------------------------------------------------------------------------------

TAU = 0.8


class ClassTrace(RuleBasedStateMachine):
    """Random classes. The ghost record is the world: who really spoke on each track and what the diarizer's clusters are."""

    def __init__(self) -> None:
        super().__init__()
        room, _ = new_room().opened(1, TAU, ())
        self.room = room
        self.roster: dict[str, RosterEntry] = {}
        self.truth: dict[str, set[str]] = {}  # utterance id to the children who really spoke in it
        self.counter = 0

    def _roster(self) -> tuple[RosterEntry, ...]:
        return tuple(self.roster.values())

    def _sync(self) -> None:
        self.room, _ = self.room.subscribe(self._roster())

    @rule(child=st.sampled_from(CHILDREN), device=st.sampled_from([None, None, "dev-1", "dev-2"]), eligible=st.booleans())
    def child_joins_or_changes(self, child: str, device: str | None, eligible: bool) -> None:
        self.roster[child] = RosterEntry(child, "child", eligible, device)
        if device is None:
            self.room, _ = self.room.track_started(f"trk-{child}", TrackKind.OWN, child)
        else:
            self.room, _ = self.room.track_started(device, TrackKind.SHARED)
        self._sync()

    @rule(child=st.sampled_from(CHILDREN))
    def child_leaves(self, child: str) -> None:
        entry = self.roster.pop(child, None)
        if entry is not None and entry.device is None:
            self.room, _ = self.room.track_ended(f"trk-{child}")
        self._sync()

    @rule(child=st.sampled_from(CHILDREN))
    def child_becomes_ineligible(self, child: str) -> None:
        if child in self.roster:
            self.roster[child] = replace(self.roster[child], eligible=False)
            self._sync()

    @rule(child=st.sampled_from(CHILDREN), at=TIMES, length=st.integers(1, 5000))
    def invitation(self, child: str, at: int, length: int) -> None:
        entry = self.roster.get(child)
        if entry is not None and entry.device is not None:
            self.room, _ = self.room.invite(entry.device, child, at, at + length)

    @rule(
        child=st.sampled_from(CHILDREN), sibling_on_track=st.sampled_from([0.0, 0.0, 0.05, 0.35, 0.9]), start=TIMES,
        confidence=st.sampled_from([0.5, 0.9, 1.0]), second=st.booleans(), overlap=st.booleans(),
    )
    def someone_speaks(self, child: str, sibling_on_track: float, start: int, confidence: float, second: bool, overlap: bool) -> None:
        entry = self.roster.get(child)
        if entry is None:
            return
        self.counter += 1
        uid = f"utt-{self.counter}"
        # the world's assumption behind an anchored binding: inside an invitation's response window the invited child is the one who answers
        invited = next((i.participant for i in self.room.invitations if i.from_ms <= start < i.until_ms and self.roster[child].device == i.track_id), None)
        if invited is not None:
            child, entry = invited, self.roster[invited]
        speakers = {child} | ({"sibling"} if sibling_on_track >= 0.3 and entry.device is None else set())
        diarization = None
        track_id = f"trk-{child}" if entry.device is None else entry.device
        if entry.device is not None:
            clusters = [Cluster(f"c-{child}", confidence)]
            if second:
                other = next((c for c in self.roster if c != child and self.roster[c].device == entry.device), "ghost")
                clusters.append(Cluster(f"c-{other}", confidence))
                speakers.add(other)
            diarization = Diarization(tuple(clusters), overlap=overlap)
            if overlap:
                speakers.add("ghost")
        segment = Segment(track_id, start, start + 500, Transcript("brave", (("brave", 0.9),), 0.9, ("en",), 0.0), sibling_on_track, diarization)
        old = self.room
        self.room, effects = old.finalize(segment, uid, start + 500)
        check_room_step(old, self.room, effects, ("finalize", None, uid), segment)
        self.truth[uid] = speakers

    @rule()
    def deliver_and_ack(self) -> None:
        self.room, effects = self.room.deliver()
        for effect in effects:
            if isinstance(effect, ObserveSpeech):
                self.room, _ = self.room.ack(effect.utterance_id)

    @invariant()
    def j_holds(self) -> None:
        assert j_room(self.room) and j4(self.room)

    @invariant()
    def only_the_eligible_are_ever_heard(self) -> None:
        listening = {t.owner for t in self.room.tracks if t.subscribed and t.kind is TrackKind.OWN}
        assert listening <= eligible_ids(self.room.roster)

    @invariant()
    def no_known_credit_to_a_child_who_did_not_speak(self) -> None:
        """The world's reading of P (c): a child who did not speak in an utterance is never credited with it, and an utterance that
        more than one person spoke in is never credited at all."""
        for uid, record in self.room.heard:
            if isinstance(record.attribution, Known):
                assert self.truth[uid] == {record.attribution.participant}, (uid, record)


TestClassTrace = ClassTrace.TestCase
TestClassTrace.pytestmark = [pytest.mark.invariant("VOX-I4", "pt-trace")]


# --- unit -------------------------------------------------------------------------------------------------------------------


def transcript(text: str = "brave") -> Transcript:
    return Transcript(text, ((text, 0.9),), 0.9, ("en",), 0.0)


def classroom(*entries: RosterEntry, tau: float = 0.8) -> RoomConnection:
    room, _ = new_room().opened(1, tau, entries)
    return room


def with_tracks(room: RoomConnection, *tracks: tuple[str, TrackKind, str | None]) -> RoomConnection:
    for track_id, kind, owner in tracks:
        room, _ = room.track_started(track_id, kind, owner)
    return room


def say(room: RoomConnection, track: str, *, p: float = 0.0, diarization: Diarization | None = None, start: int = 0, uid: str = "u1"):
    return room.finalize(Segment(track, start, start + 600, transcript(), p, diarization), uid, start + 600)


ANN = RosterEntry("ann", "child", True)
BEN = RosterEntry("ben", "child", True)
CHO = RosterEntry("cho", "child", True, "dev-1")
DAE = RosterEntry("dae", "child", True, "dev-1")


@pytest.mark.invariant("VOX-I4", "unit")
def test_an_own_device_track_is_known_to_its_owner_with_a_confidence_below_one() -> None:
    room = with_tracks(classroom(ANN, BEN), ("trk-ann", TrackKind.OWN, "ann"))
    room, effects = say(room, "trk-ann")
    assert effects == () and room.heard[0][1].attribution == Known("ann", Source.TRACK, 0.9) and room.heard[0][1].tau == 0.8
    _, delivered = room.deliver()
    assert delivered[0] == ObserveSpeech("u1", 1, Known("ann", Source.TRACK, 0.9), 0.8, "child", 600, "brave", 600)


@pytest.mark.invariant("VOX-I4", "unit")
def test_a_siblings_voice_on_a_childs_own_track_lowers_the_confidence_below_tau() -> None:
    room = with_tracks(classroom(ANN, BEN), ("trk-ann", TrackKind.OWN, "ann"))
    quiet, _ = say(room, "trk-ann", p=0.1, uid="a")  # 1 - 0.1 = 0.9, the track's ceiling: still known
    assert quiet.heard[0][1].attribution == Known("ann", Source.TRACK, 0.9)
    just_at, _ = say(room, "trk-ann", p=0.2, uid="b")  # 0.8 = tau: known
    assert just_at.heard[0][1].attribution == Known("ann", Source.TRACK, 0.8)
    below, _ = say(room, "trk-ann", p=0.25, uid="c")  # 0.75 < tau: unattributed, and the words are not kept
    assert below.heard[0][1].attribution == Unattributed(Reason.LOW_CONFIDENCE)
    assert below.pending[0].text is None and below.pending[0].kind == "unknown"


@pytest.mark.invariant("VOX-I4", "unit")
def test_the_threshold_is_the_classs_and_is_recorded_on_the_utterance() -> None:
    strict = with_tracks(classroom(ANN, tau=0.95), ("trk-ann", TrackKind.OWN, "ann"))
    room, _ = say(strict, "trk-ann")  # the ceiling 0.9 is below 0.95: nobody is ever known on an own track
    assert room.heard[0][1].attribution == Unattributed(Reason.LOW_CONFIDENCE) and room.heard[0][1].tau == 0.95


@pytest.mark.invariant("VOX-I4", "unit")
def test_two_children_at_once_on_one_microphone_credit_nobody() -> None:
    room = with_tracks(classroom(CHO, DAE), ("dev-1", TrackKind.SHARED, None))
    two = Diarization((Cluster("c1", 0.9), Cluster("c2", 0.9)))
    room, _ = say(room, "dev-1", diarization=two)
    assert room.heard[0][1].attribution == Unattributed(Reason.OVERLAP) and room.pending[0].text is None
    flagged = Diarization((Cluster("c1", 0.9),), overlap=True)
    room, _ = say(room, "dev-1", diarization=flagged, uid="u2")
    assert room.heard[1][1].attribution == Unattributed(Reason.OVERLAP)


@pytest.mark.invariant("VOX-I4", "unit")
def test_a_shared_track_is_never_known_by_the_track_rule_and_degrades_to_unattributed() -> None:
    room = with_tracks(classroom(CHO, DAE), ("dev-1", TrackKind.SHARED, None))
    for uid, diarization, reason in (
        ("a", None, Reason.MIXED_TRACK_UNBOUND),  # the diarizer failed or was not asked
        ("b", Diarization((Cluster("c1", 0.9),)), Reason.MIXED_TRACK_UNBOUND),  # a cluster nobody bound
        ("c", Diarization(()), Reason.UNKNOWN_SPEAKER),
        ("d", Diarization((Cluster(None, 0.9),)), Reason.UNKNOWN_SPEAKER),
    ):
        room, _ = say(room, "dev-1", diarization=diarization, uid=uid)
        assert room.heard[-1][1].attribution == Unattributed(reason), uid


@pytest.mark.invariant("VOX-I4", "unit")
def test_a_binding_is_made_only_by_the_answer_to_an_invitation_and_the_confidence_is_the_minimum_of_the_evidence() -> None:
    room = with_tracks(classroom(CHO, DAE), ("dev-1", TrackKind.SHARED, None))
    room, effects = room.invite("dev-1", "cho", 1000, 4000)
    assert effects == ()
    one = Diarization((Cluster("c3", 0.92),))
    early, _ = say(room, "dev-1", diarization=one, start=500, uid="early")  # before the response window: not anchored
    assert early.bindings == () and early.heard[0][1].attribution == Unattributed(Reason.MIXED_TRACK_UNBOUND)
    room, _ = say(room, "dev-1", diarization=one, start=1200, uid="a")  # anchored
    assert room.bindings == (room.bindings[0],) and room.bindings[0].participant == "cho" and room.bindings[0].confidence == 0.85
    assert room.heard[0][1].attribution == Known("cho", Source.DIARIZATION, 0.85) and room.invitations == ()
    later, _ = say(room, "dev-1", diarization=Diarization((Cluster("c3", 0.99),)), start=6000, uid="b")  # unanchored: no raise
    assert later.bindings == room.bindings and later.heard[1][1].attribution == Known("cho", Source.DIARIZATION, 0.85)
    weak, _ = say(room, "dev-1", diarization=Diarization((Cluster("c3", 0.7),)), start=7000, uid="c")
    assert weak.heard[1][1].attribution == Unattributed(Reason.LOW_CONFIDENCE) and weak.bindings == room.bindings


@pytest.mark.invariant("VOX-I4", "unit")
def test_a_binding_below_tau_is_never_upgraded_by_the_diarizers_confidence() -> None:
    """The CTI: cluster c3 at 0.92 bound to a child from an answer at 0.55; the minimum is 0.55 < tau, so nobody is credited."""
    room = with_tracks(classroom(CHO, DAE), ("dev-1", TrackKind.SHARED, None))
    room, _ = room.invite("dev-1", "cho", 0, 5000)
    room, _ = say(room, "dev-1", diarization=Diarization((Cluster("c3", 0.55),)), start=100, uid="a")
    assert room.bindings[0].confidence == 0.55 and room.heard[0][1].attribution == Unattributed(Reason.LOW_CONFIDENCE)
    room, _ = say(room, "dev-1", diarization=Diarization((Cluster("c3", 0.92),)), start=9000, uid="b")
    assert room.heard[1][1].attribution == Unattributed(Reason.LOW_CONFIDENCE)


@pytest.mark.invariant("VOX-I4", "unit")
def test_an_invitation_for_a_child_who_is_not_at_the_device_is_refused() -> None:
    room = with_tracks(classroom(ANN, CHO), ("dev-1", TrackKind.SHARED, None), ("trk-ann", TrackKind.OWN, "ann"))
    assert room.invite("dev-1", "ann", 0, 10)[1] == (Refused("invite", "not a child at that device"),)
    assert room.invite("dev-1", "stranger", 0, 10)[1] == (Refused("invite", "not a child at that device"),)
    assert room.invite("trk-ann", "ann", 0, 10)[1] == (Refused("invite", "no subscribed shared track"),)
    assert room.invite("nope", "cho", 0, 10)[1] == (Refused("invite", "no subscribed shared track"),)
    unseated = with_tracks(classroom(CHO, RosterEntry("dae", "child", False, "dev-1")), ("dev-1", TrackKind.SHARED, None))
    assert unseated.invite("dev-1", "cho", 0, 10)[1] == (Refused("invite", "no subscribed shared track"),)  # a device with an ineligible child


@pytest.mark.invariant("VOX-I4", "unit")
def test_an_answer_that_contradicts_a_binding_unbinds_it_and_credits_nobody() -> None:
    room = with_tracks(classroom(CHO, DAE), ("dev-1", TrackKind.SHARED, None))
    one = Diarization((Cluster("c3", 0.92),))
    room, _ = room.invite("dev-1", "cho", 0, 1000)
    room, _ = say(room, "dev-1", diarization=one, start=10, uid="a")
    room, _ = room.invite("dev-1", "dae", 5000, 8000)  # the same cluster answers the invitation of the other child
    room, _ = say(room, "dev-1", diarization=one, start=5100, uid="b")
    assert room.bindings == () and room.heard[1][1].attribution == Unattributed(Reason.MIXED_TRACK_UNBOUND)


@pytest.mark.invariant("VOX-I4", "unit")
def test_a_binding_is_dropped_when_its_child_stops_being_eligible_and_at_close() -> None:
    room = with_tracks(classroom(CHO, DAE), ("dev-1", TrackKind.SHARED, None))
    room, _ = room.invite("dev-1", "cho", 0, 1000)
    room, _ = say(room, "dev-1", diarization=Diarization((Cluster("c3", 0.92),)), start=10)
    assert len(room.bindings) == 1
    closed, _ = room.disconnect("ended")
    assert closed.bindings == () and closed.invitations == () and closed.tracks == ()
    gone, effects = room.subscribe((CHO, replace(DAE, eligible=False)))  # one child at the device is no longer eligible
    assert gone.bindings == () and gone.tracks[0].subscribed is False and effects == (SetSubscriptions((), ("dev-1",)),)


@pytest.mark.invariant("VOX-I4", "unit")
def test_an_ineligible_or_unknown_participants_track_is_not_subscribed_and_makes_no_utterance() -> None:
    room = classroom(ANN, RosterEntry("ben", "child", False))
    room, effects = room.track_started("trk-ann", TrackKind.OWN, "ann")
    assert effects == (SetSubscriptions(("trk-ann",), ()),)
    room, effects = room.track_started("trk-ben", TrackKind.OWN, "ben")
    assert effects == () and room.track("trk-ben").subscribed is False
    room, effects = room.track_started("trk-zed", TrackKind.OWN, "stranger")
    assert room.track("trk-zed").subscribed is False
    for track in ("trk-ben", "trk-zed", "trk-nowhere"):
        after, effects = say(room, track)
        assert after == room and effects == (Refused("finalize", "no subscribed track"),)
    back, effects = room.subscribe((ANN, BEN))  # the runner says ben is eligible now
    assert effects == (SetSubscriptions(("trk-ben",), ()),) and back.track("trk-ben").subscribed


@pytest.mark.invariant("VOX-I4", "unit")
def test_an_own_track_has_exactly_one_owner_and_a_shared_one_has_none() -> None:
    room = classroom(ANN)
    assert room.track_started("t", TrackKind.OWN, None)[1] == (Refused("track_started", "an own track has one owner"),)
    assert room.track_started("t", TrackKind.OWN, "")[1] == (Refused("track_started", "an own track has one owner"),)
    shared, _ = room.track_started("dev-9", TrackKind.SHARED, "ann")  # a forged owner tag on a shared track is dropped
    assert shared.track("dev-9").owner is None
    again, effects = shared.track_started("dev-9", TrackKind.OWN, "ann")  # a participant cannot take over an existing track
    assert (again, effects) == (shared, (Refused("track_started", "the track exists"),))


@pytest.mark.invariant("VOX-I4", "unit")
def test_the_attribution_is_assigned_once_and_a_redelivery_changes_nothing() -> None:
    room = with_tracks(classroom(ANN), ("trk-ann", TrackKind.OWN, "ann"))
    room, _ = say(room, "trk-ann", uid="u1")
    again, effects = say(room, "trk-ann", p=0.9, uid="u1")  # the same id with worse evidence: refused, nothing overwritten
    assert again == room and effects == (Refused("finalize", "utterance id already assigned"),)
    first, delivered = room.deliver()
    second, redelivered = first.deliver()
    assert delivered == redelivered and second == room  # retried until acknowledged
    acked, _ = room.ack("u1")
    assert acked.pending == () and acked.heard == room.heard and acked.deliver() == (acked, ())


@pytest.mark.invariant("VOX-I4", "unit")
def test_a_teacher_track_makes_no_utterance_and_lumis_track_is_never_subscribed() -> None:
    room = classroom(ANN, RosterEntry("teacher-1", "teacher", True))
    room, _ = room.track_started("trk-teacher", TrackKind.TEACHER)
    room, effects = room.track_started("trk-lumi", TrackKind.LUMI)
    assert effects == () and room.track("trk-teacher").subscribed and not room.track("trk-lumi").subscribed
    assert say(room, "trk-teacher")[1] == (Refused("finalize", "no speech from this track"),)
    assert say(room, "trk-lumi")[1] == (Refused("finalize", "no subscribed track"),)


@pytest.mark.invariant("VOX-I4", "unit")
def test_room_audio_holders_come_from_the_roster_not_from_the_attribution() -> None:
    room = with_tracks(
        classroom(ANN, DAE, CHO, RosterEntry("eli", "child", False, "dev-1")),
        ("trk-ann", TrackKind.OWN, "ann"), ("dev-1", TrackKind.SHARED, None),
    )
    assert room.write_audio("trk-ann")[1] == (WriteAudio("trk-ann", ("ann",)),)
    assert room.write_audio("dev-1")[1] == (WriteAudio("dev-1", ("cho", "dae", "eli")),)  # ascending, the ineligible one included
    assert room.holders_of("trk-nowhere") == ()
