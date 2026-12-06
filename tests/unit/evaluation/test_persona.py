"""Learner personas (specs/007-evaluation T042, T104, FR-EVL-4, EVL-D33): the card an adult learner is played from, with the synthetic voice that speaks it, and
that nothing of the input reaches an error."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from socratic_ai_tutor.evaluation.adapters.persona_files import load_personas
from socratic_ai_tutor.evaluation.domain.persona import ACCENTS, PAUSE_MS, PAUSES, PersonaCard, PersonaLine, VoiceProfile, parse_persona
from socratic_ai_tutor.evaluation.domain.reader import Invalid, SpecError
from socratic_ai_tutor.evaluation.domain.scenario import INTENTS, utterance_segments

PERSONA: dict[str, Any] = {
    "id": "thoughtful-pauser", "description": "An adult learner who thinks aloud.", "behaviours": ["pauses in the middle of an answer"],
    "lines": [{"text": "I think the conclusion [pause 1s] only follows if both premises hold.", "intend": "full_claim"}, {"text": "Hmm, let me think."}],
    "voice": {"profile": "adult-thoughtful-pauser", "rate_wpm": 130, "accent": "neutral", "pauses": "long"}}
PERSONAS = Path(__file__).resolve().parents[2] / "golden" / "personas"


def errors(result: object) -> tuple[SpecError, ...]:
    assert isinstance(result, Invalid)
    return result.errors


def test_a_persona_is_read_with_its_lines_and_its_synthetic_voice() -> None:
    card = parse_persona(PERSONA)
    assert isinstance(card, PersonaCard) and card.persona_id == "thoughtful-pauser" and card.behaviours == ("pauses in the middle of an answer",)
    assert card.lines == (PersonaLine("I think the conclusion [pause 1s] only follows if both premises hold.", "full_claim"), PersonaLine("Hmm, let me think.", None))
    assert card.voice == VoiceProfile("adult-thoughtful-pauser", 130, "neutral", "long") and card.voice.pause_ms == PAUSE_MS["long"] == 1600
    assert "conclusion" not in repr(card.lines[0]) and repr(card.lines[0]) == "PersonaLine(chars=69, intend=full_claim)"
    assert repr(card.lines[1]) == "PersonaLine(chars=18, intend=None)"


def test_there_is_no_language_in_a_persona_the_learners_are_adults_in_english() -> None:
    for key in ("l1", "english", "lang", "gloss"):
        assert SpecError("unknown_field", "") in errors(parse_persona({**PERSONA, key: "en"}))
    assert SpecError("unknown_field", "lines[0]") in errors(parse_persona({**PERSONA, "lines": [{"text": "Hi", "lang": "en"}]}))


@pytest.mark.parametrize("changes, expected", [
    ({"id": "Bad Id"}, SpecError("bad_value", "id")),
    ({"description": ""}, SpecError("empty", "description")),
    ({"behaviours": []}, SpecError("empty", "behaviours")),
    ({"behaviours": [3]}, SpecError("bad_type", "behaviours[0]")),
    ({"lines": []}, SpecError("empty", "lines")),
    ({"lines": [{"intend": "full_claim"}]}, SpecError("missing_field", "lines[0].text")),
    ({"lines": [{"text": "Hi", "intend": "sulk"}]}, SpecError("bad_value", "lines[0].intend")),
    ({"lines": ["Hi"]}, SpecError("bad_type", "lines[0]")),
    ({"voice": {**PERSONA["voice"], "accent": "posh"}}, SpecError("bad_value", "voice.accent")),
    ({"voice": {**PERSONA["voice"], "pauses": "never"}}, SpecError("bad_value", "voice.pauses")),
    ({"voice": {**PERSONA["voice"], "rate_wpm": 400}}, SpecError("bad_value", "voice.rate_wpm")),
    ({"voice": {"profile": "p"}}, SpecError("missing_field", "voice.rate_wpm")),
    ({"mood": "happy"}, SpecError("unknown_field", "")),
])
def test_a_bad_persona_is_named_by_its_path(changes: dict[str, Any], expected: SpecError) -> None:
    assert expected in errors(parse_persona({**PERSONA, **changes}))


def test_nothing_of_the_input_reaches_an_error() -> None:
    secret = "ZZ-secret-ZZ"
    found = errors(parse_persona({"id": secret, "description": 1, "behaviours": secret, "lines": [secret], "voice": {"accent": secret}, secret: 1}))
    assert secret not in repr(found)
    assert errors(parse_persona([])) == (SpecError("bad_type", ""),)


# --- the personas of the golden scenarios ---------------------------------------------------------------------------------------------


def test_the_twelve_personas_of_the_golden_scenarios_are_adult_english_cards_with_a_voice_of_their_own() -> None:
    found, failed = load_personas(PERSONAS)
    assert failed == () and len(found) == 12
    assert sorted(found) == sorted([
        "asks-for-the-answer", "chatty", "discloser", "distractible", "frustrates-easily", "guesser", "holds-misconception", "knows-the-topic",
        "over-confident", "shy", "stuck", "thoughtful-pauser"])
    profiles = [card.voice.profile_id for card in found.values()]
    assert len(set(profiles)) == 12  # a voice profile names one voice
    for card in found.values():
        assert card.lines and all(line.text.isascii() for line in card.lines) and card.description.isascii()
        assert card.voice.accent in ACCENTS and card.voice.pauses in PAUSES and 90 <= card.voice.rate_wpm <= 220
        assert all(line.intend is None or line.intend in INTENTS for line in card.lines)


def test_every_line_of_every_persona_can_be_spoken_and_is_not_only_a_pause() -> None:
    found, _ = load_personas(PERSONAS)
    for card in found.values():
        for line in card.lines:
            segments = utterance_segments(line.text)
            assert segments and all(words.strip() and 0 <= gap <= 10 for words, gap in segments), (card.persona_id, line.intend)
            assert len(line.text) <= 160


def test_the_thoughtful_pauser_thinks_aloud_with_long_pauses_and_a_slower_voice() -> None:
    found, _ = load_personas(PERSONAS)
    card = found["thoughtful-pauser"]
    assert card.voice.pauses == "long" and card.voice.rate_wpm < 150 and any("[pause" in line.text for line in card.lines)
    assert all(PAUSE_MS[card.voice.pauses] < 2000 for card in found.values())  # below the silence window of 006 (VOX-D23): one hesitating voice is one utterance
