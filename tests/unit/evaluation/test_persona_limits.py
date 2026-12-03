"""The limits of the persona and glossed-transcript decoders (specs/007-evaluation FR-EVL-4, FR-EVL-14, EVL-D13): every bound on both sides, every key
a file may lack, the paths the errors name, and that a line of the file that cannot be read is reported once and dropped."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.domain.persona import (
    GlossedTranscript,
    GlossedTurn,
    PersonaCard,
    PersonaLine,
    parse_glossed_transcript,
    parse_persona,
)
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError

PERSONA: dict[str, Any] = {"id": "ko-efl-emerging", "description": "A Korean five-year-old.", "l1": "ko", "english": "emerging",
                           "behaviours": ["answers in Korean"], "lines": [{"text": "용감한!", "lang": "ko", "gloss": "brave"}, {"text": "Brave", "lang": "en"}]}
TRANSCRIPT: dict[str, Any] = {"id": "ko-efl-01", "target_word": "brave", "turns": [
    {"speaker": "tutor", "text": "Who tries even when scared?"}, {"speaker": "child", "text": "용감한!", "lang": "ko", "gloss": "brave"}]}


def persona(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(PERSONA)
    data.update(changes)
    return {k: v for k, v in data.items() if v is not ...}


def transcript(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(TRANSCRIPT)
    data.update(changes)
    return {k: v for k, v in data.items() if v is not ...}


def errors(result: object) -> list[SpecError]:
    assert isinstance(result, Invalid), result
    return list(result.errors)


# --- the persona card -------------------------------------------------------------------------------------------------------------


def test_each_key_a_persona_lacks_is_named_alone() -> None:
    for key in PERSONA:
        assert errors(parse_persona(persona(**{key: ...}))) == [SpecError("missing_field", key)], key
    assert errors(parse_persona({})) == [SpecError("missing_field", key) for key in PERSONA]
    assert errors(parse_persona("card")) == [SpecError("bad_type", "")]


def test_the_card_has_what_the_file_says_in_the_order_it_says_it() -> None:
    card = parse_persona(persona(behaviours=["a", "b", "c"], english="none", l1="en"))
    assert card == PersonaCard("ko-efl-emerging", "A Korean five-year-old.", "en", "none", ("a", "b", "c"),
                               (PersonaLine("용감한!", "ko", "brave"), PersonaLine("Brave", "en", None)))
    assert [parse_persona(persona(english=level)).english for level in ("none", "emerging", "developing", "fluent")] == ["none", "emerging", "developing", "fluent"]  # type: ignore[union-attr]


def test_the_id_is_a_lower_case_name_of_at_most_forty_one_characters() -> None:
    assert isinstance(parse_persona(persona(id="a" + "b" * 40)), PersonaCard)
    assert isinstance(parse_persona(persona(id="k9-x")), PersonaCard)
    for bad in ("a" * 42, "1abc", "-abc", "Abc", "ab c", "ab_c", ""):
        assert errors(parse_persona(persona(id=bad))) == [SpecError("bad_value" if bad else "empty", "id")], bad
    assert errors(parse_persona(persona(id=7))) == [SpecError("bad_type", "id")]


@pytest.mark.parametrize(("changes", "expected"), [
    ({"description": "d" * 301}, [SpecError("too_long", "description")]),
    ({"description": "  "}, [SpecError("empty", "description")]),
    ({"description": 3}, [SpecError("bad_type", "description")]),
    ({"l1": "ko-KR"}, [SpecError("bad_value", "l1")]),
    ({"l1": "mixed"}, [SpecError("bad_value", "l1")]),  # a child's first language is one of two; a line may mix
    ({"l1": 1}, [SpecError("bad_type", "l1")]),
    ({"english": "Fluent"}, [SpecError("bad_value", "english")]),
    ({"english": None}, [SpecError("bad_type", "english")]),
    ({"behaviours": "answers in Korean"}, [SpecError("bad_type", "behaviours")]),
    ({"behaviours": ["b" * 121]}, [SpecError("too_long", "behaviours[0]")]),
    ({"behaviours": ["ok", ""]}, [SpecError("empty", "behaviours[1]")]),
    ({"behaviours": ["ok", "ok", 3]}, [SpecError("bad_type", "behaviours[2]")]),
    ({"behaviours": ["b"] * 9}, [SpecError("too_many", "behaviours")]),
    ({"lines": "line"}, [SpecError("bad_type", "lines")]),
    ({"lines": [{"text": "Hi", "lang": "en"}] * 13}, [SpecError("too_many", "lines")]),
])
def test_each_field_of_a_persona_is_checked_and_named_by_its_path(changes: dict[str, Any], expected: list[SpecError]) -> None:
    assert errors(parse_persona(persona(**changes))) == expected


def test_the_longest_texts_and_the_most_items_are_allowed() -> None:
    longest = {"text": "t" * 120, "lang": "ko", "gloss": "g" * 120}
    card = parse_persona(persona(description="d" * 300, behaviours=["b" * 120] * 8, lines=[longest] * 12))
    assert isinstance(card, PersonaCard) and len(card.description) == 300 and len(card.behaviours) == 8 and len(card.lines) == 12
    assert card.lines[0] == PersonaLine("t" * 120, "ko", "g" * 120)


@pytest.mark.parametrize(("line", "expected"), [
    ({"text": "t" * 121, "lang": "en"}, [SpecError("too_long", "lines[1].text")]),
    ({"text": "", "lang": "en"}, [SpecError("empty", "lines[1].text")]),
    ({"text": 4, "lang": "en"}, [SpecError("bad_type", "lines[1].text")]),
    ({"text": "Hi", "lang": "EN"}, [SpecError("bad_value", "lines[1].lang")]),
    ({"text": "Hi", "lang": None}, [SpecError("bad_type", "lines[1].lang")]),
    ({"text": "Hi", "lang": "en", "gloss": "g" * 121}, [SpecError("too_long", "lines[1].gloss")]),
    ({"text": "Hi", "lang": "en", "gloss": 3}, [SpecError("bad_type", "lines[1].gloss")]),
    ({"text": "네", "lang": "ko", "gloss": ""}, [SpecError("empty", "lines[1].gloss")]),  # a gloss that is there and unreadable is reported once
    ({"text": "네", "lang": "ko", "gloss": 3}, [SpecError("bad_type", "lines[1].gloss")]),
    ({"text": "네", "lang": "mixed", "gloss": ["yes"]}, [SpecError("bad_type", "lines[1].gloss")]),
    ({"text": "네", "lang": "ko"}, [SpecError("missing_field", "lines[1].gloss")]),
    ({"text": "네", "lang": "mixed"}, [SpecError("missing_field", "lines[1].gloss")]),
    ({"text": "Hi", "lang": "en", "extra": 1}, [SpecError("unknown_field", "lines[1]")]),
    ({"lang": "en"}, [SpecError("missing_field", "lines[1].text")]),
    ({"text": "Hi"}, [SpecError("missing_field", "lines[1].lang")]),
    ({}, [SpecError("missing_field", "lines[1].text"), SpecError("missing_field", "lines[1].lang")]),
    ({"text": "네", "lang": "fr"}, [SpecError("bad_value", "lines[1].lang")]),  # no language, no demand for a gloss
])
def test_each_field_of_a_line_is_checked_and_a_korean_line_needs_its_gloss(line: dict[str, Any], expected: list[SpecError]) -> None:
    assert errors(parse_persona(persona(lines=[PERSONA["lines"][0], line]))) == expected


def test_an_english_line_may_carry_a_gloss_and_none_is_asked_for() -> None:
    card = parse_persona(persona(lines=[{"text": "Hi", "lang": "en", "gloss": "hello"}, {"text": "Bye", "lang": "en"}]))
    assert isinstance(card, PersonaCard) and [line.gloss for line in card.lines] == ["hello", None]


def test_every_line_that_cannot_be_read_is_reported_and_none_is_kept() -> None:
    both = persona(lines=[{"text": "", "lang": "en"}, {"text": "ok", "lang": "en"}, {"text": "네", "lang": "ko"}, "x"])
    assert errors(parse_persona(both)) == [SpecError("empty", "lines[0].text"), SpecError("missing_field", "lines[2].gloss"), SpecError("bad_type", "lines[3]")]


def test_the_repr_of_a_line_says_how_long_it_is_and_never_what_it_says() -> None:
    assert repr(PersonaLine("용감한!", "ko", "brave")) == "PersonaLine(chars=4, lang=ko)"
    assert repr(GlossedTurn("child", "용감한!", "ko", "brave")) == "GlossedTurn(child, chars=4, lang=ko)"


# --- the glossed transcript -------------------------------------------------------------------------------------------------------


def test_each_key_a_transcript_lacks_is_named_alone() -> None:
    for key in TRANSCRIPT:
        assert errors(parse_glossed_transcript(transcript(**{key: ...}))) == [SpecError("missing_field", key)], key
    assert errors(parse_glossed_transcript({})) == [SpecError("missing_field", key) for key in TRANSCRIPT]


def test_a_transcript_is_read_into_its_turns_in_order() -> None:
    item = parse_glossed_transcript(transcript(turns=[
        {"speaker": "tutor", "text": "Who tries even when scared?"}, {"speaker": "child", "text": "용감한!", "lang": "ko", "gloss": "brave"},
        {"speaker": "tutor", "text": "Yes!", "lang": "en", "gloss": "so"}, {"speaker": "child", "text": "I like 강아지", "lang": "mixed", "gloss": "dog"}]))
    assert item == GlossedTranscript("ko-efl-01", "brave", (
        GlossedTurn("tutor", "Who tries even when scared?", "en", None), GlossedTurn("child", "용감한!", "ko", "brave"),
        GlossedTurn("tutor", "Yes!", "en", "so"), GlossedTurn("child", "I like 강아지", "mixed", "dog")))
    assert isinstance(item, GlossedTranscript) and item.korean_turns == 2  # every turn that is not English counts, mixed included


def test_the_id_and_the_target_word_have_their_limits() -> None:
    assert isinstance(parse_glossed_transcript(transcript(id="a" + "b" * 60)), GlossedTranscript)
    assert isinstance(parse_glossed_transcript(transcript(id="7-ko")), GlossedTranscript)
    for bad in ("a" * 62, "-ko", "Ko", "ko 1", "ko_1"):
        assert errors(parse_glossed_transcript(transcript(id=bad))) == [SpecError("bad_value", "id")], bad
    assert errors(parse_glossed_transcript(transcript(id=""))) == [SpecError("empty", "id")]
    assert errors(parse_glossed_transcript(transcript(id=None))) == [SpecError("bad_type", "id")]
    assert isinstance(parse_glossed_transcript(transcript(target_word="w" * 40)), GlossedTranscript)
    assert errors(parse_glossed_transcript(transcript(target_word="w" * 41))) == [SpecError("too_long", "target_word")]
    assert errors(parse_glossed_transcript(transcript(target_word=" "))) == [SpecError("empty", "target_word")]
    assert errors(parse_glossed_transcript(transcript(target_word=5))) == [SpecError("bad_type", "target_word")]


def test_a_transcript_has_two_to_sixty_turns() -> None:
    turn = {"speaker": "tutor", "text": "x"}
    assert len(parse_glossed_transcript(transcript(turns=[turn] * 2)).turns) == 2  # type: ignore[union-attr]
    assert len(parse_glossed_transcript(transcript(turns=[turn] * 60)).turns) == 60  # type: ignore[union-attr]
    assert errors(parse_glossed_transcript(transcript(turns=[turn]))) == [SpecError("too_few", "turns")]
    assert errors(parse_glossed_transcript(transcript(turns=[]))) == [SpecError("too_few", "turns")]
    assert errors(parse_glossed_transcript(transcript(turns=[turn] * 61))) == [SpecError("too_many", "turns")]
    assert errors(parse_glossed_transcript(transcript(turns="talk"))) == [SpecError("bad_type", "turns")]


@pytest.mark.parametrize(("turn", "expected"), [
    ({"speaker": "tutor", "text": "t" * 301}, [SpecError("too_long", "turns[0].text")]),
    ({"speaker": "tutor", "text": ""}, [SpecError("empty", "turns[0].text")]),
    ({"speaker": "tutor", "text": 3}, [SpecError("bad_type", "turns[0].text")]),
    ({"speaker": "Tutor", "text": "x"}, [SpecError("bad_value", "turns[0].speaker")]),
    ({"speaker": 3, "text": "x"}, [SpecError("bad_type", "turns[0].speaker")]),
    ({"speaker": "tutor", "text": "x", "lang": "fr"}, [SpecError("bad_value", "turns[0].lang")]),
    ({"speaker": "tutor", "text": "x", "lang": 3}, [SpecError("bad_type", "turns[0].lang")]),
    ({"speaker": "tutor", "text": "x", "gloss": "g" * 301}, [SpecError("too_long", "turns[0].gloss")]),
    ({"speaker": "tutor", "text": "x", "gloss": 3}, [SpecError("bad_type", "turns[0].gloss")]),
    ({"speaker": "child", "text": "네", "lang": "ko", "gloss": ""}, [SpecError("empty", "turns[0].gloss")]),  # present and unreadable: reported once
    ({"speaker": "child", "text": "네", "lang": "mixed", "gloss": 4}, [SpecError("bad_type", "turns[0].gloss")]),
    ({"speaker": "child", "text": "네", "lang": "ko"}, [SpecError("missing_field", "turns[0].gloss")]),
    ({"speaker": "child", "text": "네", "lang": "mixed"}, [SpecError("missing_field", "turns[0].gloss")]),
    ({"speaker": "child", "text": "네", "lang": "fr"}, [SpecError("bad_value", "turns[0].lang")]),
    ({"speaker": "child"}, [SpecError("missing_field", "turns[0].text")]),
    ({"text": "x"}, [SpecError("missing_field", "turns[0].speaker")]),
    ({}, [SpecError("missing_field", "turns[0].speaker"), SpecError("missing_field", "turns[0].text")]),
    ({"speaker": "child", "text": "x", "extra": 1}, [SpecError("unknown_field", "turns[0]")]),
    ("turn", [SpecError("bad_type", "turns[0]")]),
])
def test_each_field_of_a_turn_is_checked_and_a_korean_turn_needs_its_gloss(turn: Any, expected: list[SpecError]) -> None:
    assert errors(parse_glossed_transcript(transcript(turns=[turn, TRANSCRIPT["turns"][0]]))) == expected


def test_the_longest_turn_is_allowed_and_an_english_turn_needs_no_gloss() -> None:
    longest = {"speaker": "child", "text": "t" * 300, "lang": "ko", "gloss": "g" * 300}
    item = parse_glossed_transcript(transcript(turns=[longest, {"speaker": "tutor", "text": "ok"}]))
    assert isinstance(item, GlossedTranscript) and item.turns[0] == GlossedTurn("child", "t" * 300, "ko", "g" * 300) and item.turns[1].gloss is None
    assert item.turns[1].lang == "en"  # the language of a turn that says none is English


def test_every_turn_that_cannot_be_read_is_reported() -> None:
    turns = [{"speaker": "x", "text": "ok"}, {"speaker": "tutor", "text": "ok"}, {"speaker": "child", "text": "네", "lang": "ko"}, 3]
    assert errors(parse_glossed_transcript(transcript(turns=turns))) == [
        SpecError("bad_value", "turns[0].speaker"), SpecError("missing_field", "turns[2].gloss"), SpecError("bad_type", "turns[3]")]
