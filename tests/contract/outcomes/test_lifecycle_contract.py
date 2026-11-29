"""Contract tests of the exposure consumer's decoder against rows of `001-tutoring`'s published language (specs/001-tutoring
contracts/session-events.md, topic `tutoring.lifecycle`): each fixture is an outbox row and the record the decoder must make of it. The rows were
written from the contract document, one per shape; replace them with rows recorded from the tutoring service when it emits them. Synthetic data only."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from arkacademy.outcomes.application.exposure import Closed, Dropped, Ignored, LifecycleDelivery, Started, decode_lifecycle

FIXTURES = sorted((Path(__file__).resolve().parents[2] / "fixtures" / "outcomes" / "lifecycle").glob("*.json"))


def load(path: Path) -> tuple[LifecycleDelivery, dict]:
    document = json.loads(path.read_text(encoding="utf-8"))
    row = document["row"]
    return LifecycleDelivery(row["topic"], row["event_id"], row["learner_id"], row["session_id"], row["schema"],
                             datetime.fromisoformat(row["at"]), row["payload"]), document["expect"]


def test_the_fixtures_cover_every_shape_of_the_lifecycle_topic_the_consumer_reads() -> None:
    names = {path.stem for path in FIXTURES}
    assert len(FIXTURES) >= 12 and {"session_started", "session_started_without_held_out_refs", "session_closed_completed", "session_paused",
                                     "session_resumed", "future_schema"} <= names


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_the_decoder_makes_the_expected_record_of_each_published_row(path: Path) -> None:
    delivery, expect = load(path)
    decoded = decode_lifecycle(delivery)
    if "started" in expect:
        assert decoded == Started(frozenset(expect["started"]["words"]), frozenset(expect["started"]["concealed"]))
    elif "closed" in expect:
        assert decoded == Closed()
    elif "dropped" in expect:
        assert decoded == Dropped(expect["dropped"])
    else:
        assert decoded == Ignored()


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_no_fixture_carries_a_secret_or_a_real_childs_data(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert "synthetic" in text and "@" not in text.replace("@v1", "").replace("@v2", "")  # no address, no real name
    assert not any(word in text.lower() for word in ("password", "token", "secret", "api_key"))
