"""`CurriculumPort` over the fakes: the next plan, the items, the pinned retrieval, the assessment assets (contracts/curriculum-api.md)."""

from __future__ import annotations

import pytest

from arkacademy.curriculum.contracts.types import (
    Fallback,
    ItemRef,
    L1Lines,
    NoPlan,
    PlanParams,
    PlanRef,
    ProgressView,
    UnknownItem,
)
from arkacademy.curriculum.domain.course import AddPlan, AddPrerequisite, Course, apply
from arkacademy.curriculum.domain.plan import Status
from arkacademy.shared.lexicon import LeakSpec
from arkacademy.shared.result import Rejection
from tests.integration.curriculum.rig import Rig
from tests.property.curriculum.builders import WORDS, build_content

FIRST = build_content(("brave", "kind"), word_sets={"brave": "A", "kind": "B"})
SECOND = build_content(("banana", "apple"), word_sets={"banana": "A"})


def course() -> Course:
    state = Course("course-1")
    for command in (AddPlan("plan-1", ("w-brave", "w-kind"), 0), AddPlan("plan-2", ("w-banana", "w-apple"), 1),
                    AddPrerequisite("w-brave", "w-banana")):
        state = apply(state, command)[0]
    return state


def rig_with_course() -> Rig:
    rig = Rig()
    rig.courses.save(course())
    return rig


def test_the_next_plan_is_the_first_one_the_learner_has_not_done_in_the_courses_order() -> None:
    rig = rig_with_course()
    first = rig.publish_new(FIRST, "plan-1")
    plan = rig.reader.next_plan("course-1", ProgressView())
    assert plan.ref == PlanRef("plan-1", 1, first.content_hash)
    assert [step.kind for step in plan.steps][:3] == ["narrate", "elicit", "ask_open"] and plan.steps[-1].kind == "recap"
    assert rig.reader.next_plan("course-1", ProgressView(completed_plans=frozenset({"plan-1"}))) == NoPlan("blocked")
    assert rig.reader.next_plan("course-1", ProgressView(frozenset({"plan-1"}), frozenset({"w-brave"}))) == NoPlan("unpublished")
    second = rig.publish_new(SECOND, "plan-2")
    done = ProgressView(frozenset({"plan-1"}), frozenset({"w-brave", "w-kind"}))
    assert rig.reader.next_plan("course-1", done).ref == PlanRef("plan-2", 1, second.content_hash)
    assert rig.reader.next_plan("course-1", ProgressView(frozenset({"plan-1", "plan-2"}), frozenset())) == NoPlan("course_complete")
    assert rig.reader.next_plan("nothing", ProgressView()) == NoPlan("unknown_course")


@pytest.mark.invariant("CUR-I3", "integration")
def test_a_lesson_started_on_version_one_keeps_it_when_version_two_is_published_overnight() -> None:
    rig = rig_with_course()
    first = rig.publish_new(FIRST, "plan-1")
    pinned = rig.reader.next_plan("course-1", ProgressView())
    rig.workflow.fork("plan-1", 1)
    rig.workflow.edit("plan-1", 2, build_content(("brave", "kind", "banana"), word_sets={"brave": "A", "kind": "B"}))
    rig.approve_all("plan-1", 2)
    rig.workflow.submit("plan-1", 2)
    rig.workflow.publish("plan-1", 2)
    assert rig.reader.next_plan("course-1", ProgressView()).ref.version == 2  # the next lesson gets the new version
    resumed = rig.reader.retrieve(pinned.ref, 0, 5)  # the paused lesson resumes on the one it pinned
    assert [a.asset_id for a in resumed] == ["brave-story"] and pinned.ref.content_hash == first.content_hash
    assert rig.catalog.get("plan-1", 1).status is Status.PUBLISHED and rig.catalog.get("plan-1", 1).content == FIRST


def test_a_plan_whose_only_version_is_retired_is_not_offered() -> None:
    rig = rig_with_course()
    rig.publish_new(FIRST, "plan-1")
    rig.workflow.retire("plan-1", 1)
    assert rig.reader.next_plan("course-1", ProgressView()) == NoPlan("unpublished")


