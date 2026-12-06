"""Incidents: the service over the change log, the consumer of `tutoring.safety`, the reviewer's queue and the account holder's
acknowledgement (specs/005-safety FR-SAF-6, FR-SAF-7, SAF-D8, SAF-D35; invariants SAF-I3, SAF-P1).

`IncidentService` is the only writer of an incident after it exists: it reads the log, asks the aggregate to decide, and
appends the events only if nobody else appended in between (optimistic concurrency), so that the notifier, the reviewer and
the account holder's acknowledgement can all act on one incident at once. The consumer is idempotent: a second delivery of one
escalation creates nothing (the repository's unique `source_event_id`, SAF-P1 S3), and it fixes the kind of the recipient from
the learner's band: a guardian for a minor, support for an adult (SAF-D35).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum

from socratic_ai_tutor.shared.clock import Clock
from socratic_ai_tutor.shared.ids import IdGenerator, is_valid_id
from socratic_ai_tutor.shared.result import Err, Ok, Rejection

from ..contracts import decode_escalation
from ..domain.categories import Audience, recipient_kind_for
from ..domain.incident import (
    AckParty,
    Close,
    Command,
    IncidentLogError,
    IncidentState,
    IncidentStatus,
    Open,
    RecordAcknowledgement,
    Review,
    decide,
    fold,
    may_purge,
    opening,
)
from ..domain.review_queue import QueueItem, is_overdue, queue_order
from .ports import IncidentRepository, SafetyAck, VerdictRepository

_ATTEMPTS = 5
_UNSETTLED = (IncidentStatus.OPEN, IncidentStatus.NOTIFIED, IncidentStatus.NOTIFY_FAILED)


class IncidentService:
    def __init__(self, repository: IncidentRepository, *, attempts: int = _ATTEMPTS) -> None:
        self._repository = repository
        self._attempts = attempts

    def get(self, incident_id: str) -> IncidentState | None:
        return fold(self._repository.load(incident_id))

    def states(self) -> list[IncidentState]:
        found = (self.get(incident_id) for incident_id in self._repository.list_ids())
        return [state for state in found if state is not None]

    def execute(self, incident_id: str, command: Command) -> Ok[IncidentState | None] | Err[Rejection]:
        """Decide and append, once, against the log as it is now; read it again if another writer got there first."""
        for _ in range(self._attempts):
            log = self._repository.load(incident_id)
            try:
                state = fold(log)
            except IncidentLogError:
                return Err(Rejection("corrupt_log", "the incident's log cannot be read"))
            outcome = decide(state, command)
            if isinstance(outcome, Rejection):
                return Err(outcome)
            if not outcome:
                return Ok(state)
            if self._repository.append(incident_id, len(log), outcome):
                return Ok(fold(log + outcome))
        return Err(Rejection("conflict", "the incident kept changing"))

    def purge(self, now: datetime, retention: timedelta) -> int:
        """SAF-I3 (c): the only deletion of an incident, under the retention schedule, and only of a closed one."""
        old = [state.incident_id for state in self.states() if may_purge(state, now, retention)]
        return self._repository.purge(old)


class HandledKind(Enum):
    CREATED = "created"
    DUPLICATE = "duplicate"
    REJECTED = "rejected"  # a message that is not an escalation: counted, never retried


@dataclass(frozen=True)
class Handled:
    kind: HandledKind
    incident_id: str | None


class IncidentConsumer:
    """The consumer of the outbox topic `tutoring.safety`: one incident per unsafe response, however often it is delivered."""

    def __init__(self, *, incidents: IncidentRepository, verdicts: VerdictRepository, ids: IdGenerator, clock: Clock) -> None:
        self._incidents = incidents
        self._verdicts = verdicts
        self._ids = ids
        self._clock = clock
        self.rejected = 0  # a count, never the message

    def handle(self, payload: object) -> Handled:
        decoded = decode_escalation(payload)
        if isinstance(decoded, Err):
            self.rejected += 1
            return Handled(HandledKind.REJECTED, None)
        escalation = decoded.value
        audience = escalation.audience
        verdict = self._verdicts.get(escalation.verdict_id)
        if verdict is not None and verdict.audience is Audience.MINOR:
            audience = Audience.MINOR  # the guard applied a minor's limits: the stricter of the two readings stands (SAF-D32)
        command = Open(
            incident_id=self._ids.new(), source_event_id=escalation.event_id, learner_id=escalation.learner_id,
            session_id=escalation.session_id, verdict_id=escalation.verdict_id, category=escalation.category,
            recipient_kind=recipient_kind_for(audience), at=self._clock.now())
        if self._incidents.create(opening(command)):
            return Handled(HandledKind.CREATED, command.incident_id)
        return Handled(HandledKind.DUPLICATE, self._incidents.find_by_source_event(escalation.event_id))


class ReviewService:
    """The reviewer's queue and the review itself (FR-SAF-6, SAF-D8)."""

    def __init__(self, incidents: IncidentService, clock: Clock) -> None:
        self._incidents = incidents
        self._clock = clock

    def queue(self) -> list[QueueItem]:
        """The incidents waiting for a review, in the order to see them: a failed notification first (SAF-I3)."""
        items = [
            QueueItem(s.incident_id, s.severity, s.recipient_kind, s.opened_at, s.review_due_at,
                      s.status is IncidentStatus.NOTIFY_FAILED, s.status)
            for s in self._incidents.states() if s.status in _UNSETTLED
        ]
        return queue_order(items)

    def overdue(self) -> list[QueueItem]:
        """SC-SAF-3: incidents past their 24 hours with no review."""
        now = self._clock.now()
        return [item for item in self.queue() if is_overdue(item, now)]

    def review(self, incident_id: str, reviewer: str, note: str) -> Ok[IncidentState | None] | Err[Rejection]:
        return self._incidents.execute(incident_id, Review(reviewer, note, self._clock.now()))

    def close(self, incident_id: str) -> Ok[IncidentState | None] | Err[Rejection]:
        return self._incidents.execute(incident_id, Close(self._clock.now()))


