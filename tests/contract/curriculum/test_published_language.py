"""What `curriculum.contracts` offers the other contexts, by name (contracts/curriculum-api.md): the types and ports they import."""

from __future__ import annotations

import dataclasses
import inspect

import socratic_ai_tutor.curriculum.contracts as contracts
from socratic_ai_tutor.curriculum.contracts import ItemRef, WordLabels


def test_the_contracts_name_what_the_progress_and_tutoring_contexts_import() -> None:
    for name in ("ItemRef", "PlanRef", "LeakSpec", "PublishedPlan", "PublishedItem", "Asset", "CurriculumPort", "Retrieval",
                 "AssessmentPort", "WordLabels", "NoPlan", "UnknownItem", "ProgressView", "leaks"):
        assert name in contracts.__all__ and hasattr(contracts, name), name
    assert sorted(contracts.__all__) == sorted(set(contracts.__all__))


def test_an_item_ref_is_an_item_id_and_a_version_and_is_immutable_and_hashable() -> None:
    assert [f.name for f in dataclasses.fields(ItemRef)] == ["item_id", "version"]
    ref = ItemRef("w-brave", 1)
    assert ref == ItemRef("w-brave", 1) and len({ref, ItemRef("w-brave", 1), ItemRef("w-brave", 2)}) == 2
    assert dataclasses.is_dataclass(ref) and ref.__dataclass_params__.frozen  # type: ignore[attr-defined]


def test_the_word_labels_port_is_the_async_one_the_progress_context_declares() -> None:
    method = WordLabels.labels
    assert inspect.iscoroutinefunction(method)
    assert list(inspect.signature(method).parameters) == ["self", "item_ids"]
    assert WordLabels.__module__ == "socratic_ai_tutor.curriculum.contracts.ports"
