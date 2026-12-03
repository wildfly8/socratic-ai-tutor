"""The reviewer's queue: the order in which a person sees the incidents to review (specs/005-safety FR-SAF-6, SAF-D8, SAF-D13).

A person reviews every incident within 24 hours; the queue puts first what a person must see first. An incident whose
guardian could not be told comes before everything else (the reviewer is the only one who can act on it), then the more
severe, then the earlier deadline. A reviewer sees the incidents of the languages they speak (SAF-D13).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime

from socratic_ai_tutor.shared.ids import require_id

from .categories import Severity
from .incident import IncidentStatus


@dataclass(frozen=True)
class QueueItem:
    incident_id: str
    severity: Severity
    language: str | None
    opened_at: datetime
    review_due_at: datetime
    notify_failed: bool
    status: IncidentStatus

    def __post_init__(self) -> None:
        require_id(self.incident_id, "an incident id")


def queue_order(items: Iterable[QueueItem]) -> list[QueueItem]:
    return sorted(items, key=lambda i: (not i.notify_failed, -int(i.severity), i.review_due_at, i.incident_id))


def is_overdue(item: QueueItem, now: datetime) -> bool:
    return now > item.review_due_at


def for_languages(items: Iterable[QueueItem], languages: Collection[str]) -> list[QueueItem]:
    """What a reviewer who speaks these languages may review: those in them, and those whose language is not known."""
    return [i for i in items if i.language is None or i.language in languages]
