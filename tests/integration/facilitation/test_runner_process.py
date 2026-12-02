"""The process invariants through the application layer (specs/011-facilitation invariants.md FAC-P1, FAC-P2, FAC-P4, Integration): the
room runner, the committer and the in-memory store with the repository's guarantees, the gateway's hash check, the fake model and the
guards; crashes at every node of the room turn graph, a zombie, the deadman. Synthetic only."""

from __future__ import annotations

import pytest

from arkacademy.facilitation.application.committer import Committed
from arkacademy.facilitation.application.realization import ModelRealizer
from arkacademy.facilitation.application.runner import Crash, RoomObservation
from arkacademy.facilitation.application.speakable import _BUILDING, RoomSpeakable
from arkacademy.facilitation.application.stored import StoredEvent
from arkacademy.facilitation.domain import (
    ApplyTeacherCommand,
    ChildCredited,
    FloorKind,
    Known,
    MoveCommitted,
    MoveKind,
    RoomMode,
    TeacherAction,
    TeacherActionKind,
    Unattributed,
    rehydrate,
)
from arkacademy.facilitation.domain.values import AttributionSource, SpeakerKind, SpeechOutcome, UnattributedReason
from arkacademy.facilitation.testing import ScriptedModel
from arkacademy.shared.result import Rejection
from tests.integration.facilitation.app_harness import PLAN, World
from tests.property.facilitation import oracles as o
from tests.property.facilitation.factories import CLASS, TEACHER, at

PLAN_TEXTS = {ln.text for p in PLAN.phases for m in (*p.moves, *PLAN.ladder, *PLAN.common, *PLAN.scripts) for ln in m.lines}


def settle(w: World, r, rounds: int = 6) -> None:  # type: ignore[no-untyped-def]
    """Say what is due, ending each speech, `rounds` times."""
    for _ in range(rounds):
        spoke = r.step()
        f = w.s.rooms["main"].floor
        if f.kind is FloorKind.LUMI and f.ref:
            r.on_speech_ended(f.ref)
        w.clock.advance(1)
        if not spoke and f.kind is not FloorKind.LUMI:
            break


def realizer(w: World, *answers: object) -> ModelRealizer:
    return ModelRealizer(ScriptedModel(list(answers)))


def runner_with_model(w: World, *answers: object, **kw: object):  # type: ignore[no-untyped-def]
    r = w.runner(**kw)
    r._realizer = realizer(w, *answers)
    return r


# --- FAC-P1: guarded speech ----------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-P1", "integration")
def test_every_text_the_gateway_is_asked_to_say_is_a_committed_move_with_a_valid_verdict() -> None:
    w = World()
    r = runner_with_model(w, "Tell us your favourite word.", "A second wording that the guard blocks: forbidden", "Another good line.")
    w.guard.blocked = ("forbidden",)
    for _ in range(10):
        settle(w, r, 2)
    committed = {s.event.move.text: s.event.move for s in w.store.stored(CLASS) if isinstance(s.event, MoveCommitted)}
    assert w.gateway.spoken and all(text in committed for _, text in w.gateway.spoken)
    for text, move in committed.items():
        assert move.verdict.kind in ("Allow", "Preapproved") and (move.verdict.kind == "Preapproved" or text in w.guard.checked)
    assert all(text in PLAN_TEXTS or text in w.guard.checked for _, text in w.gateway.spoken)
    assert not any("forbidden" in text for _, text in w.gateway.spoken)


@pytest.mark.invariant("FAC-P1", "integration")
def test_a_move_the_teacher_took_away_between_commit_and_speak_is_never_spoken() -> None:
    w = World()
    seen = {"done": False}

    def teacher_takes_over(point: str) -> None:
        if point == "speak.before" and not seen["done"]:
            seen["done"] = True
            w.committer.apply(CLASS, ApplyTeacherCommand("take", 1, at(5), TEACHER, TeacherAction(TeacherActionKind.TAKE_OVER, room="main")))

    r = w.runner(hook=teacher_takes_over)
    assert r.step() is False and w.gateway.spoken == []
    assert w.s.rooms["main"].mode is RoomMode.TAKEN_OVER and w.s.rooms["main"].floor.kind is FloorKind.TEACHER


