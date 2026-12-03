"""Exporters of validated telemetry records (specs/009-platform FR-PLT-6): in memory for tests, and JSON lines for a process's
standard output, which the platform collects (`PLT-Q2` names the backend). Both write `exported_form`, so what a test inspects is
what leaves the process. The OpenTelemetry SDK exporter is not built (see plan.md, "As built")."""

from __future__ import annotations

import json
import logging
from typing import TextIO

from socratic_ai_tutor.platform.application.telemetry import Record, Telemetry
from socratic_ai_tutor.platform.domain.telemetry import Level, exported_form, is_name

__all__ = ["InMemoryExporter", "JsonLinesExporter", "StdlibLogBridge", "install_log_bridge"]


class InMemoryExporter:
    def __init__(self) -> None:
        self.records: list[Record] = []

    def export(self, record: Record) -> None:
        self.records.append(record)

    def forms(self) -> list[dict[str, object]]:
        """Every record as it leaves the process."""
        return [exported_form(record) for record in self.records]

    def text(self) -> str:
        """Everything exported, as one text, for the canary audit (PLT-P1 P)."""
        return "\n".join(json.dumps(form, sort_keys=True, ensure_ascii=True) for form in self.forms())


class JsonLinesExporter:
    """One JSON object per line, ASCII only, keys sorted: what a log collector reads from standard output."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream

    def export(self, record: Record) -> None:
        self._stream.write(json.dumps(exported_form(record), sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n")
        self._stream.flush()


_LEVELS = {logging.DEBUG: Level.DEBUG, logging.INFO: Level.INFO, logging.WARNING: Level.WARNING, logging.ERROR: Level.ERROR}


class StdlibLogBridge(logging.Handler):
    """What the standard library's loggers (a vendor's client, a framework) say, carried as a level, the logger's name and an
    error summary. A log message is free text, a shape this pipeline does not carry (PLT-P1 S2): its body is dropped, and a record
    with an exception carries the exception's type and frames, not its message."""

    def __init__(self, telemetry: Telemetry, level: int = logging.WARNING) -> None:
        super().__init__(level)
        self._telemetry = telemetry

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level = _LEVELS.get(max(logging.DEBUG, min(record.levelno // 10 * 10, logging.ERROR)), Level.ERROR)
            fields = {"component": record.name.lower()} if is_name(record.name.lower()) else {}
            error = record.exc_info[1] if record.exc_info else None
            self._telemetry.log(level, "stdlib.log", self._telemetry.attrs(**fields), error=error)
        except Exception:  # noqa: BLE001  (a logging handler never raises into the code that logged)
            self.handleError(record)


def install_log_bridge(telemetry: Telemetry, logger: logging.Logger | None = None) -> StdlibLogBridge:
    bridge = StdlibLogBridge(telemetry)
    (logger or logging.getLogger()).addHandler(bridge)
    return bridge
