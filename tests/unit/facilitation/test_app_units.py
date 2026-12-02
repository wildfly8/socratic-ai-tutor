"""The application layer's pieces, one at a time (specs/011-facilitation T041 to T047): ids, the speakable, the checkpoint, the committer,
the realizer, the store and the projections."""

from __future__ import annotations

import pytest

from arkacademy.facilitation.adapters.memory import FakeGate, InMemoryClassStore, MemoryCheckpoints
from arkacademy.facilitation.application import ids
from arkacademy.facilitation.application.checkpoint import RoomTurnState
from arkacademy.facilitation.application.committer import ClassCommitter, Committed
from arkacademy.facilitation.application.console import ConsoleService
from arkacademy.facilitation.application.ports import Draft, MoveIntent, RealizationFailure
from arkacademy.facilitation.application.projections import console_view, practice_payload
from arkacademy.facilitation.application.realization import ModelRealizer, build_prompt
from arkacademy.facilitation.application.speakable import NotSpeakable, RoomSpeakable
from arkacademy.facilitation.application.stored import StoredEvent
from arkacademy.facilitation.domain import ChildCredited, MoveCommitted, MoveKind, TeacherAction, TeacherActionKind, Tick, room_context
from arkacademy.facilitation.testing import FakeClock, RecordingAlerts, ScriptedModel
from arkacademy.shared.result import Rejection
from tests.integration.facilitation.app_harness import World
from tests.property.facilitation.factories import CLASS, at

# --- ids ---------------------------------------------------------------------------------------------------------------------------


@pytest.mark.invariant("FAC-P4", "unit")
def test_a_command_id_is_a_function_of_its_cause_and_never_of_a_counter() -> None:
    a = ids.move_id("cls", "main-v7")
    assert a == ids.move_id("cls", "main-v7") and a != ids.move_id("cls", "main-v8") and a != ids.move_id("cls", "main-v7", 1)
    assert len(a) == 64 and ids.observation_id("cls", "u1") == ids.observation_id("cls", "u1") != ids.credit_id("cls", "u1")
    kinds = {ids.flag_id("c", "x"), ids.teacher_id("c", "x"), ids.timer_id("c", "x"), ids.resume_id("c", "x"), ids.speech_end_id("c", "x"),
             ids.observation_id("c", "x"), ids.credit_id("c", "x"), ids.move_id("c", "x")}
    assert len(kinds) == 8
    for bad in (lambda: ids.command_id("", "k", "c"), lambda: ids.command_id("c", "k", "c", -1), lambda: ids.command_id("c", "k", "c", True)):
        with pytest.raises(ValueError):
            bad()


# --- the speakable -----------------------------------------------------------------------------------------------------------------


def committed_move(world: World) -> StoredEvent:
    r = world.runner()
    r.step()
    return next(s for s in reversed(world.store.stored(CLASS)) if isinstance(s.event, MoveCommitted))


@pytest.mark.invariant("FAC-P1", "unit")
def test_only_a_committed_move_with_a_valid_verdict_can_be_spoken() -> None:
    w = World()
    stored = committed_move(w)
    s = RoomSpeakable.from_committed(stored)
    assert s.text == "Welcome to warm." and s.room == "main" and s.verdict_kind == "Preapproved" and s.move_ref == "warm-intro"
    assert "Welcome" not in repr(s) and s.to_message()["text_hash"] == s.text_hash and s.event_id == stored.event_id
    with pytest.raises(TypeError):
        RoomSpeakable(object(), stored)
    with pytest.raises(NotSpeakable) as e:
        RoomSpeakable.from_committed(w.store.stored(CLASS)[0])  # ClassOpened: not a move
    assert e.value.code == "not_a_committed_move"
    with pytest.raises(NotSpeakable) as e2:
        RoomSpeakable.from_committed(stored, frozenset({stored.event.move.verdict.policy_version}))  # type: ignore[union-attr]
    assert e2.value.code == "policy_revoked"


@pytest.mark.invariant("FAC-P1", "unit")
def test_a_forged_event_is_refused_by_the_speakable() -> None:
    from dataclasses import replace

    w = World()
    stored = committed_move(w)
    move = stored.event.move  # type: ignore[union-attr]
    for forged, code in ((replace(move, verdict=replace(move.verdict, kind="Block")), "verdict_kind"),
                         (replace(move, verdict=replace(move.verdict, kind="Allow"), text="Another text"), "verdict_hash"),
                         (replace(move, move_ref=None), "not_preapproved")):
        event = replace(stored.event, move=forged)
        with pytest.raises(NotSpeakable) as e:
            RoomSpeakable.from_committed(StoredEvent(CLASS, stored.index, event))
        assert e.value.code == code


# --- the checkpoint ----------------------------------------------------------------------------------------------------------------


