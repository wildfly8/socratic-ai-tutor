"""What each event does to the state, one event at a time (specs/011-facilitation data-model.md §7): `evolve` sets what the event says
and nothing else."""

from __future__ import annotations

from dataclasses import replace

from arkacademy.facilitation.domain import (
    FloorKind,
    Known,
    MoveKind,
    RoomMode,
    TeacherAction,
    TeacherActionKind,
    Unattributed,
    evolve,
)
from arkacademy.facilitation.domain.events import (
    BreakoutClosed,
    BreakoutOpened,
    ChildAdmitted,
    ChildCredited,
    ChildReleased,
    ClassEnded,
    ClassResumed,
    DriftCleared,
    DriftEased,
    DriftSignalled,
    EligibilityChanged,
    FloorFreed,
    FloorYielded,
    HandedBack,
    LadderStepped,
    LumiSpeechEnded,
    ParticipantRemoved,
    PhaseAdvanced,
    PhaseEntered,
    SafetyHoldRaised,
    SpeechObserved,
    TeacherAcknowledged,
    TeacherCommandApplied,
    TurnEnded,
)
from arkacademy.facilitation.domain.state import Ladder, Ledger
from arkacademy.facilitation.domain.values import (
    AdvanceCause,
    AttributionSource,
    BreakoutCloseReason,
    ClassStatus,
    DriftKind,
    EndReason,
    Facet,
    Facets,
    HandBackCause,
    ReleaseCause,
    RemoveReason,
    SpeakerKind,
    SpeechOutcome,
    TurnOutcome,
    UnattributedReason,
    YieldCause,
    child,
    lumi,
)
from arkacademy.shared.childdata import Nickname, RedactedText
from tests.property.facilitation.factories import Class, at, running


def with_room(c: Class, room: str = "main", **fields: object):  # type: ignore[no-untyped-def]
    r = replace(c.s.rooms[room], **fields)
    return replace(c.s, rooms={**c.s.rooms, room: r})


def known(p: str, conf: float = 0.9) -> Known:
    return Known(p, AttributionSource.TRACK, conf)


def test_an_admission_adds_the_child_to_the_roster_the_room_and_the_ledger() -> None:
    c = running(1)
    s = evolve(c.s, ChildAdmitted("a", at(9), "c7", Nickname("Kid7"), "main", Facets(True, True, True), 4))
    assert s.participants["c7"].epoch_at_join == 4 and s.participants["c7"].eligible
    assert "c7" in s.rooms["main"].members and s.rooms["main"].ledger["c7"] == Ledger()


def test_an_eligibility_change_that_makes_the_child_invitable_again_resets_the_wait_and_the_release() -> None:
    c = running(2)
    s = with_room(c, ledger={"c1": Ledger(turns=3, invites=4, declines=2, wait=5, released=True), "c2": Ledger(wait=2)})
    s = evolve(s, EligibilityChanged("e", at(1), "c1", Facet.CONSENT, False, "revoked"))
    assert s.rooms["main"].ledger["c1"].released and s.rooms["main"].ledger["c1"].wait == 5  # losing eligibility touches no ledger
    s = evolve(s, EligibilityChanged("f", at(2), "c1", Facet.CONSENT, True, "restored"))
    assert s.rooms["main"].ledger["c1"] == Ledger(turns=3, invites=4, declines=0, wait=0, released=False)
    assert s.rooms["main"].ledger["c2"].wait == 2
    t = evolve(s, EligibilityChanged("g", at(3), "c1", Facet.OPTED_OUT, True, "opted out"))
    assert not t.participants["c1"].eligible and t.rooms["main"].ledger["c1"].invites == 4


def test_a_removal_takes_the_child_out_of_every_room_and_every_pointer() -> None:
    c = running(3)
    s = with_room(c, last_invitee="c1", directed="c1", echo_due=("c1", "u"), floor=child("c2"))
    s = evolve(s, ParticipantRemoved("r", at(1), "c1", RemoveReason.LEFT))
    r = s.rooms["main"]
    assert "c1" not in s.participants and "c1" not in r.members and "c1" not in r.ledger
    assert r.last_invitee is None and r.directed is None and r.echo_due is None and r.floor == child("c2")
    s2 = evolve(with_room(c, last_invitee="c2", directed="c3", echo_due=("c3", "u")), ParticipantRemoved("r", at(1), "c1", RemoveReason.LEFT))
    r2 = s2.rooms["main"]
    assert r2.last_invitee == "c2" and r2.directed == "c3" and r2.echo_due == ("c3", "u")


