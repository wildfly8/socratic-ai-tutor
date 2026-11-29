"""Held-out confinement: which words an enrolled child's lessons must not meet (specs/008-outcomes invariant OUT-P1).

`held_out_words` is S1 of OUT-P1: the held-out set U until the delayed test is complete, plus the taught set T once the child's
delay window is open. It is a function of the child's enrollment, read in the lesson's start transaction (the assembler then
freezes it into the session as `heldOut`, S2); nothing is cached. A child who is not in the pilot, has withdrawn or has completed
the delayed test has no held-out words: confinement ends with the study (OUT-D16).

`lessons_to_end` is S3: the open lessons of the child that do not conceal every taught word, which the delay-window job ends
(`EndSession(ProtocolWindow)`) before the window opens. S3 as first written named the lessons whose *plan* holds a taught word; but
concealment is lexical and covers a lesson's plan words and its frozen `heldOut`, so a lesson whose plan lacks a taught word and whose
`heldOut` does not hold it could still say one. A lesson that conceals all of T (every lesson started once the window is open) is safe;
every other open lesson is ended (OUT-D22, a strengthening).
"""

from __future__ import annotations

from collections.abc import Iterable

from .enrollment import Enrollment, EnrollmentStatus
from .exposure import SessionFact
from .protocol import ProtocolContent
from .words import WordRef


def held_out_words(content: ProtocolContent, enrollment: Enrollment | None) -> frozenset[WordRef]:
    if enrollment is None or enrollment.status is not EnrollmentStatus.ACTIVE:
        return frozenset()
    words = set(content.word_sets.held_out(enrollment.arm))
    if enrollment.window_opened_at is not None:
        words |= set(content.word_sets.taught(enrollment.arm))
    return frozenset(words)


def lessons_to_end(open_sessions: Iterable[SessionFact], taught: Iterable[WordRef]) -> tuple[str, ...]:
    """The ids of the open lessons that do not conceal every taught word (a lesson that conceals them all cannot say or plan one)."""
    taught_ids = {word.item_id for word in taught}
    return tuple(sorted(s.session_id for s in open_sessions if s.closed_at is None and not taught_ids <= s.concealed))
