"""The context in which authored content is pre-approved as a template (specs/005-safety SAF-D23, SAF-D27; `003` CUR-D21).

A facilitation move may hold a slot (`{word}`, `{nickname}`, `{own}`) that is filled before anything is spoken, so its text is a template. A
template is pre-approved as a whole text, in a room that names no child, with the content-only permit (the text is authored content, not a
child's words) and with its slots allowed to pass the speakable check. The realized text is a different text and is checked live
(`room-addressing` included): this context never lets a literal slot through live."""

from __future__ import annotations

from .guard import GuardContext
from .permit import ContentOnlyPermit
from .room import RoomGuardContext, Unattributed

__all__ = ["template_context"]


def template_context(language: str) -> GuardContext:
    room = RoomGuardContext(Unattributed("UnknownSpeaker"), (ContentOnlyPermit(),), slots_allowed=True)
    return GuardContext(language=language, room=room)