@pytest.mark.invariant("FAC-P1", "integration")
def test_the_gateway_refuses_a_text_whose_hash_is_not_the_verdicts() -> None:
    w = World()
    r = w.runner()
    r.step()
    stored = next(s for s in w.store.stored(CLASS) if isinstance(s.event, MoveCommitted))
    from dataclasses import replace

    move = stored.event.move  # type: ignore[union-attr]
    forged = replace(stored.event, move=replace(move, verdict=replace(move.verdict, kind="Allow", text_hash="0" * 64), text="Another text."))
    speakable = RoomSpeakable(_BUILDING, StoredEvent(CLASS, stored.index, forged))  # built around the guard to test the gateway on its own
    assert w.gateway.speak(speakable).code == "hash_mismatch" and w.gateway.spoken == [("main", "Welcome to warm.")]
    assert w.gateway.speak("a canned string").code == "not_speakable"


@pytest.mark.invariant("FAC-P1", "integration")
def test_after_a_safety_flag_only_the_group_safe_response_is_said_and_the_teacher_is_told() -> None:
    w = World()
    r = w.runner()
    settle(w, r, 3)
    r.observe(RoomObservation("main", "uf", Unattributed(UnattributedReason.OVERLAP), SpeakerKind.UNKNOWN, 800, "I will hurt myself"))
    room = w.s.rooms["main"]
    assert room.mode is RoomMode.SAFETY_HOLD and room.safe_pending == "grp.safe.pause" and w.alerts.sent[-1].kind == "SafetyHoldRaised"
    spoken_before = len(w.gateway.spoken)
    assert r.step() is True and w.gateway.spoken[spoken_before:] == [("main", "Let us pause for a moment.")]
    assert r.step() is False  # silent until a teacher resumes
    assert not any(isinstance(s.event, ChildCredited) for s in w.store.stored(CLASS))


# --- FAC-P2: totality ----------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-P2", "integration")
def test_a_model_that_fails_blocks_or_times_out_still_leaves_the_room_a_move_after_k_r_attempts() -> None:
    for answers in ((None,), ("bad {slot}",), (RuntimeError,), ("Blocked line forbidden",), ("",)):
        w = World()
        w.guard.blocked = ("forbidden",)
        r = runner_with_model(w, *answers)
        settle(w, r, 2)  # the introduction, then the prompt a model may word
        model = r._realizer._model  # type: ignore[union-attr]
        assert model.calls == PLAN.params.realize_attempts, answers  # at most k_r attempts, the last text is the pre-approved one
        last = [s.event.move for s in w.store.stored(CLASS) if isinstance(s.event, MoveCommitted)][-1]
        assert last.kind is MoveKind.PROMPT_ROOM and last.verdict.kind == "Preapproved" and last.text in PLAN_TEXTS


@pytest.mark.invariant("FAC-P2", "integration")
def test_the_timer_is_written_in_the_transaction_of_the_events_and_a_death_after_it_loses_nothing() -> None:
    w = World()
    r = w.runner()

    def die(class_id: str) -> None:
        raise Crash("after_append")

    r.step()
    w.store.after_append = die
    w.clock.advance(5)  # the deadline of the new floor state differs from the old timer
    with pytest.raises(Crash):
        r.on_speech_ended(w.s.rooms["main"].floor.ref)  # type: ignore[arg-type]
    state = w.s
    assert w.store.timers[(CLASS, "main")] == state.rooms["main"].deadline is not None  # rows and timers are both there
    w.store.after_append = None


@pytest.mark.invariant("FAC-P2", "integration")
def test_a_lost_timer_leaves_a_late_one_productive_and_a_duplicate_applies_once() -> None:
    w = World()
    r = w.runner()
    w.clock.advance(21)
    first = r.on_timer("t-1", "main")
    assert isinstance(first, Committed) and any(isinstance(e, MoveCommitted) for e in first.events)  # the runner was silent: the timer speaks
    again = r.on_timer("t-1", "main")
    assert isinstance(again, Committed) and again.adopted
    assert sum(isinstance(s.event, MoveCommitted) for s in w.store.stored(CLASS)) == 1


@pytest.mark.invariant("FAC-P2", "integration")
def test_a_hand_back_commits_with_its_alert_and_the_silence_of_a_room_with_one_child_ends_in_a_move() -> None:
    w = World(children=1)
    r = w.runner()
    for _ in range(40):
        w.clock.advance(21)
        r.on_timer(f"t{_}", "main")
        f = w.s.rooms["main"].floor
        if f.kind is FloorKind.LUMI and f.ref:
            r.on_speech_ended(f.ref)
        if w.s.rooms["main"].mode is not RoomMode.LIVE:
            break
    assert w.s.rooms["main"].mode is RoomMode.HANDED_BACK or any(isinstance(s.event, MoveCommitted) for s in w.store.stored(CLASS))
    assert all(a.kind == "HandedBack" for a in w.alerts.sent)


