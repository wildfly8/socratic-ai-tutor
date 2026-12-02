"""The published language of group activity plans and the one structural check of them (specs/003-curriculum
contracts/facilitation-moves.md; CUR-D20, CUR-D21, CUR-D23, CUR-D24, FR-CUR-10, FR-CUR-13).

The dataclasses and `well_formed` are the domain's pure module `domain/group_published.py`, re-exported here: `011-facilitation` imports
them from `curriculum.contracts` and calls `well_formed(plan)` on what it read, the same function `Publish` runs on a plan's content. This
module adds what only a consumer meets: the two typed failures of reading a plan and the `GroupPlanPort` it calls. The standard library, the
shared kernel and the domain's pure values only."""

from __future__ import annotations

from typing import Protocol

from ..domain.group_published import (
    ACTIVITY_KINDS,
    GROUP_SAFE_SCRIPT_IDS,
    LADDER_RUNG_KINDS,
    NICKNAME_KINDS,
    OWN_WORDS_KINDS,
    ActivityKind,
    FacilitationMove,
    GroupPlanParams,
    MoveKind,
    MoveText,
    PersonaLines,
    Phase,
    PhaseKind,
    PhaseMode,
    Problem,
    PublishedGroupPlan,
    TeacherGuideRef,
    TurnPattern,
    slots_of,
    well_formed,
    words,
)
from ..domain.item import ItemRef

__all__ = [
    "ACTIVITY_KINDS", "GROUP_SAFE_SCRIPT_IDS", "LADDER_RUNG_KINDS", "NICKNAME_KINDS", "OWN_WORDS_KINDS", "ActivityKind", "DraftTextRefused",
    "FacilitationMove", "GroupPlanParams", "GroupPlanPort", "ItemRef", "MoveKind", "MoveText", "PersonaLines", "Phase", "PhaseKind",
    "PhaseMode", "Problem", "PublishedGroupPlan", "TeacherGuideRef", "TurnPattern", "UnknownGroupPlan", "slots_of", "well_formed", "words",
]


class UnknownGroupPlan(Exception):
    """The reference names no published group plan version (or one whose content hash is another's). Carries no content."""


class DraftTextRefused(Exception):
    """A production profile refuses to load a published group plan that holds a draft text (CUR-D25, FR-CUR-14; the mechanism of `004`
    FAM-D22). `count` is how many texts carry the mark; the message never quotes one."""

    def __init__(self, count: int) -> None:
        super().__init__(f"the plan holds {count} draft texts")
        self.count = count


class GroupPlanPort(Protocol):
    """What `011` calls (specs/011-facilitation contracts/ports.md `GroupPlanPort`)."""

    def published_plan(self, plan_id: str, version: int, content_hash: str) -> PublishedGroupPlan: ...

    def next_plan(self, course_id: str, roster_size: int) -> PublishedGroupPlan | None: ...
