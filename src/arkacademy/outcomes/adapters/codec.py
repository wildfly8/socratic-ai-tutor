"""The typed JSON codec of the outcomes repositories (specs/008-outcomes plan.md): events and snapshots to and from the JSON that
PostgreSQL keeps.

`encode` turns a value into plain JSON data in the shape of `domain.canonical` (a dataclass is an object of its fields, an
enumeration its value, a fraction its text, a time ISO 8601), except that a child's words (`RedactedText`) are written as the text
they are: this is the one place that reveals them, because the log is where they are kept, under the research scope. `decode` is the
inverse, driven by the type annotations of the dataclasses, so that every event and row round-trips to an equal value (a property
test pins it). A decoder is total: what does not fit its type raises a `ValueError` that does not quote the data.
"""

from __future__ import annotations

import dataclasses
import types
import typing
from datetime import date, datetime
from enum import Enum
from fractions import Fraction
from typing import Any

from arkacademy.outcomes.domain import assessment as A
from arkacademy.outcomes.domain import class_protocol as CP
from arkacademy.outcomes.domain import class_register as CR
from arkacademy.outcomes.domain import decision as D
from arkacademy.outcomes.domain import enrollment as E
from arkacademy.outcomes.domain import offer as O
from arkacademy.outcomes.domain import protocol as P
from arkacademy.outcomes.domain import survey as S
from arkacademy.outcomes.domain.canonical import to_jsonable
from arkacademy.shared.childdata import RedactedText

_EVENT_CLASSES = (
    ("protocol", typing.get_args(P.Event)), ("enrollment", typing.get_args(E.Event)), ("assessment", typing.get_args(A.Event)),
    ("decision", (D.DecisionIssued,)), ("classprotocol", typing.get_args(CP.Event)), ("classregister", typing.get_args(CR.Event)),
    ("offer", typing.get_args(O.Event)), ("survey", (S.SurveySubmitted,)))
EVENT_TYPES: dict[str, type] = {f"{short}.{cls.__name__}": cls for short, classes in _EVENT_CLASSES for cls in classes}
_TAGS = {cls: tag for tag, cls in EVENT_TYPES.items()}


class DecodeError(ValueError):
    """Stored data that does not fit the type it is read as. It never quotes the data."""

    def __init__(self) -> None:
        super().__init__("the stored value is not of the type it is read as")


def encode(value: Any) -> Any:
    """Plain JSON data for `value`, with a child's words revealed."""
    if isinstance(value, RedactedText):
        return str(value.reveal())
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: encode(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if isinstance(value, (tuple, list)):
        return [encode(item) for item in value]
    return to_jsonable(value)


def decode(annotation: Any, data: Any) -> Any:
    """`data` as a value of type `annotation`; anything that does not fit is a `DecodeError`, which never quotes it."""
    try:
        return _decode(annotation, data)
    except DecodeError:
        raise
    except (KeyError, TypeError, ValueError):
        raise DecodeError from None


def _decode(annotation: Any, data: Any) -> Any:
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if annotation is Any or annotation is object:
        return data
    if annotation is type(None):
        if data is not None:
            raise DecodeError
        return None
    if origin is typing.Union or origin is types.UnionType:
        if data is None and type(None) in args:
            return None
        options = [a for a in args if a is not type(None)]
        for option in options:
            try:
                return _decode(option, data)
            except (DecodeError, KeyError, TypeError, ValueError):
                continue
        raise DecodeError
    if origin is tuple:
        if not isinstance(data, list):
            raise DecodeError
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(_decode(args[0], item) for item in data)
        if len(args) != len(data):
            raise DecodeError
        return tuple(_decode(a, item) for a, item in zip(args, data, strict=True))
    if origin is frozenset:
        if not isinstance(data, list):
            raise DecodeError
        return frozenset(_decode(args[0], item) for item in data)
    if annotation is bool:
        if not isinstance(data, bool):
            raise DecodeError
        return data
    if annotation is int:
        if isinstance(data, bool) or not isinstance(data, int):
            raise DecodeError
        return data
    if annotation is str:
        if not isinstance(data, str):
            raise DecodeError
        return data
    if not isinstance(annotation, type):
        raise DecodeError
    if annotation is Fraction:
        if not isinstance(data, str):
            raise DecodeError
        return Fraction(data)
    if annotation is datetime:
        if not isinstance(data, str):
            raise DecodeError
        return datetime.fromisoformat(data)
    if annotation is date:
        if not isinstance(data, str):
            raise DecodeError
        return date.fromisoformat(data)
    if annotation is RedactedText:
        if not isinstance(data, str):
            raise DecodeError
        return RedactedText(data)
    if issubclass(annotation, Enum):
        return annotation(data)
    if dataclasses.is_dataclass(annotation):
        if not isinstance(data, dict):
            raise DecodeError
        hints = typing.get_type_hints(annotation)
        fields = [field for field in dataclasses.fields(annotation) if field.init]
        return annotation(**{field.name: _decode(hints[field.name], data[field.name]) for field in fields})
    raise DecodeError


def encode_event(event: object) -> tuple[str, Any]:
    """The type tag and the JSON data of an event of any aggregate."""
    try:
        return _TAGS[type(event)], encode(event)
    except KeyError:
        raise DecodeError from None


def decode_event(tag: str, data: Any) -> Any:
    cls = EVENT_TYPES.get(tag)
    if cls is None:
        raise DecodeError
    return decode(cls, data)
