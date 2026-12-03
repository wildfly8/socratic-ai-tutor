"""Deterministic command ids (specs/001-tutoring TUT-D3, data-model §1, contracts/turn-graph.md; TUT-P2 S-P2.1).

The id of a command is a function of the input that caused it and of nothing else: a response's id of the voice gateway's
`utteranceId`, a move's of the command that caused it, a resume's of the new `connectionId`. It is never a counter, a clock or a
random number, so a node that runs again after a crash derives the id it derived the first time, and the event store, which keeps
the first commit of an id (A2), makes the second run a no-op. `H` is SHA-256 over the fields, joined by a separator that no field
may contain, in lower-case hexadecimal (64 characters, which `socratic_ai_tutor.shared.ids` accepts).

Every id here is stable across processes: the digest depends on the UTF-8 bytes of the fields only (no `hash()`, no ordering of
a set).
"""

from __future__ import annotations

import hashlib

_SEPARATOR = "\x1f"
_MAX_FIELD = 200


def command_id(session_id: str, kind: str, *parts: str) -> str:
    """`H(session, kind, parts...)`: the id of the command of this kind that these inputs cause."""
    fields = (session_id, kind, *parts)
    for value in fields:
        if not isinstance(value, str) or not value or len(value) > _MAX_FIELD or _SEPARATOR in value:
            raise ValueError("a command id is made of short non-empty texts")
    return hashlib.sha256(_SEPARATOR.join(fields).encode("utf-8")).hexdigest()


def start_id(session_id: str) -> str:
    """A session starts once: its `StartSession` is a function of the session id."""
    return command_id(session_id, "start", session_id)


def response_id(session_id: str, utterance_id: str) -> str:
    """`H(session, "resp", utteranceId)`: a transcript delivered twice is the same command twice (TUT-P2 (a))."""
    return command_id(session_id, "resp", utterance_id)


def silence_utterance_id(prompt_id: str) -> str:
    """The utterance id of the silence that follows a prompt: a prompt is followed by at most one silence."""
    return f"silence-{prompt_id}"


def move_id(session_id: str, cause_cmd_id: str, ordinal: int = 0) -> str:
    """`H(session, "move", cause, ordinal)`: the move that the command `cause` made due. A command causes one move, so the
    ordinal is 0 wherever the cause is the last command of the log (the id is then the same whether it comes from a checkpoint or
    is derived from the log)."""
    if isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 0:
        raise ValueError("an ordinal is a whole number from 0")
    return command_id(session_id, "move", cause_cmd_id, str(ordinal))


def resume_id(session_id: str, connection_id: str) -> str:
    """`H(session, "resume", connectionId)`: a connection resumes the lesson once; its redelivered `connection_opened` is a no-op."""
    return command_id(session_id, "resume", connection_id)


def pause_id(session_id: str, cause: str) -> str:
    """The pause that `cause` (a connection, a silence, a request) asked for."""
    return command_id(session_id, "pause", cause)


def end_id(session_id: str, reason: str) -> str:
    """A lesson ends once, for one reason."""
    return command_id(session_id, "end", reason)