def test_the_published_plan_carries_what_the_tutoring_context_assembles_a_lesson_from() -> None:
    rig = rig_with_course()
    rig.publish_new(FIRST, "plan-1")
    plan = rig.reader.next_plan("course-1", ProgressView())
    brave, kind = ItemRef("w-brave", 1), ItemRef("w-kind", 1)
    narrate, elicit, ask_open = plan.steps[0], plan.steps[1], plan.steps[2]
    assert (narrate.item_ref, narrate.conceals) == (brave, (brave, kind)) and elicit.item_ref == brave
    assert ask_open.item_ref is None and ask_open.conceals == (kind,) and plan.steps[8].conceals == ()
    assert [a.asset_id for a in narrate.assets] == ["brave-story", "brave-story-robots"] and narrate.l1_lines is None
    assert elicit.l1_lines == L1Lines("잘 듣고 말해 보세요.", "무서워도 해 보는 마음이에요.", "다시 한 번 쉽게 말해 볼게요.")
    assert plan.params == PlanParams(3, 2, 3, 720, 60, 30, "hints") and plan.level == "ark-pilot-1" and plan.age_band == (5, 5)
    ask = plan.fallbacks[1]["ask"]
    assert ask == Fallback("Can you say the word for this story?", ask.text_hash, ask.verdict_ref)
    assert ask.verdict_ref.startswith("verdict-") and len(ask.text_hash) == 64
    assert set(plan.fallbacks[1]) == {"ask", "hint1", "hint2", "hint3", "redirect", "reveal", "confirm", "acknowledge"}
    assert set(plan.fallbacks[0]) == {"narrate"} and set(plan.fallbacks[2]) == {"ask_open", "acknowledge"}
    assert set(plan.session_fallbacks) == {"wrap_up", "re_engage"} and plan.session_fallbacks["wrap_up"].text.startswith("Great job")


def test_the_items_come_with_their_leak_spec_texts_pronunciations_picture_and_fallbacks() -> None:
    rig = rig_with_course()
    rig.publish_new(FIRST, "plan-1")
    (brave,) = rig.reader.items([ItemRef("w-brave", 1)])
    word = WORDS["brave"]
    assert brave.ref == ItemRef("w-brave", 1) and brave.leak_spec == LeakSpec("brave", word.variants, (), word.transliterations)
    assert brave.explanation == "Brave is a word we learn today." and brave.examples == (word.example,)
    assert brave.story_seeds == (word.story, "A little robot felt wobbly. It tried again and again.")
    assert brave.hint_seeds == (word.story, word.meaning, word.sound)
    assert (brave.pronunciation.accepted, brave.pronunciation.korean_transfer) == (("brave",), ("브레이브",))
    assert (brave.pronunciation.tolerance, brave.pronunciation.wide_tolerance) == (0.8, 0.6)
    assert brave.picture.asset_id == "brave-picture" and brave.picture.kind == "picture" and brave.picture.content == "media/brave-teaching.png"
    assert brave.fallbacks["confirm"].text == "Yes, brave! Great job." and set(brave.fallbacks) == {
        "ask", "hint1", "hint2", "hint3", "redirect", "reveal", "confirm", "acknowledge"}
    assert (brave.age_band, brave.level, brave.word_set) == ((5, 5), "ark-pilot-1", "A")
    both = rig.reader.items([ItemRef("w-kind", 1), ItemRef("w-brave", 1)])
    assert [i.ref.item_id for i in both] == ["w-kind", "w-brave"] and rig.reader.items([]) == []


def test_an_item_no_published_plan_holds_is_refused_by_name() -> None:
    rig = rig_with_course()
    rig.workflow.create_draft("plan-1", FIRST)
    with pytest.raises(UnknownItem, match="^w-brave@1$"):
        rig.reader.items([ItemRef("w-brave", 1)])  # only a draft holds it
    rig.approve_all("plan-1", 1)
    rig.workflow.submit("plan-1", 1)
    rig.workflow.publish("plan-1", 1)
    with pytest.raises(UnknownItem, match="^w-brave@2$"):
        rig.reader.items([ItemRef("w-brave", 1), ItemRef("w-brave", 2)])
    with pytest.raises(UnknownItem, match="^w-ghost@1$"):
        rig.reader.items([ItemRef("w-ghost", 1)])
    rig.workflow.retire("plan-1", 1)
    assert [i.ref.item_id for i in rig.reader.items([ItemRef("w-kind", 1)])] == ["w-kind"]  # retired: still resolvable


def test_the_assessment_assets_of_a_word_set_are_the_pictures_and_prompts_of_its_published_words() -> None:
    rig = rig_with_course()
    rig.publish_new(FIRST, "plan-1")
    rig.workflow.create_draft("plan-2", SECOND)  # a draft is not offered
    (brave,) = rig.reader.assessment_assets("A")
    assert brave.item_ref == ItemRef("w-brave", 1) and brave.word_set == "A" and brave.target_id == "brave-assess-1"
    assert [c.asset_id for c in brave.choices] == [f"brave-assess-{n}" for n in (1, 2, 3, 4)]
    assert all(c.usage == "assessment" and c.kind == "picture" for c in brave.choices) and brave.prompt == "What is this called?"
    assert [a.item_ref.item_id for a in rig.reader.assessment_assets("B")] == ["w-kind"]
    assert rig.reader.assessment_assets("C") == []
    rig.approve_all("plan-2", 1)
    rig.workflow.submit("plan-2", 1)
    rig.workflow.publish("plan-2", 1)
    assert [a.item_ref.item_id for a in rig.reader.assessment_assets("A")] == ["w-banana", "w-brave"]


