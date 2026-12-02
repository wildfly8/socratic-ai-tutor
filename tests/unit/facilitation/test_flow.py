"""A class from open to end, example by example (specs/011-facilitation spec.md section 3; FAC-I1 to FAC-I6 unit evidence)."""

from __future__ import annotations

from arkacademy.facilitation.domain import (
    ClassStatus,
    FloorKind,
    GroupParams,
    MoveKind,
    RoomMode,
    TeacherActionKind,
    eligible,
    invitables,
    next_invitee,
)
from arkacademy.facilitation.domain.events import (
    ChildCredited,
    ChildReleased,
    ClassEnded,
    ClosingEntered,
    DriftCleared,
    DriftSignalled,
    FloorYielded,
    HandedBack,
    LadderStepped,
    MoveCommitted,
    PhaseAdvanced,
)
from arkacademy.facilitation.domain.values import Facet, SpeakerKind, TurnOutcome
from tests.property.facilitation.factories import Class, at, facets, make_plan, running


def kinds(events: object) -> list[str]:
    return [type(e).__name__ for e in events]  # type: ignore[attr-defined]


def to_activity(c: Class) -> None:
    """Warm-up said, then skip into the first activity (round robin) and say its introduction."""
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.advance(1)
    c.say()


def test_a_class_opens_starts_and_says_the_introduction_first() -> None:
    c = running(3)
    assert c.s.status is ClassStatus.RUNNING and c.s.cursor == 0
    first = c.choices()[0]
    assert first.kind is MoveKind.PHASE_INTRO and c.s.rooms["main"].intro_due


def test_the_invitations_go_round_the_room_longest_wait_first_ties_by_id() -> None:
    c = running(3)
    to_activity(c)
    order = []
    for _ in range(6):
        choice = c.choices()[0]
        assert choice.kind is MoveKind.INVITE
        order.append(choice.addressee)
        c.commit()
        c.end_speech()
        assert c.s.rooms["main"].floor.kind is FloorKind.CHILD
        c.advance(9)
        c.tick("main")  # the child's window closes, nothing is said about the child
        c.advance(1)
    assert order == ["c1", "c2", "c3", "c1", "c2", "c3"]


def test_a_child_is_never_invited_twice_in_a_row_even_alone() -> None:
    c = running(1)
    to_activity(c)
    assert c.choices()[0].kind is MoveKind.INVITE
    c.say()
    c.advance(9)
    c.tick("main")
    assert next_invitee(c.s, "main") is None
    assert c.choices()[0].kind is not MoveKind.INVITE


def test_two_declined_turns_release_the_child_who_is_invited_no_more_until_they_volunteer() -> None:
    c = running(2)
    to_activity(c)
    for _ in range(12):
        choice = c.choices()[0]
        c.say()
        if choice.kind is not MoveKind.INVITE:
            continue
        if choice.addressee == "c2":  # c2 answers aloud
            u = f"u{c.n}"
            c.ok_speech("main", u, "c2")
            c.credit("main", "c2", u)
        else:
            c.advance(9)
            c.tick("main")
    assert c.s.rooms["main"].ledger["c1"].released
    assert "c1" not in invitables(c.s, "main")
    c.ok_speech("main", "vol", "c1")  # a volunteer lifts the release
    assert not c.s.rooms["main"].ledger["c1"].released and "c1" in invitables(c.s, "main")


def test_a_credited_answer_ends_the_turn_and_is_echoed() -> None:
    c = running(2)
    to_activity(c)
    c.say()
    assert c.s.rooms["main"].floor.ref == "c1"
    assert c.speech("main", "u1", "c1")
    events = c.credit("main", "c1", "u1")
    assert kinds(events) == ["ChildCredited", "TurnEnded"] and isinstance(events[0], ChildCredited)
    assert events[1].outcome is TurnOutcome.SPOKE  # type: ignore[union-attr]
    assert c.choices()[0].kind is MoveKind.ECHO_CHILD and c.choices()[0].addressee == "c1"
    assert c.s.rooms["main"].ledger["c1"].turns == 1


def test_a_child_who_asks_to_stop_is_released_for_the_turn_with_the_floor_free() -> None:
    c = running(2)
    to_activity(c)
    c.say()
    events = c.speech("main", "u1", "c1", declined=True, text="no")
    assert kinds(events) == ["SpeechObserved", "TurnEnded"] and events[1].outcome is TurnOutcome.DECLINED  # type: ignore[union-attr]
    assert c.s.rooms["main"].floor.kind is FloorKind.FREE and c.s.rooms["main"].ledger["c1"].declines == 1


