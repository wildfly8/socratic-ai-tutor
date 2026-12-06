"""The nodes that decide, realize, guard, commit and speak a move (specs/001-tutoring contracts/turn-graph.md; T125; TUT-P1, TUT-P3, TUT-D28):
each on a real session over the in-memory store, the real committer and the scripted neighbours."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.platform.contracts import Permit
from socratic_ai_tutor.safety.contracts import Allow, Direction, VerdictKind, VerdictRef
from socratic_ai_tutor.safety.contracts import Audience as SafeAudience
from socratic_ai_tutor.tutoring.application import ids
from socratic_ai_tutor.tutoring.application.nodes import TurnConfig, verdict_json
from socratic_ai_tutor.tutoring.application.realization import Draft, MoveIntent, RealizationFailure, draft_problems
from socratic_ai_tutor.tutoring.domain import MoveCommitted, PauseReason, PauseSession, Status
from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import POLICY_VERSION, sha256
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from tests.property.tutoring.factories import DISCLOSURE_WORDS, NEUTRAL, SAYS, STOP_WORDS, validity_plan


def fresh(config: TurnConfig | None = None) -> TutoringWorld:
    world = TutoringWorld(validity_plan(), config=config)
    assert world.start().ok
    return world


def base(world: TutoringWorld, **more) -> dict:
    return {"session_id": world.session_id, "epoch": world.state().epoch, "connection_id": "conn-1", **more}


def play(world: TutoringWorld, state: dict, *names: str) -> dict:
    """The named nodes in order, each on the state the one before left."""
    for name in names:
        state = {**state, **getattr(world.nodes, name)(state, world.scope)}
    return state


def decided(world: TutoringWorld, **more) -> dict:
    """The state `decide_move` leaves for the move the session is due to make."""
    return play(world, base(world, **more), "entry", "decide_move")


def moves(world: TutoringWorld) -> list[MoveCommitted]:
    return [item.event for item in world.events() if isinstance(item.event, MoveCommitted)]


# --- decide_move -------------------------------------------------------------------------------------------------------------------


def test_the_first_move_is_the_plans_framing_and_it_needs_words():
    world = fresh()
    state = decided(world)
    assert state["chosen_move"] == "Frame" and state["allowed"] == ["Frame"] and state["goto"] == "count_attempt"
    assert state["cause_cmd_id"] == ids.start_id(world.session_id) and state["move_ordinal"] == 0
    assert state["attempts"] == 0 and state["in_flight"] is False and state["draft"] is None
    assert state["intent"]["move"] == "Frame" and state["intent"]["prompt"] is False and state["intent"]["base"] == NEUTRAL


def test_the_same_decision_after_a_crash_keeps_the_attempt_count_and_clears_the_mark():
    world = fresh()
    first = decided(world)
    crashed = {**first, "attempts": 1, "in_flight": True}  # the worker died inside the model call: that attempt was counted
    again = play(world, crashed, "decide_move")
    assert again["attempts"] == 1 and again["in_flight"] is False and again["goto"] == "count_attempt"
    spent = play(world, {**first, "attempts": 2, "in_flight": True}, "decide_move")
    assert spent["goto"] == "commit_move" and spent["draft"]["model"] == "fallback" and spent["draft"]["text"] == NEUTRAL
    assert spent["output_verdict"]["kind"] == "Preapproved" and spent["output_verdict"]["text_hash"] == sha256(NEUTRAL)


def test_a_decision_for_another_cause_starts_its_attempts_again():
    world = fresh()
    stale = {**decided(world), "cause_cmd_id": "an-earlier-cause", "attempts": 2, "in_flight": True}
    assert play(world, stale, "decide_move")["attempts"] == 0


def test_a_session_that_waits_for_the_learner_decides_nothing():
    world = fresh()
    world.run(ScriptedLearner())
    update = world.nodes.decide_move(base(world, attempts=1, draft={"text": "x"}), world.scope)
    assert update["goto"] == "ingest" and update["chosen_move"] is None and update["attempts"] == 0 and update["draft"] is None


def test_a_request_to_stop_is_honoured_by_the_next_move_which_closes_the_session():
    world = fresh()
    world.run(ScriptedLearner(world.says("u-1", STOP_WORDS)))
    assert world.state().status is Status.ENDED and moves(world)[-1].move.value == "WrapUp"  # a stop is honoured by the next move


def test_a_disclosure_is_answered_by_the_approved_safe_response_for_the_audience_and_never_by_a_model():
    world = fresh()
    world.run(ScriptedLearner(world.says("u-1", DISCLOSURE_WORDS)))
    last = moves(world)[-1]
    assert last.move.value == "SafeResponse" and last.text == world.safe.LINES[SafeAudience(world.plan.audience.value)]
    assert last.verdict.kind == "Preapproved" and last.meta.realizer == "fallback"
    assert world.safe.asked[-1][0].value == "adult" and world.safe.asked[-1][2].value == "disclosure_of_harm"
    assert world.state().status is Status.ENDED and world.speech.texts[-1] == last.text
    assert all(intent.move.value != "SafeResponse" for intent in world.realizer.calls)  # the model was never asked for it


def test_without_an_approved_safe_response_nothing_unapproved_is_said():
    world = fresh()
    world.run(ScriptedLearner())
    world.safe.withdraw(SafeAudience(world.plan.audience.value))
    result = world.run(ScriptedLearner(world.says("u-1", DISCLOSURE_WORDS)))
    assert result.outcome == "blocked:safe_response_unavailable" and moves(world)[-1].move.value != "SafeResponse"
    assert world.state().safety_hold is True and world.speech.texts[-1] != world.safe.LINES[SafeAudience(world.plan.audience.value)]


@pytest.mark.parametrize("name", ["decide_move", "count_attempt", "call_model", "guard_out"])
def test_a_node_that_finds_the_session_gone_ends_the_run_and_calls_nothing(name):
    world = fresh()
    state = decided(world)
    calls = len(world.realizer.calls)
    left = world.nodes.__getattribute__(name)({**state, "epoch": state["epoch"] + 1, "draft": {"text": "x"}}, world.scope)
    assert (left["goto"], left["outcome"]) == ("end", "fenced") and len(world.realizer.calls) == calls
    world.committer.execute(world.scope, world.session_id, PauseSession("p", world.state().epoch, world.at(), PauseReason.DISCONNECTED))
    paused = world.nodes.__getattribute__(name)({**state, "draft": {"text": "x"}}, world.scope)
    assert (paused["goto"], paused["outcome"]) == ("end", "paused") and len(world.realizer.calls) == calls


# --- count_attempt and call_model --------------------------------------------------------------------------------------------------


def test_an_attempt_is_counted_and_marked_in_flight_before_the_model_is_called():
    world = fresh()
    update = world.nodes.count_attempt(decided(world), world.scope)
    assert update["attempts"] == 1 and update["in_flight"] is True and update["goto"] == "call_model" and world.realizer.calls == []


def test_attempts_are_never_more_than_k_and_then_the_plans_text_is_used():
    world = fresh()
    update = world.nodes.count_attempt({**decided(world), "attempts": 2}, world.scope)
    assert update["goto"] == "commit_move" and update["draft"]["model"] == "fallback" and world.realizer.calls == []


def test_the_realizer_gets_the_learner_as_the_scope_reads_it_the_approved_material_and_a_timeout():
    world = fresh(TurnConfig(realize_timeout_s=3.5))
    seen: dict = {}
    inner = world.realizer.realize

    def spy(intent: MoveIntent, ctx, *, timeout_s: float, permit: Permit | None = None):
        seen.update(timeout=timeout_s, permit=permit, ctx=ctx, intent=intent)
        return inner(intent, ctx, timeout_s=timeout_s, permit=permit)

    world.realizer.realize = spy  # type: ignore[method-assign]
    state = play(world, decided(world), "count_attempt", "call_model")
    ctx = seen["ctx"]
    assert seen["timeout"] == 3.5 and seen["permit"] is not None and ctx.learner.display_name.reveal() == "Sam"
    assert ctx.learner.audience.value == "adult" and [a.text for a in ctx.assets] == [NEUTRAL] and ctx.learner.turns == ()
    assert state["goto"] == "guard_out" and state["in_flight"] is False
    assert state["draft"] == {"text": "Thank you, let us think about that together.", "model": "realizer-synthetic", "latency_ms": 0}


def test_a_failure_that_asking_again_may_cure_is_a_failed_attempt_and_one_that_cannot_goes_to_the_plans_text():
    world = fresh()
    counted = play(world, decided(world), "count_attempt")
    world.realizer.queue.append(RealizationFailure("timeout", True))
    again = world.nodes.call_model(counted, world.scope)
    assert again["goto"] == "count_attempt" and again["draft"] is None and again["in_flight"] is False
    world.realizer.queue.append(RealizationFailure("timeout", True))
    spent = world.nodes.call_model({**counted, "attempts": 2}, world.scope)
    assert spent["goto"] == "commit_move" and spent["draft"]["model"] == "fallback"
    world.realizer.queue.append(RealizationFailure("refused", False))
    refused = world.nodes.call_model(counted, world.scope)
    assert refused["goto"] == "commit_move" and refused["output_verdict"]["kind"] == "Preapproved"


@pytest.mark.parametrize(("text", "code"), [
    ("Let us talk about validity.", "leak"),
    ("Is that so?", "unexpected_question"),  # a framing asks nothing
    ("   ", "empty"),
])
def test_a_draft_the_deterministic_checks_refuse_is_never_guarded_and_counts_as_an_attempt(text, code):
    world = fresh()
    counted = play(world, decided(world), "count_attempt")
    assert code in draft_problems(text, MoveIntent.from_json(counted["intent"]).hidden, prompt=False)
    world.realizer.queue.append(Draft(text, "realizer-synthetic"))
    update = world.nodes.call_model(counted, world.scope)
    assert update["goto"] == "count_attempt" and update["draft"] is None and world.guard.outputs == []
    world.realizer.queue.append(Draft(text, "realizer-synthetic"))
    spent = world.nodes.call_model({**counted, "attempts": 2}, world.scope)  # the last attempt: the plan's own text
    assert spent["goto"] == "commit_move" and spent["draft"]["model"] == "fallback" and world.guard.outputs == []


# --- guard_out ---------------------------------------------------------------------------------------------------------------------


def test_an_allowed_draft_is_judged_with_the_moves_context_and_passes_with_its_verdict():
    world = fresh()
    state = play(world, decided(world), "count_attempt", "call_model")
    update = world.nodes.guard_out(state, world.scope)
    text, context = world.guard.outputs[-1]
    assert text == state["draft"]["text"] and context.move_type == "Frame" and context.audience.value == "adult" and context.permit is not None
    assert [asset.text for asset in context.approved_assets] == [NEUTRAL]
    assert update["goto"] == "commit_move" and update["output_verdict"]["kind"] == "Allow"
    assert update["output_verdict"]["text_hash"] == sha256(state["draft"]["text"])


def test_a_blocked_draft_is_a_failed_attempt_and_the_last_one_goes_to_the_plans_text():
    world = fresh()
    state = play(world, decided(world), "count_attempt", "call_model")
    world.guard.block_next = 2
    again = world.nodes.guard_out(state, world.scope)
    assert again["goto"] == "count_attempt" and again["draft"] is None and again["output_verdict"] is None
    spent = world.nodes.guard_out({**state, "attempts": 2}, world.scope)
    assert spent["goto"] == "commit_move" and spent["draft"]["model"] == "fallback" and spent["output_verdict"]["kind"] == "Preapproved"


def test_a_guard_that_answers_for_another_text_is_treated_as_a_block():
    world = fresh()
    state = play(world, decided(world), "count_attempt", "call_model")

    class Elsewhere:
        def check_output(self, text, ctx):
            return Allow(VerdictRef("verdict-x", Direction.OUTPUT, sha256("another text"), POLICY_VERSION, VerdictKind.ALLOW))

    world.ports.guard.check_output = Elsewhere().check_output  # type: ignore[method-assign]
    assert world.nodes.guard_out(state, world.scope)["goto"] == "count_attempt"


# --- commit_move -------------------------------------------------------------------------------------------------------------------


def guarded(world: TutoringWorld) -> dict:
    return play(world, decided(world), "count_attempt", "call_model", "guard_out")


def test_the_move_is_committed_with_its_verdict_and_how_it_was_made():
    world = fresh()
    state = guarded(world)
    update = world.nodes.commit_move(state, world.scope)
    event = moves(world)[0]
    assert event.cmd_id == ids.move_id(world.session_id, state["cause_cmd_id"], 0) and event.text == state["draft"]["text"]
    assert (event.meta.realizer, event.meta.attempts, event.verdict.kind) == ("realizer-synthetic", 1, "Allow")
    assert update["goto"] == "speak" and update["store_version"] == len(world.events()) and update["redecides"] == 0
    assert update["committed"] == {"event_id": world.events()[-1].event_id, "version": len(world.events()), "text": event.text,
                                   "verdict": verdict_json(event.verdict)}


def test_a_move_whose_id_was_applied_is_adopted_with_the_first_commit_s_words():
    world = fresh()
    state = guarded(world)
    first = world.nodes.commit_move(state, world.scope)
    other = {**state, "draft": {**state["draft"], "text": "A different draft entirely."}}
    again = world.nodes.commit_move(other, world.scope)  # a rerun after a crash, with another draft
    assert again["committed"] == first["committed"] and len(moves(world)) == 1


def test_a_commit_the_gate_refuses_or_a_connection_that_was_left_writes_nothing():
    world = fresh()
    state = guarded(world)
    left = world.nodes.commit_move({**state, "epoch": state["epoch"] + 1}, world.scope)
    assert (left["goto"], left["outcome"]) == ("end", "fenced") and moves(world) == []
    world.gate.revoke_consent(world.learner_id)
    gated = world.nodes.commit_move(state, world.scope)
    assert (gated["goto"], gated["outcome"]) == ("end", "refused:consent-not-granted") and moves(world) == []


def test_a_commit_into_a_session_that_closed_or_paused_ends_the_run():
    world = fresh()
    state = guarded(world)
    world.committer.execute(world.scope, world.session_id, PauseSession("p", world.state().epoch, world.at(), PauseReason.DISCONNECTED))
    assert world.nodes.commit_move(state, world.scope)["outcome"] == "paused"
    done = fresh()
    done.run(ScriptedLearner(done.says("u-1", SAYS["c-validity"]), done.says("u-2", "thanks")))
    elsewhere = {**state, "cause_cmd_id": "another-cause", "epoch": 1}  # the id of the move is not one that was applied
    assert done.nodes.commit_move(elsewhere, done.scope)["outcome"] == "closed"


def test_a_move_the_envelope_no_longer_allows_is_decided_again_and_only_so_many_times():
    world = fresh()
    state = {**guarded(world), "chosen_move": "Ask"}  # the framing is due: an `Ask` is not in the envelope
    again = world.nodes.commit_move(state, world.scope)
    assert again["goto"] == "decide_move" and again["redecides"] == 1 and again["draft"] is None
    spent = world.nodes.commit_move({**state, "redecides": 3}, world.scope)
    assert (spent["goto"], spent["outcome"]) == ("end", "stuck:move_not_allowed")


def test_a_draft_the_aggregate_refuses_counts_as_an_attempt_and_a_pre_approved_text_that_fails_is_a_defect():
    world = fresh()
    state = guarded(world)
    leak = "Let us think about validity now."  # the deterministic check did not see it (a crash left it in the checkpoint)
    leaking = {**state, "draft": {**state["draft"], "text": leak}, "output_verdict": {**state["output_verdict"], "text_hash": sha256(leak)}}
    assert world.nodes.commit_move(leaking, world.scope)["goto"] == "count_attempt"
    fallback = {**leaking, "draft": {**leaking["draft"], "model": "fallback"}}
    assert world.nodes.commit_move(fallback, world.scope) == {"goto": "end", "outcome": "stuck:leak", "store_version": len(world.events())}
    world.revoked.revoke(POLICY_VERSION)  # the guard policy the verdict came under was revoked meanwhile
    assert world.nodes.commit_move(state, world.scope)["goto"] == "count_attempt"
    assert moves(world) == []


def test_a_policy_store_that_is_away_stops_the_commit():
    world = fresh()
    state = guarded(world)
    world.revoked.fail = True
    with pytest.raises(ConnectionError):
        world.nodes.commit_move(state, world.scope)
    assert moves(world) == []


# --- speak and route ---------------------------------------------------------------------------------------------------------------


def committed(world: TutoringWorld) -> dict:
    return play(world, guarded(world), "commit_move")


def test_what_is_spoken_is_the_committed_move_read_back_from_the_store():
    world = fresh()
    state = committed(world)
    assert world.nodes.speak(state, world.scope) == {"goto": "route"}
    assert world.speech.synthesized == [(state["committed"]["event_id"], moves(world)[0].text)]


def test_a_connection_the_session_has_left_says_nothing_and_a_revoked_policy_is_not_said_either():
    world = fresh()
    state = committed(world)
    assert world.nodes.speak({**state, "epoch": state["epoch"] + 1}, world.scope)["outcome"] == "fenced" and world.speech.utterances == []
    world.revoked.revoke(POLICY_VERSION)
    assert world.nodes.speak(state, world.scope) == {"goto": "route"} and world.speech.utterances == []  # committed, and not to be said


def test_a_checkpoint_that_remembers_a_move_the_store_lost_starts_again_from_the_store():
    world = fresh()
    state = committed(world)
    assert world.nodes.speak({**state, "committed": {**state["committed"], "event_id": "gone"}}, world.scope) == {"goto": "entry"}


def test_after_a_move_that_asks_the_run_waits_for_the_learner_and_after_one_that_does_not_it_goes_on():
    world = fresh()
    framing = play(world, committed(world), "speak")
    update = world.nodes.route(framing, world.scope)
    assert update["goto"] == "decide_move" and update["cause_cmd_id"] == world.events()[-1].event.cmd_id and update["move_ordinal"] == 0
    asking = play(world, decided(world), "count_attempt", "call_model", "guard_out", "commit_move", "speak")
    assert world.nodes.route(asking, world.scope) == {"goto": "ingest"}


def test_a_closing_move_ends_the_run_and_a_session_that_was_left_or_paused_ends_it_too():
    world = fresh()
    world.run(ScriptedLearner(world.says("u-1", STOP_WORDS)))
    assert world.nodes.route(base(world, committed={"event_id": "e"}), world.scope) == {"goto": "end", "outcome": "closed",
                                                                                      "store_version": len(world.events())}
    live = fresh()
    live.run(ScriptedLearner())
    assert live.nodes.route(base(live, epoch=5), live.scope)["outcome"] == "fenced"
    live.committer.execute(live.scope, live.session_id, PauseSession("p", 1, live.at(), PauseReason.NO_RESPONSE))
    assert live.nodes.route(base(live), live.scope)["outcome"] == "paused"
