"""TUT-P1 through the turn graph and the real voice gateway check (specs/001-tutoring invariants.md; contracts/turn-graph.md `speak`; T151):
what is spoken is what the store holds, whatever the draft of the run that speaks it. A worker dies after a move is committed and before its
checkpoint, the checkpoint is lost, the next run realizes *other words* for the same move, adopts the stored move (the first writer of an id
wins, TUT-D3) and speaks the stored text, which the gateway's own hash check accepts. Synthetic words only."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.tutoring.domain import MoveCommitted
from socratic_ai_tutor.tutoring.testing.doubles import CrashInjector, ScriptedLearner, WorkerCrash, default_text
from socratic_ai_tutor.tutoring.testing.graph_runner import GraphWorld
from socratic_ai_tutor.voice.domain.speech import SpeakMessage, UnverifiedSpeech, VerifiedSpeech
from tests.fixtures.tutoring.gateway import RecordingSynthesizer, to_speak_message
from tests.property.tutoring.factories import validity_plan

pytestmark = [pytest.mark.invariant("TUT-P1", "integration"), pytest.mark.invariant("TUT-P2", "integration")]


def world_with_changing_words() -> GraphWorld:
    world = GraphWorld(validity_plan(), speech=RecordingSynthesizer())  # type: ignore[arg-type]
    calls = {"n": 0}

    def other_words(intent):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        text = default_text(intent)
        return text.replace("that", "this") if calls["n"] % 2 else text

    world.realizer.text = other_words
    assert world.start().ok
    return world


def stored_moves(world: GraphWorld) -> dict[str, str]:
    return {item.event_id: item.event.text for item in world.events() if isinstance(item.event, MoveCommitted)}


@pytest.mark.parametrize("damage", ["intact", "lost"])
def test_a_move_adopted_after_a_crash_is_spoken_with_the_stored_text_and_passes_the_gateway(damage: str) -> None:
    world = world_with_changing_words()
    world.runner.crash = CrashInjector("commit_move", "after_store")  # type: ignore[attr-defined]
    with pytest.raises(WorkerCrash):
        world.run(ScriptedLearner())
    world.runner.crash = None  # type: ignore[attr-defined]
    if damage == "lost":
        world.runner.lose_checkpoints()  # type: ignore[attr-defined]
    world.run(ScriptedLearner())
    held = stored_moves(world)
    spoken = {u.event_id: u.text for u in world.speech.utterances}  # type: ignore[attr-defined]
    assert held and spoken.items() <= held.items(), "what the gateway was asked to speak is what the store holds"
    assert len(spoken) == len(world.speech.utterances), "each move is spoken once"  # type: ignore[attr-defined]


def test_speak_says_the_stored_text_whatever_the_draft_of_the_worker_that_speaks_it() -> None:
    """A worker that adopted a move another worker committed holds its own draft: the node says the store's words, not its own."""
    world = world_with_changing_words()
    world.run(ScriptedLearner())
    first = next(item for item in world.events() if isinstance(item.event, MoveCommitted))
    committed = {
        "event_id": first.event_id,
        "version": first.version,
        "text": first.event.text,
        "verdict": {
            "id": first.event.verdict.id,
            "text_hash": first.event.verdict.text_hash,
            "policy_version": first.event.verdict.policy_version,
            "kind": first.event.verdict.kind,
        },
    }
    before = len(world.speech.utterances)  # type: ignore[attr-defined]
    state = {
        "session_id": world.session_id,
        "epoch": world.state().epoch,
        "committed": committed,
        "draft": {"text": "A draft of my own that nobody committed?", "model": "m", "latency_ms": 0},
    }
    world.nodes.speak(state, world.scope)
    said = world.speech.utterances[before:]  # type: ignore[attr-defined]
    assert [(u.event_id, u.text) for u in said] == [(first.event_id, first.event.text)]


def test_the_gateway_refuses_a_text_that_is_not_the_one_its_verdict_clears() -> None:
    world = world_with_changing_words()
    world.run(ScriptedLearner())
    utterance = world.speech.utterances[0]  # type: ignore[attr-defined]
    genuine = to_speak_message(utterance)
    assert VerifiedSpeech.verify(genuine).text == utterance.text
    forged = SpeakMessage(
        genuine.session_id, genuine.event_id, utterance.text + " Something else.", genuine.text_hash, genuine.policy_version, genuine.kind
    )
    with pytest.raises(UnverifiedSpeech):
        VerifiedSpeech.verify(forged)
