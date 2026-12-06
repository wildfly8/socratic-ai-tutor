"""The progress context's contracts package and its architecture rules (specs/002-learner-progress contracts/progress-api.md; LRN-I4
S4.3; constitution, Dependency Rules): what other contexts import, and that no model is on the report path."""

from __future__ import annotations

import ast
import dataclasses
import inspect
import sys
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from hypothesis import given

from socratic_ai_tutor.progress.application.queries import ProgressQueries
from socratic_ai_tutor.progress.application.reports import ReportService, to_view
from socratic_ai_tutor.progress.contracts import (
    ConceptProgress,
    ConceptRef,
    DatedConcept,
    DueReviews,
    LearnerReports,
    ProgressPort,
    ProgressView,
    ReportPeriodView,
    ReportView,
)
from socratic_ai_tutor.progress.domain.report import ProgressReport
from tests.property.progress.strategies import LEARNER, j1_progresses, periods

SRC = Path(__file__).resolve().parents[3] / "src" / "socratic_ai_tutor" / "progress"
AT = datetime(2027, 1, 18, tzinfo=UTC)
CLAIMS = {"inq-logic": ("claim-1", "claim-2"), "inq-argument": ("claim-3",)}


def concepts() -> tuple[ConceptProgress, ...]:
    return (ConceptProgress("c-modus-ponens", "inq-logic", 2, "Understood", "high", 3, AT, AT),
            ConceptProgress("c-valid-argument", "inq-logic", 1, "Met", "low", 1, AT, AT),
            ConceptProgress("c-fallacy", "inq-argument", 1, "Practicing", "low", 2, AT, AT))


def test_a_progress_view_answers_what_the_session_assembly_asks() -> None:
    view = ProgressView(LEARNER, concepts(), CLAIMS)
    assert view.met() == {"c-modus-ponens", "c-valid-argument", "c-fallacy"} and view.understood() == {"c-modus-ponens"}
    assert view.concept("c-valid-argument") == concepts()[1] and view.concept("c-moon") is None
    empty = ProgressView(LEARNER, ())
    assert empty.met() == frozenset() and empty.understood() == frozenset() and dict(empty.resolved_claims) == {}


def test_the_claims_resolved_are_kept_per_inquiry_as_ids_and_cannot_be_changed_through_the_view() -> None:
    source = {"inq-logic": ["claim-2", "claim-1"]}
    view = ProgressView(LEARNER, (), source)
    assert dict(view.resolved_claims) == {"inq-logic": ("claim-2", "claim-1")}  # tuples, in the order given
    source["inq-logic"].append("claim-9")
    source["inq-new"] = ["claim-1"]
    assert dict(view.resolved_claims) == {"inq-logic": ("claim-2", "claim-1")}  # a copy: what the caller keeps is not the view's
    with pytest.raises(TypeError):
        view.resolved_claims["inq-new"] = ("claim-1",)  # type: ignore[index]


def test_the_published_values_are_immutable_and_compare_by_value() -> None:
    for value in (ConceptRef("c-modus-ponens"), ProgressView(LEARNER, concepts(), CLAIMS), concepts()[0],
                  DatedConcept("c-modus-ponens", date(2027, 1, 18)), ReportPeriodView(date(2027, 1, 18), date(2027, 1, 24))):
        with pytest.raises(FrozenInstanceError):
            setattr(value, dataclasses.fields(value)[0].name, None)
    assert ConceptRef("c-modus-ponens") == ConceptRef("c-modus-ponens") != ConceptRef("c-fallacy")
    assert ProgressView(LEARNER, concepts(), CLAIMS) == ProgressView(LEARNER, concepts(), CLAIMS)
    assert ProgressView(LEARNER, concepts(), CLAIMS) != ProgressView(LEARNER, concepts(), {})


def test_the_report_view_has_exactly_the_fields_of_the_stored_report() -> None:
    # LRN-I4 (d): the published record is as closed as the stored one, and cannot drift from it
    assert [(f.name, f.type) for f in dataclasses.fields(ReportView)] == [
        (f.name, f.type.replace("ReportPeriod", "ReportPeriodView")) for f in dataclasses.fields(ProgressReport)]


@given(j1_progresses(), periods())
def test_the_report_view_carries_every_field_of_the_report_fact_for_fact(state, period) -> None:
    _, report = state.render_report(period)
    view = to_view(report)
    assert view.learner_id == report.learner_id and view.cut_off == report.cut_off
    assert (view.period.start, view.period.end) == (report.period.start, report.period.end) if report.period else view.period is None
    assert [(d.concept_id, d.day) for d in view.met] == [(d.concept_id, d.day) for d in report.met]
    assert [(d.concept_id, d.day) for d in view.articulated] == [(d.concept_id, d.day) for d in report.articulated]
    assert view.understood == report.understood
    assert (view.sessions_completed, view.active_minutes) == (report.sessions_completed, report.active_minutes)
    assert all(isinstance(d, DatedConcept) for d in view.met + view.articulated)
    assert type(view.period) is type(None) or isinstance(view.period, ReportPeriodView)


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
    `curriculum.contracts.ConceptRef` and offers the conversion into curriculum's `ProgressView`."""
    allowed = ("socratic_ai_tutor.shared", "socratic_ai_tutor.curriculum.contracts")
    offences = [f"{path.name}: {name}" for path in (SRC / "contracts").glob("*.py") for name in imports(path)
                if name.split(".")[0] not in sys.stdlib_module_names and not name.startswith(allowed)]
    assert offences == []
    assert "socratic_ai_tutor.curriculum.contracts" in imports(SRC / "contracts" / "__init__.py")


NO_MODEL = ("socratic_ai_tutor.platform", "anthropic", "openai", "langgraph", "httpx", "asyncpg", "fastapi")


@pytest.mark.invariant("LRN-I4", "unit")
def test_no_model_is_on_the_report_path_nor_anywhere_in_the_domain_application_or_contracts() -> None:
    """S4.3: the import contract `no-model-on-the-report-path` forbids `progress` the model gateway; this test is the second line:
    nothing in domain, application or contracts reaches the platform or a model, network or driver SDK."""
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
    for protocol, implementation in ((ProgressPort, ProgressQueries), (LearnerReports, ReportService)):
        for name in (n for n in vars(protocol) if not n.startswith("_") and callable(getattr(protocol, n))):
            published = inspect.signature(getattr(protocol, name))
            built = inspect.signature(getattr(implementation, name))
            assert list(published.parameters) == list(built.parameters), name
            assert {k: v.default for k, v in published.parameters.items()} == {k: v.default for k, v in built.parameters.items()}, name
            assert inspect.iscoroutinefunction(getattr(implementation, name)), name
    assert {n for n in vars(ProgressPort) if not n.startswith("_")} == {"due_reviews", "progress_view"}
    assert {n for n in vars(LearnerReports) if not n.startswith("_")} == {"view", "text"}


def test_the_due_reviews_port_is_the_progress_port_under_the_name_the_tutoring_spec_uses() -> None:
    assert DueReviews is ProgressPort
