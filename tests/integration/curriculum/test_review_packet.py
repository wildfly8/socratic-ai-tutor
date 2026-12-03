"""The review packet: every text of a plan version with its hash, for the educator who approves it (003-curriculum CUR-D7).

The expected text is built here from the content with the labels spelled out, so that a change of a label or a field is seen.
"""

from __future__ import annotations

from dataclasses import replace

from socratic_ai_tutor.curriculum.application.review_packet import review_packet
from socratic_ai_tutor.curriculum.domain.content import AgeBand, AssetKind, Language
from socratic_ai_tutor.curriculum.domain.item import Pronunciation
from socratic_ai_tutor.curriculum.domain.plan import Status
from socratic_ai_tutor.shared.lexicon import LeakSpec
from tests.property.curriculum.builders import build_content, version_of


def expected_packet(version, status_word: str) -> str:
    content = version.content
    lines = [
        f"Review packet: plan {version.plan_id} version {version.version} ({status_word})",
        f"Content hash: {content.hash}",
        f"Level {content.level}, ages {content.age_band.min_age} to {content.age_band.max_age}, "
        f"first-language support: {content.params.l1_support}",
        "",
        "Words (leak specs and pronunciations; a bilingual educator approves these)",
    ]
    for item in content.items:
        spec = item.leak_spec
        lines.append(f"- {item.item_id}.v{item.ref.version}.lexical {item.lexical_hash}")
        lines.append(f"  word: {spec.lexeme}; variants: {', '.join(spec.variants) or '-'}; "
                     f"allowed phrases: {', '.join(spec.allow_patterns) or '-'}")
        forms = ", ".join(item.pronunciation.accepted + item.pronunciation.korean_transfer) or "-"
        lines.append(f"  Hangul forms that count as saying it: {', '.join(spec.transliterations) or '-'}; "
                     f"accepted pronunciations: {forms}")
    lines += ["", "Texts and pictures (id, hash, language, source and licence)"]
    for asset in content.assets:
        needs = " [bilingual educator]" if asset.language is Language.KO else ""
        lines.append(f"- {asset.asset_id} {asset.content_hash} {asset.language.value} {asset.usage.value} "
                     f"{asset.source.provider}/{asset.source.licence}{needs}")
        lines.append(f"  {asset.content}" if asset.kind is AssetKind.TEXT else f"  (picture) {asset.content}")
    return "\n".join(lines) + "\n"


def test_the_packet_lists_the_plan_every_item_and_every_asset_with_its_hash() -> None:
    version = version_of(Status.DRAFT)
    packet = review_packet(version)
    assert packet == expected_packet(version, "draft")
    assert packet.startswith("Review packet: plan plan-1 version 1 (draft)\nContent hash: ")
    assert "Level pilot-1, ages 5 to 5, first-language support: hints\n\nWords (leak specs and pronunciations;" in packet
    assert "\n\nTexts and pictures (id, hash, language, source and licence)\n- brave-explanation " in packet
    assert packet.endswith("\n") and not packet.endswith("\n\n")


def test_a_bilingual_reader_is_asked_for_the_korean_lines_only_and_a_picture_shows_its_locator() -> None:
    packet = review_packet(version_of(Status.IN_REVIEW))
    assert "(in_review)" in packet.splitlines()[0]
    korean = [line for line in packet.splitlines() if " ko teaching in-house/in-house" in line]
    assert korean and all(line.endswith("[bilingual educator]") for line in korean)
    assert not any(line.endswith("[bilingual educator]") for line in packet.splitlines() if " en teaching " in line)
    assert "  (picture) media/brave-teaching.png" in packet and "  Brave is a word we learn today." in packet


def test_a_word_with_nothing_to_list_shows_a_dash_and_the_age_band_and_support_come_from_the_plan() -> None:
    content = build_content(("brave",), l1=False)
    plain = replace(content.items[0], leak_spec=LeakSpec("brave"), pronunciation=Pronunciation())
    content = replace(content, items=(plain,), age_band=AgeBand(5, 6))
    version = version_of(Status.PUBLISHED, content, version=3)
    packet = review_packet(version)
    assert packet == expected_packet(version, "published")
    assert "Level pilot-1, ages 5 to 6, first-language support: none" in packet
    assert "  word: brave; variants: -; allowed phrases: -\n" in packet
    assert "  Hangul forms that count as saying it: -; accepted pronunciations: -\n" in packet
    assert "plan plan-1 version 3 (published)" in packet


def test_a_word_with_variants_phrases_and_forms_lists_them_comma_separated() -> None:
    content = build_content(("kind",), l1=False)
    packet = review_packet(version_of(Status.DRAFT, content))
    assert "  word: kind; variants: kinder, kindest, kindly; allowed phrases: kind of\n" in packet
    assert "  Hangul forms that count as saying it: 카인드; accepted pronunciations: kind, 카인드\n" in packet


def test_two_or_more_allowed_phrases_hangul_forms_and_pronunciations_are_separated_by_commas() -> None:
    content = build_content(("kind",), l1=False)
    item = replace(
        content.items[0],
        leak_spec=LeakSpec("kind", ("kinder", "kindest"), ("kind of", "kind-hearted"), ("카인드", "키인드")),
        pronunciation=Pronunciation(accepted=("kind", "kaind"), korean_transfer=("카인드", "키인드")),
    )
    packet = review_packet(version_of(Status.DRAFT, replace(content, items=(item,))))
    assert "  word: kind; variants: kinder, kindest; allowed phrases: kind of, kind-hearted\n" in packet
    assert "  Hangul forms that count as saying it: 카인드, 키인드; accepted pronunciations: kind, kaind, 카인드, 키인드\n" in packet