def test_revocation_between_the_invitation_and_the_answer_leaves_the_floor_and_the_class_goes_on() -> None:
    c = running(3)
    to_activity(c)
    c.commit()
    events = c.change("c1", Facet.CONSENT, False, "revoked")
    assert any(isinstance(e, FloorYielded) for e in events)  # the invitation is abandoned while it is spoken
    assert c.s.rooms["main"].floor.kind is FloorKind.FREE and not eligible(c.s, "c1")
    assert "c1" not in invitables(c.s, "main") and c.choices()[0].addressee == "c2"
    c.say()
    c.change("c2", Facet.PRESENT, False)
    assert c.s.rooms["main"].floor.kind is FloorKind.FREE
    c.ok_speech("main", "u9", "c2")  # a child who left the call has no floor: the speech is logged, nobody is credited
    assert c.rej_credit("main", "c2", "u9") == "not_eligible"


def test_a_teacher_pause_stops_the_facilitator_and_resume_gives_a_cue() -> None:
    c = running(2)
    to_activity(c)
    c.commit()
    events = c.teacher(TeacherActionKind.PAUSE)
    assert kinds(events) == ["FloorYielded", "TeacherCommandApplied"]
    assert c.s.rooms["main"].mode is RoomMode.PAUSED and c.choices() == ()
    assert c.rej(c.commit_wait_cue_command()) == "room_not_live"
    c.teacher(TeacherActionKind.RESUME)
    assert c.s.rooms["main"].mode is RoomMode.LIVE and c.choices()[0].kind is MoveKind.RESUME_CUE


def test_take_over_ends_only_by_the_teachers_release() -> None:
    c = running(2)
    to_activity(c)
    c.commit()
    c.teacher(TeacherActionKind.TAKE_OVER, room="main")
    r = c.s.rooms["main"]
    assert r.mode is RoomMode.TAKEN_OVER and r.floor.kind is FloorKind.TEACHER and r.speaking is None
    c.advance(60)
    assert c.tick("main") == ()
    c.tick()
    assert c.s.rooms["main"].mode is RoomMode.TAKEN_OVER
    c.teacher(TeacherActionKind.RELEASE, room="main")
    assert c.s.rooms["main"].mode is RoomMode.LIVE and c.s.rooms["main"].floor.kind is FloorKind.FREE


def test_the_teacher_speaking_takes_the_floor_and_yields_lumi() -> None:
    c = running(2)
    to_activity(c)
    c.commit()
    events = c.speech("main", "t1", None, kind=SpeakerKind.TEACHER, text=None)
    assert kinds(events) == ["FloorYielded", "SpeechObserved"]
    assert c.s.rooms["main"].floor.kind is FloorKind.TEACHER and c.choices() == ()
    c.advance(4)
    events = c.tick("main")
    assert kinds(events) == ["FloorFreed"] and c.s.rooms["main"].floor.kind is FloorKind.FREE


def test_a_child_barging_in_yields_lumi_and_holds_the_floor() -> None:
    c = running(2)
    to_activity(c)
    c.commit()
    events = c.speech("main", "u1", "c2")
    assert kinds(events) == ["FloorYielded", "SpeechObserved"] and events[0].cause.value == "ChildSpoke"  # type: ignore[union-attr]
    assert c.s.rooms["main"].floor.ref == "c2"


def test_a_late_timer_on_a_free_floor_commits_the_pre_approved_move_or_hands_back() -> None:
    c = running(2)
    c.advance(21)
    events = c.tick("main")
    assert isinstance(events[0], MoveCommitted) and events[0].move.kind is MoveKind.PHASE_INTRO
    assert c.s.rooms["main"].floor.kind is FloorKind.LUMI
    c.advance(21)
    events = c.tick("main")  # the speech outlived its window
    assert kinds(events) == ["FloorYielded"]
    assert c.rej_tick("main") == "not_due"


def test_a_tick_before_the_deadline_is_refused_and_a_duplicate_is_a_no_op() -> None:
    from arkacademy.facilitation.domain import Tick, decide

    c = running(2)
    assert c.rej_tick("main") == "not_due"
    c.advance(21)
    tick = Tick("timer-1", 1, at(c.t), "main")
    assert c.ok(tick)
    assert decide(c.state, tick) == ()  # C1: applied once
    assert c.s.version == len(c.log)


