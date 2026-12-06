"""Telemetry as other contexts use it (specs/009-platform FR-PLT-6, PLT-P1): attributes, the emitter's interface and a null emitter.

A context emits through a `TelemetryPort` it is given. What it attaches is a `TelemetryAttributes`: ids, names, enumerated labels,
counts, numbers, flags and durations under the keys of `KEYS`; a transcript, a nickname or a model's text has no place in it and the
learner-data types refuse to become text anyway (`shared.learnerdata`). A key, a span, a metric or an event that is not in the registry is
a reviewed addition to `platform.domain.telemetry`, in the same change as the code that emits it.
"""

from __future__ import annotations

from types import TracebackType
from typing import Protocol

from socratic_ai_tutor.platform.domain.telemetry import (
    ERROR_KEYS,
    EVENTS,
    KEYS,
    METRICS,
    SPANS,
    Kind,
    Level,
    TelemetryAttributes,
    TelemetryRefused,
)

__all__ = [
    "ERROR_KEYS", "EVENTS", "KEYS", "METRICS", "SPANS", "Kind", "Level", "NullTelemetry", "SpanPort", "TelemetryAttributes",
    "TelemetryPort", "TelemetryRefused",
]


class SpanPort(Protocol):
    def __enter__(self) -> SpanPort: ...

    def add(self, attributes: TelemetryAttributes) -> None: ...

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None) -> None: ...


class TelemetryPort(Protocol):
    """What a context calls. Emission never raises into the caller (unless the emitter is strict, which is for tests)."""

    def attrs(self, **fields: object) -> TelemetryAttributes: ...

    def span(self, name: str, attributes: TelemetryAttributes | None = None, *, node: str | None = None) -> SpanPort: ...

    def count(self, name: str, attributes: TelemetryAttributes | None = None, value: int = 1) -> None: ...

    def observe(self, name: str, value: float, attributes: TelemetryAttributes | None = None) -> None: ...

    def log(
        self,
        level: Level,
        event: str,
        attributes: TelemetryAttributes | None = None,
        *,
        error: BaseException | None = None,
        node: str | None = None,
    ) -> None: ...


class _NullSpan:
    def __enter__(self) -> _NullSpan:
        return self

    def add(self, attributes: TelemetryAttributes) -> None:
        return None

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None) -> None:
        return None


class NullTelemetry:
    """Emits nothing: the default of a context that was not given an emitter."""

    def attrs(self, **fields: object) -> TelemetryAttributes:
        return TelemetryAttributes()

    def span(self, name: str, attributes: TelemetryAttributes | None = None, *, node: str | None = None) -> SpanPort:
        return _NullSpan()

    def count(self, name: str, attributes: TelemetryAttributes | None = None, value: int = 1) -> None:
        return None

    def observe(self, name: str, value: float, attributes: TelemetryAttributes | None = None) -> None:
        return None

    def log(
        self,
        level: Level,
        event: str,
        attributes: TelemetryAttributes | None = None,
        *,
        error: BaseException | None = None,
        node: str | None = None,
    ) -> None:
        return None