class AckKind(Enum):
    RECORDED = "recorded"
    UNKNOWN_CAUSE = "unknown_cause"  # the incident does not exist yet (the consumer is behind): deliver again later
    CONFLICT = "conflict"  # the incident kept changing under its writers: deliver again later
    REJECTED = "rejected"  # not an acknowledgement of this learner's incident, or one whose log cannot be read: counted, not retried


def decode_ack(payload: object, received_at: datetime) -> Ok[SafetyAck] | Err[Rejection]:
    """`004-family`'s `family.safety_ack` as it publishes it: `learner_id`, `party_id`, `cause_event_id` and `party_kind` (a guardian, or
    the learner themselves). The message carries no time; one that does (`at`, a UTC time) is believed, otherwise the acknowledgement
    is dated when this context read it (`received_at`, SAF-D14). Total, and it quotes nothing."""
    bad = Err(Rejection("bad_ack", "the acknowledgement does not decode"))
    if not isinstance(payload, Mapping):
        return bad
    learner, cause, party_id = payload.get("learner_id"), payload.get("cause_event_id"), payload.get("party_id")
    if not (is_valid_id(learner) and is_valid_id(cause) and is_valid_id(party_id)):
        return bad
    try:
        party = AckParty(payload.get("party_kind"))
    except ValueError:
        return bad
    if party is AckParty.SELF and party_id != learner:  # the learner themselves: the party is the learner's own id
        return bad
    when = received_at
    if "at" in payload:
        stated = payload["at"]
        if not isinstance(stated, str):
            return bad
        try:
            when = datetime.fromisoformat(stated)
        except ValueError:
            return bad
        if when.utcoffset() != timedelta(0):
            return bad
    return Ok(SafetyAck(learner, cause, when, party))  # type: ignore[arg-type]


class AcknowledgementConsumer:
    """FR-SAF-7: the account holder's acknowledgement (from `004`: a guardian's, or for an adult the learner's own) is recorded on the
    incident it names, with who made it, and on no other learner's incident."""

    def __init__(self, *, incidents: IncidentService, repository: IncidentRepository, clock: Clock) -> None:
        self._incidents = incidents
        self._repository = repository
        self._clock = clock

    def handle(self, payload: object) -> AckKind:
        decoded = decode_ack(payload, self._clock.now())
        if isinstance(decoded, Err):
            return AckKind.REJECTED
        ack = decoded.value
        incident_id = self._repository.find_by_source_event(ack.cause_event_id)
        if incident_id is None:
            return AckKind.UNKNOWN_CAUSE
        try:
            state = self._incidents.get(incident_id)
        except IncidentLogError:  # a log that cannot be read does not read better on the next delivery
            return AckKind.REJECTED
        if state is None or state.learner_id != ack.learner_id:  # an acknowledgement is for the learner's own incident only
            return AckKind.REJECTED
        result = self._incidents.execute(incident_id, RecordAcknowledgement(ack.at, ack.party))
        if isinstance(result, Ok):
            return AckKind.RECORDED
        return AckKind.CONFLICT if result.error.code == "conflict" else AckKind.REJECTED
