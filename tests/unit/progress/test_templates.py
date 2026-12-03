"""The guardian's text: fixed Korean and English templates over the typed report fields; no model writes or rephrases it
(LRN-D6, LRN-I4 S4.3, FR-LRN-6). Names are synthetic.

The golden files in `tests/fixtures/progress/` pin the wording byte for byte; the wording is provisional (LRN-Q2)."""

from __future__ import annotations

import dataclasses
import re
from datetime import date
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from socratic_ai_tutor.progress.application import templates
from socratic_ai_tutor.progress.application.templates import MissingWordLabel, UnknownLanguage, render_text
from socratic_ai_tutor.progress.contracts import DatedWord, GuardianReportView, ReportPeriodView
from socratic_ai_tutor.shared.childdata import ChildDataError, Nickname

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "progress"
JAN18, JAN19, JAN24 = date(2027, 1, 18), date(2027, 1, 19), date(2027, 1, 24)
LABELS = {"item-brave": "brave", "item-calm": "calm", "item-dog": "dog"}
WEEK = ReportPeriodView(JAN18, JAN24)
VIEW = GuardianReportView(
    learner_id="child-synthetic-1", cut_off=9, period=WEEK,
    met=(DatedWord("item-brave", JAN18), DatedWord("item-calm", JAN19)), recalled=(DatedWord("item-brave", JAN18),),
    mastered=("item-brave",), lessons_completed=2, active_minutes=20)
EMPTY = GuardianReportView("child-synthetic-1", 0, None, (), (), (), 0, 0)
MINA = Nickname("Mina")


@pytest.mark.invariant("LRN-I4", "unit")
@pytest.mark.parametrize("language,fixture", [("en", "guardian_week_en.txt"), ("ko", "guardian_week_ko.txt")])
def test_the_weekly_report_is_the_golden_text(language: str, fixture: str) -> None:
    assert render_text(VIEW, language, LABELS, MINA) == (FIXTURES / fixture).read_text(encoding="utf-8")


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_report_without_a_name_or_a_period_says_your_child_and_leaves_the_week_line_out() -> None:
    view = dataclasses.replace(VIEW, period=None)
    assert render_text(view, "en", LABELS).splitlines()[:2] == ["Your child's English progress", "Words met: 2"]
    assert render_text(view, "ko", LABELS).splitlines()[:2] == ["자녀의 영어 학습 현황", "만난 단어: 2개"]


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_report_with_no_evidence_says_nothing_has_been_recorded() -> None:
    assert render_text(EMPTY, "en", {}).splitlines() == [
        "Your child's English progress", "Nothing has been recorded yet.", "This shows only what the lessons recorded."]
    assert render_text(EMPTY, "ko", {}, MINA).splitlines() == [
        "Mina의 영어 학습 현황", "아직 기록된 내용이 없습니다.", "수업에서 기록된 내용만 보여 드립니다."]


@pytest.mark.invariant("LRN-I4", "unit")
def test_lessons_without_words_still_list_the_zero_counts() -> None:
    view = dataclasses.replace(EMPTY, lessons_completed=1, active_minutes=7)
    assert render_text(view, "en", {}).splitlines() == [
        "Your child's English progress", "Words met: 0", "Words recalled on their own: 0", "Words mastered: 0",
        "Lessons completed: 1", "Active minutes: 7", "This shows only what the lessons recorded."]


@pytest.mark.invariant("LRN-I4", "unit")
def test_minutes_without_a_completed_lesson_are_not_hidden() -> None:
    view = dataclasses.replace(EMPTY, active_minutes=3)
    assert "Active minutes: 3" in render_text(view, "en", {})


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_word_met_but_not_recalled_is_listed_only_as_met() -> None:
    view = dataclasses.replace(VIEW, recalled=(), mastered=())
    english = render_text(view, "en", LABELS).splitlines()
    assert "Words recalled on their own: 0" in english and "Words mastered: 0" in english
    assert english.count("- brave (2027-01-18)") == 1 and "- calm (2027-01-19)" in english


def tokens(text: str) -> list[str]:
    """The data in a text: dates, counts and the labels (which carry a digit in these tests)."""
    return re.findall(r"\d{4}-\d{2}-\d{2}|[A-Za-z]+\d+|\d+", text)


days = st.dates(min_value=date(2027, 1, 1), max_value=date(2027, 12, 28))
ITEM_LABELS = {f"item-{n}": f"Word{n}" for n in range(8)}
dated = st.lists(st.builds(DatedWord, st.sampled_from(sorted(ITEM_LABELS)), days), max_size=5, unique_by=lambda d: d.item_id)


