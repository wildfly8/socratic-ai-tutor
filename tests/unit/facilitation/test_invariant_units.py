"""The concrete examples each invariant of specs/011-facilitation names under *Unit* (FAC-I1 to FAC-I6, FAC-P1, FAC-P2, FAC-P4), one
class of events at a time, through `decide` and `evolve` and the log's own refusals with their codes."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from arkacademy.facilitation.domain import (
    ApplyTeacherCommand,
    ClassStatus,
    CommitMove,
    FloorKind,
    GroupPlan,
    Known,
    MoveKind,
    OpenClass,
    ResumeClass,
    RoomMode,
    TeacherAction,
    TeacherActionKind,
    Tick,
    VerdictRef,
    decide,
    eligible,
    envelope,
    invitables,
    problems,
    rehydrate,
    room_context,
    text_hash,
)
from arkacademy.facilitation.domain.events import (
    ChildCredited,
    ChildReleased,
    HandedBack,
    MoveCommitted,
    SafetyHoldRaised,
    SpeechObserved,
    TurnEnded,
)
from arkacademy.facilitation.domain.values import (
    AttributionSource,
    DriftKind,
    Facet,
    Move,
    NicknameRef,
    OwnUtterance,
    PlanItem,
    SpeakerKind,
    UnattributedReason,
)
from arkacademy.shared.result import Rejection
from tests.property.facilitation.factories import (
    CANARY,
    CLASS,
    PLAN_REF,
    POLICY,
    TEACHER,
    Class,
    at,
    make_plan,
    running,
)


def to_activity(c: Class) -> None:
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.advance(1)
    c.say()


def answered(c: Class, who: str, u: str) -> None:
    c.ok_speech("main", u, who)
    c.credit("main", who, u)


# --- FAC-I1 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I1", "unit")
def test_a_child_who_leaves_the_call_mid_turn_loses_the_floor_and_is_not_invited() -> None:
    c = running(3)
    to_activity(c)
    c.say()
    assert c.s.rooms["main"].floor.ref == "c1"
    events = c.change("c1", Facet.PRESENT, False)
    assert [type(e).__name__ for e in events] == ["EligibilityChanged", "TurnEnded"] and events[1].outcome.value == "Preempted"  # type: ignore[union-attr]
    assert c.s.rooms["main"].floor.kind is FloorKind.FREE and "c1" not in invitables(c.s, "main")


@pytest.mark.invariant("FAC-I1", "unit")
def test_a_child_who_opted_out_is_never_invited_and_the_class_goes_on() -> None:
    c = running(3)
    to_activity(c)
    c.change("c1", Facet.OPTED_OUT, True)
    seen = []
    for _ in range(6):
        choice = c.choices()[0]
        if choice.kind is MoveKind.INVITE:
            seen.append(choice.addressee)
        c.say()
        c.advance(9)
        c.tick("main")
        c.advance(1)
    assert "c1" not in seen and set(seen) == {"c2", "c3"}


@pytest.mark.invariant("FAC-I1", "unit")
def test_class_minutes_running_out_removes_the_child_and_the_class_continues() -> None:
    c = running(3)
    to_activity(c)
    c.commit()
    from arkacademy.facilitation.domain import RemoveParticipant
    from arkacademy.facilitation.domain.values import RemoveReason

    events = c.ok(RemoveParticipant(c.cid(), 1, at(c.t), "c1", RemoveReason.MINUTES_ENDED))
    assert [type(e).__name__ for e in events] == ["FloorYielded", "ParticipantRemoved"]
    assert "c1" not in c.s.participants and "c1" not in c.s.rooms["main"].members and c.s.status is ClassStatus.RUNNING
    assert c.choices()[0].addressee == "c2"


@pytest.mark.invariant("FAC-I1", "unit")
def test_a_guests_speech_is_credited_to_nobody() -> None:
    c = running(2)
    to_activity(c)
    c.say()
    c.ok_speech("main", "ug", "guest-1")
    assert c.rej_credit("main", "guest-1", "ug") == "not_eligible"
    assert not any(isinstance(e, ChildCredited) for e in c.log)


@pytest.mark.invariant("FAC-I1", "unit")
def test_consent_restored_makes_the_child_eligible_and_not_released() -> None:
    c = running(2)
    to_activity(c)
    for _ in range(12):
        if c.s.rooms["main"].ledger["c1"].released:
            break
        choice = c.choices()[0]
        c.say()
        if choice.kind is MoveKind.INVITE:
            if choice.addressee == "c2":
                answered(c, "c2", f"u{c.n}")
            else:
                c.advance(9)
                c.tick("main")
    assert c.s.rooms["main"].ledger["c1"].released
    c.change("c1", Facet.CONSENT, False)
    c.change("c1", Facet.CONSENT, True)
    assert eligible(c.s, "c1") and not c.s.rooms["main"].ledger["c1"].released and c.s.rooms["main"].ledger["c1"].declines == 0


# --- FAC-I2 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I2", "unit")
def test_a_quiet_child_is_invited_within_cap_rounds_whoever_else_answers() -> None:
    c = running(4)
    to_activity(c)
    rounds = 0
    invited: list[str | None] = []
    while "c4" not in invited and rounds < 12:
        choice = c.choices()[0]
        c.say()
        if choice.kind is MoveKind.INVITE:
            invited.append(choice.addressee)
            answered(c, choice.addressee or "c1", f"u{c.n}") if choice.addressee != "c4" else None
        rounds += 1
    assert invited.index("c4") <= c.plan.params.cap - 1


@pytest.mark.invariant("FAC-I2", "unit")
def test_the_teacher_may_invite_the_last_invitee_again_and_it_is_no_round() -> None:
    c = running(3)
    to_activity(c)
    c.say()
    c.advance(9)
    c.tick("main")
    before = c.s.rooms["main"]
    waits = {p: x.wait for p, x in before.ledger.items()}
    assert before.last_invitee == "c1"
    c.teacher(TeacherActionKind.INVITE_CHILD, room="main", child="c1")
    assert c.choices()[0].addressee == "c1"
    events = c.commit()
    assert isinstance(events[0], MoveCommitted) and events[0].directed
    after = c.s.rooms["main"]
    assert after.round == before.round and {p: x.wait for p, x in after.ledger.items() if p != "c1"} == {p: w for p, w in waits.items() if p != "c1"}


@pytest.mark.invariant("FAC-I2", "unit")
def test_two_decliners_are_released_and_a_volunteer_is_not() -> None:
    c = running(3)
    to_activity(c)
    for _ in range(14):
        choice = c.choices()[0]
        c.say()
        if choice.kind is not MoveKind.INVITE:
            continue
        if choice.addressee == "c3":
            answered(c, "c3", f"u{c.n}")
        else:
            c.advance(9)
            c.tick("main")
    r = c.s.rooms["main"]
    assert r.ledger["c1"].released and r.ledger["c2"].released and not r.ledger["c3"].released
    assert invitables(c.s, "main") == ("c3",)


# --- FAC-I3 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I3", "unit")
def test_a_move_decided_before_a_pause_is_refused_and_decided_again() -> None:
    c = running(2)
    to_activity(c)
    decided = c.s.version
    c.teacher(TeacherActionKind.PAUSE)
    c.teacher(TeacherActionKind.RESUME)
    assert c.rej_commit(basis=decided) == "stale_basis"
    c.advance(1)
    assert c.commit()


@pytest.mark.invariant("FAC-I3", "unit")
def test_take_over_during_an_invitation_stops_it_and_release_is_the_only_way_back() -> None:
    c = running(2)
    to_activity(c)
    c.commit()
    events = c.teacher(TeacherActionKind.TAKE_OVER, room="main")
    assert [type(e).__name__ for e in events] == ["FloorYielded", "TeacherCommandApplied"]
    c.teacher(TeacherActionKind.RESUME)
    assert c.s.rooms["main"].mode is RoomMode.TAKEN_OVER  # a resume does not end a take-over
    c.teacher(TeacherActionKind.RELEASE, room="main")
    assert c.s.rooms["main"].mode is RoomMode.LIVE


@pytest.mark.invariant("FAC-I3", "unit")
def test_an_end_during_a_hand_back_is_final() -> None:
    c = running(2)
    c.hold("main", None)
    c.teacher(TeacherActionKind.END)
    assert c.s.status is ClassStatus.ENDED and c.s.end_reason.value == "TeacherEnded"  # type: ignore[union-attr]
    assert c.rej_action(TeacherActionKind.RESUME) == "terminal"


@pytest.mark.invariant("FAC-I3", "unit")
def test_the_basis_of_a_rehydrated_runner_is_the_logs_version() -> None:
    c = running(2)
    c.teacher(TeacherActionKind.PAUSE)
    s = rehydrate(c.log)
    assert s is not None and s.version == len(c.log) and s.tseq == len(c.log)
    c.teacher(TeacherActionKind.RESUME)
    c.ack()
    assert c.s.tseq == len(c.log) - 1  # the acknowledgement is no teacher command


# --- FAC-I4 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I4", "unit")
def test_the_first_command_after_a_long_silence_ends_the_class_at_its_budget() -> None:
    c = running(2)
    c.advance(5000)
    events = c.ack()
    assert [type(e).__name__ for e in events] == ["ClassEnded"] and c.s.end_reason.value == "TimeBudget"  # type: ignore[union-attr]


@pytest.mark.invariant("FAC-I4", "unit")
def test_a_skip_in_the_last_activity_enters_the_close_and_no_further() -> None:
    c = running(2)
    for _ in range(4):
        c.teacher(TeacherActionKind.SKIP)
    assert c.s.phase.phase_id == "close" and c.rej_action(TeacherActionKind.SKIP) == "no_next_phase"


@pytest.mark.invariant("FAC-I4", "unit")
def test_the_ladder_after_a_clear_window_starts_again_at_rung_one() -> None:
    c = running(2)
    to_activity(c)
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    c.say()
    for _ in range(40):
        c.advance(5)
        c.tick()
        if c.s.rooms["main"].ladder is None:
            break
    assert c.s.rooms["main"].ladder is None
    c.advance(30)
    c.teacher(TeacherActionKind.CUE, room="main", cue="again")
    assert c.s.rooms["main"].ladder is not None and c.s.rooms["main"].ladder.rung == 1


@pytest.mark.invariant("FAC-I4", "unit")
def test_a_plan_with_an_empty_phase_or_a_ladder_without_a_hand_back_is_refused() -> None:
    plan = make_plan()
    empty = GroupPlan((plan.phases[0].__class__(**{**plan.phases[0].__dict__, "script": ()}), *plan.phases[1:]), plan.ladder, plan.common,
                      plan.scripts, plan.params)
    assert any(p.wf == "WF4" for p in problems(empty))
    no_hand_back = GroupPlan(plan.phases, plan.ladder[:-1], plan.common, plan.scripts, plan.params)
    assert any(p.wf == "WF3" for p in problems(no_hand_back))
    assert isinstance(decide(None, OpenClass("o", 1, at(0), CLASS, PLAN_REF, no_hand_back, (TEACHER,))), Rejection)


@pytest.mark.invariant("FAC-I4", "unit")
def test_an_activity_move_is_refused_in_the_reserve_and_the_closing_moves_are_offered() -> None:
    c = running(2)
    to_activity(c)
    c.advance(2700 - 100)
    c.ack()
    assert c.s.status is ClassStatus.CLOSING and c.choices()[0].kind is MoveKind.WRAP_UP
    assert c.rej(c.commit_wait_cue_command()) == "move_not_allowed"


# --- FAC-I5 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I5", "unit")
def test_an_invitation_names_only_the_addressee_and_a_plan_item() -> None:
    c = running(3)
    to_activity(c)
    events = c.commit()
    move = events[0].move  # type: ignore[union-attr]
    assert move.refs == (NicknameRef("c1"),) and "Kid1" in move.text and "Kid2" not in move.text and "Kid3" not in move.text


@pytest.mark.invariant("FAC-I5", "unit")
def test_a_prompt_to_the_room_names_no_child_and_a_reference_the_kind_does_not_allow_is_refused() -> None:
    c = running(3)
    c.say()  # the introduction
    prompt = c.choices()[0]
    assert prompt.kind is MoveKind.PROMPT_ROOM and prompt.refs == ()
    forged = (((NicknameRef("c2"),), "ref_not_allowed"), ((PlanItem("nope"),), "unknown_ref"), ((OwnUtterance("c2", "u"),), "ref_not_allowed"))
    for refs, code in forged:
        text = f"A fresh wording of the prompt {code}"
        digest = room_context(c.s, "main", MoveKind.PROMPT_ROOM, refs).digest()
        move = Move(c.cid(), MoveKind.PROMPT_ROOM, None, None, refs, text, VerdictRef("allow-1", text_hash(text) or "", POLICY, "Allow"), digest)
        assert c.rej(CommitMove(c.cid(), 1, at(c.t), "main", move, c.s.version)) == code
    ok = Move(c.cid(), MoveKind.PROMPT_ROOM, None, None, (PlanItem("apple"),), "Tell us about the apple.",
              VerdictRef("allow-2", text_hash("Tell us about the apple.") or "", POLICY, "Allow"),
              room_context(c.s, "main", MoveKind.PROMPT_ROOM, (PlanItem("apple"),)).digest())
    assert c.ok(CommitMove(c.cid(), 1, at(c.t), "main", ok, c.s.version))


@pytest.mark.invariant("FAC-I5", "unit")
def test_an_echo_repeats_the_childs_own_words_and_only_hers() -> None:
    c = running(3)
    to_activity(c)
    c.say()
    answered(c, "c1", "u1")
    choice = c.choices()[0]
    assert choice.kind is MoveKind.ECHO_CHILD and choice.refs == (NicknameRef("c1"), OwnUtterance("c1", "u1"))
    view = room_context(c.s, "main", MoveKind.ECHO_CHILD, choice.refs)
    assert [t.reveal() for t in view.utterances] == ["apple"] and [n.reveal() for n in view.nicknames] == ["Kid1"]


@pytest.mark.invariant("FAC-I5", "unit")
def test_the_context_of_a_room_with_a_child_who_struggled_holds_no_trace_of_it() -> None:
    c = running(3)
    to_activity(c)
    for _ in range(4):
        c.say()
        c.advance(9)
        c.tick("main")
    ledger = c.s.rooms["main"].ledger
    assert any(x.declines or x.invites for x in ledger.values())
    view = room_context(c.s, "main", MoveKind.PRAISE_GROUP, ())
    body = repr(view) + repr(view.items) + repr([n.reveal() for n in view.nicknames])
    assert view.items == () and view.nicknames == () and view.utterances == () and CANARY not in body
    assert "declines" not in body and "wait" not in body


# --- FAC-I6 -----------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I6", "unit")
def test_an_overlap_credits_nobody_and_its_event_carries_no_text() -> None:
    c = running(2)
    to_activity(c)
    c.say()
    events = c.speech("main", "uo", None, reason=UnattributedReason.OVERLAP)
    obs = next(e for e in events if isinstance(e, SpeechObserved))
    assert obs.text is None and obs.attribution.reason is UnattributedReason.OVERLAP  # type: ignore[union-attr]
    assert c.rej_credit("main", "c1", "uo") == "not_speaker"


@pytest.mark.invariant("FAC-I6", "unit")
def test_a_confidence_just_below_tau_is_unattributed_and_one_at_tau_is_known() -> None:
    c = running(2)
    to_activity(c)
    c.say()
    below = c.ok_speech("main", "ub", "c1", conf=0.79)
    obs = below[-1]
    assert obs.attribution.reason is UnattributedReason.LOW_CONFIDENCE and obs.text is None  # type: ignore[union-attr]
    at_tau = c.ok_speech("main", "ut", "c1", conf=0.80)
    assert isinstance(at_tau[-1].attribution, Known) and at_tau[-1].text is not None  # type: ignore[union-attr]
    assert c.rej_credit("main", "c1", "ub") == "not_speaker" and c.credit("main", "c1", "ut")


@pytest.mark.invariant("FAC-I6", "unit")
def test_a_redelivery_is_a_no_op_and_the_credit_carries_the_attribution_that_justified_it() -> None:
    c = running(2)
    to_activity(c)
    c.say()
    c.ok_speech("main", "u1", "c1", conf=0.9)
    before = len(c.log)
    assert c.speech("main", "u1", "c1", conf=1.0) == ()  # the same utterance, a better confidence: nothing changes
    assert len(c.log) == before and c.s.heard["u1"].attribution.confidence == 0.9  # type: ignore[union-attr]
    credited = c.credit("main", "c1", "u1")
    assert isinstance(credited[0], ChildCredited) and credited[0].attribution == Known("c1", AttributionSource.TRACK, 0.9)  # type: ignore[index]
    assert credited[0].tau == 0.8  # type: ignore[index]
    assert c.rej_credit("main", "c1", "u1") == "already_credited"


@pytest.mark.invariant("FAC-I6", "unit")
def test_a_timed_out_or_declined_turn_leaves_no_evidence() -> None:
    c = running(2)
    to_activity(c)
    c.say()
    c.advance(9)
    events = c.tick("main")
    assert [type(e).__name__ for e in events] == ["TurnEnded"] and events[0].outcome.value == "TimedOut"  # type: ignore[union-attr]
    c.say()
    events = c.speech("main", "ud", "c2", declined=True, text="no")
    assert not any(isinstance(e, ChildCredited) for e in events) and any(isinstance(e, TurnEnded) for e in events)


# --- FAC-P1, FAC-P2, FAC-P4: the domain halves ----------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-P1", "unit")
def test_a_commit_is_refused_for_a_text_the_verdict_did_not_judge_a_revoked_policy_or_an_unapproved_wording() -> None:
    c = running(2)
    choice = c.choices()[0]
    good = c.move_for(choice)
    forged = Move(good.id, good.kind, good.move_ref, None, good.refs, good.text + "!", good.verdict, good.ctx_digest)
    assert c.rej(CommitMove(c.cid(), 1, at(c.t), "main", forged, c.s.version)) == "text_mismatch"
    revoked = CommitMove(c.cid(), 1, at(c.t), "main", good, c.s.version, frozenset({POLICY}))
    assert c.rej(revoked) == "policy_revoked"
    text = "A model's wording of the prompt"
    realized = Move(c.cid(), MoveKind.PHASE_INTRO, None, None, (), text, VerdictRef("allow-9", text_hash(text) or "", POLICY, "Allow"), good.ctx_digest)
    assert c.rej(CommitMove(c.cid(), 1, at(c.t), "main", realized, c.s.version)) == "not_realizable"
    bad_hash = Move(c.cid(), MoveKind.PHASE_INTRO, None, None, (), text, VerdictRef("allow-9", "0" * 64, POLICY, "Allow"), good.ctx_digest)
    assert c.rej(CommitMove(c.cid(), 1, at(c.t), "main", bad_hash, c.s.version)) in ("not_realizable", "verdict_hash")


@pytest.mark.invariant("FAC-P1", "unit")
def test_while_the_group_safe_response_is_owed_nothing_else_is_committed_and_it_is_said_once() -> None:
    c = running(2)
    c.hold("main", "c1")
    assert c.rej(c.commit_wait_cue_command()) == "safe_response_pending"
    events = c.commit()
    assert isinstance(events[0], MoveCommitted) and events[0].move.kind is MoveKind.SAFE_RESPONSE
    assert c.s.rooms["main"].safe_pending is None and c.rej(c.commit_wait_cue_command()) == "room_not_live"
    assert any(isinstance(e, SafetyHoldRaised) for e in c.log) and any(isinstance(e, ChildReleased) for e in c.log)


@pytest.mark.invariant("FAC-P2", "unit")
def test_a_room_with_one_silent_child_still_gets_a_move_or_a_hand_back() -> None:
    c = running(1)
    to_activity(c)
    c.say()
    c.advance(9)
    c.tick("main")
    for _ in range(20):
        c.advance(21)
        events = c.tick("main")
        assert events, "a due timer on a live room produced nothing"
        if c.s.rooms["main"].mode is not RoomMode.LIVE:
            break
        if c.s.rooms["main"].floor.kind is FloorKind.LUMI:
            c.end_speech()
    assert any(isinstance(e, MoveCommitted) for e in c.log)


@pytest.mark.invariant("FAC-P2", "unit")
def test_a_hand_back_writes_its_alert_in_the_same_decision() -> None:
    c = running(2)
    events = c.commit_kind(MoveKind.HAND_BACK)
    assert [type(e).__name__ for e in events] == ["MoveCommitted", "HandedBack"] and isinstance(events[1], HandedBack)  # type: ignore[arg-type]
    assert c.s.rooms["main"].mode is RoomMode.HANDED_BACK and c.s.rooms["main"].floor.kind is FloorKind.LUMI


@pytest.mark.invariant("FAC-P4", "unit")
def test_a_zombie_runner_is_refused_and_the_resume_bumps_the_epoch_once() -> None:
    c = running(2)
    c.resume_class()
    assert c.s.epoch == 2
    assert c.rej(Tick(c.cid(), 1, at(c.t), None)) == "stale_epoch"
    assert c.rej(ApplyTeacherCommand(c.cid(), 1, at(c.t), TEACHER, TeacherAction(TeacherActionKind.PAUSE))) == "stale_epoch"
    assert decide(c.state, ResumeClass("resume-conn-2", 2, at(c.t), "conn-2")) == ()  # the same resume delivered twice applies once


@pytest.mark.invariant("FAC-P4", "unit")
def test_a_take_over_and_a_safety_hold_survive_the_restart_and_the_log_is_the_whole_truth() -> None:
    c = running(3)
    c.teacher(TeacherActionKind.TAKE_OVER, room="main")
    c.resume_class()
    s = rehydrate(c.log)
    assert s == c.s and s is not None and s.rooms["main"].mode is RoomMode.TAKEN_OVER and s.rooms["main"].floor.kind is FloorKind.TEACHER
    d = running(3)
    d.hold("main", None)
    d.resume_class()
    assert d.s.rooms["main"].mode is RoomMode.SAFETY_HOLD and d.s.rooms["main"].safe_pending == "grp.safe.pause"


@pytest.mark.invariant("FAC-P4", "unit")
def test_a_class_past_its_budget_ends_on_the_first_command_after_a_restart() -> None:
    c = running(2)
    c.advance(2800)
    events = c.resume_class()
    assert [type(e).__name__ for e in events] == ["ClassEnded"] and c.s.status is ClassStatus.ENDED


@pytest.mark.invariant("FAC-P4", "unit")
def test_the_resume_cue_is_the_first_move_after_a_resume_and_floors_are_free() -> None:
    c = running(2)
    to_activity(c)
    c.commit()
    c.resume_class()
    r = c.s.rooms["main"]
    assert r.floor.kind is FloorKind.FREE and r.deadline == r.since + timedelta(seconds=20)
    assert c.choices()[0].kind is MoveKind.RESUME_CUE


# --- the examples that the first mutant runs showed were missing ------------------------------------------------------------------------


@pytest.mark.invariant("FAC-I3", "unit")
def test_a_restart_keeps_every_teacher_mode_and_never_sets_one_live() -> None:
    c = running(3)
    c.teacher(TeacherActionKind.SKIP)
    c.teacher(TeacherActionKind.SKIP)
    c.ack()
    from arkacademy.facilitation.domain import OpenBreakout

    c.ok(OpenBreakout(c.cid(), 1, at(c.t), "b1", ("c3",)))
    c.teacher(TeacherActionKind.TAKE_OVER, room="b1")
    c.teacher(TeacherActionKind.PAUSE, room="main")
    c.resume_class()
    assert c.s.rooms["b1"].mode is RoomMode.TAKEN_OVER and c.s.rooms["main"].mode is RoomMode.PAUSED
    assert c.s.rooms["b1"].floor.kind is FloorKind.TEACHER and c.choices("main") == () and c.choices("b1") == ()


@pytest.mark.invariant("FAC-I4", "unit")
def test_a_phase_boundary_does_not_reset_a_ladder_episode_in_progress() -> None:
    c = running(2)
    to_activity(c)
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    c.say()
    assert c.s.rooms["main"].ladder is not None
    c.teacher(TeacherActionKind.SKIP)
    ladder = c.s.rooms["main"].ladder
    assert ladder is not None and ladder.rung == 1 and DriftKind.TEACHER_CUE in c.s.rooms["main"].drift
    c.advance(31)
    c.tick()  # the next phase's time box has not passed; the episode goes on and steps when its window has
    assert c.s.rooms["main"].ladder is not None


@pytest.mark.invariant("FAC-I4", "unit")
def test_a_plan_whose_ladder_does_not_end_in_one_hand_back_is_refused_at_open() -> None:
    plan = make_plan()
    twice = GroupPlan(plan.phases, (plan.ladder[-1], *plan.ladder), plan.common, plan.scripts, plan.params)
    assert [p.wf for p in problems(twice)].count("WF3") >= 1
    assert isinstance(decide(None, OpenClass("o", 1, at(0), CLASS, PLAN_REF, twice, (TEACHER,))), Rejection)
    ok = GroupPlan(plan.phases, plan.ladder, plan.common, plan.scripts, plan.params)
    assert not [p for p in problems(ok) if p.wf == "WF3"]


@pytest.mark.invariant("FAC-I5", "unit")
def test_an_echo_is_offered_only_for_the_childs_own_words_heard_as_known_at_tau() -> None:
    c = running(3)
    to_activity(c)
    c.say()
    c.ok_speech("main", "u1", "c1")
    c.ok_speech("main", "u2", "c2")
    c.ok_speech("main", "u3", None, text=None)
    c.ok_speech("main", "u4", "c1", kind=SpeakerKind.TEACHER, text=None)
    room = c.s.rooms["main"]

    def offered(**kw: object) -> bool:
        s = replace(c.s, rooms={**c.s.rooms, "main": replace(room, **kw)})
        return any(x.kind is MoveKind.ECHO_CHILD for x in envelope(s, "main"))

    assert not offered(floor=room.floor)  # a child's turn is open: no envelope at all
    free = {"floor": replace(room.floor, kind=FloorKind.FREE, ref=None), "since": room.since}
    assert offered(**free, echo_due=("c1", "u1"))
    assert not offered(**free, echo_due=("c1", "u2")) and not offered(**free, echo_due=("c1", "u3")) and not offered(**free, echo_due=("c1", "u4"))
    assert not offered(**free, echo_due=("c1", "unheard"))
    c.change("c1", Facet.PRESENT, False)
    s = replace(c.s, rooms={**c.s.rooms, "main": replace(c.s.rooms["main"], echo_due=("c1", "u1"), floor=free["floor"])})
    assert not any(x.kind is MoveKind.ECHO_CHILD for x in envelope(s, "main"))


@pytest.mark.invariant("FAC-I5", "unit")
def test_a_realizer_given_another_context_is_refused() -> None:
    c = running(2)
    c.say()
    text = "Tell us something about the apple."
    other = room_context(c.s, "main", MoveKind.PROMPT_ROOM, (PlanItem("apple"),)).digest()
    move = Move(c.cid(), MoveKind.PROMPT_ROOM, None, None, (), text, VerdictRef("v", text_hash(text) or "", POLICY, "Allow"), other)
    assert c.rej(CommitMove(c.cid(), 1, at(c.t), "main", move, c.s.version)) == "digest_mismatch"
    right = replace(move, ctx_digest=room_context(c.s, "main", MoveKind.PROMPT_ROOM, ()).digest())
    assert c.ok(CommitMove(c.cid(), 1, at(c.t), "main", right, c.s.version))


@pytest.mark.invariant("FAC-I6", "unit")
def test_a_credit_that_names_another_child_than_the_one_heard_is_refused() -> None:
    c = running(2)
    to_activity(c)
    c.say()
    c.ok_speech("main", "u1", "c1")
    assert c.rej_credit("main", "c2", "u1") == "not_speaker"
    assert not any(isinstance(e, ChildCredited) for e in c.log)
    assert c.credit("main", "c1", "u1")


@pytest.mark.invariant("FAC-P1", "unit")
def test_a_model_worded_text_must_be_the_text_its_verdict_judged() -> None:
    c = running(2)
    c.say()
    assert c.choices()[0].kind is MoveKind.PROMPT_ROOM
    text = "Tell us about the apple."
    digest = room_context(c.s, "main", MoveKind.PROMPT_ROOM, ()).digest()
    elsewhere = VerdictRef("v", text_hash("A different text.") or "", POLICY, "Allow")
    move = Move(c.cid(), MoveKind.PROMPT_ROOM, None, None, (), text, elsewhere, digest)
    assert c.rej(CommitMove(c.cid(), 1, at(c.t), "main", move, c.s.version)) == "verdict_hash"
    judged = replace(move, verdict=VerdictRef("v", text_hash(text) or "", POLICY, "Allow"))
    assert c.ok(CommitMove(c.cid(), 1, at(c.t), "main", judged, c.s.version))


@pytest.mark.invariant("FAC-I2", "unit")
def test_one_child_alone_is_not_invited_twice_in_a_row_and_the_last_invitee_is_skipped() -> None:
    c = running(1)
    to_activity(c)
    c.say()
    c.advance(9)
    c.tick("main")
    assert c.s.rooms["main"].last_invitee == "c1" and c.choices()[0].kind is not MoveKind.INVITE
    d = running(3)
    to_activity(d)
    d.say()
    d.advance(9)
    d.tick("main")
    assert d.choices()[0].addressee == "c2"
