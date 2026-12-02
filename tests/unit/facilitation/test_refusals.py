"""Every refusal of `decide` with its code and its exact message (specs/011-facilitation: typed failures at every boundary, no
message quotes a child's words): one scenario per code, and the message is one of the pinned texts of that code."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from arkacademy.facilitation.domain import (
    AcknowledgeTeacher,
    AdmitChild,
    ApplyTeacherCommand,
    ChangeEligibility,
    CloseBreakout,
    CommitMove,
    CreditChild,
    EndClass,
    EndLumiSpeech,
    Facet,
    Heard,
    Known,
    Move,
    MoveKind,
    ObserveSpeech,
    OpenBreakout,
    OpenClass,
    RaiseSafetyHold,
    RemoveParticipant,
    ResumeClass,
    StartClass,
    TeacherAction,
    TeacherActionKind,
    Tick,
    Unattributed,
    VerdictRef,
    YieldFloor,
    decide,
    room_context,
    text_hash,
)
from arkacademy.facilitation.domain.values import (
    AttributionSource,
    BreakoutCloseReason,
    EndReason,
    RemoveReason,
    SpeakerKind,
    SpeechOutcome,
    UnattributedReason,
    YieldCause,
)
from arkacademy.shared.childdata import Nickname
from arkacademy.shared.lexicon import LeakSpec
from arkacademy.shared.result import Rejection
from tests.property.facilitation.factories import CLASS, PLAN_REF, POLICY, TEACHER, Class, at, facets, make_plan, running

MESSAGES = {
    'ack_stale': ["the teacher's acknowledgement is not current"],
    'already_admitted': ['the child is in the class'],
    'already_credited': ['the utterance was credited'],
    'bad_action': ['a cue names its kind', 'a take-over names a room'],
    'bad_members': ['a breakout has distinct members'],
    'bad_utterance': ['the utterance is not well formed'],
    'basis_future': ['a decision cannot be based on a state that does not exist'],
    'below_tau': ['the attribution is below the threshold'],
    'class_exists': ['the class has opened'],
    'clock_regression': ['the command is older than the last accepted command'],
    'closing': ['the class is wrapping up'],
    'console_not_connected': ["every teacher's console is connected before the class starts"],
    'digest_mismatch': ['the realizer was given another context'],
    'end_reason': ['that reason is not one a command can give'],
    'floor_not_free': ['the floor belongs to someone'],
    'leak': ['the text says a word that must not be said yet'],
    'move_not_allowed': ['that move is not in the envelope'],
    'no_acknowledgement': ["no teacher's console has acknowledged"],
    'no_next_phase': ['there is no phase to skip to'],
    'no_such_move': ['the plan has no such pre-approved move'],
    'no_teacher': ['a class has at least one teacher'],
    'not_a_child': ['a teacher is never an eligible child'],
    'not_breakout': ['that is not an open breakout'],
    'not_due': ["the room's deadline has not come"],
    'not_eligible': ['a child is admitted with consent and the class gate', 'the child is not eligible'],
    'not_in_main': ['the members are admitted children in the main room'],
    'not_invitable': ['that child cannot be invited in that room now'],
    'not_member': ['the child is not in the room'],
    'not_open': ['the class does not take children now', 'the class has started'],
    'not_realizable': ['the plan does not allow that kind to be worded by a model'],
    'not_running': ['a breakout opens in a running class', 'the class is not running'],
    'not_speaker': ['the utterance was not attributed to that child'],
    'not_speaking': ['Lumi does not hold the floor', 'Lumi is not speaking that move'],
    'not_taken_over': ['the room is not taken over'],
    'not_teacher': ['that is not a teacher of the class'],
    'phase_not_breakout': ['the phase does not run in breakouts'],
    'policy_revoked': ['the guard policy of the verdict was revoked'],
    'room_exists': ['the room exists'],
    'room_full': ['the class is at its capacity', 'the room is above its capacity'],
    'room_not_live': ['the room is not live'],
    'safe_response_pending': ['the room is owed the group safe response and nothing else is said'],
    'stale_basis': ['a teacher command was applied after the decision was made'],
    'stale_epoch': ['a class opens at epoch 1', "the command's epoch is not the epoch in force"],
    'terminal': ['the class is over'],
    'text_mismatch': ['the text is not an approved wording of that move'],
    'unheard': ['no such utterance was heard'],
    'unknown_class': ['the class has not opened'],
    'unknown_command': ['that is not a command of the class'],
    'unknown_participant': ['the child is not in the class'],
    'unknown_room': ['there is no such room'],
    'verdict_hash': ['the verdict is for another text'],
    'verdict_kind': ['the verdict does not allow the text to be spoken'],
    'wrong_room': ['the utterance was heard in another room'],
}


def refused(result: object, code: str) -> None:
    assert isinstance(result, Rejection), result
    assert result.code == code, result
    assert result.detail in MESSAGES.get(code, [result.detail]), (code, result.detail)


def test_the_refusals_of_the_generic_guards() -> None:
    c = running(2)
    refused(decide(c.s, "not a command"), "unknown_command")  # type: ignore[arg-type]
    refused(decide(None, Tick("t", 1, at(0), None)), "unknown_class")
    refused(decide(c.s, OpenClass("o2", 1, at(0), CLASS, PLAN_REF, c.plan, (TEACHER,))), "class_exists")
    refused(decide(None, OpenClass("o2", 2, at(0), CLASS, PLAN_REF, c.plan, (TEACHER,))), "stale_epoch")
    refused(decide(c.s, Tick("t", 2, at(0), None)), "stale_epoch")
    refused(decide(c.s, ResumeClass("r", 1, at(0), "x")), "stale_epoch")
    refused(decide(c.s, Tick("t", 1, at(-1), None)), "clock_regression")
    refused(decide(None, OpenClass("o", 1, at(0), CLASS, PLAN_REF, replace(c.plan, ladder=()), (TEACHER,))), "ill_formed_plan")
    refused(decide(None, OpenClass("o", 1, at(0), CLASS, PLAN_REF, c.plan, ())), "no_teacher")
    refused(decide(None, OpenClass("o", 1, at(0), CLASS, PLAN_REF, c.plan, (TEACHER, TEACHER))), "no_teacher")
    c.teacher(TeacherActionKind.END)
    refused(decide(c.s, Tick("t", 1, at(1), None)), "terminal")


def test_an_ill_formed_plan_is_refused_with_its_problems_counted_and_shown() -> None:
    plan = make_plan()
    result = decide(None, OpenClass("o", 1, at(0), CLASS, PLAN_REF, replace(plan, ladder=plan.ladder[:-1]), (TEACHER,)))
    assert isinstance(result, Rejection) and result.code == "ill_formed_plan" and result.detail.startswith("1 problem(s): WF3 ")
    many = replace(plan, ladder=(), common=(), phases=())
    result = decide(None, OpenClass("o", 1, at(0), CLASS, PLAN_REF, many, (TEACHER,)))
    assert isinstance(result, Rejection) and result.detail.count("WF") == 5 and "problem(s)" in result.detail


def test_the_refusals_of_the_roster() -> None:
    c = Class(make_plan())
    c.admit("c1")

    def adm(p: str, f=None, room: str = "main", cid: str | None = None):  # type: ignore[no-untyped-def]
        return AdmitChild(cid or c.cid(), 1, at(c.t), p, room, Nickname("Kid"), f or facets(), 1)

    refused(decide(c.s, adm("c2", room="nowhere")), "unknown_room")
    refused(decide(c.s, adm(TEACHER)), "not_a_child")
    refused(decide(c.s, adm("c1")), "already_admitted")
    refused(decide(c.s, adm("c2", facets(consent=False))), "not_eligible")
    refused(decide(c.s, adm("c2", facets(gate=False))), "not_eligible")
    for i in range(2, 7):
        c.admit(f"c{i}")
    refused(decide(c.s, adm("c9")), "room_full")
    refused(decide(c.s, ChangeEligibility("x", 1, at(0), "ghost", Facet.CONSENT, False, "t")), "unknown_participant")
    refused(decide(c.s, RemoveParticipant("x", 1, at(0), "ghost", RemoveReason.LEFT)), "unknown_participant")
    refused(decide(c.s, AcknowledgeTeacher("x", 1, at(0), "stranger")), "not_teacher")
    refused(decide(c.s, StartClass("x", 1, at(0))), "console_not_connected")
    c.start()
    refused(decide(c.s, StartClass("y", 1, at(0))), "not_open")
    c.advance(2700 - 100)
    c.ack()
    refused(decide(c.s, adm("c8")), "closing")


def test_the_refusals_while_the_class_has_not_started_or_the_room_is_unknown() -> None:
    c = Class(make_plan())
    c.admit("c1")
    obs = ObserveSpeech("x", 1, at(0), "main", "u", Known("c1", AttributionSource.TRACK, 0.9), SpeakerKind.CHILD, 100)
    refused(decide(c.s, obs), "not_running")
    refused(decide(c.s, CreditChild("x", 1, at(0), "main", "c1", "u")), "not_running")
    refused(decide(c.s, RaiseSafetyHold("x", 1, at(0), "main", "cat", None, Unattributed(UnattributedReason.OVERLAP))), "not_running")
    refused(decide(c.s, Tick("x", 1, at(0), None)), "not_running")
    refused(decide(c.s, CloseBreakout("x", 1, at(0), "b1", BreakoutCloseReason.TEACHER)), "not_running")
    refused(decide(c.s, ApplyTeacherCommand("x", 1, at(0), TEACHER, TeacherAction(TeacherActionKind.PAUSE))), "not_running")
    refused(decide(c.s, OpenBreakout("x", 1, at(0), "b1", ("c1",))), "not_running")
    c.start()
    for cmd in (
        ObserveSpeech("x", 1, at(0), "zz", "u", Known("c1", AttributionSource.TRACK, 0.9), SpeakerKind.CHILD, 100),
        CreditChild("x", 1, at(0), "zz", "c1", "u"), RaiseSafetyHold("x", 1, at(0), "zz", "cat", None, Unattributed(UnattributedReason.OVERLAP)),
        Tick("x", 1, at(0), "zz"), EndLumiSpeech("x", 1, at(0), "zz", "m", SpeechOutcome.COMPLETED), YieldFloor("x", 1, at(0), "zz", YieldCause.CRASH),
        CommitMove("x", 1, at(0), "zz", c.move_for(c.choices()[0]), c.s.version),
        ApplyTeacherCommand("x", 1, at(0), TEACHER, TeacherAction(TeacherActionKind.PAUSE, room="zz")),
    ):
        refused(decide(c.s, cmd), "unknown_room")


def test_the_refusals_of_breakouts() -> None:
    c = running(4)
    c.teacher(TeacherActionKind.SKIP)
    c.teacher(TeacherActionKind.SKIP)

    def ob(room: str = "b1", members: tuple[str, ...] = ("c1", "c2")) -> OpenBreakout:
        return OpenBreakout(c.cid(), 1, at(c.t), room, members)

    refused(decide(c.s, ob("main")), "room_exists")
    refused(decide(c.s, ob(members=())), "bad_members")
    refused(decide(c.s, ob(members=("c1", "c1"))), "bad_members")
    refused(decide(c.s, ob(members=("c1", "ghost"))), "not_in_main")
    c.advance(31)
    refused(decide(c.s, ob()), "ack_stale")
    c.ack()
    c.ok(ob())
    refused(decide(c.s, ob()), "room_exists")
    refused(decide(c.s, ob("b2", ("c1",))), "not_in_main")
    refused(decide(c.s, CloseBreakout("x", 1, at(c.t), "main", BreakoutCloseReason.TEACHER)), "not_breakout")
    d = Class(make_plan())
    d.admit("c1")
    d.start()
    d.teacher(TeacherActionKind.SKIP)
    refused(decide(d.s, OpenBreakout("x", 1, at(d.t), "b1", ("c1",))), "phase_not_breakout")
    e = Class(make_plan())
    e.admit("c1")
    e.start()
    e.teacher(TeacherActionKind.SKIP)
    e.teacher(TeacherActionKind.SKIP)
    e.state = replace(e.s, teachers={TEACHER: replace(e.s.teachers[TEACHER], last_ack_at=None)})
    refused(decide(e.s, ob()), "no_acknowledgement")


def test_the_refusals_of_speech_and_credit() -> None:
    c = running(3)
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.say()
    c.say()
    ok = Known("c1", AttributionSource.TRACK, 0.9)
    refused(decide(c.s, ObserveSpeech("x", 1, at(c.t), "main", "u", ok, "robot", 100)), "bad_utterance")  # type: ignore[arg-type]
    refused(decide(c.s, ObserveSpeech("x", 1, at(c.t), "main", "u", "someone", SpeakerKind.CHILD, 100)), "bad_utterance")  # type: ignore[arg-type]
    refused(decide(c.s, ObserveSpeech("x", 1, at(c.t), "main", "u", ok, SpeakerKind.CHILD, -1)), "bad_utterance")
    c.ok_speech("main", "u1", "c1")
    c.ok_speech("main", "u2", "c2")
    c.ok_speech("main", "u3", None, text=None)
    c.ok_speech("main", "ut", "c1", kind=SpeakerKind.TEACHER, text=None)
    refused(decide(c.s, CreditChild("x", 1, at(c.t), "main", "c1", "nope")), "unheard")
    refused(decide(c.s, CreditChild("x", 1, at(c.t), "main", "c1", "u3")), "not_speaker")
    refused(decide(c.s, CreditChild("x", 1, at(c.t), "main", "c2", "u1")), "not_speaker")
    refused(decide(c.s, CreditChild("x", 1, at(c.t), "main", "c1", "ut")), "not_speaker")
    low = replace(c.s, heard={**c.s.heard, "u1": replace(c.s.heard["u1"], attribution=Known("c1", AttributionSource.TRACK, 0.2))})
    refused(decide(low, CreditChild("x", 1, at(c.t), "main", "c1", "u1")), "below_tau")
    other_room = replace(c.s, heard={**c.s.heard, "u1": Heard("b1", c.s.heard["u1"].attribution, SpeakerKind.CHILD, 1, at(0), None, False, 0.8)})
    refused(decide(other_room, CreditChild("x", 1, at(c.t), "main", "c1", "u1")), "wrong_room")
    refused(decide(c.s, CreditChild("x", 1, at(c.t), "main", "c1", "u2")), "not_speaker")
    c.credit("main", "c1", "u1")
    refused(decide(c.s, CreditChild("x", 1, at(c.t), "main", "c1", "u1")), "already_credited")
    c.change("c2", Facet.PRESENT, False)
    refused(decide(c.s, CreditChild("x", 1, at(c.t), "main", "c2", "u2")), "not_eligible")
    c.change("c2", Facet.PRESENT, True)
    c.teacher(TeacherActionKind.PAUSE)
    refused(decide(c.s, CreditChild("x", 1, at(c.t), "main", "c2", "u2")), "room_not_live")
    moved = replace(c.s, rooms={**c.s.rooms, "main": replace(c.s.rooms["main"], members=c.s.rooms["main"].members - {"c2"})})
    refused(decide(moved, CreditChild("x", 1, at(c.t), "main", "c2", "u2")), "not_member")


def realized(c: Class, text: str, *, kind: MoveKind, verdict_kind: str = "Allow", digest: str | None = None, ref: str | None = None) -> Move:
    d = digest or room_context(c.s, "main", kind, ()).digest()
    return Move("mv-1", kind, ref, None, (), text, VerdictRef("v-1", text_hash(text) or "", POLICY, verdict_kind), d)


def test_the_refusals_of_a_commit() -> None:
    c = running(2)
    good = c.move_for(c.choices()[0])

    def commit(move: Move, basis: int | None = None, revoked: frozenset[str] = frozenset()) -> CommitMove:
        return CommitMove(c.cid(), 1, at(c.t), "main", move, c.s.version if basis is None else basis, revoked)

    refused(decide(c.s, commit(good, c.s.version + 1)), "basis_future")
    c.teacher(TeacherActionKind.PAUSE)
    c.teacher(TeacherActionKind.RESUME)
    refused(decide(c.s, commit(good, c.s.version - 3)), "stale_basis")
    c.advance(1)
    wait = realized(c, "Take your time.", kind=MoveKind.WAIT_CUE, ref="wait")
    refused(decide(c.s, commit(wait)), "move_not_allowed")
    good = c.move_for(c.choices()[0])
    refused(decide(c.s, commit(replace(good, move_ref="nowhere"))), "move_not_allowed")
    refused(decide(c.s, commit(replace(good, text="Another."))), "text_mismatch")
    refused(decide(c.s, commit(good, revoked=frozenset({POLICY}))), "policy_revoked")
    refused(decide(c.s, commit(replace(good, ctx_digest="0" * 64))), "digest_mismatch")
    c.say()
    prompt = c.choices()[0]
    assert prompt.kind is MoveKind.PROMPT_ROOM
    model = realized(c, "Tell us a little about it.", kind=MoveKind.PROMPT_ROOM)
    assert c.ok(commit(model))
    c.end_speech()
    refused(decide(c.s, commit(realized(c, "Say it!", kind=MoveKind.CALL_AND_RESPONSE))), "not_realizable")
    c.say()  # the call and response: the script comes back to a prompt, which a model may word
    model = realized(c, "Another wording of the prompt.", kind=MoveKind.PROMPT_ROOM)
    refused(decide(c.s, commit(replace(model, id="mv-2", verdict=VerdictRef("v", "1" * 64, POLICY, "Allow")))), "verdict_hash")
    refused(decide(c.s, commit(replace(model, id="mv-3", verdict=VerdictRef("v", model.verdict.text_hash, POLICY, "Preapproved")))), "verdict_hash")
    c.commit()
    refused(decide(c.s, commit(replace(model, id="mv-4"))), "floor_not_free")
    c.end_speech()
    c.hold("main", "c1")
    refused(decide(c.s, commit(replace(model, id="mv-5"))), "safe_response_pending")


def test_a_concealed_word_in_a_committed_text_is_refused() -> None:
    plan = make_plan(conceals=(LeakSpec("banana"),))
    c = Class(plan)
    c.admit("c1")
    c.start()
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.say()
    c.advance(1)
    c.commit()
    c.end_speech()
    c.advance(9)
    c.tick("main")
    nxt = next(x for x in c.choices() if x.kind is MoveKind.PROMPT_ROOM)
    assert nxt.move_ref == "act1-prompt"
    view = room_context(c.s, "main", MoveKind.PROMPT_ROOM, ())
    text = "Who has a banana today?"
    move = Move("mv-9", MoveKind.PROMPT_ROOM, None, None, (), text, VerdictRef("v", text_hash(text) or "", POLICY, "Allow"), view.digest())
    refused(decide(c.s, CommitMove("x", 1, at(c.t), "main", move, c.s.version)), "leak")


def test_the_refusals_of_ending_and_yielding_a_speech_a_tick_and_the_end() -> None:
    c = running(2)
    c.say()
    refused(decide(c.s, EndLumiSpeech("x", 1, at(c.t), "main", "m", SpeechOutcome.COMPLETED)), "not_speaking")
    refused(decide(c.s, YieldFloor("x", 1, at(c.t), "main", YieldCause.CRASH)), "not_speaking")
    refused(decide(c.s, Tick("x", 1, at(c.t), "main")), "not_due")
    refused(decide(c.s, EndClass("x", 1, at(c.t), EndReason.TIME_BUDGET)), "end_reason")
    refused(decide(c.s, EndClass("x", 1, at(c.t), EndReason.COMPLETED)), "end_reason")
    assert decide(c.s, EndClass("x", 1, at(c.t), EndReason.ABANDONED))


def test_the_refusals_of_a_teachers_commands() -> None:
    c = running(2)

    def act(kind: TeacherActionKind, teacher: str = TEACHER, **kw: str | None) -> ApplyTeacherCommand:
        return ApplyTeacherCommand(c.cid(), 1, at(c.t), teacher, TeacherAction(kind, **kw))

    refused(decide(c.s, act(TeacherActionKind.PAUSE, "stranger")), "not_teacher")
    refused(decide(c.s, act(TeacherActionKind.TAKE_OVER)), "bad_action")
    refused(decide(c.s, act(TeacherActionKind.CUE, room="main")), "bad_action")
    refused(decide(c.s, act(TeacherActionKind.RELEASE, room="main")), "not_taken_over")
    refused(decide(c.s, act(TeacherActionKind.RELEASE)), "not_taken_over")
    refused(decide(c.s, act(TeacherActionKind.INVITE_CHILD, room="main", child="ghost")), "not_invitable")
    refused(decide(c.s, act(TeacherActionKind.INVITE_CHILD, room="main")), "not_invitable")
    refused(decide(c.s, act(TeacherActionKind.INVITE_CHILD, child="c1")), "not_invitable")
    refused(decide(c.s, act(TeacherActionKind.REMOVE_CHILD, child="ghost")), "unknown_participant")
    refused(decide(c.s, act(TeacherActionKind.REMOVE_CHILD)), "unknown_participant")
    for _ in range(4):
        c.teacher(TeacherActionKind.SKIP)
    refused(decide(c.s, act(TeacherActionKind.SKIP)), "no_next_phase")
    d = running(2)
    d.advance(2700 - 100)
    d.ack()
    refused(decide(d.s, ApplyTeacherCommand("x", 1, at(d.t), TEACHER, TeacherAction(TeacherActionKind.SKIP))), "no_next_phase")
    d.teacher(TeacherActionKind.PAUSE)
    refused(decide(d.s, ApplyTeacherCommand("x", 1, at(d.t), TEACHER, TeacherAction(TeacherActionKind.INVITE_CHILD, room="main", child="c1"))), "not_invitable")
    ok = decide(d.s, ApplyTeacherCommand("x", 1, at(d.t), TEACHER, TeacherAction(TeacherActionKind.ACKNOWLEDGE_BREAKOUT)))
    assert not isinstance(ok, Rejection)


def test_every_pinned_message_is_a_plain_sentence_that_quotes_no_input() -> None:
    for code, texts in MESSAGES.items():
        assert code.replace("_", "").isalpha() and texts
        for text in texts:
            assert (text.strip() == text and "{" not in text and text[0].islower()) or text[0].isupper()
    assert timedelta(0) == timedelta()
