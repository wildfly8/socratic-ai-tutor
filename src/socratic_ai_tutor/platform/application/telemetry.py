"""The telemetry emitter: spans, counters, observations and structured log lines over an exporter port (specs/009-platform
FR-PLT-6, PLT-P1).

Everything that leaves goes through `TelemetryAttributes`, so the exporter only ever receives validated records (S1); an exception
becomes an `ErrorSummary` without its message, arguments or variables (S2). Emission is total: a refused attribute or name is
dropped and counted by reason (`dropped`, and the metric `telemetry.dropped`), and a failing exporter is counted too; none of it
reaches the caller, so telemetry cannot break a lesson (TUT-P3). `strict=True`, for development and tests, raises
`TelemetryRefused` instead, so a misuse is found where it is written.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from enum import Enum
from types import TracebackType
from typing import Protocol

from socratic_ai_tutor.shared.clock import Clock

from ..domain.telemetry import (
    EVENTS,
    MAX_ATTRIBUTES,
    METRICS,
    SPANS,
    ErrorSummary,
    Level,
    LogRecord,
    MetricRecord,
    SpanRecord,
    TelemetryAttributes,
    TelemetryRefused,
    safe_error_summary,
)

__all__ = ["DropReason", "Exporter", "Record", "SpanScope", "Telemetry"]

Record = SpanRecord | MetricRecord | LogRecord


class Exporter(Protocol):
    """Where validated records go: an in-memory list in tests, JSON lines on standard output, an OpenTelemetry SDK."""

    def export(self, record: Record) -> None: ...


class DropReason(Enum):
    ATTRIBUTE_REFUSED = "attribute_refused"
    NAME_REFUSED = "name_refused"
    RECORD_REFUSED = "record_refused"
    EXPORT_FAILED = "export_failed"


class SpanScope:
    """One span, as a context manager: it measures the block, records whether it raised, and lets the exception go on."""

    def __init__(self, telemetry: Telemetry, name: str, attributes: TelemetryAttributes, node: str | None, emit: bool) -> None:
        self._telemetry = telemetry
        self._name = name
        self._attributes = attributes
        self._node = node
        self._emit = emit
        self._started_at = 0.0
        self._started_monotonic = 0.0

    def __enter__(self) -> SpanScope:
        self._started_at = self._telemetry._clock.now().timestamp()
        self._started_monotonic = self._telemetry._clock.monotonic()
        return self

    def add(self, attributes: TelemetryAttributes) -> None:
        """Attributes known only at the end of the block (an outcome, a count)."""
        if isinstance(attributes, TelemetryAttributes):
            self._attributes = self._attributes.merged(attributes)
        else:
            self._telemetry._refuse(DropReason.ATTRIBUTE_REFUSED)

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None) -> None:
        if not self._emit:
            return
        elapsed_ms = max(0.0, (self._telemetry._clock.monotonic() - self._started_monotonic) * 1000.0)
        error = safe_error_summary(exc, self._node) if exc is not None else None
        self._telemetry._send(lambda: SpanRecord(self._name, self._attributes, self._started_at, elapsed_ms, exc is None, error))


class Telemetry:
    def __init__(self, exporter: Exporter, clock: Clock, *, strict: bool = False) -> None:
        self._exporter = exporter
        self._clock = clock
        self._strict = strict
        self._dropped: Counter[str] = Counter()

    @property
    def dropped(self) -> dict[str, int]:
        """How many emissions were dropped, by reason code: counts, never content."""
        return dict(self._dropped)

    def attrs(self, **fields: object) -> TelemetryAttributes:
        """Validated attributes. Strict: the first refused field raises. Otherwise a refused field is dropped and counted."""
        if self._strict:
            return TelemetryAttributes.of(**fields)
        accepted: dict[str, object] = {}
        for key, value in fields.items():
            try:
                TelemetryAttributes.of(**{key: value})
            except TelemetryRefused:
                self._refuse(DropReason.ATTRIBUTE_REFUSED)
            else:
                accepted[key] = value
        if len(accepted) > MAX_ATTRIBUTES:  # more than a record holds: keep what fits
            self._refuse(DropReason.ATTRIBUTE_REFUSED)
        return TelemetryAttributes(tuple(accepted.items())[:MAX_ATTRIBUTES])

    def span(self, name: str, attributes: TelemetryAttributes | None = None, *, node: str | None = None) -> SpanScope:
        known = name in SPANS
        if not known:
            self._refuse_name()
        return SpanScope(self, name, attributes if attributes is not None else TelemetryAttributes(), node, known)

    def count(self, name: str, attributes: TelemetryAttributes | None = None, value: int = 1) -> None:
        if name not in METRICS:
            self._refuse_name()
            return
        shown = attributes if attributes is not None else TelemetryAttributes()
        self._send(lambda: MetricRecord(name, value, shown, True))

    def observe(self, name: str, value: float, attributes: TelemetryAttributes | None = None) -> None:
        if name not in METRICS:
            self._refuse_name()
            return
        shown = attributes if attributes is not None else TelemetryAttributes()
        self._send(lambda: MetricRecord(name, value, shown, False))

    def log(
        self,
        level: Level,
        event: str,
        attributes: TelemetryAttributes | None = None,
        *,
        error: BaseException | None = None,
        node: str | None = None,
    ) -> None:
        if event not in EVENTS:
            self._refuse_name()
            return
        summary: ErrorSummary | None = safe_error_summary(error, node) if error is not None else None
        shown = attributes if attributes is not None else TelemetryAttributes()
        self._send(lambda: LogRecord(level, event, shown, summary))

    # -- internals ---------------------------------------------------------------------------------------------------------

    def _refuse_name(self) -> None:
        if self._strict:
            raise TelemetryRefused("a span, metric or event name is not in the registry")
        self._refuse(DropReason.NAME_REFUSED)

    def _refuse(self, reason: DropReason) -> None:
        """Count a dropped emission and tell the backend that one was dropped (never what it was)."""
        self._dropped[reason.value] += 1
        try:
            self._exporter.export(MetricRecord("telemetry.dropped", 1, TelemetryAttributes.of(reason=reason), True))
        except Exception:  # noqa: BLE001  (the exporter is what failed; there is nowhere left to say so)
            self._dropped[DropReason.EXPORT_FAILED.value] += 1

    def _send(self, make: Callable[[], Record]) -> None:
        try:
            record = make()
        except TelemetryRefused:
            if self._strict:
                raise
            self._refuse(DropReason.RECORD_REFUSED)
            return
        try:
            self._exporter.export(record)
        except Exception:  # noqa: BLE001  (an exporter's failure must not reach a lesson; it is counted)
            self._dropped[DropReason.EXPORT_FAILED.value] += 1