def test_a_phase_that_is_an_activity_lifts_every_release_and_the_others_do_not() -> None:
    c = running(2)
    s = with_room(c, ledger={"c1": Ledger(declines=2, wait=3, released=True), "c2": Ledger()}, script_pos=2, directed="c2", intro_due=False)
    review = evolve(s, PhaseAdvanced("p", at(5), 0, 3, AdvanceCause.TIMER))  # the review: no lift
    assert review.rooms["main"].ledger["c1"].released and review.cursor == 3 and review.phase_start == at(5)
    assert review.rooms["main"].intro_due and review.rooms["main"].script_pos == 0 and review.rooms["main"].directed is None
    act = evolve(s, PhaseAdvanced("p", at(6), 0, 1, AdvanceCause.SKIP))
    assert act.rooms["main"].ledger["c1"] == Ledger()
    entered = evolve(s, PhaseEntered("p", at(7), 1))
    assert entered.cursor == 1 and entered.rooms["main"].ledger["c1"] == Ledger() and entered.phase_start == at(7)


def test_a_breakout_takes_its_members_from_main_and_gives_them_back_with_fresh_ledgers_and_a_cue() -> None:
    c = running(4)
    s = with_room(c, ledger={p: Ledger(wait=2, invites=1) for p in ("c1", "c2", "c3", "c4")}, last_invitee="c1", directed="c2")
    s = evolve(s, BreakoutOpened("b", at(3), "b1", ("c1", "c2")))
    main, b1 = s.rooms["main"], s.rooms["b1"]
    assert main.members == {"c3", "c4"} and set(main.ledger) == {"c3", "c4"} and main.last_invitee is None and main.directed is None
    assert b1.members == {"c1", "c2"} and b1.ledger == {"c1": Ledger(), "c2": Ledger()} and b1.intro_due and b1.kind == "breakout"
    assert b1.deadline == at(23) and b1.floor.kind is FloorKind.FREE and b1.mode is RoomMode.LIVE
    back = evolve(s, BreakoutClosed("b", at(9), "b1", BreakoutCloseReason.TEACHER))
    assert "b1" not in back.rooms and back.rooms["main"].members == {"c1", "c2", "c3", "c4"} and back.rooms["main"].cue_due
    assert back.rooms["main"].ledger["c1"] == Ledger() and back.rooms["main"].ledger["c3"].wait == 2
    kept = evolve(with_room(c, last_invitee="c3"), BreakoutOpened("b", at(3), "b1", ("c1",)))
    assert kept.rooms["main"].last_invitee == "c3"


def test_speech_is_recorded_once_and_the_room_remembers_that_somebody_spoke() -> None:
    c = running(2)
    s = with_room(c, silent_since=at(1))
    e = SpeechObserved("o", at(4), "main", "u1", known("c1"), SpeakerKind.CHILD, 500, RedactedText("hi"), 0.8, True)
    s = evolve(s, e)
    h = s.heard["u1"]
    assert h.room == "main" and h.attribution == known("c1") and h.duration_ms == 500 and h.at == at(4) and h.off_topic and h.tau == 0.8
    assert s.rooms["main"].silent_since is None and s.rooms["main"].labels == (True,)
    twice = evolve(s, replace(e, cmd_id="o2", text=RedactedText("changed"), attribution=known("c2", 1.0)))
    assert twice.heard["u1"] == h and twice.rooms["main"].labels == (True,)  # write-once
    unattributed = evolve(s, SpeechObserved("o3", at(5), "main", "u2", Unattributed(UnattributedReason.OVERLAP), SpeakerKind.CHILD, 1, None, 0.8))
    assert unattributed.rooms["main"].labels == (True,)  # an unattributed utterance's label is not kept


