"""Contract tests of the exposure consumer's decoder against rows of `001-tutoring`'s published language (specs/001-tutoring
contracts/session-events.md, topic `tutoring.lifecycle`, schemas `@v2`): each fixture is an outbox row and the record the decoder must make of it.

The rows whose note says "recorded" were written by `001`'s own encoder (`tutoring.contracts.events.encode_event`, re-recorded on 2026-12-03 for the
claim language); the others are a recorded row with one edit, which the encoder cannot write, and the note names the edit. A recorded row must be one that
`001`'s decoder reads back, and the consumer must make of it the claims that `001`'s own decoding of it names: when `001` changes its encoder, these tests
fail and the fixtures are recorded again. Synthetic data only."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

import pytest

from socratic_ai_tutor.outcomes.application.exposure import Closed, Dropped, Ignored, LifecycleDelivery, Started, decode_lifecycle
from socratic_ai_tutor.outcomes.domain.claims import ClaimKey
from socratic_ai_tutor.outcomes.domain.rows import EndKind
from socratic_ai_tutor.tutoring.contracts.events import Undecodable, decode_event
from socratic_ai_tutor.tutoring.domain import EndReason, SessionClosed, SessionStarted, Status

FIXTURES = sorted((Path(__file__).resolve().parents[2] / "fixtures" / "outcomes" / "lifecycle").glob("*.json"))
RECORDED = [path for path in FIXTURES if json.loads(path.read_text(encoding="utf-8"))["note"].startswith("synthetic row recorded")]


def load(path: Path) -> tuple[LifecycleDelivery, dict]:
    document = json.loads(path.read_text(encoding="utf-8"))
    row = document["row"]
    return LifecycleDelivery(row["topic"], row["event_id"], row["learner_id"], row["session_id"], row["schema"],
                             datetime.fromisoformat(row["at"]), row["payload"]), document["expect"]


def keys(labels: list[str]) -> frozenset[ClaimKey]:
    return frozenset(ClaimKey.parse(label) for label in labels)


def test_the_fixtures_cover_every_shape_of_the_lifecycle_topic_the_consumer_reads() -> None:
    names = {path.stem for path in FIXTURES}
    assert len(FIXTURES) >= 30 and len(RECORDED) >= 9
    assert {"session_started", "session_started_with_held_out", "session_started_not_in_the_pilot", "session_started_with_a_review_claim",
            "session_started_without_held_out_refs", "session_closed_completed", "session_closed_learner_stopped", "session_paused",
            "session_resumed", "future_schema", "session_started_v1_is_withdrawn"} <= names


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_the_decoder_makes_the_expected_record_of_each_published_row(path: Path) -> None:
    delivery, expect = load(path)
    decoded = decode_lifecycle(delivery)
    if "started" in expect:
        assert decoded == Started(keys(expect["started"]["claims"]), keys(expect["started"]["concealed"]))
    elif "closed" in expect:
        assert decoded == Closed()
    elif "dropped" in expect:
        assert decoded == Dropped(expect["dropped"])
    else:
        assert decoded == Ignored()


@pytest.mark.parametrize("path", RECORDED, ids=lambda p: p.stem)
def test_a_recorded_row_is_one_that_001s_own_decoder_reads_back_and_the_consumer_reads_the_same_claims_in_it(path: Path) -> None:
    delivery, _ = load(path)
    event = decode_event(delivery.schema, delivery.event_id, delivery.at, delivery.payload)
    assert not isinstance(event, Undecodable), (path.stem, event)
    assert event.type_ref == delivery.schema
    decoded = decode_lifecycle(delivery)
    if isinstance(event, SessionStarted):
        planned = {ClaimKey(c.ref.inquiry_id, c.ref.claim_id) for c in event.plan.claims}
        named = {ClaimKey(step.inquiry.inquiry_id, step.claim) for step in event.plan.steps if step.claim is not None}
        held = {ClaimKey(h.ref.inquiry_id, h.ref.claim_id) for h in event.plan.held_out}
        assert decoded == Started(frozenset(planned | named), frozenset(held))
        assert delivery.learner_id == event.learner_id and delivery.session_id == event.session_id
    elif isinstance(event, SessionClosed):
        assert decoded == Closed()
    else:
        assert decoded == Ignored()


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_no_fixture_carries_a_secret_or_a_real_persons_data(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    without_versions = re.sub(r"@v?\d+(?![\w.])", "", text)  # a schema's `@v2` is not an address
    assert "synthetic" in text and "@" not in without_versions  # no address, no real name
    assert not any(word in text.lower() for word in ("password", "token", "secret", "api_key"))


# `001`'s SessionClosed@v2 carries `status` (Completed or Ended) and, for an ended session, `reason`: the pilot's lesson rows say how each session ended
# (SC-OUT-1 counts four of the ways against completion and reports the others apart), so the mapping is part of what the real `ExternalFacts` must do.
CLOSED = {
    "session_closed_completed": EndKind.COMPLETED,
    "session_closed_ended_by_the_protocol_window": EndKind.PROTOCOL,
    "session_closed_learner_stopped": EndKind.LEARNER_STOPPED,
    "session_closed_ended_by_the_time_budget": EndKind.TIME_BUDGET,
}


@pytest.mark.parametrize("name, kind", CLOSED.items())
def test_a_recorded_close_of_001_is_a_known_way_for_a_lesson_to_end(name: str, kind: EndKind) -> None:
    delivery, _ = load(next(path for path in FIXTURES if path.stem == name))
    payload = delivery.payload
    assert EndKind.of_lifecycle(payload["status"], payload.get("reason")) is kind


def test_every_way_001_can_end_a_session_is_a_way_the_lesson_rows_know() -> None:
    """A reason added to `001`'s `EndReason` that this context does not map would be a session counted the wrong way (or not at all): this fails first."""
    for reason in EndReason:
        assert EndKind.of_lifecycle(Status.ENDED.value, reason.value) is not None, reason
    assert EndKind.of_lifecycle(Status.COMPLETED.value, None) is EndKind.COMPLETED
    assert EndKind.of_lifecycle(Status.ACTIVE.value, None) is None and EndKind.of_lifecycle(Status.PAUSED.value, None) is None


@pytest.mark.parametrize("status, reason, kind", [
    ("Completed", None, EndKind.COMPLETED),
    ("Ended", "LearnerStopped", EndKind.LEARNER_STOPPED),
    ("Ended", "TimeBudget", EndKind.TIME_BUDGET),
    ("Ended", "Abandoned", EndKind.ABANDONED),
    ("Ended", "ConsentRevoked", EndKind.CONSENT),
    ("Ended", "Safety", EndKind.SAFETY),
    ("Ended", "GuardianStopped", EndKind.GUARDIAN),
    ("Ended", "ProtocolWindow", EndKind.PROTOCOL),
    ("Ended", "SomethingNew", None),  # a reason that this version does not know is reported by the caller, never guessed
    ("Ended", None, None),
    ("Completed", "LearnerStopped", None),  # a completed lesson has no reason
    ("Active", None, None),
    ("Paused", "LearnerStopped", None),
    (None, None, None),
    (5, "LearnerStopped", None),
])
def test_the_mapping_from_001s_close_to_the_way_a_lesson_ended_is_total_and_never_guesses(status, reason, kind) -> None:
    assert EndKind.of_lifecycle(status, reason) is kind
