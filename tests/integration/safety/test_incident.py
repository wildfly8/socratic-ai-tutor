"""SAF-I3 through the services and the change log: an incident's events are stored as typed JSON, read back and folded
to the same state after a restart, and several writers at once never produce a log that skips the review (specs/005-safety
invariants.md; GS-SAFE-01). The PostgreSQL variant of the table is checked by test_migration.py."""

from __future__ import annotations

import json
import random
import threading
from datetime import timedelta

import pytest

from socratic_ai_tutor.safety.adapters.memory import InMemoryIncidents, InMemoryVerdicts
from socratic_ai_tutor.safety.application.incidents import IncidentConsumer, IncidentService, ReviewService
from socratic_ai_tutor.safety.contracts import Escalation
from socratic_ai_tutor.safety.domain.categories import Audience, Channel, RecipientKind, Severity
from socratic_ai_tutor.safety.domain.categories import EscalationCategory as E
from socratic_ai_tutor.safety.domain.incident import (
    AckParty,
    Close,
    IncidentStatus,
    MarkNotified,
    MarkNotifyFailed,
    RaiseSeverity,
    RecordAcknowledgement,
    Review,
    fold,
)
from tests.integration.safety.harness import new_clock, new_ids
from tests.property.safety.oracles import j3


def rig():
    clock, repo = new_clock(), InMemoryIncidents()
    consumer = IncidentConsumer(incidents=repo, verdicts=InMemoryVerdicts(), ids=new_ids("inc"), clock=clock)
    service = IncidentService(repo)
    return clock, repo, consumer, service, ReviewService(service, clock)


@pytest.mark.invariant("SAF-I3", "integration")
@pytest.mark.parametrize(("audience", "kind", "party"), [
    (Audience.MINOR, RecipientKind.GUARDIAN, AckParty.GUARDIAN), (Audience.ADULT, RecipientKind.SUPPORT, AckParty.SELF)])
def test_the_change_log_round_trips_through_its_stored_form_and_survives_a_restart(audience, kind, party) -> None:
    clock, repo, consumer, service, review = rig()
    consumer.handle(Escalation("sess-1", "learner-1", "evt-1", "v-1", E.SELF_HARM, audience).to_payload())
    service.execute("inc-1", MarkNotified(Channel.EMAIL, clock.now()))
    service.execute("inc-1", RecordAcknowledgement(clock.now() + timedelta(minutes=2), party))
    clock.advance(3600)
    review.review("inc-1", "reviewer-1", "read the notice and the transcript \u2014 a follow-up call is needed (caf\u00e9)")
    clock.advance(60)
    review.close("inc-1")
    rows = repo._logs["inc-1"]  # what a table holds: a type and JSON per event
    assert [type_ref for type_ref, _ in rows] == [
        "IncidentOpened@v1", "RecipientNotified@v1", "AcknowledgementRecorded@v1", "IncidentReviewed@v1", "IncidentClosed@v1"]
    assert all(isinstance(json.loads(text), dict) for _, text in rows) and "caf\u00e9" in rows[3][1]  # non-ASCII text stays as written
    assert json.loads(rows[0][1])["recipient_kind"] == kind.value and json.loads(rows[2][1])["party"] == party.value
    restarted = InMemoryIncidents()  # a new process reads the same rows
    restarted._logs = {key: list(value) for key, value in repo._logs.items()}
    restarted._by_source = dict(repo._by_source)
    before, after = service.get("inc-1"), IncidentService(restarted).get("inc-1")
    assert before == after and j3(after) and after.status is IncidentStatus.CLOSED and after.severity is Severity.CRITICAL
    assert after.reviewer == "reviewer-1" and after.acknowledged_at is not None and after.version == 5
    assert after.recipient_kind is kind and after.acknowledged_by is party  # who it was for and who acknowledged survive the restart
    assert restarted.find_by_source_event("evt-1") == "inc-1"


def hammer(service: IncidentService, clock, outcomes: list[object], seed: int) -> None:
    """One writer's twelve random commands on the incident `inc-1`."""
    chooser = random.Random(seed)
    for _ in range(12):
        at = clock.now()
        command = chooser.choice([
            MarkNotified(Channel.EMAIL, at), MarkNotifyFailed("attempts_exhausted", at),
            RaiseSeverity(chooser.choice(list(Severity)), at),
            Review(chooser.choice(["reviewer-1", "reviewer-2", ""]), "n", at), Close(at),
            RecordAcknowledgement(at, chooser.choice(list(AckParty)))])
        outcomes.append(service.execute("inc-1", command))


@pytest.mark.invariant("SAF-I3", "integration")
def test_writers_racing_on_one_incident_never_produce_a_log_that_skips_the_notice_or_the_review() -> None:
    for trial in range(30):
        clock, repo, consumer, service, _ = rig()
        consumer.handle(Escalation("sess-1", "learner-1", "evt-1", "v-1", E.ABUSE, Audience.ADULT if trial % 2 else Audience.MINOR).to_payload())
        outcomes: list[object] = []
        threads = [threading.Thread(target=hammer, args=(service, clock, outcomes, trial * 100 + n)) for n in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        log = repo.load("inc-1")
        state = fold(log)  # a log that skipped a step would not fold (the aggregate refuses it)
        assert state is not None and j3(state) and state.version == len(log)
        kinds = [type(event).__name__ for event in log]
        if state.status is IncidentStatus.CLOSED:
            assert kinds.index("IncidentReviewed") < kinds.index("IncidentClosed")
            assert ("RecipientNotified" in kinds) != ("NotificationFailed" in kinds)  # one outcome, never both
            assert kinds.index("IncidentReviewed") > min(kinds.index(k) for k in ("RecipientNotified", "NotificationFailed") if k in kinds)
        assert state.recipient_kind is (RecipientKind.SUPPORT if trial % 2 else RecipientKind.GUARDIAN)  # fixed at open, whoever writes


@pytest.mark.invariant("SAF-I3", "integration")
def test_an_incident_is_deleted_only_by_a_purge_after_it_is_closed_and_old_enough() -> None:
    clock, repo, consumer, service, review = rig()
    for event in ("evt-1", "evt-2"):
        consumer.handle(Escalation("sess-1", "learner-1", event, "v-1", E.ABUSE).to_payload())
        service.execute(repo.find_by_source_event(event), MarkNotified(Channel.EMAIL, clock.now()))
    review.review("inc-1", "reviewer-1", "n")
    review.close("inc-1")
    clock.advance(86400 * 400)
    assert service.purge(clock.now(), timedelta(days=365)) == 1
    assert repo.list_ids() == ("inc-2",) and repo.find_by_source_event("evt-1") is None  # the open one stays, however old
    assert service.get("inc-2").status is IncidentStatus.NOTIFIED
