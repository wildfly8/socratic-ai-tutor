"""What the progress context conforms to, as published by the contexts it conforms to (specs/002-learner-progress T061, T063, LRN-D12;
specs/003-curriculum contracts/curriculum-api.md, CUR-D37; specs/004-family contracts/gate-port.md).

`ConceptRef` is `003`'s class (progress conforms: it keeps its progress per concept), the concepts' labels for the report's text are
read through `003`'s `ConceptLabels`, the gate token is `004`'s and the statuses it carries are the ones the drop reasons know, and the
two `ProgressView` types, each in its own context's language, meet in one conversion that `progress.contracts` offers."""

from __future__ import annotations

import dataclasses
import typing
from datetime import UTC, datetime

import pytest

from socratic_ai_tutor.curriculum import contracts as curriculum
from socratic_ai_tutor.family.contracts import GateToken
from socratic_ai_tutor.family.domain.learner_gate import Consent
from socratic_ai_tutor.progress import contracts as progress
from socratic_ai_tutor.progress.application import ports as progress_ports
from socratic_ai_tutor.progress.application.reports import ReportService
from socratic_ai_tutor.progress.contracts import ConceptProgress, ProgressView

WHEN = datetime(2027, 1, 18, 3, 0, tzinfo=UTC)


def concept(concept_id: str, state: str = "Met", version: int = 1, inquiry: str = "inq-logic") -> ConceptProgress:
    return ConceptProgress(concept_id, inquiry, version, state, "low", 1, WHEN, WHEN)  # type: ignore[arg-type]


def test_concept_ref_is_the_curriculums_own_class_and_progress_has_no_copy_of_it() -> None:
    assert progress.ConceptRef is curriculum.ConceptRef
    assert [f.name for f in dataclasses.fields(curriculum.ConceptRef)] == ["concept_id"]
    assert curriculum.ConceptRef("c-modus-ponens") == progress.ConceptRef("c-modus-ponens")


def test_the_concept_labels_port_is_the_curriculums_and_progress_keeps_no_stand_in() -> None:
    assert not hasattr(progress_ports, "ConceptLabels") and not hasattr(progress_ports, "WordLabels")
    assert typing.get_type_hints(ReportService.__init__)["labels"] is curriculum.ConceptLabels


def test_the_earlier_word_language_is_gone_from_the_published_module() -> None:
    for name in ("ItemRef", "WordProgress", "DatedWord", "GuardianReportView", "GuardianReports", "Language", "WordStateName"):
        assert not hasattr(progress, name), f"{name} is the withdrawn word language"
        assert name not in progress.__all__


def test_no_stand_in_of_the_learner_gate_is_left_in_the_ports() -> None:
    for name in ("ConsentStatus", "LearnerGate"):
        assert not hasattr(progress_ports, name), f"{name} still stands in for `004-family`"
    assert progress_ports.GateToken is GateToken  # not a copy: `004`'s own class
    assert typing.get_type_hints(progress_ports.ProgressTransaction)["token"] is GateToken


def test_the_statuses_the_drop_reasons_know_are_the_consent_statuses_of_the_gate() -> None:
    """`GateToken.consent_status` is the gate's `Consent` value: if `004` adds one, a drop reason has to be decided for it."""
    statuses = {c.value for c in Consent}
    assert statuses == {"none", "granted", "revoked", "deleted"}
    reasons = {status: progress_ports.drop_reason(GateToken(status == "granted", frozenset({"core"}), 1, consent_status=status))
               for status in statuses}
    assert reasons == {"granted": None, "none": "no_consent", "revoked": "consent_revoked", "deleted": "consent_deleted"}
    assert Consent.DELETED.value == progress_ports.DELETED


# --- the two ProgressView types -------------------------------------------------------------------------------------------------


def test_the_two_progress_views_are_two_types_and_each_keeps_its_own_fields() -> None:
    assert progress.ProgressView is not curriculum.ProgressView
    assert [f.name for f in dataclasses.fields(progress.ProgressView)] == ["learner_id", "concepts", "resolved_claims"]
    assert [f.name for f in dataclasses.fields(curriculum.ProgressView)] == ["resolved_claims", "met_concepts"]


def test_a_progress_view_becomes_what_next_inquiry_takes_with_the_concepts_met_and_the_claims_resolved() -> None:
    view = ProgressView("learner-synthetic-1", (concept("c-a", "Understood"), concept("c-b", "Practicing", 3), concept("c-c")),
                        {"inq-logic": ("claim-2", "claim-1"), "inq-argument": ("claim-9",)})
    converted = view.for_curriculum()
    assert converted == curriculum.ProgressView(
        resolved_claims={"inq-logic": frozenset({"claim-1", "claim-2"}), "inq-argument": frozenset({"claim-9"})},
        met_concepts=frozenset({"c-a", "c-b", "c-c"}))
    assert type(converted) is curriculum.ProgressView
    assert isinstance(converted.met_concepts, frozenset) and all(isinstance(v, frozenset) for v in converted.resolved_claims.values())


def test_a_learner_with_no_concepts_converts_to_nothing_met_and_nothing_resolved() -> None:
    assert ProgressView("learner-synthetic-1", ()).for_curriculum() == curriculum.ProgressView({}, frozenset())


def test_a_concept_with_evidence_is_met_whatever_its_state() -> None:
    view = ProgressView("learner-synthetic-1", tuple(concept(f"c-{state}", state) for state in ("Met", "Practicing", "Understood")))
    assert view.for_curriculum().met_concepts == {"c-Met", "c-Practicing", "c-Understood"}


def test_the_conversion_carries_ids_and_nothing_about_the_learner() -> None:
    """`curriculum.contracts.ProgressView` is "ids only, no learner data": no learner id, no times, no states, no boxes cross."""
    view = ProgressView("learner-synthetic-1", (concept("c-a", "Understood"),), {"inq-logic": ("claim-1",)})
    converted = view.for_curriculum()
    assert "learner-synthetic-1" not in repr(converted) and "Understood" not in repr(converted) and "2027" not in repr(converted)
    assert all(isinstance(i, str) for i in converted.met_concepts) and all(
        isinstance(i, str) for claims in converted.resolved_claims.values() for i in claims)


def test_the_conversion_leaves_the_view_alone_and_gives_the_curriculum_its_own_copy() -> None:
    view = ProgressView("learner-synthetic-1", (concept("c-a"),), {"inq-logic": ("claim-1",)})
    before = dataclasses.replace(view)
    first, second = view.for_curriculum(), view.for_curriculum()
    assert view == before and first == second and first is not second
    assert dict(view.resolved_claims) == {"inq-logic": ("claim-1",)}


@pytest.mark.parametrize("claims", [{"inq-logic": ["claim-1"]}, {"inq-logic": ("claim-1",)}, {"inq-logic": ("claim-1", "claim-1")}])
def test_the_claims_of_an_inquiry_become_a_set_of_ids(claims: dict) -> None:
    assert ProgressView("learner-synthetic-1", (), claims).for_curriculum().resolved_claims == {"inq-logic": frozenset({"claim-1"})}
