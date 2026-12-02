"""The envelope and the policy (specs/011-facilitation data-model.md §6): `envelope(s, room)` is the ordered set of moves the
aggregate allows now; the first choice is the policy's; `decide(CommitMove)` validates what the runner commits against it.

A model never picks a move; it words an `Invite`, `PromptRoom` or `PraiseGroup` where the plan allows realization, and everything
else is a pre-approved text (FAC-D2). The first rule that applies fires. Two amendments of the build (FAC-D25): the pending group
safe response is rule E0, before E1, because the room is in `SafetyHold` when it is owed (E1 would silence it); and `HandBack`
(E9) is appended to every non-empty envelope of a `Live` room, so that it is never empty (FAC-P2 S-P2.1).
"""

from __future__ import annotations

from dataclasses import dataclass

from .plan import PhaseKind, TurnPattern
from .state import ClassSession, eligible, invitable, next_invitee
from .values import (
    ADDRESSED_KINDS,
    ClassStatus,
    FloorKind,
    Known,
    MoveKind,
    NicknameRef,
    OwnUtterance,
    PlanItem,
    Ref,
    RoomMode,
    SpeakerKind,
)


@dataclass(frozen=True)
class Choice:
    """One allowed move: its kind, the pre-approved plan move that is its text or its fallback, the addressee and the references
    the commit must carry."""

    kind: MoveKind
    move_ref: str
    addressee: str | None = None
    refs: tuple[Ref, ...] = ()


def _choice(s: ClassSession, kind: MoveKind, addressee: str | None = None, refs: tuple[Ref, ...] = ()) -> Choice | None:
    move = s.plan.of_kind(s.cursor, kind)
    return None if move is None else Choice(kind, move.move_id, addressee, refs)


def _invite(s: ClassSession, p: str) -> Choice | None:
    return _choice(s, MoveKind.INVITE, p, (NicknameRef(p),))


def _echo(s: ClassSession, room: str) -> tuple[Choice, ...]:
    r = s.rooms[room]
    if r.echo_due is None or not any(m.kind is MoveKind.ECHO_CHILD for m in s.phase.moves):
        return ()
    p, u = r.echo_due
    heard = s.heard.get(u)
    if not (eligible(s, p) and heard is not None and isinstance(heard.attribution, Known) and heard.attribution.participant == p
            and heard.attribution.confidence >= s.plan.params.tau and heard.kind is SpeakerKind.CHILD):
        return ()
    found = (_choice(s, MoveKind.ECHO_CHILD, p, (NicknameRef(p), OwnUtterance(p, u))), _choice(s, MoveKind.PROMPT_ROOM))
    return tuple(c for c in found if c is not None)


def _script(s: ClassSession, room: str) -> Choice | None:
    phase = s.phase
    if phase.script:
        move_id = phase.script[s.rooms[room].script_pos % len(phase.script)]
        move = next((m for m in phase.moves if m.move_id == move_id), None)
        if move is not None:
            return Choice(move.kind, move.move_id)
    return _choice(s, MoveKind.WAIT_CUE)


def _rules(s: ClassSession, room: str) -> tuple[Choice | None, ...]:
    r = s.rooms[room]
    plan = s.plan
    if s.status is ClassStatus.CLOSING:  # E3
        said = r.recent[-1] if r.recent else None
        return (_choice(s, MoveKind.GOODBYE if said in (MoveKind.WRAP_UP, MoveKind.GOODBYE) else MoveKind.WRAP_UP),)
    if r.ladder is not None and not r.ladder.said:  # E4
        rung = min(r.ladder.rung, len(plan.ladder))
        move = plan.ladder[rung - 1]
        return (Choice(move.kind, move.move_id),)
    if r.directed is not None and invitable(s, room, r.directed):  # the teacher asked for an invitation
        return (_invite(s, r.directed),)
    if r.intro_due:  # E5
        return (_choice(s, MoveKind.PHASE_INTRO),)
    if r.cue_due:
        return (_choice(s, MoveKind.RESUME_CUE),)
    echo = _echo(s, room)  # E6
    if echo:
        return echo
    if s.phase.turn_pattern is TurnPattern.ROUND_ROBIN and s.phase.kind is not PhaseKind.CLOSE:  # E7
        who = next_invitee(s, room)
        if who is not None:
            return (_invite(s, who),)
    return (_script(s, room),)  # E8


def envelope(s: ClassSession, room: str) -> tuple[Choice, ...]:
    """The moves allowed in `room` now, the policy's choice first; empty when the facilitator must be silent (E1)."""
    r = s.rooms.get(room)
    if r is None or s.status not in (ClassStatus.RUNNING, ClassStatus.CLOSING):
        return ()
    if r.safe_pending is not None:  # E0
        return (Choice(MoveKind.SAFE_RESPONSE, r.safe_pending),) if r.floor.kind is FloorKind.FREE else ()
    if r.mode is not RoomMode.LIVE or r.floor.kind is not FloorKind.FREE:  # E1
        return ()
    out: list[Choice] = []
    for choice in _rules(s, room):
        if choice is not None and choice not in out:
            out.append(choice)
    hand_back = s.plan.ladder[-1]  # E9
    last = Choice(MoveKind.HAND_BACK, hand_back.move_id)
    if last not in out:
        out.append(last)
    return tuple(out)


def policy(s: ClassSession, room: str) -> Choice | None:
    """The deterministic policy: the first move of the envelope, or None when the envelope is empty."""
    allowed = envelope(s, room)
    return allowed[0] if allowed else None


def refs_problem(s: ClassSession, room: str, kind: MoveKind, addressee: str | None, refs: tuple[Ref, ...], choice: Choice) -> str | None:
    """Why `refs` is not what a move of `kind` may carry (FAC-I5 S3), or None: plan items of the phase only, and for a move with an
    addressee that addressee's nickname; an own utterance only in an `EchoChild`, only the one the envelope offers (`_echo` has tested
    that the addressee is eligible and was heard aloud as `Known` at or above `τ`)."""
    items = set(s.phase.items)
    nicknames = [r for r in refs if isinstance(r, NicknameRef)]
    own = [r for r in refs if isinstance(r, OwnUtterance)]
    for ref in refs:
        if isinstance(ref, PlanItem):
            if ref.item_id not in items:
                return "unknown_ref"
        elif isinstance(ref, NicknameRef):
            if kind not in ADDRESSED_KINDS or ref.participant != addressee:
                return "ref_not_allowed"
        elif isinstance(ref, OwnUtterance):
            if kind is not MoveKind.ECHO_CHILD or ref.participant != addressee:
                return "ref_not_allowed"
        else:
            return "ref_not_allowed"
    if kind in ADDRESSED_KINDS and (len(nicknames) != 1 or nicknames[0].participant != addressee):
        return "ref_missing"
    if kind is MoveKind.ECHO_CHILD and (len(own) != 1 or own[0] not in choice.refs):
        return "ref_missing"
    return None
