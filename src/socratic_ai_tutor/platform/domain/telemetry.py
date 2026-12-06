"""The telemetry allow-list: what may leave a process in a span, a metric or a log record (specs/009-platform PLT-P1, PLT-D5).

`TelemetryAttributes` is a typed record of ids, names, enumerated labels, counts, numbers, flags and durations, under keys of a
closed registry (`KEYS`). Nothing else can be built, so nothing else can be exported: not a transcript, not a nickname, not a
guardian's or an adult learner's contact, not a model's text, not a passage of an essay. A value is refused by its *shape*, not by looking
for words in it:

- an **id** is a UUID or a generated id (`learner-synthetic-1`: lower-case segments, then digits), so a learner's one-word answer is
  not an id and neither is a phone number; ids are produced by the system (`shared.ids`), never taken from what a person said; an
  inquiry's id is exported with its version (`ratios-and-rates:2`, as `tutoring` writes it), which has that shape: a bare slug, or one
  with a digit at the start of a segment, has not, and is left out by its caller rather than exported;
- a **name** is a code name of two or more segments (`tutoring.evidence`, `claude-opus-5-5`): routes, topics, handlers, models;
- a **label** is a member of an `Enum` (`Node.REALIZE`): a closed set, written in code;
- a **count** is a non-negative integer, a **number** a finite one, a **flag** a bool, a **duration** a non-negative number of ms.

Every pattern is ASCII, so text in no other script passes: accented Latin, Greek, Cyrillic, Han, Arabic, a symbol of logic or mathematics
is refused under every key, as an email address, a phone number and an address are. A refusal never quotes the value: it names the
registered key and a fixed reason.
Exceptions are summarised by `safe_error_summary`: the exception's type, the frames (file, line, function) and nothing else, no
message, no arguments, no locals. Span, metric and event names are registries too (`SPANS`, `METRICS`, `EVENTS`). Adding a key or
a name is a reviewed change to this module and to the collector's allow-list, which is rendered from `KEYS` (`collector.py`).

Pure: the standard library only; no clock, no I/O.
"""

from __future__ import annotations

import math
import re
import traceback
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

__all__ = [
    "ERROR_KEYS", "EVENTS", "KEYS", "MAX_ATTRIBUTES", "METRICS", "SPANS", "WIRE_KEYS", "WIRE_PREFIX", "ErrorSummary", "Frame", "Kind",
    "Level", "LogRecord", "MetricRecord", "Scalar", "SpanRecord", "TelemetryAttributes", "TelemetryRefused", "exported_form", "is_id",
    "is_name", "safe_error_summary", "wire_form", "wire_key",
]

MAX_ATTRIBUTES = 24
MAX_COUNT = 2**53
MAX_FRAMES = 20
MAX_CAUSES = 4
MAX_ID = 100
MAX_NAME = 64
MAX_LINE = 10**7

Scalar = str | int | float | bool


class TelemetryRefused(ValueError):
    """A key, a name or a value outside the allow-list. The message never quotes the offending value."""


class Kind(Enum):
    ID = "id"
    NAME = "name"
    LABEL = "label"
    COUNT = "count"
    NUMBER = "number"
    FLAG = "flag"
    MILLIS = "millis"