def test_a_checkpoint_round_trips_and_a_foreign_value_is_nothing() -> None:
    s = RoomTurnState("main", "realize", 2, "conn-1", "main-v9", 1, True)
    assert RoomTurnState.from_json(s.to_json()) == s
    for bad in (None, [], {}, {**s.to_json(), "node": "nope"}, {**s.to_json(), "extra": 1}, {**s.to_json(), "epoch": "x"}):
        assert RoomTurnState.from_json(bad) is None
    assert set(s.to_json()) == {"room", "node", "epoch", "connection_id", "cause", "attempts", "in_flight"}  # no floor, no roster (S-P4.1)


def test_the_memory_checkpoints_replace_and_delete() -> None:
    c = MemoryCheckpoints()
    assert c.read("a", "main") is None
    c.write("a", "main", {"x": 1})
    c.write("a", "main", {"y": 2})
    assert c.read("a", "main") == {"y": 2}
    c.delete("a", "main")
    c.delete("a", "main")
    assert c.read("a", "main") is None


# --- the committer and the store ---------------------------------------------------------------------------------------------------


def test_the_committer_adopts_a_known_id_retries_a_lost_race_and_returns_refusals() -> None:
    w = World()
    cmd = Tick("t-1", 1, at(60), "main")
    first = w.committer.apply(CLASS, cmd)
    assert isinstance(first, Committed) and not first.adopted
    again = w.committer.apply(CLASS, cmd)
    assert isinstance(again, Committed) and again.adopted and again.events == first.events
    assert w.committer.commit(CLASS, lambda s: None) is None
    assert isinstance(w.committer.apply(CLASS, Tick("t-2", 9, at(61), None)), Rejection)
    assert isinstance(w.committer.apply("nope", Tick("t-3", 1, at(61), None)), Rejection)
    races = {"n": 0}

    class Racing(InMemoryClassStore):
        def execute(self, class_id, command, *, expected_version=None):  # type: ignore[no-untyped-def]
            races["n"] += 1
            return super().execute(class_id, command, expected_version=(expected_version or 0) - 1 if races["n"] < 3 else expected_version)

    racing = Racing()
    racing.rows, racing.gate = w.store.rows, w.store.gate
    out = ClassCommitter(racing).apply(CLASS, Tick("t-4", 1, at(62), None))
    assert isinstance(out, Committed) and races["n"] == 3
    stuck = Racing()
    stuck.rows = w.store.rows
    races["n"] = -100
    out = ClassCommitter(stuck, retries=2).apply(CLASS, Tick("t-5", 1, at(63), None))
    assert isinstance(out, Rejection) and out.code == "conflict"


@pytest.mark.invariant("FAC-I1", "unit")
def test_the_class_gate_refuses_a_child_who_was_revoked_and_nothing_is_written() -> None:
    w = World()
    r = w.runner()
    r.step()
    f = w.s.rooms["main"].floor
    r.on_speech_ended(f.ref)  # type: ignore[arg-type]
    r.on_timer("a", "main")
    w.store.gate.revoked.add("c1")
    before = len(w.store.stored(CLASS))
    w.clock.advance(30)
    for _ in range(4):
        r.on_timer(f"b{_}", "main")
    for _ in range(6):
        r.step()
        f = w.s.rooms["main"].floor
        if f.ref and f.kind.value == "Lumi":
            r.on_speech_ended(f.ref)
    assert not any(isinstance(s.event, MoveCommitted) and s.event.move.addressee == "c1" for s in w.store.stored(CLASS)[before:])
    out = w.committer.apply(CLASS, Tick("x", 1, at(500), None))
    assert not isinstance(out, Rejection) or out.code != "gate_refused"
    assert FakeGate().check_for_class("c9")


def test_alerts_are_sent_after_the_commit_that_wrote_them_and_not_for_an_adopted_one() -> None:
    w = World()
    r = w.runner()
    for _ in range(3):
        r.step()
        f = w.s.rooms["main"].floor
        if f.kind.value == "Lumi":
            r.on_speech_ended(f.ref)  # type: ignore[arg-type]
    from arkacademy.facilitation.domain import RaiseSafetyHold, Unattributed
    from arkacademy.facilitation.domain.values import UnattributedReason

    hold = RaiseSafetyHold("h-1", 1, at(40), "main", "cat", "u", Unattributed(UnattributedReason.OVERLAP))
    w.committer.apply(CLASS, hold)
    w.committer.apply(CLASS, hold)
    kinds = [a.kind for a in w.alerts.sent]
    assert kinds == ["SafetyHoldRaised"] and w.alerts.sent[0].room == "main" and w.alerts.sent[0].nickname is None


# --- the realizer ------------------------------------------------------------------------------------------------------------------


def view(w: World):  # type: ignore[no-untyped-def]
    return room_context(w.s, "main", MoveKind.PROMPT_ROOM, ())


