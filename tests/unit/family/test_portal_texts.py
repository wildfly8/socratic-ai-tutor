"""The portal's texts: one catalog, English only, every text a draft, the production profile refuses drafts (specs/004-family FAM-D12,
FAM-D22, FAM-Q18)."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from socratic_ai_tutor.family.adapters.http_portal_texts import (
    AI_NOTICE,
    TEXT_CATALOG,
    DraftTextsInProduction,
    PortalText,
    PortalTextCatalog,
    refuse_draft_texts,
)
from tests.unit.family.portal_support import SKIP_IN_MUTATION_RUNS

pytestmark = SKIP_IN_MUTATION_RUNS

# Cyrillic, Hebrew, Arabic, Indic, Thai, Lao, Hangul, kana and CJK: written as escapes, so that this file holds none of them
NON_ENGLISH = re.compile("[\u0400-\u04ff\u0590-\u06ff\u0900-\u0dff\u0e00-\u0eff\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u4e00-\u9fff\uac00-\ud7af]")
VENDORS = ("anthropic", "claude", "microsoft", "azure", "google", "openai", "nuance", "kakao")  # the registry names processors, the texts do not
MONEY = ("price", "pricing", "paid", "payment", "discount", "offer", "offered", "subscription", "won", "fee", "cost")
REQUIRED = {"ai_notice", "consent_intro_adult", "consent_intro_guardian", "consent_core", "consent_audio", "consent_research", "minor_assent",
            "declaration_help", "under_13_refusal", "safety_notice", "revocation_info", "deletion_info", "disclosure_intro",
            "data_minimisation", "not_open_yet", "verification_help"}


def every_sentence(text: PortalText) -> list[str]:
    return [text.title, *text.paragraphs]


def test_the_catalog_holds_every_text_that_the_screens_and_the_task_name() -> None:
    assert set(TEXT_CATALOG) >= REQUIRED


def test_every_text_is_in_english_and_no_text_holds_another_script() -> None:
    for text in TEXT_CATALOG.values():
        assert not any(NON_ENGLISH.search(piece) for piece in every_sentence(text)), text.text_id


def test_every_text_is_a_draft_until_the_owner_replaces_it() -> None:
    assert all(text.draft for text in TEXT_CATALOG.values())
    assert PortalTextCatalog().draft_ids() == tuple(sorted(TEXT_CATALOG))


def test_the_ai_notice_says_what_fr_fam_9_asks() -> None:
    words = " ".join(TEXT_CATALOG[AI_NOTICE].paragraphs)
    assert "AI" in words and "not a person" in words and "language model" in words and "does not grade" in words


def test_the_refusal_of_an_age_under_13_says_that_nothing_was_saved() -> None:
    assert any("Nothing has been saved" in paragraph for paragraph in TEXT_CATALOG["under_13_refusal"].paragraphs)


def test_the_safety_notice_points_to_help_and_repeats_nothing_that_was_said() -> None:
    words = " ".join(TEXT_CATALOG["safety_notice"].paragraphs).lower()
    assert "emergency" in words and "crisis line" in words and "does not repeat" in words


def test_no_text_names_a_processor_or_a_price() -> None:
    for text in TEXT_CATALOG.values():
        for sentence in every_sentence(text):
            lowered = sentence.lower()
            assert not any(vendor in lowered for vendor in VENDORS), (text.text_id, "writes a claim about a processor: FAM-D11")
            assert not set(re.findall(r"[a-z]+", lowered)) & set(MONEY), (text.text_id, "price or offer: the owner's")


def test_a_text_has_an_id_a_title_and_paragraphs_and_nothing_empty() -> None:
    for args in (("", "t", ("a",)), ("id", "", ("a",)), ("id", "t", ()), ("id", "t", ("a", "  "))):
        with pytest.raises(ValueError):
            PortalText(*args)


def test_the_catalog_needs_the_ai_notice_and_each_text_under_its_own_id() -> None:
    with pytest.raises(ValueError):
        PortalTextCatalog({})
    with pytest.raises(ValueError):
        PortalTextCatalog({AI_NOTICE: TEXT_CATALOG[AI_NOTICE], "consent_core": TEXT_CATALOG["consent_intro_adult"]})


# --- the notice's version -------------------------------------------------------------------------------------------------------


def approved(text: PortalText) -> PortalText:
    return replace(text, draft=False)


def test_the_version_follows_the_words_and_says_draft_while_it_is_one() -> None:
    catalog = PortalTextCatalog()
    version = catalog.current_version()
    assert re.fullmatch(r"ai-notice-draft-[0-9a-f]{12}", version) and PortalTextCatalog().current_version() == version
    notice = TEXT_CATALOG[AI_NOTICE]
    last_changed = replace(notice, paragraphs=(*notice.paragraphs[:-1], notice.paragraphs[-1] + " "))
    title_changed = replace(notice, title=notice.title + " ")
    versions = {PortalTextCatalog({**TEXT_CATALOG, AI_NOTICE: changed}).current_version() for changed in (last_changed, title_changed)}
    assert version not in versions and len(versions) == 2  # a changed word is a new version: the account holder reads it again


def test_another_text_changing_is_not_a_new_notice() -> None:
    other = replace(TEXT_CATALOG["consent_core"], paragraphs=("changed",))
    assert PortalTextCatalog({**TEXT_CATALOG, "consent_core": other}).current_version() == PortalTextCatalog().current_version()


def test_an_approved_notice_has_a_version_without_the_draft_marker() -> None:
    final = PortalTextCatalog({**TEXT_CATALOG, AI_NOTICE: approved(TEXT_CATALOG[AI_NOTICE])})
    assert re.fullmatch(r"ai-notice-[0-9a-f]{12}", final.current_version())
    assert final.current_version().split("-")[-1] == PortalTextCatalog().current_version().split("-")[-1]  # the same words, the same hash


def test_the_json_is_flat_english_with_each_texts_draft_flag() -> None:
    body = PortalTextCatalog().as_json()
    assert body["draft"] is True and body["ai_notice_version"] == PortalTextCatalog().current_version()
    texts = body["texts"]
    assert isinstance(texts, dict) and set(texts) == set(TEXT_CATALOG)
    for text_id, entry in texts.items():
        assert set(entry) == {"draft", "title", "paragraphs"} and entry["draft"] is True
        assert entry["title"] == TEXT_CATALOG[text_id].title and entry["paragraphs"] == list(TEXT_CATALOG[text_id].paragraphs)


def test_the_json_says_draft_false_only_when_no_text_is_one() -> None:
    everything = {key: approved(text) for key, text in TEXT_CATALOG.items()}
    body = PortalTextCatalog(everything).as_json()
    assert body["draft"] is False and all(not entry["draft"] for entry in body["texts"].values())  # type: ignore[union-attr]


# --- the production refusal -----------------------------------------------------------------------------------------------------


def test_a_catalog_with_a_draft_is_refused_and_the_refusal_names_texts_not_words() -> None:
    with pytest.raises(DraftTextsInProduction) as refused:
        refuse_draft_texts(PortalTextCatalog())
    assert refused.value.text_ids == tuple(sorted(TEXT_CATALOG))
    assert all(word not in str(refused.value) for word in ("language model", "not a person"))


def test_one_draft_among_approved_texts_is_enough_to_refuse() -> None:
    everything = {key: approved(text) for key, text in TEXT_CATALOG.items()}
    refuse_draft_texts(PortalTextCatalog(everything))  # all approved: served
    everything["consent_audio"] = TEXT_CATALOG["consent_audio"]
    with pytest.raises(DraftTextsInProduction) as refused:
        refuse_draft_texts(PortalTextCatalog(everything))
    assert refused.value.text_ids == ("consent_audio",)