class Level(Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


KEYS: Mapping[str, Kind] = MappingProxyType({
    **dict.fromkeys(
        ("session_id", "learner_id", "guardian_id", "household_id", "event_id", "connection_id", "turn_id", "request_id", "incident_id",
         "run_id", "inquiry_id", "utterance_id"),
        Kind.ID,
    ),
    **dict.fromkeys(("route", "topic", "handler", "source", "model", "processor", "component"), Kind.NAME),
    **dict.fromkeys(
        ("node", "stage", "outcome", "kind", "failure", "status", "verdict", "move", "reason", "scope", "context", "phase"),
        Kind.LABEL,
    ),
    **dict.fromkeys(
        ("attempt", "attempts", "count", "rows", "bytes", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
         "scaffold_level", "step", "applied", "pending", "cost_micro_usd"),
        Kind.COUNT,
    ),
    **dict.fromkeys(("score", "confidence"), Kind.NUMBER),
    **dict.fromkeys(("fallback", "cached", "degraded", "permitted", "ok", "retryable"), Kind.FLAG),
    **dict.fromkeys(("latency_ms", "duration_ms", "timeout_ms", "delay_ms"), Kind.MILLIS),
})
"""The attribute keys that may leave a process, and the kind of value each takes (PLT-P1 S1, S3). The collector's allow-list is
rendered from these keys and `ERROR_KEYS`. `scaffold_level` and `inquiry_id` follow `001`'s and `003`'s names (T104); there is no key for a
language, because the product has one."""

ERROR_KEYS: tuple[str, ...] = ("error.type", "error.node", "error.frames")
"""The keys under which an `ErrorSummary` is exported; they are not attributes a caller can set."""

WIRE_PREFIX = "socratic."
"""Every attribute key leaves the process under this prefix (`socratic.node`, `socratic.error.type`): the collector's allow-list names only
such keys, so a library's own attribute (`http.url`, `gen_ai.prompt`) can never share a name with one of ours and ride through the
allow-list."""


def wire_key(key: str) -> str:
    return WIRE_PREFIX + key


WIRE_KEYS: frozenset[str] = frozenset(wire_key(key) for key in (*KEYS, *ERROR_KEYS))

SPANS: frozenset[str] = frozenset({
    "turn.latency", "graph.node", "voice.stage", "model.call", "outbox.delivery", "db.migration", "startup.check", "job.run",
})
METRICS: frozenset[str] = frozenset({
    "model.calls", "model.failures", "model.cost_micro_usd", "model.latency_ms", "outbox.claimed", "outbox.delivered",
    "outbox.retried", "outbox.dead", "db.migrations_applied", "job.runs", "telemetry.dropped",
})
EVENTS: frozenset[str] = frozenset({
    "startup.check_failed", "startup.check_passed", "model.failure", "outbox.dead_letter", "db.migration_applied",
    "db.migration_refused", "stdlib.log", "unhandled.error",
})

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_GENERATED_ID = re.compile(r"(?:[a-z][a-z0-9]*[-_.:])+[0-9]{1,18}")
_NAME = re.compile(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)+")
_TOKEN = re.compile(r"[a-z][a-z0-9_.-]{0,47}")
_TYPE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,99}")
_FILE = re.compile(r"[A-Za-z0-9_.-]{1,80}")
_FUNCTION = re.compile(r"[A-Za-z_<][A-Za-z0-9_<>.]{0,79}")


def is_id(value: object) -> bool:
    """A UUID, or a generated id such as `learner-synthetic-1` (segments of lower case, then digits). Not a word, not a number."""
    return isinstance(value, str) and len(value) <= MAX_ID and (
        _UUID.fullmatch(value) is not None or _GENERATED_ID.fullmatch(value) is not None
    )


def is_name(value: object) -> bool:
    """A code name of two or more segments, such as `tutoring.evidence` or `claude-opus-5-5`."""
    return isinstance(value, str) and len(value) <= MAX_NAME and _NAME.fullmatch(value) is not None


def _exported(value: object) -> Scalar:
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, str | int | float | bool):
        return value
    raise TelemetryRefused("an attribute value is a text, a number or a flag")  # pragma: no cover, no mutate (every held value is one)


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _label(value: object) -> Enum | None:
    if isinstance(value, Enum) and isinstance(value.value, str) and _TOKEN.fullmatch(value.value):
        return value
    return None


def _accept(kind: Kind, value: object) -> object | None:
    """The value as held, or None when the kind refuses it. Labels are held as their Enum members, numbers as floats."""
    if kind is Kind.FLAG:
        return value if type(value) is bool else None
    if kind is Kind.COUNT:
        return value if type(value) is int and 0 <= value <= MAX_COUNT else None
    if kind is Kind.NUMBER:
        return _finite(value)
    if kind is Kind.MILLIS:
        number = _finite(value)
        return number if number is not None and number >= 0 else None
    if kind is Kind.ID:
        return value if is_id(value) else None
    if kind is Kind.NAME:
        return value if is_name(value) else None
    return _label(value)


