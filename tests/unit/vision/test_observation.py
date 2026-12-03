"""The observation language of the vision context (010-vision VIS-I1, VIS-D3): observable behaviours, never interpretations."""

from __future__ import annotations

import json
import math
import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.vision.domain.observation import (
    PARTNER_NAMES,
    Observation,
    ObservationKind,
    Provenance,
    Translation,
    finite_float,
    translate,
)

pytestmark = [pytest.mark.invariant("VIS-I1", "unit")]  # the whole module is the unit evidence of VIS-I1

WORDS = frozenset({"ball", "apple", "brave"})
PROVENANCE = Provenance("nuance", "model-2027-01", 12.5)


def exactly(text: str) -> str:
    return "^" + re.escape(text) + "$"


def payload(*detections: dict, partner: str = "nuance", model: str = "m-1", at: float = 3.0) -> dict:
    return {"partner": partner, "model_version": model, "frame_time": at, "detections": list(detections)}


def test_the_taxonomy_is_exactly_the_six_observable_behaviours() -> None:
    assert {k.value for k in ObservationKind} == {
        "face_present", "gaze_off_screen", "hand_raised", "pointing_at_screen", "object_shown", "speaking_visible",
    }


def test_known_detections_become_observations_with_their_provenance() -> None:
    result = translate(payload({"name": "gaze_off_screen", "score": 0.7}, {"name": "hand_raised", "score": 1}), word_list=WORDS)
    assert result == Translation(
        (
            Observation(ObservationKind.GAZE_OFF_SCREEN, 0.7, Provenance("nuance", "m-1", 3.0)),
            Observation(ObservationKind.HAND_RAISED, 1.0, Provenance("nuance", "m-1", 3.0)),
        ),
        dropped=0,
    )


def test_an_object_is_shown_only_if_it_is_a_word_of_the_lesson() -> None:
    kept = translate(payload({"name": "object", "score": 0.9, "object": "ball"}), word_list=WORDS)
    assert kept.observations[0].label == "ball" and kept.observations[0].kind is ObservationKind.OBJECT_SHOWN
    for detection in ({"name": "object", "score": 0.9, "object": "cat"}, {"name": "object", "score": 0.9},
                      {"name": "object", "score": 0.9, "object": 5}):
        assert translate(payload(detection), word_list=WORDS) == Translation((), dropped=1)


@pytest.mark.parametrize("name", ["confused", "bored", "sad", "happy", "attentive", "frustrated", "clever", "emotion", "FACE"])
def test_an_interpretation_never_crosses_the_boundary_it_is_dropped_and_counted(name: str) -> None:
    assert translate(payload({"name": name, "score": 0.81}), word_list=WORDS) == Translation((), dropped=1)


@pytest.mark.parametrize(
    "score", [None, True, False, "0.9", 1.3, -0.1, math.nan, math.inf, [0.9], {"v": 1}],
)
def test_a_missing_or_malformed_confidence_drops_the_detection_never_defaults(score: object) -> None:
    detection = {"name": "face", "score": score} if score is not None else {"name": "face"}
    assert translate(payload(detection), word_list=WORDS) == Translation((), dropped=1)


@pytest.mark.parametrize(
    "bad",
    [
        None, 5, "text", [], {}, {"detections": []}, payload(partner=""), payload(model=""), payload(at=-1.0),
        payload(at=math.nan), payload(at="3"), payload(partner="x" * 65), payload(model="y" * 65),
        {**payload(), "partner": 5}, {**payload(), "detections": "face"}, {**payload(), "detections": None},
    ],
)
def test_a_payload_without_provenance_or_detections_publishes_nothing(bad: object) -> None:
    assert translate(bad, word_list=WORDS).observations == ()


def test_non_object_detections_are_dropped_and_counted() -> None:
    result = translate({**payload(), "detections": [5, "face", None, {"name": "face", "score": 0.5}]}, word_list=WORDS)
    assert len(result.observations) == 1 and result.dropped == 3


def test_a_detection_count_is_bounded() -> None:
    many = [{"name": "face", "score": 0.5}] * 70
    result = translate(payload(*many), word_list=WORDS)
    assert len(result.observations) == 64 and result.dropped == 6


@pytest.mark.parametrize(
    ("build", "reason"),
    [
        (lambda: Provenance("", "m", 0.0), "a provenance names the partner, the model version and the frame time"),
        (lambda: Provenance("p", "", 0.0), "a provenance names the partner, the model version and the frame time"),
        (lambda: Provenance("p", "m", -1.0), "a provenance names the partner, the model version and the frame time"),
        (lambda: Provenance("p", "m", math.inf), "a provenance names the partner, the model version and the frame time"),
        (lambda: Observation("face_present", 0.5, PROVENANCE), "an observation has a kind of the taxonomy"),  # a string kind
        (lambda: Observation(ObservationKind.FACE_PRESENT, 1.5, PROVENANCE), "an observation has a confidence in [0, 1]"),
        (lambda: Observation(ObservationKind.FACE_PRESENT, True, PROVENANCE), "an observation has a confidence in [0, 1]"),
        (lambda: Observation(ObservationKind.FACE_PRESENT, 0.5, None), "an observation has a provenance"),
        (lambda: Observation(ObservationKind.OBJECT_SHOWN, 0.5, PROVENANCE), "an object observation names a word, and no other does"),
        (lambda: Observation(ObservationKind.FACE_PRESENT, 0.5, PROVENANCE, "ball"), "an object observation names a word, and no other does"),
        (lambda: Observation(ObservationKind.OBJECT_SHOWN, 0.5, PROVENANCE, "no good!"), "an object observation names a word, and no other does"),
    ],
)
def test_an_invalid_observation_cannot_be_built(build, reason: str) -> None:
    with pytest.raises(ValueError, match=exactly(reason)):
        build()