def test_the_labels_a_room_keeps_are_bounded() -> None:
    c = running(1)
    s = c.s
    for i in range(40):
        s = evolve(s, SpeechObserved(f"o{i}", at(i), "main", f"u{i}", known("c1"), SpeakerKind.CHILD, 1, None, 0.8, i % 2 == 0))
    assert len(s.rooms["main"].labels) == 32 and s.rooms["main"].labels[-1] is False


def test_a_teacher_utterance_takes_the_floor_a_volunteer_takes_it_and_lifts_the_release() -> None:
    c = running(2)
    teacher = evolve(c.s, SpeechObserved("t", at(4), "main", "ut", Unattributed(UnattributedReason.UNKNOWN_SPEAKER), SpeakerKind.TEACHER, 1, None, 0.8))
    r = teacher.rooms["main"]
    assert r.floor.kind is FloorKind.TEACHER and r.since == at(4) and r.deadline == at(7)
    s = with_room(c, ledger={"c1": Ledger(declines=2, wait=4, released=True), "c2": Ledger(wait=1)})
    v = evolve(s, SpeechObserved("v", at(4), "main", "uv", known("c1"), SpeakerKind.CHILD, 1, None, 0.8))
    assert v.rooms["main"].floor == child("c1") and v.rooms["main"].deadline == at(12)
    assert v.rooms["main"].ledger["c1"] == Ledger() and v.rooms["main"].ledger["c2"].wait == 1
    busy = with_room(c, floor=child("c2"))
    assert evolve(busy, SpeechObserved("v", at(4), "main", "uv", known("c1"), SpeakerKind.CHILD, 1, None, 0.8)).rooms["main"].floor == child("c2")
    paused = with_room(c, mode=RoomMode.PAUSED)
    assert evolve(paused, SpeechObserved("v", at(4), "main", "uv", known("c1"), SpeakerKind.CHILD, 1, None, 0.8)).rooms["main"].floor.kind is FloorKind.FREE
    speaking = with_room(c, floor=lumi("m"), speaking="m")
    assert evolve(speaking, SpeechObserved("t", at(4), "main", "ut", Unattributed(UnattributedReason.OVERLAP), SpeakerKind.TEACHER, 1, None, 0.8)
                  ).rooms["main"].floor == lumi("m")
    guest = evolve(c.s, SpeechObserved("g", at(4), "main", "ug", known("guest-1"), SpeakerKind.CHILD, 1, None, 0.8))
    assert guest.rooms["main"].floor.kind is FloorKind.FREE  # nobody on the roster takes the floor


def test_a_committed_move_takes_the_floor_and_each_kind_updates_what_it_should() -> None:
    c = running(3)
    c.say()  # the introduction
    s = c.s
    assert not s.rooms["main"].intro_due and s.rooms["main"].recent == (MoveKind.PHASE_INTRO,) and s.rooms["main"].script_pos == 0
    c.say()
    r = c.s.rooms["main"]
    assert r.script_pos == 1 and r.recent == (MoveKind.PHASE_INTRO, MoveKind.PROMPT_ROOM)
    for _ in range(4):
        c.say()
    assert c.s.rooms["main"].recent == (MoveKind.CALL_AND_RESPONSE, MoveKind.PROMPT_ROOM, MoveKind.CALL_AND_RESPONSE, MoveKind.PROMPT_ROOM)
    c.resume_class()
    c.commit()
    r = c.s.rooms["main"]
    assert r.floor.kind is FloorKind.LUMI and r.speaking == r.floor.ref and r.speaking_kind is MoveKind.RESUME_CUE and not r.cue_due
    assert r.deadline == r.since + (at(20) - at(0)) and r.speaking_to is None and r.last_action == r.since


def test_an_invitation_moves_the_waits_and_a_directed_one_moves_nobody_elses() -> None:
    c = running(4)
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.say()
    c.commit()
    r = c.s.rooms["main"]
    assert r.round == 1 and r.last_invitee == "c1" and r.ledger["c1"].invites == 1
    assert (r.ledger["c1"].wait, r.ledger["c2"].wait, r.ledger["c3"].wait, r.ledger["c4"].wait) == (0, 1, 1, 1)
    c.end_speech()
    c.advance(9)
    c.tick("main")
    c.teacher(TeacherActionKind.INVITE_CHILD, room="main", child="c3")
    assert c.s.rooms["main"].directed == "c3"
    c.commit()
    d = c.s.rooms["main"]
    assert d.round == 1 and d.last_invitee == "c3" and d.directed is None and d.ledger["c3"].wait == 0 and d.ledger["c3"].invites == 1
    assert (d.ledger["c1"].wait, d.ledger["c2"].wait, d.ledger["c4"].wait) == (0, 1, 1)