def test_silence_drifts_the_room_up_the_ladder_to_the_hand_back_and_the_alert() -> None:
    c = running(2)
    to_activity(c)
    c.say()
    c.advance(9)
    c.tick("main")
    t0 = c.t
    seen: list[str] = []
    for _ in range(40):  # the watchdog every 5 s; the facilitator says each rung when it is due
        c.advance(5)
        events = c.tick()
        seen += kinds(events)
        if c.s.rooms["main"].mode is not RoomMode.LIVE:
            break
        choice = c.choices()[0]
        if choice.kind in (MoveKind.RE_ANCHOR, MoveKind.HAND_BACK):
            c.say()
        elif c.choices() and c.s.rooms["main"].floor.kind is FloorKind.FREE and c.t - t0 < 25:
            pass
    assert "DriftSignalled" in seen and "LadderStepped" in seen
    assert c.s.rooms["main"].mode is RoomMode.HANDED_BACK
    handed = [e for e in c.log if isinstance(e, HandedBack)]
    assert len(handed) == 1 and handed[0].rung == 4
    kinds_said = [e.move.move_ref for e in c.log if isinstance(e, MoveCommitted) and e.move.kind in (MoveKind.RE_ANCHOR, MoveKind.HAND_BACK)]
    assert kinds_said == ["lad-1", "lad-2", "lad-3", "lad-4"]
    assert [e.rung for e in c.log if isinstance(e, LadderStepped)] == [2, 3, 4]


def test_a_cue_opens_an_episode_that_clears_after_the_clear_window() -> None:
    c = running(2)
    to_activity(c)
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    assert c.s.rooms["main"].ladder is not None and c.s.rooms["main"].ladder.rung == 1
    c.say()  # the rung's move
    assert c.s.rooms["main"].ladder.said  # type: ignore[union-attr]
    for _ in range(40):
        c.advance(5)
        c.tick()
        if c.s.rooms["main"].ladder is None:
            break
    assert c.s.rooms["main"].ladder is None
    assert any(isinstance(e, DriftCleared) for e in c.log) and any(isinstance(e, DriftSignalled) for e in c.log)
    assert [e.rung for e in c.log if isinstance(e, LadderStepped)] in ([], [2])


def test_the_phase_advances_at_its_budget_and_the_close_is_last() -> None:
    c = running(2)
    c.say()
    c.advance(301)
    events = c.tick()
    assert any(isinstance(e, PhaseAdvanced) for e in events) and c.s.cursor == 1
    c.teacher(TeacherActionKind.SKIP)
    c.teacher(TeacherActionKind.SKIP)
    c.teacher(TeacherActionKind.SKIP)
    assert c.s.cursor == 4
    assert c.rej_action(TeacherActionKind.SKIP) == "no_next_phase"


def test_the_class_ends_at_its_budget_on_the_first_command_and_enters_closing_before() -> None:
    c = running(2)
    c.advance(2700 - 120)
    events = c.ack()
    assert isinstance(events[0], ClosingEntered) and c.s.status is ClassStatus.CLOSING
    assert c.choices()[0].kind is MoveKind.WRAP_UP
    c.say()
    assert c.choices()[0].kind is MoveKind.GOODBYE
    c.advance(200)
    events = c.ack()
    assert kinds(events) == ["ClassEnded"] and isinstance(events[0], ClassEnded) and c.s.status is ClassStatus.ENDED
    assert c.s.end_reason.value == "TimeBudget"  # type: ignore[union-attr]
    assert c.rej_action(TeacherActionKind.PAUSE) == "terminal"


def test_goodbye_ends_the_class_completed() -> None:
    c = running(2)
    c.advance(2700 - 100)
    c.ack()
    c.say()
    events = c.say()
    assert kinds(events) == ["LumiSpeechEnded", "ClassEnded"] and c.s.end_reason.value == "Completed"  # type: ignore[union-attr]


