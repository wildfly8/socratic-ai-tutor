"""Deterministic command ids (specs/011-facilitation FAC-D15, FAC-P4 S-P4.3): `sha256(classId | kind | causeId | ordinal)` in hex.

The id of a command is a function of the input that caused it, so a redelivered observation, a re-executed node or a replayed timer
commits the same id and is adopted (C1) instead of applied twice. A speech observation's cause is the gateway's `utteranceId`, a
teacher command's its idempotency key, a timer's its timer id, a move's the command or observation that caused it with its ordinal,
a resume's the new room connection's id.
"""

from __future__ import annotations

import hashlib

from arkacademy.shared.ids import require_id


def command_id(class_id: str, kind: str, cause: str, ordinal: int = 0) -> str:
    for part, what in ((class_id, "a class id"), (kind, "a command kind"), (cause, "a cause")):
        require_id(part, what)
    if isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 0:
        raise ValueError("an ordinal is a non-negative integer")
    return hashlib.sha256(f"{class_id}\x1f{kind}\x1f{cause}\x1f{ordinal}".encode()).hexdigest()


def observation_id(class_id: str, utterance_id: str) -> str:
    return command_id(class_id, "observe", utterance_id)


def credit_id(class_id: str, utterance_id: str) -> str:
    return command_id(class_id, "credit", utterance_id)


def flag_id(class_id: str, utterance_id: str) -> str:
    return command_id(class_id, "flag", utterance_id)


def teacher_id(class_id: str, idempotency_key: str) -> str:
    return command_id(class_id, "teacher", idempotency_key)


def timer_id(class_id: str, timer: str) -> str:
    return command_id(class_id, "tick", timer)


def move_id(class_id: str, cause: str, ordinal: int = 0) -> str:
    return command_id(class_id, "move", cause, ordinal)


def resume_id(class_id: str, connection_id: str) -> str:
    return command_id(class_id, "resume", connection_id)


def speech_end_id(class_id: str, move: str) -> str:
    return command_id(class_id, "speech_end", move)