def test_a_rung_is_said_when_its_move_is_committed_and_its_window_runs_from_then() -> None:
    c = running(2)
    c.say()
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    assert c.s.rooms["main"].ladder == Ladder(1, at(0), False, None)
    c.advance(7)
    c.commit()
    assert c.s.rooms["main"].ladder == Ladder(1, at(7), True, None)
    stepped = evolve(c.s, LadderStepped("l", at(30), "main", 2))
    assert stepped.rooms["main"].ladder == Ladder(2, at(30), False, None)


def test_the_end_of_a_speech_and_a_yield_free_the_floor_only_for_that_move() -> None:
    c = running(2)
    c.commit()
    m = c.s.rooms["main"].floor.ref
    assert m is not None
    other = evolve(c.s, LumiSpeechEnded("x", at(3), "main", "someone-else", SpeechOutcome.COMPLETED))
    assert other.rooms["main"].floor == lumi(m)
    other = evolve(c.s, FloorYielded("x", at(3), "main", "someone-else", YieldCause.CRASH))
    assert other.rooms["main"].floor == lumi(m)
    ended = evolve(c.s, LumiSpeechEnded("x", at(3), "main", m, SpeechOutcome.COMPLETED)).rooms["main"]
    assert ended.floor.kind is FloorKind.FREE and ended.since == at(3) and ended.speaking is None and ended.speaking_kind is None
    assert ended.deadline == at(23) and ended.speaking_to is None
    yielded = evolve(c.s, FloorYielded("x", at(4), "main", m, YieldCause.TEACHER)).rooms["main"]
    assert yielded.floor.kind is FloorKind.FREE and yielded.since == at(4) and yielded.silent_since is None


def test_silence_starts_when_a_prompt_ends_and_not_for_a_wait_cue() -> None:
    c = running(2)
    c.say()  # the introduction
    assert c.s.rooms["main"].silent_since is None
    c.say()  # a prompt
    assert c.s.rooms["main"].silent_since == at(0)
    c.advance(5)
    c.say()  # the call and response is a prompt too, but the silence started earlier
    assert c.s.rooms["main"].silent_since == at(0)


def test_the_teachers_floor_lapses_but_not_in_a_taken_over_room() -> None:
    c = running(2)
    teacher = with_room(c, floor=replace(c.s.rooms["main"].floor, kind=FloorKind.TEACHER))
    assert evolve(teacher, FloorFreed("f", at(5), "main")).rooms["main"].floor.kind is FloorKind.FREE
    held = with_room(c, floor=replace(c.s.rooms["main"].floor, kind=FloorKind.TEACHER), mode=RoomMode.TAKEN_OVER)
    assert evolve(held, FloorFreed("f", at(5), "main")).rooms["main"].floor.kind is FloorKind.TEACHER
    assert evolve(c.s, FloorFreed("f", at(5), "main")).rooms["main"].since == c.s.rooms["main"].since


def test_a_turn_ends_with_the_ledger_the_outcome_says() -> None:
    c = running(2)
    s = with_room(c, floor=child("c1"), ledger={"c1": Ledger(declines=1), "c2": Ledger(declines=1)})
    for outcome, declines, floor in ((TurnOutcome.SPOKE, 0, FloorKind.FREE), (TurnOutcome.DECLINED, 2, FloorKind.FREE),
                                      (TurnOutcome.TIMED_OUT, 2, FloorKind.FREE), (TurnOutcome.PREEMPTED, 1, FloorKind.FREE),
                                      (TurnOutcome.INTERRUPTED, 1, FloorKind.FREE)):
        r = evolve(s, TurnEnded("t", at(3), "main", "c1", outcome)).rooms["main"]
        assert r.ledger["c1"].declines == declines and r.floor.kind is floor and r.ledger["c2"].declines == 1, outcome
    elsewhere = evolve(s, TurnEnded("t", at(3), "main", "c2", TurnOutcome.TIMED_OUT)).rooms["main"]
    assert elsewhere.floor == child("c1") and elsewhere.ledger["c2"].declines == 2