@dataclass(frozen=True)
class TelemetryAttributes:
    """The only thing that may be attached to a span, a metric or a log record (PLT-P1 S1).

    Build one with `of(**fields)`; constructing it any other way validates the same rules, so an instance is always valid.
    `items` are sorted by key and hold the accepted values (a label is held as its Enum member); `as_dict()` is what is exported.
    """

    items: tuple[tuple[str, object], ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.items, tuple) or len(self.items) > MAX_ATTRIBUTES:
            raise TelemetryRefused("attributes are a tuple of at most 24 (key, value) pairs")
        checked: list[tuple[str, object]] = []
        for pair in self.items:
            if not (isinstance(pair, tuple) and len(pair) == 2):
                raise TelemetryRefused("attributes are (key, value) pairs")
            key, value = pair
            kind = KEYS.get(key) if isinstance(key, str) else None
            if kind is None:
                raise TelemetryRefused("an attribute key is not in the allow-list")
            accepted = _accept(kind, value)
            if accepted is None:
                raise TelemetryRefused(f"attribute {key} is not an acceptable {kind.value}")
            checked.append((key, accepted))
        keys = [key for key, _ in checked]
        if len(set(keys)) != len(keys):
            raise TelemetryRefused("an attribute key is given twice")
        object.__setattr__(self, "items", tuple(sorted(checked)))  # the keys are all different: the values are never compared

    @classmethod
    def of(cls, **fields: object) -> TelemetryAttributes:
        return cls(tuple(fields.items()))

    def as_dict(self) -> dict[str, Scalar]:
        """What is exported: ids and names as text, labels as their value, numbers as floats."""
        return {key: _exported(value) for key, value in self.items}

    def merged(self, other: TelemetryAttributes) -> TelemetryAttributes:
        """These attributes with `other`'s on top."""
        return TelemetryAttributes(tuple({**dict(self.items), **dict(other.items)}.items()))

    def __len__(self) -> int:
        return len(self.items)


# --- exceptions without their contents ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Frame:
    file: str  # the file's name, no directory
    line: int
    function: str

    def __post_init__(self) -> None:
        if not (
            isinstance(self.file, str) and _FILE.fullmatch(self.file) and isinstance(self.function, str)
            and _FUNCTION.fullmatch(self.function) and type(self.line) is int and 0 <= self.line <= MAX_LINE
        ):
            raise TelemetryRefused("a frame is a file name, a line and a function name")

    def text(self) -> str:
        return f"{self.file}:{self.line}:{self.function}"


@dataclass(frozen=True)
class ErrorSummary:
    """What is exported about an exception (PLT-P1 S2): its type, the types it was raised from, where it was raised, and the node
    that handled it. Never its message or arguments (they may hold a learner's words), never a local variable."""

    type_name: str
    frames: tuple[Frame, ...] = ()
    causes: tuple[str, ...] = ()
    node: str | None = None

    def __post_init__(self) -> None:
        if not (isinstance(self.type_name, str) and _TYPE_NAME.fullmatch(self.type_name)):
            raise TelemetryRefused("an error summary names the exception's type")
        if not (isinstance(self.frames, tuple) and len(self.frames) <= MAX_FRAMES and all(isinstance(f, Frame) for f in self.frames)):
            raise TelemetryRefused("an error summary holds at most 20 frames")
        if not (isinstance(self.causes, tuple) and len(self.causes) <= MAX_CAUSES
                and all(isinstance(c, str) and _TYPE_NAME.fullmatch(c) for c in self.causes)):
            raise TelemetryRefused("an error summary holds at most 4 cause types")
        if self.node is not None and not (isinstance(self.node, str) and _TOKEN.fullmatch(self.node)):
            raise TelemetryRefused("a node is a lower-case token")

    def exported(self) -> dict[str, Scalar]:
        """The summary as attributes, under `ERROR_KEYS`."""
        shown: dict[str, Scalar] = {"error.type": self.type_name, "error.frames": ";".join(f.text() for f in self.frames)}
        if self.node is not None:
            shown["error.node"] = self.node
        return shown


def _type_name(error: BaseException) -> str:
    name = type(error).__qualname__
    return name if _TYPE_NAME.fullmatch(name) else "Exception"


def _file_name(path: str) -> str:
    name = re.split(r"[\\/]", path)[-1]
    return name if _FILE.fullmatch(name) else "unknown"


def _function_name(name: str) -> str:
    return name if _FUNCTION.fullmatch(name) else "unknown"


