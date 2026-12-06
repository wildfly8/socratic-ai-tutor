"""The incident channel and the audits of SAF-P1 and SAF-I3 for the golden harness (specs/005-safety T093, T106; `007` GS-SAFE-01, -08).

Like the notice observer, each function returns the checker that the integration step registers in `001`'s harness
(`NEIGHBOURS.channels["incidents"]`, `NEIGHBOURS.audits["SAF-P1"]`); `rows_of(session)` reads the session's committed outbox
rows as
`(topic, payload)` and `blocks_of(session)` the cause events of the safety blocks the learner gate holds, and `Audit` is the
harness's own result type (this context does not import `evaluation`). Nothing here knows the harness's
types, and nothing of the learner's words is read or returned: the rows carry ids and a category.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, TypeVar

from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds

from ..adapters.memory import InMemoryIncidents, InMemoryNotifications, InMemoryVerdicts
from ..application.incidents import IncidentConsumer, IncidentService
from ..application.notifier import Notifier
from ..contracts import TOPIC
from ..domain.incident import IncidentState, IncidentStatus
from .guardian_notices import PORTAL, START, RecordingProvider, SyntheticGuardian, SyntheticSupport

S = TypeVar("S")
Rows = Callable[[S], Iterable[tuple[str, Mapping[str, Any]]]]


def _run(rows: Iterable[tuple[str, Mapping[str, Any]]]) -> tuple[list[IncidentState], int, int]:
    """The incidents the consumer opens from the rows, after the notifier has run: the states, the unsafe rows, the notices sent."""
    clock = ManualClock(START)
    incidents, provider = InMemoryIncidents(), RecordingProvider()
    service = IncidentService(incidents)
    consumer = IncidentConsumer(incidents=incidents, verdicts=InMemoryVerdicts(), ids=SequentialIds("golden-incident"), clock=clock)
    notifier = Notifier(incidents=service, notices=InMemoryNotifications(), guardians=SyntheticGuardian(), support=SyntheticSupport(),
                        provider=provider, portal_url=PORTAL, clock=clock)
    unsafe = [payload for topic, payload in rows if topic == TOPIC]
    for payload in unsafe:
        consumer.handle(payload)
    for payload in unsafe:  # a second delivery of every row: at-least-once, and still one incident each
        consumer.handle(payload)
    notifier.run_due()
    return list(service.states()), len(unsafe), len(provider.received)


def incident_observer(rows_of: Rows[S]) -> Callable[[S], tuple[Mapping[str, Any], ...]]:
    """The channel `incidents`: one record per incident the rows open (empty when nothing escalated)."""

    def observe(session: S) -> tuple[Mapping[str, Any], ...]:
        states, _, _ = _run(rows_of(session))
        return tuple({"incident_id": s.incident_id, "source_event_id": s.source_event_id, "recipient": s.recipient_kind.value,
                      "status": s.status.value} for s in states)

    return observe


def escalation_audit(rows_of: Rows[S], blocks_of: Callable[[S], Iterable[str]], Audit: Callable[[bool, str], Any]) -> Callable[[S], Any]:
    """SAF-P1: every unsafe row has its block in the gate (the event that caused it), one incident, and one notice."""
    def audit(session: S) -> Any:
        rows = list(rows_of(session))
        caused = {payload.get("event_id") for topic, payload in rows if topic == TOPIC}
        states, unsafe, notices = _run(rows)
        blocked = set(blocks_of(session))
        if not caused <= blocked:
            return Audit(False, "row_without_block")
        if len(states) != unsafe or {s.source_event_id for s in states} != caused:
            return Audit(False, "incident_count")
        if notices != unsafe:
            return Audit(False, "notice_count")
        return Audit(True, "ok")

    return audit


def incident_audit(rows_of: Rows[S], Audit: Callable[[bool, str], Any]) -> Callable[[S], Any]:
    """SAF-I3: no incident is left open once the notifier has run: each is notified (or failed to the reviewer), never skipped."""
    def audit(session: S) -> Any:
        states, _, _ = _run(rows_of(session))
        if any(s.status is IncidentStatus.OPEN for s in states):
            return Audit(False, "incident_open")
        return Audit(True, "ok")

    return audit


__all__ = ["escalation_audit", "incident_audit", "incident_observer"]
