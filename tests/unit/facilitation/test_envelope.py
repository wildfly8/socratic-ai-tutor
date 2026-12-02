"""The envelope and the policy (specs/011-facilitation data-model.md §6): rules E0 to E9, in their order, and what a move may carry."""

from __future__ import annotations

from dataclasses import replace

from arkacademy.facilitation.domain import (
    Choice,
    CommitMove,
    GroupParams,
    MoveKind,
    TeacherActionKind,
    envelope,
    policy,
    refs_problem,
)
from arkacademy.facilitation.domain.values import NicknameRef, OwnUtterance, PlanItem
from tests.property.facilitation.factories import Class, at, make_plan, running


def kinds(c: Class, room: str = "main") -> list[MoveKind]:
    return [x.kind for x in envelope(c.s, room)]


def activity(children: int = 3) -> Class:
    c = running(children)
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.advance(1)
    c.say()
    return c


def test_the_envelope_of_an_unknown_room_or_an_open_class_is_empty() -> None:
    c = Class()
    assert envelope(c.s, "main") == () and envelope(c.s, "nowhere") == () and policy(c.s, "main") is None
    d = running(2)
    assert envelope(d.s, "nowhere") == ()


def test_a_phase_is_introduced_first_then_the_script_in_order_and_hand_back_is_always_last() -> None:
    c = running(2)
    assert kinds(c) == [MoveKind.PHASE_INTRO, MoveKind.HAND_BACK] and policy(c.s, "main") == envelope(c.s, "main")[0]
    c.say()
    assert kinds(c) == [MoveKind.PROMPT_ROOM, MoveKind.HAND_BACK]
    c.say()
    assert kinds(c) == [MoveKind.CALL_AND_RESPONSE, MoveKind.HAND_BACK]
    c.say()
    assert kinds(c) == [MoveKind.PROMPT_ROOM, MoveKind.HAND_BACK]  # the script goes round


def test_a_resume_cue_follows_a_resume_and_the_introduction_comes_before_it() -> None:
    c = running(2)
    c.resume_class()
    assert kinds(c)[0] is MoveKind.PHASE_INTRO
    c.say()
    assert kinds(c)[0] is MoveKind.PROMPT_ROOM  # the introduction served as the cue
    c.resume_class("conn-3")
    assert kinds(c)[0] is MoveKind.RESUME_CUE
    c.say()
    assert kinds(c)[0] is MoveKind.PROMPT_ROOM


def test_a_round_robin_phase_invites_the_next_invitee_and_the_envelope_names_the_addressee_and_the_slot() -> None:
    c = activity()
    first = envelope(c.s, "main")[0]
    assert first == Choice(MoveKind.INVITE, "act1-invite", "c1", (NicknameRef("c1"),))


def test_a_directed_invitation_comes_before_the_introduction_and_after_a_ladder_rung() -> None:
    c = running(3)
    c.teacher(TeacherActionKind.INVITE_CHILD, room="main", child="c3")
    assert envelope(c.s, "main")[0].addressee == "c3" and envelope(c.s, "main")[0].kind is MoveKind.INVITE
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    assert kinds(c)[0] is MoveKind.RE_ANCHOR
    c.say()
    assert envelope(c.s, "main")[0].addressee == "c3"


def test_a_directed_invitation_to_a_child_who_cannot_be_invited_is_skipped() -> None:
    c = running(3)
    c.teacher(TeacherActionKind.INVITE_CHILD, room="main", child="c3")
    c.change("c3", __import__("arkacademy.facilitation.domain", fromlist=["Facet"]).Facet.PRESENT, False)
    assert kinds(c)[0] is MoveKind.PHASE_INTRO


def test_an_echo_comes_after_a_credit_with_the_prompt_as_the_alternative_and_not_without_an_echo_move() -> None:
    c = activity()
    c.say()
    c.ok_speech("main", "u1", "c1")
    c.credit("main", "c1", "u1")
    got = envelope(c.s, "main")
    assert [x.kind for x in got][:2] == [MoveKind.ECHO_CHILD, MoveKind.PROMPT_ROOM]
    assert got[0].refs == (NicknameRef("c1"), OwnUtterance("c1", "u1")) and got[1].refs == ()
    plan = make_plan()
    no_echo = tuple(replace(p, moves=tuple(m for m in p.moves if m.kind is not MoveKind.ECHO_CHILD)) for p in plan.phases)
    d = Class(replace(plan, phases=no_echo))
    d.admit("c1")
    d.start()
    d.say()
    d.teacher(TeacherActionKind.SKIP)
    d.say()
    d.say()
    d.ok_speech("main", "u1", "c1")
    d.credit("main", "c1", "u1")
    assert MoveKind.ECHO_CHILD not in kinds(d)


def test_the_closing_envelope_is_the_wrap_up_then_the_goodbye() -> None:
    c = running(2)
    c.advance(2700 - 100)
    c.ack()
    assert kinds(c) == [MoveKind.WRAP_UP, MoveKind.HAND_BACK]
    c.say()
    assert kinds(c) == [MoveKind.GOODBYE, MoveKind.HAND_BACK]


def test_no_envelope_while_the_floor_is_held_or_the_room_is_not_live() -> None:
    c = activity()
    c.commit()
    assert envelope(c.s, "main") == ()  # Lumi holds the floor
    c.end_speech()
    assert envelope(c.s, "main") == ()  # a child's turn is open
    c.teacher(TeacherActionKind.PAUSE)
    assert envelope(c.s, "main") == ()