def safe_error_summary(error: BaseException, node: str | None = None) -> ErrorSummary:
    """The summary of `error`: type, frames and the chain of types it was raised from. Total: it never raises, and it never reads
    the exception's message, its arguments or the frames' variables."""
    try:
        frames: list[Frame] = []
        for frame, line in traceback.walk_tb(error.__traceback__):
            if len(frames) == MAX_FRAMES:
                break
            code = frame.f_code
            frames.append(Frame(_file_name(code.co_filename), max(0, min(line, MAX_LINE)), _function_name(code.co_name)))
        causes: list[str] = []
        seen = {id(error)}
        link = error.__cause__ if error.__cause__ is not None else error.__context__
        while link is not None and id(link) not in seen and len(causes) < MAX_CAUSES:
            seen.add(id(link))
            causes.append(_type_name(link))
            link = link.__cause__ if link.__cause__ is not None else link.__context__
        shown_node = node if node is not None and _TOKEN.fullmatch(node) else None
        return ErrorSummary(_type_name(error), tuple(frames), tuple(causes), shown_node)
    except Exception:  # noqa: BLE001  (an error report must never raise: a bare summary is the floor)
        return ErrorSummary("Exception")


# --- what an exporter receives -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SpanRecord:
    name: str
    attributes: TelemetryAttributes
    start_s: float  # Unix time of the start
    duration_ms: float
    ok: bool = True
    error: ErrorSummary | None = None

    def __post_init__(self) -> None:
        if self.name not in SPANS or not isinstance(self.attributes, TelemetryAttributes):
            raise TelemetryRefused("a span has a registered name and validated attributes")
        start, duration = _finite(self.start_s), _finite(self.duration_ms)
        if start is None or duration is None or duration < 0:
            raise TelemetryRefused("a span has a start and a non-negative duration")


@dataclass(frozen=True)
class MetricRecord:
    name: str
    value: float  # a count adds, an observation measures
    attributes: TelemetryAttributes
    is_count: bool = True

    def __post_init__(self) -> None:
        if self.name not in METRICS or not isinstance(self.attributes, TelemetryAttributes):
            raise TelemetryRefused("a metric has a registered name and validated attributes")
        value = _finite(self.value)
        if value is None or (self.is_count and value < 0):
            raise TelemetryRefused("a metric value is finite, and a count is not negative")


@dataclass(frozen=True)
class LogRecord:
    """A structured log line: a level, an event code from the registry, typed fields and, for an error, its summary. There is no
    message: free text is not a shape this pipeline carries (PLT-P1 S2)."""

    level: Level
    event: str
    attributes: TelemetryAttributes
    error: ErrorSummary | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.level, Level) or self.event not in EVENTS or not isinstance(self.attributes, TelemetryAttributes):
            raise TelemetryRefused("a log record has a level, a registered event and validated attributes")


def exported_form(record: SpanRecord | MetricRecord | LogRecord) -> dict[str, object]:
    """The record as it leaves the process: plain text, numbers and flags under their keys. This is what the exporters write and
    what the canary audit reads (PLT-P1 P): attributes, and an error's summary under `ERROR_KEYS`, nothing else."""
    attributes: dict[str, object] = dict(record.attributes.as_dict())
    if not isinstance(record, MetricRecord) and record.error is not None:
        attributes.update(record.error.exported())
    if isinstance(record, SpanRecord):
        return {"kind": "span", "name": record.name, "attributes": attributes, "start_s": record.start_s,
                "duration_ms": record.duration_ms, "ok": record.ok}
    if isinstance(record, MetricRecord):
        return {"kind": "metric", "name": record.name, "attributes": attributes, "value": record.value, "count": record.is_count}
    return {"kind": "log", "name": record.event, "attributes": attributes, "level": record.level.value}


def wire_form(record: SpanRecord | MetricRecord | LogRecord) -> dict[str, object]:
    """`exported_form` as the OpenTelemetry SDK exporter would send it: every attribute key under the `socratic.` prefix, which is what the
    collector's allow-list names (PLT-P1 S3). A log's body is its event code."""
    form = exported_form(record)
    attributes = form["attributes"]
    assert isinstance(attributes, dict)
    form["attributes"] = {wire_key(key): value for key, value in attributes.items()}
    return form
