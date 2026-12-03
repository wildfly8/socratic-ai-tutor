"""What the progress context conforms to, as published by the contexts it conforms to (specs/002-learner-progress T036, T040,
LRN-2026-11-29; specs/003-curriculum contracts/curriculum-api.md, CUR-Q7; specs/004-family contracts/gate-port.md).

`ItemRef` is `003`'s class (progress conforms: it keeps its progress per curriculum item), the words' labels for the guardian's text
are read through `003`'s `WordLabels`, the gate token is `004`'s and the statuses it carries are the ones the drop reasons know, and
the two `ProgressView` types, each in its own context's language, meet in one conversion that `progress.contracts` offers."""

from __future__ import annotations

import dataclasses
import typing
from datetime import UTC, datetime

import pytest

from socratic_ai_tutor.curriculum import contracts as curriculum
from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.family.domain.child_gate import Consent
from socratic_ai_tutor.progress import contracts as progress
from socratic_ai_tutor.progress.application import ports as progress_ports
from socratic_ai_tutor.progress.application.reports import ReportService
from socratic_ai_tutor.progress.contracts import ProgressView, WordProgress

WHEN = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)


def word(item_id: str, state: str = "Introduced", version: int = 1) -> WordProgress:
    return WordProgress(item_id, version, state, 1, WHEN, WHEN)  # type: ignore[arg-type]


def test_item_ref_is_the_curriculums_own_class_and_progress_has_no_copy_of_it() -> None:
    assert progress.ItemRef is curriculum.ItemRef
    assert [f.name for f in dataclasses.fields(curriculum.ItemRef)] == ["item_id", "version"]
    assert curriculum.ItemRef("w-brave", 2) == progress.ItemRef("w-brave", 2)


def test_the_word_labels_port_is_the_curriculums_and_progress_keeps_no_stand_in() -> None:
    assert not hasattr(progress_ports, "WordLabels")
    assert typing.get_type_hints(ReportService.__init__)["labels"] is curriculum.WordLabels


def test_no_stand_in_of_the_child_gate_is_left_in_the_ports() -> None:
    for name in ("ConsentStatus", "ChildGate"):
        assert not hasattr(progress_ports, name), f"{name} still stands in for `004-family`"
    assert progress_ports.GateToken is GateToken  # not a copy: `004`'s own class
    assert typing.get_type_hints(progress_ports.ProgressTransaction)["token"] is GateToken


def test_the_statuses_the_drop_reasons_know_are_the_consent_statuses_of_the_gate() -> None:
    """`GateToken.consent_status` is the gate's `Consent` value: if `004` adds one, a drop reason has to be decided for it."""
    statuses = {c.value for c in Consent}
    assert statuses == {"none", "granted", "revoked", "deleted"}
    reasons = {status: progress_ports.drop_reason(GateToken(status == "granted", frozenset({"core"}), 1, consent_status=status))
               for status in statuses}
    assert reasons == {"granted": None, "none": "no_consent", "revoked": "consent_revoked", "deleted": "consent_deleted"}
    assert Consent.DELETED.value == progress_ports.DELETED


# --- the two ProgressView types -------------------------------------------------------------------------------------------------


def test_the_two_progress_views_are_two_types_and_each_keeps_its_own_fields() -> None:
    assert progress.ProgressView is not curriculum.ProgressView
    assert [f.name for f in dataclasses.fields(progress.ProgressView)] == ["learner_id", "words"]
    assert [f.name for f in dataclasses.fields(curriculum.ProgressView)] == ["completed_plans", "introduced_items"]


def test_a_progress_view_becomes_what_next_plan_takes_with_the_items_it_has_met_and_the_plans_the_caller_names() -> None:
    view = ProgressView("child-synthetic-1", (word("w-brave", "Mastered"), word("w-kind", "Practicing", 3), word("w-apple")))
    converted = view.for_curriculum({"plan-1"})
    assert converted == curriculum.ProgressView(frozenset({"plan-1"}), frozenset({"w-brave", "w-kind", "w-apple"}))
    assert type(converted) is curriculum.ProgressView
    assert isinstance(converted.completed_plans, frozenset) and isinstance(converted.introduced_items, frozenset)


def test_progress_does_not_know_plans_so_without_the_callers_plans_none_is_completed() -> None:
    view = ProgressView("child-synthetic-1", (word("w-brave"),))
    assert view.for_curriculum() == curriculum.ProgressView(frozenset(), frozenset({"w-brave"}))
    assert view.for_curriculum(()) == view.for_curriculum()


def test_a_learner_with_no_words_converts_to_nothing_introduced() -> None:
    assert ProgressView("child-synthetic-1", ()).for_curriculum(["plan-1", "plan-1"]) == curriculum.ProgressView(
        frozenset({"plan-1"}), frozenset())


@pytest.mark.parametrize("plans", [["plan-1"], ("plan-1", "plan-2"), {"plan-3"}, frozenset({"plan-1"})])
def test_any_collection_of_plan_ids_will_do_and_the_conversion_leaves_the_view_alone(plans) -> None:
    view = ProgressView("child-synthetic-1", (word("w-brave"),))
    before = dataclasses.replace(view)
    assert view.for_curriculum(plans).completed_plans == frozenset(plans)
    assert view == before and view.words == (word("w-brave"),)


def test_the_conversion_carries_ids_and_nothing_about_the_child() -> None:
    """`curriculum.contracts.ProgressView` is "ids only, no child data": no learner id, no times, no states cross."""
    view = ProgressView("child-synthetic-1", (word("w-brave", "Mastered"),))
    converted = view.for_curriculum({"plan-1"})
    assert "child-synthetic-1" not in repr(converted) and "Mastered" not in repr(converted)
    assert all(isinstance(item, str) for item in converted.introduced_items | converted.completed_plans)
