"""The realizer's view of the learner (specs/001-tutoring FR-TUT-5, T081, T126; `009-platform` PLT-P2 S4, constitution I): built only from the
session's scope, no interests, nothing of another learner, a `repr` that shows no word of the learner's."""

from __future__ import annotations

import pytest

from socratic_ai_tutor.platform.contracts import ScopedValue
from socratic_ai_tutor.safety.contracts import Turn
from socratic_ai_tutor.shared.ids import LearnerId
from socratic_ai_tutor.shared.learnerdata import LearnerDataError, Nickname, RedactedText
from socratic_ai_tutor.shared.scope import LearnerScope, ScopeError
from socratic_ai_tutor.tutoring.application.learner_context import (
    MAX_TURNS,
    LearnerContext,
    LearnerFacts,
    read_display_name,
    recent_turns,
)
from socratic_ai_tutor.tutoring.application.ports import StoredEvent
from socratic_ai_tutor.tutoring.domain import Audience, Band, Label, MoveCommitted, MoveType, ResponseRecorded
from socratic_ai_tutor.tutoring.testing.neighbour_fakes import FakeProfiles
from socratic_ai_tutor.tutoring.testing.world import LEARNER_ID, TutoringWorld
from tests.property.tutoring.factories import HEARD, SPOKEN, validity_plan, verdict
from tests.property.tutoring.factories import at as moment

SCOPE = LearnerScope(LearnerId(LEARNER_ID))
OTHER = LearnerScope(LearnerId("learner-synthetic-2"))
WORDS = "A private thought of this learner."


def facts(name: str | None = "Sam", audience: Audience = Audience.ADULT, jurisdiction: str | None = "US") -> LearnerFacts:
    return LearnerFacts(None if name is None else Nickname(name), audience, jurisdiction)


def turns(*items: tuple[str, str]) -> tuple[Turn, ...]:
    return tuple(Turn(speaker, RedactedText(text)) for speaker, text in items)


def context(scope: LearnerScope = SCOPE, *, given: LearnerFacts | None = None, said: tuple[Turn, ...] = ()) -> LearnerContext:
    return LearnerContext.from_scope(scope, ScopedValue(scope, given or facts()), ScopedValue(scope, said))


# --- who may build it --------------------------------------------------------------------------------------------------------------


def test_a_context_is_built_from_values_read_under_the_scope_of_its_learner():
    said = turns(("tutor", "What do you make of that?"), ("learner", WORDS))
    built = context(given=facts("Sam", Audience.MINOR, "GB"), said=said)
    assert built.scope == SCOPE and built.display_name == Nickname("Sam") and built.audience is Audience.MINOR
    assert built.jurisdiction == "GB" and built.turns == said


def test_a_value_read_under_another_scope_is_refused_whichever_of_the_two_it_is():
    with pytest.raises(ScopeError):
        LearnerContext.from_scope(SCOPE, ScopedValue(OTHER, facts()), ScopedValue(SCOPE, ()))
    with pytest.raises(ScopeError):
        LearnerContext.from_scope(SCOPE, ScopedValue(SCOPE, facts()), ScopedValue(OTHER, turns(("learner", WORDS))))
    with pytest.raises(ScopeError):
        LearnerContext.from_scope(SCOPE, facts(), ScopedValue(SCOPE, ()))  # type: ignore[arg-type]  # a bare value has no scope at all


def test_a_context_is_not_constructible_any_other_way():
    with pytest.raises(TypeError):
        LearnerContext(object(), SCOPE, facts(), ())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        LearnerContext(None, SCOPE, facts(), ())  # type: ignore[arg-type]


def test_a_context_knows_no_interests_no_age_no_id_and_no_history_of_other_sessions():
    built = context()
    public = {name for name in dir(built) if not name.startswith("_")}
    assert public == {"scope", "display_name", "audience", "jurisdiction", "turns", "from_scope"}
    assert not hasattr(built, "interests") and not hasattr(built, "age") and not hasattr(built, "learner_id")
    with pytest.raises(AttributeError):
        built.extra = "something"  # type: ignore[attr-defined]  # a slotted class takes no more than it was made for


def test_only_the_last_turns_are_kept_oldest_first():
    many = turns(*[("learner" if i % 2 else "tutor", f"turn {i}") for i in range(MAX_TURNS + 4)])
    kept = context(said=many).turns
    assert len(kept) == MAX_TURNS and kept == many[-MAX_TURNS:]


