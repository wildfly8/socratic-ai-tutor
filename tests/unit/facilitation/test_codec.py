"""The class events' published language (specs/011-facilitation contracts/class-events.md): the codec, the upcasters, the topics and the
shape of `Attribution` that `006-voice` publishes (FAC-I6)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

import arkacademy.facilitation.contracts as contracts
from arkacademy.facilitation.contracts import (
    MALFORMED,
    TOPIC_ALERT,
    TOPIC_ESCALATION,
    TOPIC_PARTICIPATION,
    TOPIC_PRACTICE,
    TOPIC_SESSION,
    UNKNOWN_TYPE,
    Known,
    Unattributed,
    Undecodable,
    decode_attribution,
    decode_event,
    decode_plan,
    encode_attribution,
    encode_event,
    encode_plan,
    topics_of,
    upcast,
)
from arkacademy.facilitation.domain import EVENT_TYPES, MoveKind, TeacherActionKind
from arkacademy.facilitation.domain.events import ClassEnded, ClosingEntered, FloorFreed
from arkacademy.facilitation.domain.values import AttributionSource, EndReason, UnattributedReason
from arkacademy.shared.lexicon import LeakSpec
from tests.property.facilitation.factories import Class, at, make_plan, running


def a_class_with_every_kind_of_event() -> Class:
    c = running(3)
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.advance(1)
    c.say()
    c.ok_speech("main", "u1", "c1")
    c.credit("main", "c1", "u1")
    c.ok_speech("main", "u2", None, text=None)
    c.ok_speech("main", "tt", None, kind=__import__("arkacademy.facilitation.domain.values", fromlist=["SpeakerKind"]).SpeakerKind.TEACHER, text=None)
    c.advance(4)
    c.tick("main")
    c.say()
    c.advance(9)
    c.tick("main")
    c.hold("main", "c2", "u-flag")
    c.say()
    c.teacher(TeacherActionKind.RESUME)
    c.teacher(TeacherActionKind.CUE, room="main", cue="slow")
    for _ in range(30):
        c.advance(5)
        c.tick()
        if c.s.rooms["main"].mode.value != "Live":
            break
        if c.choices() and c.choices()[0].kind.value in ("ReAnchor", "HandBack"):
            c.say()
    c.teacher(TeacherActionKind.RESUME)
    c.teacher(TeacherActionKind.TAKE_OVER, room="main")
    c.teacher(TeacherActionKind.RELEASE, room="main")
    c.resume_class()
    c.teacher(TeacherActionKind.SKIP)
    c.advance(2700 - 100 - c.t)
    c.ack()
    c.say()
    c.say()
    return c


def test_every_event_of_a_class_survives_the_round_trip_through_a_row() -> None:
    c = a_class_with_every_kind_of_event()
    seen = {type(e) for e in c.log}
    assert len(seen) >= 20
    for event in c.log:
        row = encode_event(event)
        json.dumps(row.payload)  # a JSON-safe payload
        assert row.type_ref == event.type_ref and row.cmd_id == event.cmd_id and row.at == event.at
        assert decode_event(row.type_ref, row.cmd_id, row.at, json.loads(json.dumps(row.payload))) == event


def test_every_event_type_the_aggregate_has_is_in_the_codec_and_the_events_are_versioned_one() -> None:
    for cls in EVENT_TYPES:
        assert cls.type_ref.endswith("@v1")
    assert contracts.CURRENT_VERSION == 1


def test_the_plan_round_trips_with_its_leak_specs_languages_and_parameters() -> None:
    plan = make_plan(conceals=(LeakSpec("banana", ("bananas",), ("kind of",), ("바나나",)),))
    raw = json.loads(json.dumps(encode_plan(plan)))
    assert decode_plan(raw) == plan
    assert raw["params"]["tau"] == 0.8 and raw["realizable"] == ["Invite", "PraiseGroup", "PromptRoom"]


def test_a_known_and_an_unattributed_utterance_have_the_wire_shape_of_the_room_protocol() -> None:
    """`006-voice` contracts/room-protocol.md: `attribution {known: {participant, source, confidence} | unattributed: {reason}}`."""
    assert encode_attribution(Known("c1", AttributionSource.DIARIZATION, 0.9)) == {
        "known": {"participant": "c1", "source": "Diarization", "confidence": 0.9}}
    assert encode_attribution(Unattributed(UnattributedReason.MIXED_TRACK_UNBOUND)) == {"unattributed": {"reason": "MixedTrackUnbound"}}
    assert decode_attribution({"known": {"participant": "c1", "source": "Track", "confidence": 1}}) == Known("c1", AttributionSource.TRACK, 1)
    assert {r.value for r in UnattributedReason} == {"LowConfidence", "Overlap", "UnknownSpeaker", "MixedTrackUnbound"}
    assert {s.value for s in AttributionSource} == {"Track", "Diarization"}
    for both in ({"known": {}, "unattributed": {}}, {}):
        with pytest.raises(ValueError, match="^an attribution is known or unattributed$"):
            decode_attribution(both)


def test_the_attribution_has_the_shape_005_and_006_publish() -> None:
    import dataclasses

    from arkacademy.safety import contracts as safety
    from arkacademy.voice.application.room_protocol import attribution_from_wire, attribution_to_wire

    assert [f.name for f in dataclasses.fields(Known)] == [f.name for f in dataclasses.fields(safety.Known)]
    assert [f.name for f in dataclasses.fields(Unattributed)] == [f.name for f in dataclasses.fields(safety.Unattributed)]
    from arkacademy.safety.domain import room as safety_room

    assert {s.value for s in AttributionSource} == set(safety_room.SOURCES)
    assert {r.value for r in UnattributedReason} == set(safety_room.REASONS)
    theirs = safety.Known("c1", "Track", 0.9)
    ours = Known(theirs.participant, AttributionSource(theirs.source), theirs.confidence)
    assert encode_attribution(ours) == {"known": {"participant": "c1", "source": "Track", "confidence": 0.9}}
    for mine in (ours, Unattributed(UnattributedReason.OVERLAP), Known("c2", AttributionSource.DIARIZATION, 1.0)):
        wire = encode_attribution(mine)
        voice = attribution_from_wire(wire)  # 006 reads what this context writes
        assert attribution_to_wire(voice) == wire and decode_attribution(attribution_to_wire(voice)) == mine


def test_decoding_is_total_and_never_quotes_the_row() -> None:
    good = encode_event(ClosingEntered("c", at(1)))
    assert decode_event(good.type_ref, "c", at(1), {}) == ClosingEntered("c", at(1))
    assert decode_event(None, "c", at(1), {}) == Undecodable(UNKNOWN_TYPE)
    assert decode_event("Nope@v1", "c", at(1), {}) == Undecodable(UNKNOWN_TYPE)
    assert decode_event("ClosingEntered", "c", at(1), {}) == Undecodable(UNKNOWN_TYPE)
    assert decode_event("ClosingEntered@v2", "c", at(1), {}) == Undecodable(UNKNOWN_TYPE)
    assert decode_event("ClosingEntered@v0", "c", at(1), {}) == Undecodable(UNKNOWN_TYPE)
    assert decode_event("ClosingEntered@vx", "c", at(1), {}) == Undecodable(UNKNOWN_TYPE)
    assert decode_event("ClassEnded@v1", "c", at(1), []) == Undecodable(MALFORMED)
    for payload in ({}, {"reason": "NoSuchReason"}, {"reason": None}):
        assert decode_event("ClassEnded@v1", "c", at(1), payload) == Undecodable(MALFORMED)
    assert decode_event("ClassEnded@v1", "bad id with spaces", at(1), {"reason": "Completed"}) == Undecodable(MALFORMED)
    assert decode_event("ClassEnded@v1", "c", datetime(2027, 1, 1), {"reason": "Completed"}) == Undecodable(MALFORMED)
    secret = {"reason": "SECRET-CHILD-WORDS"}
    assert "SECRET" not in repr(decode_event("ClassEnded@v1", "c", at(1), secret))
    credit = encode_event(ClassEnded("c", at(1), EndReason.COMPLETED))
    assert credit.payload == {"reason": "Completed"}


def test_a_credit_rests_on_a_known_attribution_in_the_row_too() -> None:
    c = running(2)
    c.say()
    c.teacher(TeacherActionKind.SKIP)
    c.say()
    c.say()
    c.ok_speech("main", "u1", "c1")
    c.credit("main", "c1", "u1")
    credited = next(e for e in c.log if type(e).__name__ == "ChildCredited")
    row = encode_event(credited)
    payload = {**row.payload, "attribution": {"unattributed": {"reason": "Overlap"}}}
    assert decode_event(row.type_ref, row.cmd_id, row.at, payload) == Undecodable(MALFORMED)


def test_the_events_of_an_unattributed_utterance_carry_no_text_in_any_payload() -> None:
    c = running(2)
    c.say()
    c.ok_speech("main", "ux", None, text="private words")
    c.ok_speech("main", "ut", "c1", conf=0.5, text="private words")
    for e in c.log:
        assert "private words" not in json.dumps(encode_event(e).payload)
    known = c.ok_speech("main", "uk", "c1", text="private words")
    assert "private words" in json.dumps(encode_event(known[-1]).payload)  # the redacted text of a Known child is kept


def test_upcasters_lift_one_version_at_a_time_and_a_missing_one_is_malformed(monkeypatch: pytest.MonkeyPatch) -> None:
    from arkacademy.facilitation.contracts import events as ev

    assert upcast("ClassEnded", 1, {"reason": "Completed"}) == {"reason": "Completed"}
    monkeypatch.setattr(ev, "CURRENT_VERSION", 3)
    monkeypatch.setitem(ev.UPCASTERS, ("ClassEnded", 1), lambda p: {**p, "note": "v2"})
    monkeypatch.setitem(ev.UPCASTERS, ("ClassEnded", 2), lambda p: {**p, "note2": "v3"})
    assert upcast("ClassEnded", 1, {"reason": "Completed"}) == {"reason": "Completed", "note": "v2", "note2": "v3"}
    assert decode_event("ClassEnded@v1", "c", at(1), {"reason": "TimeBudget"}) == ClassEnded("c", at(1), EndReason.TIME_BUDGET)
    assert decode_event("ClassEnded@v3", "c", at(1), {"reason": "TimeBudget"}) == ClassEnded("c", at(1), EndReason.TIME_BUDGET)
    monkeypatch.delitem(ev.UPCASTERS, ("ClassEnded", 2))
    assert decode_event("ClassEnded@v2", "c", at(1), {"reason": "Completed"}) == Undecodable(MALFORMED)


def test_the_topics_of_each_event_follow_the_class_events_contract() -> None:
    c = a_class_with_every_kind_of_event()
    by_type = {}
    for e in c.log:
        by_type.setdefault(type(e).__name__, set()).add(topics_of(e))
    assert all(TOPIC_SESSION in t for ts in by_type.values() for t in ts)
    assert by_type["ChildCredited"] == {(TOPIC_SESSION, TOPIC_PRACTICE)}
    assert by_type["ChildAdmitted"] == {(TOPIC_SESSION, TOPIC_PARTICIPATION)}
    assert by_type["ClassEnded"] == {(TOPIC_SESSION, TOPIC_PARTICIPATION)}
    assert by_type["SafetyHoldRaised"] == {(TOPIC_SESSION, TOPIC_ALERT, TOPIC_ESCALATION)}
    d = running(2)
    handed = d.commit_kind(MoveKind.HAND_BACK)
    assert topics_of(handed[1]) == (TOPIC_SESSION, TOPIC_ALERT)  # type: ignore[index]
    assert by_type["MoveCommitted"] == {(TOPIC_SESSION,)} and by_type["TurnEnded"] == {(TOPIC_SESSION,)}
    assert topics_of(FloorFreed("c", at(1), "main")) == (TOPIC_SESSION,)
    from arkacademy.facilitation.domain.events import BreakoutClosed
    from arkacademy.facilitation.domain.values import BreakoutCloseReason

    assert topics_of(BreakoutClosed("c", at(1), "b1", BreakoutCloseReason.ACK_LOST)) == (TOPIC_SESSION, TOPIC_ALERT)
    assert topics_of(BreakoutClosed("c", at(1), "b1", BreakoutCloseReason.TEACHER)) == (TOPIC_SESSION,)
    assert datetime(2027, 1, 18, tzinfo=UTC) == at(0)