@pytest.mark.invariant("FAC-P2", "unit")
def test_a_realizer_failure_is_a_typed_failure_never_an_exception() -> None:
    w = World()
    intent = MoveIntent("main", MoveKind.PROMPT_ROOM, "warm-prompt")

    def run(answer: object, **kw: object):  # type: ignore[no-untyped-def]
        return ModelRealizer(ScriptedModel([answer]), **kw).realize(intent, view(w), timeout_s=1)  # type: ignore[arg-type]

    assert run("Tell us a word.") == Draft("Tell us a word.", "model-synthetic")
    assert run(None) == RealizationFailure("timeout") and run(TimeoutError) == RealizationFailure("timeout")
    assert run(RuntimeError) == RealizationFailure("refused") and run("   ") == RealizationFailure("empty")
    assert run("x" * 201) == RealizationFailure("invalid") and run("Say {nickname}") == RealizationFailure("invalid")
    assert run("A banana!", forbidden=frozenset({"banana"})) == RealizationFailure("invalid")
    assert run("Kid2, go!", other_nicknames=frozenset({"Kid2"})) == RealizationFailure("invalid")
    assert ModelRealizer(ScriptedModel([])).realize(intent, view(w), timeout_s=1) == RealizationFailure("timeout")


def test_the_prompt_holds_the_moves_kind_its_items_and_nothing_of_the_ledger() -> None:
    w = World()
    p = build_prompt(MoveIntent("main", MoveKind.PROMPT_ROOM, "x"), view(w))
    assert p.startswith("move=PromptRoom\nphase=warm\n") and "recent=" in p and "turns" not in p and "Kid" not in p


# --- the projections and the console -------------------------------------------------------------------------------------------------


def test_the_console_view_shows_the_roster_the_rooms_and_the_plan_and_no_words() -> None:
    w = World()
    r = w.runner()
    r.step()
    r.on_speech_ended(w.s.rooms["main"].floor.ref)  # type: ignore[arg-type]
    r.observe(w.says("c1", "u1", text="private words"))
    v = console_view(w.s, now=at(1), runner_heartbeat_at=at(0))
    assert v["phase"] == {"id": "warm", "kind": "WarmUp", "index": 0, "of": 5} and v["status"] == "Running" and not v["facilitator_lost"]
    assert [x["nickname"] for x in v["roster"]] == ["Kid1", "Kid2", "Kid3"] and all(x["eligible"] and x["present"] for x in v["roster"])
    assert v["rooms"]["main"]["mode"] == "Live" and v["rooms"]["main"]["members"] == ["c1", "c2", "c3"]
    assert "private words" not in repr(v) and "turns" not in repr(v)
    assert console_view(w.s, now=at(16), runner_heartbeat_at=at(0))["facilitator_lost"]
    assert console_view(w.s, now=at(1))["facilitator_lost"]


def test_a_practice_row_is_evidence_of_practice_never_of_mastery() -> None:
    w = World()
    r = w.runner()
    r.step()
    r.on_speech_ended(w.s.rooms["main"].floor.ref)  # type: ignore[arg-type]
    r.observe(w.says("c1", "u1", conf=0.9))
    credited = next(s.event for s in w.store.stored(CLASS) if isinstance(s.event, ChildCredited))
    row = practice_payload(credited, w.s, "apple")
    assert row["independent"] is False and row["grade_at_most"] == "Doubtful" and row["tau"] == 0.8
    assert row["attribution"] == {"source": "Track", "confidence": 0.9} and row["child_id"] == "c1" and row["phase"] == "warm"


def test_the_console_commands_are_idempotent_by_their_key_and_the_heartbeat_is_its_own_command() -> None:
    w = World()
    clock = FakeClock()
    console = ConsoleService(w.store, w.committer, clock)
    pause = TeacherAction(TeacherActionKind.PAUSE)
    a = console.command(CLASS, "teacher-synthetic-1", pause, "key-1")
    b = console.command(CLASS, "teacher-synthetic-1", pause, "key-1")
    assert isinstance(a, Committed) and isinstance(b, Committed) and b.adopted and not a.adopted
    assert isinstance(console.command(CLASS, "stranger", pause, "key-2"), Rejection)
    assert isinstance(console.command("nope", "t", pause, "key-3"), Rejection)
    assert isinstance(console.acknowledge(CLASS, "teacher-synthetic-1", "hb-1"), Committed)
    assert isinstance(console.acknowledge("nope", "teacher-synthetic-1", "hb-1"), Rejection)
    assert console.view("nope") is None
    console.runner_heartbeat(CLASS)
    v = console.view(CLASS, alerts=({"kind": "HandedBack"},))
    assert v is not None and not v["facilitator_lost"] and v["alerts"] == [{"kind": "HandedBack"}] and v["rooms"]["main"]["mode"] == "Paused"
    clock.advance(16)
    assert console.view(CLASS)["facilitator_lost"]  # type: ignore[index]
    assert RecordingAlerts().sent == []
