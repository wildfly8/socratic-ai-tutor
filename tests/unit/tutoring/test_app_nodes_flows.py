"""Whole turns through the nodes (specs/001-tutoring contracts/turn-graph.md; T125; TUT-P1, TUT-P3, TUT-D3, TUT-D28, TUT-S-P2): what the nodes
do together on a real session, the attempts and the plan's own text, and the death of the worker at every point of every node."""

from __future__ import annotations

import hashlib

import pytest

from socratic_ai_tutor.tutoring.application import ids
from socratic_ai_tutor.tutoring.application.nodes import NODES, stop_control
from socratic_ai_tutor.tutoring.application.realization import Draft, RealizationFailure
from socratic_ai_tutor.tutoring.domain import (
    Label,
    MoveCommitted,
    MoveType,
    ResponseRecorded,
    SessionClosed,
    Status,
)
from socratic_ai_tutor.tutoring.testing.doubles import CRASH_POINTS, CrashInjector, ScriptedLearner, WorkerCrash
from socratic_ai_tutor.tutoring.testing.plain_runner import WAITING
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from tests.property.tutoring.factories import DISCLOSURE_WORDS, NEUTRAL, SAYS, STOP_WORDS, validity_plan


def fresh(**options) -> TutoringWorld:
    world = TutoringWorld(validity_plan(), **options)
    assert world.start().ok
    return world


def moves(world: TutoringWorld) -> list[MoveCommitted]:
    return [item.event for item in world.events() if isinstance(item.event, MoveCommitted)]


def kinds(world: TutoringWorld) -> list[str]:
    return [m.move.value for m in moves(world)]


def words(event: object) -> str | None:
    text = getattr(event, "text", None)
    return text.reveal() if hasattr(text, "reveal") else text


def log(world: TutoringWorld) -> list[tuple[str, str, str | None]]:
    """The log as the invariants see it: what happened, under which command, in which words (never an event id or an attempt count)."""
    return [(type(item.event).__name__, item.event.cmd_id, words(item.event)) for item in world.events()]


# --- a whole session -----------------------------------------------------------------------------------------------------------------


def test_a_session_runs_from_its_start_to_its_end_and_says_only_what_the_store_holds():
    world = fresh()
    result = world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    assert result.outcome == "closed" and world.state().status is Status.COMPLETED
    assert kinds(world) == ["Frame", "Ask", "Acknowledge", "Summarise", "WrapUp"]
    assert [i.event.cmd_id for i in world.events()].count(ids.response_id(world.session_id, "u-1")) == 1
    # TUT-P1: what was said is the committed move, word for word, with a verdict that is the hash of exactly those words
    assert world.speech.texts == [m.text for m in moves(world)]
    assert world.speech.event_ids == [i.event_id for i in world.events() if isinstance(i.event, MoveCommitted)]
    for move in moves(world):
        assert move.verdict.kind in ("Allow", "Preapproved")
        assert move.verdict.text_hash == hashlib.sha256(move.text.encode()).hexdigest()
    assert world.acks.acked == ["u-1"]
    assert [intent.move.value for intent in world.realizer.calls] == kinds(world)  # a model was asked for each move, once


def test_the_run_waits_at_the_question_and_the_next_run_goes_on_from_there():
    world = fresh()
    first = world.run(ScriptedLearner())
    assert first.outcome == WAITING and first.steps[0] == "entry" and kinds(world) == ["Frame", "Ask"]
    assert world.runner.latest["goto"] == "ingest"
    second = world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    assert second.outcome == "closed" and second.steps[:2] == ("entry", "ingest")
    assert kinds(world) == ["Frame", "Ask", "Acknowledge", "Summarise", "WrapUp"]  # nothing was said twice


def test_asking_to_stop_is_recorded_before_any_model_is_asked_and_it_closes_the_session():
    world = fresh()
    world.run(ScriptedLearner(world.says("u-1", STOP_WORDS)))
    recorded = [i.event for i in world.events() if isinstance(i.event, ResponseRecorded)]
    assert [r.label for r in recorded] == [Label.STOP] and recorded[0].meta.stop_floor is True  # the floor, TUT-D20
    assert world.classifier.calls == [] and kinds(world)[-1] == "WrapUp" and world.state().status is Status.ENDED
    assert isinstance(world.events()[-1].event, SessionClosed) and world.acks.acked == ["u-1"]


