"""The portal's legal texts: one catalog, every text a draft, the production profile refuses drafts (specs/004-family FAM-Q3, FAM-Q6, FAM-D12)."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from socratic_ai_tutor.family.adapters.http_portal_texts import (
    AI_NOTICE,
    LANGUAGES,
    TEXT_CATALOG,
    DraftTextsInProduction,
    PortalText,
    PortalTextCatalog,
    TextBody,
    refuse_draft_texts,
)
from tests.unit.family.portal_support import SKIP_IN_MUTATION_RUNS

pytestmark = SKIP_IN_MUTATION_RUNS

HANGUL = re.compile(r"[가-힣]")
VENDORS = ("anthropic", "claude", "microsoft", "azure", "google", "openai", "nuance", "kakao")  # the registry names processors, the texts do not
MONEY = ("price", "pricing", "free of charge", "paid", "payment", "discount", "offer", "subscription", "won", "원", "가격", "결제", "무료", "유료", "할인", "구독")


def every_sentence(text: PortalText) -> list[str]:
    return [piece for language in LANGUAGES for piece in (text.body(language).title, *text.body(language).paragraphs)]


def test_the_catalog_is_in_korean_first_and_english_second() -> None:
    assert LANGUAGES == ("ko", "en")


def test_every_text_has_both_languages_and_each_is_in_its_own_script() -> None:
    assert len(TEXT_CATALOG) >= 10
    for text in TEXT_CATALOG.values():
        assert all(HANGUL.search(piece) for piece in (text.ko.title, *text.ko.paragraphs)), text.text_id
        assert not any(HANGUL.search(piece) for piece in (text.en.title, *text.en.paragraphs)), text.text_id


def test_every_text_is_a_draft_until_the_owner_replaces_it() -> None:
    assert all(text.draft for text in TEXT_CATALOG.values())
    assert PortalTextCatalog().draft_ids() == tuple(sorted(TEXT_CATALOG))


def test_the_ai_notice_says_what_fr_fam_9_asks_in_both_languages() -> None:
    notice = TEXT_CATALOG[AI_NOTICE]
    ko, en = " ".join(notice.ko.paragraphs), " ".join(notice.en.paragraphs)
    assert "AI" in ko and "사람이 아니라" in ko and "언어 모델" in ko and "점수" in ko  # an AI system, words by a language model, no grading
    assert "AI" in en and "not a person" in en and "language model" in en and "does not grade" in en


def test_no_text_names_a_processor_or_a_price() -> None:
    for text in TEXT_CATALOG.values():
        for sentence in every_sentence(text):
            lowered = sentence.lower()
            assert not any(vendor in lowered for vendor in VENDORS), (text.text_id, "writes a claim about a processor: FAM-D11")
            words = set(re.findall(r"[a-z]+", lowered))
            assert not any(term in words or (not term.isascii() and term in sentence) for term in MONEY), (text.text_id, "price or offer: the owner's")


def test_a_text_has_a_title_and_paragraphs_and_nothing_empty() -> None:
    with pytest.raises(ValueError):
        TextBody("", ("a",))
    with pytest.raises(ValueError):
        TextBody("t", ())
    with pytest.raises(ValueError):
        TextBody("t", ("a", "  "))


def test_a_text_is_served_in_ko_or_en_only() -> None:
    text = TEXT_CATALOG[AI_NOTICE]
    assert text.body("ko") is text.ko and text.body("en") is text.en
    with pytest.raises(ValueError):
        text.body("fr")


def test_the_catalog_needs_the_ai_notice_and_each_text_under_its_own_id() -> None:
    with pytest.raises(ValueError):
        PortalTextCatalog({})
    with pytest.raises(ValueError):
        PortalTextCatalog({AI_NOTICE: TEXT_CATALOG[AI_NOTICE], "consent_core": TEXT_CATALOG["consent_intro"]})


# --- the notice's version -------------------------------------------------------------------------------------------------


def approved(text: PortalText) -> PortalText:
    return replace(text, draft=False)


def test_the_version_follows_the_words_and_says_draft_while_it_is_one() -> None:
    catalog = PortalTextCatalog()
    version = catalog.current_version()
    assert re.fullmatch(r"ai-notice-draft-[0-9a-f]{12}", version)
    assert PortalTextCatalog().current_version() == version
    notice = TEXT_CATALOG[AI_NOTICE]
    english_changed = replace(notice, en=TextBody(notice.en.title, (*notice.en.paragraphs[:-1], notice.en.paragraphs[-1] + " ")))
    korean_changed = replace(notice, ko=TextBody(notice.ko.title + " ", notice.ko.paragraphs))
    versions = {PortalTextCatalog({**TEXT_CATALOG, AI_NOTICE: changed}).current_version() for changed in (english_changed, korean_changed)}
    assert version not in versions and len(versions) == 2  # a changed word in either language is a new version: guardians read it again


def test_an_approved_notice_has_a_version_without_the_draft_marker() -> None:
    final = PortalTextCatalog({**TEXT_CATALOG, AI_NOTICE: approved(TEXT_CATALOG[AI_NOTICE])})
    assert re.fullmatch(r"ai-notice-[0-9a-f]{12}", final.current_version())
    assert final.current_version().split("-")[-1] == PortalTextCatalog().current_version().split("-")[-1]  # the same words, the same hash


def test_the_json_carries_every_text_in_both_languages_with_its_draft_flag() -> None:
    body = PortalTextCatalog().as_json()
    assert body["draft"] is True and body["ai_notice_version"] == PortalTextCatalog().current_version()
    texts = body["texts"]
    assert isinstance(texts, dict) and set(texts) == set(TEXT_CATALOG)
    for text_id, entry in texts.items():
        assert entry["draft"] is True and set(entry) == {"draft", "ko", "en"}
        assert entry["ko"]["title"] == TEXT_CATALOG[text_id].ko.title and entry["en"]["paragraphs"] == list(TEXT_CATALOG[text_id].en.paragraphs)


def test_the_json_says_draft_false_only_when_no_text_is_one() -> None:
    everything = {key: approved(text) for key, text in TEXT_CATALOG.items()}
    body = PortalTextCatalog(everything).as_json()
    assert body["draft"] is False and all(not entry["draft"] for entry in body["texts"].values())  # type: ignore[union-attr]


# --- the production refusal ---------------------------------------------------------------------------------------------------


def test_a_catalog_with_a_draft_is_refused_and_the_refusal_names_texts_not_words() -> None:
    with pytest.raises(DraftTextsInProduction) as refused:
        refuse_draft_texts(PortalTextCatalog())
    assert refused.value.text_ids == tuple(sorted(TEXT_CATALOG))
    assert not HANGUL.search(str(refused.value))
    assert all(word not in str(refused.value) for word in ("AI(인공지능)", "language model"))


def test_one_draft_among_approved_texts_is_enough_to_refuse() -> None:
    everything = {key: approved(text) for key, text in TEXT_CATALOG.items()}
    refuse_draft_texts(PortalTextCatalog(everything))  # all approved: served
    everything["consent_audio"] = TEXT_CATALOG["consent_audio"]
    with pytest.raises(DraftTextsInProduction) as refused:
        refuse_draft_texts(PortalTextCatalog(everything))
    assert refused.value.text_ids == ("consent_audio",)
