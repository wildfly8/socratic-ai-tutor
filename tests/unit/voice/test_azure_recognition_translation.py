"""The anti-corruption layer's translation of Azure short-audio results (006-voice VOX-D13, FR-VOX-3, VOX-D10).

The rule under test: a hypothesis reaches the domain only with the confidence the vendor reported; a missing or
malformed confidence drops the hypothesis and is counted, and is never replaced by a default (constitution X).
"""

from __future__ import annotations

import json
import math
import pathlib

import pytest
from hypothesis import given
from hypothesis import strategies as st

from arkacademy.voice.adapters.azure_speech import translate_short_audio_result
from arkacademy.voice.application.ports import SpeechContractViolation, SpeechUnavailable
from arkacademy.voice.domain.recognition import RecognitionStatus

FIXTURES = pathlib.Path(__file__).resolve().parents[2] / "fixtures" / "voice" / "azure_speech"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def alternative(confidence: object, lexical: object = "brave", display: object = "Brave.") -> dict:
    return {"Confidence": confidence, "Lexical": lexical, "Display": display}


def success(*alternatives: object) -> dict:
    return {"RecognitionStatus": "Success", "Offset": 0, "Duration": 5_000_000, "NBest": list(alternatives)}


def test_success_maps_the_nbest_best_first_with_the_vendor_confidences() -> None:
    result = translate_short_audio_result(load("short_audio_detailed_success.json"), language="en-US")
    assert result.status is RecognitionStatus.RECOGNIZED
    assert [h.lexical for h in result.hypotheses] == ["brave", "brain", "grave"]
    assert [h.vendor_confidence for h in result.hypotheses] == [0.91, 0.42, 0.17]
    assert result.best is not None and result.best.display == "Brave."
    assert (result.offset_ms, result.duration_ms) == (50, 700)  # Offset and Duration are 100-nanosecond ticks
    assert result.language == "en-US"
    assert result.dropped == 0


def test_alternatives_out_of_order_are_sorted_best_first() -> None:
    result = translate_short_audio_result(
        success(alternative(0.2, "grave"), alternative(0.9, "brave"), alternative(0.5, "brain")), language="en-US"
    )
    assert [h.lexical for h in result.hypotheses] == ["brave", "brain", "grave"]


def test_duplicate_words_keep_the_highest_confidence_once() -> None:
    result = translate_short_audio_result(
        success(alternative(0.3, "brave", "brave"), alternative(0.8, " brave ", "Brave!")), language="en-US"
    )
    assert [(h.lexical, h.vendor_confidence, h.display) for h in result.hypotheses] == [("brave", 0.8, "Brave!")]


@pytest.mark.parametrize(
    "bad_confidence",
    [None, True, False, "0.9", 1.3, -0.1, math.nan, math.inf, [0.9]],
    ids=["missing", "true", "false", "string", "above-one", "negative", "nan", "infinite", "list"],
)
def test_a_malformed_confidence_drops_the_hypothesis_and_is_counted(bad_confidence: object) -> None:
    result = translate_short_audio_result(
        success(alternative(bad_confidence, "brave"), alternative(0.4, "brain")), language="en-US"
    )
    assert [h.lexical for h in result.hypotheses] == ["brain"]
    assert result.dropped == 1


def test_a_hypothesis_without_words_is_dropped() -> None:
    result = translate_short_audio_result(success(alternative(0.9, "  "), alternative(0.9, None)), language="en-US")
    assert result.status is RecognitionStatus.NO_MATCH
    assert result.hypotheses == ()
    assert result.dropped == 2


def test_a_missing_display_falls_back_to_the_lexical_form() -> None:
    result = translate_short_audio_result(success(alternative(0.7, "brave", None)), language="en-US")
    assert result.best is not None and result.best.display == "brave"


def test_success_with_only_unusable_alternatives_is_no_match() -> None:
    result = translate_short_audio_result(success(alternative(None), alternative("high")), language="en-US")
    assert result.status is RecognitionStatus.NO_MATCH
    assert result.best is None
    assert result.dropped == 2