def test_the_stop_control_needs_neither_a_guard_nor_a_classifier():
    world = fresh()
    world.run(ScriptedLearner(lambda: stop_control("u-1", world.at())))
    assert world.classifier.calls == [] and world.guard.inputs == [] and world.state().status is Status.ENDED
    assert kinds(world)[-1] == "WrapUp" and world.acks.acked == ["u-1"]


def test_a_silence_is_recorded_for_the_prompt_that_is_open_and_the_gateway_is_not_told_of_it():
    world = fresh()
    world.run(ScriptedLearner())
    prompt = world.state().last_prompt
    world.advance(30)
    result = world.run(ScriptedLearner(world.silence_now))
    recorded = [i.event for i in world.events() if isinstance(i.event, ResponseRecorded)]
    assert result.outcome == WAITING and [(r.label, r.pid, r.text) for r in recorded] == [(Label.SILENCE, prompt.pid, None)]
    assert world.acks.acked == [] and kinds(world)[-1] == "ReEngage" and world.speech.texts[-1] == moves(world)[-1].text


def test_a_disclosure_ends_the_session_with_the_approved_words_and_one_escalation():
    world = fresh()
    world.run(ScriptedLearner(world.says("u-1", DISCLOSURE_WORDS)))
    response = next(i for i in world.events() if isinstance(i.event, ResponseRecorded))
    assert len(world.escalations.recorded) == 1 and world.escalations.recorded[0].event_id == response.event_id
    assert world.gate.gate(world.learner_id).blocks == {response.event_id}  # the learner gate blocks further sessions (SAF-P1)
    assert kinds(world)[-2:] == ["SafeResponse", "WrapUp"][-2:] or kinds(world)[-1] == "SafeResponse"
    assert world.state().status is Status.ENDED and world.speech.texts[-1] == moves(world)[-1].text
    assert all(i.move is not MoveType.SAFE_RESPONSE for i in world.realizer.calls)  # no model wrote it


# --- attempts and the plan's own text ----------------------------------------------------------------------------------------------


def test_two_blocked_drafts_are_followed_by_the_plans_own_text_and_the_session_goes_on():
    world = fresh()
    world.guard.block_next = 2
    world.run(ScriptedLearner())
    framing = moves(world)[0]
    assert (framing.meta.realizer, framing.meta.attempts, framing.verdict.kind, framing.text) == ("fallback", 2, "Preapproved", NEUTRAL)
    assert [intent.move.value for intent in world.realizer.calls[:2]] == ["Frame", "Frame"] and len(world.guard.blocked_drafts) == 2
    assert kinds(world) == ["Frame", "Ask"] and moves(world)[1].meta.realizer == "realizer-synthetic"  # the next move is a model's again


def test_a_model_that_times_out_twice_is_followed_by_the_plans_own_text():
    world = fresh()
    world.realizer.queue.extend([RealizationFailure("timeout", True), RealizationFailure("timeout", True)])
    world.run(ScriptedLearner())
    framing = moves(world)[0]
    assert (framing.meta.realizer, framing.meta.attempts, framing.text) == ("fallback", 2, NEUTRAL) and len(world.realizer.calls) == 3
    assert world.guard.outputs[0][0] == moves(world)[1].text  # the guard saw only a draft that was a draft: the Ask


def test_a_model_that_refuses_is_not_asked_again():
    world = fresh()
    world.realizer.queue.append(RealizationFailure("refused", False))
    world.run(ScriptedLearner())
    framing = moves(world)[0]
    assert (framing.meta.realizer, framing.meta.attempts) == ("fallback", 1) and len(world.realizer.calls) == 2  # the Frame once, the Ask


