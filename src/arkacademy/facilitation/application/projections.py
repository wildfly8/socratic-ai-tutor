"""What the class publishes and what the teacher sees (specs/011-facilitation contracts/class-events.md, contracts/teacher-console-api.md).

Pure functions of the state and of events: the console's view (roster with nickname, presence and eligibility; each room's floor, mode and
Lumi's state; the plan position; the alerts), and the payload of a group-practice row (only from a `ChildCredited`, so only for a `Known`
attribution at or above `τ`, `independent = false`, grade at most `Doubtful`). The view shows no transcript, no progress and no household
datum (FAC-D13, FAC-I5): nothing here reads a ledger value or a heard utterance's text.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from arkacademy.facilitation.domain import ChildCredited, ClassSession, FloorKind, eligible


def console_view(state: ClassSession, *, now: datetime, alerts: tuple[dict[str, Any], ...] = (),
                 runner_heartbeat_at: datetime | None = None, facilitator_lost_after_s: int = 15) -> dict[str, Any]:
    """The teacher's view of the class. `facilitator_lost` is true when the runner's heartbeat is older than `R` seconds (FAC-P4 S-P4.5)."""
    phase = state.phase
    rooms = {}
    for room_id, r in sorted(state.rooms.items()):
        rooms[room_id] = {
            "mode": r.mode.value, "floor": r.floor.kind.value, "floor_holder": r.floor.ref if r.floor.kind is FloorKind.CHILD else None,
            "lumi_speaking": r.floor.kind is FloorKind.LUMI, "members": sorted(r.members),
            "ladder_rung": None if r.ladder is None else r.ladder.rung,
            "held": r.hold is not None, "owed_safe_response": r.safe_pending is not None,
        }
    lost = runner_heartbeat_at is None or (now - runner_heartbeat_at).total_seconds() > facilitator_lost_after_s
    return {
        "class_id": state.class_id, "status": state.status.value, "epoch": state.epoch,
        "phase": {"id": phase.phase_id, "kind": phase.kind.value, "index": state.cursor, "of": len(state.plan.phases)},
        "roster": [{"participant": p, "nickname": m.nickname.reveal(), "present": m.facets.present, "eligible": eligible(state, p)}
                   for p, m in sorted(state.participants.items())],
        "rooms": rooms, "alerts": list(alerts), "facilitator_lost": lost, "version": state.version,
    }


def practice_payload(event: ChildCredited, state: ClassSession, text: str | None) -> dict[str, Any]:
    """`GroupPracticeObserved@v1` for one credit: with its attribution and the threshold it was judged under; never mastery."""
    return {
        "type": "GroupPracticeObserved@v1", "child_id": event.participant, "class_id": state.class_id, "utterance_id": event.utterance,
        "redacted_text": text, "attribution": {"source": event.attribution.source.value, "confidence": event.attribution.confidence},
        "tau": event.tau, "independent": False, "grade_at_most": "Doubtful",
        "plan_ref": {"plan_id": state.plan_ref.plan_id, "version": state.plan_ref.version}, "phase": state.phase.phase_id,
    }
