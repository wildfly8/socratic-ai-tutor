"""The typed JSON codec of the repositories: every event of every aggregate, and the snapshot's tables, round-trip to an equal value; the learner's words are
revealed only here; a decoder is total (specs/008-outcomes plan.md). Synthetic data only."""

from __future__ import annotations

import json
import typing
from datetime import UTC, date, datetime
from fractions import Fraction as F

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.outcomes.adapters import codec
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import decision as D
from socratic_ai_tutor.outcomes.domain import enrollment as E
from socratic_ai_tutor.outcomes.domain import offer as O
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain import survey as S
from socratic_ai_tutor.outcomes.domain.canonical import to_jsonable
from socratic_ai_tutor.outcomes.domain.claims import ItemSets
from socratic_ai_tutor.outcomes.domain.rows import SnapshotTables
from socratic_ai_tutor.shared.learnerdata import RedactedText
from socratic_ai_tutor.shared.lexicon import TermSpec
from tests.property.outcomes.strategies import (
    assessment_sessions,
    at,
    claim_pin,
    contents,
    enrollment_lists,
    inquiry_pin,
    snapshot_tables,
    synthetic_sets,
)
from tests.unit.outcomes.test_decision import issue


def round_trip(event: object) -> object:
    tag, data = codec.encode_event(event)
    assert json.loads(json.dumps(data)) == data  # it is plain JSON
    return codec.decode_event(tag, json.loads(json.dumps(data)))


def session_events(session: A.AssessmentSession) -> list[object]:
    events: list[object] = [A.Begun(session.session_id, session.learner_id, session.kind, session.items, at())]
    responses = iter(session.responses)
    for move in session.moves:
        events.append(move)
        if isinstance(move, A.Prompted):
            continue
    events += [A.ResponseRecorded(response, at()) for response in responses]
    events.append(A.Withdrawn("learner_stopped", at()))
    return events


@given(contents(lockable=False) | contents())
def test_a_protocols_events_round_trip_with_the_whole_content(content: P.ProtocolContent) -> None:
    for event in (P.ProtocolDrafted("pilot-synthetic", content), P.ProtocolEdited(content), P.ProtocolLocked(P.content_hash(content), "owner-msg-1", at()),
                  P.ProtocolAmended(date(2027, 1, 20), "a holiday moved a day", False), P.ProtocolClosed(at(30))):
        assert round_trip(event) == event


@given(assessment_sessions())
def test_an_assessments_events_round_trip_with_items_responses_and_the_learners_words(session: A.AssessmentSession) -> None:
    for event in session_events(session):
        assert round_trip(event) == event


@given(st.data())
def test_a_registers_events_round_trip(data: st.DataObject) -> None:
    arms = tuple("ABBABAAB")
    for e in data.draw(enrollment_lists(arms)):
        events = [E.Enrolled(e.seq, e.learner_id, e.participant_key, e.arm, e.stratum, e.consent_epoch, e.assent_at, "owner-msg-1", e.enrolled_at),
                  E.Withdrawn(e.learner_id, "learner_stopped", at(3)), E.DelayWindowOpened(e.learner_id, at(15)), E.EnrollmentCompleted(e.learner_id, at(30))]
        for event in [E.RegisterOpened("register-synthetic", "a" * 64), *events]:
            assert round_trip(event) == event


def test_a_decision_a_survey_and_an_offer_round_trip() -> None:
    issued = issue(D.AcceptanceDecisions())[0]
    assert round_trip(issued) == issued and isinstance(round_trip(issued).decision.numbers[0][1], D.Observation)
    assert round_trip(issued).decision.outcome.result is D.Result.GO and round_trip(issued).decision.seed == issued.decision.seed
    submitted = S.SurveySubmitted("end", (("satisfaction", 5), ("would_continue", True), ("open_feedback", "text")), at())
    assert round_trip(submitted) == submitted and round_trip(submitted).answers[1][1] is True  # a boolean stays a boolean
    for event in (O.OfferRecorded("learner-synthetic-1", "terms-1", at(), at(7), "owner-msg-5"), O.AcceptanceImported("billing-1", at(2)), O.DeclineImported(at()),
                  O.OfferExpired(at(9))):
        assert round_trip(event) == event


def test_every_event_type_of_every_aggregate_is_covered_by_the_codec() -> None:
    assert set(codec.EVENT_TYPES) == {
        "protocol.ProtocolDrafted", "protocol.ProtocolEdited", "protocol.ProtocolLocked", "protocol.ProtocolAmended", "protocol.ProtocolClosed",
        "enrollment.RegisterOpened", "enrollment.Enrolled", "enrollment.Withdrawn", "enrollment.DelayWindowOpened", "enrollment.EnrollmentCompleted",
        "assessment.Begun", "assessment.Prompted", "assessment.Repeated", "assessment.ResponseRecorded", "assessment.Acknowledged", "assessment.Ended",
        "assessment.Withdrawn", "decision.DecisionIssued", "offer.OfferRecorded", "offer.AcceptanceImported", "offer.DeclineImported", "offer.OfferExpired",
        "survey.SurveySubmitted"}
    with pytest.raises(codec.DecodeError):
        codec.encode_event(object())