def test_the_published_language_carries_the_source_of_every_asset_agreement_included() -> None:
    from tests.property.curriculum.builders import MIT_AGREED

    rig = Rig()
    rig.publish_new(build_content(("brave",), l1=False, source=MIT_AGREED), "plan-1")
    plan = rig.reader.next_plan("nothing", ProgressView())  # no course yet
    assert plan == NoPlan("unknown_course")
    asset = rig.retrieval.retrieve(PlanRef("plan-1", 1, rig.catalog.get("plan-1", 1).content_hash), 0, 5)[0]
    assert (asset.source.provider, asset.source.licence) == ("mit-day-of-ai", "CC-BY-NC-SA-4.0")
    assert (asset.source.agreement_ref, asset.source.external_id) == ("agreement-synthetic-1", None)


def test_first_language_lines_that_are_not_all_there_and_an_item_without_a_picture_are_published_as_they_are() -> None:
    from dataclasses import replace

    content = build_content(("brave", "kind"))
    steps = list(content.steps)
    elicit = steps[1]
    steps[1] = replace(elicit, l1=replace(elicit.l1, instruction=None))
    bare = replace(content.items[0], picture=None)
    rig = Rig()
    published = rig.publish_new(replace(content, steps=tuple(steps), items=(bare, content.items[1])), "plan-1")
    rig.courses.save(course())
    plan = rig.reader.next_plan("course-1", ProgressView())
    assert plan.steps[1].l1_lines == L1Lines(None, "무서워도 해 보는 마음이에요.", "다시 한 번 쉽게 말해 볼게요.")
    assert plan.steps[6].l1_lines.instruction == "잘 듣고 말해 보세요."  # the check keeps all three
    (brave,) = rig.reader.items([ItemRef("w-brave", 1)])
    assert brave.picture is None and published.status is Status.PUBLISHED


def test_a_retired_plan_offers_no_assessment_pictures_and_an_item_in_two_published_plans_is_offered_once() -> None:
    rig = rig_with_course()
    rig.publish_new(FIRST, "plan-1")
    again = build_content(("brave", "banana"), word_sets={"brave": "A", "banana": "A"})
    rig.publish_new(again, "plan-3")
    offered = rig.reader.assessment_assets("A")
    assert [(a.item_ref.item_id, a.item_ref.version) for a in offered] == [("w-banana", 1), ("w-brave", 1)]
    rig.workflow.retire("plan-3", 1)
    assert [a.item_ref.item_id for a in rig.reader.assessment_assets("A")] == ["w-brave"]
    rig.workflow.retire("plan-1", 1)
    assert rig.reader.assessment_assets("A") == [] and rig.reader.assessment_assets("B") == []


def test_the_published_plan_carries_its_own_age_band_and_the_items_theirs() -> None:
    from dataclasses import replace

    from arkacademy.curriculum.domain.content import AgeBand

    content = build_content(("brave", "kind"))
    wide = replace(content, age_band=AgeBand(5, 6), items=tuple(replace(i, age_band=AgeBand(4, 7)) for i in content.items))
    rig = rig_with_course()
    rig.publish_new(wide, "plan-1")
    assert rig.reader.next_plan("course-1", ProgressView()).age_band == (5, 6)
    (brave,) = rig.reader.items([ItemRef("w-brave", 1)])
    assert brave.age_band == (4, 7)


def test_an_item_that_two_published_plans_hold_is_read_once_from_the_earlier_one() -> None:
    rig = rig_with_course()
    rig.publish_new(FIRST, "plan-1")
    rig.publish_new(build_content(("brave", "banana"), word_sets={"brave": "A", "banana": "A"}), "plan-3")
    (brave,) = rig.reader.items([ItemRef("w-brave", 1)])
    assert brave.ref == ItemRef("w-brave", 1) and brave.explanation == "Brave is a word we learn today."
    assert [i.ref.item_id for i in rig.reader.items([ItemRef("w-banana", 1), ItemRef("w-brave", 1)])] == ["w-banana", "w-brave"]


def test_a_retired_plan_that_sorts_first_does_not_hide_the_assessment_pictures_of_a_later_published_one() -> None:
    rig = rig_with_course()
    rig.publish_new(FIRST, "plan-1")
    rig.publish_new(build_content(("brave", "banana"), word_sets={"brave": "A", "banana": "A"}), "plan-3")
    rig.workflow.retire("plan-1", 1)
    assert [a.item_ref.item_id for a in rig.reader.assessment_assets("A")] == ["w-banana", "w-brave"]
    assert rig.reader.assessment_assets("B") == []  # kind was assessed only in the retired plan