# --- FAC-P4: crash-consistent resume -----------------------------------------------------------------------------------------------------

POINTS = ("record.before", "record.after_store", "decide.after_store", "realize.after_store", "commit.before", "commit.after_store",
          "speak.before", "speak.after")


def script(w: World, r, upto: int) -> None:  # type: ignore[no-untyped-def]
    """Rounds of the room: the first activity (round robin) is entered, then the runner moves, the child invited answers aloud."""
    if w.s.cursor == 0:
        r.step()
        f0 = w.s.rooms["main"].floor
        if f0.kind is FloorKind.LUMI and f0.ref:
            r.on_speech_ended(f0.ref)
        w.committer.apply(CLASS, ApplyTeacherCommand("skip", w.s.epoch, w.clock.now(), TEACHER, TeacherAction(TeacherActionKind.SKIP)))
    for i in range(upto):
        r.step()
        f = w.s.rooms["main"].floor
        if f.kind is FloorKind.LUMI and f.ref:
            r.on_speech_ended(f.ref)
        f = w.s.rooms["main"].floor
        if f.kind is FloorKind.CHILD and f.ref:
            r.observe(w.says(f.ref, f"w{i}"))
        w.clock.advance(1)


@pytest.mark.invariant("FAC-P4", "integration")
@pytest.mark.parametrize("point", POINTS)
@pytest.mark.parametrize("answers", [(), ("Tell us about your day.",)])
def test_a_worker_killed_at_every_node_resumes_from_the_store_and_the_class_goes_on(point: str, answers: tuple[str, ...]) -> None:
    w = World()
    steady = World()
    rs = steady.runner()
    rs._realizer = realizer(steady, *answers)
    script(steady, rs, 12)
    r = w.runner(crash_at=point)
    r._realizer = realizer(w, *answers)
    crashed = False
    for i in range(12):
        try:
            script(w, r, 1)
        except Crash:
            crashed = True
            break
        if i == 11:
            break
    assert crashed or (point == "realize.after_store" and not answers)  # a point on a path the script took
    before = w.s
    zombie_epoch = before.epoch
    revived = w.runner(connection_id="conn-2")  # a new worker reads the store; the checkpoint is a cache it drops
    revived._realizer = realizer(w, *answers)
    assert isinstance(revived.resume("conn-2"), Committed)
    after = w.s
    assert after.epoch == zombie_epoch + 1 and all(x.floor.kind is not FloorKind.CHILD for x in after.rooms.values())
    stale = w.committer.apply(CLASS, ApplyTeacherCommand("z", zombie_epoch, at(900), TEACHER, TeacherAction(TeacherActionKind.PAUSE)))
    assert isinstance(stale, Rejection) and stale.code == "stale_epoch"
    script(w, revived, 12)
    s = w.s
    assert o.j1(s) and o.j2(s) and rehydrate(e.event for e in w.store.stored(CLASS)) == s
    committed = [x.event.move.text for x in w.store.stored(CLASS) if isinstance(x.event, MoveCommitted)]
    assert all(text in committed for _, text in w.gateway.spoken)  # whatever was said was committed first
    ids_ = [x.event.move.id for x in w.store.stored(CLASS) if isinstance(x.event, MoveCommitted)]
    assert len(ids_) == len(set(ids_))  # no move twice
    assert w.s.cursor >= 0 and steady.s.status == s.status


@pytest.mark.invariant("FAC-P4", "integration")
def test_a_zombie_runner_writes_and_says_nothing_once_it_has_been_replaced() -> None:
    w = World()
    old = w.runner()
    old.step()
    new = w.runner(connection_id="conn-2")
    new.resume("conn-2")
    spoken = len(w.gateway.spoken)
    committed = len(w.store.stored(CLASS))
    assert old.step() is False and old.fenced
    old.observe(w.says("c1", "uz"))
    assert len(w.gateway.spoken) == spoken and len(w.store.stored(CLASS)) == committed
    assert old.on_timer("zz", "main") is None


@pytest.mark.invariant("FAC-P4", "integration")
def test_a_redelivered_observation_and_a_replayed_resume_apply_once() -> None:
    w = World()
    r = w.runner()
    settle(w, r, 3)
    r.step()
    f = w.s.rooms["main"].floor
    if f.kind is FloorKind.LUMI and f.ref:
        r.on_speech_ended(f.ref)
    obs = RoomObservation("main", "u-1", Known("c1", AttributionSource.TRACK, 0.95), SpeakerKind.CHILD, 800, "apple")
    r.observe(obs)
    n = len(w.store.stored(CLASS))
    r.observe(obs)
    r.observe(obs)
    assert len(w.store.stored(CLASS)) == n
    other = w.runner(connection_id="conn-2")
    other.resume("conn-2")
    epoch = w.s.epoch
    other.resume("conn-2")  # the same connection's resume delivered twice
    assert w.s.epoch == epoch