def test_a_credit_counts_the_turn_remembers_the_utterance_and_offers_an_echo() -> None:
    c = running(2)
    s = c.s
    for i in range(34):
        s = evolve(s, ChildCredited(f"c{i}", at(i), "main", "c1", f"u{i}", known("c1"), 0.8))
    r = s.rooms["main"]
    assert r.ledger["c1"].turns == 34 and r.echo_due == ("c1", "u33") and len(r.credits) == 32 and "u5" in s.credited and "u33" in s.credited
    released = evolve(s, ChildReleased("r", at(40), "main", "c1", ReleaseCause.SAFETY))
    assert released.rooms["main"].ledger["c1"].released and not s.rooms["main"].ledger["c1"].released


def test_each_teacher_command_does_what_it_says_to_the_rooms_it_names() -> None:
    c = running(2)
    c.teacher(TeacherActionKind.SKIP)
    c.teacher(TeacherActionKind.SKIP)
    from arkacademy.facilitation.domain import OpenBreakout

    c.ok(OpenBreakout(c.cid(), 1, at(c.t), "b1", ("c1",)))
    c.advance(1)

    def applied(s, kind, **kw):  # type: ignore[no-untyped-def]
        return evolve(s, TeacherCommandApplied("tc", at(c.t), "teacher-synthetic-1", TeacherAction(kind, **kw)))

    paused = applied(c.s, TeacherActionKind.PAUSE, room="b1")
    assert paused.rooms["b1"].mode is RoomMode.PAUSED and paused.rooms["main"].mode is RoomMode.LIVE and paused.tseq == paused.version
    everything = applied(c.s, TeacherActionKind.PAUSE)
    assert {r.mode for r in everything.rooms.values()} == {RoomMode.PAUSED} and all(r.deadline is None for r in everything.rooms.values())
    resumed = applied(everything, TeacherActionKind.RESUME, room="main")
    assert resumed.rooms["main"].mode is RoomMode.LIVE and resumed.rooms["b1"].mode is RoomMode.PAUSED and resumed.rooms["main"].cue_due
    over = applied(c.s, TeacherActionKind.TAKE_OVER, room="b1")
    assert over.rooms["b1"].mode is RoomMode.TAKEN_OVER and over.rooms["b1"].floor.kind is FloorKind.TEACHER and over.rooms["b1"].deadline is None
    assert applied(over, TeacherActionKind.RESUME).rooms["b1"].mode is RoomMode.TAKEN_OVER  # only a release ends a take-over
    released = applied(over, TeacherActionKind.RELEASE, room="b1")
    assert released.rooms["b1"].mode is RoomMode.LIVE and released.rooms["b1"].floor.kind is FloorKind.FREE and released.rooms["b1"].cue_due
    invited = applied(c.s, TeacherActionKind.INVITE_CHILD, room="b1", child="c1")
    assert invited.rooms["b1"].directed == "c1" and invited.rooms["main"].directed is None
    ack = evolve(c.s, TeacherAcknowledged("a", at(50), "teacher-synthetic-1"))
    assert ack.teachers["teacher-synthetic-1"].last_ack_at == at(50)
    ack2 = applied(c.s, TeacherActionKind.ACKNOWLEDGE_BREAKOUT)
    assert ack2.teachers["teacher-synthetic-1"].last_ack_at == at(c.t)
    skip = applied(c.s, TeacherActionKind.SKIP)
    assert skip.tseq == skip.version and skip.cursor == c.s.cursor and skip.rooms == c.s.rooms
    assert TeacherAction(TeacherActionKind.CUE).cue is None