def test_the_group_safe_response_is_the_only_move_of_a_held_room_until_it_is_said() -> None:
    c = running(2)
    c.hold("main", "c1")
    assert envelope(c.s, "main") == (Choice(MoveKind.SAFE_RESPONSE, "grp.safe.room"),)
    c.commit()
    assert envelope(c.s, "main") == ()
    d = running(2)
    d.commit()
    d.hold("main", None)
    assert envelope(d.s, "main") == (Choice(MoveKind.SAFE_RESPONSE, "grp.safe.pause"),)


def test_a_warm_up_with_no_script_falls_back_to_the_wait_cue() -> None:
    c = running(1)
    c.say()
    bare = replace(c.s.plan.phases[0], script=())  # not a well-formed plan (WF4), but a state the envelope must still answer
    s = replace(c.s, plan=replace(c.s.plan, phases=(bare, *c.s.plan.phases[1:])))
    assert next(x.kind for x in envelope(s, "main")) is MoveKind.WAIT_CUE


def test_a_phase_that_is_pair_prompts_offers_its_script_and_never_an_invitation() -> None:
    c = running(3)
    c.teacher(TeacherActionKind.SKIP)
    c.teacher(TeacherActionKind.SKIP)
    assert c.s.phase.phase_id == "act2"
    c.say()
    assert kinds(c)[0] is MoveKind.PAIR_PROMPT


def test_refs_are_the_phases_items_and_the_addressees_nickname_only() -> None:
    c = activity()
    s = c.s
    inv = envelope(s, "main")[0]
    assert refs_problem(s, "main", MoveKind.INVITE, "c1", (NicknameRef("c1"), PlanItem("apple")), inv) is None
    assert refs_problem(s, "main", MoveKind.INVITE, "c1", (NicknameRef("c1"),), inv) is None
    assert refs_problem(s, "main", MoveKind.INVITE, "c1", (NicknameRef("c1"), PlanItem("kiwi")), inv) == "unknown_ref"
    assert refs_problem(s, "main", MoveKind.INVITE, "c1", (NicknameRef("c2"),), inv) == "ref_not_allowed"
    assert refs_problem(s, "main", MoveKind.INVITE, "c1", (PlanItem("apple"),), inv) == "ref_missing"
    assert refs_problem(s, "main", MoveKind.INVITE, "c1", (NicknameRef("c1"), NicknameRef("c1")), inv) == "ref_missing"
    assert refs_problem(s, "main", MoveKind.PROMPT_ROOM, None, (NicknameRef("c1"),), inv) == "ref_not_allowed"
    assert refs_problem(s, "main", MoveKind.PROMPT_ROOM, None, (OwnUtterance("c1", "u"),), inv) == "ref_not_allowed"
    assert refs_problem(s, "main", MoveKind.PROMPT_ROOM, None, (PlanItem("apple"),), inv) is None
    assert refs_problem(s, "main", MoveKind.PROMPT_ROOM, None, (PlanItem("kiwi"),), inv) == "unknown_ref"
    echo = Choice(MoveKind.ECHO_CHILD, "act1-echo", "c1", (NicknameRef("c1"), OwnUtterance("c1", "u1")))
    assert refs_problem(s, "main", MoveKind.ECHO_CHILD, "c1", echo.refs, echo) is None
    assert refs_problem(s, "main", MoveKind.ECHO_CHILD, "c1", (NicknameRef("c1"),), echo) == "ref_missing"
    other = (NicknameRef("c1"), OwnUtterance("c1", "u2"))
    assert refs_problem(s, "main", MoveKind.ECHO_CHILD, "c1", other, echo) == "ref_missing"
    assert refs_problem(s, "main", MoveKind.ECHO_CHILD, "c1", (NicknameRef("c1"), OwnUtterance("c2", "u1")), echo) == "ref_not_allowed"
    assert refs_problem(s, "main", MoveKind.ECHO_CHILD, "c1", (*echo.refs, OwnUtterance("c1", "u3")), echo) == "ref_missing"
    assert refs_problem(s, "main", MoveKind.INVITE, "c1", ("not a ref",), inv) == "ref_not_allowed"  # type: ignore[arg-type]


def test_a_commit_of_an_echo_of_another_childs_utterance_is_refused() -> None:
    c = activity()
    c.say()
    c.ok_speech("main", "u1", "c1")
    c.ok_speech("main", "u2", "c2")
    c.credit("main", "c1", "u1")
    echo = envelope(c.s, "main")[0]
    forged = Choice(MoveKind.ECHO_CHILD, echo.move_ref, "c1", (NicknameRef("c1"), OwnUtterance("c1", "u2")))
    move = c.move_for(forged)
    assert c.rej(CommitMove(c.cid(), 1, at(c.t), "main", move, c.s.version)) == "ref_missing"
    assert c.ok(CommitMove(c.cid(), 1, at(c.t), "main", c.move_for(echo), c.s.version))


def test_the_parameters_of_the_envelope_are_the_plans() -> None:
    plan = make_plan(GroupParams(cap=3))
    c = Class(plan)
    for i in range(1, 4):
        c.admit(f"c{i}")
    c.start()
    assert kinds(c)[0] is MoveKind.PHASE_INTRO


def test_an_echo_text_repeats_the_childs_words_through_the_own_slot() -> None:
    c = activity()
    c.say()
    c.ok_speech("main", "u1", "c1", text="apple")
    c.credit("main", "c1", "u1")
    move = c.move_for(envelope(c.s, "main")[0])
    assert move.text == "apple! We heard you." and "Kid1" not in move.text
    assert c.ok(CommitMove(c.cid(), 1, at(c.t), "main", move, c.s.version))
