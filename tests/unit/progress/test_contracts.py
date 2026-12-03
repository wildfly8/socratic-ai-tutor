"""The progress context's contracts package and its architecture rules (specs/002-learner-progress LRN-I4 S4.3; constitution,
Dependency Rules): what other contexts import, and that no model is on the report path."""

from __future__ import annotations

import ast
import dataclasses
import sys
from dataclasses import FrozenInstanceError
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from hypothesis import given

from socratic_ai_tutor.progress.application.reports import to_view
from socratic_ai_tutor.progress.contracts import (
    DatedWord,
    DueReviews,
    GuardianReportView,
    ItemRef,
    ProgressPort,
    ProgressView,
    ReportPeriodView,
    WordProgress,
)
from socratic_ai_tutor.progress.domain.report import DatedItem, GuardianReport
from tests.property.progress.strategies import LEARNER, j1_progresses, periods

SRC = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "progress"
AT = datetime(2027, 1, 18, tzinfo=timezone.utc)


def words() -> tuple[WordProgress, ...]:
    return (WordProgress("item-brave", 2, "Mastered", 3, AT, AT), WordProgress("item-calm", 1, "Introduced", 1, AT, AT),
            WordProgress("item-dog", 1, "Practicing", 2, AT, AT))


def test_a_progress_view_answers_what_the_lesson_assembly_asks() -> None:
    view = ProgressView(LEARNER, words())
    assert view.met() == {"item-brave", "item-calm", "item-dog"} and view.mastered() == {"item-brave"}
    assert view.word("item-calm") == words()[1] and view.word("item-moon") is None
    assert ProgressView(LEARNER, ()).met() == frozenset() and ProgressView(LEARNER, ()).mastered() == frozenset()


def test_the_published_values_are_immutable_and_compare_by_value() -> None:
    for value in (ItemRef("item-brave", 1), ProgressView(LEARNER, words()), DatedWord("item-brave", date(2027, 1, 18)),
                  ReportPeriodView(date(2027, 1, 18), date(2027, 1, 24))):
        with pytest.raises(FrozenInstanceError):
            setattr(value, dataclasses.fields(value)[0].name, None)
    assert ItemRef("item-brave", 1) == ItemRef("item-brave", 1) != ItemRef("item-brave", 2)


def test_the_report_view_has_exactly_the_fields_of_the_stored_report() -> None:
    # LRN-I4 (d): the published record is as closed as the stored one, and cannot drift from it
    assert [(f.name, f.type) for f in dataclasses.fields(GuardianReportView)] == [
        (f.name, f.type.replace("ReportPeriod", "ReportPeriodView").replace("DatedItem", "DatedWord"))
        for f in dataclasses.fields(GuardianReport)]


@given(j1_progresses(), periods())
def test_the_report_view_carries_every_field_of_the_report_fact_for_fact(state, period) -> None:
    _, report = state.render_report(period)
    view = to_view(report)
    assert vars(view)["learner_id"] == report.learner_id and view.cut_off == report.cut_off
    assert (view.period.start, view.period.end) == (report.period.start, report.period.end) if report.period else view.period is None
    assert [(d.item_id, d.day) for d in view.met] == [(d.item_id, d.day) for d in report.met]
    assert [(d.item_id, d.day) for d in view.recalled] == [(d.item_id, d.day) for d in report.recalled]
    assert view.mastered == report.mastered
    assert (view.lessons_completed, view.active_minutes) == (report.lessons_completed, report.active_minutes)
    assert all(isinstance(d, DatedWord) for d in view.met + view.recalled) and DatedItem is not DatedWord


def imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module)
    return found


def test_the_contracts_import_only_the_standard_library_the_shared_kernel_and_the_contracts_of_the_contexts_progress_conforms_to() -> None:
    """A `contracts` module may import another context's `contracts` (the import contracts allow exactly that): progress conforms to
    `curriculum.contracts.ItemRef` and offers the conversion into curriculum's `ProgressView`."""
    allowed = ("socratic_ai_tutor.shared", "socratic_ai_tutor.curriculum.contracts")
    offences = [f"{path.name}: {name}" for path in (SRC / "contracts").glob("*.py") for name in imports(path)
                if name.split(".")[0] not in sys.stdlib_module_names and not name.startswith(allowed)]
    assert offences == []
    assert "socratic_ai_tutor.curriculum.contracts" in imports(SRC / "contracts" / "__init__.py")


NO_MODEL = ("socratic_ai_tutor.platform", "anthropic", "openai", "langgraph", "httpx", "asyncpg", "fastapi")


@pytest.mark.invariant("LRN-I4", "unit")
def test_no_model_is_on_the_report_path_nor_anywhere_in_the_domain_application_or_contracts() -> None:
    """S4.3: `progress.reports` may not import `platform.model_gateway`. The import-linter configuration has no such contract yet, so
    this test is the evidence: nothing in domain, application or contracts reaches the platform or a model, network or driver SDK."""
    offences = []
    for layer in ("domain", "application", "contracts"):
        for path in (SRC / layer).glob("*.py"):
            offences += [f"{layer}/{path.name}: {name}" for name in imports(path) if name.startswith(NO_MODEL)]
    assert offences == [] and list((SRC / "application").glob("reports.py")) and list((SRC / "application").glob("templates.py"))


def test_the_domain_does_not_reach_the_application_the_adapters_or_another_context() -> None:
    offences = []
    for path in (SRC / "domain").glob("*.py"):
        offences += [f"{path.name}: {name}" for name in imports(path) if name.startswith("socratic_ai_tutor.") and not (
            name.startswith(("socratic_ai_tutor.shared", "socratic_ai_tutor.progress.domain")))]
    assert offences == []


def test_the_application_implements_the_published_ports_with_the_same_signatures() -> None:
    import inspect

    from socratic_ai_tutor.progress.application.queries import ProgressQueries
    from socratic_ai_tutor.progress.application.reports import ReportService
    from socratic_ai_tutor.progress.contracts import GuardianReports, ProgressPort

    for protocol, implementation in ((ProgressPort, ProgressQueries), (GuardianReports, ReportService)):
        for name in (n for n in vars(protocol) if not n.startswith("_")):
            published = inspect.signature(getattr(protocol, name))
            built = inspect.signature(getattr(implementation, name))
            assert list(published.parameters) == list(built.parameters), name
            assert {k: v.default for k, v in published.parameters.items()} == {k: v.default for k, v in built.parameters.items()}, name
            assert inspect.iscoroutinefunction(getattr(implementation, name)), name


def test_the_due_reviews_port_is_the_progress_port_under_the_name_the_tutoring_spec_uses() -> None:
    assert DueReviews is ProgressPort
