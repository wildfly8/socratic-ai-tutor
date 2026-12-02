"""The group plan's contract with its neighbours (specs/003-curriculum contracts/facilitation-moves.md; specs/005-safety contracts/group-scripts.md).

`003` names `005`'s five group scripts by id and never authors them; the two lists must agree. `well_formed` is the one function that `Publish` and
`011`'s `OpenClass` run, over the published language; a published seed plan is accepted by it. The seed catalog's texts are those of the contract file.
"""

from __future__ import annotations

import re
from pathlib import Path

from arkacademy.curriculum.contracts import GROUP_SAFE_SCRIPT_IDS, ActivityKind, MoveKind, PublishedGroupPlan, well_formed
from arkacademy.curriculum.domain.group import group_view
from arkacademy.curriculum.domain.group_seed import SEED_MOVES, seed_group_plan
from arkacademy.safety.domain.group_scripts import GROUP_SCRIPT_IDS

SPECS = Path(__file__).resolve().parents[3] / "specs" / "003-curriculum" / "contracts" / "facilitation-moves.md"


def test_the_group_scripts_003_names_are_the_five_of_005() -> None:
    assert GROUP_SAFE_SCRIPT_IDS == GROUP_SCRIPT_IDS


def test_the_published_language_is_importable_from_the_contracts_package_and_the_seed_plans_are_accepted_by_the_shared_check() -> None:
    for twin in "AB":
        plan = group_view(seed_group_plan(twin), plan_id=f"seed-group-{twin.lower()}", version=1)
        assert isinstance(plan, PublishedGroupPlan) and well_formed(plan) == []


def test_the_seed_catalog_is_the_one_of_the_contract_file_text_for_text() -> None:
    document = SPECS.read_text(encoding="utf-8")
    rows = {m.group(1): (m.group(2), m.group(3), m.group(4)) for m in re.finditer(r'^\| `(mv\.[a-z.]+)` \| ([^|]+) \| "([^"]*)" \| "([^"]*)" \|', document, re.M)}
    assert len(rows) >= 21
    by_id = {move_id: (kind, ko, en) for move_id, kind, ko, en, _, _ in SEED_MOVES}
    for move_id, (kind, ko, en) in rows.items():
        assert by_id[move_id][1:] == (ko, en), move_id  # the seed says what the contract's table says
        assert by_id[move_id][0].value in kind.replace(" (song)", ""), move_id
    assert set(by_id) - set(rows) == {"mv.phase.next", "mv.phase.close"}  # the two phase introductions this build added (CUR-D21 needs one per phase)


def test_the_kinds_and_activities_are_those_of_the_contract() -> None:
    assert [k.value for k in MoveKind] == [
        "PhaseIntro", "PromptRoom", "CallAndResponse", "PairPrompt", "HandSignal", "PraiseGroup", "Invite", "ReleaseTurn", "EchoChild", "WaitCue",
        "ResumeCue", "ReAnchor", "HandBack", "WrapUp", "Goodbye"]
    assert [a.value for a in ActivityKind] == ["call_and_response", "pair_prompt", "hand_signal", "song"]
