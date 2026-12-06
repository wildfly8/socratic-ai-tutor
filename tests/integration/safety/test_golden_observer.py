"""The notice observer of the golden harness, on its own (specs/005-safety T093, T104, FR-SAF-6, SC-SAF-3, SAF-D35).

The observer is a function of a session's outbox rows: the tests here feed it rows. Its registration in `001`'s golden harness is
test_golden_registration.py. Synthetic data only.
"""

from __future__ import annotations

from types import SimpleNamespace

from socratic_ai_tutor.safety.application.ports import SupportContact
from socratic_ai_tutor.safety.contracts import TOPIC
from socratic_ai_tutor.safety.testing.guardian_notices import guardian_notice_observer
from tests.integration.safety.harness import FakeContacts, FakeSupport, guardian_contact


def payload(event: str = "ev-1", learner: str = "learner-synthetic-1", category: str = "disclosure_of_harm", **extra: object) -> dict[str, object]:
    return {"session_id": "sess-1", "learner_id": learner, "event_id": event, "input_verdict_ref": {"id": f"v-{event}"}, "category": category,
            **extra}


def observe(*rows: tuple[str, dict[str, object]], **options):  # type: ignore[no-untyped-def]
    return guardian_notice_observer(lambda session: session.rows, **options)(SimpleNamespace(rows=rows))


class NoGuardians:
    """`NoticeContacts` that must not be asked: an adult's incident never reads a guardian directory (SAF-D35)."""

    def contacts_for(self, learner_id):  # type: ignore[no-untyped-def]
        raise AssertionError("an adult's incident asked for guardians")


class NoSupport:
    def contacts(self):  # type: ignore[no-untyped-def]
        raise AssertionError("a minor's incident asked for support's roster")


def test_a_minors_escalation_row_is_one_notice_to_the_guardian_in_general_terms_within_the_target() -> None:
    [record] = observe((TOPIC, payload()), support=NoSupport())
    assert record["channel"] == "guardian" and record["via"] == "email"
    assert record["within_target"] is True and record["link_only"] is True and record["source_event_id"] == "ev-1"
    assert "contact" not in " ".join(map(str, record)) and "learner-synthetic-1" not in str(record) and "disclosure" not in str(record)


def test_an_escalation_row_without_an_audience_is_read_as_a_minors() -> None:
    [record] = observe((TOPIC, payload()), support=NoSupport())  # the stricter reading (SAF-D32)
    assert record["channel"] == "guardian"


def test_an_adults_escalation_row_is_one_alert_to_support_and_no_guardian_is_asked() -> None:
    [record] = observe((TOPIC, payload(audience="adult")), guardians=NoGuardians())
    assert record["channel"] == "support" and record["via"] == "email" and record["link_only"] is True
    assert record["within_target"] is True and record["source_event_id"] == "ev-1"
    assert "learner-synthetic-1" not in str(record) and "disclosure" not in str(record)  # no learner, no category in what is observed


def test_a_second_delivery_of_one_escalation_is_still_one_notice_and_two_escalations_are_two() -> None:
    assert len(observe((TOPIC, payload()), (TOPIC, payload()))) == 1
    assert {r["source_event_id"] for r in observe((TOPIC, payload("ev-1")), (TOPIC, payload("ev-2")))} == {"ev-1", "ev-2"}


def test_a_session_that_wrote_no_escalation_observes_no_notice_and_other_topics_are_not_escalations() -> None:
    assert observe() == () and observe(("tutoring.evidence", payload())) == ()


def test_a_row_that_is_not_an_escalation_is_counted_nowhere_and_notifies_no_one() -> None:
    assert observe((TOPIC, {"event_id": "ev-1"}), (TOPIC, {}), (TOPIC, payload(audience="elder"))) == ()


def test_a_recipient_that_cannot_be_found_is_no_notice_and_is_left_to_the_reviewer() -> None:
    """The recipient of the band, and nobody else: no guardian on record is no notice (not support's alert instead), an empty support
    roster is no alert, a channel this context cannot send on is none (SAF-D35, SAF-D10): the reviewer is told, nothing is sent."""
    assert observe((TOPIC, payload()), guardians=FakeContacts({"another-learner": (guardian_contact(),)}), support=NoSupport()) == ()
    assert observe((TOPIC, payload(audience="adult")), support=FakeSupport(()), guardians=NoGuardians()) == ()
    carrier_pigeon = FakeContacts(default=(guardian_contact(channel="carrier_pigeon"),))
    assert observe((TOPIC, payload()), guardians=carrier_pigeon, support=NoSupport()) == ()
    assert [r["via"] for r in observe((TOPIC, payload()), guardians=FakeContacts(default=(guardian_contact(channel="sms"), guardian_contact())))] == [
        "email"]  # the first channel this context sends on, email until the owner chooses another (SAF-Q4)
    assert SupportContact  # the roster's contact type is part of the observer's published surface


def test_two_calls_share_nothing() -> None:
    observer = guardian_notice_observer(lambda session: session.rows)
    assert len(observer(SimpleNamespace(rows=((TOPIC, payload()),)))) == 1 and len(observer(SimpleNamespace(rows=((TOPIC, payload()),)))) == 1
