"""The authoring format and its import as drafts (003-curriculum CUR-D7, CUR-D4, FR-CUR-6, CUR-I1, CUR-I2).

The fixtures in `tests/fixtures/curriculum/content` are a small invented course: four words (the spec's examples) in two
plans, one prerequisite. No child data.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from arkacademy.curriculum.adapters.content_files import (
    ContentError,
    build_course,
    build_item,
    build_plan,
    import_documents,
    read_documents,
)
from arkacademy.curriculum.adapters.yaml_lite import load
from arkacademy.curriculum.contracts.types import ItemRef, ProgressView
from arkacademy.curriculum.domain.plan import Status, completeness
from tests.integration.curriculum.rig import Rig

CONTENT = Path(__file__).resolve().parents[2] / "fixtures" / "curriculum" / "content"


def documents(*names: str) -> list[tuple[str, object]]:
    return [(path.name, load(path.read_text(encoding="utf-8"))) for path in sorted(CONTENT.rglob("*.yaml"))
            if not names or path.name in names]


def importable() -> list[tuple[str, object]]:
    return [d for d in documents() if d[0] != "cyclic.yaml"]


def imported(rig: Rig | None = None):
    rig = rig or Rig()
    return rig, import_documents(importable(), rig.catalog, rig.workflow, rig.courses)


@pytest.mark.invariant("CUR-I2", "integration")
def test_the_seed_course_imports_as_drafts_and_every_plan_publishes_after_review() -> None:
    rig, report = imported()
    assert report.errors == [] and sorted(report.created) == [("plan-1", 1), ("plan-2", 1)] and report.courses == ["course-1"]
    assert all(v.status is Status.DRAFT for v in rig.catalog.all_versions())
    for plan_id in ("plan-1", "plan-2"):
        assert completeness(rig.catalog.get(plan_id, 1).content) == []  # the imported lesson is complete as written
        rig.approve_all(plan_id, 1)
        assert rig.workflow.submit(plan_id, 1).status is Status.IN_REVIEW
        assert rig.workflow.publish(plan_id, 1).status is Status.PUBLISHED
    plan = rig.reader.next_plan("course-1", ProgressView())
    assert plan.ref.plan_id == "plan-1" and [s.kind for s in plan.steps][:3] == ["narrate", "elicit", "ask_open"]
    (banana,) = rig.reader.items([ItemRef("w-banana", 1)])
    assert banana.leak_spec.transliterations == ("바나나",) and banana.word_set == "A"
    assert {a.item_ref.item_id for a in rig.reader.assessment_assets("A")} == {"w-brave", "w-banana"}


def test_importing_again_changes_nothing_and_a_changed_draft_is_edited_in_place() -> None:
    rig, first = imported()
    again = import_documents(importable(), rig.catalog, rig.workflow, rig.courses)
    assert again.created == [] and sorted(again.unchanged) == ["plan-1", "plan-2"] and again.errors == []
    changed = [(name, {**doc, "recap": "A new recap. Well done!"}) if name == "plan-1.yaml" else (name, doc)
               for name, doc in importable()]
    report = import_documents(changed, rig.catalog, rig.workflow, rig.courses)
    assert report.created == [("plan-1", 1)] and len(rig.catalog.versions("plan-1")) == 1
    assert rig.catalog.get("plan-1", 1).content.asset("plan-1.recap").content == "A new recap. Well done!"


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_changed_source_never_alters_a_published_lesson_it_becomes_a_new_draft_version() -> None:
    rig, _ = imported()
    rig.approve_all("plan-1", 1)
    rig.workflow.submit("plan-1", 1)
    published = rig.workflow.publish("plan-1", 1)
    changed = [(name, {**doc, "recap": "A new recap. Well done!"}) if name == "plan-1.yaml" else (name, doc)
               for name, doc in importable()]
    report = import_documents(changed, rig.catalog, rig.workflow, rig.courses)
    assert report.created == [("plan-1", 2)] and report.errors == []
    assert rig.catalog.get("plan-1", 1) == published and rig.catalog.get("plan-1", 2).status is Status.DRAFT


def test_a_plan_in_review_is_left_alone_and_reported() -> None:
    rig, _ = imported()
    rig.workflow.submit("plan-1", 1)
    changed = [(name, {**doc, "recap": "A new recap. Well done!"}) if name == "plan-1.yaml" else (name, doc)
               for name, doc in importable()]
    report = import_documents(changed, rig.catalog, rig.workflow, rig.courses)
    assert report.errors == ["plan-1.yaml: plan plan-1 version 1 is in review; send it back first"]
    assert rig.catalog.get("plan-1", 1).status is Status.IN_REVIEW


@pytest.mark.invariant("CUR-I1", "integration")
def test_a_course_file_whose_prerequisites_make_a_cycle_is_refused_and_nothing_of_it_is_kept() -> None:
    rig = Rig()
    report = import_documents(documents("cyclic.yaml"), rig.catalog, rig.workflow, rig.courses)
    assert report.courses == [] and rig.courses.get("course-cyclic") is None
    assert report.errors == ["cyclic.yaml.prerequisites[1]: cycle: that prerequisite would make a cycle"]
    with pytest.raises(ContentError, match=r"^cyclic\.yaml\.prerequisites\[1\]: cycle: that prerequisite would make a cycle$"):
        build_course(documents("cyclic.yaml")[0][1], "cyclic.yaml")


@pytest.mark.invariant("CUR-I1", "integration")
def test_a_course_file_that_breaks_the_order_or_names_an_unknown_word_is_refused() -> None:
    base = dict(documents("course-1.yaml")[0][1])
    backwards = {**base, "prerequisites": [["w-banana", "w-brave"]]}
    unknown = {**base, "prerequisites": [["w-brave", "w-ghost"]]}
    twice = {**base, "plans": base["plans"] + [{"plan": "plan-1", "introduces": []}]}
    for document, reason in ((backwards, "order"), (unknown, "unknown_word"), (twice, "plan_exists")):
        with pytest.raises(ContentError, match=reason):
            build_course(document, "c.yaml")
    assert build_course(base, "c.yaml").prerequisites == frozenset({("w-brave", "w-banana")})


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"item": None}, "w-brave.yaml.item: is required"),
        ({"word": 5}, "w-brave.yaml.word: has the wrong type"),
        ({"version": True}, "w-brave.yaml.version: has the wrong type"),
        ({"variants": [1]}, "w-brave.yaml.variants: is a list of texts"),
        ({"age_band": [5]}, "w-brave.yaml.age_band: is two ages"),
        ({"age_band": [5, "x"]}, "w-brave.yaml.age_band: is two ages"),
        ({"age_band": [2, 5]}, "w-brave.yaml: an age band is two ages from 3 to 12, the first not above the second"),
        ({"source": {"provider": "mit", "licence": "x"}}, "w-brave.yaml.source: a source's provider is ark, mit-day-of-ai or in-house"),
        ({"source": None}, "w-brave.yaml.source: is required"),
        ({"explanation": 7}, "w-brave.yaml.explanation: has the wrong type"),
        ({"examples": ["fine", 7]}, "w-brave.yaml.example.2: is a text"),
        ({"picture": 7}, "w-brave.yaml.picture: is a picture's locator"),
        ({"word_set": "Z"}, "w-brave.yaml: a word set is A, B or C"),
        ({"word": "!!!"}, "w-brave.yaml: a lexeme is an English word or phrase"),
        ({"pronunciation": {"tolerance": 2}}, "w-brave.yaml: tolerances lie between 0 and 1, the wide one not above the narrow one"),
        ({"assessment": {"pictures": ["a", "b", "c", "d"], "target": 4}}, "w-brave.yaml.assessment.target: is the position of one of the pictures"),
        ({"assessment": {"pictures": ["a", "b"], "target": 0}}, "w-brave.yaml.assessment: a choice set is four different pictures, one of them the target"),
    ],
)
def test_an_invalid_item_file_is_refused_with_the_file_and_the_field_and_no_value(change: dict, message: str) -> None:
    document = {**documents("w-brave.yaml")[0][1], **change}
    with pytest.raises(ContentError) as caught:
        build_item({k: v for k, v in document.items() if v is not None}, "w-brave.yaml")
    assert str(caught.value) == message


def test_a_file_that_is_not_a_mapping_and_a_plan_naming_an_item_that_was_not_imported_are_refused() -> None:
    with pytest.raises(ContentError, match="^i.yaml: an item file is a mapping$"):
        build_item([1], "i.yaml")
    with pytest.raises(ContentError, match="^p.yaml: a plan file is a mapping$"):
        build_plan("x", {}, "p.yaml")
    with pytest.raises(ContentError, match="^c.yaml: a course file is a mapping$"):
        build_course("x", "c.yaml")
    plan = documents("plan-1.yaml")[0][1]
    with pytest.raises(ContentError, match="^plan-1.yaml.items: names an item that was not imported: w-brave@1$"):
        build_plan(plan, {}, "plan-1.yaml")
    brave = build_item(documents("w-brave.yaml")[0][1], "w-brave.yaml")
    with pytest.raises(ContentError, match="names an item that was not imported: w-kind@1"):
        build_plan(plan, {"w-brave": brave}, "plan-1.yaml")
    with pytest.raises(ContentError, match="names an item that was not imported: w-brave@2"):
        build_plan({**plan, "items": ["w-brave@2"]}, {"w-brave": brave}, "plan-1.yaml")


def test_one_bad_file_does_not_stop_the_others_and_unknown_files_are_reported() -> None:
    rig = Rig()
    bad = [("w-bad.yaml", {"item": "w-bad"}), ("notes.yaml", {"hello": 1}), ("list.yaml", [1])]
    report = import_documents(bad + importable(), rig.catalog, rig.workflow, rig.courses)
    assert sorted(report.created) == [("plan-1", 1), ("plan-2", 1)]
    assert "w-bad.yaml.word: is required" in report.errors[0] or "w-bad.yaml" in report.errors[0]
    assert "notes.yaml: a content file starts with item, plan, group or course" in report.errors
    assert "list.yaml: a content file starts with item, plan, group or course" in report.errors


def test_reading_a_directory_parses_every_yaml_file_and_a_bad_file_names_itself(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.yaml").write_text("item: x\n", encoding="utf-8")
    (tmp_path / "b.yaml").write_text("plan: y\n", encoding="utf-8")
    (tmp_path / "ignored.txt").write_text("not yaml: [", encoding="utf-8")
    assert read_documents(tmp_path) == [("b.yaml", {"plan": "y"}), ("sub/a.yaml", {"item": "x"})]
    (tmp_path / "c.yaml").write_text("a: [1, 2", encoding="utf-8")
    with pytest.raises(ContentError, match=r"^c\.yaml: line 1: a flow list is not closed$"):
        read_documents(tmp_path)
    assert len(read_documents(CONTENT)) == 8