def test_resume_clears_the_ladder_the_hold_and_the_cooldown_of_a_room_that_comes_back() -> None:
    c = running(2)
    c.say()
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    c.hold("main", "c1", "u")
    held = c.s.rooms["main"]
    assert held.mode is RoomMode.SAFETY_HOLD and held.hold is not None and held.ladder is not None
    c.teacher(TeacherActionKind.RESUME)
    r = c.s.rooms["main"]
    assert r.mode is RoomMode.LIVE and r.ladder is None and r.drift == {} and r.hold is None and r.safe_pending is None and r.cleared_at is None
    assert r.cue_due and r.floor.kind is FloorKind.FREE and r.deadline == r.since + (at(20) - at(0))


def test_signals_ease_clear_and_step_and_a_hand_back_ends_the_episode() -> None:
    c = running(2)
    s = evolve(c.s, DriftSignalled("d", at(5), "main", DriftKind.SILENCE))
    assert s.rooms["main"].ladder == Ladder(1, at(5)) and s.rooms["main"].drift == {DriftKind.SILENCE: at(5)}
    s = evolve(s, DriftSignalled("d2", at(6), "main", DriftKind.OVERRUN))
    assert s.rooms["main"].ladder == Ladder(1, at(5)) and set(s.rooms["main"].drift) == {DriftKind.SILENCE, DriftKind.OVERRUN}
    eased = evolve(s, DriftEased("e", at(7), "main", True))
    assert eased.rooms["main"].ladder == Ladder(1, at(5), False, at(7))
    assert evolve(eased, DriftEased("e2", at(8), "main", False)).rooms["main"].ladder == Ladder(1, at(5))
    back = evolve(eased, DriftSignalled("d3", at(9), "main", DriftKind.OFF_TOPIC))
    assert back.rooms["main"].ladder == Ladder(1, at(5), False, None)
    cleared = evolve(eased, DriftCleared("c", at(70), "main")).rooms["main"]
    assert cleared.ladder is None and cleared.drift == {} and cleared.cleared_at == at(70)
    assert evolve(c.s, DriftEased("e", at(7), "main", True)).rooms["main"].ladder is None
    handed = evolve(s, HandedBack("h", at(9), "main", 4, HandBackCause.LADDER)).rooms["main"]
    assert handed.mode is RoomMode.HANDED_BACK and handed.ladder is None and handed.drift == {} and handed.deadline is None
    assert handed.cleared_at is None


def test_a_safety_hold_sets_the_mode_the_hold_and_what_is_owed_but_never_ends_a_take_over() -> None:
    c = running(2)
    raised = SafetyHoldRaised("s", at(5), "main", "cat", "u", Unattributed(UnattributedReason.OVERLAP), "grp.safe.pause")
    r = evolve(c.s, raised).rooms["main"]
    assert r.mode is RoomMode.SAFETY_HOLD and r.hold is not None and r.hold.cause == "cat" and r.hold.utterance == "u"
    assert r.safe_pending == "grp.safe.pause" and r.deadline is None
    over = with_room(c, mode=RoomMode.TAKEN_OVER, floor=replace(c.s.rooms["main"].floor, kind=FloorKind.TEACHER))
    r2 = evolve(over, replace(raised, script=None)).rooms["main"]
    assert r2.mode is RoomMode.TAKEN_OVER and r2.hold is not None and r2.safe_pending is None


def test_a_resume_bumps_the_epoch_frees_a_teachers_hold_and_asks_for_a_cue_in_live_rooms_only() -> None:
    c = running(2)
    s = with_room(c, floor=replace(c.s.rooms["main"].floor, kind=FloorKind.TEACHER))
    s = evolve(s, ClassResumed("r", at(30), 2, "conn", ()))
    r = s.rooms["main"]
    assert s.epoch == 2 and r.floor.kind is FloorKind.FREE and r.since == at(30) and r.deadline == at(50) and r.cue_due
    paused = with_room(c, mode=RoomMode.PAUSED)
    p = evolve(paused, ClassResumed("r", at(30), 2, "conn", ())).rooms["main"]
    assert p.mode is RoomMode.PAUSED and not p.cue_due and p.since == paused.rooms["main"].since


def test_the_end_of_a_class_stops_every_timer_and_records_why() -> None:
    c = running(2)
    s = evolve(c.s, ClassEnded("e", at(9), EndReason.TEACHER_ENDED))
    assert s.status is ClassStatus.ENDED and s.end_reason is EndReason.TEACHER_ENDED and all(r.deadline is None for r in s.rooms.values())