HUGE = 10**400


@pytest.mark.parametrize("value", [HUGE, -HUGE, 2**1024])
def test_a_number_too_large_to_be_a_number_is_dropped_never_an_overflow(value: int) -> None:
    """S1.2: `translate` is total. A JSON integer of hundreds of digits is not a confidence or a time, and is no reason to fail."""
    assert translate(payload({"name": "face", "score": value}), word_list=WORDS) == Translation((), dropped=1)
    assert translate(payload({"name": "face", "score": 0.5}, at=value), word_list=WORDS) == Translation((), dropped=1)
    assert translate({**payload({"name": "face", "score": 0.5}), "partner": "p", "frame_time": value}, word_list=WORDS).observations == ()
    for build in (lambda: Provenance("p", "m", value), lambda: Observation(ObservationKind.FACE_PRESENT, value, PROVENANCE)):
        with pytest.raises(ValueError):
            build()


def test_finite_float_is_the_one_meaning_of_a_number() -> None:
    for value, expected in ((1, 1.0), (0, 0.0), (-3, -3.0), (0.5, 0.5), (-0.0, -0.0), (10**300, 1e300), (True, None), (False, None),
                            (None, None), ("1", None), ([1], None), (math.nan, None), (math.inf, None), (-math.inf, None),
                            (HUGE, None), (-HUGE, None), (2**1024, None)):
        result = finite_float(value)
        assert result == expected and (result is None) == (expected is None) and (result is None or isinstance(result, float)), value


def test_a_name_of_exactly_sixty_four_characters_is_a_name_and_one_more_is_not() -> None:
    assert len(translate(payload({"name": "face", "score": 0.5}, partner="p" * 64, model="m" * 64), word_list=WORDS).observations) == 1
    assert translate(payload({"name": "face", "score": 0.5}, partner="p" * 65), word_list=WORDS).observations == ()
    assert translate(payload({"name": "face", "score": 0.5}, model="m" * 65), word_list=WORDS).observations == ()
    assert Provenance("p" * 64, "m" * 64, 0.0).partner == "p" * 64
    with pytest.raises(ValueError):
        Provenance("p" * 65, "m", 0.0)


def test_the_partner_vocabulary_is_closed_and_never_interprets() -> None:
    assert set(PARTNER_NAMES.values()) == set(ObservationKind)
    banned = {"confused", "bored", "sad", "happy", "attentive", "frustrated", "clever", "emotion", "engaged", "anxious"}
    assert not banned & set(PARTNER_NAMES)


# --- property: the translator is total and publishes only valid observations ----------------------------------------------

names = st.sampled_from([*sorted(PARTNER_NAMES), "confused", "bored", "emotion", "trait", "", "FACE", "face "])
scores = st.one_of(st.floats(allow_nan=True, allow_infinity=True), st.integers(-3, 3), st.integers(-10**450, 10**450), st.booleans(),
                   st.none(), st.text(max_size=3))
detections = st.one_of(
    st.fixed_dictionaries({"name": names}, optional={"score": scores, "object": st.sampled_from(["ball", "cat", "", 5, None])}),
    st.one_of(st.none(), st.integers(), st.text(max_size=4), st.lists(st.integers(), max_size=2)),
)
payloads = st.one_of(
    st.builds(lambda ds, p, m, t: {"partner": p, "model_version": m, "frame_time": t, "detections": ds},
              st.lists(detections, max_size=8), st.sampled_from(["nuance", "", 5]), st.sampled_from(["m-1", "", None]),
              st.one_of(st.floats(allow_nan=True, allow_infinity=True), st.integers(-2, 9), st.integers(-10**450, 10**450),
                        st.text(max_size=2))),
    st.recursive(st.none() | st.booleans() | st.integers() | st.text(max_size=5),
                 lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=5), c, max_size=3), max_leaves=6),
)


@given(payloads)
def test_property_translate_is_total_and_every_observation_is_valid(value: object) -> None:
    result = translate(json.loads(json.dumps(value, allow_nan=True)), word_list=WORDS)
    for observation in result.observations:
        assert isinstance(observation.kind, ObservationKind)
        assert 0.0 <= observation.confidence <= 1.0 and not isinstance(observation.confidence, bool)
        assert observation.provenance.partner and observation.provenance.model_version
        assert (observation.label in WORDS) == (observation.kind is ObservationKind.OBJECT_SHOWN)
    assert result.dropped >= 0