@pytest.mark.parametrize(
    ("vendor_status", "expected"),
    [
        ("NoMatch", RecognitionStatus.NO_MATCH),
        ("InitialSilenceTimeout", RecognitionStatus.SILENCE),
        ("BabbleTimeout", RecognitionStatus.NOISE),
    ],
)
def test_non_success_statuses_carry_no_hypotheses(vendor_status: str, expected: RecognitionStatus) -> None:
    result = translate_short_audio_result(
        {"RecognitionStatus": vendor_status, "Offset": 1_200_000, "Duration": 3_500_000}, language="en-US"
    )
    assert result.status is expected
    assert result.hypotheses == ()
    assert (result.offset_ms, result.duration_ms) == (120, 350)


def test_the_no_match_fixture() -> None:
    assert translate_short_audio_result(load("short_audio_no_match.json"), language="en-US").status is (
        RecognitionStatus.NO_MATCH
    )


def test_a_vendor_error_is_a_retryable_unavailability() -> None:
    with pytest.raises(SpeechUnavailable) as raised:
        translate_short_audio_result({"RecognitionStatus": "Error"}, language="en-US")
    assert raised.value.retryable


@pytest.mark.parametrize(
    "payload",
    [
        {"RecognitionStatus": "SomethingNew"},
        {"RecognitionStatus": "Success", "DisplayText": "Brave."},  # the simple format: no NBest
        {"RecognitionStatus": "Success", "NBest": "brave"},
        {},
        ["Success"],
        None,
    ],
    ids=["unknown-status", "simple-format", "nbest-not-a-list", "empty", "list", "null"],
)
def test_responses_outside_the_documented_contract_are_violations(payload: object) -> None:
    with pytest.raises(SpeechContractViolation):
        translate_short_audio_result(payload, language="en-US")  # type: ignore[arg-type]


def test_malformed_offsets_become_unknown_rather_than_invented() -> None:
    payload = success(alternative(0.9))
    payload["Offset"], payload["Duration"] = -5, "700"
    result = translate_short_audio_result(payload, language="en-US")
    assert (result.offset_ms, result.duration_ms) == (None, None)


# --- property: no fabricated confidence, whatever the vendor sends -------------------------------------------------

VALID_CONFIDENCES = st.one_of(st.floats(min_value=0.0, max_value=1.0, allow_nan=False), st.sampled_from([0, 1]))
INVALID_CONFIDENCES = st.one_of(
    st.sampled_from([None, True, False, "0.9", "high", "", [0.9], {"value": 0.9}, 2, -1, math.nan, math.inf, -math.inf]),
    st.floats(min_value=1.0, max_value=1e12, exclude_min=True),
    st.floats(min_value=-1e12, max_value=0.0, exclude_max=True),
)
WORDS = st.sampled_from(["brave", "brain", "grave", " brave", "brave  ", "brave brave", "용감한", "", "   "])
ALTERNATIVES = st.one_of(
    st.fixed_dictionaries(
        {
            "Confidence": st.one_of(VALID_CONFIDENCES, INVALID_CONFIDENCES),
            "Lexical": st.one_of(WORDS, st.none(), st.integers()),
            "Display": st.one_of(WORDS, st.none()),
        }
    ),
    st.just("not an object"),
    st.just({}),
)


def _valid(alt: object) -> tuple[str, float] | None:
    """The oracle: an alternative is usable exactly when it has words and a confidence in [0, 1]."""
    if not isinstance(alt, dict):
        return None
    confidence, lexical = alt.get("Confidence"), alt.get("Lexical")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        return None
    if not (math.isfinite(confidence) and 0.0 <= confidence <= 1.0):
        return None
    if not isinstance(lexical, str) or not lexical.strip():
        return None
    return " ".join(lexical.split()), float(confidence)


@given(st.lists(ALTERNATIVES, max_size=8))
def test_property_every_published_confidence_comes_from_the_vendor(nbest: list) -> None:
    result = translate_short_audio_result(success(*nbest), language="en-US")
    usable = [v for v in map(_valid, nbest) if v is not None]
    best_by_word: dict[str, float] = {}
    for word, confidence in usable:
        best_by_word[word] = max(confidence, best_by_word.get(word, -1.0))

    assert result.dropped == len(nbest) - len(usable)
    assert (result.status is RecognitionStatus.RECOGNIZED) == bool(usable)
    assert {h.lexical: h.vendor_confidence for h in result.hypotheses} == best_by_word
    confidences = [h.vendor_confidence for h in result.hypotheses]
    assert confidences == sorted(confidences, reverse=True)
    assert all(0.0 <= c <= 1.0 for c in confidences)