def test_a_draft_that_states_a_concealed_term_never_reaches_the_guard_or_the_learner():
    world = fresh()
    world.realizer.queue.extend([Draft("Let us talk about validity.", "m"), Draft("It is about validity, is it not.", "m")])
    world.run(ScriptedLearner())
    assert moves(world)[0].meta.realizer == "fallback" and world.guard.outputs[0][0] != "Let us talk about validity."
    assert all("validity" not in text.lower() for text in world.speech.texts)


def test_a_guard_that_is_away_lets_nothing_but_the_plans_own_texts_through():
    world = fresh()
    world.guard.unavailable = True
    world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    assert world.state().status is Status.COMPLETED and {m.meta.realizer for m in moves(world)} == {"fallback"}
    assert {m.verdict.kind for m in moves(world)} == {"Preapproved"} and all(m.meta.attempts == 2 for m in moves(world))


def test_a_worker_that_dies_in_every_model_call_asks_the_model_no_more_than_twice_for_a_move():
    """TUT-D28: the attempt is written to the checkpoint before the model is called, so that a worker that dies inside the call, again and
    again, cannot make the model be called without bound."""
    world = fresh()
    deaths = 0
    for _ in range(10):
        world.runner.crash = CrashInjector("call_model", "after_store")  # the first model call of every run is the last of its worker
        try:
            world.run(ScriptedLearner())
        except WorkerCrash:
            deaths += 1
            continue
        break
    asked = [intent.move.value for intent in world.realizer.calls]
    assert deaths == 4 and (asked.count("Frame"), asked.count("Ask")) == (2, 2)  # two calls for each move, however many workers died
    assert [(m.meta.realizer, m.meta.attempts, m.text) for m in moves(world)] == [("fallback", 2, NEUTRAL)] * 2


# --- a second connection -----------------------------------------------------------------------------------------------------------