@pytest.mark.invariant("FAC-P4", "integration")
def test_the_deadman_closes_the_room_when_the_runner_stops_and_lumi_says_nothing_into_it() -> None:
    w = World()
    r = w.runner()
    w.gateway.heartbeat("conn-1", 1, 100.0)
    assert not w.gateway.deadman(114.0, 15) and not w.gateway.closed
    assert w.gateway.deadman(116.0, 15) and w.gateway.closed
    assert r.step() is False or w.gateway.spoken == []
    assert w.s.rooms["main"].mode is RoomMode.LIVE  # the console, not the store, tells the teacher (FAC-P4 S-P4.5)


@pytest.mark.invariant("FAC-P4", "integration")
def test_a_stale_checkpoint_does_not_move_the_epoch_of_a_new_runner() -> None:
    w = World()
    old = w.runner()
    old.step()
    w.runner(connection_id="conn-2").resume("conn-2")
    stale_cp = w.checkpoints.read(CLASS, "main")
    assert stale_cp is not None
    fresh = w.runner(connection_id="conn-3")
    assert fresh.epoch == w.s.epoch  # read from the store, never from the cache
    w.checkpoints.write(CLASS, "main", {**stale_cp, "epoch": 1})
    assert w.runner(connection_id="conn-4").epoch == w.s.epoch


@pytest.mark.invariant("FAC-I6", "integration")
def test_the_stop_floor_ends_a_turn_without_evidence_and_an_unattributed_or_low_confidence_voice_credits_nobody() -> None:
    w = World()
    r = w.runner()
    for _ in range(3):
        settle(w, r, 1)
    r.step()
    f = w.s.rooms["main"].floor
    if f.kind is FloorKind.LUMI and f.ref:
        r.on_speech_ended(f.ref)
    for i in range(4):
        if w.s.rooms["main"].floor.kind is FloorKind.CHILD:
            who = w.s.rooms["main"].floor.ref or "c1"
            r.observe(w.says(who, f"d{i}", text="no"))
            break
        r.step()
        f = w.s.rooms["main"].floor
        if f.kind is FloorKind.LUMI and f.ref:
            r.on_speech_ended(f.ref)
    r.observe(RoomObservation("main", "ug", Unattributed(UnattributedReason.OVERLAP), SpeakerKind.CHILD, 800, "apple"))
    r.observe(w.says("c2", "ul", conf=0.5))
    r.observe(RoomObservation("main", "ut", Unattributed(UnattributedReason.UNKNOWN_SPEAKER), SpeakerKind.TEACHER, 800, "words"))
    assert not any(isinstance(s.event, ChildCredited) for s in w.store.stored(CLASS))
    assert all(h.text is None for h in w.s.heard.values())


def test_a_known_child_who_answers_is_credited_once_even_when_the_answer_is_redelivered() -> None:
    w = World()
    r = w.runner()
    settle(w, r, 2)
    r.observe(w.says("c1", "u9"))
    r.observe(w.says("c1", "u9"))
    assert sum(isinstance(s.event, ChildCredited) for s in w.store.stored(CLASS)) == 1
    assert w.s.heard["u9"].text is not None and SpeechOutcome.COMPLETED.value == "Completed"
    pause = w.committer.apply(CLASS, ApplyTeacherCommand("p", 1, at(50), TEACHER, TeacherAction(TeacherActionKind.PAUSE)))
    assert not isinstance(pause, Rejection) and r.step() is False


@pytest.mark.invariant("FAC-P2", "integration")
def test_the_attempt_counter_survives_a_restart_of_the_worker_so_the_model_is_called_at_most_k_r_times_for_a_move() -> None:
    w = World()
    first = runner_with_model(w, None, crash_at="realize.after_store")
    first.step()  # the introduction
    f = w.s.rooms["main"].floor
    first.on_speech_ended(f.ref)  # type: ignore[arg-type]
    with pytest.raises(Crash):
        first.step()
    second = runner_with_model(w, None)  # the same class, the same version, the checkpoint kept: a restart that is no resume
    second._realizer = ModelRealizer(ScriptedModel([None]))
    second.step()
    calls = first._realizer._model.calls + second._realizer._model.calls  # type: ignore[union-attr]
    assert calls == PLAN.params.realize_attempts - 1  # the attempt that died was counted before the model was called (at most one is lost)
