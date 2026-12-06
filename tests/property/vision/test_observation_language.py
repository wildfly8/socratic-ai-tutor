"""VIS-I1: observations are observable behaviours with a confidence, never interpretations of the learner's mind.

pt-step covers two things: `Publish` on every state that satisfies J (only valid observations are added, and exactly the valid
part of an offer), and the anti-corruption layer's `translate` against a reference written from the spec, so that what the
partner returned, and nothing it did not return (a confidence least of all), is what is published.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from socratic_ai_tutor.vision.domain.observation import Observation, ObservationKind, Provenance, translate
from socratic_ai_tutor.vision.domain.session import Refused, VisionSession
from tests.property.vision.oracles import TAXONOMY, is_valid_observation, j_i1, reference_translation
from tests.property.vision.strategies import (
    COMMANDS,
    LABELS,
    apply,
    commands,
    invalid_candidates,
    j_i1_states,
    valid_observations,
)
from tests.unit.vision.test_observation import detections, payload, payloads


def as_tuples(observations) -> list[tuple]:
    return [
        (o.kind.value, o.confidence, o.label, o.provenance.partner, o.provenance.model_version, o.provenance.frame_time)
        for o in observations
    ]


@pytest.mark.invariant("VIS-I1", "pt-init")
def test_nothing_is_published_at_the_start() -> None:
    assert j_i1(VisionSession(conn_epoch=0, labels=LABELS)) and VisionSession(conn_epoch=0, labels=LABELS).published == ()


@pytest.mark.invariant("VIS-I1", "pt-step")
@pytest.mark.parametrize("name", sorted(COMMANDS))
def test_every_input_keeps_everything_published_valid(name: str) -> None:
    @given(j_i1_states(), COMMANDS[name])
    def step(state: VisionSession, command: tuple) -> None:
        assert j_i1(state)
        new, effects = apply(state, command)
        assert j_i1(new)
        if command[0] == "publish":
            offered = command[1]
            valid = [o for o in offered if is_valid_observation(o, LABELS)]
            assert new.published == (*state.published, *valid), "publication is exactly the valid part of the offer"
            assert sum(isinstance(e, Refused) for e in effects) == len(offered) - len(valid)
        else:
            assert new.published == state.published, "only `publish` publishes"

    step()


@pytest.mark.invariant("VIS-I1", "pt-step")
@given(j_i1_states(), payloads)
def test_whatever_a_partner_returns_what_is_published_is_what_the_reference_says_and_nothing_else(state: VisionSession, value: object) -> None:
    result = translate(value, labels=LABELS)
    expected, expected_dropped = reference_translation(value, LABELS)
    assert as_tuples(result.observations) == expected, "an observation the partner did not give, or a given one lost"
    assert result.dropped == expected_dropped
    assert all(o.kind.value in TAXONOMY for o in result.observations)
    new, effects = state.publish(list(result.observations))
    assert j_i1(new) and effects == ()
    assert new.published == (*state.published, *result.observations)


@pytest.mark.invariant("VIS-I1", "pt-step")
@given(j_i1_states(), st.lists(detections, max_size=6))
def test_whatever_detections_a_partner_returns_only_the_taxonomy_is_published(state: VisionSession, partner_detections: list) -> None:
    value = (
        payload(*partner_detections)
        if all(isinstance(d, dict) for d in partner_detections)
        else {"partner": "nuance", "model_version": "m", "frame_time": 1.0, "detections": partner_detections}
    )
    translation = translate(value, labels=LABELS)
    new, _ = state.publish(list(translation.observations))
    assert j_i1(new) and len(new.published) == len(state.published) + len(translation.observations)
    expected, expected_dropped = reference_translation(value, LABELS)
    assert as_tuples(translation.observations) == expected and translation.dropped == expected_dropped
    assert len(translation.observations) + translation.dropped == len(partner_detections)


@pytest.mark.invariant("VIS-I1", "pt-step")
@given(payloads, st.lists(st.one_of(valid_observations, invalid_candidates), max_size=6))
def test_with_the_empty_list_no_object_is_ever_published_whatever_the_partner_returns_or_is_offered(value: object, offered: list) -> None:
    """VIS-Q5 is open, so the list a session is given is empty: no payload and no offer, however valid its object looks, puts an
    object in `published`, and the other behaviours go through as they do with a list (the oracle's translation, without objects)."""
    session = VisionSession(conn_epoch=0)  # the default list is the empty one
    result = translate(value)
    expected, _ = reference_translation(value, frozenset())
    assert as_tuples(result.observations) == expected
    assert all(o.kind is not ObservationKind.OBJECT_SHOWN and o.label is None for o in result.observations)
    session, effects = session.publish(list(result.observations))
    assert effects == () and len(session.published) == len(result.observations)
    session, _ = session.publish(offered)
    assert j_i1(session) and all(o.kind is not ObservationKind.OBJECT_SHOWN for o in session.published)


class ObservationLanguageTrace(RuleBasedStateMachine):
    """Random sequences of everything the session can be told, with partner payloads going through the translator. The
    ghost counts what a valid observation is, from the oracle and not from the session."""

    def __init__(self) -> None:
        super().__init__()
        self.session = VisionSession(conn_epoch=0, labels=LABELS)
        self.valid_published = 0

    @rule(offered=st.lists(st.one_of(valid_observations, invalid_candidates), max_size=4))
    def an_offer_is_published(self, offered: list) -> None:
        self.valid_published += sum(is_valid_observation(o, LABELS) for o in offered)
        self.session, _ = self.session.publish(offered)

    @rule(name=st.sampled_from(["confused", "bored", "sad", "face", "gaze_off_screen", "object", "speaking", "emotion"]),
          score=st.floats(0, 1.5))
    def a_payload_goes_through_the_translator(self, name: str, score: float) -> None:
        value = payload({"name": name, "score": score, "object": "ball"})
        result = translate(value, labels=LABELS)
        expected, _ = reference_translation(value, LABELS)
        assert as_tuples(result.observations) == expected
        self.valid_published += len(result.observations)
        self.session, _ = self.session.publish(list(result.observations))

    @rule(command=commands.filter(lambda c: c[0] != "publish"))
    def any_other_input(self, command: tuple) -> None:
        """Capture, process, expire, batches, events and the tap never add an observation."""
        before = self.session.published
        self.session, _ = apply(self.session, command)
        assert self.session.published == before

    @invariant()
    def only_valid_observations_exist(self) -> None:
        assert j_i1(self.session) and len(self.session.published) == self.valid_published
        assert all(o.kind in set(ObservationKind) and o.kind.value in TAXONOMY for o in self.session.published)


TestObservationLanguageTrace = ObservationLanguageTrace.TestCase
TestObservationLanguageTrace.pytestmark = [pytest.mark.invariant("VIS-I1", "pt-trace")]


@pytest.mark.invariant("VIS-I1", "unit")
def test_confused_is_dropped_and_counted_and_gaze_is_published_with_its_provenance() -> None:
    result = translate(payload({"name": "confused", "score": 0.81}, {"name": "gaze_off_screen", "score": 0.7}), labels=LABELS)
    assert result.dropped == 1 and result.observations == (
        Observation(ObservationKind.GAZE_OFF_SCREEN, 0.7, Provenance("nuance", "m-1", 3.0)),
    )
    with pytest.raises(ValueError):
        Observation(ObservationKind.FACE_PRESENT, 1.3, Provenance("nuance", "m-1", 3.0))


@pytest.mark.invariant("VIS-I1", "unit")
def test_the_session_refuses_a_corrupted_observation_even_if_it_skipped_its_own_validation() -> None:
    corrupted = object.__new__(Observation)
    for name, value in (("kind", "confused"), ("confidence", 0.8), ("provenance", Provenance("nuance", "m", 1.0)), ("label", None)):
        object.__setattr__(corrupted, name, value)
    session, effects = VisionSession(conn_epoch=0, labels=LABELS).publish([corrupted])
    assert session.published == () and effects == (Refused("publish", "not an observation of the taxonomy"),)
    assert VisionSession(conn_epoch=0, labels=LABELS).publish("face")[1] == (Refused("publish", "not a list of observations"),)


@pytest.mark.invariant("VIS-I1", "unit")
def test_no_published_value_names_a_mind_whatever_the_partner_called_it() -> None:
    for name in ("confused", "bored", "sad", "happy", "attentive", "frustrated", "clever", "engaged", "anxious", "emotion"):
        result = translate(payload({"name": name, "score": 0.99}), labels=LABELS)
        assert result.observations == () and result.dropped == 1
    assert {k.value for k in ObservationKind} == TAXONOMY
