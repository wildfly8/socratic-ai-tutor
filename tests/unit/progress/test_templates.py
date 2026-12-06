"""The report's text: fixed English templates over the typed report fields, for the learner and, for a minor, the guardian; no model
writes or rephrases it (LRN-D6, LRN-D16, LRN-I4 S4.3, FR-LRN-6). Names are synthetic.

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
from socratic_ai_tutor.progress.application.templates import UnknownAudience, render_text
from socratic_ai_tutor.progress.contracts import DatedConcept, ReportPeriodView, ReportView
from socratic_ai_tutor.shared.learnerdata import LearnerDataError, Nickname

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "progress"
JAN18, JAN19, JAN24 = date(2027, 1, 18), date(2027, 1, 19), date(2027, 1, 24)
LABELS = {"c-modus-ponens": "modus ponens", "c-valid-argument": "valid argument", "c-fallacy": "fallacy"}
WEEK = ReportPeriodView(JAN18, JAN24)
VIEW = ReportView(
    learner_id="learner-synthetic-1", cut_off=9, period=WEEK,
    met=(DatedConcept("c-modus-ponens", JAN18), DatedConcept("c-valid-argument", JAN19)),
    articulated=(DatedConcept("c-modus-ponens", JAN18),), understood=("c-modus-ponens",), sessions_completed=2, active_minutes=20)
EMPTY = ReportView("learner-synthetic-1", 0, None, (), (), (), 0, 0)
MINA = Nickname("Mina")
DEFINITION = "A concept counts as understood after it was put into words, independently, in two sessions on two different days."


@pytest.mark.invariant("LRN-I4", "unit")
@pytest.mark.parametrize("audience,name,fixture", [("learner", None, "learner_week_en.txt"), ("guardian", MINA, "guardian_week_en.txt")])
def test_the_weekly_report_is_the_golden_text(audience: str, name: Nickname | None, fixture: str) -> None:
    assert render_text(VIEW, audience, LABELS, name) == (FIXTURES / fixture).read_text(encoding="utf-8")  # type: ignore[arg-type]


@pytest.mark.invariant("LRN-I4", "unit")
def test_the_learners_text_and_the_guardians_copy_differ_only_in_who_is_addressed() -> None:
    learner = render_text(VIEW, "learner", LABELS).splitlines()
    guardian = render_text(VIEW, "guardian", LABELS, MINA).splitlines()
    assert len(learner) == len(guardian)
    differing = [(a, b) for a, b in zip(learner, guardian, strict=True) if a != b]
    assert differing == [("Your progress", "Mina's progress"),
                         ("Concepts you put into your own words: 1", "Concepts Mina put into their own words: 1")]


@pytest.mark.invariant("LRN-I4", "unit")
def test_the_learners_text_never_uses_the_name_and_the_guardians_copy_without_a_name_says_the_learner() -> None:
    assert render_text(VIEW, "learner", LABELS, MINA) == render_text(VIEW, "learner", LABELS)
    unnamed = render_text(VIEW, "guardian", LABELS).splitlines()
    assert unnamed[0] == "The learner's progress" and "Concepts the learner put into their own words: 1" in unnamed
    assert "Mina" not in "\n".join(unnamed)


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_report_without_a_period_leaves_the_period_line_out() -> None:
    view = dataclasses.replace(VIEW, period=None)
    assert render_text(view, "learner", LABELS).splitlines()[:2] == ["Your progress", "Concepts met: 2"]
    assert not any(line.startswith("Period") for line in render_text(view, "guardian", LABELS, MINA).splitlines())


@pytest.mark.invariant("LRN-I4", "unit")
@pytest.mark.parametrize("audience,name,title", [("learner", None, "Your progress"), ("guardian", MINA, "Mina's progress"),
                                                 ("guardian", None, "The learner's progress")])
def test_a_report_with_no_evidence_says_nothing_has_been_recorded(audience: str, name: Nickname | None, title: str) -> None:
    assert render_text(EMPTY, audience, {}, name).splitlines() == [  # type: ignore[arg-type]
        title, "Nothing has been recorded yet.", "This shows only what the sessions recorded."]


@pytest.mark.invariant("LRN-I4", "unit")
def test_sessions_without_concepts_still_list_the_zero_counts() -> None:
    view = dataclasses.replace(EMPTY, sessions_completed=1, active_minutes=7)
    assert render_text(view, "learner", {}).splitlines() == [
        "Your progress", "Concepts met: 0", "Concepts you put into your own words: 0", "Concepts understood: 0", DEFINITION,
        "Sessions completed: 1", "Active minutes: 7", "This shows only what the sessions recorded."]


@pytest.mark.invariant("LRN-I4", "unit")
def test_minutes_without_a_completed_session_are_not_hidden() -> None:
    view = dataclasses.replace(EMPTY, active_minutes=3)
    assert "Active minutes: 3" in render_text(view, "learner", {}) and "Sessions completed: 0" in render_text(view, "learner", {})


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_concept_met_but_not_put_into_words_is_listed_only_as_met() -> None:
    view = dataclasses.replace(VIEW, articulated=(), understood=())
    lines = render_text(view, "learner", LABELS).splitlines()
    assert "Concepts you put into your own words: 0" in lines and "Concepts understood: 0" in lines
    assert lines.count("- modus ponens (2027-01-18)") == 1 and "- valid argument (2027-01-19)" in lines


def tokens(text: str) -> list[str]:
    """The data in a text: dates, counts and the labels (which carry a digit in these tests)."""
    return re.findall(r"\d{4}-\d{2}-\d{2}|[A-Za-z]+\d+|\d+", text)


days = st.dates(min_value=date(2027, 1, 1), max_value=date(2027, 12, 28))
CONCEPT_LABELS = {f"c-{n}": f"Idea{n}" for n in range(8)}
dated = st.lists(st.builds(DatedConcept, st.sampled_from(sorted(CONCEPT_LABELS)), days), max_size=5, unique_by=lambda d: d.concept_id)
periods = st.none() | st.builds(ReportPeriodView, days, days).filter(lambda p: p.start <= p.end)
views = st.builds(
    lambda met, articulated, understood, sessions, minutes, period: ReportView(
        "learner-synthetic-1", 1, period, tuple(met), tuple(articulated), tuple(understood), sessions, minutes),
    dated, dated, st.lists(st.sampled_from(sorted(CONCEPT_LABELS)), max_size=4, unique=True), st.integers(0, 50), st.integers(0, 999),
    periods)


@pytest.mark.invariant("LRN-I4", "unit")
@given(views)
def test_the_two_audiences_state_the_same_facts(view: ReportView) -> None:
    learner, guardian = render_text(view, "learner", CONCEPT_LABELS), render_text(view, "guardian", CONCEPT_LABELS, MINA)
    assert tokens(learner) == tokens(guardian) and len(learner.splitlines()) == len(guardian.splitlines())
    stated = [t for t in tokens(learner) if t.startswith("Idea")]
    assert stated == [CONCEPT_LABELS[d.concept_id] for d in view.met] + [CONCEPT_LABELS[d.concept_id] for d in view.articulated] + [
        CONCEPT_LABELS[c] for c in view.understood]


SLOTS = {"count": r"\d+", "start": r"\d{4}-\d{2}-\d{2}", "end": r"\d{4}-\d{2}-\d{2}", "day": r"\d{4}-\d{2}-\d{2}"}  # name and concept: any text


def pattern_of(template: str) -> re.Pattern[str]:
    """A template as a pattern of a whole line: its words as they are and each slot as what the typed field can hold."""
    parts = re.split(r"(\{\w+\})", template)
    return re.compile("".join(SLOTS.get(part[1:-1], ".+") if part.startswith("{") else re.escape(part) for part in parts))


@pytest.mark.invariant("LRN-I4", "unit")
@given(views, st.sampled_from(["learner", "guardian"]), st.none() | st.just(MINA))
def test_every_line_of_a_text_is_a_line_of_the_closed_catalogue(view: ReportView, audience: str, name: Nickname | None) -> None:
    """The text has no free-text slot and no line that the catalogue does not hold (`LRN-I4/mu-4` adds one)."""
    patterns = [pattern_of(template) for template in templates.TEXT.values()]
    for line in render_text(view, audience, CONCEPT_LABELS, name).splitlines():  # type: ignore[arg-type]
        assert any(p.fullmatch(line) for p in patterns), line


@pytest.mark.invariant("LRN-I4", "unit")
def test_the_catalogue_is_the_closed_set_of_lines_of_the_data_model() -> None:
    assert set(templates.TEXT) == {"title_learner", "title_guardian", "title_guardian_unnamed", "period", "met", "articulated_learner",
                                   "articulated_guardian", "articulated_guardian_unnamed", "dated", "undated", "understood",
                                   "definition", "sessions", "minutes", "nothing", "footer"}
    assert templates.TEXT["definition"] == DEFINITION and templates.TEXT["footer"] == "This shows only what the sessions recorded."


FORBIDDEN = ["felt", "feel", "happy", "sad", "frustrat", "bored", "tired", "upset", "enjoy", "attention", "focus", "behind", "ahead",
             "better", "best", "score", "rank", "streak", "points", "great", "well done", "proud", "struggl", "difficult", "hard",
             "excellent", "should", "seemed", "percent", "%", "mastered", "weak", "strong", "good", "bad", "effort", "peers", "class"]


@pytest.mark.invariant("LRN-I4", "unit")
def test_no_template_speaks_of_feelings_attention_effort_difficulty_comparisons_scores_or_praise() -> None:
    for name, line in templates.TEXT.items():
        for word in FORBIDDEN:
            assert word not in line.lower(), (name, word)


@pytest.mark.invariant("LRN-I4", "unit")
def test_every_template_line_is_filled_only_from_typed_fields() -> None:
    allowed = {"name", "start", "end", "count", "concept", "day"}
    for name, line in templates.TEXT.items():
        assert set(re.findall(r"{(\w+)}", line)) <= allowed, name


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_concept_without_a_label_is_left_out_and_no_text_is_made_for_it() -> None:
    labels = {"c-modus-ponens": "modus ponens"}  # nothing for c-valid-argument
    lines = render_text(VIEW, "learner", labels).splitlines()
    assert "- modus ponens (2027-01-18)" in lines
    assert not any("valid" in line or "c-valid-argument" in line or "2027-01-19" in line for line in lines)
    assert "Concepts met: 2" in lines  # the number is the report's own: the text names what it can
    assert "c-" not in "\n".join(lines)  # no opaque id is ever shown to a reader


@pytest.mark.invariant("LRN-I4", "unit")
def test_a_report_whose_concepts_have_no_label_is_not_the_empty_report() -> None:
    lines = render_text(VIEW, "learner", {}).splitlines()
    assert "Nothing has been recorded yet." not in lines and "Concepts met: 2" in lines


@pytest.mark.parametrize("audience", ["teacher", "", "Learner", None, ["learner"], {"learner": 1}, "parent", "school"])
def test_an_unknown_audience_is_refused(audience: object) -> None:
    with pytest.raises(UnknownAudience, match="^the audience is learner or guardian$"):
        render_text(VIEW, audience, LABELS)  # type: ignore[arg-type]


def test_the_name_is_revealed_only_to_the_text_and_never_formatted_by_accident() -> None:
    assert render_text(VIEW, "guardian", LABELS, Nickname("Jun")).startswith("Jun's progress")
    with pytest.raises(LearnerDataError):
        f"{MINA}"  # the nickname refuses to become text except through reveal()


def test_a_label_or_a_name_with_braces_is_not_a_template() -> None:
    view = dataclasses.replace(VIEW, met=(DatedConcept("c-modus-ponens", JAN18),), articulated=(), understood=())
    text = render_text(view, "guardian", {"c-modus-ponens": "{name} ({day})"}, Nickname("{count}"))
    assert "- {name} ({day}) (2027-01-18)" in text.splitlines() and text.startswith("{count}'s progress")


def test_an_understood_concept_is_listed_without_a_date() -> None:
    assert "- modus ponens" in render_text(VIEW, "learner", LABELS).splitlines()


def test_any_listed_fact_makes_the_report_a_full_one() -> None:
    for view in (dataclasses.replace(EMPTY, articulated=(DatedConcept("c-modus-ponens", JAN18),)),
                 dataclasses.replace(EMPTY, understood=("c-modus-ponens",)), dataclasses.replace(EMPTY, met=(DatedConcept("c-fallacy", JAN18),)),
                 dataclasses.replace(EMPTY, sessions_completed=1), dataclasses.replace(EMPTY, active_minutes=1)):
        assert "Nothing has been recorded yet." not in render_text(view, "learner", LABELS).splitlines()


def test_the_definition_of_understanding_is_stated_once_in_a_full_report_and_never_in_an_empty_one() -> None:
    assert render_text(VIEW, "learner", LABELS).splitlines().count(DEFINITION) == 1
    assert DEFINITION not in render_text(EMPTY, "learner", LABELS)
