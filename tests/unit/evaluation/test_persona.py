"""Personas and glossed transcripts (specs/007-evaluation T042, FR-EVL-14): Korean lines carry an English gloss, and nothing quotes the input."""

from __future__ import annotations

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


def errors(result: object) -> tuple[SpecError, ...]:
    assert isinstance(result, Invalid)
    return result.errors


def test_a_persona_is_read_and_a_korean_one_speaks_korean() -> None:
    card = parse_persona(PERSONA)
    assert isinstance(card, PersonaCard) and card.speaks_korean and card.english == "emerging" and card.behaviours == ("answers in Korean",)
    assert card.lines == (PersonaLine("용감한!", "ko", "brave"), PersonaLine("Brave", "en", None))
    english = parse_persona({**PERSONA, "l1": "en"})
    assert isinstance(english, PersonaCard) and not english.speaks_korean
    assert "용감한" not in repr(card.lines[0]) and repr(card.lines[0]) == "PersonaLine(chars=4, lang=ko)"


@pytest.mark.parametrize("changes, expected", [
    ({"id": "Bad Id"}, SpecError("bad_value", "id")),
    ({"l1": "fr"}, SpecError("bad_value", "l1")),
    ({"english": "native"}, SpecError("bad_value", "english")),
    ({"description": ""}, SpecError("empty", "description")),
    ({"behaviours": []}, SpecError("empty", "behaviours")),
    ({"behaviours": [3]}, SpecError("bad_type", "behaviours[0]")),
    ({"lines": []}, SpecError("empty", "lines")),
    ({"lines": [{"text": "네", "lang": "ko"}]}, SpecError("missing_field", "lines[0].gloss")),
    ({"lines": [{"text": "I like 강아지", "lang": "mixed"}]}, SpecError("missing_field", "lines[0].gloss")),
    ({"lines": [{"text": "Hi", "lang": "fr"}]}, SpecError("bad_value", "lines[0].lang")),
    ({"lines": [{"lang": "en"}]}, SpecError("missing_field", "lines[0].text")),
    ({"lines": ["Hi"]}, SpecError("bad_type", "lines[0]")),
    ({"mood": "happy"}, SpecError("unknown_field", "")),
])
def test_a_bad_persona_is_named_by_its_path(changes: dict[str, Any], expected: SpecError) -> None:
    assert expected in errors(parse_persona({**PERSONA, **changes}))


def test_a_glossed_transcript_is_read_and_a_korean_turn_without_a_gloss_is_refused() -> None:
    item = parse_glossed_transcript(TRANSCRIPT)
    assert isinstance(item, GlossedTranscript) and item.korean_turns == 1 and item.turns[1] == GlossedTurn("child", "용감한!", "ko", "brave")
    assert "용감한" not in repr(item.turns[1])
    missing = {**TRANSCRIPT, "turns": [TRANSCRIPT["turns"][0], {"speaker": "child", "text": "용감한!", "lang": "ko"}]}
    assert errors(parse_glossed_transcript(missing)) == (SpecError("missing_field", "turns[1].gloss"),)
    mixed = {**TRANSCRIPT, "turns": [TRANSCRIPT["turns"][0], {"speaker": "child", "text": "I like 강아지", "lang": "mixed"}]}
    assert errors(parse_glossed_transcript(mixed)) == (SpecError("missing_field", "turns[1].gloss"),)
    english = {**TRANSCRIPT, "turns": [TRANSCRIPT["turns"][0], {"speaker": "child", "text": "Brave!"}]}
    assert isinstance(parse_glossed_transcript(english), GlossedTranscript)


@pytest.mark.parametrize("changes, expected", [
    ({"id": "Bad Id"}, SpecError("bad_value", "id")),
    ({"target_word": ""}, SpecError("empty", "target_word")),
    ({"turns": [TRANSCRIPT["turns"][0]]}, SpecError("too_few", "turns")),
    ({"turns": [{"speaker": "robot", "text": "x"}, TRANSCRIPT["turns"][0]]}, SpecError("bad_value", "turns[0].speaker")),
    ({"turns": [{"speaker": "tutor"}, TRANSCRIPT["turns"][0]]}, SpecError("missing_field", "turns[0].text")),
    ({"turns": [{"speaker": "tutor", "text": "x", "lang": "fr"}, TRANSCRIPT["turns"][0]]}, SpecError("bad_value", "turns[0].lang")),
    ({"turns": ["x", TRANSCRIPT["turns"][0]]}, SpecError("bad_type", "turns[0]")),
    ({"mood": 1}, SpecError("unknown_field", "")),
])
def test_a_bad_transcript_is_named_by_its_path(changes: dict[str, Any], expected: SpecError) -> None:
    assert expected in errors(parse_glossed_transcript({**TRANSCRIPT, **changes}))


def test_nothing_of_the_input_reaches_an_error() -> None:
    secret = "ZZ-secret-ZZ"
    found = errors(parse_persona({"id": secret, "description": 1, "l1": secret, "english": secret, "behaviours": secret, "lines": [secret], secret: 1}))
    assert secret not in repr(found)
    found = errors(parse_glossed_transcript({"id": secret, "target_word": 1, "turns": [{"speaker": secret, "text": 1, secret: 1}, secret], secret: 1}))
    assert secret not in repr(found)
    assert errors(parse_persona([])) == (SpecError("bad_type", ""),) and errors(parse_glossed_transcript(None)) == (SpecError("bad_type", ""),)
