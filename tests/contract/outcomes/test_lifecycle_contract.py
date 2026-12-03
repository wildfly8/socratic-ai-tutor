"""Contract tests of the exposure consumer's decoder against rows of `001-tutoring`'s published language (specs/001-tutoring
contracts/session-events.md, topic `tutoring.lifecycle`): each fixture is an outbox row and the record the decoder must make of it. The rows were
written from the contract document, one per shape; replace them with rows recorded from the tutoring service when it emits them. Synthetic data only."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pytest

from socratic_ai_tutor.outcomes.application.exposure import Closed, Dropped, Ignored, LifecycleDelivery, Started, decode_lifecycle
from socratic_ai_tutor.outcomes.domain.rows import EndKind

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
    without_versions = re.sub(r"@v?\d+(?![\w.])", "", text)  # a schema's `@v1` and a step's `o` (`item@version`) are not addresses
    assert "synthetic" in text and "@" not in without_versions  # no address, no real name
    assert not any(word in text.lower() for word in ("password", "token", "secret", "api_key"))


# `001`'s SessionClosed@v1 carries `status` (Completed or Ended) and, for an ended lesson, `reason`: the pilot's lesson rows say how each lesson ended
# (SC-OUT-1 counts four of the ways against completion and reports the others apart), so the mapping is part of what the real `ExternalFacts` must do.
CLOSED = {
    "real_closed_completed": EndKind.COMPLETED,
    "real_closed_by_the_protocol_window": EndKind.PROTOCOL,
}


@pytest.mark.parametrize("name, kind", CLOSED.items())
def test_a_recorded_close_of_001_is_a_known_way_for_a_lesson_to_end(name: str, kind: EndKind) -> None:
    delivery, _ = load(next(path for path in FIXTURES if path.stem == name))
    payload = delivery.payload
    assert EndKind.of_lifecycle(payload["status"], payload.get("reason")) is kind


@pytest.mark.parametrize("status, reason, kind", [
    ("Completed", None, EndKind.COMPLETED),
    ("Ended", "ChildStopped", EndKind.CHILD_STOPPED),
    ("Ended", "TimeBudget", EndKind.TIME_BUDGET),
    ("Ended", "Abandoned", EndKind.ABANDONED),
    ("Ended", "ConsentRevoked", EndKind.CONSENT),
    ("Ended", "Safety", EndKind.SAFETY),
    ("Ended", "GuardianStopped", EndKind.GUARDIAN),
    ("Ended", "ProtocolWindow", EndKind.PROTOCOL),
    ("Ended", "SomethingNew", None),  # a reason that this version does not know is reported by the caller, never guessed
    ("Ended", None, None),
    ("Completed", "ChildStopped", None),  # a completed lesson has no reason
    ("Active", None, None),
    ("Paused", "ChildStopped", None),
    (None, None, None),
    (5, "ChildStopped", None),
])
def test_the_mapping_from_001s_close_to_the_way_a_lesson_ended_is_total_and_never_guesses(status, reason, kind) -> None:
    assert EndKind.of_lifecycle(status, reason) is kind
