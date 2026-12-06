"""T047, T125, TUT-P1 S-P1.1: only a committed utterance can be spoken (specs/001-tutoring TUT-D5)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from socratic_ai_tutor.tutoring.application.speakable import NotSpeakable, SpeakableUtterance
from socratic_ai_tutor.tutoring.application.stored import StoredEvent
from socratic_ai_tutor.tutoring.domain import MoveCommitted, ResponseRecorded
from socratic_ai_tutor.tutoring.domain.values import text_hash
from socratic_ai_tutor.tutoring.testing.doubles import ScriptedLearner
from socratic_ai_tutor.tutoring.testing.world import TutoringWorld
from tests.property.tutoring.factories import SAYS, validity_plan


def played() -> TutoringWorld:
    """A session of the real nodes: the tutor frames, asks, hears a covering answer, acknowledges, summarises and wraps up."""
    world = TutoringWorld(validity_plan())
    assert world.start().ok
    world.run(ScriptedLearner(world.says("u-1", SAYS["c-validity"])))
    return world


def committed_move() -> StoredEvent:
    return next(s for s in played().events() if isinstance(s.event, MoveCommitted))


@pytest.mark.invariant("TUT-P1", "unit")
def test_a_committed_move_with_a_verdict_bound_to_its_text_can_be_spoken() -> None:
    stored = committed_move()
    spoken = SpeakableUtterance.from_committed(stored)
    assert (spoken.session_id, spoken.event_id, spoken.text) == (stored.session_id, stored.event_id, stored.event.text)  # type: ignore[union-attr]
    assert spoken.text_hash == text_hash(spoken.text) and spoken.kind in ("Allow", "Preapproved")
    message = spoken.to_message()
    assert message["verdict"] == {"text_hash": spoken.text_hash, "policy_version": spoken.policy_version, "kind": spoken.kind}
    assert message["event_id"] == stored.event_id and message["text"] == spoken.text


@pytest.mark.invariant("TUT-P1", "unit")
def test_nothing_but_from_committed_makes_one() -> None:
    stored = committed_move()
    with pytest.raises(TypeError):
        SpeakableUtterance(object(), stored)
    with pytest.raises(NotSpeakable) as raised:
        SpeakableUtterance.from_committed("a draft")  # type: ignore[arg-type]
    assert raised.value.code == "not_a_committed_move"
    response = next(s for s in played().events() if isinstance(s.event, ResponseRecorded))
    with pytest.raises(NotSpeakable) as raised:
        SpeakableUtterance.from_committed(response)
    assert raised.value.code == "not_a_committed_move"


@pytest.mark.invariant("TUT-P1", "unit")
@pytest.mark.parametrize(("change", "code"), [
    ({"kind": "Block"}, "verdict_kind"), ({"kind": "Redirect"}, "verdict_kind"), ({"kind": "Escalate"}, "verdict_kind"),
    ({"text_hash": "0" * 64}, "verdict_hash"),
])
def test_a_verdict_that_does_not_allow_this_text_does_not_let_it_be_spoken(change: dict[str, str], code: str) -> None:
    stored = committed_move()
    event = stored.event
    assert isinstance(event, MoveCommitted)
    other = StoredEvent(stored.session_id, stored.version, stored.event_id, replace(event, verdict=replace(event.verdict, **change)))
    with pytest.raises(NotSpeakable) as raised:
        SpeakableUtterance.from_committed(other)
    assert raised.value.code == code and event.text not in str(raised.value)


@pytest.mark.invariant("TUT-P1", "unit")
def test_a_text_changed_after_its_verdict_is_not_spoken_and_a_revoked_policy_is_not_either() -> None:
    stored = committed_move()
    event = stored.event
    assert isinstance(event, MoveCommitted)
    edited = StoredEvent(stored.session_id, stored.version, stored.event_id, replace(event, text=event.text + " Surprise."))
    with pytest.raises(NotSpeakable) as raised:
        SpeakableUtterance.from_committed(edited)
    assert raised.value.code == "verdict_hash"
    with pytest.raises(NotSpeakable) as raised:
        SpeakableUtterance.from_committed(stored, frozenset({event.verdict.policy_version}))
    assert raised.value.code == "policy_revoked"
    assert SpeakableUtterance.from_committed(stored, frozenset({"another-policy"})).text == event.text


def test_an_utterance_is_immutable_and_its_repr_does_not_show_the_words() -> None:
    stored = committed_move()
    spoken = SpeakableUtterance.from_committed(stored)
    with pytest.raises(AttributeError):
        spoken.text = "changed"  # type: ignore[misc]
    with pytest.raises(AttributeError):
        spoken.extra = 1  # type: ignore[attr-defined]
    assert spoken.text not in repr(spoken) and "chars=" in repr(spoken)
