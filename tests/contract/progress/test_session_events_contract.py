"""Contract tests of intake against rows of `001-tutoring`'s published language, version 2 (specs/001-tutoring
contracts/session-events.md; specs/002-learner-progress data-model §4): each fixture is an outbox row for a topic this context
consumes and what intake must make of it, in each of three learner zones. The rows are written by hand from the contract
document, one per shape, and are replaced by rows recorded from the tutoring service when it emits them (tasks.md T045).
Synthetic data only."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from socratic_ai_tutor.progress.application.intake import Delivery, Dropped, Ignored, decode_evidence, decode_session
from socratic_ai_tutor.progress.domain.evidence import Evidence, SessionFact

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "progress" / "session_events"
FIXTURES = sorted(FIXTURE_DIR.glob("*.json"))

# the fields of each event's payload as the contract publishes them (an additive field is allowed by the contract, and a fixture
# that uses one is a change to this table)
PUBLISHED_FIELDS = {
    "QuestionResolved@v2": {"qid", "claim", "concepts", "step", "review", "outcome", "evidence", "grade", "ladder", "follow", "frus"},
    "SessionClosed@v2": {"status", "reason", "active_s"},
    "SessionPaused@v2": {"reason"},
    "SessionResumed@v2": {"epoch", "gap_s", "discard", "connection_id"},
    "SessionStarted@v2": {"session_id", "learner_id", "audience", "jurisdiction", "sources", "plan", "held_out_refs",
                          "consent_epoch_at_start", "epoch"},
}
TOPIC_OF = {"QuestionResolved": "tutoring.evidence", "SessionClosed": "tutoring.lifecycle", "SessionPaused": "tutoring.lifecycle",
            "SessionResumed": "tutoring.lifecycle", "SessionStarted": "tutoring.lifecycle"}
ENVELOPE = {"topic", "event_id", "learner_id", "session_id", "schema", "at", "payload"}


def load(path: Path) -> tuple[Delivery, dict]:
    document = json.loads(path.read_text(encoding="utf-8"))
    row = document["row"]
    assert set(row) == ENVELOPE, "a row has the envelope, the learner id, the topic and the payload"
    return Delivery(row["topic"], row["event_id"], row["learner_id"], row["session_id"], row["schema"],
                    datetime.fromisoformat(row["at"]), row["payload"]), document["expect"]


def documents() -> dict[str, dict]:
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in FIXTURES}


def test_the_fixtures_cover_every_shape_of_the_published_language() -> None:
    expectations = {name: document["expect"] for name, document in documents().items()}
    rows = {name: document["row"] for name, document in documents().items()}
    assert len(FIXTURES) >= 27
    outcomes = {record["outcome"] for expect in expectations.values() for record in expect.get("evidence", [])}
    assert outcomes == {"independent", "unverified", "supported", "explained"}
    assert {expect["dropped"] for expect in expectations.values() if "dropped" in expect} == {
        "unknown_schema", "malformed", "no_evidence", "no_concepts", "missing_active_time"}
    assert {row["schema"] for name, row in rows.items() if "ignored" in expectations[name]} == {
        "SessionStarted@v2", "SessionPaused@v2", "SessionResumed@v2"}
    assert {row["schema"] for row in rows.values()} >= {"QuestionResolved@v2", "QuestionResolved@v1", "QuestionResolved@v3",
                                                        "SessionClosed@v2", "SessionClosed@v1"}
    assert any(len(expect["evidence"]) >= 2 for expect in expectations.values() if "evidence" in expect), "a claim of two concepts"
    assert any(len(set(expect["local_day"].values())) > 1 for expect in expectations.values() if "local_day" in expect), \
        "a row whose local day depends on the zone"
    assert any(expect.get("session", {}).get("completed") is False for expect in expectations.values())


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_the_intake_makes_the_expected_records_of_each_published_row(path: Path) -> None:
    delivery, expect = load(path)
    for zone_name, day in expect.get("local_day", {"UTC": None}).items():
        zone = ZoneInfo(zone_name) if zone_name != "UTC" else UTC
        decoded = decode_evidence(delivery, zone) if delivery.topic == "tutoring.evidence" else decode_session(delivery, zone)
        if "evidence" in expect:
            assert isinstance(decoded, tuple), (zone_name, decoded)
            assert [(e.concept_id, e.outcome.value) for e in decoded] == [(r["concept_id"], r["outcome"]) for r in expect["evidence"]]
            claim = expect["claim"]
            for record in decoded:
                assert isinstance(record, Evidence)
                assert (record.inquiry_id, record.inquiry_version, record.claim_id) == (
                    claim["inquiry_id"], claim["version"], claim["claim_id"])
                assert (record.event_id, record.session_id, record.occurred_at) == (delivery.event_id, delivery.session_id, delivery.at)
                assert record.local_day == date.fromisoformat(day), zone_name
        elif "session" in expect:
            want = expect["session"]
            assert isinstance(decoded, SessionFact), (zone_name, decoded)
            assert (decoded.completed, decoded.active_seconds) == (want["completed"], want["active_seconds"])
            assert (decoded.event_id, decoded.session_id, decoded.closed_at) == (delivery.event_id, delivery.session_id, delivery.at)
            assert decoded.local_day == date.fromisoformat(day), zone_name
        elif "dropped" in expect:
            assert decoded == Dropped(expect["dropped"])
        else:
            assert expect == {"ignored": True} and decoded == Ignored()


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_every_fixture_row_is_written_from_the_published_language(path: Path) -> None:
    delivery, _ = load(path)
    event, _, version = delivery.schema.partition("@")
    assert event in TOPIC_OF and version in {"v1", "v2", "v3"} and delivery.topic == TOPIC_OF[event]
    assert delivery.at.utcoffset() == timedelta(0), "the row's time is UTC"
    assert isinstance(delivery.payload, dict)
    if delivery.schema in PUBLISHED_FIELDS:  # a withdrawn or a future version has no table here
        assert set(delivery.payload) <= PUBLISHED_FIELDS[delivery.schema], set(delivery.payload) - PUBLISHED_FIELDS[delivery.schema]


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_no_fixture_carries_a_secret_or_a_real_learners_data(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert "synthetic" in text
    assert "@" not in text.replace("@v1", "").replace("@v2", "").replace("@v3", "")  # no address
    assert not any(word in text.lower() for word in ("password", "token", "secret", "api_key"))
    assert not any(word in text for word in ("http://", "https://"))