@pytest.mark.invariant("LRN-I4", "unit")
@given(dated, dated, st.lists(st.sampled_from(sorted(ITEM_LABELS)), max_size=4, unique=True), st.integers(0, 50), st.integers(0, 999),
       st.none() | st.builds(ReportPeriodView, days, days).filter(lambda p: p.start <= p.end))
def test_the_korean_and_the_english_text_state_the_same_facts(met, recalled, mastered, lessons, minutes, period) -> None:
    view = GuardianReportView("child-synthetic-1", 1, period, tuple(met), tuple(recalled), tuple(mastered), lessons, minutes)
    labels = dict(ITEM_LABELS)
    english, korean = render_text(view, "en", labels, MINA), render_text(view, "ko", labels, MINA)
    assert tokens(english) == tokens(korean)
    assert len(english.splitlines()) == len(korean.splitlines())
    stated = [t for t in tokens(english) if t.startswith("Word")]
    assert stated == [labels[d.item_id] for d in met] + [labels[d.item_id] for d in recalled] + [labels[m] for m in mastered]


@pytest.mark.invariant("LRN-I4", "unit")
def test_both_languages_have_the_same_closed_set_of_lines() -> None:
    expected = {"title", "title_named", "period", "met", "recalled", "mastered", "dated", "undated", "lessons", "minutes", "nothing", "footer"}
    assert set(templates.TEXT) == {"en", "ko"} and all(set(lines) == expected for lines in templates.TEXT.values())


FORBIDDEN = {
    "en": ["felt", "feel", "happy", "sad", "frustrat", "bored", "tired", "upset", "enjoy", "attention", "focus", "behind", "ahead", "better",
           "best", "score", "rank", "streak", "points", "great", "well done", "proud", "struggl", "difficult", "hard", "excellent", "should"],
    "ko": ["기분", "힘들", "지루", "집중", "점수", "순위", "연속", "잘했", "칭찬", "훌륭", "어려", "걱정", "행복", "슬", "피곤", "좋아"],
}


@pytest.mark.invariant("LRN-I4", "unit")
@pytest.mark.parametrize("language", ["en", "ko"])
def test_no_template_speaks_of_feelings_attention_effort_comparisons_scores_or_praise(language: str) -> None:
    for name, line in templates.TEXT[language].items():
        for word in FORBIDDEN[language]:
            assert word not in line.lower(), (name, word)


@pytest.mark.invariant("LRN-I4", "unit")
def test_every_template_line_is_filled_only_from_typed_fields() -> None:
    allowed = {"name", "start", "end", "count", "word", "day"}
    for language, lines in templates.TEXT.items():
        for name, line in lines.items():
            assert set(re.findall(r"{(\w+)}", line)) <= allowed, (language, name)


def test_a_word_without_a_label_is_a_typed_error_that_does_not_quote_anything() -> None:
    with pytest.raises(MissingWordLabel, match="^a word has no label$"):
        render_text(VIEW, "en", {"item-brave": "brave"})
    with pytest.raises(MissingWordLabel):
        render_text(dataclasses.replace(VIEW, mastered=("item-dog",)), "en", {"item-brave": "brave", "item-calm": "calm"})


@pytest.mark.parametrize("language", ["fr", "", "EN", None, "ko-KR", ["ko"], {"ko": 1}])
def test_an_unknown_language_is_refused(language: object) -> None:
    with pytest.raises(UnknownLanguage, match="^the language is ko or en$"):
        render_text(VIEW, language, LABELS)  # type: ignore[arg-type]


def test_the_name_is_revealed_only_to_the_text_and_never_formatted_by_accident() -> None:
    assert render_text(VIEW, "en", LABELS, Nickname("Jun")).startswith("Jun's English progress")
    with pytest.raises(ChildDataError):
        f"{MINA}"  # the nickname refuses to become text except through reveal()


def test_a_label_with_braces_is_not_a_template() -> None:
    view = dataclasses.replace(VIEW, met=(DatedWord("item-brave", JAN18),), recalled=(), mastered=())
    assert "- {name} ({day}) (2027-01-18)" in render_text(view, "en", {"item-brave": "{name} ({day})"}, MINA).splitlines()


def test_a_mastered_word_is_listed_without_a_date() -> None:
    assert "- brave" in render_text(VIEW, "en", LABELS).splitlines()


def test_any_listed_fact_makes_the_report_a_full_one() -> None:
    for view in (dataclasses.replace(EMPTY, recalled=(DatedWord("item-brave", JAN18),)), dataclasses.replace(EMPTY, mastered=("item-brave",))):
        assert "Nothing has been recorded yet." not in render_text(view, "en", LABELS).splitlines()
