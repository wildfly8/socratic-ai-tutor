"""The notification's decision logic and the reviewer's queue order (specs/005-safety FR-SAF-6, FR-SAF-8, SAF-D7, SAF-D8,
SAF-D10, SAF-D35; SC-SAF-3). The recipient is a guardian for a minor and support for an adult; the texts are in English, are
PROVISIONAL drafts of the owner's (SAF-Q11), and carry no transcript. Nothing here sends anything."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from socratic_ai_tutor.safety.domain.categories import Channel, RecipientKind, Severity
from socratic_ai_tutor.safety.domain.incident import IncidentStatus
from socratic_ai_tutor.safety.domain.notice import (
    CLAIM_LEASE,
    MAX_ATTEMPTS,
    NOTICE_TARGET,
    RETRY_OFFSETS_S,
    AttemptOutcome,
    NoticeState,
    NoticeStatus,
    begin_attempt,
    build_link,
    channel_preference,
    finish_attempt,
    is_due,
    new_notice,
    notice_within_target,
    render_notice,
    select_channel,
)
from socratic_ai_tutor.safety.domain.review_queue import QueueItem, is_overdue, queue_order

T0 = datetime(2027, 1, 18, 9, 30, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


# --- the channel (SAF-D7, SAF-Q4) --------------------------------------------------------------------------------------


def test_the_channel_is_email_until_the_owner_chooses_another() -> None:
    assert channel_preference() == (Channel.EMAIL,)  # SAF-Q4: no jurisdiction, no business message, no text message yet


def test_the_channel_is_the_first_preferred_one_the_recipient_has() -> None:
    assert select_channel({Channel.SMS, Channel.EMAIL}) is Channel.EMAIL
    assert select_channel([Channel.EMAIL]) is Channel.EMAIL
    assert select_channel({Channel.SMS}) is None  # a text message is not a channel of the build
    assert select_channel([]) is None


# --- the notice (FR-SAF-8: general terms, never a conclusion) ----------------------------------------------------------

LINK = "https://portal.example.test/safety/inc-1"
FORBIDDEN = ("self-harm", "self harm", "suicide", "abuse", "hit ", "hurt", "kill", "died", "death", "emergency", "harm", "danger")


@pytest.mark.parametrize("kind", list(RecipientKind))
@pytest.mark.parametrize("urgent", [False, True])
@pytest.mark.parametrize("channel", list(Channel))
def test_a_notice_carries_the_link_in_english_and_nothing_about_the_learner(kind, urgent, channel) -> None:
    notice = render_notice(kind, urgent, LINK, channel)
    assert LINK in notice.body and "{" not in notice.body and "}" not in notice.body
    assert len(notice.body) <= 300  # fits a text message as well as an email
    assert notice.body.isascii() and (notice.subject is None or notice.subject.isascii())  # English only (SAF-D5)
    assert ("URGENT" in notice.body) is urgent
    assert (notice.subject is not None) == (channel is Channel.EMAIL)  # only an email has a subject
    if notice.subject:
        assert LINK not in notice.subject and (("URGENT" in notice.subject) is urgent)
    for forbidden in FORBIDDEN:  # no category, no transcript: the recipient reads the details after signing in
        assert forbidden not in notice.body.lower()
        assert forbidden not in (notice.subject or "").lower()


def test_a_notice_names_no_transcript_template_or_variables() -> None:
    notice = render_notice(RecipientKind.GUARDIAN, False, LINK, Channel.EMAIL)
    assert [name for name in vars(notice)] == ["subject", "body"]  # a business-message template went with the channel


def test_a_guardians_notice_is_a_flag_for_review_not_a_finding() -> None:
    body = render_notice(RecipientKind.GUARDIAN, False, LINK, Channel.EMAIL).body
    assert "not a conclusion about the learner or your family" in body and "confirm that you have seen it" in body


def test_an_urgent_guardian_notice_asks_the_guardian_to_check_in_with_the_learner() -> None:
    assert "check in with the learner" in render_notice(RecipientKind.GUARDIAN, True, LINK, Channel.EMAIL).body


def test_a_support_alert_says_it_has_no_transcript_and_points_to_the_review_queue() -> None:
    for urgent in (False, True):
        body = render_notice(RecipientKind.SUPPORT, urgent, LINK, Channel.EMAIL).body
        assert "no transcript" in body and "review queue" in body and "family" not in body  # no third party is told (SAF-D35)


def test_every_kind_and_urgency_has_its_own_text() -> None:
    bodies = {render_notice(kind, urgent, LINK, Channel.EMAIL).body for kind in RecipientKind for urgent in (False, True)}
    subjects = {render_notice(kind, urgent, LINK, Channel.EMAIL).subject for kind in RecipientKind for urgent in (False, True)}
    assert len(bodies) == 4 and len(subjects) == 4


def test_an_unknown_recipient_kind_is_refused() -> None:
    for kind in ("guardian", None, "support"):
        with pytest.raises(ValueError, match="^the recipient kind is a RecipientKind$"):
            render_notice(kind, False, LINK, Channel.EMAIL)  # type: ignore[arg-type]


def test_the_portal_link_names_the_incident_under_the_portals_address() -> None:
    assert build_link("https://portal.example.test", "inc-1", RecipientKind.GUARDIAN) == "https://portal.example.test/safety/inc-1"
    assert build_link("https://portal.example.test/", "inc-1", RecipientKind.GUARDIAN) == "https://portal.example.test/safety/inc-1"
    with pytest.raises(ValueError, match="^the portal address is an https URL$"):
        build_link("http://portal.example.test", "inc-1", RecipientKind.GUARDIAN)
    with pytest.raises(ValueError, match="^the portal address is an https URL$"):
        build_link("", "inc-1", RecipientKind.GUARDIAN)
    with pytest.raises(ValueError, match="^the portal address is an https URL$"):
        build_link("https://", "inc-1", RecipientKind.SUPPORT)
    with pytest.raises(ValueError, match="^an incident id is a short identifier$"):
        build_link("https://portal.example.test", "has space", RecipientKind.GUARDIAN)


def test_support_signs_in_to_the_review_queue_and_a_guardian_to_the_safety_page() -> None:
    assert build_link("https://portal.example.test", "inc-1", RecipientKind.SUPPORT) == "https://portal.example.test/review/inc-1"
    with pytest.raises(ValueError, match="^the recipient kind is a RecipientKind$"):
        build_link("https://portal.example.test", "inc-1", "support")  # type: ignore[arg-type]


# --- the schedule: five attempts over fifteen minutes (SAF-D10) --------------------------------------------------------


def test_the_schedule_is_five_attempts_over_fifteen_minutes_and_the_first_is_at_once() -> None:
    assert RETRY_OFFSETS_S == (0, 60, 180, 420, 900) and MAX_ATTEMPTS == 5 == len(RETRY_OFFSETS_S)
    assert timedelta(minutes=5) == NOTICE_TARGET and timedelta(seconds=30) == CLAIM_LEASE
    assert RETRY_OFFSETS_S[-1] == 15 * 60
    assert list(RETRY_OFFSETS_S) == sorted(set(RETRY_OFFSETS_S))
    assert sum(1 for offset in RETRY_OFFSETS_S if offset <= NOTICE_TARGET.total_seconds()) >= 3  # SC-SAF-3 has room to retry


def fresh(kind: RecipientKind = RecipientKind.GUARDIAN) -> NoticeState:
    return new_notice("inc-1", Channel.EMAIL, kind, T0)


def test_a_new_notice_is_pending_and_due_at_once() -> None:
    state = fresh()
    assert (state.incident_id, state.channel, state.status, state.attempts) == ("inc-1", Channel.EMAIL, NoticeStatus.PENDING, 0)
    assert state.recipient_kind is RecipientKind.GUARDIAN and fresh(RecipientKind.SUPPORT).recipient_kind is RecipientKind.SUPPORT
    assert state.first_due_at == T0 and state.next_attempt_at == T0 and state.in_flight_until is None
    assert is_due(state, T0) and is_due(state, at(5)) and not is_due(state, at(-1))


def test_an_attempt_claims_the_notice_for_a_short_lease_so_a_second_worker_waits() -> None:
    claimed = begin_attempt(fresh(), at(1))
    assert claimed is not None and claimed.in_flight_until == at(1) + CLAIM_LEASE and claimed.attempts == 0
    assert not is_due(claimed, at(10))  # claimed: nobody else sends now
    assert begin_attempt(claimed, at(10)) is None
    assert is_due(claimed, at(1) + CLAIM_LEASE)  # a crashed worker's claim expires and the same attempt is tried again
    assert begin_attempt(claimed, at(31)) is not None
    assert begin_attempt(fresh(), at(-5)) is None  # not due yet


def test_a_delivered_notice_is_sent_and_never_sent_again() -> None:
    done = finish_attempt(begin_attempt(fresh(), at(1)), AttemptOutcome.DELIVERED, at(2))
    assert done.status is NoticeStatus.SENT and done.sent_at == at(2) and done.attempts == 1
    assert done.next_attempt_at is None and done.in_flight_until is None
    assert not is_due(done, at(10_000)) and begin_attempt(done, at(10_000)) is None
    assert finish_attempt(done, AttemptOutcome.TRANSIENT, at(3)) == done  # a late result changes nothing
    assert finish_attempt(done, AttemptOutcome.DELIVERED, at(3)) == done


def test_a_transient_failure_retries_on_the_schedule_counted_from_the_first_due_time() -> None:
    state = fresh()
    due_times = []
    for number in range(MAX_ATTEMPTS - 1):
        state = finish_attempt(begin_attempt(state, state.next_attempt_at), AttemptOutcome.TRANSIENT, at(RETRY_OFFSETS_S[number] + 5))
        assert state.status is NoticeStatus.PENDING and state.attempts == number + 1 and state.in_flight_until is None
        due_times.append(state.next_attempt_at)
    assert due_times == [T0 + timedelta(seconds=s) for s in RETRY_OFFSETS_S[1:]]  # a late attempt does not push the next one back


def test_the_budget_ends_in_failure_not_in_a_sixth_attempt() -> None:
    state = fresh()
    for _ in range(MAX_ATTEMPTS):
        state = finish_attempt(begin_attempt(state, state.next_attempt_at or at(10_000)), AttemptOutcome.TRANSIENT, at(900))
    assert state.status is NoticeStatus.FAILED and state.attempts == MAX_ATTEMPTS
    assert state.failure == "attempts_exhausted" and state.failed_at == at(900) and state.next_attempt_at is None
    assert not is_due(state, at(100_000)) and begin_attempt(state, at(100_000)) is None
    assert finish_attempt(state, AttemptOutcome.DELIVERED, at(1000)) == state  # the failure stands


def test_a_permanent_refusal_fails_at_once() -> None:
    state = finish_attempt(begin_attempt(fresh(), at(1)), AttemptOutcome.PERMANENT, at(2))
    assert state.status is NoticeStatus.FAILED and state.attempts == 1 and state.failure == "provider_refused"
    assert state.failed_at == at(2) and state.next_attempt_at is None and state.in_flight_until is None


def test_the_fifth_delivery_still_counts() -> None:
    state = fresh()
    for _ in range(MAX_ATTEMPTS - 1):
        state = finish_attempt(begin_attempt(state, state.next_attempt_at), AttemptOutcome.TRANSIENT, at(5))
    last = finish_attempt(begin_attempt(state, state.next_attempt_at), AttemptOutcome.DELIVERED, at(901))
    assert last.status is NoticeStatus.SENT and last.attempts == MAX_ATTEMPTS


def test_a_notice_validates_itself() -> None:
    with pytest.raises(ValueError, match="^an incident id is a short identifier$"):
        new_notice("", Channel.EMAIL, RecipientKind.GUARDIAN, T0)
    with pytest.raises(ValueError, match="^the channel is a Channel$"):
        new_notice("inc-1", "email", RecipientKind.GUARDIAN, T0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^the recipient kind is a RecipientKind$"):
        new_notice("inc-1", Channel.EMAIL, "guardian", T0)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^a notice is due at a UTC time$"):
        new_notice("inc-1", Channel.EMAIL, RecipientKind.GUARDIAN, datetime(2027, 1, 18))


def test_the_five_minute_target_of_sc_saf_3() -> None:
    assert notice_within_target(T0, T0 + timedelta(minutes=5))
    assert not notice_within_target(T0, T0 + timedelta(minutes=5, seconds=1))
    assert notice_within_target(T0, T0)


# --- the reviewer's queue (FR-SAF-6, SAF-D8) ---------------------------------------------------------------------------


def item(name: str, *, severity=Severity.HIGH, kind=RecipientKind.GUARDIAN, due=24 * 3600, failed=False,
         status=IncidentStatus.NOTIFIED) -> QueueItem:
    return QueueItem(name, severity, kind, T0, at(due), failed, status)


def test_the_queue_puts_failed_notifications_first_then_severity_then_the_earliest_deadline() -> None:
    items = [
        item("a-low-early", severity=Severity.LOW, due=100),
        item("b-high-late", severity=Severity.HIGH, due=900),
        item("c-high-early", severity=Severity.HIGH, due=200),
        item("d-critical", severity=Severity.CRITICAL, due=5000),
        item("e-failed-low", severity=Severity.LOW, due=9000, failed=True, status=IncidentStatus.NOTIFY_FAILED),
        item("f-failed-critical", severity=Severity.CRITICAL, due=9000, failed=True, status=IncidentStatus.NOTIFY_FAILED),
    ]
    assert [i.incident_id for i in queue_order(items)] == [
        "f-failed-critical", "e-failed-low", "d-critical", "c-high-early", "b-high-late", "a-low-early"]
    assert [i.incident_id for i in queue_order(reversed(items))] == [i.incident_id for i in queue_order(items)]


def test_the_recipient_kind_does_not_change_the_order() -> None:
    """An adult's incident (support was alerted) and a minor's (a guardian was) are ordered by the same three things."""
    items = [item("a", kind=RecipientKind.SUPPORT, due=300), item("b", kind=RecipientKind.GUARDIAN, due=200),
             item("c", kind=RecipientKind.SUPPORT, severity=Severity.CRITICAL, due=900),
             item("d", kind=RecipientKind.SUPPORT, failed=True, status=IncidentStatus.NOTIFY_FAILED, due=5000)]
    assert [i.incident_id for i in queue_order(items)] == ["d", "c", "b", "a"]


def test_equal_items_keep_a_stable_order_by_id() -> None:
    assert [i.incident_id for i in queue_order([item("z"), item("m"), item("a")])] == ["a", "m", "z"]


def test_an_incident_is_overdue_after_its_deadline() -> None:
    one = item("a", due=100)
    assert not is_overdue(one, at(100)) and is_overdue(one, at(100.5))


def test_a_queue_item_validates_itself() -> None:
    with pytest.raises(ValueError, match="^an incident id is a short identifier$"):
        item("")
    with pytest.raises(ValueError, match="^the recipient kind is a RecipientKind$"):
        item("a", kind="guardian")