def test_an_assessed_word_may_have_pictures_and_no_expressive_prompt() -> None:
    from dataclasses import replace

    from arkacademy.curriculum.domain.item import AssessmentSpec

    content = build_content(("brave", "kind"), word_sets={"brave": "A", "kind": "B"})
    old = content.items[0].assessment
    silent = replace(content.items[0], assessment=AssessmentSpec(old.choices, old.target))
    rig = Rig()
    rig.publish_new(replace(content, items=(silent, content.items[1])), "plan-1")
    (brave,) = rig.reader.assessment_assets("A")
    assert brave.prompt is None and brave.target_id == "brave-assess-1" and len(brave.choices) == 4


# --- the word labels the progress context reads (progress T040) -----------------------------------------------------------


def labelled(rig: Rig, *ids: str) -> dict[str, str]:
    import asyncio

    return dict(asyncio.run(rig.reader.labels(list(ids))))


def test_the_word_labels_give_the_word_of_each_published_item_by_id_and_leave_out_the_rest() -> None:
    rig = rig_with_course()
    rig.publish_new(FIRST, "plan-1")
    assert labelled(rig, "w-kind", "w-brave", "w-ghost", "w-brave") == {"w-brave": "brave", "w-kind": "kind"}
    assert labelled(rig) == {} and labelled(rig, "w-ghost") == {}
    rig.workflow.create_draft("plan-2", SECOND)  # a draft names no word to a guardian
    assert labelled(rig, "w-banana", "w-apple") == {}


def test_the_label_is_the_word_of_the_newest_version_published_or_retired() -> None:
    from dataclasses import replace

    from arkacademy.curriculum.domain.item import ItemRef as DomainRef
    from arkacademy.shared.lexicon import LeakSpec

    rig = rig_with_course()
    rig.publish_new(build_content(("brave", "banana")), "plan-1")
    base = build_content(("brave", "kind"))
    second = replace(base.items[0], ref=DomainRef("w-brave", 2), leak_spec=LeakSpec("bold", transliterations=("볼드",)))
    steps = tuple(replace(s, item=DomainRef("w-brave", 2)) if s.item == DomainRef("w-brave", 1) else s for s in base.steps)
    rig.publish_new(replace(base, items=(second, base.items[1]), steps=steps), "plan-3")
    assert labelled(rig, "w-brave", "w-kind", "w-banana") == {"w-brave": "bold", "w-kind": "kind", "w-banana": "banana"}
    rig.workflow.retire("plan-3", 1)
    assert labelled(rig, "w-brave", "w-kind") == {"w-brave": "bold", "w-kind": "kind"}  # a retired version still names its word
    rig.workflow.retire("plan-1", 1)
    assert labelled(rig, "w-banana") == {"w-banana": "banana"}


def test_the_newest_item_version_names_the_word_whatever_the_order_the_plans_are_held_in() -> None:
    from dataclasses import replace

    from arkacademy.curriculum.domain.item import ItemRef as DomainRef

    rig = Rig()
    base = build_content(("brave", "kind"))
    second = replace(base.items[0], ref=DomainRef("w-brave", 2), leak_spec=LeakSpec("bold", transliterations=("볼드",)))
    steps = tuple(replace(s, item=DomainRef("w-brave", 2)) if s.item == DomainRef("w-brave", 1) else s for s in base.steps)
    rig.publish_new(replace(base, items=(second, base.items[1]), steps=steps), "plan-1")  # version 2, held first
    rig.publish_new(build_content(("brave", "banana")), "plan-3")  # version 1, held last
    assert labelled(rig, "w-brave", "w-kind", "w-banana") == {"w-brave": "bold", "w-kind": "kind", "w-banana": "banana"}


def test_a_plan_version_that_is_not_published_does_not_hide_the_words_of_those_held_after_it() -> None:
    rig = rig_with_course()
    assert not isinstance(rig.workflow.create_draft("plan-0", SECOND), Rejection)  # held first, a draft
    rig.publish_new(FIRST, "plan-1")
    assert labelled(rig, "w-banana", "w-brave", "w-kind") == {"w-brave": "brave", "w-kind": "kind"}


def test_the_labels_are_asked_for_as_the_progress_context_asks_in_sorted_ids_and_return_text() -> None:
    import asyncio

    rig = rig_with_course()
    rig.publish_new(FIRST, "plan-1")
    ids = sorted({"w-kind", "w-brave"})
    found = asyncio.run(rig.reader.labels(ids))
    assert all(isinstance(key, str) and isinstance(value, str) for key, value in found.items())
    assert sorted(found) == ids and asyncio.iscoroutinefunction(rig.reader.labels)