# --- what it shows ------------------------------------------------------------------------------------------------------------------


def test_neither_the_representation_nor_the_text_of_a_context_or_its_facts_shows_a_word_of_the_learner():
    built = context(given=facts("Sam"), said=turns(("learner", WORDS)))
    assert repr(built) == "LearnerContext(turns=1)"
    assert "Sam" not in repr(facts("Sam")) and repr(facts("Sam")) == "LearnerFacts(audience='adult', named=True)"
    assert repr(facts(None)) == "LearnerFacts(audience='adult', named=False)"
    with pytest.raises(LearnerDataError):
        str(built.display_name)
    with pytest.raises(LearnerDataError):
        f"{built.turns[0].text}"


def test_the_facts_refuse_a_name_that_is_not_learner_data_and_an_audience_that_is_not_one():
    with pytest.raises(ValueError):
        LearnerFacts("Sam", Audience.ADULT, None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        LearnerFacts(None, "adult", None)  # type: ignore[arg-type]


def test_the_facts_take_the_audience_and_the_jurisdiction_the_plan_froze_and_the_name_given_now():
    plan = validity_plan(audience=Audience.MINOR, jurisdiction="GB")
    assert LearnerFacts.of(plan, Nickname("Sam")) == LearnerFacts(Nickname("Sam"), Audience.MINOR, "GB")
    assert LearnerFacts.of(plan, None).display_name is None


# --- the name, read from the profile ------------------------------------------------------------------------------------------------


def test_the_display_name_is_read_in_a_transaction_of_the_learners_scope_and_nothing_is_written():
    world = TutoringWorld(validity_plan())
    world.profiles.set(LEARNER_ID, "Robin")
    name = read_display_name(world.store, world.profiles, SCOPE)
    assert name.scope == SCOPE and name.value == Nickname("Robin") and world.store.read(SCOPE, world.session_id) == ()


def test_a_learner_the_profile_does_not_know_has_no_display_name():
    world = TutoringWorld(validity_plan())
    world.profiles = FakeProfiles()  # type: ignore[assignment]
    assert read_display_name(world.store, FakeProfiles(), SCOPE).value is None


def test_the_profile_of_another_learner_is_not_found_under_this_scope():
    world = TutoringWorld(validity_plan())
    world.profiles.set("learner-synthetic-2", "Alex")
    assert read_display_name(world.store, world.profiles, OTHER).value == Nickname("Alex")
    assert read_display_name(world.store, world.profiles, SCOPE).value == Nickname("Sam")  # each under its own scope


# --- the last turns of the session ----------------------------------------------------------------------------------------------------


def stored(version: int, event) -> StoredEvent:
    return StoredEvent("session-synthetic-1", version, f"event-{version}", event)


def said(version: int, text: str) -> StoredEvent:
    move = MoveCommitted(cmd_id=f"m{version}", at=moment(version), move=MoveType.ASK, text=text, verdict=verdict(text),
                         envelope=(MoveType.ASK,), policy_reason="test", meta=SPOKEN)
    return stored(version, move)


def answered(version: int, text: str | None, label: Label = Label.CLAIM) -> StoredEvent:
    heard = ResponseRecorded(cmd_id=f"r{version}", at=moment(version), pid="m2", qid=None, text=None if text is None else RedactedText(text),
                             label=label, band=Band.HIGH, meta=HEARD)
    return stored(version, heard)


def test_the_turns_are_what_the_tutor_said_and_what_the_learner_answered_in_order_and_a_silence_is_none():
    log = (said(2, "What do you make of that?"), answered(3, WORDS), said(4, "Say more."), answered(5, None, Label.SILENCE))
    found = recent_turns(log)
    assert [(t.speaker, t.text.reveal()) for t in found] == [("tutor", "What do you make of that?"), ("learner", WORDS), ("tutor", "Say more.")]


def test_the_turns_are_the_last_ones_only_and_a_text_longer_than_learner_data_may_be_is_cut_not_refused():
    log = tuple(said(i, f"turn {i}") for i in range(2, 12))
    assert [t.text.reveal() for t in recent_turns(log, limit=3)] == ["turn 9", "turn 10", "turn 11"]
    assert len(recent_turns(log)) == MAX_TURNS
    long = recent_turns((said(2, "x" * 5000),))
    assert len(long) == 1 and len(long[0].text.reveal()) == 2000


def test_the_turns_of_a_log_without_a_word_are_none():
    assert recent_turns(()) == ()
