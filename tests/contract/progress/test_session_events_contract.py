"""Contract tests of the intake against recorded rows of `001-tutoring`'s published language (specs/001-tutoring
contracts/session-events.md): each fixture is an outbox row for a topic this context consumes and the record the intake must
make of it. The rows were written from the contract document, one per shape; replace them with rows recorded from the
tutoring service when it emits them. Synthetic data only."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from socratic_ai_tutor.progress.application.intake import Delivery, Dropped, Ignored, decode_evidence, decode_lesson
from socratic_ai_tutor.progress.domain.evidence import Evidence, LessonFact

FIXTURES = sorted((Path(__file__).resolve().parents[2] / "fixtures" / "progress" / "session_events").glob("*.json"))
SEOUL = ZoneInfo("Asia/Seoul")


def load(path: Path) -> tuple[Delivery, dict]:
    document = json.loads(path.read_text(encoding="utf-8"))
    row = document["row"]
    return Delivery(row["topic"], row["event_id"], row["learner_id"], row["session_id"], row["schema"],
                    datetime.fromisoformat(row["at"]), row["payload"]), document["expect"]


def test_the_fixtures_cover_every_shape_of_the_published_language() -> None:
    names = {path.stem for path in FIXTURES}
    assert len(FIXTURES) >= 14 and {"check_independent", "check_doubtful", "check_without_grade", "session_closed_completed",
                                     "session_started", "future_schema"} <= names


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_the_intake_makes_the_expected_record_of_each_published_row(path: Path) -> None:
    delivery, expect = load(path)
    decoded = decode_evidence(delivery, SEOUL) if delivery.topic == "tutoring.evidence" else decode_lesson(delivery, SEOUL)
    if "evidence" in expect:
        want = expect["evidence"]
        assert isinstance(decoded, Evidence)
        assert (decoded.kind.value, decoded.outcome.value, decoded.item_id, decoded.item_version, decoded.local_day.isoformat()) == (
            want["kind"], want["outcome"], want["item_id"], want["item_version"], want["local_day"])
        assert decoded.event_id == delivery.event_id and decoded.session_id == delivery.session_id and decoded.occurred_at == delivery.at
    elif "lesson" in expect:
        want = expect["lesson"]
        assert isinstance(decoded, LessonFact)
        assert (decoded.completed, decoded.active_seconds, decoded.local_day) == (
            want["completed"], want["active_seconds"], date.fromisoformat(want["local_day"]))
    elif "dropped" in expect:
        assert decoded == Dropped(expect["dropped"])
    else:
        assert decoded == Ignored()


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_no_fixture_carries_a_secret_or_a_real_childs_data(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert "synthetic" in text and "@" not in text.replace("@v1", "").replace("@v2", "")  # no address, no real name
    assert not any(word in text.lower() for word in ("password", "token", "secret", "api_key"))