@given(snapshot_tables())
def test_a_snapshots_tables_round_trip_and_keep_their_name(tables: SnapshotTables) -> None:
    data = json.loads(json.dumps(codec.encode(tables)))
    assert codec.decode(SnapshotTables, data) == tables
    from socratic_ai_tutor.outcomes.domain.snapshot import Snapshot

    built = Snapshot.build("a" * 64, at(), tables)
    again = Snapshot(built.protocol_hash, built.taken_at, codec.decode(SnapshotTables, json.loads(json.dumps(codec.encode(built.tables)))), built.hash)
    assert again == built and again.verify()  # decoded from storage, it is still what its name says


def test_the_learners_words_are_revealed_only_by_the_codec_and_the_domain_still_refuses_them() -> None:
    response = A.Response(1, A.Outcome.ANSWERED, transcript=RedactedText("synthetic words"), grade=A.Grade.DOUBTFUL)
    event = A.ResponseRecorded(response, at())
    tag, data = codec.encode_event(event)
    assert data["response"]["transcript"] == "synthetic words" and tag == "assessment.ResponseRecorded"
    decoded = codec.decode_event(tag, data)
    assert isinstance(decoded.response.transcript, RedactedText) and decoded.response.transcript.reveal() == "synthetic words" and decoded == event
    assert "synthetic words" not in repr(decoded)
    with pytest.raises(TypeError, match="^RedactedText has no canonical form$"):
        to_jsonable(response.transcript)


@pytest.mark.parametrize("annotation, data", [
    (int, True), (int, "1"), (int, 1.5), (str, 5), (bool, 1), (bool, "yes"), (F, 7), (F, "seven"), (datetime, 5), (datetime, "yesterday"), (date, "2027-13-45"),
    (date, 5), (RedactedText, 5), (tuple[int, ...], "12"), (tuple[int, str], [1]), (tuple[int, str], [1, "a", 2]), (frozenset[int], {"1": 1}),
    (A.Outcome, "shrugged"), (A.Item, "text"), (A.Item, {"claim": {}}), (type(None), 1), (int | None, "x"), (P.Endpoint, {"endpoint_id": "x"}),
    (typing.Literal["a"], "a"), (bytes, "a"),  # a type that the codec has no reading of is refused, however well the data looks
])
def test_a_decoder_is_total_and_its_error_never_quotes_the_data(annotation, data) -> None:
    with pytest.raises(codec.DecodeError, match="^the stored value is not of the type it is read as$"):
        codec.decode(annotation, data)


def test_unknown_event_types_and_what_does_not_fit_the_event_are_typed_errors() -> None:
    with pytest.raises(codec.DecodeError):
        codec.decode_event("protocol.NoSuchEvent", {})
    with pytest.raises(codec.DecodeError):
        codec.decode_event("protocol.ProtocolClosed", {"at": "not a time"})
    with pytest.raises(codec.DecodeError):
        codec.decode_event("protocol.ProtocolClosed", {})
    assert codec.decode_event("protocol.ProtocolClosed", {"at": at().isoformat()}) == P.ProtocolClosed(at())


def test_plain_values_decode_to_themselves_and_optional_values_to_none() -> None:
    assert codec.decode(int | None, None) is None and codec.decode(int | None, 3) == 3 and codec.decode(F | None, "3/4") == F(3, 4)
    assert codec.decode(type(None), None) is None and codec.decode(typing.Any, {"a": 1}) == {"a": 1} and codec.decode(object, [1]) == [1]
    assert codec.decode(tuple[tuple[str, object], ...], [["a", 1], ["b", True], ["c", "x"]]) == (("a", 1), ("b", True), ("c", "x"))
    assert codec.decode(datetime, "2027-01-11T01:00:00+00:00") == datetime(2027, 1, 11, 1, 0, tzinfo=UTC)
    assert codec.decode(frozenset[str], ["b", "a"]) == frozenset({"a", "b"}) and codec.decode(A.Outcome, "refused") is A.Outcome.REFUSED
    assert codec.encode(F(7, 10)) == "7/10" and codec.encode((1, (2, 3))) == [1, [2, 3]]


def test_the_item_sets_are_stored_with_the_pins_the_protocol_froze_and_read_back_as_the_same_pins() -> None:
    sets = synthetic_sets(3)
    stored = codec.encode(sets)
    assert stored["a"][0]["ref"] == {"inquiry": {"inquiry_id": "inq-a1", "version": 1, "content_hash": inquiry_pin("inq-a1").content_hash}, "claim_id": "c1"}
    assert stored["a"][0]["concealed"] == [{"forms": ["validity"], "allow_patterns": []}] and stored["c"][0]["inquiry_id"] == "inq-c1"
    decoded = codec.decode(ItemSets, json.loads(json.dumps(stored)))
    assert decoded == sets and decoded.a[0].ref == claim_pin("inq-a1", "c1") and decoded.a[0].concealed == (TermSpec(("validity",)),)