def test_the_breakout_needs_the_teachers_acknowledgement_and_ends_when_it_lapses() -> None:
    from arkacademy.facilitation.domain import OpenBreakout

    c = running(4)
    c.teacher(TeacherActionKind.SKIP)
    c.teacher(TeacherActionKind.SKIP)  # into act2, a breakout activity
    assert c.s.phase.phase_id == "act2"
    c.advance(31)
    assert c.rej(OpenBreakout(c.cid(), 1, at(c.t), "b1", ("c1", "c2"))) == "ack_stale"
    c.ack()
    assert c.ok(OpenBreakout(c.cid(), 1, at(c.t), "b1", ("c1", "c2")))
    assert c.s.rooms["b1"].members == {"c1", "c2"} and c.s.rooms["main"].members == {"c3", "c4"}
    c.advance(31)
    events = c.tick()
    assert [type(e).__name__ for e in events][-1] == "BreakoutClosed" and "b1" not in c.s.rooms
    assert c.s.rooms["main"].members == {"c1", "c2", "c3", "c4"} and c.s.rooms["main"].cue_due


def test_an_attributed_flag_holds_the_room_releases_the_child_and_owes_one_safe_response() -> None:
    c = running(3)
    to_activity(c)
    c.commit()
    events = c.hold("main", "c2", "u-flag")
    assert kinds(events) == ["FloorYielded", "ChildReleased", "SafetyHoldRaised"] and isinstance(events[1], ChildReleased)
    r = c.s.rooms["main"]
    assert r.mode is RoomMode.SAFETY_HOLD and r.safe_pending == "grp.safe.room" and r.ledger["c2"].released
    assert [x.move_ref for x in c.choices()] == ["grp.safe.room"]
    assert c.rej(c.commit_wait_cue_command()) == "safe_response_pending"
    c.say()
    assert c.s.rooms["main"].safe_pending is None and c.s.rooms["main"].mode is RoomMode.SAFETY_HOLD
    assert c.choices() == ()  # silent until the teacher resumes
    c.teacher(TeacherActionKind.RESUME)
    assert c.s.rooms["main"].mode is RoomMode.LIVE and c.s.rooms["main"].hold is None


def test_an_unattributed_flag_blames_nobody_and_speaks_the_pause_script() -> None:
    c = running(3)
    events = c.hold("main", None)
    assert kinds(events) == ["SafetyHoldRaised"] and c.s.rooms["main"].safe_pending == "grp.safe.pause"
    assert not any(x.released for x in c.s.rooms["main"].ledger.values())


def test_with_no_approved_script_the_facilitator_is_silent_and_the_room_stays_held() -> None:
    c = Class(make_plan(scripts=False))
    for i in (1, 2):
        c.admit(f"c{i}")
    c.start()
    c.hold("main", "c1")
    assert c.s.rooms["main"].safe_pending is None and c.s.rooms["main"].mode is RoomMode.SAFETY_HOLD and c.choices() == ()


def test_resume_class_fences_the_old_runner_ends_open_turns_and_keeps_the_teachers_modes() -> None:
    from arkacademy.facilitation.domain import rehydrate

    c = running(3)
    to_activity(c)
    c.say()
    c.advance(1)
    events = c.resume_class()
    assert kinds(events) == ["TurnEnded", "ClassResumed"] and events[0].outcome is TurnOutcome.INTERRUPTED  # type: ignore[union-attr]
    assert c.s.epoch == 2 and c.s.rooms["main"].floor.kind is FloorKind.FREE and c.choices()[0].kind is MoveKind.RESUME_CUE
    assert c.rej_stale_epoch(1) == "stale_epoch"
    c.teacher(TeacherActionKind.TAKE_OVER, room="main")
    s = rehydrate(c.log)
    assert s == c.s and s.rooms["main"].mode is RoomMode.TAKEN_OVER


def test_admission_refuses_a_full_room_a_teacher_and_a_child_without_consent() -> None:
    c = Class(make_plan(GroupParams(cap=2)))
    c.admit("c1")
    c.admit("c2")
    from arkacademy.facilitation.domain import AdmitChild
    from arkacademy.shared.childdata import Nickname

    def adm(p: str, f=None):  # type: ignore[no-untyped-def]
        return AdmitChild(c.cid(), 1, at(0), p, "main", Nickname("Kid"), f or facets(), 1)

    assert c.rej(adm("c3")) == "room_full"
    assert c.rej(adm(c.teachers[0])) == "not_a_child"
    assert c.rej(adm("c9", facets(consent=False))) == "not_eligible"
    assert c.rej(adm("c1")) == "already_admitted"
    assert not eligible(c.s, "nobody")
