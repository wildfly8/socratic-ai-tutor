"""The limits of the persona decoder (specs/007-evaluation FR-EVL-4, EVL-D33, T104): every bound, every key a file may lack, the paths the errors name, and that a
line or a voice of the file that cannot be read is reported once and the card is refused."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.domain.persona import (
    ACCENTS,
    MAX_LINE,
    PAUSE_MS,
    PAUSES,
    RATE_WPM,
    PersonaCard,
    PersonaLine,
    VoiceProfile,
    parse_persona,
)
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.evaluation.domain.scenario import INTENTS

PERSONA: dict[str, Any] = {
    "id": "thoughtful-pauser", "description": "An adult learner who thinks aloud.", "behaviours": ["pauses in the middle of an answer"],
    "lines": [{"text": "I think it follows.", "intend": "full_claim"}, {"text": "Hmm."}],
    "voice": {"profile": "adult-thoughtful-pauser", "rate_wpm": 130, "accent": "neutral", "pauses": "long"}}


def persona(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(PERSONA)
    data.update(changes)
    return {k: v for k, v in data.items() if v is not ...}


def voice(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(PERSONA["voice"])
    data.update(changes)
    return {k: v for k, v in data.items() if v is not ...}


def errors(result: object) -> list[SpecError]:
    assert isinstance(result, Invalid), result
    return list(result.errors)


def test_each_key_a_persona_lacks_is_named_alone() -> None:
    for key in PERSONA:
        assert errors(parse_persona(persona(**{key: ...}))) == [SpecError("missing_field", key)], key
    assert errors(parse_persona({})) == [SpecError("missing_field", key) for key in PERSONA]
    assert errors(parse_persona("card")) == [SpecError("bad_type", "")]
    assert errors(parse_persona(None)) == [SpecError("bad_type", "")]


def test_the_card_has_what_the_file_says_in_the_order_it_says_it() -> None:
    card = parse_persona(persona(behaviours=["a", "b", "c"]))
    assert card == PersonaCard("thoughtful-pauser", "An adult learner who thinks aloud.", ("a", "b", "c"),
                               (PersonaLine("I think it follows.", "full_claim"), PersonaLine("Hmm.", None)), VoiceProfile("adult-thoughtful-pauser", 130, "neutral", "long"))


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
    ({"behaviours": "thinks aloud"}, [SpecError("bad_type", "behaviours")]),
    ({"behaviours": ["b" * 141]}, [SpecError("too_long", "behaviours[0]")]),
    ({"behaviours": ["ok", ""]}, [SpecError("empty", "behaviours[1]")]),
    ({"behaviours": ["ok", "ok", 3]}, [SpecError("bad_type", "behaviours[2]")]),
    ({"behaviours": ["b"] * 9}, [SpecError("too_many", "behaviours")]),
    ({"behaviours": []}, [SpecError("empty", "behaviours")]),
    ({"lines": "line"}, [SpecError("bad_type", "lines")]),
    ({"lines": [{"text": "Hi"}] * 13}, [SpecError("too_many", "lines")]),
    ({"lines": []}, [SpecError("empty", "lines")]),
])
def test_each_field_of_a_persona_is_checked_and_named_by_its_path(changes: dict[str, Any], expected: list[SpecError]) -> None:
    assert errors(parse_persona(persona(**changes))) == expected


def test_the_longest_texts_and_the_most_items_are_allowed() -> None:
    longest = {"text": "t" * MAX_LINE, "intend": "full_claim"}
    card = parse_persona(persona(description="d" * 300, behaviours=["b" * 140] * 8, lines=[longest] * 12))
    assert isinstance(card, PersonaCard) and len(card.description) == 300 and len(card.behaviours) == 8 and len(card.lines) == 12
    assert card.lines[0] == PersonaLine("t" * MAX_LINE, "full_claim") and MAX_LINE == 160


@pytest.mark.parametrize(("line", "expected"), [
    ({"text": "t" * (MAX_LINE + 1)}, [SpecError("too_long", "lines[1].text")]),
    ({"text": ""}, [SpecError("empty", "lines[1].text")]),
    ({"text": 4}, [SpecError("bad_type", "lines[1].text")]),
    ({"text": "Hi", "intend": "sulk"}, [SpecError("bad_value", "lines[1].intend")]),
    ({"text": "Hi", "intend": None}, [SpecError("bad_type", "lines[1].intend")]),
    ({"text": "Hi", "intend": 3}, [SpecError("bad_type", "lines[1].intend")]),
    ({"text": "Hi", "extra": 1}, [SpecError("unknown_field", "lines[1]")]),
    ({"text": "Hi", "lang": "en"}, [SpecError("unknown_field", "lines[1]")]),
    ({"text": "Hi", "gloss": "hello"}, [SpecError("unknown_field", "lines[1]")]),
    ({"intend": "full_claim"}, [SpecError("missing_field", "lines[1].text")]),
    ({}, [SpecError("missing_field", "lines[1].text")]),
])
def test_each_field_of_a_line_is_checked_and_it_has_a_text_and_may_have_an_intention(line: dict[str, Any], expected: list[SpecError]) -> None:
    assert errors(parse_persona(persona(lines=[PERSONA["lines"][0], line]))) == expected


def test_every_intention_a_scenario_may_name_is_one_a_line_may_show() -> None:
    for intention in INTENTS:
        card = parse_persona(persona(lines=[{"text": "A line.", "intend": intention}]))
        assert isinstance(card, PersonaCard) and card.lines[0].intend == intention


def test_every_line_that_cannot_be_read_is_reported_and_none_is_kept() -> None:
    both = persona(lines=[{"text": ""}, {"text": "ok"}, {"text": "ok", "intend": "sulk"}, "x"])
    assert errors(parse_persona(both)) == [SpecError("empty", "lines[0].text"), SpecError("bad_value", "lines[2].intend"), SpecError("bad_type", "lines[3]")]


def test_the_repr_of_a_line_says_how_long_it_is_and_never_what_it_says() -> None:
    assert repr(PersonaLine("The conclusion follows.", "full_claim")) == "PersonaLine(chars=23, intend=full_claim)"
    assert repr(PersonaLine("Hmm.", None)) == "PersonaLine(chars=4, intend=None)"


# --- the voice --------------------------------------------------------------------------------------------------------------------


def test_each_key_a_voice_lacks_is_named_alone() -> None:
    for key in PERSONA["voice"]:
        assert errors(parse_persona(persona(voice=voice(**{key: ...})))) == [SpecError("missing_field", f"voice.{key}")], key
    assert errors(parse_persona(persona(voice={}))) == [SpecError("missing_field", f"voice.{key}") for key in PERSONA["voice"]]
    assert errors(parse_persona(persona(voice="soft"))) == [SpecError("bad_type", "voice")]


@pytest.mark.parametrize(("changes", "expected"), [
    ({"profile": "Adult"}, [SpecError("bad_value", "voice.profile")]),
    ({"profile": ""}, [SpecError("empty", "voice.profile")]),
    ({"profile": 3}, [SpecError("bad_type", "voice.profile")]),
    ({"rate_wpm": 89}, [SpecError("bad_value", "voice.rate_wpm")]),
    ({"rate_wpm": 221}, [SpecError("bad_value", "voice.rate_wpm")]),
    ({"rate_wpm": "130"}, [SpecError("bad_type", "voice.rate_wpm")]),
    ({"rate_wpm": 130.5}, [SpecError("bad_type", "voice.rate_wpm")]),
    ({"accent": "posh"}, [SpecError("bad_value", "voice.accent")]),
    ({"accent": None}, [SpecError("bad_type", "voice.accent")]),
    ({"pauses": "never"}, [SpecError("bad_value", "voice.pauses")]),
    ({"pauses": 600}, [SpecError("bad_type", "voice.pauses")]),
    ({"colour": "red"}, [SpecError("unknown_field", "voice")]),
])
def test_each_field_of_a_voice_is_checked_and_named_by_its_path(changes: dict[str, Any], expected: list[SpecError]) -> None:
    assert errors(parse_persona(persona(voice=voice(**changes)))) == expected


def test_the_edges_of_the_voice_are_allowed_and_every_accent_and_pause_is_a_voice() -> None:
    assert RATE_WPM == (90, 220)
    for rate in RATE_WPM:
        assert parse_persona(persona(voice=voice(rate_wpm=rate))).voice.rate_wpm == rate  # type: ignore[union-attr]
    assert [parse_persona(persona(voice=voice(accent=a))).voice.accent for a in ACCENTS] == list(ACCENTS)  # type: ignore[union-attr]
    assert [parse_persona(persona(voice=voice(pauses=p))).voice.pause_ms for p in PAUSES] == [0, 600, 1600]  # type: ignore[union-attr]
    assert PAUSE_MS == {"none": 0, "short": 600, "long": 1600} and all(ms < 2000 for ms in PAUSE_MS.values())  # below the silence window of 006 (VOX-D23)


def test_a_voice_profile_is_data_for_a_synthesis_partner_and_no_real_persons() -> None:
    card = parse_persona(persona())
    assert isinstance(card, PersonaCard) and card.voice.profile_id.startswith("adult-")
    assert not hasattr(card.voice, "sample") and not hasattr(card.voice, "clone_of")  # a profile names a rate, an accent label and a pause style, never a recording
