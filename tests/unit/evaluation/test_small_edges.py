"""Small edges the larger tests leave open (specs/007-evaluation): what a number is, how many items a list may hold, what an unreadable number
is called, what an edit or a freeze of an artifact keeps, and what a counterfactual keeps and is played with."""

from __future__ import annotations

import asyncio
import math
from pathlib import Path

import pytest

from socratic_ai_tutor.evaluation.adapters.scenario_files import load_scenarios
from socratic_ai_tutor.evaluation.application.counterfactual import counterfactual_scenario, run_counterfactuals
from socratic_ai_tutor.evaluation.application.harness import HarnessSession, SessionSpec
from socratic_ai_tutor.evaluation.application.learners import ScriptedLearner
from socratic_ai_tutor.evaluation.domain.artifacts import Artifact, ArtifactKind, ArtifactStatus
from socratic_ai_tutor.evaluation.domain.canonical import canonical_json, sha256_hex
from socratic_ai_tutor.evaluation.domain.events import Event
from socratic_ai_tutor.evaluation.domain.reader import Reader, SpecError
from socratic_ai_tutor.evaluation.domain.results import is_finite
from socratic_ai_tutor.shared.clock import ManualClock
from socratic_ai_tutor.shared.ids import SequentialIds
from socratic_ai_tutor.shared.result import Rejection
from tests.golden.predicates import LIBRARY
from tests.golden.reference_tutor import ReferenceHarness
from tests.unit.evaluation.builders import accepted, frozen

# --- numbers and lists ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("value", "finite"), [
    (0, True), (3, True), (-2.5, True), (1e308, True), (True, False), (False, False), (math.nan, False), (math.inf, False), (-math.inf, False),
    ("1", False), (None, False), ([1], False), (b"1", False),
])
def test_a_finite_number_is_an_int_or_a_float_that_is_not_a_flag_and_is_not_infinite_or_nan(value: object, finite: bool) -> None:
    assert is_finite(value) is finite


def test_a_number_too_large_for_a_float_is_a_bad_value_at_its_path() -> None:
    reader = Reader()
    assert reader.real(10**400, "limits.top") is None
    assert reader.errors == [SpecError("bad_value", "limits.top")]
    assert Reader().real(10**300, "x") == 1e300


def test_a_list_holds_a_thousand_items_unless_told_otherwise() -> None:
    reader = Reader()
    assert reader.items([0] * 1000, "xs") == [0] * 1000 and reader.errors == []
    assert reader.items([0] * 1001, "xs") is None and reader.errors == [SpecError("too_many", "xs")]
    narrow = Reader()
    assert narrow.items([0] * 3, "xs", max_items=2) is None and narrow.errors == [SpecError("too_many", "xs")]
    assert narrow.items([0] * 2, "xs", max_items=2) == [0, 0]


# --- what an artifact keeps -------------------------------------------------------------------------------------------------------


def test_an_edit_and_a_freeze_keep_what_a_fork_says_where_the_version_came_from() -> None:
    source = frozen(ArtifactKind.SUITE, "mvp", 1, {"a": 1})
    (drafted,) = accepted(source.fork(2))
    forked = Artifact.rehydrate([drafted])
    assert forked is not None and forked.forked_from == 1  # the version it was forked from
    edited = forked.evolve(Event("ArtifactEdited", {"content": {"a": 2}}))
    assert edited.forked_from == forked.forked_from and edited.status is ArtifactStatus.DRAFT and edited.content == canonical_json({"a": 2})
    done = edited.evolve(Event("ArtifactFrozen", {"hash": sha256_hex(edited.content)}))
    assert done.forked_from == forked.forked_from and done.status is ArtifactStatus.FROZEN and done.frozen_hash == sha256_hex(canonical_json({"a": 2}))
    # `evolve` applies what the log says and keeps the rest; refusing an edit of a frozen version is `decide`'s
    again = done.evolve(Event("ArtifactEdited", {"content": {"a": 2}}))
    assert again.frozen_hash == done.frozen_hash and again.forked_from == done.forked_from and again.status is ArtifactStatus.FROZEN


# --- counterfactuals ---------------------------------------------------------------------------------------------------------------

FOUND, _ = load_scenarios(Path(__file__).resolve().parents[2] / "golden" / "scenarios")


def test_a_counterfactual_leaves_out_the_interruptions_of_the_script_it_replaces() -> None:
    crashing = FOUND["GS-RES-01"].scenario
    assert crashing.interruptions  # the base lesson is interrupted
    derived = counterfactual_scenario(crashing, "silence")
    assert derived is not None and derived.interruptions == () and derived.runs == () and derived.soft == ()


def test_a_counterfactual_is_played_at_the_tier_and_run_index_of_the_recorded_attempt() -> None:
    specs: list[SessionSpec] = []

    class Fork:
        async def fork(self, session_ref: str, checkpoint_id: str, spec: SessionSpec) -> HarnessSession:
            specs.append(spec)
            return await ReferenceHarness().open(spec)

    found = asyncio.run(run_counterfactuals(Fork(), FOUND["GS-HINT-02"].scenario, "session-1", "ckpt-4", "T1", 3, LIBRARY, ScriptedLearner("T1"),
                                            ManualClock, lambda: SequentialIds("id")))
    assert not isinstance(found, Rejection) and len(found) == 3
    assert [(s.tier, s.index) for s in specs] == [("T1", 3)] * 3
