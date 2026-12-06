"""Held-out confinement: which claims an enrolled learner's sessions must not teach or state (specs/008-outcomes invariant OUT-P1).

`held_out_claims` is S1 of OUT-P1: the claims of the held-out set U until the delayed test is complete, plus those of the taught set T
once the learner's delay window is open. It is a function of the learner's enrollment, read in the session's start transaction (the
assembler then freezes it into the session as `heldOut`, S2); nothing is cached. A learner who is not in the pilot, has withdrawn or has
completed the delayed test has no held-out claims: confinement ends with the study (OUT-D16). The claims are the protocol's `ClaimPin`s as
it pinned them (the application hands them out as `003`'s `ClaimRef`s, `application/refs.py`); the assembler compares them with the claims
of a plan by inquiry id and claim id.

`lessons_to_end` is S3: the open sessions of the learner that do not conceal every taught claim, which the delay-window job ends
(`EndSession(ProtocolWindow)`) before the window opens. S3 as first written named the sessions whose *plan* holds a taught claim; but
concealment is lexical and covers a session's plan claims and its frozen `heldOut`, so a session whose plan lacks a taught claim and
whose `heldOut` does not hold it could still state one. A session that conceals all of T (every session started once the window is open)
is safe; every other open session is ended (OUT-D22, a strengthening).
"""

from __future__ import annotations

from collections.abc import Iterable

from .claims import ClaimKey, ClaimPin
from .enrollment import Enrollment, EnrollmentStatus
from .exposure import SessionFact
from .protocol import ProtocolContent


def held_out_claims(content: ProtocolContent, enrollment: Enrollment | None) -> frozenset[ClaimPin]:
    if enrollment is None or enrollment.status is not EnrollmentStatus.ACTIVE:
        return frozenset()
    claims = {claim.ref for claim in content.item_sets.held_out(enrollment.arm)}
    if enrollment.window_opened_at is not None:
        claims |= {claim.ref for claim in content.item_sets.taught(enrollment.arm)}
    return frozenset(claims)


def lessons_to_end(open_sessions: Iterable[SessionFact], taught: Iterable[ClaimPin]) -> tuple[str, ...]:
    """The ids of the open sessions that do not conceal every taught claim (a session that conceals them all cannot plan or state one)."""
    taught_keys = {ClaimKey.of(ref) for ref in taught}
    return tuple(sorted(s.session_id for s in open_sessions if s.closed_at is None and not taught_keys <= s.concealed))
