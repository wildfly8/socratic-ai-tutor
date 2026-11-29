"""Contract tests of the content-source anti-corruption layers against recorded fixtures (003-curriculum FR-CUR-6, CUR-D4, CUR-D9).

The fixtures in `tests/fixtures/curriculum/{ark,day_of_ai}` are invented records in the format the spec describes, because
Ark Academy's real export is not available yet (CUR-Q1): when it is, these tests are where its recorded samples go. No child data.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from arkacademy.curriculum.adapters import day_of_ai
from arkacademy.curriculum.adapters.ark_import import item_document, slug
from arkacademy.curriculum.adapters.content_files import ContentError, build_item, import_documents
from arkacademy.curriculum.domain.content import Language
from arkacademy.curriculum.domain.plan import Status, completeness
from tests.integration.curriculum.rig import Rig
from tests.integration.curriculum.test_content_files import importable

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "curriculum"


def record(name: str) -> object:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_an_ark_lesson_becomes_a_draft_item_with_its_source_and_nothing_of_its_own_model() -> None:
    draft = item_document(record("ark/lesson-brave.json"))
    document = draft.document
    assert document["item"] == "w-brave" and document["word"] == "brave" and document["level"] == "ark-pilot-1"
    assert document["source"] == {"provider": "ark", "licence": "ark-proprietary", "external_id": "ARK-DEMO-0007"}
    assert document["explanation"] == "Trying even when you feel scared." and document["age_band"] == [5, 5]
    assert document["examples"] == ["The brave bird crossed the river.", "She was brave at the doctor."]
    assert document["story_seeds"] == ["A little bird was scared. It tried anyway."] and document["picture"] == "cards/brave.png"
    assert document["korean"] == {"meaning_cue": "무서워도 해 보는 마음이에요."}
    assert "teacher_notes" not in document and "terms" not in document and "ark_lesson_id" not in document
    assert draft.missing == ("variants", "transliterations", "hint_seeds", "fallbacks", "ask_open")


def test_a_bare_ark_record_gives_a_bare_draft() -> None:
    draft = item_document(record("ark/lesson-ice-cream.json"))
    assert draft.document["item"] == "w-ice-cream" and draft.document["word"] == "ice cream"
    assert draft.document["level"] == "ark-unplaced" and draft.document["examples"] == []
    assert "story_seeds" not in draft.document and "korean" not in draft.document and "picture" not in draft.document
    assert draft.missing == ("variants", "transliterations", "hint_seeds", "fallbacks", "story", "ask_open")
    assert slug("Ice Cream!") == "ice-cream"


@pytest.mark.parametrize(
    ("change", "message"),
    [({"ark_lesson_id": None}, "ark.ark_lesson_id: is required text"), ({"word": " "}, "ark.word: is required text"),
     ({"definition": 3}, "ark.definition: is required text"), ({"age": "five"}, "ark.age: is an age in years"),
     ({"sentences": "one"}, "ark.sentences: is a list of texts"), ({"story": 4}, "ark.story: is text")],
)
def test_an_ark_record_that_does_not_fit_the_assumed_format_is_refused_by_field(change: dict, message: str) -> None:
    broken = {**record("ark/lesson-brave.json"), **change}
    with pytest.raises(ContentError) as caught:
        item_document({k: v for k, v in broken.items() if v is not None})
    assert str(caught.value) == message
    with pytest.raises(ContentError, match="^ark: an Ark Academy record is a mapping$"):
        item_document(["not", "a", "mapping"])


def test_an_ark_draft_is_incomplete_until_the_educators_write_the_rest_and_never_publishes_by_itself() -> None:
    rig = Rig()
    draft = item_document(record("ark/lesson-brave.json"))
    built = build_item(draft.document, "ark")
    assert built.item.leak_spec.lexeme == "brave" and {a.source.provider for a in built.assets} == {"ark"}
    assert {a.asset_id: a.language for a in built.assets}["w-brave.ko.meaning_cue"] is Language.KO
    bare = item_document(record("ark/lesson-ice-cream.json"))
    assert build_item(bare.document, "ark").item.hint_seeds == ()
    published = [v for v in rig.catalog.all_versions() if v.status is Status.PUBLISHED]
    assert published == []  # an import writes drafts only


def test_a_day_of_ai_material_is_a_draft_that_a_paid_course_cannot_publish_without_an_agreement() -> None:
    draft = day_of_ai.item_document(record("day_of_ai/activity-helper.json"))
    assert draft.document["source"] == {"provider": "mit-day-of-ai", "licence": "CC-BY-NC-SA-4.0",
                                        "external_id": "DAY-OF-AI-DEMO-3"}
    built = build_item(draft.document, "day_of_ai")
    assert {a.source.licence for a in built.assets} == {"CC-BY-NC-SA-4.0"}
    agreed = day_of_ai.item_document(record("day_of_ai/activity-helper.json"), agreement_ref="agreement-synthetic-1")
    assert agreed.document["source"]["agreement_ref"] == "agreement-synthetic-1"
    assert build_item(agreed.document, "x").assets[0].content_hash != built.assets[0].content_hash  # the agreement is hashed
    with pytest.raises(ContentError, match="^day_of_ai.title: is required text$"):
        day_of_ai.item_document({"activity_id": "a", "summary": "s"})
    with pytest.raises(ContentError, match="^day_of_ai: a Day of AI record is a mapping$"):
        day_of_ai.item_document(1)


@pytest.mark.invariant("CUR-I2", "integration")
def test_a_plan_that_holds_a_day_of_ai_asset_is_blocked_at_publication_until_an_agreement_is_recorded() -> None:
    rig = Rig()
    plan_docs = importable()
    items = [(n, d) for n, d in plan_docs if "item" in d and d["item"] != "w-kind"]
    mit = day_of_ai.item_document(record("day_of_ai/activity-helper.json")).document
    # the helper item takes the place of kind in plan-1: complete it as educators would, then try to publish
    kind = next(d for n, d in plan_docs if d.get("item") == "w-kind")
    helper = {**kind, "item": mit["item"], "word": mit["word"], "variants": [], "transliterations": [],
              "allow_patterns": [], "source": mit["source"], "explanation": mit["explanation"]}
    helper_doc = [("helper.yaml", helper)]
    plan1 = next(d for n, d in plan_docs if d.get("plan") == "plan-1")
    plans = [("plan-1.yaml", {**plan1, "items": ["w-brave@1", f"{helper['item']}@1"]})]
    import_documents(items + helper_doc + plans, rig.catalog, rig.workflow, rig.courses)
    state = rig.catalog.get("plan-1", 1)
    assert completeness(state.content) == []
    rig.approve_all("plan-1", 1)
    rig.workflow.submit("plan-1", 1)
    refused = rig.workflow.publish("plan-1", 1)
    assert refused.code == "unlicensed" and rig.catalog.get("plan-1", 1).status is Status.IN_REVIEW
    assert "unlicensed w-helper.explanation" in refused.detail