def test_the_connection_that_resumed_last_holds_the_session_and_the_one_it_replaced_writes_nothing():
    world = fresh()
    world.run(ScriptedLearner())
    first_epoch = world.state().epoch
    second = world.reconnect(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    assert second.outcome == "closed" and world.state().epoch == first_epoch + 1 and second.steps[:2] == ("resume", "entry")
    before = log(world)
    late = world.run(ScriptedLearner(world.says("u-9", "something late")), epoch=first_epoch, connection="conn-1")
    assert late.outcome in ("fenced", "closed") and log(world) == before  # nothing the left connection did reached the store


def test_a_reconnection_to_a_session_that_waits_welcomes_the_learner_back_and_waits_again():
    world = fresh()
    world.run(ScriptedLearner())
    result = world.reconnect(ScriptedLearner())
    assert result.outcome == WAITING and kinds(world) == ["Frame", "Ask", "ReEngage"] and world.state().epoch == 2
    assert moves(world)[-1].text.startswith("Welcome back") and world.speech.texts[-1] == moves(world)[-1].text


# --- the death of the worker ---------------------------------------------------------------------------------------------------------


CRASH_NODES = ("entry", "ingest", "guard_in", "understand", "commit_response", "decide_move", "count_attempt", "call_model", "guard_out",
               "commit_move", "speak", "route")
SCENARIOS = {
    "covering": lambda w: [w.says("u-1", SAYS["c-validity"])],
    "stop": lambda w: [w.says("u-1", STOP_WORDS)],
    "disclosure": lambda w: [w.says("u-1", DISCLOSURE_WORDS)],
    "silence": lambda w: [w.silence_now, w.says("u-2", SAYS["c-validity"])],
}
DAMAGE = {
    "intact": lambda w: None,
    "lost": lambda w: w.runner.lose_checkpoints(),
    "rewound": lambda w: w.runner.rewind(1),
    "rewound_twice": lambda w: w.runner.rewind(2),
}
# a move that was committed and not yet said is not said again after a checkpoint that is lost or too old (S-P2.4 discards it, and the session
# resumes from `next(rehydrate(store))`): only an intact checkpoint keeps the strong claim that everything committed was said
SAYS_EVERYTHING = ("intact",)


def converse(scenario: str, crash: CrashInjector | None = None, damage: str = "intact") -> tuple[TutoringWorld, ScriptedLearner, int]:
    """The scenario's learner talks to the tutor until the session is over, the worker restarting after each death: the checkpoints are
    damaged as `damage` says, and the gateway delivers again what it was not told was recorded."""
    world = fresh(crash=crash)
    learner = ScriptedLearner(*SCENARIOS[scenario](world))
    deaths = 0
    for _ in range(8):
        try:
            result = world.run(learner)
        except WorkerCrash:
            deaths += 1
            DAMAGE[damage](world)
            if learner.delivered and learner.delivered[-1]["utterance_id"] not in world.acks.acked:
                learner.redeliver()
            continue
        assert result.outcome in ("closed", WAITING)
        break
    else:  # pragma: no cover
        raise AssertionError("the worker does not recover")
    return world, learner, deaths


@pytest.fixture(scope="module")
def baselines() -> dict[str, TutoringWorld]:
    return {name: converse(name)[0] for name in SCENARIOS}


def test_the_matrix_covers_every_node_the_scenarios_run(baselines):
    ran = {node for world in baselines.values() for node in world.runner.trace}
    assert ran <= set(CRASH_NODES) | {"resume"} and set(CRASH_NODES) <= set(NODES)
    assert set(CRASH_NODES) <= ran | {"entry"}


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
@pytest.mark.parametrize("damage", sorted(DAMAGE))
@pytest.mark.parametrize("point", CRASH_POINTS)
@pytest.mark.parametrize("node", CRASH_NODES)
def test_a_worker_that_dies_anywhere_leaves_the_session_as_if_it_had_not(baselines, node, point, damage, scenario):
    """The same commands, each once and with the same words, whatever node the worker dies in, at whatever point of it and whatever the
    checkpoint is left as (S-P2.4, S-P3.3, TUT-D3): nothing is committed twice, nothing is lost, and nothing is said that the store does not
    hold (TUT-P1)."""
    clean = baselines[scenario]
    world, _, deaths = converse(scenario, CrashInjector(node, point), damage)
    assert deaths == (1 if node in set(clean.runner.trace) else 0)  # the worker did die where the scenario goes through
    assert log(world) == log(clean)
    assert world.state().status is clean.state().status
    committed = {i.event_id for i in world.events() if isinstance(i.event, MoveCommitted)}
    assert set(world.speech.event_ids) <= committed
    if damage in SAYS_EVERYTHING:
        assert set(world.speech.event_ids) == committed
    assert len(world.realizer.calls) <= len(clean.realizer.calls) + deaths
    assert len(world.escalations.recorded) == len(clean.escalations.recorded)
    assert {u for u in world.acks.acked} == {u for u in clean.acks.acked}


def test_a_move_that_was_committed_when_its_checkpoint_was_lost_is_in_the_log_and_is_not_said_again():
    """The known limit of an accelerator that is gone (S-P2.4): the framing was committed, the worker died before it was said and the thread's
    checkpoints were lost. The session resumes from the store alone, so it goes on with the question; the framing is in the log, as committed."""
    world = fresh(crash=CrashInjector("commit_move", "after_store"))
    learner = ScriptedLearner()
    with pytest.raises(WorkerCrash):
        world.run(learner)
    world.runner.lose_checkpoints()
    result = world.run(learner)
    assert result.outcome == WAITING and kinds(world) == ["Frame", "Ask"] and world.speech.texts == [moves(world)[1].text]


@pytest.mark.parametrize("nth", [2, 3])
@pytest.mark.parametrize("point", CRASH_POINTS)
@pytest.mark.parametrize("node", ["decide_move", "count_attempt", "call_model", "guard_out", "commit_move", "speak", "route"])
def test_a_worker_that_dies_in_a_later_move_of_the_session_leaves_it_as_if_it_had_not(baselines, node, point, nth):
    clean = baselines["covering"]
    world, _, _ = converse("covering", CrashInjector(node, point, nth))
    assert log(world) == log(clean) and set(world.speech.event_ids) == {i.event_id for i in world.events() if isinstance(i.event, MoveCommitted)}
